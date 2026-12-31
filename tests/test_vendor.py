"""htmx, ApexCharts y Leaflet salen de `static/vendor/`, no de un CDN.

Con un CDN, una caída de unpkg (o del internet de la oficina) deja las pantallas
sin menús, sin guardar y sin mapas aunque el servidor esté bien.
"""

import hashlib
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
APPS = ("el-taller", "la-gerencia", "la-recepcion")

# Huella de los archivos tal como los publica npm. Subir de versión = cambiarla.
HUELLAS = {
    "htmx/htmx.min.js": "d6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717",  # 2.0.11
    # 3.54.1 es MIT. La 8 tiene licencia de pago según ingresos: no subir (Oscar, 2026-12-30).
    "apexcharts/apexcharts.min.js": "56fb1229fe77c8cc66f31ea125bea9ed37a3840c97b66a23e44c851cff717b2b",
    "leaflet/leaflet.js": "db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a",  # 1.9.4
}


@pytest.mark.parametrize("app", APPS)
def test_las_librerias_son_la_version_fijada(app):
    esperadas = ["htmx/htmx.min.js"] if app == "la-recepcion" else list(HUELLAS)
    for rel in esperadas:
        datos = (RAIZ / app / "static/vendor" / rel).read_bytes()
        assert hashlib.sha256(datos).hexdigest() == HUELLAS[rel], f"{app}: {rel}"


@pytest.mark.parametrize("app", APPS[:2])
def test_leaflet_trae_todas_sus_imagenes(app):
    carpeta = RAIZ / app / "static/vendor/leaflet"
    imagenes = set(re.findall(r"url\((images/[^)]+)\)", (carpeta / "leaflet.css").read_text()))
    # Las que pide el JS por nombre (el pin, su sombra y las de pantalla retina).
    imagenes |= {"images/marker-icon.png", "images/marker-icon-2x.png", "images/marker-shadow.png"}
    faltan = [i for i in imagenes if not (carpeta / i).is_file()]
    assert not faltan


def test_nadie_las_pide_a_un_cdn():
    culpables = [
        str(ruta.relative_to(RAIZ))
        for app in APPS
        for patron in ("*.html", "*.js")
        for ruta in (RAIZ / app).rglob(patron)
        if not {"vendor", "staticfiles", "node_modules"} & set(ruta.parts)
        and re.search(r"https?://[^\"' ]*(htmx\.org|apexcharts|leaflet)@", ruta.read_text(errors="ignore"))
    ]
    assert not culpables
