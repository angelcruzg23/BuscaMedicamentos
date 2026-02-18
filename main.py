import json
import os
import random
import re
import threading
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from google import genai
from google.genai import types
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

DATA_PATH = Path(__file__).parent / "data" / "medicines.json"
IMAGES_CACHE_PATH = Path(__file__).parent / "data" / "images_cache.json"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

medicines = []
medicine_names = []
image_cache = {}  # nombre -> url
client = None
db_lock = threading.Lock()


def _get_client():
    """Inicialización lazy del cliente Gemini (solo al primer uso)."""
    global client
    if client is None and GEMINI_API_KEY:
        try:
            client = genai.Client(api_key=GEMINI_API_KEY)
            print("Gemini conectado.")
        except Exception as e:
            print(f"Gemini no disponible: {e}")
    return client


def _init_data():
    """Carga datos al arrancar. Compatible con WSGI y ASGI."""
    global medicines, image_cache
    if not medicines:
        with open(DATA_PATH, encoding="utf-8") as f:
            medicines = json.load(f)
        if IMAGES_CACHE_PATH.exists():
            with open(IMAGES_CACHE_PATH, encoding="utf-8") as f:
                image_cache = json.load(f)
        _rebuild_names()
        print(f"MediBusca listo. {len(medicines)} medicamentos, {len(image_cache)} imágenes en cache.")


@asynccontextmanager
async def lifespan(app):
    _init_data()
    yield


def _rebuild_names():
    global medicine_names
    medicine_names = [f'{m["nombre"]} ({m["principioActivo"]})' for m in medicines]


def _next_id():
    return max((m["id"] for m in medicines), default=0) + 1


def _save_db():
    with db_lock:
        with open(DATA_PATH, "w", encoding="utf-8") as f:
            json.dump(medicines, f, ensure_ascii=False, indent=2)
    print(f"BD guardada. {len(medicines)} medicamentos.")


def _save_image_cache():
    with db_lock:
        with open(IMAGES_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(image_cache, f, ensure_ascii=False, indent=2)


app = FastAPI(title="MediBusca", lifespan=lifespan)

# Inicializar datos inmediatamente (para WSGI donde lifespan no se ejecuta)
_init_data()


# --- Prompts ---
PROMPT_LOCAL = """Eres un asistente de farmacia en Colombia. Tu UNICA tarea es identificar qué medicamento busca el usuario.

Medicamentos disponibles:
{nombres}

El usuario escribió: "{query}"

Reglas:
- Si reconoces el medicamento (aunque esté mal escrito, con tildes faltantes o letras cambiadas), responde con TODOS los nombres exactos de la lista que coincidan, separados por coma.
- Busca coincidencias por nombre comercial Y por principio activo. Ejemplo: si busca "acetaminofen", devuelve todos los que tengan ese principio activo: "Acetaminofén MK, Dolex, Dolex Gripa".
- Si el usuario busca una marca que no está en la lista pero conoces su principio activo, busca por ese principio activo en la lista.
- Si no corresponde a ninguno, responde SOLO con la palabra: NINGUNO
- No agregues explicaciones, solo los nombres exactos separados por coma, o NINGUNO."""


PROMPT_WEB = """Eres un asistente de farmacia en Colombia. Busca en internet información REAL sobre este medicamento o producto de salud.

El usuario busca: "{query}"

Busca en droguerías y farmacias colombianas (Farmatodo, Cruz Verde, Drogas La Rebaja, Colsubsidio, Locatel, Cafam, etc.) y responde ESTRICTAMENTE en este formato JSON (sin markdown, sin ```):
{{
  "encontrado": true,
  "nombre": "Nombre correcto y completo del producto",
  "principioActivo": "Principio activo o composición principal",
  "presentacion": "Presentación más común",
  "imagenUrl": "URL directa de la imagen del producto",
  "farmacias": [
    {{
      "nombre": "Nombre real de la droguería/farmacia",
      "precio": 12500,
      "disponible": true,
      "telefono": "+57XXXXXXXXXX",
      "direccion": "Dirección o zona aproximada",
      "distancia": "1.0 km"
    }}
  ]
}}

IMPORTANTE:
- Incluye entre 3 y 6 farmacias colombianas REALES.
- Precios en COP, solo números enteros.
- Teléfonos reales de farmacias en Bogotá (formato +57...). Si no encuentras el exacto, usa la línea nacional.
- Para imagenUrl: busca la URL DIRECTA de la foto del empaque del producto en sitios de farmacias (farmatodo.com.co, cruzverde.com.co, etc.). La URL debe apuntar directamente a un archivo de imagen (.jpg, .png, .webp). Si no la encuentras, pon "".
- Si no encuentras nada de salud/farmacia, responde: {{"encontrado": false}}"""


PROMPT_IMAGE = """Busca la imagen del medicamento "{nombre}" en farmacias colombianas.
Responde SOLO con la URL directa de la imagen (https://...). Sin texto adicional. Si no hay, responde NONE."""


# --- Gemini functions ---
async def ask_gemini_local(query: str) -> list[str] | None:
    c = _get_client()
    if not c:
        return None
    prompt = PROMPT_LOCAL.format(
        nombres="\n".join(f"- {n}" for n in medicine_names),
        query=query,
    )
    try:
        response = c.models.generate_content(model="gemini-2.0-flash", contents=prompt)
        answer = response.text.strip()
        print(f"Gemini local: '{query}' → '{answer}'")
        if answer == "NINGUNO":
            return None
        return [name.strip() for name in answer.split(",")]
    except Exception as e:
        print(f"Error Gemini local: {e}")
        return None


async def ask_gemini_web(query: str) -> dict | None:
    c = _get_client()
    if not c:
        return None
    prompt = PROMPT_WEB.format(query=query)
    try:
        response = c.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
            ),
        )
        answer = response.text.strip()
        print(f"Gemini web: '{query}' → '{answer[:200]}...'")
        if answer.startswith("```"):
            answer = answer.split("\n", 1)[1]
            answer = answer.rsplit("```", 1)[0].strip()
        data = json.loads(answer)
        if data.get("encontrado") and data.get("farmacias"):
            return data
        return None
    except Exception as e:
        print(f"Error Gemini web: {e}")
        return None


