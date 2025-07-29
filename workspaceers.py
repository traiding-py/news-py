import requests
from bs4 import BeautifulSoup
def get_html_without_javascript(url):
  try:

    response = requests.get(url)
    response.raise_for_status()  # Lanza una excepción si la respuesta no es 200 OK

    soup = BeautifulSoup(response.content, 'html.parser')

    # Elimina las etiquetas <script> para evitar la ejecución de JavaScript
    for script in soup(['script']):
      script.extract()

    return str(soup)

  except requests.exceptions.RequestException as e:
    print(f"Error al realizar la solicitud: {e}")
    return None


def get_html_with_javascript(url):
  try:

    response = requests.get(url)
    response.raise_for_status()  # Lanza una excepción si la respuesta no es 200 OK
    soup = BeautifulSoup(response.content, 'html.parser')
    return str(soup)

  except requests.exceptions.RequestException as e:
    print(f"Error al realizar la solicitud: {e}")
    return None


def post_html_without_javascript_with_token(url):
  token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6ImFsZWphbmRybyB2YXpxdWV6IiwiZG5pIjoiMTIzMjEzMTMyNDIiLCJpYXQiOjE1MTYyMzkwMjJ9.F5A1Q3aofW_sW0Thu1AArT_cHojKdsajQKTxi5OzAcU"
  try:
    headers = {
      "Authorization": f"Bearer {token}",
      "Content-Type": "application/json",
      "User-Agent": "PostmanRuntime/7.37.3"
    }
    data = {}
    response = requests.post(url, headers=headers, json=data)
    response.raise_for_status()  # Lanza una excepción si la respuesta no es 200 OK

    soup = BeautifulSoup(response.content, 'html.parser')

    # Elimina las etiquetas <script> para evitar la ejecución de JavaScript
    for script in soup(['script']):
      script.extract()

    return str(soup)

  except requests.exceptions.RequestException as e:
    print(f"Error al realizar la solicitud: {e}")
    return None


def post_html_without_javascript(url):
  try:

    response = requests.post(url)
    response.raise_for_status()  # Lanza una excepción si la respuesta no es 200 OK

    soup = BeautifulSoup(response.content, 'html.parser')

    # Elimina las etiquetas <script> para evitar la ejecución de JavaScript
    for script in soup(['script']):
      script.extract()

    return str(soup)

  except requests.exceptions.RequestException as e:
    print(f"Error al realizar la solicitud: {e}")
    return None



# A dictionary to map method names (strings from config) to the actual functions
METHOD_MAP = {
    "get_html_without_javascript": get_html_without_javascript,
    "post_html_without_javascript_with_token": post_html_without_javascript_with_token,
    "post_html_without_javascript": post_html_without_javascript,
    "get_html_with_javascript": get_html_with_javascript
    # Add other methods here:
    # "another_method": another_method,
    # "yet_another_method": yet_another_method,
}

# Optional: You might want a default method if none is specified
DEFAULT_METHOD = "get_html_without_javascript"