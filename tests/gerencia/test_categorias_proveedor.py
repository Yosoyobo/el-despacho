"""Buzón #152: las categorías de proveedor también se gestionan en La Gerencia."""

from __future__ import annotations

import pytest

from tests.gerencia.test_sidebar_gerencia_ajustes import _clases_del_renglon, _pintar

pytestmark = [pytest.mark.django_db, pytest.mark.gerencia]

BASE = "/catalogos/categorias-proveedor/"


def test_la_lista_abre(client, usuario_factory):
    client.force_login(usuario_factory(rol="super_admin"))
    resp = client.get(BASE)
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Materiales" in html
    # Las pantallas de El Taller no existen aquí: sus tramos van sin enlace.
    miga = html.split('<nav aria-label="Ruta"', 1)[1].split("</nav>", 1)[0]
    assert "Proveedores" in miga and "/catalogo/" not in miga


def test_el_menu_ofrece_el_renglon_con_el_permiso(usuario_factory):
    # El menú se pinta del archivo de La Gerencia (ver `_pintar`).
    menu = _pintar(usuario_factory(rol="super_admin"), BASE)
    assert "menu-item-active" in _clases_del_renglon(menu, BASE)
    assert f'href="{BASE}"' not in _pintar(usuario_factory(rol="dueno"), "/")


def test_editar_categoria_y_crear_subcategoria_se_quedan_en_gerencia(client, usuario_factory):
    from apps.el_catalogo.models import CategoriaProveedor, SubcategoriaProveedor
    client.force_login(usuario_factory(rol="super_admin"))
    cat = CategoriaProveedor.objects.get(slug="impresion")
    assert client.get(f"{BASE}{cat.pk}/editar").status_code == 200
    resp = client.post(f"{BASE}{cat.pk}/editar", {
        "nombre": cat.nombre, "color": "#123456", "orden": cat.orden, "activa": "on"})
    assert resp.status_code == 302 and resp.url == BASE
    cat.refresh_from_db()
    assert cat.color == "#123456"

    assert client.get(f"{BASE}subcategorias/nueva").status_code == 200
    resp = client.post(f"{BASE}subcategorias/nueva", {
        "categoria": cat.pk, "nombre": "Tampografía", "orden": 5, "activa": "on"})
    assert resp.status_code == 302 and resp.url == BASE
    assert SubcategoriaProveedor.objects.filter(nombre="Tampografía", categoria=cat).exists()


def test_sin_el_permiso_no_entra(client, usuario_factory):
    """El dueño entra a La Gerencia pero no trae `catalogo.gestionar_categorias`."""
    client.force_login(usuario_factory(rol="dueno"))
    assert client.get(BASE).status_code == 403