def _extract_image_url(text: str) -> str | None:
    """Extrae la primera URL de imagen válida de un texto."""
    urls = re.findall(r'https?://[^\s"\'<>\)]+', text)
    for url in urls:
        url = url.rstrip('.,;:)]}')
        if any(ext in url.lower() for ext in ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif']):
            return url
    return None


async def search_product_image(nombre: str) -> str | None:
    """Busca imagen del producto en Google Images scrapeando resultados."""
    query = f"{nombre} medicamento colombia farmacia empaque"
    search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}&tbm=isch&hl=es"
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "es-CO,es;q=0.9",
    }
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=10) as http:
            resp = await http.get(search_url, headers=headers)
            if resp.status_code != 200:
                print(f"Google Images HTTP {resp.status_code} para '{nombre}'")
                return None
            # Extraer URLs de imágenes del HTML de Google Images
            # Google embeds image URLs in various formats
            text = resp.text
            # Buscar URLs de imágenes reales (no thumbnails de Google)
            img_urls = re.findall(r'\["(https?://[^"]+\.(?:jpg|jpeg|png|webp)(?:\?[^"]*)?)"', text)
            # Filtrar thumbnails de Google y URLs internas
            for url in img_urls:
                if 'gstatic.com' in url or 'google.com' in url or 'googleapis.com' in url:
                    continue
                if len(url) > 30:
                    print(f"Google Images encontró: '{url[:100]}'")
                    return url
            # Alternativa: buscar en data-src o src de las imágenes
            img_urls2 = re.findall(r'(?:data-src|src)="(https?://[^"]+)"', text)
            for url in img_urls2:
                if any(ext in url.lower() for ext in ['.jpg', '.jpeg', '.png', '.webp']):
                    if 'gstatic.com' not in url and 'google.com' not in url:
                        print(f"Google Images alt encontró: '{url[:100]}'")
                        return url
            print(f"Google Images: no se encontraron imágenes para '{nombre}'")
            return None
    except Exception as e:
        print(f"Error Google Images: {e}")
        return None


async def ask_gemini_image(nombre: str) -> str | None:
    """Busca la URL de imagen real del producto. Primero Google Images, luego Gemini."""
    # Método 1: Google Images directo
    url = await search_product_image(nombre)
    if url:
        return url

    # Método 2: Gemini con Google Search como fallback
    c = _get_client()
    if not c:
        return None
    prompt = PROMPT_IMAGE.format(nombre=nombre)
    try:
        response = c.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
            ),
        )
        answer = response.text.strip()
        print(f"Gemini imagen: '{nombre}' → '{answer[:200]}'")
        url = _extract_image_url(answer)
        if url:
            return url
        return None
    except Exception as e:
        print(f"Error Gemini imagen: {e}")
        return None


# --- DB helpers ---
def save_web_result_to_db(web_data: dict) -> dict:
    farmacias = web_data.get("farmacias", [])
    base_lat, base_lng = 4.6482, -74.0850

    for i, f in enumerate(farmacias):
        f.setdefault("disponible", True)
        f.setdefault("distancia", f"{0.5 + i * 0.4:.1f} km")
        f.setdefault("telefono", "+5716017000")
        f["precio"] = int(f.get("precio", 0))
        if "lat" not in f:
            f["lat"] = base_lat + random.uniform(-0.015, 0.015)
        if "lng" not in f:
            f["lng"] = base_lng + random.uniform(-0.015, 0.015)

    precios_disponibles = [f["precio"] for f in farmacias if f.get("disponible") and f["precio"] > 0]
    precio_min = min(precios_disponibles) if precios_disponibles else 0

    nombre = web_data["nombre"]

    # Guardar imagen en cache si viene
    imagen_url = web_data.get("imagenUrl", "")
    if imagen_url and imagen_url.startswith("http"):
        image_cache[nombre] = imagen_url
        _save_image_cache()

    new_med = {
        "id": _next_id(),
        "nombre": nombre,
        "principioActivo": web_data.get("principioActivo", ""),
        "presentacion": web_data.get("presentacion", ""),
        "imagen": f"/api/imagen/{urllib.parse.quote(nombre)}",
        "precioMinimo": precio_min,
        "farmacias": farmacias,
        "origen": "web",
    }

    medicines.append(new_med)
    _rebuild_names()
    _save_db()
    return new_med


