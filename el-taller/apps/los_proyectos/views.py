import contextlib
from decimal import Decimal

from apps.la_cartera.models import Cliente
from apps.los_proyectos.forms import (
    AsignacionForm,
    CambiarEstadoForm,
    EditarEconomicoForm,
    EditarFechasForm,
    ProyectoForm,
    ProyectoProductoForm,
    ProyectoProductoFormSet,
    ProyectoProductoFormSetDetalle,
    ProyectoProductoFormSetEdit,
)
from apps.los_proyectos.models import (
    ESTADOS_PROYECTO,
    ROLES_PROYECTO,
    EstadoProyecto,
    MotivoCancelacion,
    Proyecto,
    ProyectoAsignacion,
    ProyectoProducto,
    ProyectoProductoEscala,
    ProyectoProductoProceso,
    ProyectoProductoVenta,
)
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from lib import edicion
from lib.busqueda import q_texto
from lib.permisos import (
    puede,
    puede_archivar_proyecto,
    puede_asignar_proyecto,
    puede_cambiar_estado_proyecto,
    puede_comentar_interno,
    puede_crear_proyecto,
    puede_editar_proyecto,
    puede_eliminar_proyecto,
    puede_ver_finanzas,
    puede_ver_proyecto,
    puede_ver_todos_proyectos,
)
from lib.portavoz import emitir
from lib.portavoz_eventos import EventoPortavoz
from papeleo.ligado import contexto_ficha


def _servicios_datos_json():
    """Mapa {servicio_id: {precio, costo, categoria, proveedor_id, proveedor}}
    para que el form de Proyecto pre-llene precio/costo + PROVEEDOR al elegir un
    producto y filtre el selector por Categoría. El proveedor es el primero
    asignado al producto en el catálogo (LC 2026-07: autocompletar proveedor)."""
    import json

    from apps.el_catalogo.models import Servicio
    datos = {}
    from apps.el_catalogo import procesos as procesos_catalogo
    qs = (
        Servicio.objects.filter(activo=True)
        .select_related("proveedor_principal")
        .prefetch_related("proveedores")
    )
    for s in qs:
        # LC 2026-08-04: el principal es explícito (`proveedor_principal`), no
        # «el primero alfabético» de la M2M — ver Servicio.proveedor_default.
        prov = s.proveedor_default
        datos[str(s.pk)] = {
            # `nombre` limpio del producto (sin el sufijo "- Proveedor" que trae
            # la etiqueta del <option>) para el resumen compacto de la tarjeta.
            "nombre": s.nombre,
            "precio": str(s.precio_base or 0),
            "costo": str(s.costo or 0),
            "categoria": str(s.categoria_id or ""),
            "proveedor_id": str(prov.pk) if prov else "",
            "proveedor": prov.razon_social if prov else "",
            # LC 2026-07-25: impresión + procesos adicionales que el producto
            # trae del catálogo. La tarjeta los pre-llena al elegir el producto
            # (solo si aún no tiene procesos capturados).
            "procesos": procesos_catalogo.normalizados(s),
        }
    return json.dumps(datos)


def _proveedores_activos():
    """Proveedores activos para los selects (principal + impresión)."""
    from apps.el_catalogo.models import Proveedor
    return list(Proveedor.objects.filter(activo=True).order_by("razon_social"))


def _proveedores_panel(proyecto):
    """Panel de proveedores del proyecto (reporte Oscar, redISEÑO):

    Por proveedor: total sin IVA, toggle de IVA propio del proyecto (default
    prendido), total con IVA, y los CONCEPTOS que nos provee (producto o
    impresión) con `cantidad (piezas-con-merma)` y costo unitario. Fusiona la
    asignación explícita (tipo entregan/recogemos, compromiso, contacto)."""
    iva_fraccion = proyecto.iva_tasa_efectiva
    # Toggle de IVA por proveedor — solo este proyecto. Sin fila ⇒ True.
    iva_map = {r.proveedor_id: r.aplica_iva for r in proyecto.proveedores_iva.all()}
    asignados = {
        pv.proveedor_id: pv
        for pv in proyecto.proveedores_asignados.select_related("proveedor").all()
    }
    acc: dict[int, dict] = {}

    def _slot(prov):
        return acc.setdefault(
            prov.pk, {"proveedor": prov, "total": Decimal("0.00"), "conceptos": []}
        )

    for pp in proyecto.productos_incluidos:
        piezas = pp.piezas_efectivas
        # LC 2026-07-25: si le pusiste un nombre propio al producto DENTRO del
        # proyecto, ése es el que se lee aquí también (`nombre_visible` es la
        # fuente única del nombre del producto en el proyecto).
        nombre_prod = pp.nombre_visible
        if pp.proveedor_id:
            s = _slot(pp.proveedor)
            s["total"] += pp.costo_total_linea
            s["conceptos"].append({
                "nombre": nombre_prod, "cantidad": pp.cantidad_efectiva, "piezas": piezas,
                "costo_unit": pp.costo_efectivo, "fijo": None,
            })
        for proc in pp.procesos.all():
            # Impresión (siempre con proveedor) u operativo con proveedor ligado
            # por @ (ticket UX 2026-07): ambos suman a su proveedor en el panel.
            if proc.proveedor_id:
                s = _slot(proc.proveedor)
                # El efectivo: una escala activa puede pisar el costo de impresión.
                c = proc.costo_efectivo
                if proc.tipo == "impresion":
                    nombre = f"Impresión · {nombre_prod}"
                else:
                    nombre = proc.descripcion or f"Gasto · {nombre_prod}"
                if proc.por_pieza_efectivo:
                    s["total"] += c * piezas
                    s["conceptos"].append({
                        "nombre": nombre, "cantidad": pp.cantidad_efectiva, "piezas": piezas,
                        "costo_unit": c, "fijo": None,
                    })
                else:
                    s["total"] += c
                    s["conceptos"].append({
                        "nombre": nombre, "cantidad": None, "piezas": None,
                        "costo_unit": None, "fijo": c,
                    })

    def _fila(prov, total, conceptos, asignacion):
        aplica = iva_map.get(prov.pk, True)
        total = total.quantize(Decimal("0.01"))
        iva = (total * iva_fraccion).quantize(Decimal("0.01")) if aplica else Decimal("0.00")
        return {
            "proveedor": prov, "total": total, "aplica_iva": aplica, "iva": iva,
            "total_con_iva": (total + iva).quantize(Decimal("0.01")),
            "conceptos": conceptos, "asignacion": asignacion,
        }

    filas, vistos = [], set()
    for pid, s in sorted(acc.items(), key=lambda kv: kv[1]["total"], reverse=True):
        vistos.add(pid)
        filas.append(_fila(s["proveedor"], s["total"], s["conceptos"], asignados.get(pid)))
    for pid, pv in asignados.items():
        if pid not in vistos:
            filas.append(_fila(pv.proveedor, Decimal("0.00"), [], pv))
    return filas


def _gastos_sin_proveedor(proyecto):
    """Los gastos de procesos que no están ligados a nadie (LC 2026-08-07, Oscar).

    Antes no salían en ningún lado: el recuadro de Proveedores sólo acumula lo
    que tiene proveedor, así que un gasto operativo suelto desaparecía de la
    vista. Aquí se listan al pie del recuadro con su botón para ligarlos.

    La impresión siempre lleva proveedor, así que en la práctica son los gastos
    operativos. Los productos sin proveedor no entran: su selector ya vive en la
    tarjeta del producto.
    """
    sueltos = []
    for pp in proyecto.productos_incluidos:
        piezas = pp.piezas_efectivas
        for proc in pp.procesos.all():
            if proc.proveedor_id:
                continue
            costo = Decimal(str(proc.costo or 0))
            if costo <= 0:
                continue
            monto = (costo * piezas) if proc.por_pieza else costo
            sueltos.append({
                "pk": proc.pk,
                "nombre": proc.descripcion or f"Gasto · {pp.nombre_visible}",
                "producto": pp.nombre_visible,
                "monto": monto.quantize(Decimal("0.01")),
                "por_pieza": proc.por_pieza,
                "piezas": piezas if proc.por_pieza else None,
            })
    return sueltos


def _ctx_proveedores(proyecto):
    """Todo lo que necesita el recuadro de Proveedores, en un solo lugar: las
    tarjetas por proveedor, los gastos que quedaron sueltos y el catálogo para
    ligarlos."""
    return {
        "proveedores_panel": _proveedores_panel(proyecto),
        "gastos_sin_proveedor": _gastos_sin_proveedor(proyecto),
        "proveedores_para_ligar": _proveedores_activos(),
    }


def _anotar_procesos(formset):
    """Para render (GET): anota en cada form su proceso de impresión y la lista
    de procesos operativos, para prellenar la tarjeta."""
    for form in formset.forms:
        inst = getattr(form, "instance", None)
        impresion, operativos = None, []
        if inst and inst.pk:
            for p in inst.procesos.all().order_by("orden", "creado_en"):
                if p.tipo == "impresion" and impresion is None:
                    impresion = p
                elif p.tipo == "operativo":
                    operativos.append(p)
        form.proc_impresion = impresion
        form.procs_operativos = operativos
        # LC 2026-07-26: procesos de VENTA (lo que se le cobra aparte al cliente).
        form.procs_venta = (list(inst.ventas.all().order_by("orden", "creado_en"))
                            if inst and inst.pk else [])
        # LC 2026-08-17: escalas de volumen (Opción B, C…) de la línea viva. La
        # pestaña de una versión las arma desde su JSON (ver `services_version`).
        form.escalas = (list(inst.escalas.all().order_by("orden", "creado_en"))
                        if inst and inst.pk else [])
        # El radio de la Opción A va marcado cuando NINGUNA escala manda.
        form.escala_activa = next((e for e in form.escalas if e.activa), None)
    _anotar_tareas(formset)


def _anotar_tareas(formset):
    """Anota en cada form las tareas ligadas a esa línea (LC 2026-08-28, nota 6).

    UNA consulta para todo el formset, no una por tarjeta: `_anotar_procesos` ya
    paga un viaje por línea y no hay por qué sumarle otro (lección de
    S-Latencia-Ago24). Las archivadas no cuentan — están escondidas del Pizarrón
    y de las listas, y aquí también.
    """
    pks = [f.instance.pk for f in formset.forms if getattr(f.instance, "pk", None)]
    por_producto: dict[int, list] = {pk: [] for pk in pks}
    if pks:
        for t in _tareas_ligadas(pks):
            por_producto[t.producto_id].append(t)
    for f in formset.forms:
        f.tareas = por_producto.get(getattr(f.instance, "pk", None), [])


def _tareas_ligadas(pks):
    """Las tareas vigentes colgadas de estas líneas, en el orden de la tarjeta.
    **Una sola consulta** — la comparten el formset y el repintado del bloque
    tras crear una tarea rápida (así no hay dos criterios de «qué se lista»)."""
    from apps.el_pizarron.models import Tarea
    return (Tarea.objects.filter(producto_id__in=list(pks), archivada=False)
            .select_related("asignada_a")
            .order_by("fecha_compromiso", "orden", "pk"))


def _sync_procesos_formset(formset):
    """Tras formset.save(): sincroniza los procesos de cada línea que sobrevivió
    (no borrada, con pk) — los de producción y los de venta."""
    from .services_procesos import (
        sincronizar_escalas,
        sincronizar_procesos,
        sincronizar_ventas,
    )
    borrados = set(formset.deleted_forms)
    for form in formset.forms:
        if form in borrados:
            continue
        inst = getattr(form, "instance", None)
        if not inst or not inst.pk:
            continue
        sincronizar_procesos(inst, form.cleaned_data.get("procesos_json"))
        sincronizar_ventas(inst, form.cleaned_data.get("ventas_json"))
        # LC 2026-08-17: escalas de volumen (Opción B, C…).
        sincronizar_escalas(inst, form.cleaned_data.get("escalas_json"))


def _fmt_fechahora(dt):
    """Formatea un datetime aware como 'dd Mmm YYYY · HH:MM' en hora local."""
    if not dt:
        return "—"
    return timezone.localtime(dt).strftime("%d %b %Y · %H:%M")


def _proyectos_visibles(user, *, solo_archivados=False):
    """Queryset filtrado por permiso. Por default EXCLUYE archivados (LC 2026-07);
    con `solo_archivados=True` devuelve únicamente los archivados.

    `proyectos.ver_todos` → todos; `proyectos.ver` → los asignados; ninguno →
    nada (S-Deuda-Permisos: antes, por rol)."""
    base = Proyecto.objects.filter(archivado=True) if solo_archivados else Proyecto.activos.all()
    qs = base.select_related("cliente")
    if puede_ver_todos_proyectos(user):
        return qs
    if puede(user, "proyectos", "ver"):
        return qs.filter(asignaciones__usuario=user).distinct()
    return Proyecto.objects.none()


def _estados_para_filtro():
    """`[(slug, label)]` de los estados que se ofrecen como filtro.

    Oscar 2026-07-25: un estado que el super_admin oculta en Gerencia deja de
    aparecer aquí. El label también sale del catálogo (por si lo renombraron).
    """
    from apps.los_proyectos.templatetags.proyectos_extras import (
        _mapa_estados,
        estado_visible,
    )
    mapa = _mapa_estados()
    return [
        (slug, (mapa.get(slug) or {}).get("label") or label)
        for slug, label in ESTADOS_PROYECTO
        if estado_visible(slug)
    ]


@login_required
def lista(request):
    q = (request.GET.get("q") or "").strip()
    estado = request.GET.get("estado") or ""
    kpi_activo = (request.GET.get("kpi") or "").strip()
    # Mapeo KPI → conjunto de estados a filtrar (KPI hero clickeable).
    KPI_MAP = {
        "prospectos": ("por_cotizar",),
        "activos": ("en_proceso_diseno", "en_proceso_produccion"),
        "pausa": ("en_pausa",),
        "entregados": ("entregado",),
    }
    ver_archivados = request.GET.get("archivados") == "1"
    qs = _proyectos_visibles(request.user, solo_archivados=ver_archivados)
    if q:
        qs = qs.filter(q_texto(q, "nombre", "codigo", "cliente__razon_social"))
    if estado:
        qs = qs.filter(estado=estado)
    elif kpi_activo in KPI_MAP:
        qs = qs.filter(estado__in=KPI_MAP[kpi_activo])
    # LC 2026-07-25: «Cliente» también ordena (alfabético por razón social). El
    # mapa traduce la llave de la cabecera al campo real de DB.
    ORDEN_CAMPO = {"cliente": "cliente__razon_social"}
    orden_permitido = {"codigo", "nombre", "estado", "fecha_compromiso", "creado_en", "cliente"}
    orden = (request.GET.get("orden") or "-creado_en").strip()
    if orden.lstrip("-") not in orden_permitido:
        orden = "-creado_en"
    campo = orden.lstrip("-")
    orden_db = ("-" if orden.startswith("-") else "") + ORDEN_CAMPO.get(campo, campo)
    qs = qs.order_by(orden_db, "pk").prefetch_related("productos__servicio", "productos__variacion")
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    base = _proyectos_visibles(request.user)
    kpis = {
        "prospectos": base.filter(estado="por_cotizar").count(),
        "activos": base.filter(estado__in=("en_proceso_diseno", "en_proceso_produccion")).count(),
        "pausa": base.filter(estado="en_pausa").count(),
        "entregados": base.filter(estado="entregado").count(),
    }
    qs_filtros = []
    if q:
        qs_filtros.append(f"q={q}")
    if estado:
        qs_filtros.append(f"estado={estado}")
    if kpi_activo in KPI_MAP and not estado:
        qs_filtros.append(f"kpi={kpi_activo}")
    if ver_archivados:
        qs_filtros.append("archivados=1")
    querystring_base = "&".join(qs_filtros)
    archivados_count = _proyectos_visibles(request.user, solo_archivados=True).count()

    def _kpi_link(slug):
        if kpi_activo == slug and not estado:
            return "?"  # toggle off
        parts = []
        if q:
            parts.append(f"q={q}")
        parts.append(f"kpi={slug}")
        return "?" + "&".join(parts)
    # LC 2026-08-28: la columna de «duplicar» sólo existe para quien puede crear
    # proyectos. La cabecera se condiciona con ella — una celda sin cabecera (o al
    # revés) descuadra la tabla, que es la lección del sprint anterior.
    puede_crear = puede_crear_proyecto(request.user)
    cabeceras = [
        # S-LC-Feedback-V4: nombre es lo principal, código secundario.
        {"label": "Proyecto", "sort_key": "nombre"},
        {"label": "Cliente", "sort_key": "cliente"},
        {"label": "Estado", "sort_key": "estado"},
        {"label": "Compromiso", "sort_key": "fecha_compromiso"},
    ]
    if puede_crear:
        cabeceras.append({"label": "", "align": "right", "clase_th": "w-10"})
    return render(request, "proyectos/lista.html", {
        "proyectos": page_obj.object_list,
        "page_obj": page_obj,
        "q": q,
        "estado": estado,
        "estados_disponibles": _estados_para_filtro(),
        "orden_actual": orden,
        "querystring_base": querystring_base,
        "querystring_paginacion": "&".join(qs_filtros + ([f"orden={orden}"] if orden != "-creado_en" else [])),
        "cabeceras_proyectos": cabeceras,
        "puede_crear": puede_crear,
        "ver_archivados": ver_archivados,
        "archivados_count": archivados_count,
        "kpis": kpis,
        "kpi_links": {
            "prospectos": _kpi_link("prospectos"),
            "activos": _kpi_link("activos"),
            "pausa": _kpi_link("pausa"),
            "entregados": _kpi_link("entregados"),
        },
        "kpi_activos": {
            "prospectos": kpi_activo == "prospectos" and not estado,
            "activos": kpi_activo == "activos" and not estado,
            "pausa": kpi_activo == "pausa" and not estado,
            "entregados": kpi_activo == "entregados" and not estado,
        },
    })


