"""#121 — todo formulario tiene «← Volver», y regresa a donde estaba el usuario.

Cada pantalla se pide sola (regreso por omisión) y con `?volver=` (manda la
página de origen, salvo que apunte a otro dominio).
"""

import re
from datetime import date
from decimal import Decimal

import pytest

pytestmark = [pytest.mark.taller, pytest.mark.django_db]


@pytest.fixture
def jefe(client, usuario_factory):
    u = usuario_factory(rol="super_admin")
    client.force_login(u)
    return u


def _regreso(client, url):
    r = client.get(url)
    assert r.status_code == 200, url
    # El «← Volver» del encabezado es el enlace que va justo antes de la flecha.
    m = re.search(r'<a href="([^"]*)" class="mb-2 inline-flex', r.content.decode())
    return m and m[1]


def _ingreso(jefe):
    from apps.tesoreria.models import Ingreso
    i = Ingreso.objects.create(monto=Decimal("1"), fecha=date.today(), descripcion="x", creado_por=jefe)
    return f"/tesoreria/ingresos/{i.pk}/editar/", f"/tesoreria/ingresos/{i.pk}/"


def _egreso(jefe):
    from apps.tesoreria.models import CentroDeCosto, Egreso
    e = Egreso.objects.create(monto=Decimal("1"), fecha=date.today(), descripcion="x", creado_por=jefe,
                              centro_de_costo=CentroDeCosto.objects.first())
    return f"/tesoreria/egresos/{e.pk}/editar/", f"/tesoreria/egresos/{e.pk}/"


def _recado(jefe):
    from apps.recados.models import Recado
    r = Recado.objects.create(autor=jefe, cuerpo="x")
    return f"/recados/legacy/{r.pk}/editar/", f"/recados/legacy/{r.pk}/"


def _categoria_proveedor(jefe):
    from apps.el_catalogo.models import CategoriaProveedor
    c = CategoriaProveedor.objects.first()
    return f"/catalogo/categorias-proveedor/{c.pk}/editar", "/catalogo/categorias-proveedor/"


def _link_pago(jefe):
    from apps.caja.models import LinkPago
    link = LinkPago.objects.create(monto=Decimal("100"), concepto="x", creado_por=jefe)
    return f"/tesoreria/caja/links/{link.pk}/", "/tesoreria/caja/"


def _fija(url, regreso):
    return lambda jefe: (url, regreso)


PANTALLAS = {
    "ajuste": _fija("/contaduria/movimiento/ajuste/", "/contaduria/movimiento/nuevo/"),
    "traspaso": _fija("/contaduria/movimiento/traspaso/", "/contaduria/movimiento/nuevo/"),
    "asiento": _fija("/contaduria/asientos/nuevo/", "/contaduria/asientos/"),
    "ingreso": _fija("/tesoreria/ingresos/nuevo/", "/tesoreria/ingresos/"),
    "ingreso con next": _fija("/tesoreria/ingresos/nuevo/?next=/proyectos/7/", "/proyectos/7/"),
    "ingreso editar": _ingreso,
    "egreso": _fija("/tesoreria/egresos/nuevo/", "/tesoreria/egresos/"),
    "egreso editar": _egreso,
    "recado": _fija("/recados/legacy/nuevo/", "/recados/legacy/"),
    "recado editar": _recado,
    "categoría": _fija("/catalogo/categorias/nueva", "/catalogo/categorias/"),
    "subcategoría de proveedor": _fija(
        "/catalogo/categorias-proveedor/subcategorias/nueva", "/catalogo/categorias-proveedor/"),
    "categoría de proveedor": _categoria_proveedor,
    "link de pago": _link_pago,
}


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_tiene_regreso_y_respeta_volver(client, jefe, nombre):
    url, regreso = PANTALLAS[nombre](jefe)
    assert _regreso(client, url) == regreso
    sep = "&" if "?" in url else "?"
    assert _regreso(client, f"{url}{sep}volver=/calendario/%3Fmes%3D3") == "/calendario/?mes=3"
    assert _regreso(client, f"{url}{sep}volver=//malo.com") == regreso


@pytest.mark.parametrize("crear, lista", [(_ingreso, "/tesoreria/ingresos/"), (_egreso, "/tesoreria/egresos/")])
def test_la_fila_de_la_lista_recuerda_los_filtros(client, jefe, crear, lista):
    editar, _ = crear(jefe)
    html = client.get(f"{lista}?q=x").content.decode()
    m = re.search(rf'data-href="({re.escape(editar)}\?volver=[^"]+)"', html)
    assert m
    assert _regreso(client, m[1]) == f"{lista}?q=x"
