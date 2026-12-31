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


# ── #145: edición rápida desde la ficha del proveedor, y la miga ────────────

def test_145_la_ficha_del_proveedor_trae_la_edicion_rapida(client, admin):
    prov = _prov("Maracas Don José")
    srv = _servicio("Termo Bambú", prov)
    ajeno = _servicio("Gorra ajena")
    ficha = f"/catalogo/proveedores/{prov.pk}/"
    normal = client.get(ficha).content.decode()
    assert 'href="?editar=1"' in normal
    assert f"/catalogo/{srv.pk}/celda" not in normal

    html = client.get(f"{ficha}?editar=1").content.decode()
    celda = f'hx-post="/catalogo/{srv.pk}/celda"'
    assert celda in html and f"/catalogo/{ajeno.pk}/celda" not in html
    # Fuera del form de autoguardado: adentro, cada celda guardaría al proveedor.
    form = html.split('<form id="form-proveedor"', 1)[1].split("</form>", 1)[0]
    assert celda not in form


def test_145_sin_editar_productos_no_hay_edicion_rapida(client, usuario_factory):
    from cuentas.models import PermisoUsuario

    u = usuario_factory(rol="super_admin")
    PermisoUsuario.objects.update_or_create(
        usuario=u, modulo="catalogo", permiso="editar", defaults={"activo": False})
    client.force_login(u)
    prov = _prov("Maracas Don José")
    srv = _servicio("Termo Bambú", prov)
    html = client.get(f"/catalogo/proveedores/{prov.pk}/?editar=1").content.decode()
    assert f"/catalogo/{srv.pk}/celda" not in html and 'href="?editar=1"' not in html


def test_costo_y_precio_piden_editar_precios(client, usuario_factory):
    from cuentas.models import PermisoUsuario

    u = usuario_factory(rol="super_admin")
    client.force_login(u)
    srv = _servicio("Termo Bambú")
    costo, precio = srv.costo, srv.precio_base
    aviso = "Te falta el permiso Editar precios"
    assert aviso not in client.get("/catalogo/?editar=1").content.decode()

    PermisoUsuario.objects.update_or_create(
        usuario=u, modulo="catalogo", permiso="editar_precios", defaults={"activo": False})
    client.force_login(u)
    assert client.get("/catalogo/?editar=1").content.decode().count(aviso) == 2
    for campo in ("costo", "precio_base"):
        assert client.post(f"/catalogo/{srv.pk}/celda", {"campo": campo, "valor": "999"}).status_code == 403
    assert client.post(f"/catalogo/{srv.pk}/celda", {"campo": "nombre", "valor": "Termo"}).status_code == 204
    # La ficha completa no manda el precio (sale bloqueado): igual se guarda, y uno
    # colado en el POST no entra.
    datos = {"categoria": srv.categoria_id, "costo": costo}
    for nombre, extra in (("Termo dos", {}), ("Termo tres", {"precio_base": "999"})):
        r = client.post(f"/catalogo/{srv.pk}/editar", {**datos, "nombre": nombre, **extra})
        assert r.status_code == 302
        srv.refresh_from_db()
        assert (srv.nombre, srv.costo, srv.precio_base) == (nombre, costo, precio)


def test_145_la_miga_termina_en_el_producto_y_sobrevive_a_la_pregunta(client, admin):
    prov = _prov("Maracas Don José")
    srv = _servicio("Termo Bambú", prov)
    cola = f"desde=proveedor:{prov.pk}"
    resp = client.get(f"/catalogo/{srv.pk}/editar?{cola}")
    assert [m["label"] for m in resp.context["breadcrumb_trail"]] == [
        "Productos", "Proveedores", "Maracas Don José", "Termo Bambú"]

    resp = client.post(f"/catalogo/{srv.pk}/propagar-proveedor", {"anterior": prov.pk},
                       HTTP_HX_REQUEST="true",
                       HTTP_HX_CURRENT_URL=f"https://taller.test/catalogo/{srv.pk}/editar?{cola}")
    assert resp["HX-Redirect"] == f"/catalogo/{srv.pk}/editar?{cola}"


# ── #146: la foto desde el alta ─────────────────────────────────────────────

def _alta(client, archivo, **headers):
    from apps.el_catalogo.models import CategoriaServicio
    cat, _ = CategoriaServicio.objects.get_or_create(nombre="Textil Dic30")
    return client.post("/catalogo/nuevo", {
        "nombre": "Playera con foto", "categoria": cat.pk, "precio_base": "100", "costo": "40",
        "activo": "on", "imagen": archivo}, **headers)


def _png(nombre="foto.png", tipo="image/png"):
    from django.core.files.uploadedfile import SimpleUploadedFile
    return SimpleUploadedFile(nombre, b"\x89PNG\r\n\x1a\nx", content_type=tipo)


@pytest.fixture
def subidas(monkeypatch):
    from lib.adjuntos import ResultadoAdjunto
    hechas = []

    def _subir(archivo, subcarpeta=None):
        hechas.append((archivo.name, subcarpeta))
        return ResultadoAdjunto(ok=True, data={"id": "foto-1", "webViewLink": "https://x/1"})

    monkeypatch.setattr("lib.adjuntos.subir", _subir)
    return hechas