@login_required
@ensure_csrf_cookie
def kanban(request):
    """Vista Kanban: columnas por estado, tarjetas movibles visualmente.

    `ensure_csrf_cookie` garantiza que la cookie `csrftoken` exista al cargar
    la página — el drag-and-drop hace POST a /cambiar-estado/ leyendo el token
    de esa cookie (no hay <form> visible que lo siembre). Sin esto, el POST
    salía con token vacío → 403 → "No se pudo cambiar el estado".
    """
    qs = _proyectos_visibles(request.user).prefetch_related(
        "productos__servicio", "productos__variacion",
        # LC revisión buzón: buscador ampliado (producto/proveedor/equipo/contacto).
        "productos__proveedor", "asignaciones__usuario", "cliente__contactos",
    )
    # C3 S-LC-Feedback-V6: dos filas. Arriba el flujo activo; abajo los
    # estados de cierre/pausa. Estados custom nuevos caen arriba por default.
    # LC Buzón §158/159: «En pausa» va primero en la fila inferior.
    SLUGS_FILA_ABAJO = ("en_pausa", "entregado", "cerrado", "cancelado")
    # Oscar 2026-07-25: un estado oculto en Gerencia no arma columna… salvo que
    # todavía tenga proyectos parados ahí (esconderlos sería perderlos de vista).
    from apps.los_proyectos.templatetags.proyectos_extras import estado_visible
    columnas = {}
    for slug, label in ESTADOS_PROYECTO:
        # LC 2026-08-04 R3: primero el orden manual del arrastre (compartido por
        # todo el equipo); entre iguales, el criterio de siempre.
        proyectos = list(qs.filter(estado=slug).order_by("orden_kanban", "fecha_compromiso", "-creado_en"))
        if not proyectos and not estado_visible(slug):
            continue
        columnas[slug] = {"slug": slug, "label": label, "proyectos": proyectos, "total": len(proyectos)}
    fila_arriba = [columnas[s] for s, _ in ESTADOS_PROYECTO if s not in SLUGS_FILA_ABAJO and s in columnas]
    fila_abajo = [columnas[s] for s in SLUGS_FILA_ABAJO if s in columnas]
    return render(request, "proyectos/kanban.html", {
        "fila_arriba": fila_arriba,
        "fila_abajo": fila_abajo,
        "puede_crear": puede_crear_proyecto(request.user),
    })


def _con_candado_de_estado(user, form):
    """El estado viaja en el form de edición (a la vista en la página completa,
    oculto en el detalle): sólo lo cambia quien tiene `proyectos.cambiar_estado`.
    Deshabilitado, Django ignora lo que llegue y se queda con el de la base."""
    if not puede_cambiar_estado_proyecto(user):
        form.fields["estado"].disabled = True
    return form


def _reconciliar_equipo(request, proyecto):
    """Equipo agrupado por rol (S-LC-Feedback-V7): una o varias personas por
    rol. Checkbox `equipo__<rol>` con value=<userpk>. Si una persona queda
    marcada en dos roles gana el último en ROLES_PROYECTO (la asignación es
    1 fila por persona por el UniqueConstraint proyecto+usuario)."""
    from cuentas.models.usuario import Usuario
    roles_validos = dict(ROLES_PROYECTO)
    activos = {u.pk: u for u in Usuario.objects.filter(is_active=True)}
    deseado: dict[int, str] = {}
    for slug in roles_validos:
        for pk_s in request.POST.getlist(f"equipo__{slug}"):
            try:
                pk = int(pk_s)
            except (TypeError, ValueError):
                continue
            if pk in activos:
                deseado[pk] = slug
    actuales = {a.usuario_id: a for a in proyecto.asignaciones.all()}
    for pk, rol in deseado.items():
        a = actuales.get(pk)
        if a is None:
            ProyectoAsignacion.objects.create(proyecto=proyecto, usuario=activos[pk], rol_en_proyecto=rol)
        elif a.rol_en_proyecto != rol:
            a.rol_en_proyecto = rol
            a.save(update_fields=["rol_en_proyecto"])
    for pk, a in actuales.items():
        if pk not in deseado:
            a.delete()


def _comentarios_proyecto_visibles(user, proyecto):
    """Comentarios del proyecto filtrados por visibilidad (es_interno)."""
    from lib.permisos import puede_ver_comentario
    qs = proyecto.comentarios.select_related("autor").order_by("creado_en")
    return [c for c in qs if puede_ver_comentario(user, c)]


def _ctx_equipo(proyecto):
    """Lista plana de usuarios activos con su estado asignado/rol — usada por la
    vista de SOLO LECTURA del detalle (sidebar de equipo del diseñador)."""
    from cuentas.models.usuario import Usuario
    asignados = {a.usuario_id: a.rol_en_proyecto for a in proyecto.asignaciones.all()}
    opciones = []
    for u in Usuario.objects.filter(is_active=True).order_by("nombre_completo", "email"):
        opciones.append({
            "usuario": u,
            "asignado": u.pk in asignados,
            "rol": asignados.get(u.pk, "disenador"),
        })
    return opciones


def _ctx_equipo_grupos(proyecto):
    """Equipo AGRUPADO POR ROL para el widget editable del detalle
    (S-LC-Feedback-V7). Para cada rol, todas las personas activas con un
    checkbox; permite elegir una o varias personas por rol."""
    from cuentas.models.usuario import Usuario
    asignados = {a.usuario_id: a.rol_en_proyecto for a in proyecto.asignaciones.all()}
    usuarios = list(Usuario.objects.filter(is_active=True).order_by("nombre_completo", "email"))
    grupos = []
    for slug, label in ROLES_PROYECTO:
        grupos.append({
            "slug": slug,
            "label": label,
            "personas": [{"usuario": u, "marcado": asignados.get(u.pk) == slug} for u in usuarios],
        })
    return grupos


def _primer_error(form, *formsets) -> str:
    """Primer error legible del form o de los formsets, para el indicador del
    autosave (V6 Bloque 5). '' si no hay (no debería pasar en rama inválida).

    Acepta varios formsets porque en el detalle puede haber dos: las líneas vivas
    y las de una pestaña de versión abierta (S-Ajustes-Ago12-B)."""
    formsets = [fs for fs in formsets if fs is not None]
    for f in [form, *[frm for fs in formsets for frm in fs.forms]]:
        for campo, errores in f.errors.items():
            etiqueta = "" if campo == "__all__" else f"{f.fields.get(campo).label if f.fields.get(campo) else campo}: "
            if errores:
                return f"{etiqueta}{errores[0]}"
    for fs in formsets:
        for e in fs.non_form_errors():
            return str(e)
    return ""


@login_required
def detalle(request, pk):
    # OJO (bug preexistente, cazado en S-Ajustes-Ago12-B): este `@login_required`
    # estaba pegado a `_primer_error`, el helper de arriba. Consecuencia: el
    # decorador trataba al `form` como si fuera el `request` (`request.user` →
    # `AttributeError`) y el autoguardado INVÁLIDO tronaba con 500 en vez de
    # mostrar el error legible que V6 puso ahí; y el detalle se quedó sin su
    # decorador (el acceso lo sostenía `puede_ver_proyecto`).
    proyecto = get_object_or_404(Proyecto.objects.select_related("cliente"), pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    puede_ed = puede_editar_proyecto(request.user, proyecto)
    es_htmx = _es_htmx(request)

    from .testigo import CAMPO_VERSION, contexto_version, edicion_proyecto, edicion_version
    estado_http = 200
    ctx_edicion = None
    if request.method == "POST" and puede_ed:
        form = _con_candado_de_estado(request.user, ProyectoForm(request.POST, instance=proyecto))
        formset = ProyectoProductoFormSetDetalle(request.POST, instance=proyecto)
        # S-Pendientes-Sep28 (Deploy 3): ANTES de validar —y de que `is_valid()`
        # escriba lo mandado sobre `proyecto` (§14 Bug D)— se pregunta si
        # guardar pisaría lo que alguien más cambió desde que se abrió la
        # pantalla. Si sí, no se guarda nada y se avisa.
        ed_proyecto = edicion_proyecto(proyecto, form, formset)
        # S-Ajustes-Ago12-B: si hay una pestaña de versión abierta, sus tarjetas
        # viajan en el MISMO POST (prefijo `ppv`) y se guardan con el mismo
        # autoguardado — así «Guardado» nunca miente.
        cot_version = None
        formset_version = None
        piezas = [ed_proyecto]
        if "ppv-TOTAL_FORMS" in request.POST:
            cot_version = _cotizacion_del_proyecto(
                proyecto, request.POST.get("ppv_cotizacion") or 0)
            if cot_version is not None:
                formset_version = _formset_version(cot_version, request.POST)
                # La pestaña lleva su propio testigo (se carga después de la
                # página). Se revisan juntas: el guardado es uno solo.
                piezas.append(edicion_version(cot_version, formset_version))
        choque = edicion.revisar_juntas(request, piezas)
        if choque is not None:
            ctx_edicion = edicion.contexto(request, testigo=choque.testigo, choque=choque)
            if es_htmx:
                return edicion.respuesta_choque_htmx(
                    request, ctx_edicion, indicador_id="guardado-indicador")
            estado_http = 409   # sin HTMX: la página vuelve con lo que mandó y el aviso
        version_ok = formset_version is None or formset_version.is_valid()
        if choque is None and form.is_valid() and formset.is_valid() and version_ok:
            # Render-V2: snapshot del estado ANTES de guardar, para el Undo
            # (Redis, coalescido). Se hace sobre una instancia fresca para no
            # capturar las mutaciones que el ModelForm ya aplicó al `instance`.
            import time as _time

            from . import services_undo
            with contextlib.suppress(Exception):
                services_undo.registrar_frame(
                    Proyecto.objects.get(pk=proyecto.pk), ahora_ts=_time.time())
            form.save()
            formset.save()
            _sync_procesos_formset(formset)
            if formset_version is not None:
                from . import services_version
                formset_version.save()
                # El documento de esa versión sigue a su pestaña: se le empuja lo
                # que ve el cliente (nombre, especificación, cantidad, precio y
                # las líneas de venta). **El PDF de una cotización ya enviada
                # cambia** — decisión de Oscar, tomada sabiéndolo.
                services_version.sincronizar_items(cot_version)
                # Su firma va en la cotización: si alguien más choca con esta
                # pestaña (o con la pantalla de la cotización), se sabe quién.
                edicion.firmar(cot_version, request.user,
                               edicion.ventana_posteada(request, CAMPO_VERSION))
                emitir(EventoPortavoz(
                    tipo="cotizacion.version_editada",
                    actor_id=request.user.pk, actor_email=request.user.email,
                    payload={"proyecto_id": proyecto.pk,
                             "cotizacion_id": cot_version.pk,
                             "version": cot_version.version},
                ))
            # ¿Se creó algún producto inline? Entonces hay que re-renderizar el
            # formset por OOB para que la tarjeta nueva traiga su pk y NO se
            # duplique en el siguiente autosave (bug que motivó el modal en V8).
            hubo_nuevos = bool(getattr(formset, "new_objects", None))
            # El equipo viaja en el mismo autoguardado; sólo lo toca quien asigna.
            if puede_asignar_proyecto(request.user):
                _reconciliar_equipo(request, proyecto)
            proyecto.recalcular_monto_estimado()
            proyecto.refresh_from_db()
            emitir(EventoPortavoz(
                tipo="proyecto.actualizado",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "campo": "detalle_inline"},
            ))
            # La firma del guardado: si alguien más choca con él, el aviso puede
            # decir quién fue (ningún modelo guarda `actualizado_por`).
            ventana = edicion.ventana_posteada(request)
            edicion.firmar(proyecto, request.user, ventana)
            # C7: autoguardado HTMX → refresca panel económico + proveedores +
            # indicador + estado del Undo (OOB).
            if es_htmx:
                ctx = {"proyecto": proyecto, "ok": True,
                       "form": ProyectoForm(instance=proyecto), "puede_editar": True,
                       **_ctx_proveedores(proyecto),
                       "pasos_undo": services_undo.pasos_disponibles(proyecto)}
                fs_fresco = ProyectoProductoFormSetDetalle(instance=proyecto)
                if hubo_nuevos:
                    from apps.el_catalogo.models import CategoriaServicio
                    _anotar_procesos(fs_fresco)
                    ctx.update({
                        "rerender_productos": True,
                        "formset": fs_fresco,
                        "categorias_disponibles": CategoriaServicio.objects.filter(activa=True),
                        "proveedores_activos": _proveedores_activos(),
                    })
                # El testigo nuevo viaja de regreso (OOB): lo que acabas de
                # guardar ya es lo que hay, así que el siguiente autoguardado de
                # esta misma ventana no choca contigo. Conserva la ventana.
                ctx["edicion"] = edicion.contexto(
                    request,
                    testigo=edicion_proyecto(proyecto, ctx["form"], fs_fresco).testigo(ventana=ventana))
                if formset_version is not None:
                    # Igual con la pestaña de la versión: su testigo nuevo, con
                    # la ventana de la pestaña.
                    ctx["edicion_version"] = contexto_version(
                        cot_version,
                        edicion_version(cot_version, _formset_version(cot_version)).testigo(
                            ventana=edicion.ventana_posteada(request, CAMPO_VERSION)))
                return render(request, "proyectos/_guardado_oob.html", ctx)
            messages.success(request, "Proyecto guardado.")
            return redirect("proyectos-detalle", pk=proyecto.pk)
        if es_htmx:
            # V6 Bloque 5: el autosave fallido era silencioso (solo "✕") y el
            # usuario creía que su cambio (p.ej. el toggle de incluir) se había
            # guardado. Ahora el OOB lleva el primer error legible.
            return render(request, "proyectos/_guardado_oob.html",
                          {"proyecto": proyecto, "ok": False,
                           "form": form, "puede_editar": True,
                           "error_detalle": _primer_error(form, formset, formset_version),
                           **_ctx_proveedores(proyecto)}, status=200)
        if ctx_edicion is None:
            # Sin HTMX y con errores de validación: se sigue editando sobre lo
            # que se abrió, así que el testigo es el que llegó.
            ctx_edicion = edicion.contexto(request, testigo=ed_proyecto.testigo_para(request))
    else:
        form = _con_candado_de_estado(request.user, ProyectoForm(instance=proyecto))
        formset = ProyectoProductoFormSetDetalle(instance=proyecto)
        if puede_ed:
            ctx_edicion = edicion.contexto(
                request, testigo=edicion_proyecto(proyecto, form, formset).testigo())

    from apps.el_catalogo.models import CategoriaServicio
    from apps.el_pizarron.models.estado_tarea import EstadoTarea

    from cuentas.models.usuario import Usuario
    _anotar_procesos(formset)
    from . import gastos, services_undo
    # LC 2026-07: la alerta pasa a "pagos pendientes sin registrar" y vive
    # abajo, en el recuadro de egresos. Sale de producción en adelante.
    pagos_pendientes = gastos.pagos_pendientes_de(proyecto) if gastos.debe_mostrar_alerta_pagos(proyecto) else []
    pagos_desglose = gastos.desglose_iva(proyecto, pagos_pendientes) if pagos_pendientes else None
    # LC 2026-07-26 (Oscar): el recuadro se agrupa por proveedor — a cada uno se
    # le paga UNA vez, no por producto/proceso.
    pagos_grupos = gastos.grupos_pagos_pendientes_de(proyecto) if pagos_pendientes else []
    return render(request, "proyectos/detalle.html", {
        "proyecto": proyecto,
        "form": form,
        "formset": formset,
        "puede_editar": puede_ed,
        # Crear (duplicar), asignar y cambiar de estado van aparte de editar.
        "puede_crear": puede_crear_proyecto(request.user),
        "puede_asignar": puede_asignar_proyecto(request.user),
        "puede_cambiar_estado": puede_cambiar_estado_proyecto(request.user),
        "pagos_pendientes": pagos_pendientes,
        "pagos_grupos": pagos_grupos,
        "pagos_desglose": pagos_desglose,
        "pagos_pendientes_total": sum((g["monto"] for g in pagos_pendientes), Decimal("0.00")),
        "pasos_undo": services_undo.pasos_disponibles(proyecto),
        # Su papeleo (remisiones firmadas, contratos). Sale de nuestra base, así
        # que el detalle se pinta igual si el archivo de Paperless está caído.
        **contexto_ficha(request.user, proyecto),
        "equipo_opciones": _ctx_equipo(proyecto),
        "equipo_grupos": _ctx_equipo_grupos(proyecto),
        "roles_proyecto": ROLES_PROYECTO,
        "categorias_disponibles": CategoriaServicio.objects.filter(activa=True),
        "servicios_datos_json": _servicios_datos_json(),
        **_ctx_proveedores(proyecto),
        "proveedores_activos": _proveedores_activos(),
        "estados_barra": list(
            EstadoProyecto.objects.filter(activo=True).order_by("orden").values("slug", "label", "color")
        ),
        # Estados de tarea activos para la pastilla-select inline (ticket UX 2026-07).
        "estados_tarea": list(EstadoTarea.objects.filter(activo=True)),
        "tareas": proyecto.tareas.filter(archivada=False).select_related("asignada_a").order_by("estado", "-creado_en"),
        "tareas_archivadas": proyecto.tareas.filter(archivada=True).select_related("asignada_a").order_by("-creado_en"),
        "personas_tarea": list(Usuario.objects.filter(is_active=True).order_by("nombre_completo")),
        "comentarios": _comentarios_proyecto_visibles(request.user, proyecto),
        "puede_comentar_interno": puede_comentar_interno(request.user),
        "puede_archivar_proyecto": puede_archivar_proyecto(request.user),
        "puede_eliminar_proyecto": puede_eliminar_proyecto(request.user),
        "ingresos_proyecto": proyecto.ingresos.filter(anulado=False).order_by("-fecha")[:50],
        "egresos_proyecto": proyecto.egresos.filter(anulado=False).select_related("proveedor").order_by("-fecha")[:50],
        "breadcrumb_items": [
            {"url": reverse("proyectos-kanban"), "label": "Proyectos"},
            {"label": proyecto.codigo},
        ],
        "back_url": reverse("proyectos-kanban"),
        "back_label": "Proyectos",
        # Recuadro «Cotizaciones» (versionado, render Oscar 2026-06-27).
        **_ctx_cotizaciones(proyecto, request.user),
        # «Generar y enviar» de la vista previa vuelve aquí con `?enviar_cot=`
        # para que se abra el modal de envío (LC 2026-08-29).
        "enviar_cot_pk": _cot_a_enviar(request, proyecto),
        # «Generar y bajar PDF» (panel y vista previa) vuelve aquí con
        # `?bajar_cot=` para arrancar la descarga al cargar (LC 2026-10-14).
        "bajar_cot": _cot_a_bajar(request, proyecto),
        # Recuadro «Facturas ligadas» (LC #9).
        **_ctx_facturas(proyecto, request.user),
        # El Testigo (S-Pendientes-Sep28 · Deploy 3): el aviso de edición pisada.
        "edicion": ctx_edicion,
    }, status=estado_http)


