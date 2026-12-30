"""Pendientes del Buzón en Proyectos/Tareas: #120, #140, #142 y #154."""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

import pytest
from django.urls import reverse

pytestmark = [pytest.mark.django_db, pytest.mark.taller]

HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def admin(client, usuario_factory):
    u = usuario_factory(rol="super_admin")
    client.force_login(u)
    return u


def _tarea(proyecto, **kw):
    from apps.el_pizarron.models import Tarea
    return Tarea.objects.create(proyecto=proyecto, **{"titulo": "Cortar vinil", **kw})


# ── #120: editar en el renglón ───────────────────────────────────────────────


def test_el_renglon_guarda_un_campo_sin_tocar_los_demas(
        client, admin, usuario_factory, proyecto_factory):
    otra = usuario_factory(rol="disenador")
    t = _tarea(proyecto_factory(), asignada_a=admin, prioridad="alta",
               fecha_compromiso=dt.date(2026, 10, 20))
    url = reverse("pizarron-editar-tarea-campo", args=[t.pk])
    for campo, valor in (("titulo", "Cortar lona"), ("asignada_a", str(otra.pk)),
                         ("fecha_compromiso", "2026-10-25")):
        assert client.post(url, {campo: valor}, **HTMX).status_code == 204
    t.refresh_from_db()
    assert (t.titulo, t.asignada_a_id, t.fecha_compromiso) == (
        "Cortar lona", otra.pk, dt.date(2026, 10, 25))
    assert t.prioridad == "alta"
    assert t.responsables.filter(pk=otra.pk).exists()


@pytest.mark.parametrize("campo", ["titulo", "asignada_a", "fecha_compromiso"])
def test_el_renglon_vacio_no_se_guarda_y_dice_por_que(client, admin, proyecto_factory, campo):
    t = _tarea(proyecto_factory(), asignada_a=admin, fecha_compromiso=dt.date(2026, 10, 20))
    r = client.post(reverse("pizarron-editar-tarea-campo", args=[t.pk]), {campo: ""}, **HTMX)
    html = r.content.decode()
    assert r.status_code == 200
    assert "No se guardó:" in html
    assert f'id="tarea-fila-{t.pk}"' in html and "Cortar vinil" in html
    t.refresh_from_db()
    assert (t.titulo, t.asignada_a_id, t.fecha_compromiso) == (
        "Cortar vinil", admin.pk, dt.date(2026, 10, 20))


def test_el_renglon_respeta_quien_ve_el_proyecto(client, usuario_factory, proyecto_factory):
    t = _tarea(proyecto_factory())
    client.force_login(usuario_factory(rol="disenador"))
    r = client.post(reverse("pizarron-editar-tarea-campo", args=[t.pk]), {"titulo": "Ajeno"}, **HTMX)
    assert r.status_code == 403
    t.refresh_from_db()
    assert t.titulo == "Cortar vinil"


def test_los_campos_del_renglon_no_viajan_en_el_autoguardado(client, admin, proyecto_factory):
    """Viven dentro del form del proyecto: sin `name` y frenando su `change`."""
    p = proyecto_factory()
    t = _tarea(p, asignada_a=admin)
    html = client.get(reverse("proyectos-detalle", args=[p.pk])).content.decode()
    url = reverse("pizarron-editar-tarea-campo", args=[t.pk])
    campos = [e for e in re.findall(r"<(?:input|select|textarea)\b[^>]*", html) if url in e]
    assert len(campos) == 3
    for etiqueta in campos:
        assert " name=" not in etiqueta
        assert 'hx-on:change="event.stopPropagation()"' in etiqueta


# ── #120: la lista de Tareas, por proyecto ───────────────────────────────────


