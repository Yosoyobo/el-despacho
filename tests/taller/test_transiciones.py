"""Las transiciones del UI (dic 2026) en Chromium de verdad: lo que se cuida es que
el adorno no rompa la función —borrar, mover, subir archivos, buscar—."""

from __future__ import annotations

import pytest
from django.urls import reverse

pytest.importorskip("playwright.sync_api")
from tests.taller.test_producto_select_no_cambia_solo_navegador import navegador  # noqa: E402, F401

navegable = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def tarea(proyecto_factory, usuario_factory):
    from datetime import date

    from apps.el_pizarron.models import Tarea

    return Tarea.objects.create(titulo="Tarea de prueba", proyecto=proyecto_factory(),
                                asignada_a=usuario_factory(), fecha_compromiso=date(2027, 1, 15))


def _centro(loc):
    loc.scroll_into_view_if_needed()
    c = loc.bounding_box()
    return c["x"] + c["width"] / 2, c["y"] + c["height"] / 2


@navegable
def test_mantener_elimina_solo_al_completar(navegador, tarea):  # noqa: F811
    from apps.el_pizarron.models import Tarea

    pag, url = navegador
    pag.goto(url + reverse("pizarron-detalle-tarea", args=[tarea.pk]))
    boton = pag.locator("[data-mantener]")
    pag.mouse.move(*_centro(boton))
    pag.mouse.down()
    pag.wait_for_timeout(400)
    pag.mouse.up()
    pag.wait_for_timeout(700)
    assert Tarea.objects.filter(pk=tarea.pk).exists()
    assert pag.locator(".mantener-capa").count() == 0
    with pag.expect_navigation():
        pag.mouse.down()
        pag.wait_for_timeout(1400)
    pag.mouse.up()
    assert not Tarea.objects.filter(pk=tarea.pk).exists()
    assert pag.errores == []


@navegable
@pytest.mark.parametrize("acepta", [True, False])
def test_un_clic_sin_puntero_pregunta(navegador, tarea, acepta):  # noqa: F811
    """Lector de pantalla y control por voz: sólo mandan el clic."""
    from apps.el_pizarron.models import Tarea

    pag, url = navegador
    pag.goto(url + reverse("pizarron-detalle-tarea", args=[tarea.pk]))
    preguntas = []
    pag.on("dialog", lambda d: (preguntas.append(d.message), d.accept() if acepta else d.dismiss()))
    if acepta:
        with pag.expect_navigation():
            pag.locator("[data-mantener]").evaluate("b => b.click()")
    else:
        pag.locator("[data-mantener]").evaluate("b => b.click()")
        pag.wait_for_timeout(1000)
    assert len(preguntas) == 1 and "PERMANENTEMENTE" in preguntas[0]
    assert Tarea.objects.filter(pk=tarea.pk).exists() is not acepta


@navegable
def test_la_copia_que_vuela_no_ensucia_el_tablero(navegador, tarea):  # noqa: F811
    pag, url = navegador
    pag.set_viewport_size({"width": 1400, "height": 6000})   # sin Tailwind las columnas se apilan
    pag.goto(url + reverse("buzon-nuevo"))            # deja la cookie CSRF, como el login real
    pag.goto(url + reverse("tareas-kanban"))
    pag.add_style_tag(content="[data-arr-zona] { min-height: 120px; }")   # lo pone Tailwind
    tarjeta = pag.locator(f'[data-arr-item="{tarea.pk}"]')
    origen = tarjeta.evaluate("e => e.parentElement.dataset.arrMoverValor")
    destino = pag.locator(f'[data-arr-zona][data-arr-mover-valor]:not([data-arr-mover-valor="{origen}"])').first
    valor = destino.get_attribute("data-arr-mover-valor")
    x, y = _centro(tarjeta)
    dx, dy = _centro(destino)
    pag.mouse.move(x, y)
    pag.mouse.down()
    pag.mouse.move(x + 20, y, steps=3)
    assert pag.locator(".arr-vuela").count() == 1
    assert tarjeta.count() == 1                       # la copia no cuenta como tarjeta
    pag.mouse.move(dx, dy, steps=8)
    with pag.expect_response(lambda r: "cambiar-estado" in r.url) as resp:
        pag.mouse.up()
    assert resp.value.ok, (resp.value.status, resp.value.text()[:300])
    pag.wait_for_timeout(500)
    assert pag.locator(".arr-vuela").count() == 0
    tarea.refresh_from_db()
    assert tarea.estado == valor
    assert pag.errores == []


