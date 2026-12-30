"""Modales en Chromium de verdad (FIX-1 y FIX-2, dic 2026): arrastrar texto fuera
del modal no lo cierra, y una acción que falla lo dice. Se salta sin Chromium."""

from __future__ import annotations

import pytest
from django.urls import reverse

from tests.taller.test_producto_select_no_cambia_solo_navegador import navegador  # noqa: F401

pytestmark = [pytest.mark.taller, pytest.mark.django_db(transaction=True)]

FONDO = (1390, 990)
# El CSS de Tailwind no se compila en las pruebas: el fondo cubre la pantalla a mano.
CSS_FONDO = "#modal-slot > div { position: fixed; inset: 0; z-index: 99999; }"
CAMPO = '#modal-slot input[name="razon_social"]'


def _abrir(pag, url):
    pag.goto(url + "/")
    pag.wait_for_function("() => !!window.htmx")
    boton = pag.locator(f'button[hx-get="{reverse("catalogo-proveedor-nuevo")}"]')
    boton.click()
    return boton


def test_seleccionar_texto_y_soltar_fuera_no_cierra(navegador):  # noqa: F811
    pag, url = navegador
    _abrir(pag, url)
    pag.add_style_tag(content=CSS_FONDO)
    pag.locator(CAMPO).fill("Texto que no se debe perder")
    caja = pag.locator(CAMPO).bounding_box()
    pag.mouse.move(caja["x"] + 40, caja["y"] + caja["height"] / 2)
    pag.mouse.down()
    pag.mouse.move(*FONDO, steps=5)
    assert pag.evaluate("([x, y]) => document.elementFromPoint(x, y) === "
                        "document.getElementById('modal-slot').firstElementChild", list(FONDO))
    pag.mouse.up()
    assert pag.locator(CAMPO).input_value() == "Texto que no se debe perder"
    pag.mouse.click(*FONDO)                      # clic completo en el fondo: sí cierra
    assert pag.locator(CAMPO).count() == 0
    assert pag.errores == []


@pytest.mark.parametrize(("falla", "texto"), [
    ("403", "no tienes permiso"), ("500", "error 500"),
    ("red", "No se pudo conectar"), ("sesion", "Tu sesión expiró"),
])
def test_una_accion_que_falla_lo_dice(navegador, falla, texto):  # noqa: F811
    pag, url = navegador
    ruta = "**" + reverse("catalogo-proveedor-nuevo")
    if falla == "red":
        pag.route(ruta, lambda r: r.abort())
    elif falla != "sesion":
        pag.route(ruta, lambda r: r.fulfill(status=int(falla), body="x"))
    if falla == "sesion":
        pag.goto(url + "/")
        pag.wait_for_function("() => !!window.htmx")
        pag.context.clear_cookies()
        pag.locator(f'button[hx-get="{reverse("catalogo-proveedor-nuevo")}"]').click()
    else:
        _abrir(pag, url)
    aviso = pag.locator("[data-toast-fallo]")
    aviso.wait_for(state="visible", timeout=5000)
    assert texto in aviso.inner_text()
    assert pag.locator("#modal-slot > *").count() == 0


def test_la_equis_del_calendario_cierra(navegador):  # noqa: F811
    """El panel detenía la propagación del clic y la ✕ (delegada en `body`) no
    hacía nada (#140)."""
    pag, url = navegador
    pag.goto(url + "/calendario/")
    pag.wait_for_function("() => !!window.htmx")
    pag.evaluate("(u) => htmx.ajax('GET', u, {target: '#modal-slot', swap: 'innerHTML'})",
                 reverse("calendario-nuevo-evento"))
    pag.locator("#modal-slot button[data-modal-slot-close]").first.click()
    assert pag.locator("#modal-slot > *").count() == 0
