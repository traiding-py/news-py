import requests
from flask import Flask, render_template, request, redirect, url_for, Response
import json
import os
from urllib.parse import urlparse
from workspaceers import METHOD_MAP, DEFAULT_METHOD
from news_extractor import get_all_news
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


@app.route('/')
def news():
    """Displays the news of every configured newspaper in a clean, uniform layout."""
    all_links = config_data.get("links", [])
    if not all_links:
        return "Configuration file not found or empty. Please create/check config.json and ensure it has a 'links' list.", 500

    sources = get_all_news(all_links)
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


@app.route('/navegador')
def index():
    """Displays the navigation page with initial iframes and other links."""
    initial_count = config_data.get("initial_display_count", 0)
    all_links = config_data.get("links", [])

    initial_links = all_links[:initial_count]
    other_links = all_links[initial_count:]

    if not all_links:
         return "Configuration file not found or empty. Please create/check config.json and ensure it has a 'links' list.", 500

    # Pass the Flask route name for iframe content to JS for easy URL generation
    iframe_content_url_base = url_for('iframe_content')

    return render_template('index.html',
                           initial_links=initial_links,
                           other_links=other_links,
                           iframe_content_url_base=iframe_content_url_base)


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