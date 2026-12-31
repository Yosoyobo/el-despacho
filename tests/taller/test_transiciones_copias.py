"""Candados de texto de las transiciones. Van aparte de `test_transiciones.py`: pytest-django
deja al final los archivos que vacían la base sólo si TODAS sus pruebas la vacían."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("ruta", ["js/transiciones.js", "css/transiciones.css"])
def test_las_dos_copias_son_identicas(ruta):
    copias = [(RAIZ / app / "static" / ruta).read_text(encoding="utf-8") for app in ("el-taller", "la-gerencia")]
    assert copias[0] == copias[1]


def test_mantener_nunca_es_submit():
    """Si el JS no carga, un clic no debe borrar: el botón no puede ser submit."""
    botones = [
        b for app in ("el-taller", "la-gerencia")
        for f in (RAIZ / app / "templates").rglob("*.html")
        for b in re.findall(r"<button[^>]*data-mantener=[^>]*>", f.read_text(encoding="utf-8"))
    ]
    assert len(botones) == 5
    assert all('type="button"' in b for b in botones)