@login_required
def resumen_actividad(request, pk):
    """El Chalán resume la actividad del proyecto (estación `comunicacion`, S4).

    GET HTMX → modal con el resumen. No persiste. Gated por ver-proyecto +
    permiso (chalan, usar)."""
    from django.utils.html import format_html

    from lib.permisos import puede_usar_chalan

    from .resumen_ia import resumir_actividad
    proyecto = get_object_or_404(Proyecto.objects.select_related("cliente"), pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    if not puede_usar_chalan(request.user):
        return HttpResponseForbidden("No tienes permiso para usar El Chalán.")
    res = resumir_actividad(proyecto=proyecto, usuario=request.user)
    if res.get("ok"):
        cuerpo = format_html(
            '<p class="whitespace-pre-line text-base leading-relaxed text-gray-700 '
            'dark:text-gray-200">{}</p>', res["resumen"])
    else:
        cuerpo = format_html(
            '<p class="text-error-600 dark:text-error-400">{}</p>',
            res.get("error") or "El Chalán no respondió.",
        )
    return render(request, "_componentes_tailadmin/_modal_htmx.html", {
        # LC 2026-08-04: el NOMBRE del proyecto, no su código (regla «nombre >
        # código» del 2026-07-27).
        "titulo": f"Resumen de actividad · {proyecto.nombre or proyecto.codigo}",
        "cuerpo": cuerpo,
        "tamano": "lg",
    })


@login_required
def nuevo(request):
    if not puede_crear_proyecto(request.user):
        return HttpResponseForbidden("Sin permiso para crear proyectos.")
    # Revisión buzón R2: si es HTMX se sirve como quick-create modal con
    # mini-Chalán para meter productos (#modal-slot). La página full (con el
    # formset de productos) queda de fallback.
    if request.headers.get("HX-Request") == "true":
        return _nuevo_modal(request)
    if request.method == "POST":
        form = ProyectoForm(request.POST)
        formset = ProyectoProductoFormSet(request.POST, instance=Proyecto())
        if form.is_valid():
            proyecto = form.save(commit=False)
            proyecto.creado_por = request.user
            proyecto.save()
            formset = ProyectoProductoFormSet(request.POST, instance=proyecto)
            if formset.is_valid():
                formset.save()
                _sync_procesos_formset(formset)
                proyecto.recalcular_monto_estimado()  # C4: estimado = Σ subtotales
            emitir(EventoPortavoz(
                tipo="proyecto.creado",
                actor_id=request.user.pk,
                actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "codigo": proyecto.codigo, "cliente_id": proyecto.cliente_id, "estado": proyecto.estado},
            ))
            from apps.taller_home.push_handlers import notificar_proyecto_creado
            notificar_proyecto_creado(proyecto, request.user)
            messages.success(request, f"Proyecto {proyecto.codigo} creado.")
            return redirect("proyectos-detalle", pk=proyecto.pk)
    else:
        # Fecha de compromiso precargada desde el Calendario
        # (?fecha_compromiso=YYYY-MM-DD). LC 2026-06-29.
        initial = {}
        f = request.GET.get("fecha_compromiso")
        if f:
            initial["fecha_compromiso_dia"] = f
        form = ProyectoForm(initial=initial)
        formset = ProyectoProductoFormSet(instance=Proyecto())
    from apps.el_catalogo.models import CategoriaServicio
    _anotar_procesos(formset)
    return render(request, "proyectos/form.html", {
        "form": form, "formset": formset, "modo": "nuevo",
        "categorias_disponibles": CategoriaServicio.objects.filter(activa=True),
        "servicios_datos_json": _servicios_datos_json(),
        "proveedores_activos": _proveedores_activos(),
    })


def _nuevo_modal(request):
    """Quick-create de proyecto + mini-Chalán de productos (revisión buzón R2).

    GET → modal quick-create (nombre, cliente, fechas, textarea de productos).
    POST válido → crea el proyecto y, si hay descripción de productos y permiso
    de Chalán, muestra el preview del Chalán (confirmar/omitir, regla §20); si no,
    204 + HX-Redirect al detalle. POST inválido → re-render del modal con errores.
    """
    from lib.permisos import puede_usar_chalan

    from . import productos_ia

    def _ctx(form):
        return {
            "form": form,
            "clientes_recientes": list(Cliente.activos.all().order_by("-actualizado_en")[:8]),
            "puede_chalan": puede_usar_chalan(request.user),
            # LC Fase 2: estado como semáforo interactivo (mismos colores que el
            # detalle) en vez de dropdown.
            "estados_barra": list(
                EstadoProyecto.objects.filter(activo=True)
                .order_by("orden").values("slug", "label", "color")),
        }

    if request.method == "POST":
        form = ProyectoForm(request.POST)
        if form.is_valid():
            proyecto = form.save(commit=False)
            proyecto.creado_por = request.user
            proyecto.save()
            emitir(EventoPortavoz(
                tipo="proyecto.creado",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "codigo": proyecto.codigo,
                         "cliente_id": proyecto.cliente_id, "estado": proyecto.estado},
            ))
            from apps.taller_home.push_handlers import notificar_proyecto_creado
            notificar_proyecto_creado(proyecto, request.user)
            texto = (request.POST.get("productos_texto") or "").strip()
            if texto and puede_usar_chalan(request.user):
                import json as _json
                resultado = productos_ia.interpretar_productos(
                    proyecto=proyecto, texto=texto, usuario=request.user)
                return render(request, "proyectos/_modal_productos_ia.html", {
                    "proyecto": proyecto, "resultado": resultado,
                    "productos_json": _json.dumps(resultado.get("productos") or [], ensure_ascii=False),
                })
            messages.success(request, f"Proyecto {proyecto.codigo} creado.")
            return HttpResponse(status=204, headers={
                "HX-Redirect": reverse("proyectos-detalle", args=[proyecto.pk])})
        return render(request, "proyectos/_modal_nuevo_proyecto.html", _ctx(form))

    initial = {}
    f = request.GET.get("fecha_compromiso")
    if f:
        initial["fecha_compromiso_dia"] = f
    # LC 2026-08-04 (Oscar): desde la ficha de un cliente se abre con el cliente
    # ya puesto («crear nuevo proyecto ya para este cliente»).
    cliente_pk = request.GET.get("cliente")
    if (cliente_pk and str(cliente_pk).isdigit()
            and Cliente.activos.filter(pk=cliente_pk).exists()):
        initial["cliente"] = int(cliente_pk)
    form = ProyectoForm(initial=initial)
    # Estado por default: el primero activo (el quick-create no obliga a elegirlo).
    if not form.fields["estado"].initial:
        primero = next(iter(form.fields["estado"].choices), None)
        if primero:
            form.fields["estado"].initial = primero[0]
    return render(request, "proyectos/_modal_nuevo_proyecto.html", _ctx(form))


def _entero_o_none(valor):
    crudo = str(valor or "").strip()
    return int(crudo) if crudo.isdigit() else None


@login_required
@require_POST
def sugerir_descripcion(request):
    """El botón «Generar» del campo Descripción de la tarjeta de producto.

    LC 2026-10-14 (ticket 13 de Oscar): arma la descripción en el formato de
    siempre con lo que el sistema sabe del producto. NO depende de que la línea
    esté guardada — la tarjeta puede ser nueva o traer cambios sin autoguardar —,
    así que recibe lo que hay en pantalla (producto, variación, cantidad, alias,
    proveedor de impresión, texto actual) y sólo resuelve los ids.

    **Propone, no aplica.** Devuelve el texto en `texto`, y si ya había algo
    escrito también `completado` (lo suyo + lo que le faltaba). La tarjeta
    decide qué hacer con la persona al lado; esta vista no escribe nada.

    Con `ia=1` (y permiso de El Chalán) se pide una redacción a Los Analistas,
    que sólo puede reordenar y pulir los datos —cualquier cifra que no venga de
    ellos la descarta— y, si no hay credenciales, falla o inventa, se vuelve a la
    plantilla. El camino sin IA es el de siempre y el que manda.
    """
    from apps.cotizaciones import descripcion_sugerida as ds
    from apps.el_catalogo.models import Proveedor, Servicio, Variacion
    from django.http import JsonResponse

    from lib.permisos import puede_gestionar_proyectos, puede_usar_chalan

    if not (puede_gestionar_proyectos(request.user) or puede_crear_proyecto(request.user)):
        return JsonResponse({"ok": False, "error": "Sin permiso para editar productos."}, status=403)

    post = request.POST
    sid = _entero_o_none(post.get("servicio"))
    servicio = Servicio.objects.filter(pk=sid).first() if sid else None
    nombre = (post.get("nombre") or "").strip()[:150]
    if servicio is None and not nombre:
        return JsonResponse({"ok": False, "error": "Elige primero el producto del catálogo."})

    vid = _entero_o_none(post.get("variacion"))
    variacion = (Variacion.objects.filter(pk=vid, servicio=servicio).first()
                 if (vid and servicio) else None)
    pid = _entero_o_none(post.get("impresion_proveedor"))
    proveedor = (Proveedor.objects.filter(pk=pid).prefetch_related("subcategorias").first()
                 if pid else None)
    cantidad = _entero_o_none(post.get("cantidad")) or 1
    existente = (post.get("texto") or "").strip()[:2000]

    propuesta = ds.sugerir(
        cantidad=cantidad, nombre=nombre or getattr(servicio, "nombre", ""),
        servicio=servicio, variacion=variacion, impresion_proveedor=proveedor)
    origen, aviso = "plantilla", ""

    if post.get("ia") == "1":
        if not puede_usar_chalan(request.user):
            aviso = "No tienes acceso a El Chalán: te dejé la plantilla."
        else:
            from lib.redactor_ia import redactar
            res = redactar(
                instruccion=(
                    "Escribe la descripción de este elemento para una cotización, en "
                    "el formato de siempre: un dato por renglón — «N pz», qué es, "
                    "«Color: …», «Con <técnica>» y detalles de impresión. Usa "
                    "ÚNICAMENTE los datos de la PLANTILLA y del texto actual; si "
                    "falta el color, las medidas o la posición, OMITE ese renglón: "
                    "no inventes nada ni agregues cifras. Sólo el texto, sin saludos."),
                texto_actual=existente,
                contexto={"PLANTILLA (datos del sistema)": propuesta},
                usuario=request.user, estacion="cotizaciones")
            if res.get("ok") and ds.sin_cifras_inventadas(res["texto"], propuesta, existente):
                propuesta, origen = res["texto"], "chalan"
            elif res.get("ok"):
                aviso = "El Chalán metió datos que no están en el sistema: te dejé la plantilla."
            else:
                aviso = f"{res.get('error') or 'El Chalán no respondió'}. Te dejé la plantilla."

    return JsonResponse({
        "ok": True,
        "texto": propuesta,
        "completado": ds.completar(existente, propuesta) if existente else "",
        "faltan": ds.faltantes(propuesta),
        "origen": origen,
        "aviso": aviso,
    })


@login_required
@require_POST
def proyecto_productos_ia_aplicar(request, pk):
    """Aplica los productos que el usuario confirmó del preview del mini-Chalán
    (revisión buzón R2). Solo agrega las líneas marcadas; re-valida permisos."""
    import json as _json

    from . import productos_ia
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden()
    try:
        productos = _json.loads(request.POST.get("productos_json") or "[]")
    except (ValueError, TypeError):
        productos = []
    if not isinstance(productos, list):
        productos = []
    seleccion = set(request.POST.getlist("sel"))
    lineas = [p for i, p in enumerate(productos) if str(i) in seleccion and isinstance(p, dict)]
    res = productos_ia.aplicar_productos(proyecto=proyecto, lineas=lineas, usuario=request.user)
    if res["agregados"]:
        messages.success(request, f"{res['agregados']} producto(s) agregado(s) al proyecto {proyecto.codigo}.")
    if res["omitidos"]:
        messages.warning(request, " ".join(res["mensajes"])[:300])
    if not res["agregados"] and not res["omitidos"]:
        messages.info(request, f"Proyecto {proyecto.codigo} creado.")
    return HttpResponse(status=204, headers={
        "HX-Redirect": reverse("proyectos-detalle", args=[proyecto.pk])})


def _producto_de(request, proyecto):
    """La línea de producto desde cuya tarjeta se abrió el modal, o None.

    Llega como `producto` (querystring en el GET, campo oculto en el POST). Se
    exige que sea del MISMO proyecto: una tarea no puede colgar de un producto
    ajeno, y el pk viaja por la URL.
    """
    crudo = (request.GET.get("producto") or request.POST.get("producto") or "").strip()
    if not crudo.isdigit():
        return None
    return ProyectoProducto.objects.filter(pk=int(crudo), proyecto=proyecto).first()


@login_required
def tareas_chalan_modal(request, pk):
    """Mini-Chalán de tareas del proyecto (LC 2026-07-29, Oscar).

    GET  → modal con un textarea para dictar las tareas.
    POST → El Chalán interpreta y se re-inyecta el MISMO modal con el preview y
           sus checkboxes. Nada se crea aquí (regla §20: propone, no aplica);
           eso lo hace `tareas_chalan_aplicar` cuando el usuario confirma.

    Todo vive en `#modal-slot`, así que el usuario nunca sale del proyecto.
    """
    import json as _json

    from . import tareas_ia
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    from lib.permisos import puede_usar_chalan
    if not puede_usar_chalan(request.user):
        return HttpResponseForbidden("Sin permiso para usar El Chalán.")

    producto = _producto_de(request, proyecto)
    ctx = {"proyecto": proyecto, "texto": "", "producto": producto}
    if request.method == "POST" and (request.POST.get("texto") or "").strip():
        # Sin texto no se interpreta ni se avisa nada: el botón de la tarjeta
        # postea aunque su campo esté vacío, y ahí lo correcto es abrir el modal
        # para dictar dentro, no regañar.
        texto = (request.POST.get("texto") or "").strip()
        resultado = tareas_ia.interpretar_tareas(
            proyecto=proyecto, texto=texto, usuario=request.user, producto=producto)
        ctx.update({
            "texto": texto,
            "resultado": resultado,
            "tareas_json": _json.dumps(resultado.get("tareas") or [], ensure_ascii=False),
        })
    return render(request, "proyectos/_modal_tareas_chalan.html", ctx)


@login_required
@require_POST
def tareas_chalan_aplicar(request, pk):
    """Crea las tareas que el usuario confirmó del preview del mini-Chalán."""
    import json as _json

    from . import tareas_ia
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden()
    try:
        propuestas = _json.loads(request.POST.get("tareas_json") or "[]")
    except (ValueError, TypeError):
        propuestas = []
    if not isinstance(propuestas, list):
        propuestas = []
    seleccion = set(request.POST.getlist("sel"))
    elegidas = [t for i, t in enumerate(propuestas) if str(i) in seleccion and isinstance(t, dict)]
    res = tareas_ia.aplicar_tareas(
        proyecto=proyecto, tareas=elegidas, usuario=request.user,
        producto=_producto_de(request, proyecto))
    if res["creadas"]:
        messages.success(request, f"{res['creadas']} tarea(s) creada(s).")
    elif res["mensajes"]:
        messages.warning(request, " ".join(res["mensajes"])[:300])
    else:
        messages.info(request, "No se creó ninguna tarea.")
    return HttpResponse(status=204, headers={"HX-Redirect": _redir_detalle(proyecto)})


