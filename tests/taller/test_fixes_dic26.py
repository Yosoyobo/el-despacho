"""Arreglos del plan de diciembre 2026 (FIX-1, FIX-3, FIX-4 y FIX-5)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.urls import reverse

pytestmark = [pytest.mark.django_db, pytest.mark.taller]


def _permisos(user, *acciones):
    from cuentas.models.permiso_usuario import PermisoUsuario

    PermisoUsuario.objects.filter(usuario=user, modulo="catalogo").delete()
    for a in acciones:
        PermisoUsuario.objects.create(usuario=user, modulo="catalogo", permiso=a, activo=True)


@pytest.mark.parametrize(("acciones", "puede_crear"), [
    (("ver_nombres", "crear"), True),
    (("ver_nombres", "gestionar_categorias"), True),
    (("ver_nombres",), False),
])
def test_el_boton_de_proveedor_sale_solo_si_la_vista_lo_acepta(
        client, usuario_factory, acciones, puede_crear):
    """El Dashboard pintaba el botón con sólo ver el catálogo y la vista contestaba
    403: en HTMX eso era un clic muerto."""
    user = usuario_factory(rol="dueno")
    _permisos(user, *acciones)
    client.force_login(user)
    url = reverse("catalogo-proveedor-nuevo")
    for pantalla in ("/", "/catalogo/proveedores/"):
        resp = client.get(pantalla)
        assert resp.status_code == 200
        assert (f'hx-get="{url}"' in resp.content.decode()) is puede_crear, pantalla
    assert client.get(url, HTTP_HX_REQUEST="true").status_code == (200 if puede_crear else 403)
    alta = client.post(url, {"razon_social": "Hules Dic"}, HTTP_HX_REQUEST="true")
    assert alta.status_code == (204 if puede_crear else 403)


def test_dashboard_no_ofrece_producto_ni_cliente_sin_permiso(client, usuario_factory):
    user = usuario_factory(rol="contador")
    _permisos(user, "ver_nombres")
    client.force_login(user)
    html = client.get("/").content.decode()
    for nombre in ("catalogo-nuevo", "cartera-nuevo"):
        url = reverse(nombre)
        assert client.get(url, HTTP_HX_REQUEST="true").status_code == 403
        assert f'hx-get="{url}"' not in html


def test_modal_de_envio_usa_campo_form_y_dice_la_verdad(client, usuario_factory, proyecto_factory):
    from apps.cotizaciones.models import Cotizacion

    admin = usuario_factory(rol="super_admin")
    client.force_login(admin)
    p = proyecto_factory()
    cot = Cotizacion.objects.create(cliente=p.cliente, proyecto=p, titulo="X", creado_por=admin)
    html = client.get(reverse("cotizaciones:enviar", args=[cot.pk]),
                      HTTP_HX_REQUEST="true").content.decode()
    assert 'class="campo-form"' in html
    assert "sub-sprint" not in html and "Enviar por correo" in html


def test_pagos_pendientes_muestran_el_alias_primero(proyecto_factory):
    from apps.el_catalogo.models import CategoriaServicio, Proveedor, Servicio
    from apps.los_proyectos import gastos
    from apps.los_proyectos.models import ProyectoProducto, ProyectoProductoProceso

    cat, _ = CategoriaServicio.objects.get_or_create(nombre="Dic", defaults={"orden": 1})
    srv = Servicio.objects.create(nombre="Genérico de catálogo", precio_base=10, costo=5, categoria=cat)
    prov = Proveedor.objects.create(razon_social="Prov", activo=True)
    p = proyecto_factory(estado="en_proceso_produccion")
    pp = ProyectoProducto.objects.create(
        proyecto=p, servicio=srv, cantidad=2, proveedor=prov, costo_unitario=Decimal("5"),
        nombre_proyecto="Playera staff")
    ProyectoProductoProceso.objects.create(
        producto=pp, tipo="impresion", costo=Decimal("30"), proveedor=prov)
    etiquetas = [u["label"] for u in gastos.pagos_pendientes_de(p)]
    assert len(etiquetas) == 2
    assert all(e.startswith("Playera staff · ") for e in etiquetas), etiquetas
    pp.nombre_proyecto = ""
    pp.save()
    assert gastos.pagos_pendientes_de(p)[0]["label"].startswith("Genérico de catálogo · ")
