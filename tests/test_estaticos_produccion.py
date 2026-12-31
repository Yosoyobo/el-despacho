"""Los estáticos con el storage de PRODUCCIÓN, en los tres proyectos.

Con el manifest, un `{% static %}` a un archivo que no existe es un 500 al pintar
la página, y un `url()` roto dentro de un CSS tumba el `collectstatic` del arranque.
La suite usa el storage simple y no ve ninguno de los dos. Aquí se corre el
`collectstatic` real con los settings reales y se resuelve cada estático.
"""

import pytest

from tests._proyectos import PROYECTOS, correr

GUION = r'''
import json, re, sys
from pathlib import Path

import django
from django.conf import settings

raiz, extra = Path(sys.argv[1]), Path(sys.argv[2])
# `css/tailwind.css` lo compila el Dockerfile: no está en el repo.
(extra / "css").mkdir(parents=True)
(extra / "css/tailwind.css").write_text("body{color:red}")
settings.STATIC_ROOT = raiz
settings.STATICFILES_DIRS = [*settings.STATICFILES_DIRS, extra]
django.setup()

from django.core.management import call_command
from django.template.utils import get_app_template_dirs
from django.templatetags.static import static
from django.test import Client

call_command("collectstatic", interactive=False, verbosity=0)
fallas = []


def existe(url, donde):
    if not (raiz / url.removeprefix("/static/")).is_file():
        fallas.append(f"{donde}: {url} no está en STATIC_ROOT")


# 1. Todos los {% static %} de las plantillas que este proyecto puede pintar.
vistos = 0
for carpeta in [*settings.TEMPLATES[0]["DIRS"], *get_app_template_dirs("templates")]:
    if "site-packages" in str(carpeta):
        continue
    for ruta in Path(carpeta).rglob("*.*"):
        texto = ruta.read_text(errors="ignore")
        texto = re.sub(r"{%\s*comment.*?endcomment\s*%}|{#.*?#}", "", texto, flags=re.S)
        for arg in re.findall(r"{%\s*static\s+(.*?)\s*%}", texto):
            literal = re.fullmatch(r"""(['"])([^'"]+)\1(\s+as\s+\w+)?""", arg)
            if not literal:
                fallas.append(f"{ruta}: {{% static {arg} %}} es dinámico; agrégalo a esta prueba")
                continue
            vistos += 1
            try:
                static(literal[2])
            except ValueError as e:
                fallas.append(f"{ruta}: {e}")
        for resto in re.findall(r"{%\s*get_static_prefix\s*%}([^\"' ]+)", texto):
            existe(resto, ruta)
assert vistos, "no se encontró ningún {% static %}"

# 2. Los que se arman en Python: service worker, página sin conexión, fuentes de los PDF.
from interfono.offline_view import offline
from interfono.sw_js import _cabecera

precache = json.loads(re.search(r"DESPACHO_PRECACHE = (\[.*?\]);", _cabecera())[1])
for url in precache:
    if url.startswith("/static/"):
        existe(url, "service worker")
if not re.search(r"css/tailwind\.[0-9a-f]{12}\.css", " ".join(precache)):
    fallas.append("el service worker no guarda el CSS con huella")
logo = re.search(r'class="logo" src="([^"]*)"', offline(None).content.decode())[1]
if logo:
    existe(logo, "página sin conexión")

from django.apps import apps
from imprenta.esquema import FUENTES

if apps.is_installed("imprenta"):
    for datos in FUENTES.values():
        for archivo in (datos[2] or {}).values():
            existe(static(f"imprenta/fuentes/{archivo}"), "fuentes")

# 3. Las rutas /static/ escritas a mano en el JS propio y en el manifest PWA (sus íconos).
for ruta in Path(settings.BASE_DIR, "static").rglob("*"):
    if ruta.suffix in {".js", ".json", ".webmanifest"} and "vendor" not in ruta.parts:
        for url in re.findall(r"""["'](/static/[^"']+\.\w+)["']""", ruta.read_text()):
            existe(url, ruta.name)

# 4. WhiteNoise entrega el archivo con huella, y para siempre.
r = Client().get(static("css/tailwind.css"))
if r.status_code != 200 or "immutable" not in r.headers.get("Cache-Control", ""):
    fallas.append(f"WhiteNoise: {r.status_code} {r.headers}")

print("\n".join(fallas))
sys.exit(bool(fallas))
'''


@pytest.mark.parametrize("proyecto", PROYECTOS)
def test_todos_los_estaticos_existen(proyecto, tmp_path):
    r = correr(proyecto, "-c", GUION, str(tmp_path / "root"), str(tmp_path / "extra"))
    assert r.returncode == 0, f"{proyecto}\n{r.stdout}\n{r.stderr[-3000:]}"
