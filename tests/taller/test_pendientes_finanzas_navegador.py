"""En Chromium: el monto sigue a la cotización (#138/#150) y a la factura, sin pisar
lo tecleado; el PDF se ve en la página (#144); el mini-calendario vive en el modal
de pago (#163). Se salta sin Chromium (el CI)."""

from __future__ import annotations

import threading
import time
from datetime import date
from decimal import Decimal

import pytest

from tests.taller.test_pendientes_finanzas_dic30 import _modal
from tests.taller.test_producto_select_no_cambia_solo_navegador import navegador  # noqa: F401

pytestmark = [pytest.mark.taller, pytest.mark.django_db(transaction=True)]

D = Decimal


@pytest.fixture(autouse=True)
def _centros(db, monkeypatch):
    """`transaction=True` vacía las tablas sembradas por migración."""
    from django.core.handlers.wsgi import WSGIHandler

    # Una petición a la vez: todas comparten la conexión SQLite en memoria, y dos
    # simultáneas pueden trabarse para siempre (GIL contra el candado de SQLite).
    original, turno = WSGIHandler.get_response, threading.RLock()

    def de_una_en_una(self, request):
        with turno:
            return original(self, request)
    monkeypatch.setattr(WSGIHandler, "get_response", de_una_en_una)

    from apps.tesoreria.models import CentroDeCosto
    CentroDeCosto.objects.get_or_create(
        slug="insumos-de-proyecto", defaults={"nombre": "Insumos de proyecto"})
    yield
    # El navegador ya cerró (su fixture va después de ésta), pero el live_server puede
    # seguir atendiendo algo: si escribe mientras Django vacía la base, el vaciado
    # truena y el siguiente test hereda las filas. Se espera a que acaben sus hilos.
    for _ in range(100):
        if not any("process_request_thread" in t.name for t in threading.enumerate()):
            break
        time.sleep(0.2)


def _cot(p, precio, desc="0"):
    from apps.cotizaciones.models import Cotizacion, CotizacionItem
    c = Cotizacion.objects.create(
        cliente=p.cliente, proyecto=p, titulo=f"C{precio}", creado_por=p.creado_por,
        descuento_global_porcentaje=D(desc))
    CotizacionItem.objects.create(cotizacion=c, descripcion="x", cantidad=1,
                                  precio_unitario=D(precio))
    return c


def _elegir(pag, nombre, valor):
    pag.evaluate("""([n, v]) => { const s = document.querySelector(`form [name="${n}"]`);
        s.value = String(v); s.dispatchEvent(new Event('change', {bubbles: true})); }""",
                 [nombre, valor])


def _espera(pag, nombre, valor):
    pag.wait_for_function(
        "([n, v]) => document.querySelector(`form [name=\"${n}\"]`).value === v",
        arg=[nombre, valor], timeout=5000)


def test_factura_el_monto_sigue_a_la_cotizacion(navegador, proyecto_factory):  # noqa: F811
    pag, url = navegador
    p = proyecto_factory()
    a, b = _cot(p, "1500"), _cot(p, "2000", desc="10")
    pag.goto(f"{url}/facturacion/nueva/")
    _elegir(pag, "cotizacion_origen", a.pk)
    _espera(pag, "monto", "1500.00")
    _elegir(pag, "cotizacion_origen", b.pk)
    _espera(pag, "monto", "2000.00")
    assert pag.locator("[data-total-subtotal]").inner_text() == "$1,800.00"
    # Lo tecleado manda.
    pag.locator('[name="monto"]').fill("77")
    _elegir(pag, "cotizacion_origen", a.pk)
    pag.wait_for_function("t => document.querySelector('[data-cot-msg]').textContent.includes(t)",
                          arg="1,500.00")
    assert pag.locator('[name="monto"]').input_value() == "77"
    assert pag.errores == []


def test_factura_al_elegir_proyecto_llena_el_monto(navegador, proyecto_factory):  # noqa: F811
    pag, url = navegador
    p = proyecto_factory()
    _cot(p, "1500")
    pag.goto(f"{url}/facturacion/nueva/")
    _elegir(pag, "proyecto", p.pk)
    _espera(pag, "monto", "1500.00")


def test_ingreso_el_monto_sigue_a_la_factura(navegador, proyecto_factory):  # noqa: F811
    from apps.facturacion.models import Factura, FacturaItem
    pag, url = navegador
    p = proyecto_factory()
    facs = []
    for total in ("500", "900"):
        f = Factura.objects.create(
            cliente=p.cliente, proyecto=p, titulo="F", concepto="L", regimen_fiscal="iva",
            estado="emitida", fecha_emision=date.today(), creado_por=p.creado_por)
        FacturaItem.objects.create(factura=f, descripcion="S", cantidad=1, precio_unitario=D(total))
        facs.append(f)
    pag.goto(f"{url}/tesoreria/ingresos/nuevo/?proyecto={p.pk}")
    _elegir(pag, "factura", facs[0].pk)
    _espera(pag, "subtotal", "500.00")
    _elegir(pag, "factura", facs[1].pk)
    _espera(pag, "subtotal", "900.00")
    pag.locator('[name="subtotal"]').fill("123")
    _elegir(pag, "factura", facs[0].pk)
    pag.wait_for_timeout(500)
    assert pag.locator('[name="subtotal"]').input_value() == "123"
    assert pag.errores == []


def test_pdf_se_ve_en_la_pagina_y_el_error_se_puede_reintentar(navegador, proyecto_factory):  # noqa: F811
    pag, url = navegador
    c = _cot(proyecto_factory(), "100")
    respuestas = [
        {"status": 502, "content_type": "application/json", "body": '{"error": "Motor caído."}'},
        {"status": 200, "content_type": "application/pdf", "body": "%PDF-1.4\n%%EOF"},
    ]
    pag.route(f"**/cotizaciones/{c.pk}/pdf/", lambda r: r.fulfill(**respuestas.pop(0)))
    pag.goto(f"{url}/cotizaciones/{c.pk}/")
    assert "hidden" in pag.locator("#cot-descarga-pdf").get_attribute("class").split()
    pag.locator('[data-pdf-cot="ver"]').evaluate("b => b.click()")
    pag.wait_for_function(
        "() => document.querySelector('[data-descarga-texto]').textContent.includes('Motor caído.')")
    pag.locator("[data-descarga-reintento]").evaluate("b => b.click()")
    pag.wait_for_function(
        "() => document.querySelector('[data-descarga-visor]').src.startsWith('blob:')")
    clases = pag.locator("[data-descarga-visor]").get_attribute("class").split()
    assert "hidden" not in clases
    assert pag.url.endswith(f"/cotizaciones/{c.pk}/")
    assert pag.errores == []


def test_minicalendario_dentro_del_modal_de_pago(navegador, client, proyecto_factory):  # noqa: F811
    pag, url = navegador
    p = proyecto_factory(estado="en_proceso_produccion")
    modal, _pp = _modal(client, p)
    pag.goto(f"{url}/proyectos/{p.pk}/")
    if not pag.evaluate("() => !!window.htmx"):
        pytest.skip("htmx viene del CDN y no hay red")
    pag.evaluate("u => htmx.ajax('GET', u, {target: '#modal-slot', swap: 'innerHTML'})", modal)
    pag.wait_for_selector("#modal-slot [data-mc-grid] button", state="attached")
    dia = date.today().replace(day=1).isoformat()
    pag.locator(f'#modal-slot [data-iso="{dia}"]').evaluate("b => b.click()")
    if dia != date.today().isoformat():
        assert pag.locator('#modal-slot [name="fecha"]').input_value() == dia
    assert pag.errores == []
