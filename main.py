import re
import time

import requests
from flask import Flask, render_template, request, redirect, url_for, Response
import json
import os
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from workspaceers import METHOD_MAP, DEFAULT_METHOD
from news_extractor import get_all_news, BROWSER_HEADERS, REQUEST_TIMEOUT_SECONDS
from article_extractor import get_article

app = Flask(__name__)

CONFIG_FILE = 'config.json'
config_data = {
    "initial_display_count": 0,
    "links": []
}

def load_config():
    """Loads configuration from the JSON file."""
    global config_data
    if not os.path.exists(CONFIG_FILE):
        print(f"Configuration file not found: {CONFIG_FILE}")
        return

    try:
        with open(CONFIG_FILE, 'r') as f:
            loaded_data = json.load(f)
            # Handle cases where config is a list directly (old format)
            if isinstance(loaded_data, list):
                 config_data["links"] = loaded_data
                 config_data["initial_display_count"] = 0 # Default if not specified
            else: # New format with count and links key
                config_data = loaded_data

    except json.JSONDecodeError:
        print(f"Error decoding JSON from {CONFIG_FILE}. Please check the file format.")
    except Exception as e:
        print(f"An unexpected error occurred while loading config: {e}")

# Load configuration when the application starts
load_config()

def _host(url):
    return urlparse(url).netloc.lower().replace("www.", "")


def configured_hosts():
    return {_host(link["url"]) for link in config_data.get("links", []) if link.get("url")}


def is_configured_site(url):
    """Only articles of the configured newspapers can be loaded in reader mode."""
    host = _host(url)
    return any(host == allowed or host.endswith("." + allowed) for allowed in configured_hosts())


EDITIONS_COOKIE = 'editions'
EDITIONS_COOKIE_MAX_AGE_SECONDS = 365 * 24 * 3600


def selected_editions():
    """Edition chosen by the user for each newspaper: {newspaper name: edition code}, read from a cookie."""
    try:
        editions = json.loads(request.cookies.get(EDITIONS_COOKIE, '{}'))
    except ValueError:
        return {}
    return editions if isinstance(editions, dict) else {}


def apply_edition(link, editions):
    """Returns the link pointing to the chosen edition (the first one is the default).
    Newspapers without 'editions' in config.json are returned unchanged."""
    available = link.get("editions")
    if not available:
        return dict(link)
    chosen_code = editions.get(link["name"])
    edition = next((item for item in available if item["code"] == chosen_code), available[0])
    resolved = dict(link, url=edition["url"], edition=edition)
    resolved["exclude_paths"] = edition.get("exclude_paths", [])
    return resolved


def resolved_links():
    editions = selected_editions()
    return [apply_edition(link, editions) for link in config_data.get("links", [])]


@app.route('/edicion')
def change_edition():
    """Changes the edition (country) of a newspaper and remembers it in a cookie."""
    newspaper = request.args.get('diario', '')
    code = request.args.get('edicion', '')
    link = next((item for item in config_data.get("links", []) if item["name"] == newspaper), None)
    valid_codes = {edition["code"] for edition in (link or {}).get("editions", [])}

    next_page = request.args.get('volver', '')
    if not next_page.startswith('/') or next_page.startswith('//'):
        next_page = url_for('news')
    response = redirect(next_page)
    if code in valid_codes:
        editions = selected_editions()
        editions[newspaper] = code
        response.set_cookie(EDITIONS_COOKIE, json.dumps(editions), max_age=EDITIONS_COOKIE_MAX_AGE_SECONDS,
                            samesite='Lax')
    return response


@app.route('/')
def news():
    """Displays the news of every configured newspaper in a clean, uniform layout."""
    all_links = resolved_links()
    if not all_links:
        return "Configuration file not found or empty. Please create/check config.json and ensure it has a 'links' list.", 500

    # Copies: get_news returns cached dicts shared between requests.
    sources = [
        dict(source, editions=link.get("editions", []), edition=link.get("edition"))
        for source, link in zip(get_all_news(all_links), all_links)
    ]
    total_news = sum(len(source["news"]) for source in sources)
    return render_template('news.html', sources=sources, total_news=total_news,
                           allowed_hosts=sorted(configured_hosts()))


