"""Views de Cotizaciones."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import (
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseForbidden,
    HttpResponseNotAllowed,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from ajustes.models.tasa import TasaImpositiva
from lib import edicion
from lib.busqueda import q_texto
from lib.permisos import (
    puede_anular_cotizaciones,
    puede_aprobar_cotizaciones,
    puede_crear_cotizaciones,
    puede_editar_cotizaciones,
    puede_eliminar_cotizaciones,
    puede_enviar_cotizaciones,
    puede_rechazar_cotizaciones,
    puede_ver_cotizaciones,
)

from . import services
from .forms import (
    AnularForm,
    AprobarForm,
    CotizacionForm,
    EnviarForm,
    ItemFormSet,
    RechazarForm,
)
from .models import Cotizacion, CotizacionImpuesto

ORDEN_PERMITIDO = {"codigo", "titulo", "estado", "fecha_emision", "creado_en", "version", "proyecto"}

# LC 2026-07-25: ordenar por «Proyecto» = alfabético por nombre y, dentro de
# cada proyecto, la versión más reciente hasta arriba.
ORDEN_CAMPO: dict[str, list[str]] = {
    "proyecto": ["proyecto__nombre", "-version"],
    "-proyecto": ["-proyecto__nombre", "-version"],
}

# Colores de las pastillas de filtro por estado. Los estados del ciclo
# configurable (generada/enviada/aprobada/pagada) traen el suyo desde Gerencia;
# estos son los de los estados legacy que no viven en esa tabla.
COLOR_ESTADO_LEGACY = {
    "borrador": "#98a2b3",
    "rechazada": "#f04438",
    "anulada": "#667085",
}


def _gate_ver(request):
    if not puede_ver_cotizaciones(request.user):
        return HttpResponseForbidden("Sin acceso a Cotizaciones.")
    return None


def _es_htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


@login_required
def lista(request):
    if (r := _gate_ver(request)) is not None:
        return r

    q = (request.GET.get("q") or "").strip()
    estado_filtro = (request.GET.get("estado") or "").strip()
    # LC #160: tarjetas o tabla; filtro por cliente. Desde 2026-07-25 la vista
    # por default es TABLA (decisión Oscar).
    vista = (request.GET.get("vista") or "tabla").strip()
    if vista not in ("cards", "tabla"):
        vista = "tabla"
    cliente_filtro = (request.GET.get("cliente") or "").strip()
    qs = Cotizacion.objects.select_related("cliente", "proyecto").exclude(estado="anulada")
    if estado_filtro in {"borrador", "generada", "enviada", "aprobada", "pagada", "rechazada", "anulada"}:
        if estado_filtro == "anulada":
            qs = Cotizacion.objects.select_related("cliente", "proyecto").filter(estado="anulada")
        else:
            qs = qs.filter(estado=estado_filtro)
    if cliente_filtro.isdigit():
        qs = qs.filter(cliente_id=cliente_filtro)
    if q:
        qs = qs.filter(q_texto(q, "codigo", "titulo", "cliente__razon_social"))

    orden = (request.GET.get("orden") or "-creado_en").strip()
    base = orden.lstrip("-")
    if base not in ORDEN_PERMITIDO:
        orden = "-creado_en"
    # Prefetch para totales sin N+1 (tarjetas + tabla llaman calcular_totales).
    campos = ORDEN_CAMPO.get(orden, [orden])
    qs = qs.order_by(*campos, "-pk").prefetch_related("items", "impuestos__tasa")

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    qs_filtros = []
    if q:
        qs_filtros.append(f"q={q}")
    if estado_filtro:
        qs_filtros.append(f"estado={estado_filtro}")
    if cliente_filtro.isdigit():
        qs_filtros.append(f"cliente={cliente_filtro}")
    if vista != "tabla":
        qs_filtros.append(f"vista={vista}")
    querystring_base = "&".join(qs_filtros)
    qs_paginacion = qs_filtros + ([f"orden={orden}"] if orden != "-creado_en" else [])

    # LC #160: clientes con cotizaciones vigentes → pastillas de filtro (recientes).
    # 2026-07-25: caben en UNA sola línea, así que se acotan a las más recientes.
    from apps.la_cartera.models import Cliente
    clientes_pills = list(
        Cliente.objects.filter(
            pk__in=Cotizacion.objects.exclude(estado="anulada").values("cliente_id")
        ).order_by("razon_social")[:12]
    )
    # Fase 3 §1.4: buscador sobre TODO el padrón (combobox). El padrón está
    # acotado (Clientes sin paginación, Fase 1), así que cargarlos todos es OK.
    _cli_mgr = getattr(Cliente, "activos", None) or Cliente.objects
    clientes_todos = list(_cli_mgr.order_by("razon_social"))

    ctx = {
        "page_obj": page_obj,
        "cotizaciones": page_obj.object_list,
        "q": q,
        "estado_filtro": estado_filtro,
        "cliente_filtro": cliente_filtro if cliente_filtro.isdigit() else "",
        "vista": vista,
        "clientes_pills": clientes_pills,
        "clientes_todos": clientes_todos,
        "orden_actual": orden,
        "querystring_base": querystring_base,
        "querystring_paginacion": "&".join(qs_paginacion),
        # Render LC 2026-06-30 + ajuste 2026-07-25: la versión ya no es columna
        # propia (va pegada al nombre del proyecto) y al final hay una columna
        # angosta con el botón ✕ (anular / eliminar si ya está anulada).
        # Orden: fecha · cliente · proyecto vN · subtotal (sin IVA) · estado · ✕.
        "cabeceras_cotizaciones": [
            {"label": "Fecha", "sort_key": "fecha_emision", "clase_th": "w-24"},
            {"label": "Cliente", "clase_th": "w-40"},
            {"label": "Proyecto", "sort_key": "proyecto", "clase_th": "w-auto"},
            {"label": "Subtotal", "align": "right", "clase_th": "w-28"},
            {"label": "Estado", "sort_key": "estado", "clase_th": "w-44"},
            {"label": "", "align": "right", "clase_th": "w-10"},
        ],
        "kpis": services.kpis_landing(),
        "pills_estados": _pills_estados(),
        "estados_cot": _estados_cot_ciclo(),
        "puede_crear": puede_crear_cotizaciones(request.user),
        "puede_anular": puede_anular_cotizaciones(request.user),
        "puede_eliminar": puede_eliminar_cotizaciones(request.user),
    }
    # HTMX (pills/toggle) → devuelve solo el panel; navegación directa → página.
    if _es_htmx(request):
        return render(request, "cotizaciones/_panel.html", ctx)
    return render(request, "cotizaciones/lista.html", ctx)


def _estados_cot_ciclo():
    """Ciclo configurable de cotización (para el dropdown inline de estado)."""
    from apps.cotizaciones.models import estados_cot_activos
    return estados_cot_activos()


def _pills_estados() -> list[dict]:
    """Pastillas de filtro por estado, cada una con SU color (Oscar 2026-07-25).

    El color sale del catálogo configurable de Gerencia y, para los estados
    legacy que no viven ahí (borrador/rechazada/anulada), de `COLOR_ESTADO_LEGACY`.
    «Vigentes» (todos) no tiene color: es el filtro neutro.

    Oscar 2026-07-25: un estado que el super_admin **oculta** en Gerencia
    desaparece también de estas pastillas — si ya nadie usa «Enviada», no tiene
    caso ofrecer el filtro. Los estados legacy (borrador/rechazada/anulada) no
    viven en el catálogo, así que siempre se muestran.
    """
    from apps.cotizaciones.models import mapa_estados_cot
    mapa = mapa_estados_cot()

    def color(slug: str) -> str:
        return (mapa.get(slug) or {}).get("color") or COLOR_ESTADO_LEGACY.get(slug, "#667085")

    def visible(slug: str) -> bool:
        entrada = mapa.get(slug)
        return True if entrada is None else bool(entrada.get("activo"))

    etiquetas = [
        ("borrador", "Borradores"),
        ("generada", "Generadas"),
        ("enviada", "Enviadas"),
        ("aprobada", "Aprobadas"),
        ("pagada", "Pagadas"),
        ("rechazada", "Rechazadas"),
        ("anulada", "Anuladas"),
    ]
    pills = [{"slug": "", "label": "Vigentes", "color": ""}]
    pills += [
        {"slug": s, "label": (mapa.get(s) or {}).get("label") or lbl, "color": color(s)}
        for s, lbl in etiquetas
        if visible(s)
    ]
    return pills


def _ctx_form(form, formset, *, modo: str, cot: Cotizacion | None = None,
              tasas_qs=None, tasas_seleccionadas=None):
    # #12: la unidad se consolidó a 'pz' (sin selector por línea).
    from apps.el_catalogo.models import CategoriaServicio, Proveedor
    categorias = CategoriaServicio.objects.filter(activa=True).order_by("orden", "nombre")
    titulo_pagina = "Nueva cotización" if modo == "nuevo" else f"Editar {cot.codigo if cot else ''}".strip()
    return {
        "form": form,
        "formset": formset,
        "modo": modo,
        "cot": cot,
        "titulo_pagina": titulo_pagina,
        "tasas": tasas_qs if tasas_qs is not None else TasaImpositiva.objects.filter(activa=True),
        "tasas_seleccionadas": set(tasas_seleccionadas or []),
        "categorias_disponibles": categorias,
        # LC 2026-08-22 (nota 2): el alta rápida de producto ya pide proveedor.
        "proveedores_activos": list(
            Proveedor.objects.filter(activo=True).order_by("razon_social")
        ),
    }


def _autocompletar_lineas_desde_catalogo(formset):
    """S-LC-Feedback-V4: si una línea tiene servicio pero descripción vacía,
    la rellenamos desde el nombre del servicio (+ variación). Si el precio
    unitario es 0 y la variación trae costo, lo usamos como precio sugerido.
    """
    from decimal import Decimal
    for form in formset.forms:
        if form.cleaned_data.get("DELETE"):
            continue
        servicio = form.cleaned_data.get("servicio")
        variacion = form.cleaned_data.get("variacion")
        if servicio and not (form.cleaned_data.get("concepto") or "").strip():
            # Fase 3 §1.4 (higiene): "Producto · Variación", pero sin duplicar el
            # nombre si la variación ya lo repite (evita "Playera · Playera Roja"
            # cíclico).
            nombre = servicio.nombre
            vnom = (variacion.nombre if variacion else "") or ""
            if vnom and vnom.lower() not in nombre.lower():
                nombre = f"{nombre} · {vnom}"
            # LC 2026-07: el nombre va al `concepto`; `descripcion` queda para
            # las especificaciones que lee el cliente.
            form.instance.concepto = nombre[:150]
        precio = form.cleaned_data.get("precio_unitario") or Decimal("0")
        if precio == 0 and variacion is not None:
            costo = getattr(variacion, "costo", None)
            if costo:
                form.instance.precio_unitario = costo


def _persistir_impuestos(cot: Cotizacion, ids_seleccionadas: list[int]):
    deseadas = set(ids_seleccionadas)
    actuales = set(cot.impuestos.values_list("tasa_id", flat=True))
    a_agregar = deseadas - actuales
    a_borrar = actuales - deseadas
    if a_borrar:
        cot.impuestos.filter(tasa_id__in=a_borrar).delete()
    for tid in a_agregar:
        CotizacionImpuesto.objects.create(cotizacion=cot, tasa_id=tid)


def _ids_tasas(request) -> list[int]:
    import contextlib
    raw = request.POST.getlist("tasas")
    out = []
    for v in raw:
        with contextlib.suppress(TypeError, ValueError):
            out.append(int(v))
    return out


@login_required
def nuevo(request):
    if (r := _gate_ver(request)) is not None:
        return r
    if not puede_crear_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para crear cotizaciones.")

    tasas_qs = TasaImpositiva.objects.filter(activa=True)
    default_ids = list(tasas_qs.filter(aplicable_default=True).values_list("id", flat=True))

    if request.method == "POST":
        form = CotizacionForm(request.POST)
        formset = ItemFormSet(request.POST, instance=Cotizacion())
        ids = _ids_tasas(request)
        if form.is_valid() and formset.is_valid():
            cot = form.save(commit=False)
            cot.creado_por = request.user
            cot.save()
            formset.instance = cot
            _autocompletar_lineas_desde_catalogo(formset)
            formset.save()
            _persistir_impuestos(cot, ids)
            services.emitir_creada(cot, request.user)
            messages.success(request, f"Cotización {cot.codigo} creada.")
            return redirect("cotizaciones:detalle", pk=cot.pk)
        ctx = _ctx_form(form, formset, modo="nuevo", tasas_qs=tasas_qs,
                        tasas_seleccionadas=ids)
        return render(request, "cotizaciones/form.html", ctx)

    form = CotizacionForm()
    formset = ItemFormSet(instance=Cotizacion())
    ctx = _ctx_form(form, formset, modo="nuevo", tasas_qs=tasas_qs,
                    tasas_seleccionadas=default_ids)
    return render(request, "cotizaciones/form.html", ctx)


def _edicion_cotizacion(cot, form, formset, ids_actuales, request=None):
    """Lo que vigila El Testigo en una cotización: sus datos, sus líneas y las
    tasas marcadas (S-Pendientes-Sep28 · Deploy 3). Las tasas se guardan por
    fuera del form, así que van como «extra»."""
    posteado = edicion.SIN_DATO
    if request is not None and request.method == "POST":
        posteado = edicion.lista_canonica(sorted(set(_ids_tasas(request))))
    extras = {"tasas": edicion.Extra(
        etiqueta="Impuestos",
        actual=edicion.lista_canonica(sorted(set(ids_actuales))),
        posteado=posteado,
        legible=lambda: ", ".join(
            str(t) for t in TasaImpositiva.objects.filter(pk__in=_ids_tasas(request))) or "(ninguno)",
    )}
    grupo = edicion.Grupo(
        formset,
        etiqueta_linea=lambda it: f"la línea «{(getattr(it, 'concepto_visible', '') or it.descripcion or 'sin nombre')[:40]}»",
    )
    return edicion.Edicion(cot, form, grupos={"items": grupo}, extras=extras)


@login_required
def editar(request, pk):
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    if not puede_editar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para editar cotizaciones.")
    if not cot.es_editable:
        messages.error(request, "Solo se pueden editar cotizaciones en borrador.")
        return redirect("cotizaciones:detalle", pk=cot.pk)

    tasas_qs = TasaImpositiva.objects.filter(activa=True)
    ids_actuales = list(cot.impuestos.values_list("tasa_id", flat=True))

    if request.method == "POST":
        form = CotizacionForm(request.POST, instance=cot)
        formset = ItemFormSet(request.POST, instance=cot)
        ids = _ids_tasas(request)
        # El Testigo: antes de validar (§14 Bug D).
        ed_cot = _edicion_cotizacion(cot, form, formset, ids_actuales, request)
        choque = ed_cot.revisar(request)
        if choque is None and form.is_valid() and formset.is_valid():
            form.save()
            _autocompletar_lineas_desde_catalogo(formset)
            formset.save()
            _persistir_impuestos(cot, ids)
            edicion.firmar(cot, request.user, edicion.ventana_posteada(request))
            services.emitir_actualizada(cot, request.user)
            messages.success(request, f"Cotización {cot.codigo} actualizada.")
            return redirect("cotizaciones:detalle", pk=cot.pk)
        ctx = _ctx_form(form, formset, modo="editar", cot=cot, tasas_qs=tasas_qs,
                        tasas_seleccionadas=ids)
        ctx["edicion"] = edicion.contexto(
            request, testigo=choque.testigo if choque else ed_cot.testigo_para(request),
            choque=choque)
        return render(request, "cotizaciones/form.html", ctx, status=409 if choque else 200)

    form = CotizacionForm(instance=cot)
    formset = ItemFormSet(instance=cot)
    ctx = _ctx_form(form, formset, modo="editar", cot=cot, tasas_qs=tasas_qs,
                    tasas_seleccionadas=ids_actuales)
    ctx["edicion"] = edicion.contexto(
        request, testigo=_edicion_cotizacion(cot, form, formset, ids_actuales).testigo())
    return render(request, "cotizaciones/form.html", ctx)


@login_required
def detalle(request, pk):
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(
        Cotizacion.objects.select_related("cliente", "proyecto", "creado_por"),
        pk=pk,
    )
    totales = cot.calcular_totales()
    items = list(cot.items.select_related("servicio").all())

    info_cliente = [
        {"label": "Razón social", "value": cot.cliente.razon_social},
        {"label": "RFC", "value": getattr(cot.cliente, "rfc", "") or "—", "mono": True},
        {"label": "Contacto", "value": getattr(cot.cliente, "email_contacto", "") or "—"},
        {"label": "Proyecto", "value": cot.proyecto.codigo if cot.proyecto else "—"},
    ]
    info_fechas = [
        {"label": "Emisión", "value": cot.fecha_emision.strftime("%Y-%m-%d")},
        {"label": "Validez", "value": cot.fecha_validez.strftime("%Y-%m-%d")},
        {"label": "Enviada", "value": cot.enviada_en.strftime("%Y-%m-%d %H:%M") if cot.enviada_en else "—"},
        {"label": "A", "value": cot.enviada_a_email or "—"},
    ]
    info_aprobacion = [
        {"label": "Aprobada por", "value": cot.aprobada_por_nombre or "—"},
        {"label": "Email", "value": cot.aprobada_por_email or "—"},
        {"label": "Referencia", "value": cot.referencia_aprobacion or "—"},
        {"label": "Fecha", "value": cot.aprobada_en.strftime("%Y-%m-%d %H:%M") if cot.aprobada_en else "—"},
    ]
    info_captura = [
        {"label": "Capturada por", "value": cot.creado_por.nombre_completo if cot.creado_por else "—"},
        {"label": "Creada", "value": cot.creado_en.strftime("%Y-%m-%d %H:%M")},
        {"label": "Actualizada", "value": cot.actualizado_en.strftime("%Y-%m-%d %H:%M")},
    ]
    info_anticipo: list = []
    if (cot.anticipo_porcentaje or 0) > 0 or (cot.anticipo_monto_override or 0) > 0:
        from cuentas.templatetags.forms_helpers import dinero
        info_anticipo = [
            {"label": "Porcentaje", "value": f"{cot.anticipo_porcentaje}%"},
            {"label": "Monto", "value": dinero(cot.anticipo_monto)},
        ]
        if cot.anticipo_monto_override:
            info_anticipo.append({
                "label": "Override",
                "value": dinero(cot.anticipo_monto_override),
            })
        if cot.anticipo_facturado_en:
            info_anticipo.append({
                "label": "Facturado",
                "value_html": format_html(
                    '<span class="text-success-700 dark:text-success-400 font-medium">{}</span>',
                    cot.anticipo_facturado_en.strftime("%Y-%m-%d %H:%M"),
                ),
            })
        elif cot.estado == "aprobada":
            info_anticipo.append({
                "label": "Estado",
                "value_html": format_html(
                    '<span class="text-warning-700 dark:text-warning-400 font-medium">Pendiente de facturar</span>',
                ),
            })

    puede_editar = puede_editar_cotizaciones(request.user) and cot.es_editable
    # LC 2026-07: el TEXTO del documento se corrige mientras la cotización esté
    # viva (redactar no mueve dinero); cerrada queda en solo lectura.
    puede_editar_texto = puede_editar_cotizaciones(request.user) and cot.permite_editar_texto
    puede_enviar = puede_enviar_cotizaciones(request.user) and cot.estado == "borrador"
    puede_aprobar = puede_aprobar_cotizaciones(request.user) and cot.estado == "enviada"
    puede_rechazar = puede_rechazar_cotizaciones(request.user) and cot.estado == "enviada"
    puede_anular = puede_anular_cotizaciones(request.user) and cot.estado != "anulada"
    puede_duplicar = puede_crear_cotizaciones(request.user)

    acciones_html: list = []
    # LC 2026-07: "Ver" abre el documento inline al instante (HTML, sin round-trip
    # a Drive → adiós pantalla azul). "Descargar PDF" genera el PDF real en Drive.
    acciones_html.append(format_html(
        '<a href="{}" target="_blank" rel="noopener" class="btn-secundario" '
        'title="Abre el documento al instante en una pestaña nueva.">👁 Ver</a>',
        reverse("cotizaciones:ver", args=[cot.pk]),
    ))
    # #144: los dos los atiende `_descarga_pdf.html` en esta misma página (la
    # pantalla no se congela mientras se arma). Sin JS, el enlace baja como siempre.
    acciones_html.append(format_html(
        '<button type="button" data-pdf-cot="ver" class="btn-secundario" '
        'title="{}">📄 Ver PDF</button>',
        "Arma el PDF y lo muestra aquí mismo, sin bajarlo.",
    ))
    acciones_html.append(format_html(
        '<a href="{}" data-pdf-cot="bajar" class="btn-secundario" '
        'title="Genera y descarga el PDF con el formato de Learning Center.">⬇ Descargar PDF</a>',
        reverse("cotizaciones:pdf", args=[cot.pk]),
    ))
    if puede_editar:
        acciones_html.append(format_html(
            '<a href="{}" class="btn-secundario">Editar</a>',
            reverse("cotizaciones:editar", args=[cot.pk]),
        ))
    if puede_enviar:
        acciones_html.append(format_html(
            '<button type="button" hx-get="{}" hx-target="#modal-slot" hx-swap="innerHTML" class="btn-primario">Enviar por correo</button>',
            reverse("cotizaciones:enviar", args=[cot.pk]),
        ))
    if puede_aprobar:
        acciones_html.append(format_html(
            '<button type="button" hx-get="{}" hx-target="#modal-slot" hx-swap="innerHTML" class="btn-primario">Aprobar</button>',
            reverse("cotizaciones:aprobar", args=[cot.pk]),
        ))
    if puede_rechazar:
        acciones_html.append(format_html(
            '<button type="button" hx-get="{}" hx-target="#modal-slot" hx-swap="innerHTML" class="btn-secundario">Rechazar</button>',
            reverse("cotizaciones:rechazar", args=[cot.pk]),
        ))
    if puede_duplicar:
        from django.middleware.csrf import get_token
        token = get_token(request)
        acciones_html.append(format_html(
            '<form method="post" action="{}" class="inline">'
            '<input type="hidden" name="csrfmiddlewaretoken" value="{}">'
            '<button type="submit" class="btn-secundario">Duplicar</button></form>',
            reverse("cotizaciones:duplicar", args=[cot.pk]),
            token,
        ))
    if puede_anular:
        acciones_html.append(format_html(
            '<button type="button" hx-get="{}" hx-target="#modal-slot" hx-swap="innerHTML" class="text-sm text-error-600 hover:underline">Anular</button>',
            reverse("cotizaciones:anular", args=[cot.pk]),
        ))
    # LC 2026-07-25: borrado permanente de anuladas/borradores (limpieza; sin
    # esto un cliente archivado con cotizaciones no se podía eliminar).
    if puede_eliminar_cotizaciones(request.user) and cot.estado in ("anulada", "borrador"):
        acciones_html.append(format_html(
            '<button type="button" hx-get="{}" hx-target="#modal-slot" hx-swap="innerHTML" '
            'class="text-sm text-error-600 hover:underline" '
            'title="Borra la cotización de forma permanente (limpieza).">Eliminar</button>',
            reverse("cotizaciones:eliminar", args=[cot.pk]),
        ))

    # Botón "Generar factura del anticipo" — sólo si aprobada y anticipo
    # configurado pero aún no facturado.
    if cot.anticipo_pendiente and puede_crear_cotizaciones(request.user):
        from django.middleware.csrf import get_token
        token = get_token(request)
        acciones_html.append(format_html(
            '<form method="post" action="{}" class="inline">'
            '<input type="hidden" name="csrfmiddlewaretoken" value="{}">'
            '<button type="submit" class="btn-primario" '
            'title="Crea una Factura en borrador por el monto del anticipo, vinculada a esta cotización.">'
            'Generar factura del anticipo</button></form>',
            reverse("cotizaciones:factura-anticipo", args=[cot.pk]),
            token,
        ))

    # La Caja: link para cobrar el anticipo en línea (o la factura del anticipo,
    # si ya se generó). Vacío si La Caja está apagada o no hay nada que cobrar.
    try:
        from apps.caja.ui import boton_accion
        if boton := boton_accion(request.user, cot):
            acciones_html.append(boton)
    except ImportError:  # La Caja no instalada
        pass
    action_bar_acciones = mark_safe("".join(str(a) for a in acciones_html))
    action_bar_meta = format_html(
        '<span class="text-gray-500">Última actualización {}</span>',
        cot.actualizado_en.strftime("%Y-%m-%d %H:%M"),
    )

    return render(request, "cotizaciones/detalle.html", {
        "cot": cot,
        "items": items,
        "totales": totales,
        "info_cliente": info_cliente,
        "info_fechas": info_fechas,
        "info_aprobacion": info_aprobacion,
        "info_anticipo": info_anticipo,
        "info_captura": info_captura,
        "action_bar_meta": action_bar_meta,
        "action_bar_acciones": action_bar_acciones,
        "puede_editar": puede_editar,
        "puede_editar_texto": puede_editar_texto,
        "puede_enviar": puede_enviar,
        "puede_aprobar": puede_aprobar,
        "puede_rechazar": puede_rechazar,
        "puede_anular": puede_anular,
        "puede_duplicar": puede_duplicar,
        # Semáforo de estatus arriba del título (LC 2026-08-23).
        "semaforo": _ctx_semaforo(cot, request.user),
        "bajar_cot": {"pk": cot.pk, "url": reverse("cotizaciones:pdf", args=[cot.pk]),
                      "nombre": f"{services.nombre_archivo(cot)}.pdf",
                      "version": cot.version_label},
        # Sep28: el recuadro «Anexos» (fichas técnicas al final del PDF).
        **{k: v for k, v in _ctx_anexos(request, cot).items() if k != "cot"},
    })


# --- Modales HTMX (patrón Wave 5) ---------------------------------------

def _modal_response(request, template: str, ctx: dict, status: int = 200):
    return render(request, template, ctx, status=status)


def _hx_redirect(url: str) -> HttpResponse:
    return HttpResponse(status=204, headers={"HX-Redirect": url})


@login_required
def enviar(request, pk):
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    if not puede_enviar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para enviar cotizaciones.")

    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = EnviarForm(request.POST)
        if form.is_valid():
            email_destino = form.cleaned_data.get("email_destino", "")
            try:
                services.marcar_enviada(cot, request.user, email_destino)
            except ValueError as e:
                messages.error(request, str(e))
                destino = reverse("cotizaciones:detalle", args=[cot.pk])
                return _hx_redirect(destino) if es_htmx else redirect(destino)
            # El Cartero entrega el correo con el PDF (best-effort — marcar
            # enviada nunca falla por el correo; solo avisamos).
            res = services.enviar_por_correo(cot, request.user, email_destino)
            if res.ok:
                messages.success(request, f"Cotización {cot.codigo} enviada por correo. {res.detalle}")
            else:
                messages.warning(request, f"Cotización {cot.codigo} marcada como enviada, pero el correo no salió: {res.error}")
            destino = reverse("cotizaciones:detalle", args=[cot.pk])
            if es_htmx:
                return _hx_redirect(destino)
            return redirect(destino)
        if es_htmx:
            return _modal_response(request, "cotizaciones/_modal_enviar.html",
                                   {"cot": cot, "form": form})
        return render(request, "cotizaciones/_modal_enviar.html",
                      {"cot": cot, "form": form})

    form = EnviarForm(initial={"email_destino": getattr(cot.cliente, "email_contacto", "")})
    return _modal_response(request, "cotizaciones/_modal_enviar.html",
                           {"cot": cot, "form": form})


@login_required
@require_POST
def enviada_manual(request, pk):
    """«Ya la mandé» — deja constancia del envío sin mandar correo.

    Muchas cotizaciones se mandan por WhatsApp o se entregan en mano. Sin esta
    constancia el sistema no puede saber desde cuándo el cliente no contesta,
    que es lo que convierte una propuesta en oportunidad perdida.
    """
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    if not puede_enviar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para enviar cotizaciones.")
    try:
        services.marcar_enviada(cot, request.user, "")
        messages.success(
            request,
            f"Anotado: {cot.codigo} salió al cliente hoy. A partir de ahora se "
            "cuenta el tiempo de respuesta.",
        )
    except ValueError as e:
        messages.error(request, str(e))
    destino = request.POST.get("volver") or reverse("cotizaciones:detalle", args=[cot.pk])
    if _es_htmx(request):
        return _hx_redirect(destino)
    return redirect(destino)


@login_required
def aprobar(request, pk):
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    if not puede_aprobar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para aprobar cotizaciones.")
    if cot.estado != "enviada":
        messages.error(request, "Solo se puede aprobar una cotización enviada.")
        return redirect("cotizaciones:detalle", pk=cot.pk)
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = AprobarForm(request.POST)
        if form.is_valid():
            services.marcar_aprobada(
                cot, request.user,
                nombre=form.cleaned_data["nombre"],
                email=form.cleaned_data.get("email", ""),
                referencia=form.cleaned_data.get("referencia", ""),
            )
            messages.success(request, f"Cotización {cot.codigo} aprobada.")
            destino = reverse("cotizaciones:detalle", args=[cot.pk])
            return _hx_redirect(destino) if es_htmx else redirect(destino)
        return _modal_response(request, "cotizaciones/_modal_aprobar.html",
                               {"cot": cot, "form": form})
    return _modal_response(request, "cotizaciones/_modal_aprobar.html",
                           {"cot": cot, "form": AprobarForm()})


@login_required
def rechazar(request, pk):
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    if not puede_rechazar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para rechazar cotizaciones.")
    if cot.estado != "enviada":
        messages.error(request, "Solo se puede rechazar una cotización enviada.")
        return redirect("cotizaciones:detalle", pk=cot.pk)
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = RechazarForm(request.POST)
        if form.is_valid():
            services.marcar_rechazada(cot, request.user, form.cleaned_data["motivo"])
            messages.success(request, f"Cotización {cot.codigo} rechazada.")
            destino = reverse("cotizaciones:detalle", args=[cot.pk])
            return _hx_redirect(destino) if es_htmx else redirect(destino)
        return _modal_response(request, "cotizaciones/_modal_rechazar.html",
                               {"cot": cot, "form": form})
    return _modal_response(request, "cotizaciones/_modal_rechazar.html",
                           {"cot": cot, "form": RechazarForm()})


@login_required
def anular(request, pk):
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    if not puede_anular_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para anular cotizaciones.")
    if cot.estado == "anulada":
        messages.error(request, "La cotización ya estaba anulada.")
        return redirect("cotizaciones:detalle", pk=cot.pk)
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        form = AnularForm(request.POST)
        if form.is_valid():
            services.marcar_anulada(cot, request.user, form.cleaned_data["motivo"])
            messages.success(request, f"Cotización {cot.codigo} anulada.")
            destino = reverse("cotizaciones:detalle", args=[cot.pk])
            return _hx_redirect(destino) if es_htmx else redirect(destino)
        return _modal_response(request, "cotizaciones/_modal_anular.html",
                               {"cot": cot, "form": form})
    return _modal_response(request, "cotizaciones/_modal_anular.html",
                           {"cot": cot, "form": AnularForm()})


@login_required
def eliminar(request, pk):
    """Borrado PERMANENTE de una cotización anulada o en borrador (LC 2026-07-25).

    Existe porque `Cotizacion.cliente` es PROTECT: sin poder borrar la cotización,
    un cliente archivado con cotizaciones —aunque estuvieran anuladas— quedaba
    imposible de eliminar y no había pantalla para soltarlas. Se limita a
    anuladas/borradores y a cotizaciones sin factura generada (esas conservan la
    trazabilidad del documento).
    """
    if (r := _gate_ver(request)) is not None:
        return r
    if not puede_eliminar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para eliminar cotizaciones.")
    cot = get_object_or_404(Cotizacion, pk=pk)
    bloqueo = ""
    if cot.estado not in ("anulada", "borrador"):
        bloqueo = (
            f"Solo se eliminan cotizaciones anuladas o en borrador. «{cot.codigo}» "
            f"está en «{cot.get_estado_display()}»: anúlala primero."
        )
    elif cot.facturas.exists():
        bloqueo = (
            f"«{cot.codigo}» tiene facturas generadas a partir de ella; se conserva "
            f"para no perder la trazabilidad del documento."
        )
    es_htmx = _es_htmx(request)
    if request.method == "POST":
        if bloqueo:
            messages.error(request, bloqueo)
            destino = reverse("cotizaciones:detalle", args=[cot.pk])
            return _hx_redirect(destino) if es_htmx else redirect(destino)
        codigo = cot.codigo
        services.emitir_eliminada(cot, request.user)  # antes del delete (payload)
        cot.delete()
        messages.success(request, f"Cotización {codigo} eliminada permanentemente.")
        destino = reverse("cotizaciones:lista")
        return _hx_redirect(destino) if es_htmx else redirect(destino)
    return _modal_response(request, "cotizaciones/_modal_eliminar.html",
                           {"cot": cot, "bloqueo": bloqueo})


@login_required
def duplicar(request, pk):
    if (r := _gate_ver(request)) is not None:
        return r
    if not puede_crear_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para crear cotizaciones.")
    if request.method != "POST":
        return HttpResponseForbidden("Método no permitido.")
    cot = get_object_or_404(Cotizacion, pk=pk)
    nueva = services.duplicar(cot, request.user)
    messages.success(request, f"Cotización duplicada como {nueva.codigo}.")
    return redirect("cotizaciones:editar", pk=nueva.pk)


@login_required
def api_proyecto_datos(request, pk):
    """Datos del proyecto para auto-llenar el form de cotización.

    GET /cotizaciones/api/proyecto/<pk>/datos/
    → {id, codigo, nombre, cliente_id, cliente_nombre}

    Gated por `puede_ver_cotizaciones` para no acoplar el form de
    Cotizaciones al permiso de Tesorería (S-LC-Feedback-V4 hotfix 2).
    """
    from apps.los_proyectos.models import Proyecto
    from django.http import JsonResponse

    if (r := _gate_ver(request)) is not None:
        return r
    proyecto = get_object_or_404(
        Proyecto.objects.select_related("cliente"), pk=pk,
    )
    return JsonResponse({
        "id": proyecto.pk,
        "codigo": proyecto.codigo,
        "nombre": proyecto.nombre,
        "cliente_id": proyecto.cliente_id,
        "cliente_nombre": proyecto.cliente.razon_social if proyecto.cliente else "",
    })


@login_required
@require_POST
def sugerir_precio(request):
    """El Chalán sugiere un rango de precio para un servicio (estación `precio`, S4).

    POST /cotizaciones/api/sugerir-precio/  {servicio_id}
    → {ok, precio_minimo, precio_maximo, justificacion, confianza, n_historico, error}

    Gated por acceso a Cotizaciones + permiso (chalan, usar)."""
    from django.http import JsonResponse

    from lib.permisos import puede_usar_chalan

    from .precio_ia import sugerir_precio as _sugerir
    if (r := _gate_ver(request)) is not None:
        return r
    if not puede_usar_chalan(request.user):
        return HttpResponseForbidden("No tienes permiso para usar El Chalán.")
    servicio_id = (request.POST.get("servicio_id") or "").strip()
    if not servicio_id:
        return JsonResponse({"ok": False, "error": "Elige un producto primero."})
    return JsonResponse(_sugerir(servicio_id=servicio_id, usuario=request.user))


@login_required
def factura_anticipo(request, pk):
    """Genera Factura por el monto del anticipo desde una cotización
    aprobada (S-Finanzas-V2 #E). POST-only."""
    if (r := _gate_ver(request)) is not None:
        return r
    if not puede_crear_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso.")
    if request.method != "POST":
        return HttpResponseForbidden("Método no permitido.")
    cot = get_object_or_404(Cotizacion, pk=pk)
    try:
        factura = services.crear_factura_anticipo(cot, request.user)
    except ValueError as e:
        messages.error(request, str(e))
        return redirect("cotizaciones:detalle", pk=cot.pk)
    messages.success(
        request,
        f"Factura del anticipo {factura.codigo} creada en borrador. "
        f"Revisa los datos y emítela cuando estés listo.",
    )
    return redirect("facturacion:editar", pk=factura.pk)


# ── Semáforo de estatus (LC 2026-08-23) ────────────────────────────────────
# El pizza-tracker existía sólo en el recuadro del proyecto; la PÁGINA de la
# cotización mostraba una pastilla estática. Ahora las dos usan el MISMO partial
# (`cotizaciones/_semaforo.html`), así que no pueden divergir. Los pasos salen
# del catálogo de Gerencia; aquí sólo se les calcula la fase.
ID_SEMAFORO = "cot-semaforo"


def _pasos_semaforo(estado: str) -> list[dict]:
    """Los pasos configurados, con `fase` done|current|future según `estado`."""
    from .models import estados_cot_activos
    activos = estados_cot_activos()
    idx = next((i for i, e in enumerate(activos) if e["slug"] == estado), None)
    salida = []
    for i, e in enumerate(activos):
        if idx is None:
            fase = "future"
        else:
            fase = "done" if i < idx else ("current" if i == idx else "future")
        salida.append({**e, "fase": fase})
    return salida


def _ctx_semaforo(cot, usuario) -> dict:
    """Contexto del semáforo en la página de la cotización.

    Se gatea con el MISMO permiso que el recuadro del proyecto
    (`cotizaciones.editar`), para que el semáforo se comporte igual en las dos
    pantallas: si lo puedes mover en una, lo puedes mover en la otra.
    """
    return {
        "cot": cot,
        "pasos": _pasos_semaforo(cot.estado),
        "editable": puede_editar_cotizaciones(usuario),
        "post_url": reverse("cotizaciones:semaforo", args=[cot.pk]),
        "target": f"#{ID_SEMAFORO}",
        "semaforo_id": ID_SEMAFORO,
    }


@login_required
def semaforo(request, pk):
    """Mueve el estatus desde el semáforo de la página de la cotización.

    Devuelve el semáforo repintado (swap `outerHTML` sobre sí mismo). El resto
    de la página —pastilla de estado, action bar— se pone al día en la siguiente
    carga: mover el estatus no cambia ni las líneas ni los totales.
    """
    if (r := _gate_ver(request)) is not None:
        return r
    if not puede_editar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para cambiar el estado.")
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    cot = get_object_or_404(Cotizacion, pk=pk)
    try:
        services.marcar_estado_proyecto(cot, (request.POST.get("estado") or "").strip(),
                                        request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
    if _es_htmx(request):
        return render(request, "cotizaciones/_semaforo.html", _ctx_semaforo(cot, request.user))
    return redirect("cotizaciones:detalle", pk=cot.pk)


@login_required
def estado_inline(request, pk):
    """Cambia el estado de UNA cotización (versión) desde la celda de la lista,
    en un clic (LC 2026-07). Setter libre por el ciclo configurable — funciona
    para cualquier versión, aunque otra versión del proyecto esté anulada."""
    if (r := _gate_ver(request)) is not None:
        return r
    from lib.permisos import puede_aprobar_cotizaciones
    puede = (
        puede_editar_cotizaciones(request.user)
        or puede_enviar_cotizaciones(request.user)
        or puede_aprobar_cotizaciones(request.user)
    )
    if not puede:
        return HttpResponseForbidden("Sin permiso para cambiar el estado.")
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    import contextlib

    from apps.cotizaciones.models import estados_cot_activos
    cot = get_object_or_404(Cotizacion, pk=pk)
    nuevo = (request.POST.get("estado") or "").strip()
    # Estado inválido → se devuelve la celda sin cambiar.
    with contextlib.suppress(ValueError):
        services.marcar_estado_proyecto(cot, nuevo, request.user)
    return render(request, "cotizaciones/_estado_celda.html",
                  {"c": cot, "estados_cot": estados_cot_activos()})


def _valor_del_post(request, campo: str) -> str:
    """Valor de un control de autoguardado, tolerante al nombre que use el HTML.

    Los controles llevan `name="valor_<campo>"` (no un `valor` genérico) porque
    varios conviven en la misma página: si algún día quedan dentro de un `<form>`,
    HTMX manda el formulario completo y dos campos llamados igual se pisarían —
    el concepto sobreescribiría las especificaciones. Se acepta `valor` como
    respaldo para llamadas simples.
    """
    clave = f"valor_{campo}"
    if clave in request.POST:
        return request.POST[clave]
    return request.POST.get("valor", "")


@login_required
def item_celda(request, pk):
    """Corrige el TEXTO de una línea desde la página de la cotización.

    El esqueleto de la descripción lo genera el sistema al crear la versión,
    pero el detalle fino (piezas por color, medidas del bordado, acabados) lo
    escribe una persona — y aquí es donde lo escribe. Autoguarda al salir del
    campo y responde 204.

    Whitelist de dos campos: `concepto` (el nombre que titula la línea) y
    `descripcion` (el bloque de especificaciones). Nada de dinero se toca desde
    aquí, por eso alcanza con `permite_editar_texto` en vez de `es_editable`.
    """
    if (r := _gate_ver(request)) is not None:
        return r
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not puede_editar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para editar cotizaciones.")
    from .models import CotizacionItem
    it = get_object_or_404(
        CotizacionItem.objects.select_related("cotizacion"), pk=pk)
    if not it.cotizacion.permite_editar_texto:
        return HttpResponseForbidden(
            "Esta cotización ya está cerrada: su texto no se modifica.")
    campo = (request.POST.get("campo") or "").strip()
    valor = _valor_del_post(request, campo)
    if campo == "concepto":
        it.concepto = (valor or "").strip()[:150]
    elif campo == "descripcion":
        # Normaliza saltos y recorta renglones — el PDF los pinta uno por línea.
        renglones = [r.rstrip() for r in (valor or "").replace("\r\n", "\n").split("\n")]
        while renglones and not renglones[0].strip():
            renglones.pop(0)
        while renglones and not renglones[-1].strip():
            renglones.pop()
        it.descripcion = "\n".join(renglones)[:4000]
    else:
        return HttpResponseBadRequest("Campo no editable.")
    it.save(update_fields=[campo])
    edicion.firmar(it.cotizacion, request.user)
    services.emitir_actualizada(it.cotizacion, request.user)
    return HttpResponse(status=204)


@login_required
def documento_opciones(request, pk):
    """Los dos interruptores del documento, desde la página de la cotización.

    - `incluir_desglose`: agrega al PDF el «Desglose de Elementos» y el cálculo
      de impuestos. Un checkbox apagado no viaja en el POST, así que la ausencia
      del valor ES el apagado.
    - `forma_pago`: cambia la última nota («Anticipo N%» / «Un sólo pago»).
    - `titulo_documento_manual`: el encabezado centrado del PDF. Vacío vuelve
      al automático («Producción de elementos para proyecto '…'»).
    - `nota` (La Imprenta): quita o vuelve a poner una nota global en ESTA
      cotización (`nota_id`; la casilla apagada no viaja: ausencia = quitarla).
    - `notas_extra`: las notas propias de esta cotización, una por renglón.

    No mueve dinero — sólo cómo se presenta —, así que basta con
    `permite_editar_texto`.
    """
    if (r := _gate_ver(request)) is not None:
        return r
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not puede_editar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para editar cotizaciones.")
    cot = get_object_or_404(Cotizacion, pk=pk)
    if not cot.permite_editar_texto:
        return HttpResponseForbidden(
            "Esta cotización ya está cerrada: su documento no se modifica.")
    campo = (request.POST.get("campo") or "").strip()
    valor = _valor_del_post(request, campo)
    if campo == "incluir_desglose":
        cot.incluir_desglose = str(valor).lower() in ("on", "1", "true", "si", "sí")
    elif campo == "forma_pago":
        validas = {c for c, _ in Cotizacion.FORMAS_PAGO}
        if valor not in validas:
            return HttpResponseBadRequest("Forma de pago inválida.")
        cot.forma_pago = valor
    elif campo == "titulo_documento_manual":
        titulo = (valor or "").strip()[:200]
        # El campo se muestra con el texto REAL ya cargado (Oscar 2026-07-25,
        # tercera ronda: con placeholder había que reescribirlo todo). Si lo
        # devuelven igual al automático, se guarda vacío para que la cotización
        # siga heredando el nombre del proyecto en lugar de congelarlo.
        cot.titulo_documento_manual = "" if titulo == cot.titulo_documento_auto else titulo
    elif campo == "nota":
        # La Imprenta: quitar o volver a poner UNA nota global en esta cotización.
        # Sólo ids de las notas que existen: el formulario se puede manipular.
        from .notas import notas_globales

        ident = (request.POST.get("nota_id") or "").strip()
        if ident not in {n["id"] for n in notas_globales()}:
            return HttpResponseBadRequest("Nota desconocida.")
        omitidas = [x for x in (cot.notas_omitidas or []) if x != ident]
        if not request.POST.get("valor_nota"):
            omitidas.append(ident)
        cot.notas_omitidas = omitidas
        campo = "notas_omitidas"
    elif campo == "notas_extra":
        cot.notas_extra = "\n".join(
            r.strip() for r in (valor or "").splitlines() if r.strip())[:2000]
    else:
        return HttpResponseBadRequest("Campo no editable.")
    cot.save(update_fields=[campo, "actualizado_en"])
    edicion.firmar(cot, request.user)
    services.emitir_actualizada(cot, request.user)
    # LC 2026-07-26 (Oscar, ronda 3): se devuelve el recuadro repintado. Antes
    # era un 204 y la pastilla seguía marcando la opción vieja —«el botón de un
    # solo pago no sirve»—, aunque el valor sí se guardara. Los controles que no
    # quieren refrescarse (el título, que vive en otra tarjeta) usan
    # `hx-swap="none"` y simplemente ignoran esta respuesta.
    return render(request, "cotizaciones/_documento_opciones.html", {"cot": cot})


@login_required
def pdf_ver(request, pk):
    """Vista RÁPIDA del documento: el HTML imprimible inline, sin round-trip a
    Google Drive (arregla la «pantalla azul» del visor).

    LC 2026-07-26 (Oscar): se muestra como HOJA —con sus márgenes, sobre fondo
    gris— y con una barra arriba para **bajar el PDF** o imprimir. El PDF real
    (Drive) sigue saliendo por «Bajar PDF»."""
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    return HttpResponse(services.construir_html_pdf(cot, preview=True))


@login_required
def generar_pdf(request, pk):
    """Genera/regenera el PDF de la cotización (vía Google Docs) y lo descarga.

    GET puro — cualquiera que pueda ver Cotizaciones puede descargar el PDF.
    Si Drive no está conectado o falla, muestra mensaje y vuelve al detalle
    (fallback gracioso — nunca rompe)."""
    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    res = services.generar_pdf(cot, request.user)
    if not res.ok or not res.pdf_bytes:
        if request.headers.get("X-LC-Descarga"):
            # «Generar y bajar PDF» (proyectos/_descarga_pdf.html) lo pide con
            # fetch: un redirect con mensaje se perdería ahí. Se contesta con el
            # motivo para que la pantalla lo muestre y ofrezca reintentar.
            return JsonResponse(
                {"error": f"No se pudo generar el PDF: {res.error or 'sin detalle'}."},
                status=502)
        messages.error(request, f"No se pudo generar el PDF: {res.error}")
        return redirect("cotizaciones:detalle", pk=cot.pk)
    # Un anexo que no se pudo pegar no detiene la descarga; se avisa, y el aviso
    # se ve en la siguiente página que se abra (ésta es un archivo, no una página).
    for aviso in getattr(res, "avisos", None) or []:
        messages.warning(request, aviso)
    # `attachment` (no `inline`): el visor PDF de Chrome ignora el filename de
    # un `inline` y nombra la descarga según el último segmento de la URL
    # (.../pdf/). Con `attachment` + RFC 5987 el archivo se guarda SIEMPRE como
    # «NombreDelProyecto_Vn.pdf» (decisión Oscar — tolera espacios y acentos).
    from urllib.parse import quote
    nombre = f"{services.nombre_archivo(cot)}.pdf"
    nombre_ascii = nombre.encode("ascii", "ignore").decode() or f"{cot.codigo}.pdf"
    resp = HttpResponse(res.pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = (
        f'attachment; filename="{nombre_ascii}"; '
        f"filename*=UTF-8''{quote(nombre)}"
    )
    return resp


# --- Anexos (Sep28): fichas técnicas que se pegan al final del PDF ---------

def _ctx_anexos(request, cot) -> dict:
    """El contexto del recuadro «Anexos». Uno solo para la página y para cada
    repintado, así el permiso se decide en un lugar."""
    return {
        "cot": cot,
        "anexos": list(cot.anexos.order_by("orden", "pk")),
        "puede_editar_anexos": (puede_editar_cotizaciones(request.user)
                                and cot.permite_editar_texto),
    }


def _recuadro_anexos(request, cot, mensaje: str = "", nivel: str = "success"):
    ctx = _ctx_anexos(request, cot)
    ctx["mensaje_anexos"] = mensaje
    ctx["nivel_anexos"] = nivel
    return render(request, "cotizaciones/_anexos.html", ctx)


def _avisar_cambio(cot, usuario) -> None:
    """El evento de «la cotización cambió». Best-effort: que El Portavoz no
    conteste no puede impedir anexar una ficha — el anexo ya quedó guardado."""
    import contextlib

    with contextlib.suppress(Exception):
        services.emitir_actualizada(cot, usuario)


def _gate_anexos(request, cot):
    """Anexar mueve el documento que ve el cliente: pide editar cotizaciones y
    que la cotización siga viva (el mismo criterio que el recuadro «Documento»)."""
    if not puede_editar_cotizaciones(request.user):
        return HttpResponseForbidden("Sin permiso para editar cotizaciones.")
    if not cot.permite_editar_texto:
        return HttpResponseForbidden(
            "Esta cotización ya está cerrada: su documento no se modifica.")
    return None


@login_required
@require_POST
def anexo_subir(request, pk):
    """Sube una o varias fichas. Word y Excel se convierten a PDF al entrar."""
    from . import anexos

    if (r := _gate_ver(request)) is not None:
        return r
    cot = get_object_or_404(Cotizacion, pk=pk)
    if (r := _gate_anexos(request, cot)) is not None:
        return r

    archivos = request.FILES.getlist("archivo")
    if not archivos:
        return _recuadro_anexos(request, cot, "No elegiste ningún archivo.", "error")

    mensajes, nivel = [], "success"
    for f in archivos:
        if getattr(f, "size", 0) > anexos.MAX_BYTES:
            mensajes.append(f"«{f.name}» pesa más de 25 MB.")
            nivel = "error"
            continue
        res = anexos.agregar(cot, f.read(), f.name, request.user)
        mensajes.append(res.mensaje)
        if res.nivel == "error" or (res.nivel == "warning" and nivel == "success"):
            nivel = res.nivel
    _avisar_cambio(cot, request.user)
    return _recuadro_anexos(request, cot, " ".join(mensajes), nivel)


@login_required
@require_POST
def anexo_mover(request, pk):
    """Sube o baja un anexo un lugar."""
    from . import anexos
    from .models import CotizacionAnexo

    if (r := _gate_ver(request)) is not None:
        return r
    anexo = get_object_or_404(CotizacionAnexo.objects.select_related("cotizacion"), pk=pk)
    if (r := _gate_anexos(request, anexo.cotizacion)) is not None:
        return r
    anexos.mover(anexo, (request.POST.get("dir") or "").strip())
    return _recuadro_anexos(request, anexo.cotizacion)


@login_required
@require_POST
def anexo_quitar(request, pk):
    """Quita un anexo. El archivo se queda en el almacén (puede estar en otra
    versión o en una cotización ya enviada)."""
    from . import anexos
    from .models import CotizacionAnexo

    if (r := _gate_ver(request)) is not None:
        return r
    anexo = get_object_or_404(CotizacionAnexo.objects.select_related("cotizacion"), pk=pk)
    cot = anexo.cotizacion
    if (r := _gate_anexos(request, cot)) is not None:
        return r
    nombre = anexo.nombre
    anexos.quitar(anexo)
    _avisar_cambio(cot, request.user)
    return _recuadro_anexos(request, cot, f"Se quitó «{nombre}».", "success")


@login_required
def anexo_ver(request, pk):
    """El anexo, para verlo. Sale de El Almacén con el permiso ya comprobado."""
    from urllib.parse import quote

    from lib import almacen

    from .models import CotizacionAnexo

    if (r := _gate_ver(request)) is not None:
        return r
    anexo = get_object_or_404(CotizacionAnexo, pk=pk)
    try:
        contenido, _mime, _nombre = almacen.leer(anexo.archivo_clave)
    except Exception:  # noqa: BLE001
        return HttpResponse("No se encontró el anexo.", status=404)

    # Un original de Office que no se pudo convertir se BAJA, no se abre: el
    # navegador no lo pinta, y servirlo como PDF sería mentir sobre lo que es.
    tipo = "application/pdf" if anexo.es_pdf else "application/octet-stream"
    disp = "inline" if anexo.es_pdf else "attachment"
    ascii_ = anexo.nombre.encode("ascii", "ignore").decode() or "anexo"
    r = HttpResponse(contenido, content_type=tipo)
    r["Content-Disposition"] = (f'{disp}; filename="{ascii_}"; '
                                f"filename*=UTF-8''{quote(anexo.nombre)}")
    r["Cache-Control"] = "private, no-store"
    r["X-Content-Type-Options"] = "nosniff"
    return r
