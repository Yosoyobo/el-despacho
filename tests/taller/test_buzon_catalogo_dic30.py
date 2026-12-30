"""Pendientes de El Buzón en Catálogo y Proveedores: #145, #146, #147, #151, #152."""

from __future__ import annotations

from decimal import Decimal

import pytest

pytestmark = [pytest.mark.django_db, pytest.mark.taller]


def _prov(nombre, **extra):
    from apps.el_catalogo.models import Proveedor
    return Proveedor.objects.create(razon_social=nombre, **extra)


def _servicio(nombre="Playera", *proveedores, **extra):
    from apps.el_catalogo.models import CategoriaServicio, Servicio
    cat, _ = CategoriaServicio.objects.get_or_create(nombre="Textil Dic30")
    srv = Servicio.objects.create(
        nombre=nombre, categoria=cat, precio_base=Decimal("100"), costo=Decimal("40"), **extra)
    srv.proveedores.set(proveedores)
    return srv


@pytest.fixture
def admin(client, usuario_factory):
    u = usuario_factory(rol="super_admin")
    client.force_login(u)
    return u


# ── #152: la lista de proveedores sin una consulta por tarjeta ──────────────

def test_152_la_lista_no_consulta_por_proveedor(client, admin, proyecto_factory):
    from apps.los_proyectos.models import ProyectoProducto
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    def alta(i):
        prov = _prov(f"Proveedor {i:02}")
        srv = _servicio(f"Producto {i:02}", prov)
        for estado in ("por_cotizar", "por_cotizar", "cancelado"):
            proy = proyecto_factory(creado_por=admin, estado=estado)
            # Dos líneas del mismo proyecto cuentan UN proyecto.
            for _ in range(2):
                ProyectoProducto.objects.create(proyecto=proy, servicio=srv, proveedor=prov)

    def medir():
        with CaptureQueriesContext(connection) as ctx:
            resp = client.get("/catalogo/proveedores/")
        assert resp.status_code == 200
        # Sólo lecturas: la firma de «última actividad» se escribe a ratos.
        return sum(q["sql"].startswith("SELECT") for q in ctx.captured_queries), resp

    for i in range(3):
        alta(i)
    medir()  # calienta cachés (permisos, versión)
    con_3, _ = medir()
    for i in range(3, 12):
        alta(i)
    con_12, resp = medir()
    print(f"consultas: {con_3} con 3 proveedores, {con_12} con 12")
    assert con_12 == con_3
    tarjetas = [t for t in resp.context["tarjetas"] if t["obj"].razon_social.startswith("Proveedor ")]
    assert {(t["proyectos_totales"], t["proyectos_activos"], t["productos"])
            for t in tarjetas} == {(3, 2, 1)}


# ── #151: encontrar al proveedor por lo que surte ───────────────────────────

def test_151_la_lista_encuentra_por_producto(client, admin):
    _servicio("Termo Bambú", _prov("Maracas Don José"))
    _prov("Textiles del Norte")
    resp = client.get("/catalogo/proveedores/?q=bambu")
    assert [t["obj"].razon_social for t in resp.context["tarjetas"]] == ["Maracas Don José"]


def test_151_la_arroba_encuentra_por_producto_y_el_nombre_va_primero(client, admin):
    # «Aceros» surte dos: no debe salir repetido.
    aceros = _prov("Aceros")
    _servicio("Termo Bambú", aceros)
    _servicio("Termo Acero", aceros)
    _prov("Termos SA")
    _servicio("Termo Viejo", _prov("Zeta"), activo=False)
    datos = client.get("/catalogo/proveedores/buscar/?q=termo").json()["resultados"]
    assert [d["nombre"] for d in datos] == ["Termos SA", "Aceros"]


@pytest.mark.parametrize("formulario", [
    "apps.los_proyectos.forms.ProyectoProductoForm",
    "apps.los_proyectos.forms.ProyectoProveedorForm",
    "apps.tesoreria.forms.EgresoForm",
    "apps.compras.forms.OrdenCompraForm",
])
def test_151_los_selectores_traen_lo_que_surte(formulario):
    from django.utils.module_loading import import_string

    prov = _prov("Maracas Don José")
    _prov("Sin productos")
    _servicio("Termo Bambú", prov)
    _servicio("Descontinuado", prov, activo=False)
    html = str(import_string(formulario)()["proveedor"])
    assert f'<option value="{prov.pk}" data-buscar="Termo Bambú">Maracas Don José</option>' in html
    assert html.count("data-buscar") == 1