@app.route('/nota')
def article():
    """Returns a news article in reader mode as an HTML fragment, shown inside the news page."""
    url = request.args.get('url')
    if not url or not url.startswith('http'):
        return "<p class=\"error\">Falta la URL de la nota.</p>", 400
    if not is_configured_site(url):
        return "<p class=\"error\">La nota no pertenece a ninguno de los diarios configurados.</p>", 400

    article_data, error = get_article(url)
    return render_template('article.html', article=article_data, error=error, url=url)


FRAMING_CACHE_TTL_SECONDS = 3600
_framing_cache = {}


def allows_framing(url):
    """True if the site can be shown inside an iframe of another site (no X-Frame-Options
    and no restrictive CSP frame-ancestors). Cached for FRAMING_CACHE_TTL_SECONDS."""
    cached = _framing_cache.get(url)
    if cached and time.time() - cached["checked_at"] < FRAMING_CACHE_TTL_SECONDS:
        return cached["allowed"]

    try:
        response = requests.get(url, headers=BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS, stream=True)
        response.close()
    except requests.exceptions.RequestException:
        return True  # Unknown: let the browser try.

    frame_options = response.headers.get("X-Frame-Options", "").lower()
    csp = response.headers.get("Content-Security-Policy", "")
    frame_ancestors = re.search(r"frame-ancestors([^;]*)", csp, re.IGNORECASE)
    allowed = not frame_options and (frame_ancestors is None or "*" in frame_ancestors.group(1).split())
    _framing_cache[url] = {"checked_at": time.time(), "allowed": allowed}
    return allowed


@app.route('/navegador')
def index():
    """Shows the real front page of every configured newspaper, exactly as the site renders it."""
    all_links = resolved_links()
    if not all_links:
         return "Configuration file not found or empty. Please create/check config.json and ensure it has a 'links' list.", 500

    with ThreadPoolExecutor(max_workers=len(all_links)) as executor:
        framing = list(executor.map(allows_framing, [link["url"] for link in all_links]))
    front_pages = [
        {"name": link["name"], "url": link["url"], "embeddable": embeddable}
        for link, embeddable in zip(all_links, framing)
    ]
    return render_template('index.html', front_pages=front_pages)


@app.route('/iframe_content')
def iframe_content():
    """
    Fetches HTML content for a given URL using the specified method
    and returns it directly to be displayed in an iframe.
    """
    url = request.args.get('url')
    method_name = request.args.get('method', DEFAULT_METHOD) # Use default if method is missing

    if not url:
        # Return an empty or error message HTML for the iframe
        return "<html><body>Error: 'url' parameter is missing for iframe content.</body></html>", 400, {'Content-Type': 'text/html'}

    # Get the function from the METHOD_MAP
    fetch_method = METHOD_MAP.get(method_name)

    if not fetch_method:
        return f"<html><body>Error: Unknown method specified for iframe: '{method_name}'.</body></html>", 400, {'Content-Type': 'text/html'}

    # Call the fetching function
    html_output = fetch_method(url)

    # Return the raw HTML output. Set mimetype to text/html so the browser renders it.
    # We don't want Flask to escape or wrap this in a template.
    return Response(html_output, mimetype='text/html')

# Keep the /fetch route if you still want the option to see raw source text
@app.route('/fetch')
def fetch_url_raw():
    """
    Fetches content for a given URL using the specified method
    and displays the raw HTML output as text (like in the previous version).
    """
    url = request.args.get('url')
    method_name = request.args.get('method', DEFAULT_METHOD)

    if not url:
        return "Error: Missing URL parameter.", 400

    fetch_method = METHOD_MAP.get(method_name)

    if not fetch_method:
        return f"Error: Unknown method '{method_name}'.", 400

    html_output = fetch_method(url)

    # Display the output using the result template (which escapes it)
    return render_template('result.html',
                           url=url,
                           method=method_name,
                           html_output=html_output)

if __name__ == '__main__':
    os.makedirs('templates', exist_ok=True)
    app.run(debug=True)