def test_lista_agrupada_por_proyecto(client, admin, proyecto_factory):
    a, b = proyecto_factory(nombre="Alfa"), proyecto_factory(nombre="Beta")
    hoy = dt.date.today()
    _tarea(a, titulo="Alfa tarde", fecha_compromiso=hoy + dt.timedelta(9))
    _tarea(b, titulo="Beta en medio", fecha_compromiso=hoy + dt.timedelta(5))
    _tarea(a, titulo="Alfa pronto", fecha_compromiso=hoy)
    url = reverse("tareas-lista")
    r = client.get(url, {"agrupar": "proyecto"})
    assert [(p.nombre, [t.titulo for t in ts]) for p, ts in r.context["grupos"]] == [
        ("Alfa", ["Alfa pronto", "Alfa tarde"]), ("Beta", ["Beta en medio"])]
    html = r.content.decode()
    # Cada proyecto es su propia zona de arrastre, y los filtros no desagrupan.
    assert f'data-arr-grupo="tareas-filas-{a.pk}"' in html
    assert "?agrupar=proyecto&amp;estado=pendiente" in html
    # Sin agrupar sigue siendo una sola tabla por fecha.
    (sin_grupo,) = client.get(url).context["grupos"]
    assert [t.titulo for t in sin_grupo[1]] == ["Alfa pronto", "Beta en medio", "Alfa tarde"]


def test_lista_agrupada_vacia(client, admin):
    assert "Sin tareas" in client.get(
        reverse("tareas-lista"), {"agrupar": "proyecto"}).content.decode()


# ── #140: el evento abre su modal corto ──────────────────────────────────────


def _evento_html(html, tipo):
    return next(e for e in re.findall(r"<span data-arr-item=[^>]*>", html)
                if f'data-ev-tipo="{tipo}"' in e)


def test_calendario_abre_el_modal_corto_directo(client, admin, proyecto_factory):
    from apps.el_pizarron.models import Evento
    from django.utils import timezone
    p = proyecto_factory(fecha_compromiso=timezone.now())
    hoy = timezone.localdate()
    t = _tarea(p, fecha_compromiso=hoy)
    ev = Evento.objects.create(titulo="Feriado", fecha_inicio=hoy)
    html = client.get(reverse("calendario-index")).content.decode()
    for tipo, url in (("tarea", reverse("pizarron-editar-tarea-rapido", args=[t.pk])),
                      ("entrega", reverse("proyectos-editar-fechas", args=[p.pk])),
                      ("evento", reverse("calendario-evento-editar", args=[ev.pk]))):
        etiqueta = _evento_html(html, tipo)
        assert f'hx-get="{url}"' in etiqueta
        assert "click consume" in etiqueta  # sin esto abre también el del día


def test_la_entrega_sin_permiso_de_editar_cae_al_dia(client, usuario_factory, proyecto_factory):
    from apps.los_proyectos.models import ProyectoAsignacion
    from django.utils import timezone
    u = usuario_factory(rol="disenador")
    p = proyecto_factory(fecha_compromiso=timezone.now())
    ProyectoAsignacion.objects.create(proyecto=p, usuario=u)
    client.force_login(u)
    html = client.get(reverse("calendario-index")).content.decode()
    assert "hx-get" not in _evento_html(html, "entrega")


# ── #142: duplicar la versión elegida ────────────────────────────────────────


@pytest.fixture
def cotizado(admin, proyecto_factory):
    """Proyecto cuya v1 se cotizó a 220 y que después cambió de precio y creció."""
    from apps.cotizaciones import services
    from apps.el_catalogo.models import CategoriaServicio, Servicio
    from apps.los_proyectos.models import ProyectoProducto, ProyectoProductoProceso
    cat, _ = CategoriaServicio.objects.get_or_create(nombre="Producción")
    srv = Servicio.objects.create(nombre="Playera", precio_base="220", costo="40", categoria=cat)
    p = proyecto_factory(nombre="Jeep", creado_por=admin)
    linea = ProyectoProducto.objects.create(
        proyecto=p, servicio=srv, nombre_proyecto="Playera Janet", cantidad=29, merma=1,
        precio_unitario=Decimal("220"), costo_unitario=Decimal("40"), imagen_file_id="foto-janet")
    ProyectoProductoProceso.objects.create(
        producto=linea, tipo="impresion", costo=Decimal("39"), por_pieza=True)
    cot = services.generar_desde_proyecto(p, admin)
    linea.cantidad, linea.precio_unitario = 5, Decimal("100")
    linea.save()
    ProyectoProducto.objects.create(proyecto=p, servicio=srv, nombre_proyecto="Gorra", cantidad=1)
    return {"p": p, "cot": cot, "srv": srv}


