"""Las transiciones también valen en el portal: pestañas y subida con barra, en Chromium."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
RAIZ = Path(__file__).resolve().parents[2]


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_el_cliente_sube_un_documento_con_barra(live_server, settings, monkeypatch, armar_cliente, acceso_de, entrar_como):
    from django.contrib.staticfiles import finders
    from django.core.handlers.wsgi import WSGIHandler

    from portal.models import DocumentoCliente

    monkeypatch.setattr("portal.documentos._leer_csf_despues", lambda doc_id: None)
    original, turno = WSGIHandler.get_response, threading.RLock()   # ver `navegador` del Taller

    listos = set()

    def de_una_en_una(self, request):
        with turno:
            if id(self) not in listos:       # el servidor arrancó con el middleware del Taller
                listos.add(id(self))
                self.load_middleware()
            return original(self, request)
    monkeypatch.setattr(WSGIHandler, "get_response", de_una_en_una)
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    settings.STATICFILES_DIRS = [str(RAIZ / "la-recepcion/static")]
    finders.get_finder.cache_clear()
    sesion = entrar_como(acceso_de(armar_cliente("AAA", "ana@a.mx"))).cookies["recepcion_session"].value
    with sync_api.sync_playwright() as p:
        try:
            nav = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001 — sin Chromium instalado
            pytest.skip(f"sin navegador: {exc}")
        ctx = nav.new_context(viewport={"width": 1200, "height": 900})
        ctx.add_cookies([{"name": "recepcion_session", "value": sesion, "url": live_server.url}])
        pag, errores = ctx.new_page(), []
        pag.on("pageerror", lambda e: errores.append(str(e)))
        pag.goto(live_server.url + "/documentos/")
        pag.wait_for_timeout(400)
        ind, activa = (pag.locator(s).bounding_box() for s in (".desliza-ind", "[data-desliza] [aria-current]"))
        assert abs(ind["x"] - activa["x"]) < 2
        pag.evaluate("""() => { document.addEventListener('subida:avance', () => sessionStorage.setItem('avance', '1')); }""")
        form = pag.locator("form[enctype]").first
        form.locator("select").first.evaluate("s => { s.selectedIndex = s.options.length - 1; }")
        form.locator('input[type="file"]').set_input_files(
            {"name": "acta.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n"})
        with pag.expect_navigation():
            form.locator('button[type="submit"]').click()
        assert pag.evaluate("sessionStorage.getItem('avance')") == "1"
        assert DocumentoCliente.objects.count() == 1
        assert errores == []
        pag.goto("about:blank")
        pag.wait_for_timeout(600)
        nav.close()
    finders.get_finder.cache_clear()
    os.environ.pop("DJANGO_ALLOW_ASYNC_UNSAFE", None)