@login_required
def editar(request, pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Solo admins pueden editar proyectos.")
    from .testigo import edicion_proyecto
    choque = None
    if request.method == "POST":
        form = _con_candado_de_estado(request.user, ProyectoForm(request.POST, instance=proyecto))
        formset = ProyectoProductoFormSetEdit(request.POST, instance=proyecto)
        # El Testigo: se revisa ANTES de validar (§14 Bug D).
        ed_proyecto = edicion_proyecto(proyecto, form, formset)
        choque = ed_proyecto.revisar(request)
        if choque is None and form.is_valid() and formset.is_valid():
            form.save()
            formset.save()
            _sync_procesos_formset(formset)
            proyecto.recalcular_monto_estimado()  # C4: estimado = Σ subtotales
            edicion.firmar(proyecto, request.user, edicion.ventana_posteada(request))
            messages.success(request, "Proyecto actualizado.")
            return redirect("proyectos-detalle", pk=proyecto.pk)
        ctx_edicion = edicion.contexto(
            request, testigo=choque.testigo if choque else ed_proyecto.testigo_para(request),
            choque=choque)
    else:
        form = _con_candado_de_estado(request.user, ProyectoForm(instance=proyecto))
        formset = ProyectoProductoFormSetEdit(instance=proyecto)
        ctx_edicion = edicion.contexto(
            request, testigo=edicion_proyecto(proyecto, form, formset).testigo())
    from apps.el_catalogo.models import CategoriaServicio
    _anotar_procesos(formset)
    return render(request, "proyectos/form.html", {
        "form": form, "formset": formset, "modo": "editar", "proyecto": proyecto,
        "categorias_disponibles": CategoriaServicio.objects.filter(activa=True),
        "servicios_datos_json": _servicios_datos_json(),
        "proveedores_activos": _proveedores_activos(),
        "edicion": ctx_edicion,
    }, status=409 if choque else 200)


@login_required
def cliente_inline(request):
    """Modal HTMX para crear un Cliente nuevo desde el form de Proyecto.

    GET HTMX  → renderiza modal con form.
    POST HTMX éxito → 200 con OOB swap del <select cliente> incluyendo
                       el nuevo cliente seleccionado + cierre del modal.
    POST HTMX falla → reinyecta modal con errores.
    """
    from apps.los_proyectos.forms import ClienteInlineForm

    # Se abre desde el alta y desde la edición del proyecto: vale cualquiera.
    if not (puede_crear_proyecto(request.user) or puede_editar_proyecto(request.user, None)):
        return HttpResponseForbidden()
    es_htmx = request.headers.get("HX-Request") == "true"
    if request.method == "POST":
        form = ClienteInlineForm(request.POST)
        if form.is_valid():
            from apps.la_cartera.services import asegurar_contacto_principal
            cliente = form.save(commit=False)
            cliente.creado_por = request.user
            cliente.save()
            asegurar_contacto_principal(cliente)
            emitir(EventoPortavoz(
                tipo="cliente.creado",
                actor_id=request.user.pk,
                actor_email=request.user.email,
                payload={"cliente_id": cliente.pk, "origen": "form_proyecto"},
            ))
            if es_htmx:
                return render(request, "proyectos/_cliente_select_oob.html", {
                    "clientes": Cliente.activos.all(), "seleccionado": cliente.pk,
                })
            return redirect("cartera-detalle", pk=cliente.pk)
    else:
        form = ClienteInlineForm()
    return render(request, "proyectos/_modal_cliente.html", {"form": form})


@login_required
def duplicar(request, pk):
    """Clona un proyecto completo con nombre nuevo (LC 2026-07). Patrón Wave 5:
    GET HTMX → modal; POST → crea y redirige al nuevo proyecto."""
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_crear_proyecto(request.user):
        return HttpResponseForbidden("Sin permiso para crear proyectos.")
    es_htmx = request.headers.get("HX-Request") == "true"
    # Las versiones se ofrecen a quien puede abrir sus pestañas (`productos_version`).
    versiones = proyecto.cotizaciones.none()
    if puede_editar_proyecto(request.user, proyecto):
        versiones = proyecto.cotizaciones.filter(
            version__gt=0, productos_version__isnull=False).distinct().order_by("-version")
    if request.method == "POST":
        from .services_duplicar import duplicar_proyecto
        nombre = (request.POST.get("nombre") or "").strip() or f"Copia de {proyecto.nombre}"
        elegida = request.POST.get("version") or "actual"
        version = None
        if elegida != "actual":
            version = versiones.filter(pk=elegida).first() if elegida.isdecimal() else None
            if version is None:
                raise Http404("Esa versión no es de este proyecto.")
        nuevo = duplicar_proyecto(proyecto, nombre=nombre, actor=request.user, version=version)
        if version is not None:
            faltan = version.productos_version.count() - nuevo.productos.count()
            if faltan:
                messages.warning(
                    request, f"{faltan} producto(s) de la {version.version_label} ya no "
                    "existen en el catálogo y no se copiaron.")
        messages.success(request, f"Proyecto duplicado como {nuevo.codigo} · {nuevo.nombre}.")
        destino = reverse("proyectos-detalle", args=[nuevo.pk])
        return HttpResponse(status=204, headers={"HX-Redirect": destino}) if es_htmx else redirect(destino)
    return render(request, "proyectos/_modal_duplicar.html",
                  {"proyecto": proyecto, "versiones": versiones})


@login_required
def cambiar_estado(request, pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_cambiar_estado_proyecto(request.user):
        return HttpResponseForbidden("Sin permiso para cambiar el estado.")
    es_htmx = request.headers.get("HX-Request") == "true"
    # S-Proyecto-Estados-V1: si llega `estado` directo en POST sin
    # `fecha_real_entrega`, lo tratamos como dropdown inline y devolvemos
    # el badge actualizado por OOB. El modal sigue funcionando para
    # fallback no-HTMX.
    inline = request.method == "POST" and "fecha_real_entrega" not in request.POST
    if request.method == "POST":
        if inline:
            form = CambiarEstadoForm({"estado": request.POST.get("estado", "")})
        else:
            form = CambiarEstadoForm(request.POST)
        if form.is_valid():
            anterior = proyecto.estado
            nuevo = form.cleaned_data["estado"]
            # Render-V2: el cambio de estado también es un paso deshacible.
            import time as _time

            from . import services_undo
            with contextlib.suppress(Exception):
                services_undo.registrar_frame(
                    Proyecto.objects.get(pk=proyecto.pk), ahora_ts=_time.time())
            proyecto.estado = nuevo
            updates = ["estado", "actualizado_en"]
            if nuevo == "entregado" and form.cleaned_data.get("fecha_real_entrega"):
                proyecto.fecha_real_entrega = form.cleaned_data["fecha_real_entrega"]
                updates.append("fecha_real_entrega")
            # LC 2026-08-07 (Oscar): al cancelar se pregunta por qué. La fecha se
            # sella aquí; el motivo lo pide el modal que dispara `HX-Trigger` más
            # abajo (cancelar NUNCA se bloquea por no tenerlo).
            recien_cancelado = nuevo == "cancelado" and anterior != "cancelado"
            if recien_cancelado:
                proyecto.cancelado_en = timezone.now()
                updates.append("cancelado_en")
            proyecto.save(update_fields=updates)
            edicion.firmar(proyecto, request.user)
            emitir(EventoPortavoz(
                tipo="proyecto.status_cambiado",
                actor_id=request.user.pk,
                actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "anterior": anterior, "nuevo": nuevo},
            ))
            from apps.taller_home.push_handlers import notificar_proyecto_status_cambiado
            notificar_proyecto_status_cambiado(proyecto, anterior, nuevo, request.user)
            from . import servicios_actividad
            servicios_actividad.registrar(
                proyecto=proyecto, tipo="estado_cambiado",
                descripcion=f"Estado: {anterior} → {nuevo}", actor=request.user,
                url=f"/proyectos/{proyecto.pk}/",
            )
            # El aviso para abrir el modal del motivo viaja como cabecera, así lo
            # recogen igual el dropdown inline, la barra de status y el arrastre
            # del Kanban (que usa `fetch`, no HTMX). Ver el listener en base.html.
            cabeceras = {}
            if recien_cancelado:
                import json
                cabeceras["HX-Trigger"] = json.dumps({"pedirMotivoCancelacion": {
                    "url": reverse("proyectos-motivo-cancelacion", args=[proyecto.pk]),
                }})
            # LC 2026-08-17 (Oscar): al entrar a producción, ofrecer aprobar la
            # cotización — si el taller ya está trabajando, debería estar
            # aprobada. Viaja como cabecera para que lo recojan igual el dropdown,
            # la barra de status y el arrastre del Kanban (que usa `fetch`).
            elif _toca_aprobar_cotizacion(proyecto, anterior, nuevo):
                import json
                cabeceras["HX-Trigger"] = json.dumps({"pedirAprobarCotizacion": {
                    "url": reverse("proyectos-modal-aprobar-cotizacion", args=[proyecto.pk]),
                }})
            if inline and es_htmx:
                # Render-V1: devolvemos la barra de status para swap inline.
                resp = render(request, "proyectos/_barra_status.html", {
                    "proyecto": proyecto,
                    "estados_barra": list(
                        EstadoProyecto.objects.filter(activo=True).order_by("orden").values("slug", "label", "color")
                    ),
                    "puede_editar": True,
                })
                for nombre, valor in cabeceras.items():
                    resp[nombre] = valor
                return resp
            messages.success(request, f"Estado: {anterior} → {nuevo}")
            destino = reverse("proyectos-detalle", args=[proyecto.pk])
            # Aquí la página se recarga, así que la cabecera no sirve: el modal
            # se pide con `?motivo=1` cuando el detalle vuelve a cargar.
            if recien_cancelado:
                destino += "?motivo=1"
            if es_htmx:
                return HttpResponse(status=204, headers={"HX-Redirect": destino})
            return redirect(destino)
    else:
        form = CambiarEstadoForm(initial={"estado": proyecto.estado})
    template = "proyectos/_modal_cambiar_estado.html" if es_htmx else "proyectos/cambiar_estado.html"
    return render(request, template, {"form": form, "proyecto": proyecto})


@login_required
def motivo_cancelacion(request, pk):
    """LC 2026-08-07 (Oscar): «¿por qué se canceló?».

    Sale solo al cancelar (desde donde sea) y también desde Estadísticas de
    cancelación para completar los que quedaron sin información. Se puede
    omitir: el proyecto ya está cancelado y esto sólo agrega la razón.
    """
    proyecto = get_object_or_404(Proyecto, pk=pk)
    # El motivo es parte de cancelar: lo pide quien puede cambiar el estado.
    if not puede_cambiar_estado_proyecto(request.user):
        return HttpResponseForbidden("Sin permiso.")
    if request.method == "POST":
        slug = (request.POST.get("motivo") or "").strip()
        motivo = MotivoCancelacion.objects.filter(slug=slug).first() if slug else None
        proyecto.motivo_cancelacion = motivo
        proyecto.nota_cancelacion = (request.POST.get("nota") or "").strip()[:2000]
        if proyecto.cancelado_en is None:
            proyecto.cancelado_en = timezone.now()
        proyecto.save(update_fields=[
            "motivo_cancelacion", "nota_cancelacion", "cancelado_en", "actualizado_en",
        ])
        emitir(EventoPortavoz(
            tipo="proyecto.cancelacion_motivo",
            actor_id=request.user.pk, actor_email=request.user.email,
            payload={"proyecto_id": proyecto.pk, "motivo": motivo.slug if motivo else "",
                     "tiene_nota": bool(proyecto.nota_cancelacion)},
        ))
        if request.headers.get("HX-Request") == "true":
            # Vacía el slot del modal. La página de atrás ya está al día (el
            # estado se cambió antes) — salvo la lista de estadísticas, que se
            # refresca sola porque el botón vive en una fila que se recarga.
            if request.POST.get("recargar"):
                return HttpResponse(status=204, headers={"HX-Refresh": "true"})
            return HttpResponse("")
        return redirect("proyectos-cancelaciones")
    return render(request, "proyectos/_modal_motivo_cancelacion.html", {
        "proyecto": proyecto,
        "motivos": MotivoCancelacion.objects.filter(activo=True),
        "recargar": request.GET.get("recargar", ""),
    })


@login_required
def cancelaciones(request):
    """LC 2026-08-07 (Oscar): «Estadísticas de cancelación».

    La lista de TODO lo cancelado con su razón, para analizarla más adelante.
    Los que no tienen información salen con su botón «Agregar +», igual que los
    folios faltantes de Facturación.
    """
    qs = (
        _proyectos_visibles(request.user)
        .filter(estado="cancelado")
        .select_related("cliente", "motivo_cancelacion")
        .order_by("-cancelado_en", "-actualizado_en")
    )
    proyectos = list(qs)
    total = len(proyectos)
    # Conteo por motivo, con «Sin información» al final.
    conteo: dict[str, int] = {}
    sin_info = 0
    for p in proyectos:
        if p.motivo_cancelacion_id:
            conteo[p.motivo_cancelacion.label] = conteo.get(p.motivo_cancelacion.label, 0) + 1
        else:
            sin_info += 1
    resumen = [
        {"label": label, "n": n, "pct": round(n * 100 / total) if total else 0}
        for label, n in sorted(conteo.items(), key=lambda par: -par[1])
    ]
    if sin_info:
        resumen.append({"label": "Sin información", "n": sin_info,
                        "pct": round(sin_info * 100 / total) if total else 0,
                        "vacio": True})
    return render(request, "proyectos/cancelaciones.html", {
        "proyectos": proyectos,
        "total": total,
        "sin_info": sin_info,
        "resumen": resumen,
        "puede_cambiar_estado": puede_cambiar_estado_proyecto(request.user),
        "back_url": reverse("proyectos-kanban"),
        "back_label": "Proyectos",
    })


@login_required
def asignar(request, pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_asignar_proyecto(request.user):
        return HttpResponseForbidden("Sin permiso para asignar.")
    if request.method == "POST":
        accion = request.POST.get("accion", "agregar")
        if accion == "quitar":
            ProyectoAsignacion.objects.filter(proyecto=proyecto, pk=request.POST.get("asignacion_id") or 0).delete()
            messages.success(request, "Asignación removida.")
            return redirect("proyectos-asignar", pk=proyecto.pk)
        form = AsignacionForm(request.POST)
        if form.is_valid():
            asig = form.save(commit=False)
            asig.proyecto = proyecto
            try:
                asig.save()
                messages.success(request, f"Asignado {asig.usuario.nombre_completo}.")
            except Exception as exc:
                messages.error(request, f"No se pudo asignar: {exc}")
            return redirect("proyectos-asignar", pk=proyecto.pk)
    else:
        form = AsignacionForm()
    return render(request, "proyectos/asignar.html", {
        "form": form,
        "proyecto": proyecto,
        "asignaciones": proyecto.asignaciones.select_related("usuario"),
    })


# ── S-LC-Feedback-V5 c4: quick-edits inline ────────────────────────────


def _es_htmx(request):
    return request.headers.get("HX-Request") == "true"


def _redir_detalle(proyecto):
    return reverse("proyectos-detalle", args=[proyecto.pk])


def _ligados_del_proyecto(proyecto) -> list[dict]:
    """Movimientos financieros VIGENTES ligados al proyecto, uno por uno.

    LC 2026-07-25 (Oscar): antes bastaba con que existiera CUALQUIER factura,
    ingreso o egreso — incluidos los cancelados/anulados — para bloquear el
    borrado, así que salía «tiene facturas, ingresos o egresos ligados» aunque
    en realidad no quedara nada vivo. Ahora:

    - solo cuentan facturas **no canceladas** e ingresos/egresos **no anulados**;
    - se devuelve la lista concreta (con enlace) para mostrarla en el modal, así
      el usuario ve exactamente qué lo bloquea en vez de adivinar.
    """
    ligados: list[dict] = []
    for fac in proyecto.facturas.exclude(estado="cancelada"):
        ligados.append({
            "tipo": "Factura",
            "label": f"{fac.folio or fac.codigo} · {fac.get_estado_display()}",
            "url": reverse("facturacion:detalle", args=[fac.pk]),
        })
    for ing in proyecto.ingresos.filter(anulado=False):
        ligados.append({
            "tipo": "Ingreso",
            "label": f"{ing.codigo} · {ing.monto}",
            "url": reverse("tesoreria:ingreso-detalle", args=[ing.pk]),
        })
    for egr in proyecto.egresos.filter(anulado=False):
        ligados.append({
            "tipo": "Egreso",
            "label": f"{egr.codigo} · {egr.monto}",
            "url": reverse("tesoreria:egreso-detalle", args=[egr.pk]),
        })
    return ligados


@login_required
def archivar(request, pk):
    """Archiva/reactiva un proyecto (soft, reversible). Oculta de listas, kanban
    y selectores. Distinto de «Cancelado» (estado real). Patrón Wave 5."""
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_archivar_proyecto(request.user):
        return HttpResponseForbidden("Sin permiso para archivar proyectos.")
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        proyecto.archivado = not proyecto.archivado
        if proyecto.archivado:
            proyecto.archivado_en = timezone.now()
            proyecto.archivado_por = request.user
        else:
            proyecto.archivado_en = None
            proyecto.archivado_por = None
        proyecto.save(update_fields=["archivado", "archivado_en", "archivado_por", "actualizado_en"])
        emitir(EventoPortavoz(
            tipo="proyecto.archivado" if proyecto.archivado else "proyecto.reactivado",
            actor_id=request.user.pk, actor_email=request.user.email,
            payload={"proyecto_id": proyecto.pk, "codigo": proyecto.codigo},
        ))
        if proyecto.archivado:
            messages.success(request, f"Proyecto {proyecto.codigo} archivado.")
            destino = reverse("proyectos-kanban")
        else:
            messages.success(request, f"Proyecto {proyecto.codigo} reactivado.")
            destino = _redir_detalle(proyecto)
        return HttpResponse(status=204, headers={"HX-Redirect": destino}) if es_htmx else redirect(destino)
    if es_htmx:
        return render(request, "proyectos/_modal_archivar.html", {"proyecto": proyecto})
    return redirect(_redir_detalle(proyecto))


@login_required
def eliminar(request, pk):
    """Borrado PERMANENTE (super_admin, solo proyectos sin movimientos
    financieros). Para proyectos de prueba/duplicados. Patrón Wave 5."""
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_eliminar_proyecto(request.user):
        return HttpResponseForbidden("Solo un super administrador puede eliminar proyectos.")
    es_htmx = _es_htmx(request)
    ligados = _ligados_del_proyecto(proyecto)
    if request.method == "POST":
        if ligados:
            detalle_lig = ", ".join(f"{x['tipo']} {x['label'].split(' · ')[0]}" for x in ligados[:5])
            messages.error(request, f"No se puede eliminar: sigue ligado a {detalle_lig}. Anúlalos/cancélalos primero o archiva el proyecto.")
            destino = _redir_detalle(proyecto)
            return HttpResponse(status=204, headers={"HX-Redirect": destino}) if es_htmx else redirect(destino)
        codigo = proyecto.codigo
        emitir(EventoPortavoz(
            tipo="proyecto.eliminado",
            actor_id=request.user.pk, actor_email=request.user.email,
            payload={"codigo": codigo, "nombre": proyecto.nombre},
        ))
        proyecto.delete()
        messages.success(request, f"Proyecto {codigo} eliminado permanentemente.")
        destino = reverse("proyectos-kanban")
        return HttpResponse(status=204, headers={"HX-Redirect": destino}) if es_htmx else redirect(destino)
    if es_htmx:
        return render(request, "proyectos/_modal_eliminar.html",
                      {"proyecto": proyecto, "ligados": ligados,
                       "tiene_movimientos": bool(ligados)})
    return redirect(_redir_detalle(proyecto))


@login_required
def editar_fechas(request, pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = EditarFechasForm(request.POST, instance=proyecto)
        if form.is_valid():
            form.save()
            emitir(EventoPortavoz(
                tipo="proyecto.actualizado",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "campo": "fechas"},
            ))
            messages.success(request, "Fechas actualizadas.")
            if es_htmx:
                return HttpResponse(status=204, headers={"HX-Redirect": _redir_detalle(proyecto)})
            return redirect(_redir_detalle(proyecto))
    else:
        form = EditarFechasForm(instance=proyecto)
    return render(request, "proyectos/_modal_editar_fechas.html", {"form": form, "proyecto": proyecto})


@login_required
def editar_economico(request, pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = EditarEconomicoForm(request.POST, instance=proyecto)
        if form.is_valid():
            form.save()
            emitir(EventoPortavoz(
                tipo="proyecto.actualizado",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "campo": "economico"},
            ))
            messages.success(request, "Datos económicos actualizados.")
            if es_htmx:
                return HttpResponse(status=204, headers={"HX-Redirect": _redir_detalle(proyecto)})
            return redirect(_redir_detalle(proyecto))
    else:
        form = EditarEconomicoForm(instance=proyecto)
    return render(request, "proyectos/_modal_editar_economico.html", {"form": form, "proyecto": proyecto})


@login_required
def agregar_tarea_modal(request, pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    from apps.el_pizarron.forms import TareaForm
    from apps.taller_home.push_handlers import notificar_tarea_asignada
    es_htmx = _es_htmx(request)
    # LC 2026-08-28: si el alta se abrió desde una tarjeta de producto, la tarea
    # queda ligada a esa línea (se ve luego en la tarjeta).
    producto = _producto_de(request, proyecto)
    if request.method == "POST":
        form = TareaForm(request.POST)
        if form.is_valid():
            tarea = form.save(commit=False)
            tarea.proyecto = proyecto
            tarea.producto = producto
            tarea.creado_por = request.user
            tarea.save()
            # La M2M («Otros responsables») sólo se guarda aquí: sin esta línea
            # se perdían en silencio (bug cerrado 2026-09-28).
            form.save_m2m()
            from apps.el_pizarron import runners
            runners.aplicar_desde_form(tarea, form.cleaned_data, actor=request.user)
            emitir(EventoPortavoz(
                tipo="tarea.creada",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"tarea_id": tarea.pk, "proyecto_id": proyecto.pk},
            ))
            with contextlib.suppress(Exception):
                notificar_tarea_asignada(tarea, request.user)
            from . import servicios_actividad
            servicios_actividad.registrar(
                proyecto=proyecto, tipo="tarea_creada",
                descripcion=f"Nueva tarea «{tarea.titulo[:60]}»", actor=request.user,
                url=f"/proyectos/{proyecto.pk}/",
            )
            messages.success(request, f"Tarea «{tarea.titulo}» creada.")
            if es_htmx:
                return HttpResponse(status=204, headers={"HX-Redirect": _redir_detalle(proyecto)})
            return redirect(_redir_detalle(proyecto))
    else:
        form = TareaForm()
    return render(request, "proyectos/_modal_agregar_tarea.html",
                  {"form": form, "proyecto": proyecto, "producto": producto})


@login_required
@require_POST
def producto_tarea_rapida(request, pk, prod_pk):
    """«@persona qué hacer [cuándo]» + Enter en el bloque de tareas de la tarjeta
    de producto (LC 2026-09-28, Oscar): crea la tarea DIRECTO, sin IA, ligada a
    esa línea. Responde el bloque repintado (lista nueva y campo limpio), o el
    mismo bloque con el error y lo que se escribió para no perderlo.

    Ver `apps.los_proyectos.tarea_rapida` para lo que no se adivina.
    """
    from . import tarea_rapida

    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    linea = get_object_or_404(ProyectoProducto, pk=prod_pk, proyecto=proyecto)
    texto = (request.POST.get("texto") or "").strip()
    res = tarea_rapida.crear_desde_texto(
        proyecto=proyecto, producto=linea, texto=texto, usuario=request.user)
    ctx = {
        "linea": linea,
        "tareas": list(_tareas_ligadas([linea.pk])),
        "texto_tarea": "" if res["ok"] else texto,
        "error_tarea": res["error"],
        "tarea_creada": res.get("tarea"),
        "de_entrega": res.get("fecha_de_entrega", False),
    }
    return render(request, "proyectos/_producto_tareas.html", ctx)


def _siguiente_orden_producto(proyecto) -> int:
    """S-Finanzas-UX: un producto nuevo se agrega SIEMPRE al final (append).
    `orden` = max(orden existente) + 1 (default 0 lo mandaba al tope)."""
    from django.db.models import Max
    ultimo = proyecto.productos.aggregate(m=Max("orden"))["m"]
    return (ultimo or 0) + 1


@login_required
def agregar_producto_modal(request, pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = ProyectoProductoForm(request.POST)
        if form.is_valid():
            prod = form.save(commit=False)
            prod.proyecto = proyecto
            if not prod.orden:
                prod.orden = _siguiente_orden_producto(proyecto)
            prod.save()
            proyecto.recalcular_monto_estimado()  # C4
            emitir(EventoPortavoz(
                tipo="proyecto.actualizado",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "campo": "producto_agregado", "producto_id": prod.pk},
            ))
            messages.success(request, "Producto agregado.")
            if es_htmx:
                return HttpResponse(status=204, headers={"HX-Redirect": _redir_detalle(proyecto)})
            return redirect(_redir_detalle(proyecto))
    else:
        form = ProyectoProductoForm()
    from apps.el_catalogo.models import CategoriaServicio
    return render(request, "proyectos/_modal_agregar_producto.html", {
        "form": form, "proyecto": proyecto,
        "categorias_disponibles": CategoriaServicio.objects.filter(activa=True),
        # LC 2026-08-22 (nota 2): el alta rápida de producto ya pide proveedor.
        "proveedores_activos": _proveedores_activos(),
    })


@login_required
def quitar_producto(request, pk, prod_pk):
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    if request.method != "POST":
        return HttpResponseForbidden("Solo POST.")
    ProyectoProducto.objects.filter(proyecto=proyecto, pk=prod_pk).delete()
    proyecto.recalcular_monto_estimado()  # C4
    messages.success(request, "Producto quitado.")
    destino = _redir_detalle(proyecto)
    # V2: la X del desglose económico usa HTMX → recarga consistente (la página
    # se re-renderiza desde la DB, sin desincronizar el sidebar con las tarjetas).
    if _es_htmx(request):
        return HttpResponse(status=204, headers={"HX-Redirect": destino})
    return redirect(destino)


@require_POST
def reordenar_productos(request, pk):
    """LC Fase 2: persiste el orden manual (drag & drop) de las tarjetas de
    producto. Recibe `orden` = lista de pks de ProyectoProducto en el nuevo
    orden. Solo escribe `orden` (no toca el formset ni sus campos), así que el
    autoguardado sigue intacto. Idempotente; ignora pks ajenos al proyecto."""
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    validos = set(proyecto.productos.values_list("pk", flat=True))
    for indice, crudo in enumerate(request.POST.getlist("orden")):
        try:
            prod_pk = int(crudo)
        except (TypeError, ValueError):
            continue
        if prod_pk in validos:
            ProyectoProducto.objects.filter(pk=prod_pk).update(orden=indice)
    return HttpResponse(status=204)


# ── Pestañas por versión de cotización (S-Ajustes-Ago12-B) ───────────────────

def _ctx_version(proyecto, cot, formset):
    from apps.el_catalogo.models import CategoriaServicio
    return {
        "proyecto": proyecto,
        "cot": cot,
        "formset": formset,
        "categorias_disponibles": CategoriaServicio.objects.filter(activa=True),
        "proveedores_activos": _proveedores_activos(),
        # Aviso honesto: en una foto reconstruida el costo se tomó de la línea de
        # hoy, porque la cotización nunca guardó el de entonces.
        "hay_reconstruido": any(f.instance.reconstruido for f in formset.forms),
    }


def _cotizacion_del_proyecto(proyecto, cot_pk):
    """La versión pedida, SIEMPRE acotada a este proyecto. `None` si no es de él.

    El pk puede venir de un POST manipulado, así que se coerciona: `filter(pk="x")`
    levanta ValueError y sería un 500 por un dato basura.
    """
    try:
        pk = int(cot_pk)
    except (TypeError, ValueError):
        return None
    return proyecto.cotizaciones.filter(pk=pk, version__gt=0).first()


def _formset_version(cot, data=None):
    from .forms import ProyectoProductoVersionFormSet
    return ProyectoProductoVersionFormSet(data, instance=cot, prefix="ppv")


@login_required
def productos_version(request, pk, cot_pk):
    """Panel de «Productos involucrados» de UNA versión de cotización.

    GET (HTMX) → las mismas tarjetas sobre la foto de esa versión. Se guarda con
    el autoguardado del proyecto (ver `detalle`), no con un botón propio.
    """
    proyecto = get_object_or_404(Proyecto.objects.select_related("cliente"), pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso para editar este proyecto.")
    cot = _cotizacion_del_proyecto(proyecto, cot_pk)
    if cot is None:
        raise Http404("Esa versión no es de este proyecto.")
    formset = _formset_version(cot)
    from . import services_version
    from .testigo import contexto_version, edicion_version
    services_version.anotar_procesos(formset)
    ctx = _ctx_version(proyecto, cot, formset)
    # El Testigo de la pestaña: lo que tenía la foto al abrirla (el del
    # proyecto se pintó con la página, antes de que la pestaña existiera).
    ctx["edicion_version"] = contexto_version(cot, edicion_version(cot, formset).testigo())
    return render(request, "proyectos/_productos_version.html", ctx)


@login_required
@require_POST
def version_restaurar(request, pk, cot_pk):
    """Repone en las líneas vivas los valores de esa versión.

    No borra lo que el proyecto tenga y la versión no traiga (una línea puede
    tener un egreso ya registrado; hacerla desaparecer dejaría el gasto colgando).
    """
    proyecto = get_object_or_404(Proyecto.objects.select_related("cliente"), pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso para editar este proyecto.")
    cot = _cotizacion_del_proyecto(proyecto, cot_pk)
    if cot is None:
        raise Http404("Esa versión no es de este proyecto.")
    from . import services_version
    res = services_version.restaurar_en_edicion(cot, request.user)
    emitir(EventoPortavoz(
        tipo="cotizacion.version_restaurada",
        actor_id=request.user.pk, actor_email=request.user.email,
        payload={"proyecto_id": proyecto.pk, "cotizacion_id": cot.pk,
                 "version": cot.version, **res},
    ))
    extra = f" y {res['creadas']} agregada(s)" if res["creadas"] else ""
    messages.success(
        request,
        f"{cot.version_label} restaurada: {res['actualizadas']} línea(s) "
        f"actualizada(s){extra}.",
    )
    if _es_htmx(request):
        return HttpResponse(status=204, headers={"HX-Redirect": _redir_detalle(proyecto)})
    return redirect(_redir_detalle(proyecto))


@require_POST
def reordenar_kanban(request):
    """LC 2026-08-04 R3 (Oscar): persiste el orden manual de las tarjetas del
    Kanban dentro de una columna. «Se guarda obvio, es meramente visual».

    Recibe `orden` = lista de pks de Proyecto en el nuevo orden de UNA columna.
    Es compartido: si alguien acomoda la columna, todo el equipo la ve así. Sólo
    escribe `orden_kanban`, así que no toca estados, fechas ni montos. Idempotente
    y acotado a los proyectos que el usuario puede ver.
    """
    if not puede_editar_proyecto(request.user, None):
        return HttpResponseForbidden("Sin permiso.")
    visibles = set(_proyectos_visibles(request.user).values_list("pk", flat=True))
    for indice, crudo in enumerate(request.POST.getlist("orden")):
        try:
            proy_pk = int(crudo)
        except (TypeError, ValueError):
            continue
        if proy_pk in visibles:
            Proyecto.objects.filter(pk=proy_pk).update(orden_kanban=indice)
    return HttpResponse(status=204)


@require_POST
def duplicar_producto(request, pk, prod_pk):
    """LC 2026-08-04 (Oscar): «⧉» ultra chico en la tarjeta — clona esa línea.

    Copia TODO lo que hace a la línea (alias, cantidades, precio/costo, proveedor,
    Descripción, procesos de producción y de venta) y la deja justo debajo de la
    original. NO copia la foto propia del uso ni el vínculo al egreso: la foto se
    pega en la tarjeta nueva si aplica, y el egreso es de la línea original —
    heredarlo la dejaría marcada como ya pagada.
    """
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    original = get_object_or_404(ProyectoProducto, pk=prod_pk, proyecto=proyecto)

    with transaction.atomic():
        # Hueco: la copia queda pegada a la original y lo que venía después se
        # corre un lugar, así el orden manual del arrastre se respeta.
        ProyectoProducto.objects.filter(
            proyecto=proyecto, orden__gt=original.orden
        ).update(orden=F("orden") + 1)
        copia = ProyectoProducto.objects.create(
            proyecto=proyecto,
            servicio=original.servicio,
            variacion=original.variacion,
            proveedor=original.proveedor,
            nombre_proyecto=original.nombre_proyecto,
            # LC 2026-08-18 (Oscar): la foto va ligada al alias, y el alias se
            # copia — así que la foto también. Esto REVIERTE la decisión de
            # Ago12-B («⧉ sin heredar la foto propia»): el punto de partida de
            # una línea duplicada es la línea entera, y si la foto sobra se
            # quita con Supr.
            imagen_file_id=original.imagen_file_id,
            imagen_url=original.imagen_url,
            cantidad=original.cantidad,
            precio_unitario=original.precio_unitario,
            costo_unitario=original.costo_unitario,
            # Las cuentas escritas viajan con sus montos (LC 2026-08-18).
            precio_unitario_expr=original.precio_unitario_expr,
            costo_unitario_expr=original.costo_unitario_expr,
            merma=original.merma,
            incluir_en_calculo=original.incluir_en_calculo,
            nota=original.nota,
            visible_pdf=original.visible_pdf,
            orden=original.orden + 1,
        )
        for proc in original.procesos.all():
            ProyectoProductoProceso.objects.create(
                producto=copia, tipo=proc.tipo, orden=proc.orden,
                proveedor=proc.proveedor, descripcion=proc.descripcion,
                costo=proc.costo, costo_expr=proc.costo_expr,
                por_pieza=proc.por_pieza,
            )
        for venta in original.ventas.all():
            ProyectoProductoVenta.objects.create(
                producto=copia, orden=venta.orden, descripcion=venta.descripcion,
                cantidad=venta.cantidad, precio_unitario=venta.precio_unitario,
                precio_expr=venta.precio_expr,
            )
        # LC 2026-08-17: las escalas de volumen también se clonan, con su
        # activa y su ojo — la copia debe cotizarse igual que la original.
        for esc in original.escalas.all():
            ProyectoProductoEscala.objects.create(
                producto=copia, orden=esc.orden, cantidad=esc.cantidad,
                merma=esc.merma, precio_unitario=esc.precio_unitario,
                precio_unitario_expr=esc.precio_unitario_expr,
                costo_unitario=esc.costo_unitario,
                costo_unitario_expr=esc.costo_unitario_expr,
                impresion_costo=esc.impresion_costo,
                impresion_costo_expr=esc.impresion_costo_expr,
                impresion_por_pieza=esc.impresion_por_pieza,
                extras_json=list(esc.extras_json or []),
                activa=esc.activa, visible_pdf=esc.visible_pdf,
            )

    proyecto.recalcular_monto_estimado()
    emitir(EventoPortavoz(
        tipo="proyecto.actualizado",
        actor_id=request.user.pk, actor_email=request.user.email,
        payload={"proyecto_id": proyecto.pk, "campo": "producto_duplicado",
                 "producto_id": copia.pk, "origen_id": original.pk},
    ))
    messages.success(request, "Producto duplicado.")
    destino = _redir_detalle(proyecto)
    if _es_htmx(request):
        return HttpResponse(status=204, headers={"HX-Redirect": destino})
    return redirect(destino)


def _quitar_imagen_linea(request, linea):
    """Desliga la foto que se está viendo en la tarjeta del proyecto.

    Prefiere quitar la PROPIA del uso: así la línea vuelve a heredar la del
    catálogo (el caso normal de «me equivoqué de foto en este proyecto»). Si la
    línea no tiene propia, la que se ve es la del catálogo y es ésa la que se
    quita — afecta a todos sus usos, y el front lo confirma antes de pedirlo.
    """
    from django.http import JsonResponse

    if linea.imagen_es_propia:
        linea.imagen_file_id = ""
        linea.imagen_url = ""
        linea.save(update_fields=["imagen_file_id", "imagen_url"])
        destino, mensaje = "uso", "✓ Se quitó la foto de este uso."
    else:
        srv = linea.servicio
        if srv is None or not (srv.imagen_file_id or "").strip():
            return JsonResponse({"ok": False, "error": "Este producto no tiene foto."}, status=400)
        srv.imagen_file_id = ""
        srv.imagen_url = ""
        srv.save(update_fields=["imagen_file_id", "imagen_url", "actualizado_en"])
        destino, mensaje = "catalogo", "✓ Se quitó la foto del producto del catálogo."
    emitir(EventoPortavoz(
        tipo="proyecto.producto_imagen",
        actor_id=request.user.pk, actor_email=request.user.email,
        payload={"proyecto_id": linea.proyecto_id, "linea_id": linea.pk,
                 "servicio_id": linea.servicio_id, "destino": destino,
                 "file_id": "", "quitada": True},
    ))
    # `url` vacía: el front esconde la miniatura y vuelve a mostrar el hint.
    return JsonResponse({"ok": True, "quitada": True, "destino": destino,
                         "file_id": "", "url": "", "mensaje": mensaje})


@require_POST
def producto_imagen(request, prod_pk):
    """Sube (o pega) la foto de un producto DESDE la tarjeta del proyecto.

    **A dónde va la foto** (decisión Oscar, 2026-07-26): si la línea tiene alias
    (`nombre_proyecto`), para el cliente es otro producto, así que la foto se
    guarda en ESE uso; si no tiene alias, se guarda en el producto del catálogo
    y la heredan todos sus usos. Lo decide el modelo
    (`ProyectoProducto.imagen_destino`) para que la UI y la vista coincidan.

    Devuelve JSON con la URL de la miniatura y el destino, para que la tarjeta
    (o el historial de usos) se actualice sin recargar. Fallback gracioso si
    Drive falla.
    """
    from django.http import JsonResponse

    from lib import almacen
    from lib.adjuntos import subir

    linea = get_object_or_404(
        ProyectoProducto.objects.select_related("proyecto", "servicio"), pk=prod_pk)
    if not puede_editar_proyecto(request.user, linea.proyecto):
        return HttpResponseForbidden("Sin permiso.")

    # LC 2026-07-26 (Oscar): «poder picar delete en el teclado para borrarla; si
    # no, se queda ligada permanente». Se DESLIGA la foto — el archivo NO se
    # borra de Drive a propósito: el mismo file_id puede estar congelado en una
    # cotización ya enviada (CotizacionItem.imagen_file_id) y borrarlo dejaría
    # huecos en documentos históricos.
    if (request.POST.get("quitar") or "") == "1":
        return _quitar_imagen_linea(request, linea)

    archivo = request.FILES.get("imagen")
    if not archivo:
        return JsonResponse({"ok": False, "error": "No llegó ninguna imagen."}, status=400)
    res = subir(archivo, subcarpeta="Productos")
    if not res.ok:
        return JsonResponse({"ok": False, "error": res.error})
    file_id = res.data.get("id", "")
    url_drive = res.data.get("webViewLink", "") or res.data.get("thumbnailLink", "")
    destino = linea.imagen_destino
    if destino == "uso":
        linea.imagen_file_id = file_id
        linea.imagen_url = url_drive
        linea.save(update_fields=["imagen_file_id", "imagen_url"])
    else:
        srv = linea.servicio
        srv.imagen_file_id = file_id
        srv.imagen_url = url_drive
        srv.save(update_fields=["imagen_file_id", "imagen_url", "actualizado_en"])
        # Si la línea traía una foto propia de antes, se limpia: el usuario
        # acaba de decidir que la del catálogo es la buena.
        if linea.imagen_file_id:
            linea.imagen_file_id = ""
            linea.imagen_url = ""
            linea.save(update_fields=["imagen_file_id", "imagen_url"])
    emitir(EventoPortavoz(
        tipo="proyecto.producto_imagen",
        actor_id=request.user.pk, actor_email=request.user.email,
        payload={"proyecto_id": linea.proyecto_id, "linea_id": linea.pk,
                 "servicio_id": linea.servicio_id, "destino": destino,
                 "file_id": file_id},
    ))
    return JsonResponse({
        "ok": True,
        "destino": destino,
        "file_id": file_id,
        "url": almacen.url(file_id),
        "mensaje": ("✓ Foto guardada para este uso." if destino == "uso"
                    else "✓ Foto guardada en el producto del catálogo."),
    })


# ── Cotizaciones del proyecto (recuadro versionado, render Oscar 2026-06-27) ──

# El botón "Enviar" del recuadro aún no manda correo real (El Cartero ya existe,
# se cablea después). Por ahora es placeholder → rickroll (decisión Oscar).
RICKROLL_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

# A dónde pasa el proyecto una vez que ya tiene cotización (LC 2026-08-04): el
# paso siguiente del ciclo LC después de «Por cotizar».
_ESTADO_TRAS_COTIZAR = "esperando_respuesta"


def _ctx_facturas(proyecto, user) -> dict:
    """Contexto del recuadro «Facturas ligadas» del detalle de proyecto (LC #9).

    Lista las facturas del proyecto (incl. canceladas, atenuadas), más recientes
    primero. `puede_facturar` habilita el botón «+ Nueva».

    LC 2026-07-29 (Oscar): el recuadro muestra también el MONTO y la FECHA DE
    EMISIÓN. El total se calcula aquí y se cuelga de cada objeto (`total_calc`)
    en vez de llamar al método desde la plantilla: así el prefetch evita un par
    de consultas por renglón."""
    from lib.permisos import puede_crear_facturacion
    facturas = list(
        proyecto.facturas
        .select_related("cliente")
        .prefetch_related("items", "impuestos__tasa")
        .order_by("-creado_en")[:20]
    )
    for f in facturas:
        try:
            f.total_calc = f.calcular_totales()["total"]
        except Exception:  # noqa: BLE001 — un total raro no tumba el detalle
            f.total_calc = None
    return {
        "facturas_proyecto": facturas,
        "puede_facturar": puede_crear_facturacion(user),
    }


def _ctx_cotizaciones(proyecto, user) -> dict:
    """Contexto del recuadro «Cotizaciones» del detalle de proyecto.

    El estatus es ÚNICO para la cotización del proyecto (vive en la versión más
    reciente, la única editable). El pizza-tracker pinta los pasos CONFIGURADOS
    en Gerencia (EstadoCotizacion activos, ordenados): los previos como 'done',
    el actual 'current' y los siguientes 'future'. Crece/encoge según cuántos
    pasos haya. Las versiones pasadas muestran un círculo de color = su último
    estado (solo lectura); solo la más reciente cambia de estatus (LC 2026-06-30).
    """
    from apps.cotizaciones.models import estados_cot_activos, mapa_estados_cot

    from lib.permisos import (
        puede_crear_cotizaciones,
        puede_editar_cotizaciones,
        puede_ver_cotizaciones,
    )
    cots = list(proyecto.cotizaciones.filter(version__gt=0).order_by("version"))
    latest = cots[-1] if cots else None
    activos = estados_cot_activos()
    mapa = mapa_estados_cot()
    estado_actual = latest.estado if latest else None

    def _tracker_de(estado):
        """Pasos configurados con fase done/current/future según `estado`."""
        idx = next((i for i, e in enumerate(activos) if e["slug"] == estado), None)
        out = []
        for i, e in enumerate(activos):
            fase = ("future" if idx is None else
                    ("done" if i < idx else ("current" if i == idx else "future")))
            out.append({**e, "fase": fase, "num": i + 1})
        return out

    # LC 2026-07 (D3): CADA versión lleva su propio tracker (dentro de su
    # desplegable). La versión activa abre por default; las pasadas, cerradas.
    for c in cots:
        c.tracker_steps = _tracker_de(c.estado)
    tracker = _tracker_de(estado_actual)  # compat con el resto del contexto
    ts = None
    if latest:
        ts = {
            "enviada": latest.enviada_en,
            "aprobada": latest.aprobada_en,
            "pagada": latest.pagada_en,
        }.get(estado_actual) or latest.creado_en
    # LC 2026-08-04 (Oscar): «si un proyecto está en estatus Por Cotizar, después
    # de que se haya generado la primera cotización, agregar un botón chiquito
    # abajo de este recuadro que diga pasar a status "esperando respuesta"?
    # Check y x». Se sugiere sólo si de verdad se puede aplicar: hay al menos una
    # versión, el proyecto sigue en `por_cotizar`, quien mira puede cambiarle el
    # estado y el estado destino está ACTIVO en el catálogo de Gerencia (si el
    # super_admin lo apagó, `CambiarEstadoForm` lo rechazaría).
    destino_activo = EstadoProyecto.objects.filter(
        slug=_ESTADO_TRAS_COTIZAR, activo=True).exists()
    sugerir_esperando = bool(
        cots
        and proyecto.estado == "por_cotizar"
        and destino_activo
        and puede_cambiar_estado_proyecto(user)
    )
    return {
        "proyecto": proyecto,
        "cotizaciones_proyecto": cots,
        "cot_latest_pk": latest.pk if latest else None,
        # El semáforo es un partial compartido con la PÁGINA de la cotización
        # (LC 2026-08-23), así que recibe por contexto a dónde postear y qué
        # repintar: aquí el recuadro completo, allá sólo el semáforo. Un
        # `{% url %}` no cabe dentro de un `{% include with %}`.
        "url_estado_cot": reverse("proyectos-cotizacion-estado", args=[proyecto.pk]),
        "target_panel_cot": f"#cotizaciones-panel-{proyecto.pk}",
        "sugerir_esperando": sugerir_esperando,
        "estado_tras_cotizar": _ESTADO_TRAS_COTIZAR,
        "estado_tras_cotizar_label": (
            EstadoProyecto.objects.filter(slug=_ESTADO_TRAS_COTIZAR)
            .values_list("label", flat=True).first() or "Esperando respuesta"
        ),
        # Versión más reciente: el descarte de la sugerencia se recuerda por
        # (proyecto, versión), así que al generar una versión nueva vuelve a
        # ofrecerse.
        "cot_version_actual": latest.version if latest else 0,
        "cot_estado_actual": estado_actual,
        "cot_estado_label": (mapa.get(estado_actual) or {}).get("label", estado_actual or ""),
        "cot_estado_color": (mapa.get(estado_actual) or {}).get("color", "#667085"),
        "cot_estados_activos": activos,
        "cot_tracker": tracker,
        "cot_estado_ts_fmt": _fmt_fechahora(ts),
        "cot_next_version": (latest.version + 1) if latest else 1,
        "puede_cotizar": puede_crear_cotizaciones(user),
        "puede_estado": puede_editar_cotizaciones(user),
        "ver_cotizaciones": puede_ver_cotizaciones(user),
        # S-LC-Feedback-V13: cuando el estatus es «anticipo» se ofrece registrar
        # el ingreso del anticipo (botón en el recuadro). cot_total alimenta los
        # atajos de 50%/etc. del modal.
        "cot_es_anticipo": estado_actual == "anticipo",
        "cot_total": (latest.calcular_totales()["total"] if latest else 0),
        "puede_anticipo": puede_ver_finanzas(user),
        "rickroll_url": RICKROLL_URL,
    }


def _cot_a_enviar(request, proyecto):
    """La cotización cuyo modal de envío hay que abrir al cargar, o None.

    Sale de `?enviar_cot=`, que es lo que manda «Generar y enviar» de la vista
    previa. Se valida en la vista y no en la plantilla por dos razones: un valor
    que no sea número reventaría el `{% url %}` y con él la página entera, y una
    pk cualquiera abriría el envío de una cotización de otro proyecto. Aquí sólo
    pasa lo que es de ESTE proyecto y para quien puede enviar.
    """
    from lib.permisos import puede_enviar_cotizaciones

    crudo = (request.GET.get("enviar_cot") or "").strip()
    if not crudo.isdigit() or not puede_enviar_cotizaciones(request.user):
        return None
    from apps.cotizaciones.models import Cotizacion
    return (Cotizacion.objects
            .filter(pk=int(crudo), proyecto=proyecto)
            .values_list("pk", flat=True)
            .first())


def _cot_a_bajar(request, proyecto):
    """La cotización cuyo PDF hay que bajar al cargar, o None.

    Sale de `?bajar_cot=`, que es lo que deja «Generar y bajar PDF». Mismas
    razones que `_cot_a_enviar`: el valor viene de la barra de direcciones, así
    que se valida aquí (número, de ESTE proyecto, y quien pide puede ver
    cotizaciones, que es lo que exige el PDF) y no en la plantilla.

    Devuelve `{"pk", "url", "nombre", "version"}`. El `nombre` sale de
    `services.nombre_archivo`, la MISMA función con la que se nombra el adjunto
    del correo (#166): el archivo que se baja aquí y el que se manda se llaman
    igual por construcción, no por casualidad.
    """
    from lib.permisos import puede_ver_cotizaciones

    crudo = (request.GET.get("bajar_cot") or "").strip()
    if not crudo.isdigit() or not puede_ver_cotizaciones(request.user):
        return None
    from apps.cotizaciones import services as cot_services
    from apps.cotizaciones.models import Cotizacion

    cot = (Cotizacion.objects
           .select_related("cliente", "proyecto")
           .filter(pk=int(crudo), proyecto=proyecto).first())
    if cot is None:
        return None
    return {
        "pk": cot.pk,
        "url": reverse("cotizaciones:pdf", args=[cot.pk]),
        "nombre": f"{cot_services.nombre_archivo(cot)}.pdf",
        "version": cot.version_label,
    }


@login_required
def previsualizar_cotizacion(request, pk):
    """Enseña el documento de la versión que se generaría, SIN generarla.

    «Generar vN» hace dos cosas a la vez —congela la versión y la crea— y una
    versión de más no es gratis: cambia el número que ve el cliente, reinicia el
    semáforo de estatus al primer paso y se lleva una foto de los productos del
    proyecto que después alimenta las pestañas v1/v2/… del recuadro.

    Así que esto **genera de verdad y deshace**: lo que ves es lo que se va a
    generar, porque es lo que se generó. Armar un HTML parecido con los datos
    del proyecto sería peor que no tener la pantalla — se vería bien y mentiría
    justo en lo que importa (el redondeo de los impuestos, qué líneas se
    agrupan, qué foto sale, cómo cae la paginación).

    Lo que hace que deshacer sea seguro, y está cubierto por tests:

    - El número de versión y el correlativo `COT-YYYY-NNNN` salen de leer el
      máximo dentro de la transacción, así que el rollback los devuelve.
    - La foto de los productos (`services_version.fotografiar`) corre dentro del
      mismo `atomic`, así que se revierte con todo lo demás.
    - El aviso del Portavoz encola en Redis, que NO es transaccional. Por eso
      `generar_desde_proyecto` lo registra con `on_commit`: Django lo descarta
      con el rollback, sin que esta vista tenga que pedir nada.
    - Nada de esto toca la red. Desde S-Medios-V1 el documento lee las fotos del
      disco, así que la transacción es corta — importa porque mientras dura
      retiene el `select_for_update` del correlativo, y un «Generar» de otra
      persona esperaría.

    Es GET porque de puertas afuera no muta nada, y así se abre con un enlace.
    """
    from django.middleware.csrf import get_token

    from lib.permisos import puede_crear_cotizaciones
    proyecto = get_object_or_404(Proyecto.objects.select_related("cliente"), pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    # La antesala de generar pide el permiso de CREAR, no el de ver: quien no
    # puede generar no tiene por qué ensayarlo.
    if not puede_crear_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para crear cotizaciones.")

    from apps.cotizaciones import services as cot_services

    from lib.permisos import puede_enviar_cotizaciones, puede_ver_cotizaciones

    url_generar = reverse("proyectos-generar-cotizacion", args=[proyecto.pk])
    acciones = [{
        "url": url_generar,
        "label": "Generar",
        "clase": "lc-btn",
        "hidden": {},
    }]
    if puede_ver_cotizaciones(request.user):
        # LC 2026-10-14 (Oscar): «generar y bajar pdf». Mismo POST de «Generar»
        # con `y_pdf`: confirma la versión y de ahí arranca la descarga en el
        # detalle del proyecto. Sin permiso de ver cotizaciones no se ofrece:
        # el PDF lo exige.
        acciones.append({
            "url": url_generar,
            "label": "Generar y bajar PDF",
            "clase": "lc-btn",
            "hidden": {"y_pdf": "1"},
        })
    if puede_enviar_cotizaciones(request.user):
        acciones.append({
            "url": url_generar,
            "label": "Generar y enviar",
            "clase": "lc-btn",
            # Genera (confirma) y de ahí abre el correo. El orden importa: si el
            # correo falla, la versión existe y se reintenta desde el recuadro.
            "hidden": {"y_enviar": "1"},
        })

    with transaction.atomic():
        cot = cot_services.generar_desde_proyecto(proyecto, request.user)
        html = cot_services.construir_html_pdf(
            cot,
            preview=True,
            acciones=acciones,
            csrf_token=get_token(request),
            # El PDF real lo arma Google desde una cotización guardada, y ésta
            # se va a deshacer: el botón daría 404.
            descargable=False,
            aviso=f"Vista previa de {cot.version_label} · todavía no se genera",
            # LC 2026-10-14 (Oscar): «un botón de atrás o salir». Vuelve al
            # proyecto sin haber generado nada (la versión se deshace al
            # terminar esta vista).
            volver_url=reverse("proyectos-detalle", args=[proyecto.pk]),
            volver_label="Atrás",
        )
        transaction.set_rollback(True)
    return HttpResponse(html)


@login_required
@require_POST
def generar_cotizacion(request, pk):
    """Genera la siguiente versión de cotización del proyecto desde los
    Productos involucrados actuales (snapshot). Devuelve el recuadro re-render.

    Con `y_enviar` (lo manda la vista previa) termina abriendo el envío por
    correo. Se hace en dos pasos a propósito —generar confirma, y de ahí se
    redirige— en vez de un endpoint que haga las dos cosas en una transacción:
    mezclar el congelado de la versión con una llamada de red es justo el estado
    intermedio que no queremos. Si el correo falla, la versión ya existe.
    """
    from lib.permisos import puede_crear_cotizaciones
    proyecto = get_object_or_404(Proyecto.objects.select_related("cliente"), pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    if not puede_crear_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para crear cotizaciones.")
    from apps.cotizaciones import services as cot_services
    cot = cot_services.generar_desde_proyecto(proyecto, request.user)
    messages.success(request, f"Cotización {cot.version_label} generada ({cot.codigo}).")
    # Qué hay que hacer al volver al detalle. Se decide DESPUÉS de confirmar la
    # versión y, para cada cosa, sólo si el usuario puede: pedir «enviar» o
    # «bajar PDF» sin el permiso no rompe, se queda en «sólo generar».
    #
    # · `y_enviar` (vista previa) abre el envío por correo. El modal es HTMX y
    #   vive en el detalle del proyecto, así que se pide al recargar — el mismo
    #   camino del `?motivo=1` de la cancelación (LC 2026-08-07).
    # · `y_pdf` (recuadro del proyecto y vista previa) baja el PDF. La descarga
    #   no vive aquí: la arma Google y tarda segundos, y mezclarla con la
    #   transacción de la versión es el estado intermedio que no queremos. El
    #   detalle la pide al cargar (`?bajar_cot=`) y le da su estado de carga.
    from lib.permisos import puede_enviar_cotizaciones, puede_ver_cotizaciones
    pedidas = []
    if request.POST.get("y_enviar") and puede_enviar_cotizaciones(request.user):
        pedidas.append(f"enviar_cot={cot.pk}")
    if request.POST.get("y_pdf") and puede_ver_cotizaciones(request.user):
        pedidas.append(f"bajar_cot={cot.pk}")
    if pedidas:
        destino = f"{_redir_detalle(proyecto)}?{'&'.join(pedidas)}"
        if _es_htmx(request):
            return HttpResponse(status=204, headers={"HX-Redirect": destino})
        return redirect(destino)
    if _es_htmx(request):
        ctx = _ctx_cotizaciones(proyecto, request.user)
        html = render_to_string("proyectos/_cotizaciones_panel.html", ctx, request=request)
        # LC 2026-08-07 (Oscar): además de la sugerencia chica del recuadro, el
        # «¿pasar a Esperando respuesta?» sale como modal al generar — de los que
        # no se pueden pasar por alto. Viaja pegado por OOB al `#modal-slot`.
        if ctx.get("sugerir_esperando"):
            html += render_to_string("proyectos/_modal_pasar_esperando.html", ctx, request=request)
        return HttpResponse(html)
    return redirect(_redir_detalle(proyecto))


@login_required
@require_POST
def cotizacion_estado(request, pk):
    """Cambia el estatus ÚNICO de la cotización del proyecto. Opera sobre la
    versión más reciente (la única editable): lo dispara el dropdown de la
    última versión o el pizza-tracker. Devuelve el recuadro re-renderizado."""
    from apps.cotizaciones import services as cot_services
    from apps.cotizaciones.models import Cotizacion

    from lib.permisos import puede_editar_cotizaciones
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    if not puede_editar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para editar cotizaciones.")
    # LC 2026-07 (D3): puede venir `cot_pk` para cambiar el estado de UNA versión
    # concreta (cada versión tiene su tracker). Sin él, opera sobre la más reciente.
    cot_pk = request.POST.get("cot_pk")
    if cot_pk:
        objetivo = Cotizacion.objects.filter(proyecto=proyecto, pk=cot_pk, version__gt=0).first()
    else:
        objetivo = (
            Cotizacion.objects.filter(proyecto=proyecto, version__gt=0)
            .order_by("-version").first()
        )
    if objetivo is None:
        messages.error(request, "No hay cotizaciones generadas todavía.")
    else:
        try:
            cot_services.marcar_estado_proyecto(objetivo, request.POST.get("estado", ""), request.user)
        except ValueError as exc:
            messages.error(request, str(exc))
    if _es_htmx(request):
        panel = render(request, "proyectos/_cotizaciones_panel.html",
                       _ctx_cotizaciones(proyecto, request.user))
        # S-Finanzas-UX (gancho de anticipos): al pasar a «anticipo», si el
        # proyecto YA tiene ingresos, se abre el modal (OOB) para ofrecer ligar
        # uno existente en vez de duplicar. Solo con permiso de finanzas.
        if (request.POST.get("estado") == "anticipo"
                and puede_ver_finanzas(request.user)
                and proyecto.ingresos.filter(anulado=False).exists()):
            oob = render(request, "proyectos/_modal_registrar_anticipo_oob.html",
                         _ctx_anticipo(proyecto))
            return HttpResponse(panel.content + b"\n" + oob.content)
        # LC 2026-08-17: al APROBAR, si algún producto sigue ofreciendo más de una
        # cantidad, se pregunta cuál quedó — el cliente ya decidió. Al confirmar,
        # ésa queda activa y las demás salen del documento.
        # Sólo a quien puede aplicarlo: el modal toca las LÍNEAS del proyecto, y
        # quien edita cotizaciones no necesariamente edita proyectos — le saldría
        # una pregunta que al confirmar contestaría 403.
        if (request.POST.get("estado") == "aprobada"
                and puede_editar_proyecto(request.user, proyecto)):
            lineas = _lineas_con_varias_opciones(proyecto)
            if lineas:
                oob = render(request, "proyectos/_modal_escalas_oob.html",
                             {"proyecto": proyecto, "lineas": lineas})
                return HttpResponse(panel.content + b"\n" + oob.content)
        return panel
    return redirect(_redir_detalle(proyecto))


def _toca_aprobar_cotizacion(proyecto, anterior: str, nuevo: str) -> bool:
    """Si al cambiar de estado conviene ofrecer aprobar la cotización.

    Se ofrece cuando el proyecto ENTRA a «En proceso de diseño» o más adelante
    (sin contar los detenidos) y su última cotización todavía no llegó a
    Aprobada. Defensivo: cualquier fallo devuelve False — el cambio de estado
    nunca se cae por un aviso.
    """
    from apps.cotizaciones.models import Cotizacion, mapa_estados_cot

    from .models import slugs_en_proceso_en_adelante
    try:
        en_adelante = slugs_en_proceso_en_adelante()
        if nuevo not in en_adelante or anterior in en_adelante:
            return False
        cot = (Cotizacion.objects.filter(proyecto=proyecto, version__gt=0)
               .order_by("-version").first())
        if cot is None:
            return False
        estados = mapa_estados_cot()
        orden_actual = (estados.get(cot.estado) or {}).get("orden")
        orden_aprobada = (estados.get("aprobada") or {}).get("orden")
        if orden_actual is None or orden_aprobada is None:
            return False
        return orden_actual < orden_aprobada
    except Exception:  # noqa: BLE001 — el aviso nunca tumba el cambio de estado
        return False


def _lineas_con_varias_opciones(proyecto):
    """Líneas del proyecto que hoy imprimen más de una cantidad (escalas de
    volumen). Vacío = nada que preguntar."""
    lineas = []
    for pp in (proyecto.productos.filter(incluir_en_calculo=True)
               .prefetch_related("escalas")):
        if len(pp.opciones_documento()) > 1:
            lineas.append(pp)
    return lineas


@login_required
def escalas_elegir(request, pk):
    """«¿Con cuál cantidad quedó?» — deja UNA sola opción por producto.

    LC 2026-08-17 (Oscar): al aprobar la cotización el cliente ya escogió, así
    que se fuerza el corte. Al confirmar, la opción elegida queda ACTIVA (es la
    que calcula el proyecto) y las demás se apagan del documento; las escalas no
    se borran — el histórico de lo que se ofreció se conserva.

    GET (HTMX) pinta el modal; POST aplica. Patrón Wave 5.
    """
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    lineas = _lineas_con_varias_opciones(proyecto)

    if request.method == "POST":
        with transaction.atomic():
            for pp in lineas:
                elegida = (request.POST.get(f"opcion-{pp.pk}") or "").strip()
                # Primero se apagan TODAS: el constraint parcial de la base no
                # tolera dos activas ni un instante.
                pp.escalas.update(activa=False)
                if elegida and elegida != "a":
                    ProyectoProductoEscala.objects.filter(
                        producto=pp, pk=elegida).update(activa=True, visible_pdf=True)
                    pp.escalas.exclude(pk=elegida).update(visible_pdf=False)
                    pp.visible_pdf = False
                else:
                    pp.escalas.update(visible_pdf=False)
                    pp.visible_pdf = True
                pp.save(update_fields=["visible_pdf"])
        proyecto.recalcular_monto_estimado()
        emitir(EventoPortavoz(
            tipo="proyecto.actualizado",
            actor_id=request.user.pk, actor_email=request.user.email,
            payload={"proyecto_id": proyecto.pk, "escalas_confirmadas": len(lineas)},
        ))
        messages.success(request, "Listo: quedó una sola cantidad por producto.")
        if _es_htmx(request):
            return HttpResponse(status=204, headers={
                "HX-Redirect": _redir_detalle(proyecto)})
        return redirect(_redir_detalle(proyecto))

    return render(request, "proyectos/_modal_escalas.html",
                  {"proyecto": proyecto, "lineas": lineas})


@login_required
def modal_aprobar_cotizacion(request, pk):
    """«¿Pasar la cotización a Aprobada?» — sale cuando el proyecto entra a
    producción (LC 2026-08-17, Oscar). Si el taller ya está trabajando, la
    cotización debería estar aprobada. Solo GET: el botón del modal reusa
    `proyectos-cotizacion-estado`."""
    from apps.cotizaciones.models import Cotizacion, mapa_estados_cot

    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    cot = (Cotizacion.objects.filter(proyecto=proyecto, version__gt=0)
           .order_by("-version").first())
    if cot is None:
        return HttpResponse("")
    estados = mapa_estados_cot()
    return render(request, "proyectos/_modal_aprobar_cotizacion.html", {
        "proyecto": proyecto,
        "cot": cot,
        "estado_actual_label": (estados.get(cot.estado) or {}).get("label", cot.estado),
        "aprobada_label": (estados.get("aprobada") or {}).get("label", "Aprobada"),
    })


def _ctx_anticipo(proyecto, form=None):
    """Contexto del modal de anticipo. S-Finanzas-UX: incluye los ingresos ya
    registrados en el proyecto para OFRECER ligar uno como el anticipo (en vez
    de crear un duplicado)."""
    from apps.cotizaciones.models import Cotizacion
    from django.utils import timezone

    from .forms import RegistrarAnticipoForm
    latest = (
        Cotizacion.objects.filter(proyecto=proyecto, version__gt=0)
        .order_by("-version").first()
    )
    total = latest.calcular_totales()["total"] if latest else Decimal("0.00")
    if form is None:
        form = RegistrarAnticipoForm(initial={"fecha": timezone.localdate(), "metodo": "transferencia"})
    return {
        "proyecto": proyecto, "form": form, "cot_total": total, "cot": latest,
        "ingresos_existentes": list(
            proyecto.ingresos.filter(anulado=False).order_by("-fecha")[:10]
        ),
    }


@login_required
def registrar_anticipo_modal(request, pk):
    """S-LC-Feedback-V13 — modal para registrar el INGRESO del anticipo de la
    cotización del proyecto. Sin monto predeterminado: la UI ofrece botones
    rápidos (25/50/100% del total) o monto personalizado. El ingreso queda
    ligado al proyecto. Gated por finanzas (mismo permiso que Tesorería)."""
    from .forms import RegistrarAnticipoForm
    proyecto = get_object_or_404(Proyecto.objects.select_related("cliente"), pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    if not puede_ver_finanzas(request.user):
        return HttpResponseForbidden("Sin permiso para registrar ingresos.")
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = RegistrarAnticipoForm(request.POST)
        if form.is_valid():
            from apps.cotizaciones.models import Cotizacion
            from apps.tesoreria.models import Ingreso
            latest = (
                Cotizacion.objects.filter(proyecto=proyecto, version__gt=0)
                .order_by("-version").first()
            )
            ref = latest.codigo if latest else proyecto.codigo
            ing = Ingreso.objects.create(
                proyecto=proyecto,
                cliente=proyecto.cliente,
                monto=form.cleaned_data["monto"],
                fecha=form.cleaned_data["fecha"],
                metodo=form.cleaned_data["metodo"],
                descripcion=f"Anticipo · {ref}",
                referencia_externa=f"Anticipo {ref}"[:100],
                creado_por=request.user if request.user.is_authenticated else None,
            )
            emitir(EventoPortavoz(
                tipo="tesoreria.ingreso_registrado",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"ingreso_id": ing.pk, "proyecto_id": proyecto.pk, "origen": "anticipo"},
            ))
            messages.success(request, f"Anticipo registrado en {proyecto.codigo}.")
            destino = _redir_detalle(proyecto)
            return HttpResponse(status=204, headers={"HX-Redirect": destino}) if es_htmx else redirect(destino)
        return render(request, "proyectos/_modal_registrar_anticipo.html", _ctx_anticipo(proyecto, form))
    return render(request, "proyectos/_modal_registrar_anticipo.html", _ctx_anticipo(proyecto))


@login_required
@require_POST
def vincular_ingreso_anticipo(request, pk):
    """S-Finanzas-UX: liga un ingreso YA registrado como el anticipo de la
    cotización (evita duplicar). Marca su descripción/referencia y cierra."""
    from apps.cotizaciones.models import Cotizacion
    from apps.tesoreria.models import Ingreso
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_ver_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin acceso a este proyecto.")
    if not puede_ver_finanzas(request.user):
        return HttpResponseForbidden("Sin permiso para registrar ingresos.")
    ing = Ingreso.objects.filter(
        pk=request.POST.get("ingreso_id"), proyecto=proyecto, anulado=False,
    ).first()
    if ing:
        latest = (
            Cotizacion.objects.filter(proyecto=proyecto, version__gt=0)
            .order_by("-version").first()
        )
        ref = latest.codigo if latest else proyecto.codigo
        marca = f"Anticipo · {ref}"
        if marca.lower() not in (ing.descripcion or "").lower():
            ing.descripcion = (f"{marca} — {ing.descripcion}".rstrip(" —"))[:300]
        ing.referencia_externa = f"Anticipo {ref}"[:100]
        ing.save()
        emitir(EventoPortavoz(
            tipo="tesoreria.ingreso_registrado",
            actor_id=request.user.pk, actor_email=request.user.email,
            payload={"ingreso_id": ing.pk, "proyecto_id": proyecto.pk,
                     "origen": "anticipo_vinculado"},
        ))
        messages.success(request, f"Ingreso {ing.codigo} ligado como anticipo de {ref}.")
    else:
        messages.error(request, "No se encontró el ingreso a ligar.")
    destino = _redir_detalle(proyecto)
    return HttpResponse(status=204, headers={"HX-Redirect": destino}) if _es_htmx(request) else redirect(destino)


@login_required
def toggle_proveedor_iva(request, pk, prov_pk):
    """Prende/apaga el IVA de un proveedor, SOLO en este proyecto (reporte Oscar).

    Sin fila = IVA prendido (default). Primer toggle crea la fila en False; los
    siguientes la voltean. Devuelve el panel de proveedores por OOB."""
    from apps.el_catalogo.models import Proveedor
    from apps.los_proyectos.models import ProyectoProveedorIva
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    if request.method != "POST":
        return HttpResponseForbidden("Solo POST.")
    prov = get_object_or_404(Proveedor, pk=prov_pk)
    obj, creado = ProyectoProveedorIva.objects.get_or_create(
        proyecto=proyecto, proveedor=prov, defaults={"aplica_iva": False},
    )
    if not creado:
        obj.aplica_iva = not obj.aplica_iva
        obj.save(update_fields=["aplica_iva"])
    return _render_panel_proveedores(request, proyecto)


def _render_panel_proveedores(request, proyecto):
    """Repinta el recuadro de Proveedores por OOB (toggle de IVA, ligar gasto…)."""
    return render(request, "proyectos/_proveedores_panel.html", {
        "proyecto": proyecto, **_ctx_proveedores(proyecto),
        "puede_editar": True, "oob": True,
        # El swap por OOB reemplaza el <section>: sin el `order-*` el panel se
        # saldría de su lugar en el orden de móvil (ver `_guardado_oob.html`).
        "clase_extra": "order-6 xl:order-none",
    })


@login_required
@require_POST
def ligar_gasto_proveedor(request, pk, proc_pk):
    """LC 2026-08-07 (Oscar): liga un gasto suelto de proceso a UN proveedor.

    «En el recuadro de proveedores dentro de un proyecto, los gastos adicionales
    de procesos etc, hay que mostrarlos aquí hasta abajo […] con opción de
    ligarlo con un botón a un proveedor.» Al ligarlo, el gasto deja la lista de
    sueltos y se suma a la tarjeta de ese proveedor (y a su deuda).

    Con `proveedor` vacío se desliga, por si se eligió el equivocado.
    """
    from apps.el_catalogo.models import Proveedor
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    proceso = get_object_or_404(
        ProyectoProductoProceso, pk=proc_pk, producto__proyecto=proyecto)
    crudo = (request.POST.get("proveedor") or "").strip()
    proveedor = Proveedor.objects.filter(pk=crudo, activo=True).first() if crudo else None
    if crudo and proveedor is None:
        return HttpResponseForbidden("Proveedor inválido.")
    proceso.proveedor = proveedor
    proceso.save(update_fields=["proveedor"])
    emitir(EventoPortavoz(
        tipo="proyecto.gasto_ligado_proveedor",
        actor_id=request.user.pk, actor_email=request.user.email,
        payload={"proyecto_id": proyecto.pk, "proceso_id": proceso.pk,
                 "proveedor_id": proveedor.pk if proveedor else None},
    ))
    return _render_panel_proveedores(request, proyecto)


@login_required
def agregar_proveedor_modal(request, pk):
    """C5 S-LC-Feedback-V6: asignar un proveedor (existente o nuevo) al proyecto."""
    from apps.los_proyectos.forms import ProyectoProveedorForm
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = ProyectoProveedorForm(request.POST)
        if form.is_valid():
            pv = form.save(commit=False)
            pv.proyecto = proyecto
            pv.save()
            emitir(EventoPortavoz(
                tipo="proyecto.actualizado",
                actor_id=request.user.pk, actor_email=request.user.email,
                payload={"proyecto_id": proyecto.pk, "campo": "proveedor_asignado", "proveedor_id": pv.proveedor_id},
            ))
            messages.success(request, "Proveedor agregado al proyecto.")
            if es_htmx:
                return HttpResponse(status=204, headers={"HX-Redirect": _redir_detalle(proyecto)})
            return redirect(_redir_detalle(proyecto))
    else:
        form = ProyectoProveedorForm()
    return render(request, "proyectos/_modal_agregar_proveedor.html", {"form": form, "proyecto": proyecto})


@login_required
def quitar_proveedor(request, pk, prov_pk):
    from apps.los_proyectos.models import ProyectoProveedor
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    if request.method != "POST":
        return HttpResponseForbidden("Solo POST.")
    ProyectoProveedor.objects.filter(proyecto=proyecto, pk=prov_pk).delete()
    messages.success(request, "Proveedor quitado del proyecto.")
    destino = _redir_detalle(proyecto)
    if _es_htmx(request):
        return HttpResponse(status=204, headers={"HX-Redirect": destino})
    return redirect(destino)


@login_required
def deshacer(request, pk):
    """Render-V2: deshace el último guardado restaurando el frame de Redis."""
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not puede_editar_proyecto(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso.")
    if request.method != "POST":
        return HttpResponseForbidden("Solo POST.")
    from . import services_undo
    if services_undo.deshacer(proyecto):
        edicion.firmar(proyecto, request.user)
        emitir(EventoPortavoz(
            tipo="proyecto.actualizado",
            actor_id=request.user.pk, actor_email=request.user.email,
            payload={"proyecto_id": proyecto.pk, "campo": "undo"},
        ))
        messages.success(request, "Se deshizo el último cambio.")
    else:
        messages.info(request, "No hay cambios que deshacer.")
    destino = _redir_detalle(proyecto)
    if _es_htmx(request):
        return HttpResponse(status=204, headers={"HX-Redirect": destino})
    return redirect(destino)


# ── Gastos no registrados → egresos (contabilidad en línea) ──────────────

def _puede_registrar_gastos(user, proyecto) -> bool:
    """Puede registrar gastos quien edita el proyecto O quien lleva finanzas
    (contador desde la página de Tesorería)."""
    return puede_editar_proyecto(user, proyecto) or puede_ver_finanzas(user)


def _destino_registro(request, proyecto):
    if (request.POST.get("volver") or "").strip() == "tesoreria":
        return reverse("tesoreria:gastos-no-registrados")
    return reverse("proyectos-detalle", args=[proyecto.pk])


# LC #16: método por defecto «Tarjeta empresa»; métodos personales que, al
# elegirse, mutan el estado a «Por reembolsar» (front + back).
METODO_PAGO_DEFAULT = "tarjeta_empresa"
# Solo dos estados: Pagado (default) y Por reembolsar.
ESTADOS_PAGO_UI = [("pagado", "Pagado (saldado)"),
                   ("por_reembolsar", "Por reembolsar al empleado")]


def _ctx_modal_pago(proyecto, *, info, accion_url, error=None):
    """Contexto del modal «Registrar pago».

    Compartido por el modal de UNA unidad de gasto y por el de un proveedor
    completo (LC 2026-07-26): el formulario es el mismo, sólo cambian el hero y
    la URL a la que postea (`accion_url`).
    """
    from datetime import date as _date
    from decimal import Decimal

    from apps.el_catalogo.models import Proveedor
    from apps.tesoreria.models import CentroDeCosto
    from apps.tesoreria.models.egreso import (
        METODOS_EGRESO,
        METODOS_EGRESO_FORM,
        METODOS_REEMBOLSO,
    )

    from cuentas.models.usuario import Usuario

    from . import gastos

    # Pares (valor, etiqueta) del subconjunto del form (METODOS_EGRESO_FORM son
    # sólo valores; las etiquetas viven en METODOS_EGRESO).
    _labels_metodo = dict(METODOS_EGRESO)
    metodos_pares = [(v, _labels_metodo.get(v, v)) for v in METODOS_EGRESO_FORM]
    # LC #163: desglose de IVA para el hero (informativo — la tasa efectiva del
    # proyecto sobre la base del gasto).
    tasa = Decimal(str(getattr(proyecto, "iva_tasa_efectiva", 0) or 0))
    base = Decimal(str(info["monto"] or 0))
    iva = (base * tasa).quantize(Decimal("0.01"))
    # LC #16: «¿Quién solicitó?» se pre-puebla con el Líder del proyecto.
    lider = (proyecto.asignaciones.filter(rol_en_proyecto="lider")
             .select_related("usuario").first())
    centros = list(CentroDeCosto.por_uso())
    return {
        "proyecto": proyecto, "info": info, "accion_url": accion_url,
        "centros": centros,
        # Siempre una marcada: el centro de insumos o, si lo desactivaron, el más usado.
        "centro_default": next((c for c in centros if c.slug == gastos.CENTRO_SLUG),
                               centros[0] if centros else None),
        "metodos": metodos_pares, "estados_pago": ESTADOS_PAGO_UI,
        "metodo_default": METODO_PAGO_DEFAULT,
        "metodos_personales": list(METODOS_REEMBOLSO),
        "hoy": _date.today().isoformat(),
        "usuarios": Usuario.objects.filter(is_active=True).order_by("nombre_completo"),
        "proveedores": Proveedor.objects.filter(activo=True).order_by("razon_social"),
        "iva_monto": iva, "iva_label": f"{float(tasa * 100):g}%",
        "tasa_iva": tasa,
        # Oscar 2026-10-14: «¿Cuánto pagas ahora?» (modal de proveedor).
        "modos_pago": [("total", "Todo"), ("anticipo", "Anticipo 50%"), ("otro", "Otro monto")],
        "total_con_iva": (base + iva).quantize(Decimal("0.01")),
        "solicitado_por_default": lider.usuario_id if lider else None,
        "error": error,
    }


def _datos_pago_post(request):
    """Lee del POST del modal los datos comunes del pago, ya normalizados."""
    import contextlib as _contextlib
    from datetime import date as _date

    from apps.el_catalogo.models import Proveedor
    from apps.tesoreria.models import CentroDeCosto
    from apps.tesoreria.models.egreso import METODOS_REEMBOLSO

    from cuentas.models.usuario import Usuario

    metodo = request.POST.get("metodo") or METODO_PAGO_DEFAULT
    estado_pago = request.POST.get("estado_pago") or "pagado"
    if estado_pago not in ("pagado", "por_reembolsar"):
        estado_pago = "pagado"
    # LC #16: método personal ⇒ el gasto queda «Por reembolsar» (defensa
    # server-side; el front también lo muta).
    if metodo in set(METODOS_REEMBOLSO):
        estado_pago = "por_reembolsar"
    fecha = _date.today()
    raw_fecha = (request.POST.get("fecha") or "").strip()
    if raw_fecha:
        with _contextlib.suppress(ValueError):
            fecha = _date.fromisoformat(raw_fecha)
    return {
        "centro": CentroDeCosto.objects.filter(pk=request.POST.get("centro_de_costo") or 0).first(),
        "pagado_por": Usuario.objects.filter(pk=request.POST.get("pagado_por") or 0).first(),
        "solicitado_por": Usuario.objects.filter(pk=request.POST.get("solicitado_por") or 0).first(),
        "proveedor": Proveedor.objects.filter(
            pk=request.POST.get("proveedor") or 0, activo=True).first(),
        "metodo": metodo, "estado_pago": estado_pago, "fecha": fecha,
    }


def _info_grupo(grupo) -> dict:
    """`info` del modal «Registrar pago» de un proveedor: el hero y la lista de
    conceptos (cada uno con su casilla y, si ya tiene abonos, lo que falta)."""
    n = len(grupo["unidades"])
    conceptos = []
    for u in grupo["unidades"]:
        eg = u.get("egreso")
        conceptos.append({
            "clave": f"{u['clase']}:{u['pk']}", "label": u["label"],
            "monto": u["monto"], "monto_total": u["monto_total"],
            "pagado_parcial": u["pagado_parcial"],
            # Ya es cuenta por pagar («Pendiente»): se liquida completa, no se parte.
            "indivisible": bool(eg is not None and not eg.anulado and eg.estado_pago == "pendiente"),
        })
    return {
        "monto": grupo["monto"],
        "label": f"{n} concepto{'s' if n != 1 else ''}",
        "proveedor": grupo["proveedor"],
        "conceptos": conceptos,
    }


@login_required
def registrar_pago_proveedor_modal(request, pk, clave):
    """GET/POST modal «Registrar pago» de TODO lo pendiente de un proveedor.

    LC 2026-07-26 (Oscar): «se le paga una vez a cada uno, no por cada producto o
    proceso separado». Mismo formulario que el modal de una unidad; el hero
    muestra el total del proveedor y el detalle de los conceptos incluidos.

    Oscar 2026-10-14: además se puede pagar sólo una PARTE — casilla por concepto
    (varios pedidos en una tienda) y «¿cuánto pagas ahora?»: todo, anticipo 50% u
    otro monto (`modo` = total | anticipo | otro). Lo que no se paga sigue como pago
    pendiente. Reglas en `gastos.registrar_pago_grupo`.
    """
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not _puede_registrar_gastos(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso para registrar gastos del proyecto.")
    from . import gastos

    grupo = gastos.grupo_pago_de(proyecto, clave)
    if grupo is None:
        return HttpResponseForbidden("Ya no hay pagos pendientes de ese proveedor.")
    info = _info_grupo(grupo)
    accion_url = reverse("proyectos-registrar-pago-proveedor", args=[proyecto.pk, clave])

    def _ctx(error=None, estado=None):
        ctx = _ctx_modal_pago(proyecto, info=info, accion_url=accion_url, error=error)
        ctx.update({"permite_parcial": True, "pendiente_visto": grupo["monto"],
                    "estado_form": estado})
        return ctx

    if request.method == "POST":
        datos = _datos_pago_post(request)
        # Estado del formulario para repintarlo si hay un error (no perder lo elegido).
        claves = request.POST.getlist("unidades")
        modo = request.POST.get("modo") or "total"
        estado = {"unidades": set(claves) if claves else None, "modo": modo,
                  "monto_otro": request.POST.get("monto_otro", ""),
                  "incluye_iva": request.POST.get("incluye_iva") == "1"}

        def _error(msg):
            return render(request, "proyectos/_modal_registrar_gasto.html",
                          _ctx(error=msg, estado=estado), status=200)

        # Proveedor OBLIGATORIO (LC 2026-07). El grupo «Sin proveedor asignado»
        # se resuelve aquí: el usuario elige a quién se le paga.
        if datos["proveedor"] is None:
            return _error("Elige un proveedor: todo egreso debe ir ligado a uno.")

        tasa = Decimal(str(getattr(proyecto, "iva_tasa_efectiva", 0) or 0))
        factor = (Decimal("1") + tasa) if estado["incluye_iva"] else Decimal("1")
        kw = {}
        if modo == "anticipo":
            kw.update(fraccion=Decimal("0.5"), etiqueta="Anticipo 50%")
        elif modo == "otro":
            try:
                capturado = Decimal(str(estado["monto_otro"]).replace(",", "").strip())
            except Exception:  # noqa: BLE001
                return _error("Escribe el monto que vas a pagar ahora.")
            if capturado <= 0:
                return _error("El monto a pagar debe ser mayor a cero.")
            # Lo capturado está en la base del héroe (con IVA si la casilla está
            # marcada); el egreso guarda la base sin IVA.
            kw.update(monto=(capturado / factor).quantize(Decimal("0.01")),
                      etiqueta="Pago parcial")
        elif modo != "total":
            return _error("Elige cuánto vas a pagar ahora.")
        visto = request.POST.get("pendiente_visto")
        try:
            res = gastos.registrar_pago_grupo(
                proyecto, clave, actor=request.user, centro=datos["centro"],
                metodo=datos["metodo"], estado_pago=datos["estado_pago"],
                pagado_por=datos["pagado_por"], solicitado_por=datos["solicitado_por"],
                proveedor=datos["proveedor"], fecha=datos["fecha"],
                unidades=claves or None,
                pendiente_visto=Decimal(visto) if visto else None, **kw,
            )
        except (ValueError, ArithmeticError) as e:
            return _error(str(e))
        codigos = ([res["creado"].codigo] if res["creado"] else []) + [
            e.codigo for e in res["liquidados"]]
        if not codigos:
            return _error("No se pudo registrar (revisa el centro de costo).")
        if res["parcial"]:
            queda = (res["restante"] * (Decimal("1") + tasa)).quantize(Decimal("0.01"))
            messages.success(
                request,
                f"Pago parcial a {datos['proveedor'].razon_social} registrado en "
                f"{', '.join(codigos)}. Queda pendiente ${queda:,.2f} (con IVA).")
        else:
            messages.success(
                request,
                f"Pago de {datos['proveedor'].razon_social} registrado "
                f"({res['unidades']} concepto(s)) en {', '.join(codigos)}.")
        destino = _destino_registro(request, proyecto)
        if request.headers.get("HX-Request") == "true":
            return HttpResponse(status=204, headers={"HX-Redirect": destino})
        return redirect(destino)

    return render(request, "proyectos/_modal_registrar_gasto.html", _ctx())


@login_required
def registrar_gasto_modal(request, pk, clase, obj_pk):
    """GET/POST modal «Registrar pago» de un gasto del proyecto (LC 2026-07).

    Pide FECHA, proveedor (OBLIGATORIO), método y estado (Pagado por default,
    solo Pagado/Por reembolsar — un egreso solo se registra al realizarse).
    Si el gasto ya tiene un egreso «Pendiente» (cuenta por pagar auto-generada)
    lo LIQUIDA; si no tiene egreso, lo crea ya pagado."""
    from datetime import date as _date

    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not _puede_registrar_gastos(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso para registrar gastos del proyecto.")
    if clase not in ("producto", "proceso"):
        return HttpResponseForbidden("Tipo de gasto inválido.")

    from apps.el_catalogo.models import Proveedor
    from apps.tesoreria.models import CentroDeCosto
    from apps.tesoreria.models.egreso import METODOS_REEMBOLSO

    from cuentas.models.usuario import Usuario

    from . import gastos
    info = gastos.datos_para_modal(proyecto, clase, obj_pk)
    if info is None:
        return HttpResponseForbidden("Gasto no encontrado.")

    METODO_DEFAULT = METODO_PAGO_DEFAULT
    METODOS_PERSONALES = set(METODOS_REEMBOLSO)

    def _ctx(error=None):
        ctx = _ctx_modal_pago(
            proyecto, info=info, error=error,
            accion_url=reverse("proyectos-registrar-gasto-modal",
                               args=[proyecto.pk, clase, obj_pk]))
        ctx.update({"clase": clase, "obj_pk": obj_pk})
        return ctx

    if request.method == "POST":
        centro = CentroDeCosto.objects.filter(pk=request.POST.get("centro_de_costo") or 0).first()
        pagado = Usuario.objects.filter(pk=request.POST.get("pagado_por") or 0).first()
        proveedor = Proveedor.objects.filter(
            pk=request.POST.get("proveedor") or 0, activo=True).first()
        metodo = request.POST.get("metodo") or METODO_DEFAULT
        estado_pago = request.POST.get("estado_pago") or "pagado"
        if estado_pago not in ("pagado", "por_reembolsar"):
            estado_pago = "pagado"
        # LC #16: método personal ⇒ el gasto queda «Por reembolsar» (defensa
        # server-side; el front también lo muta).
        if metodo in METODOS_PERSONALES:
            estado_pago = "por_reembolsar"
        solicitado = Usuario.objects.filter(pk=request.POST.get("solicitado_por") or 0).first()
        # Fecha del pago (nuevo campo).
        fecha = _date.today()
        raw_fecha = (request.POST.get("fecha") or "").strip()
        if raw_fecha:
            with contextlib.suppress(ValueError):
                fecha = _date.fromisoformat(raw_fecha)
        # Proveedor OBLIGATORIO (LC 2026-07).
        if proveedor is None:
            return render(request, "proyectos/_modal_registrar_gasto.html",
                          _ctx(error="Elige un proveedor: todo egreso debe ir ligado a uno."),
                          status=200)

        egreso_pend = info.get("egreso") if info.get("pendiente") else None
        if egreso_pend is not None:
            # Liquidar la cuenta por pagar auto-generada.
            campos_pend = []
            if proveedor is not None and egreso_pend.proveedor_id != proveedor.pk:
                egreso_pend.proveedor = proveedor
                egreso_pend.proveedor_nombre = (proveedor.razon_social or "")[:200]
                campos_pend += ["proveedor", "proveedor_nombre"]
            if solicitado is not None and egreso_pend.solicitado_por_id != solicitado.pk:
                egreso_pend.solicitado_por = solicitado
                campos_pend.append("solicitado_por")
            if campos_pend:
                egreso_pend.save(update_fields=campos_pend + ["actualizado_en"])
            from apps.tesoreria.services import liquidar_egreso_pendiente
            banco_o_caja = "caja" if metodo == "efectivo" else "banco"
            liquidar_egreso_pendiente(
                egreso_pend, estado_destino=estado_pago, metodo=metodo,
                banco_o_caja=banco_o_caja, fecha=fecha, pagado_por=pagado,
                actor=request.user,
            )
            messages.success(request, f"Pago registrado en el egreso {egreso_pend.codigo}.")
        else:
            eg = gastos.registrar_egreso(
                proyecto, clase, obj_pk, actor=request.user,
                centro=centro, metodo=metodo, estado_pago=estado_pago,
                pagado_por=pagado, proveedor=proveedor, fecha=fecha,
                solicitado_por=solicitado,
            )
            if eg is None:
                return render(request, "proyectos/_modal_registrar_gasto.html",
                              _ctx(error="No se pudo registrar (revisa el centro de costo)."),
                              status=200)
            messages.success(request, f"Pago registrado como egreso {eg.codigo}.")

        destino = _destino_registro(request, proyecto)
        if request.headers.get("HX-Request") == "true":
            return HttpResponse(status=204, headers={"HX-Redirect": destino})
        return redirect(destino)

    return render(request, "proyectos/_modal_registrar_gasto.html", _ctx())


@login_required
@require_POST
def registrar_gasto(request, pk, clase, obj_pk):
    """Registra UNA unidad de gasto del proyecto como egreso de Tesorería
    (atajo POST directo, sin modal — usado por fallback/no-HTMX)."""
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not _puede_registrar_gastos(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso para registrar gastos del proyecto.")
    from . import gastos
    if clase not in ("producto", "proceso"):
        messages.error(request, "Tipo de gasto inválido.")
        return redirect("proyectos-detalle", pk=proyecto.pk)
    eg = gastos.registrar_egreso(proyecto, clase, obj_pk, actor=request.user)
    if eg is None:
        messages.error(
            request,
            "No se pudo registrar el gasto. Verifica que exista el centro de costo "
            "«insumos-de-proyecto» y que el monto sea mayor a cero.",
        )
    else:
        messages.success(request, f"Gasto registrado como egreso {eg.codigo}.")
    return redirect(_destino_registro(request, proyecto))


@login_required
@require_POST
def registrar_gastos_todos(request, pk):
    """Registra TODOS los gastos pendientes del proyecto de una vez."""
    proyecto = get_object_or_404(Proyecto, pk=pk)
    if not _puede_registrar_gastos(request.user, proyecto):
        return HttpResponseForbidden("Sin permiso para registrar gastos del proyecto.")
    from . import gastos
    creados = gastos.registrar_pendientes(proyecto, actor=request.user)
    if creados:
        messages.success(request, f"{len(creados)} gasto(s) registrado(s) en Tesorería.")
    else:
        messages.info(request, "No había gastos pendientes (o falta el centro de costo).")
    return redirect(_destino_registro(request, proyecto))