def test_146_el_alta_guarda_la_foto(client, admin, subidas):
    from apps.el_catalogo.models import Servicio
    resp = _alta(client, _png(), HTTP_HX_REQUEST="true")
    assert resp.status_code == 204
    assert Servicio.objects.get(nombre="Playera con foto").imagen_file_id == "foto-1"
    assert subidas == [("foto.png", "Productos")]


def test_146_un_archivo_invalido_no_crea_el_producto(client, admin, subidas):
    from apps.el_catalogo.models import Servicio
    resp = _alta(client, _png("virus.exe", "application/x-msdownload"))
    assert resp.status_code == 200 and resp.context["form"].non_field_errors()
    assert "vuelve a poner la foto" in resp.content.decode()
    assert not Servicio.objects.filter(nombre="Playera con foto").exists()
    assert subidas == []


def test_146_si_la_subida_falla_el_producto_queda_y_se_avisa(client, admin, monkeypatch):
    from apps.el_catalogo.models import Servicio
    from django.contrib.messages import get_messages

    from lib.adjuntos import ResultadoAdjunto
    monkeypatch.setattr("lib.adjuntos.subir",
                        lambda archivo, subcarpeta=None: ResultadoAdjunto(ok=False, error="Sin disco."))
    resp = _alta(client, _png())
    assert resp.status_code == 302
    assert Servicio.objects.get(nombre="Playera con foto").imagen_file_id == ""
    assert any("Sin disco." in str(m) for m in get_messages(resp.wsgi_request))


@pytest.mark.parametrize("htmx,multipart", [
    (True, 'hx-encoding="multipart/form-data"'), (False, 'enctype="multipart/form-data"')])
def test_146_las_dos_altas_traen_el_recuadro(client, admin, htmx, multipart):
    html = client.get("/catalogo/nuevo", **({"HTTP_HX_REQUEST": "true"} if htmx else {})).content.decode()
    assert "data-img-local" in html and 'name="imagen"' in html and multipart in html


# ── #147: la ficha del cliente se edita en su lugar ─────────────────────────

@pytest.fixture
def cliente_con_contactos(db):
    from apps.la_cartera.models import Cliente, ClienteContacto
    cli = Cliente.objects.create(razon_social="HELADOS NORTE", telefono="55 1111")
    ana = ClienteContacto.objects.create(cliente=cli, nombre="Ana", telefono="55 1111", principal=True)
    beto = ClienteContacto.objects.create(cliente=cli, nombre="Beto")
    return cli, ana, beto


def _celda(client, cli, **datos):
    return client.post(f"/cartera/{cli.pk}/celda", datos)


def test_147_notas_y_contactos_se_guardan_en_la_ficha(client, admin, cliente_con_contactos):
    cli, ana, beto = cliente_con_contactos
    html = client.get(f"/cartera/{cli.pk}/").content.decode()
    assert html.count(f'"contacto": "{beto.pk}"') == 4 and '"campo": "notas"' in html

    assert _celda(client, cli, campo="notas", valor="Paga los viernes").status_code == 204
    assert _celda(client, cli, campo="telefono", valor="55 2222", contacto=ana.pk).status_code == 204
    assert _celda(client, cli, campo="puesto", valor="Compras", contacto=beto.pk).status_code == 204
    cli.refresh_from_db()
    beto.refresh_from_db()
    # El principal se espeja al cliente; el otro no lo toca.
    assert (cli.notas, cli.telefono, beto.puesto) == ("Paga los viernes", "55 2222", "Compras")


def test_147_no_acepta_datos_malos_ni_contactos_de_otro(client, admin, cliente_con_contactos):
    from apps.la_cartera.models import Cliente, ClienteContacto
    cli, ana, _ = cliente_con_contactos
    ajeno = ClienteContacto.objects.create(
        cliente=Cliente.objects.create(razon_social="OTRO"), nombre="Ajeno")
    assert _celda(client, cli, campo="email", valor="no-es-correo", contacto=ana.pk).status_code == 400
    assert _celda(client, cli, campo="nombre", valor=" ", contacto=ana.pk).status_code == 400
    assert _celda(client, cli, campo="principal", valor="1", contacto=ana.pk).status_code == 400
    assert _celda(client, cli, campo="nombre", valor="X", contacto=ajeno.pk).status_code == 400
    ana.refresh_from_db()
    ajeno.refresh_from_db()
    assert (ana.nombre, ana.email, ajeno.nombre) == ("Ana", "", "Ajeno")


def test_147_sin_permiso_de_editar_la_ficha_es_de_lectura(client, usuario_factory, cliente_con_contactos):
    client.force_login(usuario_factory(rol="contador"))  # ve la cartera, no la edita
    cli, *_ = cliente_con_contactos
    resp = client.get(f"/cartera/{cli.pk}/")
    assert resp.status_code == 200
    assert f"/cartera/{cli.pk}/celda" not in resp.content.decode()
    assert _celda(client, cli, campo="notas", valor="x").status_code == 403
