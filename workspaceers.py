import requests
from bs4 import BeautifulSoup

from news_extractor import BROWSER_HEADERS, REQUEST_TIMEOUT_SECONDS


def _to_html(response, remove_scripts):
  """Parses the response, optionally removes <script> tags and adds a <base> tag so
  relative CSS, images and links keep working when the page is shown inside an iframe."""
  soup = BeautifulSoup(response.content, 'html.parser')

  if remove_scripts:
    # Elimina las etiquetas <script> para evitar la ejecución de JavaScript
    for script in soup(['script']):
      script.extract()

  if soup.head is not None and soup.head.find('base') is None:
    base_tag = soup.new_tag('base', href=response.url)
    soup.head.insert(0, base_tag)

  return str(soup)


def _error_html(url, error):
  print(f"Error al realizar la solicitud: {error}")
  return f"<html><body>Error al obtener {url}: {error}</body></html>"


def get_html_without_javascript(url):
  try:
    response = requests.get(url, headers=BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()  # Lanza una excepción si la respuesta no es 200 OK
    return _to_html(response, remove_scripts=True)
  except requests.exceptions.RequestException as e:
    return _error_html(url, e)


def get_html_with_javascript(url):
  try:
    response = requests.get(url, headers=BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()  # Lanza una excepción si la respuesta no es 200 OK
    return _to_html(response, remove_scripts=False)
  except requests.exceptions.RequestException as e:
    return _error_html(url, e)


def post_html_without_javascript_with_token(url):
  # El sitio bloquea (403) los POST con User-Agent de Postman; se usa GET con headers de navegador.
  return get_html_without_javascript(url)


def post_html_without_javascript(url):
  try:
    response = requests.post(url, headers=BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
    if response.status_code >= 400:
      # Muchos sitios no aceptan POST en la portada: se reintenta con GET.
      response = requests.get(url, headers=BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()  # Lanza una excepción si la respuesta no es 200 OK
    return _to_html(response, remove_scripts=True)
  except requests.exceptions.RequestException as e:
    return _error_html(url, e)


# A dictionary to map method names (strings from config) to the actual functions
METHOD_MAP = {
    "get_html_without_javascript": get_html_without_javascript,
    "post_html_without_javascript_with_token": post_html_without_javascript_with_token,
    "post_html_without_javascript": post_html_without_javascript,
    "get_html_with_javascript": get_html_with_javascript
}

# Optional: You might want a default method if none is specified
DEFAULT_METHOD = "get_html_without_javascript"
