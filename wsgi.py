"""
WSGI entry point for PythonAnywhere.

Copy the content of this file into the WSGI configuration file that
PythonAnywhere generates at:
  /var/www/<username>_pythonanywhere_com_wsgi.py

Replace <username> with your PythonAnywhere username.
"""
import sys
import os

# Path to the project
path = '/home/<username>/BuscaMedicamentos'
if path not in sys.path:
    sys.path.insert(0, path)

# Environment variables
os.environ['GEMINI_API_KEY'] = '<tu-api-key-aqui>'

# Import FastAPI app and wrap for WSGI
from main import app
from a2wsgi import ASGIMiddleware

application = ASGIMiddleware(app)
