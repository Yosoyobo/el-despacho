"""Pendientes de finanzas del Buzón: #63 (centros por uso, colores), #163 (pastillas
y mini-calendario en «Registrar pago»), #144 (ver el PDF en la página) y el
desglose fiscal de los ingresos dictados."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

pytestmark = [pytest.mark.django_db, pytest.mark.taller]

D = Decimal


@pytest.fixture
def admin(client, usuario_factory):
    u = usuario_factory(rol="super_admin")
    client.force_login(u)
    return u


def _egreso(slug, autor, **kw):
    from apps.tesoreria.models import CentroDeCosto, Egreso
    return Egreso.objects.create(
        monto=D("10"), fecha=date.today(), descripcion="x", creado_por=autor,
        centro_de_costo=CentroDeCosto.objects.get(slug=slug), **kw)


def _dictar(usuario, **payload):
    from apps.el_dictado.ejecutores import EJECUTORES
    from apps.tesoreria.models import Ingreso

    class Accion:
        pass
    a = Accion()
    a.payload = {"descripcion": "Cobro", **payload}
    EJECUTORES["registrar_ingreso"](a, usuario, {})
    return Ingreso.objects.get(pk=a.entidad_id)


# ── #63 ─────────────────────────────────────────────────────────────────────

def test_centros_salen_por_uso_sin_contar_anulados(admin):
    from apps.tesoreria.forms import EgresoForm
    _egreso("viaticos", admin)
    _egreso("viaticos", admin)
    _egreso("marketing", admin)
    for _ in range(3):
        _egreso("nomina", admin, anulado=True)
    slugs = [c.slug for c in EgresoForm().fields["centro_de_costo"].queryset]
    assert slugs[:2] == ["viaticos", "marketing"]
    assert "nomina" in slugs[2:]


def test_listas_pintan_metodo_y_cliente(client, admin, cliente_factory):
    from apps.tesoreria.models import Ingreso

    from cuentas.templatetags.forms_helpers import color_hash, color_metodo
    # Las dos formas de pago más usadas en egresos no pueden verse iguales.
    assert color_metodo("transferencia") != color_metodo("tarjeta_empresa")
    cli = cliente_factory()
    Ingreso.objects.create(monto=D("10"), fecha=date.today(), descripcion="x",
                           cliente=cli, metodo="efectivo", creado_por=admin)
    _egreso("viaticos", admin, metodo="tarjeta_empresa")
    html = client.get("/tesoreria/ingresos/").content.decode()
    assert f"--ec: {color_metodo('efectivo')}" in html
    assert f"--ec: {color_hash(cli.pk)}" in html
    html = client.get("/tesoreria/egresos/").content.decode()
    assert f"--ec: {color_metodo('tarjeta_empresa')}" in html


# ── #163 ────────────────────────────────────────────────────────────────────

def _modal(client, proyecto):
    from apps.el_catalogo.models import CategoriaServicio, Proveedor, Servicio
    from apps.los_proyectos.models import ProyectoProducto
    cat, _ = CategoriaServicio.objects.get_or_create(nombre="Pend Dic30")
    pp = ProyectoProducto.objects.create(
        proyecto=proyecto, cantidad=2, incluir_en_calculo=True,
        precio_unitario=D("100"), costo_unitario=D("40"),
        servicio=Servicio.objects.create(nombre="Lona", categoria=cat, precio_base=D("1")),
        proveedor=Proveedor.objects.create(razon_social="ACME", activo=True))
    url = f"/proyectos/{proyecto.pk}/gasto/producto/{pp.pk}/registrar-modal"
    return url, pp


def test_registrar_pago_usa_pastillas_y_minicalendario(client, admin, proyecto_factory):
    from apps.tesoreria.models import CentroDeCosto
    url, _pp = _modal(client, proyecto_factory(estado="en_proceso_produccion"))
    html = client.get(url, HTTP_HX_REQUEST="true").content.decode()
    assert "data-minical" in html
    assert f'data-mc-input value="{date.today().isoformat()}"' in html
    insumos = CentroDeCosto.objects.get(slug="insumos-de-proyecto")
    assert f'type="radio" name="centro_de_costo" value="{insumos.pk}" checked' in html
    assert f'type="radio" name="pagado_por" value="{admin.pk}"' in html


def test_registrar_pago_sin_centro_de_insumos_marca_otro(client, admin, proyecto_factory):
    from apps.tesoreria.models import CentroDeCosto
    url, _pp = _modal(client, proyecto_factory(estado="en_proceso_produccion"))
    CentroDeCosto.objects.filter(slug="insumos-de-proyecto").update(activo=False)
    _egreso("marketing", admin)
    marketing = CentroDeCosto.objects.get(slug="marketing")
    html = client.get(url, HTTP_HX_REQUEST="true").content.decode()
    assert f'name="centro_de_costo" value="{marketing.pk}" checked' in html


def test_registrar_pago_guarda_la_base_con_o_sin_iva(client, admin, proyecto_factory):
    """El IVA del modal es informativo: el egreso guarda la base en los dos casos."""
    for extra in ({"incluye_iva": "1"}, {}):
        url, pp = _modal(client, proyecto_factory(estado="en_proceso_produccion"))
        r = client.post(url, {"proveedor": pp.proveedor_id, "fecha": "2026-12-01",
                              "pagado_por": admin.pk, **extra}, HTTP_HX_REQUEST="true")
        assert r.status_code == 204
        pp.refresh_from_db()
        assert pp.egreso.monto == D("80.00")
        assert pp.egreso.pagado_por == admin
        assert pp.egreso.fecha == date(2026, 12, 1)


# ── #138/#150 ───────────────────────────────────────────────────────────────

def test_api_cotizacion_da_el_subtotal_sin_escalas_informativas(client, admin, cliente_factory):
    from apps.cotizaciones.models import Cotizacion, CotizacionItem
    cot = Cotizacion.objects.create(cliente=cliente_factory(), titulo="C", creado_por=admin)
    for precio, info in (("150.00", False), ("999.00", True)):
        CotizacionItem.objects.create(
            cotizacion=cot, descripcion="x", cantidad=2, precio_unitario=D(precio),
            informativo=info)
    d = client.get(f"/facturacion/api/cotizacion/{cot.pk}/datos/").json()
    assert D(d["subtotal"]) == D("300.00")


# ── #144 ────────────────────────────────────────────────────────────────────

def test_la_cotizacion_ofrece_ver_el_pdf_aqui(client, admin, cliente_factory):
    from apps.cotizaciones.models import Cotizacion
    cot = Cotizacion.objects.create(cliente=cliente_factory(), titulo="C", creado_por=admin)
    html = client.get(reverse("cotizaciones:detalle", args=[cot.pk])).content.decode()
    assert 'data-pdf-cot="ver"' in html and 'data-pdf-cot="bajar"' in html
    # Manual: abrir la cotización no arma ningún PDF por su cuenta.
    assert "aria-live=\"polite\" data-manual" in html
    assert f'data-url="{reverse("cotizaciones:pdf", args=[cot.pk])}"' in html


# ── El Chalán: registrar_ingreso ────────────────────────────────────────────

def test_ingreso_dictado_toma_el_esquema_del_proyecto(admin, proyecto_factory):
    p = proyecto_factory(regimen_fiscal="honorarios")
    ing = _dictar(admin, monto="8326.67", proyecto_slug=p.codigo)
    assert (ing.monto, ing.subtotal) == (D("8326.67"), D("8000.01"))
    assert ing.regimen_fiscal == "honorarios" and ing.incluye_iva


@pytest.mark.parametrize("extra,regimen,subtotal", [
    ({}, "iva", "1000.00"),
    ({"regimen_fiscal": "basura"}, "iva", "1000.00"),
    ({"regimen_fiscal": "exento"}, "exento", "1160.00"),
])
def test_ingreso_dictado_sin_proyecto(admin, extra, regimen, subtotal):
    ing = _dictar(admin, monto="1160", **extra)
    assert ing.monto == D("1160.00")          # lo cobrado nunca cambia
    assert (ing.regimen_fiscal, ing.subtotal) == (regimen, D(subtotal))
    assert ing.incluye_iva is (regimen != "exento")
