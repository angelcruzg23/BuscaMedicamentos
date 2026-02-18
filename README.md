# MediBusca

PoC de aplicacion web para comparar precios de medicamentos en farmacias cercanas en Colombia. Diseñada para adultos mayores con accesibilidad WCAG AA.

## Requisitos

- Python 3.9+
- API Key de Google AI Studio (Gemini)

## Instalacion local

```bash
pip install -r requirements.txt
export GEMINI_API_KEY="tu-api-key"
python main.py
```

Abrir http://localhost:8000 en el navegador.

## Deploy en PythonAnywhere

1. Crear cuenta en [pythonanywhere.com](https://www.pythonanywhere.com)

2. Abrir una consola Bash y clonar el repo:
   ```bash
   git clone https://github.com/angelcruzg23/BuscaMedicamentos.git
   ```

3. Crear virtualenv e instalar dependencias:
   ```bash
   mkvirtualenv medibusca --python=python3.10
   pip install -r ~/BuscaMedicamentos/requirements.txt
   ```

4. Ir a la pestana **Web** > **Add a new web app**:
   - Seleccionar **Manual configuration**
   - Seleccionar **Python 3.10**

5. En la seccion **Code**:
   - **Source code**: `/home/<tu-usuario>/BuscaMedicamentos`
   - **Working directory**: `/home/<tu-usuario>/BuscaMedicamentos`

6. En **Virtualenv**: `/home/<tu-usuario>/.virtualenvs/medibusca`

7. Editar el archivo **WSGI configuration file** y reemplazar TODO el contenido con:
   ```python
   import sys
   import os

   path = '/home/<tu-usuario>/BuscaMedicamentos'
   if path not in sys.path:
       sys.path.insert(0, path)

   os.environ['GEMINI_API_KEY'] = 'tu-api-key-aqui'

   from main import app
   from a2wsgi import ASGIMiddleware

   application = ASGIMiddleware(app)
   ```

8. En la seccion **Static files**:
   - URL: `/static/`
   - Directory: `/home/<tu-usuario>/BuscaMedicamentos/static`

9. Click en **Reload** (boton verde)

10. Visitar `https://<tu-usuario>.pythonanywhere.com`

## Uso

1. Escribir el nombre de un medicamento (ej: "Buscapina", "aceta", "dolex")
2. Presionar "Buscar"
3. Seleccionar el medicamento de la lista
4. Ver precios comparados en farmacias cercanas
5. Presionar "Llamar" para contactar la farmacia