def _duplicar(client, p, version):
    from apps.los_proyectos.models import Proyecto
    r = client.post(reverse("proyectos-duplicar", args=[p.pk]),
                    {"nombre": "Clon", "version": version}, **HTMX)
    return r, Proyecto.objects.filter(nombre="Clon").first()


def test_duplicar_la_version_elegida(client, cotizado):
    p, cot = cotizado["p"], cotizado["cot"]
    modal = client.get(reverse("proyectos-duplicar", args=[p.pk]), **HTMX).content.decode()
    assert f'<option value="{cot.pk}">{cot.version_label}' in modal
    r, clon = _duplicar(client, p, cot.pk)
    assert r.status_code == 204
    linea = clon.productos.get()  # la Gorra no estaba en la v1
    assert (linea.nombre_proyecto, linea.cantidad, linea.merma, linea.precio_unitario) == (
        "Playera Janet", 29, 1, Decimal("220"))
    assert linea.imagen_file_id == "foto-janet"
    assert linea.procesos.get().costo == Decimal("39")
    # El original no se toca.
    assert p.productos.count() == 2
    assert p.productos.get(nombre_proyecto="Playera Janet").cantidad == 5


def test_duplicar_lo_actual_sigue_igual(client, cotizado):
    _, clon = _duplicar(client, cotizado["p"], "actual")
    assert sorted(clon.productos.values_list("nombre_proyecto", "cantidad")) == [
        ("Gorra", 1), ("Playera Janet", 5)]


def test_duplicar_version_ajena_o_basura_no_crea_nada(client, cotizado, proyecto_factory):
    for p, version in ((proyecto_factory(), cotizado["cot"].pk), (cotizado["p"], "x")):
        r, clon = _duplicar(client, p, version)
        assert r.status_code == 404 and clon is None


def test_duplicar_avisa_lo_que_ya_no_esta_en_el_catalogo(client, cotizado):
    cotizado["cot"].productos_version.update(servicio=None)
    _, clon = _duplicar(client, cotizado["p"], cotizado["cot"].pk)
    assert clon.productos.count() == 0
    html = client.get(reverse("proyectos-detalle", args=[clon.pk])).content.decode()
    assert "ya no existen en el catálogo" in html


# ── #154: archivar desde el Kanban y ver las archivadas ──────────────────────


def test_kanban_archiva_desde_la_tarjeta(client, admin, proyecto_factory):
    t = _tarea(proyecto_factory(), titulo="Tarjeta", asignada_a=admin)
    url = reverse("pizarron-archivar-tarea", args=[t.pk])
    html = client.get("/tareas/?f=1").content.decode()
    assert f'hx-post="{url}"' in html and "Archivar tarea" in html
    client.post(url, **HTMX)
    html = client.get("/tareas/?f=1&archivadas=1").content.decode()
    assert f'hx-post="{url}"' in html and "Desarchivar tarea" in html


def test_kanban_solo_ofrece_archivar_lo_que_deja(client, usuario_factory, proyecto_factory):
    from apps.los_proyectos.models import ProyectoAsignacion
    u = usuario_factory(rol="disenador")
    mio, ajeno = proyecto_factory(), proyecto_factory()
    ProyectoAsignacion.objects.create(proyecto=mio, usuario=u)
    propia, prestada = _tarea(mio), _tarea(ajeno, titulo="Prestada", asignada_a=u)
    client.force_login(u)
    html = client.get("/tareas/?f=1").content.decode()
    assert "Prestada" in html
    for t, ofrece in ((propia, True), (prestada, False)):
        url = reverse("pizarron-archivar-tarea", args=[t.pk])
        assert (f'hx-post="{url}"' in html) is ofrece
        assert (client.post(url, **HTMX).status_code == 200) is ofrece


def test_el_proyecto_enlaza_sus_archivadas(client, admin, proyecto_factory):
    p = proyecto_factory()
    url = reverse("proyectos-detalle", args=[p.pk])
    assert "📦 Archivadas" not in client.get(url).content.decode()
    t = _tarea(p, titulo="Guardada", archivada=True)
    _tarea(proyecto_factory(), titulo="De otro proyecto", archivada=True)
    html = client.get(url).content.decode()
    assert "📦 Archivadas (1)" in html
    assert reverse("pizarron-detalle-tarea", args=[t.pk]) in html
    assert "De otro proyecto" not in html
