import requests
from flask import Flask, render_template, request, redirect, url_for, Response
import json
import os
from workspaceers import METHOD_MAP, DEFAULT_METHOD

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

@app.route('/')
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

@app.route('/fetch_url')
def fetch_get_method(url):
    try:
        custom_headers_get = {
            "method": "get_html_without_javascript ",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8"
        }
        response = requests.get(url, timeout=10, headers=custom_headers_get) # Added a timeout for better practice
        response.raise_for_status() # Raises HTTPError for bad responses (4xx or 5xx)
        return response.text
    except requests.exceptions.RequestException as e:
        return f"<html><body>Error fetching URL: {e}<br>Could not retrieve content from {url}.</body></html>"



if __name__ == '__main__':
    os.makedirs('templates', exist_ok=True)
    app.run(debug=True)