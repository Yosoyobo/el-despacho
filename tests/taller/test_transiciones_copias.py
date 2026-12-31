"""Candados de texto de las transiciones. Van aparte de `test_transiciones.py`: pytest-django
deja al final los archivos que vacían la base sólo si TODAS sus pruebas la vacían."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("ruta", ["js/transiciones.js", "css/transiciones.css"])
def test_las_copias_son_identicas(ruta):
    copias = [(RAIZ / app / "static" / ruta).read_text(encoding="utf-8") for app in ("el-taller", "la-gerencia", "la-recepcion")]
    assert len(set(copias)) == 1


def test_mantener_nunca_es_submit():
    """Si el JS no carga, un clic no debe borrar: el botón no puede ser submit."""
    botones = [
        b for app in ("el-taller", "la-gerencia")
        for f in (RAIZ / app / "templates").rglob("*.html")
        for b in re.findall(r"<button[^>]*data-mantener=[^>]*>", f.read_text(encoding="utf-8"))
    ]
    assert len(botones) >= 30
    assert all('type="button"' in b for b in botones)


def _plantillas():
    for carpeta in ("el-taller/templates", "la-gerencia/templates", "la-recepcion/apps"):
        for f in (RAIZ / carpeta).rglob("*.html"):
            yield f, f.read_text(encoding="utf-8")


def test_nada_destructivo_se_confirma_con_un_clic():
    """Oscar (30-dic): «estas cosas entran a TODA LA PLATAFORMA». Lo que borra se mantiene."""
    malas = [
        f"{f.name}: {m}" for f, texto in _plantillas()
        for m in re.findall(r"""(?:confirm\('|hx-confirm=")(¿(?:Borrar|Eliminar|Quitar|Cancelar|Vaciar|Desconectar)[^"')]*)""", texto)
    ]
    assert malas == []


def test_todo_buscador_de_lista_es_lupa():
    sueltos = [
        f.name for f, texto in _plantillas()
        for m in re.finditer(r'<input[^>]*type="search"', texto)
        if "busca-abre" not in texto[max(0, m.start() - 300):m.start()]
    ]
    assert sueltos == []
