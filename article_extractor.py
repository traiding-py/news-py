"""Extracts a readable version of a news article (reader mode) from its original page."""
import html as html_lib
import json
import re
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag

from news_extractor import fetch_page

CACHE_TTL_SECONDS = 600
MIN_PARAGRAPH_LENGTH = 40
MIN_BODY_LENGTH = 300
SENTENCES_PER_PARAGRAPH = 3

BLOCK_TAGS = ["p", "h2", "h3", "h4", "li", "blockquote", "img", "figcaption"]
INLINE_TAGS = {"a", "strong", "b", "em", "i", "br"}
# <noscript> is kept on purpose: some sites (e.g. Clarín) put the full article text there.
UNWANTED_TAGS = ["script", "style", "nav", "header", "footer", "aside", "form",
                 "iframe", "button", "svg", "video", "audio"]

_cache = {}


def _clean_text(text):
    return re.sub(r"\s+", " ", text or "").strip()


# ---------------------------------------------------------------- inline HTML sanitizing

def _sanitize_inline(node, base_url):
    """Returns safe HTML keeping only basic inline tags; links are made absolute."""
    soup = BeautifulSoup(str(node), "html.parser")
    root = soup.contents[0] if soup.contents and isinstance(soup.contents[0], Tag) else soup
    for tag in root.find_all(True):
        if tag.name not in INLINE_TAGS:
            tag.unwrap()
            continue
        href = tag.get("href") if tag.name == "a" else None
        tag.attrs = {}
        if href:
            absolute_url = urljoin(base_url, href)
            if absolute_url.startswith("http"):
                tag["href"] = absolute_url
            else:
                tag.unwrap()
    inner_html = "".join(str(child) for child in root.children) if isinstance(root, Tag) else str(root)
    return re.sub(r"\s+", " ", inner_html).strip()


def _text_block(block_type, html):
    return {"type": block_type, "html": html}


# ---------------------------------------------------------------- metadata