@navegable
def test_el_boton_se_vuelve_barra_y_el_mensaje_llega(navegador, monkeypatch):  # noqa: F811
    from buzon.models import MensajeBuzon

    pag, url = navegador
    pag.goto(url + reverse("buzon-nuevo"))
    pag.evaluate("""() => { window.top.vistos = [];
      document.addEventListener('subida:avance', e => vistos.push(e.detail.boton.className));
      document.addEventListener('subida:lista', () => sessionStorage.setItem('lista', '1')); }""")
    for campo in pag.locator("form[enctype] :is(input[type=text], textarea):visible").all():
        campo.fill("Prueba de subida")
    for sel in pag.locator("form[enctype] select").all():
        sel.evaluate("s => { s.selectedIndex = s.options.length - 1; }")
    pag.locator('input[type="file"]').set_input_files(
        {"name": "nota.txt", "mimeType": "text/plain", "buffer": b"x" * 200_000})
    with pag.expect_navigation():
        pag.locator('form[enctype] button[type="submit"]').click()
    assert pag.evaluate("sessionStorage.getItem('lista')") == "1"
    assert MensajeBuzon.objects.count() == 1
    assert pag.errores == []


@navegable
@pytest.mark.parametrize("ruta", ["/", "/proyectos/kanban/"])
def test_el_buscador_se_abre_y_se_cierra(navegador, ruta):  # noqa: F811
    pag, url = navegador
    pag.goto(url + ruta)
    pag.add_style_tag(content=":has(> .busca-abre) { display: flex; width: 900px; }")   # lo pone Tailwind
    caja, campo = pag.locator(".busca-abre"), pag.locator("#kanban-buscar")

    def ancho():
        pag.wait_for_timeout(450)
        return caja.bounding_box()["width"]

    assert ancho() < 60
    campo.click()
    assert ancho() > 250
    campo.fill("algo")
    campo.blur()
    assert ancho() > 250                              # con texto no se esconde
    campo.fill("")
    campo.blur()
    assert ancho() < 60
    assert pag.errores == []


@navegable
def test_la_pestana_de_mensajes_se_desliza(navegador):  # noqa: F811
    pag, url = navegador
    pag.goto(url + reverse("recados:bandeja"))
    pag.locator('[data-desliza] a:has-text("Actividad")').click()
    pag.wait_for_timeout(700)
    ind, activa = (pag.locator(s).bounding_box() for s in (".desliza-ind", "[data-desliza] [aria-current]"))
    assert abs(ind["x"] - activa["x"]) < 2 and abs(ind["width"] - activa["width"]) < 2
    assert pag.errores == []


@navegable
@pytest.mark.parametrize("alto", [520, 820])
def test_la_lista_no_tapa_su_campo(navegador, proyecto_factory, alto):  # noqa: F811
    """Con poco espacio abre hacia arriba; con espacio, hacia abajo."""
    pag, url = navegador
    pag.goto(url + reverse("proyectos-detalle", args=[proyecto_factory().pk]))
    campo = pag.locator("select[name=cliente]")
    campo.evaluate("e => { for (let i = 0; i < 9; i++) e.add(new Option('Cliente ' + i, 'x' + i)); }")
    pag.set_viewport_size({"width": 1360, "height": alto})
    campo.evaluate("e => scrollTo(0, e.getBoundingClientRect().bottom + scrollY - 430)")
    pag.wait_for_timeout(250)
    campo.click()
    pag.wait_for_timeout(350)
    c, lista = campo.bounding_box(), pag.locator(".sb-panel").bounding_box()
    if alto == 520:
        assert lista["y"] + lista["height"] <= c["y"]
    else:
        assert lista["y"] >= c["y"] + c["height"]


