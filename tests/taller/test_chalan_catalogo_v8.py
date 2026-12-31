"""LC Buzón §8 (#153) — El Chalán: buscar productos (read-only) + editar catálogo.

Decisión Oscar: habilitar (a) herramienta read-only de búsqueda de productos y
(b) edición del catálogo por El Chalán, con gating por permiso.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

pytestmark = [pytest.mark.django_db, pytest.mark.taller]


def _accion(payload):
    return SimpleNamespace(payload=payload, entidad_tipo=None, entidad_id=None)


@pytest.fixture(autouse=True)
def _on_commit_inmediato(monkeypatch):
    from django.db import transaction as _tx
    monkeypatch.setattr(_tx, "on_commit", lambda fn, using=None, robust=False: fn())


@pytest.fixture
def servicio(db):
    from apps.el_catalogo.models import CategoriaServicio, Servicio
    cat, _ = CategoriaServicio.objects.get_or_create(nombre="Cat V8")
    return Servicio.objects.create(
        nombre="Playera promocional", categoria=cat,
        precio_base=Decimal("120.00"), costo=Decimal("70.00"), activo=True,
    )


def test_actualizar_servicio_edita_precio(usuario_factory, servicio):
    from apps.el_dictado.ejecutores import EJECUTORES
    admin = usuario_factory(rol="super_admin")
    EJECUTORES["actualizar_servicio"](
        _accion({"servicio": "Playera promocional", "precio_base": 150}), admin, {})
    servicio.refresh_from_db()
    assert float(servicio.precio_base) == 150.0


def test_actualizar_servicio_rechaza_sin_permiso(usuario_factory, servicio):
    from apps.el_dictado.ejecutores import EJECUTORES
    u = usuario_factory(rol="disenador")
    with pytest.raises(ValueError, match="permiso"):
        EJECUTORES["actualizar_servicio"](
            _accion({"servicio": "Playera promocional", "precio_base": 150}), u, {})


def test_costo_y_precio_piden_editar_precios(client, usuario_factory, servicio):
    """El Chalán y la ficha, la misma regla: sin `editar_precios` lo demás sí se cambia."""
    from apps.el_catalogo.models import Variacion
    from apps.el_dictado.ejecutores import EJECUTORES

    from cuentas.models import PermisoUsuario
    u = usuario_factory(rol="super_admin")
    PermisoUsuario.objects.update_or_create(
        usuario=u, modulo="catalogo", permiso="editar_precios", defaults={"activo": False})
    var = Variacion.objects.create(servicio=servicio, nombre="Roja", costo=Decimal("5"))
    for tipo, base, campos in (
        ("actualizar_servicio", {"servicio": servicio.nombre}, ("costo", "precio_base")),
        ("actualizar_variacion", {"variacion_id": var.pk}, ("costo", "impresion_costo")),
    ):
        for campo in campos:
            with pytest.raises(ValueError, match="permiso"):
                EJECUTORES[tipo](_accion({**base, "descripcion": "X", campo: 0}), u, {})
    EJECUTORES["actualizar_servicio"](
        _accion({"servicio": servicio.nombre, "descripcion": "Nueva"}), u, {})

    client.force_login(usuario_factory(rol="super_admin"))
    assert 'id="id_costo"' in client.get(f"/catalogo/{servicio.pk}/editar").content.decode()
    client.force_login(u)
    assert 'id="id_costo"' not in client.get(f"/catalogo/{servicio.pk}/editar").content.decode()
    r = client.post(f"/catalogo/{servicio.pk}/editar", {
        "nombre": "Playera dos", "categoria": servicio.categoria_id, "costo": "1", "precio_base": "2"})
    assert r.status_code == 302
    servicio.refresh_from_db()
    assert (servicio.nombre, servicio.costo, servicio.precio_base) == (
        "Playera dos", Decimal("70.00"), Decimal("120.00"))


def test_quien_crea_pone_el_primer_precio(client, usuario_factory, servicio):
    from apps.el_catalogo.models import Servicio

    from cuentas.models import PermisoUsuario
    u = usuario_factory(rol="super_admin")
    PermisoUsuario.objects.update_or_create(
        usuario=u, modulo="catalogo", permiso="editar_precios", defaults={"activo": False})
    client.force_login(u)
    for extra in ({}, {"HTTP_HX_REQUEST": "true"}):   # la página y el modal
        assert 'id="id_precio_base"' in client.get("/catalogo/nuevo", **extra).content.decode()
    client.post("/catalogo/nuevo", {
        "nombre": "Taza", "categoria": servicio.categoria_id, "costo": "40", "precio_base": "90"})
    srv = Servicio.objects.get(nombre="Taza")
    assert (srv.costo, srv.precio_base) == (Decimal("40.00"), Decimal("90.00"))


def test_la_calculadora_no_mueve_el_costo_sin_editar_precios(client, usuario_factory, servicio, monkeypatch):
    from apps.el_catalogo import calculadora

    from cuentas.models import PermisoUsuario
    monkeypatch.setattr(calculadora, "servicio_usa_calculadora", lambda s: True)
    u = usuario_factory(rol="super_admin")
    client.force_login(u)
    datos = {"nombre": servicio.nombre, "categoria": servicio.categoria_id, "costo": "70",
             "precio_base": "120", "calc_material_0": "33"}
    PermisoUsuario.objects.update_or_create(
        usuario=u, modulo="catalogo", permiso="editar_precios", defaults={"activo": False})
    client.post(f"/catalogo/{servicio.pk}/editar", datos)
    servicio.refresh_from_db()
    assert servicio.costo == Decimal("70.00")
    PermisoUsuario.objects.filter(usuario=u, permiso="editar_precios").update(activo=True)
    client.force_login(u)
    client.post(f"/catalogo/{servicio.pk}/editar", datos)
    servicio.refresh_from_db()
    assert servicio.costo == Decimal("33.00")


def test_buscar_catalogo_tool(usuario_factory, servicio):
    from apps.el_dictado.herramientas import HERRAMIENTAS, _gate_ok
    admin = usuario_factory(rol="super_admin")
    h = HERRAMIENTAS["buscar_catalogo"]
    assert _gate_ok(h.gating, admin)
    res = h.fn({"texto": "Playera"}, admin)
    assert "Playera promocional" in [p["nombre"] for p in res["productos"]]


def test_actualizar_servicio_en_comandos_del_chalan(usuario_factory):
    from lib.dictado_catalogo import comandos_para
    admin = usuario_factory(rol="super_admin")
    assert "actualizar_servicio" in {c["tipo"] for c in comandos_para(admin)}
