"""Extracts a clean list of news items (title, link, image, summary) from newspaper home pages."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
}

REQUEST_TIMEOUT_SECONDS = 15
CACHE_TTL_SECONDS = 300
MIN_TITLE_LENGTH = 20
MIN_SUMMARY_LENGTH = 40
MAX_ANCESTOR_LEVELS = 4

_cache = {}


def fetch_page(url):
    """Downloads a page using browser-like headers. Raises on HTTP errors."""
    response = requests.get(url, headers=BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response


def _same_site(base_url, link_url):
    base_host = urlparse(base_url).netloc.replace("www.", "")
    link_host = urlparse(link_url).netloc.replace("www.", "")
    return link_host == base_host or link_host.endswith("." + base_host)


def _is_article_link(base_url, link_url, excluded_sections=()):
    """Article links live on the same site, have a meaningful path (not the home or a section)
    and do not belong to an excluded section (e.g. other countries' editions)."""
    if not link_url.startswith("http") or not _same_site(base_url, link_url):
        return False
    path = urlparse(link_url).path.strip("/")
    if path.split("/")[0].lower() in excluded_sections:
        return False
    return len(path) > 15 and "-" in path


def _find_container(heading):
    """Returns the closest <article> ancestor, or the closest ancestor that contains a link."""
    article = heading.find_parent("article")
    if article is not None:
        return article
    node = heading
    for _ in range(MAX_ANCESTOR_LEVELS):
        node = node.parent
        if node is None or node.name in ("body", "html"):
            break
        if node.find("a", href=True):
            return node
    return heading.parent


def _links_of_container(container):
    """Links that belong to the container itself (skips nested <article> blocks such as 'related' lists)."""
    for anchor in container.find_all("a", href=True):
        if container.name == "article" and anchor.find_parent("article") is not container:
            continue
        yield anchor


def _find_link(base_url, heading, container, excluded_sections):
    anchor = heading.find("a", href=True) or heading.find_parent("a", href=True)
    if anchor is not None:
        link_url = urljoin(base_url, anchor["href"])
        if _is_article_link(base_url, link_url, excluded_sections):
            return link_url
        # The title points to an excluded section: skip the whole news item.
        if _is_article_link(base_url, link_url):
            return None
    candidates = [urljoin(base_url, a["href"]) for a in _links_of_container(container)]
    candidates = [url for url in candidates if _is_article_link(base_url, url, excluded_sections)]
    if not candidates:
        return None
    # The main link is usually repeated (image + title); otherwise take the last one.
    for url in candidates:
        if candidates.count(url) > 1:
            return url
    return candidates[-1]


def _image_url_from_srcset(srcset):
    entries = [entry.strip().split(" ")[0] for entry in srcset.split(",") if entry.strip()]
    return entries[-1] if entries else None


def _find_image(base_url, container):
    for image in container.find_all(["img", "source"]):
        if container.name == "article" and image.find_parent("article") is not container:
            continue
        for attribute in ("data-src", "data-lazy-src", "src"):
            value = image.get(attribute)
            if value and not value.startswith("data:"):
                return urljoin(base_url, value)
        for attribute in ("data-srcset", "srcset"):
            value = image.get(attribute)
            if value:
                image_url = _image_url_from_srcset(value)
                if image_url and not image_url.startswith("data:"):
                    return urljoin(base_url, image_url)
    return None


def _find_summary(container, title):
    for paragraph in container.find_all("p"):
        if container.name == "article" and paragraph.find_parent("article") is not container:
            continue
        text = _clean_text(paragraph.get_text(" ", strip=True))
        if len(text) >= MIN_SUMMARY_LENGTH and text != title:
            return text
    return None


def _clean_text(text):
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+([.,:;])", r"\1", text)


def extract_news(base_url, html, excluded_sections=()):
    """Parses a home page and returns a de-duplicated list of news dicts.
    Links whose first path segment is in excluded_sections are ignored."""
    excluded_sections = {section.strip("/").lower() for section in excluded_sections}
    soup = BeautifulSoup(html, "html.parser")
    for unwanted in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        unwanted.decompose()

    news_items = []
    seen_links = set()
    for heading in soup.find_all(["h1", "h2", "h3", "h4"]):
        title = _clean_text(heading.get_text(" ", strip=True))
        if len(title) < MIN_TITLE_LENGTH:
            continue
        container = _find_container(heading)
        link_url = _find_link(base_url, heading, container, excluded_sections)
        if not link_url or link_url in seen_links:
            continue
        seen_links.add(link_url)
        news_items.append({
            "title": title,
            "url": link_url,
            "image": _find_image(base_url, container),
            "summary": _find_summary(container, title),
        })
    return news_items


def get_news(source):
    """Returns {'name', 'url', 'news', 'error'} for a configured source, cached for CACHE_TTL_SECONDS."""
    url = source["url"]
    cached = _cache.get(url)
    if cached and time.time() - cached["fetched_at"] < CACHE_TTL_SECONDS:
        return cached["result"]

    result = {"name": source["name"], "url": url, "news": [], "error": None}
    try:
        response = fetch_page(url)
        result["news"] = extract_news(response.url, response.content, source.get("exclude_paths", ()))
        if not result["news"]:
            result["error"] = f"No se encontraron noticias en la portada ({response.url})."
    except requests.exceptions.RequestException as error:
        result["error"] = f"No se pudo obtener la portada: {error}"

    if not result["error"]:
        _cache[url] = {"fetched_at": time.time(), "result": result}
    return result


def get_all_news(sources):
    """Fetches every source in parallel, keeping the configured order."""
    if not sources:
        return []
    with ThreadPoolExecutor(max_workers=len(sources)) as executor:
        return list(executor.map(get_news, sources))