def _json_ld_objects(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            current = stack.pop()
            if isinstance(current, list):
                stack.extend(current)
            elif isinstance(current, dict):
                yield current
                if "@graph" in current:
                    stack.append(current["@graph"])


def _find_news_article(soup):
    for candidate in _json_ld_objects(soup):
        types = candidate.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(isinstance(item, str) and item.endswith("Article") for item in types):
            return candidate
    return {}


def _meta_content(soup, *names):
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return _clean_text(tag["content"])
    return None


def _author_names(article_data):
    authors = article_data.get("author")
    authors = authors if isinstance(authors, list) else [authors]
    names = [author.get("name") if isinstance(author, dict) else author for author in authors]
    return ", ".join(_clean_text(name) for name in names if isinstance(name, str) and name.strip()) or None


def _format_date(iso_date):
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?", iso_date or "")
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    formatted = f"{day}/{month}/{year}"
    return f"{formatted} {hour}:{minute}" if hour else formatted


def _image_url(value):
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("url")
    return value if isinstance(value, str) else None


# ---------------------------------------------------------------- body extraction strategies

def _body_from_arc_global_content(html, base_url):
    """Sites built on Arc XP without server-side body (e.g. La Nación) embed it as `globalContent={...}`."""
    marker = "globalContent="
    position = html.find(marker)
    if position < 0:
        return []
    try:
        content, _ = json.JSONDecoder().raw_decode(html[position + len(marker):])
    except ValueError:
        return []

    blocks = []
    for element in content.get("content_elements", []):
        element_type = element.get("type")
        if element_type == "text" and element.get("content"):
            blocks.append(_text_block("p", _sanitize_inline(BeautifulSoup(element["content"], "html.parser"), base_url)))
        elif element_type == "header" and element.get("content"):
            blocks.append(_text_block("h3", _clean_text(BeautifulSoup(element["content"], "html.parser").get_text())))
        elif element_type == "image" and element.get("url"):
            blocks.append({"type": "img", "src": element["url"], "caption": _clean_text(element.get("caption"))})
        elif element_type == "list":
            for item in element.get("items", []):
                if item.get("content"):
                    blocks.append(_text_block("li", _sanitize_inline(BeautifulSoup(item["content"], "html.parser"), base_url)))
        elif element_type == "quote":
            quote_text = " ".join(_clean_text(BeautifulSoup(part.get("content", ""), "html.parser").get_text())
                                  for part in element.get("content_elements", []))
            if quote_text:
                blocks.append(_text_block("blockquote", quote_text))
    return blocks


def _best_body_container(soup):
    """Scores parents by the amount of paragraph text they hold and returns the best one."""
    scores = {}
    for paragraph in soup.find_all("p"):
        text_length = len(_clean_text(paragraph.get_text()))
        if text_length < MIN_PARAGRAPH_LENGTH:
            continue
        parent = paragraph.parent
        if parent is None:
            continue
        scores[id(parent)] = (parent, scores.get(id(parent), (parent, 0))[1] + text_length)
        grandparent = parent.parent
        if grandparent is not None:
            scores[id(grandparent)] = (grandparent, scores.get(id(grandparent), (grandparent, 0))[1] + text_length / 2)
    if not scores:
        return None
    return max(scores.values(), key=lambda entry: entry[1])[0]


def _image_source(image, base_url):
    for attribute in ("data-src", "data-lazy-src", "src"):
        value = image.get(attribute)
        if value and not value.startswith("data:"):
            return urljoin(base_url, value)
    srcset = image.get("data-srcset") or image.get("srcset")
    if srcset:
        last_entry = srcset.split(",")[-1].strip().split(" ")[0]
        if last_entry and not last_entry.startswith("data:"):
            return urljoin(base_url, last_entry)
    return None


def _body_from_dom(soup, base_url):
    container = _best_body_container(soup)
    if container is None:
        return []

    blocks = []
    taken = set()
    for element in container.find_all(BLOCK_TAGS):
        if any(id(parent) in taken for parent in element.parents):
            continue
        if element.name == "img":
            source = _image_source(element, base_url)
            if source and ".svg" not in source.lower():
                blocks.append({"type": "img", "src": source, "caption": _clean_text(element.get("alt"))})
            continue
        text = _clean_text(element.get_text(" "))
        if not text:
            continue
        taken.add(id(element))
        if element.name in ("h2", "h3", "h4"):
            blocks.append(_text_block("h3", text))
        elif element.name == "figcaption":
            if blocks and blocks[-1]["type"] == "img":
                blocks[-1]["caption"] = text
        elif element.name == "blockquote":
            blocks.append(_text_block("blockquote", text))
        else:
            blocks.append(_text_block(element.name, _sanitize_inline(element, base_url)))
    return blocks


def _body_from_article_text(article_body):
    """Splits a plain-text JSON-LD articleBody into readable paragraphs."""
    article_body = (article_body or "").strip()
    if not article_body:
        return []
    chunks = [chunk for chunk in re.split(r"\n+", article_body) if chunk.strip()]
    if len(chunks) <= 1:
        sentences = re.split(r"(?<=[.!?…])\s+(?=[A-ZÁÉÍÓÚÑ¿¡“\"])", article_body)
        chunks = [" ".join(sentences[index:index + SENTENCES_PER_PARAGRAPH])
                  for index in range(0, len(sentences), SENTENCES_PER_PARAGRAPH)]
    return [_text_block("p", html_lib.escape(_clean_text(chunk))) for chunk in chunks]


def _body_length(blocks):
    return sum(len(BeautifulSoup(block.get("html", ""), "html.parser").get_text())
               for block in blocks if block["type"] != "img")


# ---------------------------------------------------------------- public API

def extract_article(url, html):
    """Returns a dict with title, summary, author, date, image and body blocks (may be empty)."""
    raw_html = html.decode("utf-8", errors="replace") if isinstance(html, bytes) else html
    soup = BeautifulSoup(raw_html, "html.parser")
    article_data = _find_news_article(soup)

    title = (_clean_text(article_data.get("headline")) if isinstance(article_data.get("headline"), str) else None) \
        or _meta_content(soup, "og:title") or (soup.title and _clean_text(soup.title.get_text()))
    summary = _meta_content(soup, "og:description", "description") \
        or (_clean_text(article_data.get("description")) if isinstance(article_data.get("description"), str) else None)
    image = _meta_content(soup, "og:image") or _image_url(article_data.get("image"))

    body = _body_from_arc_global_content(raw_html, url)
    if _body_length(body) < MIN_BODY_LENGTH:
        for unwanted in soup(UNWANTED_TAGS):
            unwanted.decompose()
        dom_body = _body_from_dom(soup, url)
        if _body_length(dom_body) > _body_length(body):
            body = dom_body
    if _body_length(body) < MIN_BODY_LENGTH:
        text_body = _body_from_article_text(article_data.get("articleBody"))
        if _body_length(text_body) > _body_length(body):
            body = text_body

    # Avoid repeating the summary or the lead image as the first blocks of the body.
    if body and summary and body[0]["type"] == "p" and _clean_text(BeautifulSoup(body[0]["html"], "html.parser").get_text()) == summary:
        body = body[1:]
    body = [block for block in body if not (block["type"] == "img" and block["src"] == image)]

    return {
        "url": url,
        "site": urlparse(url).netloc.replace("www.", ""),
        "title": title,
        "summary": summary,
        "author": _author_names(article_data),
        "date": _format_date(article_data.get("datePublished")),
        "image": image,
        "body": body if _body_length(body) >= MIN_BODY_LENGTH else [],
    }


def get_article(url):
    """Downloads and extracts an article, cached for CACHE_TTL_SECONDS. Returns (article, error)."""
    cached = _cache.get(url)
    if cached and time.time() - cached["fetched_at"] < CACHE_TTL_SECONDS:
        return cached["article"], None
    try:
        response = fetch_page(url)
    except requests.exceptions.RequestException as error:
        return None, f"No se pudo obtener la nota: {error}"
    article = extract_article(response.url, response.content)
    _cache[url] = {"fetched_at": time.time(), "article": article}
    return article, None