def local_search(query: str) -> list:
    q = query.lower()
    return [m for m in medicines if q in m["nombre"].lower() or q in m["principioActivo"].lower()]


def _to_suggestion(m: dict) -> dict:
    return {
        "id": m["id"],
        "nombre": m["nombre"],
        "principioActivo": m["principioActivo"],
        "presentacion": m["presentacion"],
        "imagen": f"/api/imagen/{urllib.parse.quote(m['nombre'])}",
        "precioMinimo": m["precioMinimo"],
    }


# --- API endpoints ---
@app.get("/api/medicines")
async def search_medicines(q: str = Query("", min_length=0)):
    if not q.strip():
        return {"results": [], "interpreted": None}

    query = q.strip()

    # 1. Búsqueda local directa
    local = local_search(query)
    if local:
        return {"results": [_to_suggestion(m) for m in local], "interpreted": None}

    # 2. Gemini corrige nombre → busca en local
    corrected_names = await ask_gemini_local(query)
    if corrected_names:
        results = []
        for name in corrected_names:
            results.extend(local_search(name))
        if results:
            seen = set()
            unique = []
            for m in results:
                if m["id"] not in seen:
                    seen.add(m["id"])
                    unique.append(m)
            return {"results": [_to_suggestion(m) for m in unique], "interpreted": ", ".join(corrected_names)}

    # 3. No está en local → buscar en internet → guardar en BD
    web_data = await ask_gemini_web(query)
    if web_data:
        new_med = save_web_result_to_db(web_data)
        return {"results": [_to_suggestion(new_med)], "interpreted": new_med["nombre"]}

    return {"results": [], "interpreted": None}


@app.get("/api/medicines/{medicine_id}")
def get_medicine_detail(medicine_id: int):
    for m in medicines:
        if m["id"] == medicine_id:
            return m
    return {"error": "No encontrado"}


@app.get("/api/imagen/{nombre}")
async def get_medicine_image(nombre: str):
    """Devuelve la imagen real del producto. Busca en cache, luego en internet."""
    nombre = urllib.parse.unquote(nombre)

    # 1. Check cache
    if nombre in image_cache and image_cache[nombre]:
        return RedirectResponse(url=image_cache[nombre], status_code=302)

    # 2. Buscar en internet con Gemini
    url = await ask_gemini_image(nombre)
    if url:
        image_cache[nombre] = url
        _save_image_cache()
        return RedirectResponse(url=url, status_code=302)

    # 3. Fallback: SVG generado
    image_cache[nombre] = ""  # Marca como buscado para no repetir
    _save_image_cache()
    return _generate_svg(nombre)


def _generate_svg(nombre: str) -> Response:
    """Genera SVG placeholder con el nombre del medicamento."""
    colors = ["#1B5E20", "#0D47A1", "#B71C1C", "#E65100", "#4A148C", "#006064", "#33691E", "#880E4F"]
    import hashlib
    color = colors[int(hashlib.md5(nombre.encode()).hexdigest(), 16) % len(colors)]

    words = nombre.split()
    lines, current = [], ""
    for w in words:
        if len(current + " " + w) > 14 and current:
            lines.append(current)
            current = w
        else:
            current = (current + " " + w).strip()
    if current:
        lines.append(current)

    max_len = max((len(l) for l in lines), default=1)
    fs = 22 if max_len <= 8 else (18 if max_len <= 12 else 14)

    y_start = 115 - (len(lines) * (fs + 2)) // 2
    texts = "".join(
        f'<text x="80" y="{y_start + i * (fs + 4)}" text-anchor="middle" '
        f'font-family="sans-serif" font-size="{fs}" font-weight="bold" fill="{color}">{line}</text>'
        for i, line in enumerate(lines)
    )

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 160" width="160" height="160">
  <rect width="160" height="160" rx="20" fill="#E8F5E9"/>
  <rect x="40" y="12" width="80" height="60" rx="10" fill="{color}" opacity="0.15"/>
  <rect x="50" y="18" width="60" height="48" rx="8" fill="{color}" opacity="0.3"/>
  <circle cx="80" cy="38" r="14" fill="{color}" opacity="0.7"/>
  <line x1="73" y1="38" x2="87" y2="38" stroke="#fff" stroke-width="3" stroke-linecap="round"/>
  <line x1="80" y1="31" x2="80" y2="45" stroke="#fff" stroke-width="3" stroke-linecap="round"/>
  {texts}
</svg>'''
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