@navegable
def test_la_silueta_es_el_unico_aviso_y_la_falla_se_dice(navegador, proyecto_factory):  # noqa: F811
    from apps.cotizaciones.models import Cotizacion

    proyecto = proyecto_factory()
    Cotizacion.objects.create(cliente=proyecto.cliente, proyecto=proyecto, titulo="v1",
                              creado_por=proyecto.creado_por, version=1)
    pag, url = navegador
    pag.goto(url + reverse("proyectos-detalle", args=[proyecto.pk]))
    pendientes = []
    pag.route("**/productos/**", lambda r: pendientes.append(r))
    pag.locator("[data-tab-version]").click()
    pag.wait_for_timeout(400)
    hueco = pag.locator("#productos-version")
    assert len(pendientes) == 1 and hueco.locator(".animate-pulse").count() > 0
    assert pag.locator("[data-tab-version] [data-btn-spinner]").count() == 0
    pendientes[0].abort()
    pag.locator("[data-toast-fallo]").wait_for(timeout=3000)
    assert hueco.locator(".animate-pulse").count() == 0
    assert pag.errores == []


@navegable
def test_si_se_cae_la_subida_no_se_reenvia_y_se_puede_reintentar(navegador):  # noqa: F811
    """El respaldo viejo volvía a mandar el formulario solo: podía quedar doble."""
    from buzon.models import MensajeBuzon

    pag, url = navegador
    pag.goto(url + reverse("buzon-nuevo"))
    for campo in pag.locator("form[enctype] :is(input[type=text], textarea):visible").all():
        campo.fill("Prueba de subida")
    for sel in pag.locator("form[enctype] select").all():
        sel.evaluate("s => { s.selectedIndex = s.options.length - 1; }")
    pag.locator('input[type="file"]').set_input_files({"name": "n.txt", "mimeType": "text/plain", "buffer": b"x"})
    intentos = []
    pag.route("**/*", lambda r: (intentos.append(1), r.abort()) if r.request.method == "POST" else r.continue_())
    boton = pag.locator('form[enctype] button[type="submit"]')
    boton.click()
    pag.locator("form [data-subida-estado]", has_text="No se pudo subir").wait_for(timeout=4000)
    pag.wait_for_timeout(300)
    assert len(intentos) == 1 and boton.is_enabled()
    pag.unroute("**/*")
    with pag.expect_navigation():
        boton.click()
    assert MensajeBuzon.objects.count() == 1


@navegable
def test_eliminar_un_proyecto_se_mantiene(navegador, proyecto_factory):  # noqa: F811
    """El reporte de Oscar: abrió «eliminar proyecto» y no pasó la animación."""
    from apps.los_proyectos.models import Proyecto

    proyecto = proyecto_factory()
    pag, url = navegador
    pag.goto(url + reverse("proyectos-detalle", args=[proyecto.pk]))
    pag.evaluate("u => htmx.ajax('GET', u, {target: '#modal-slot', swap: 'innerHTML'})",
                 reverse("proyectos-eliminar", args=[proyecto.pk]))
    boton = pag.locator("#modal-slot [data-mantener]")
    boton.wait_for()
    pag.wait_for_timeout(400)                         # la ventana termina de nacer
    pag.mouse.move(*_centro(boton))
    pag.mouse.down()
    pag.wait_for_timeout(300)
    assert pag.locator(".mantener-capa").count() == 1
    pag.mouse.up()
    pag.wait_for_timeout(700)
    assert Proyecto.objects.filter(pk=proyecto.pk).exists()
    pag.mouse.down()
    pag.wait_for_timeout(1900)
    pag.mouse.up()
    assert not Proyecto.objects.filter(pk=proyecto.pk).exists()
    assert pag.errores == []
