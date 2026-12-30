"""Template filters auxiliares (Wave 2 sweep + S-UX-Dummy-Proof).

Uso en templates:
    {% load forms_helpers %}
    {{ campo|widget_class }}   {# "CheckboxInput" / "DateInput" / etc. #}
    {{ valor|dinero }}          {# "$1,234.56" / "—" si null #}
    {{ valor|dinero_sin_signo }} {# "1,234.56" #}
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def widget_class(bound_field) -> str:
    """Devuelve el nombre de la clase del widget del BoundField."""
    try:
        return bound_field.field.widget.__class__.__name__
    except AttributeError:
        return ""


@register.filter
def tiene_rol(user, nombres: str) -> bool:
    """V6 Bloque 10: check de rol en templates que reconoce rol primario +
    roles personalizados (roles_extra). Uso:
    `{% if request.user|tiene_rol:"super_admin,dueno" %}`.
    Reemplaza a los `request.user.rol == "x"` duros que ignoraban roles_extra."""
    try:
        from lib.permisos import roles_efectivos
        pedidos = {n.strip() for n in (nombres or "").split(",") if n.strip()}
        return bool(roles_efectivos(user) & pedidos)
    except Exception:  # noqa: BLE001 — un check de UI nunca tumba el render
        return False


def _partes_monto(valor):
    """`(signo, entero_con_comas, decimales)` o None si no es un monto."""
    try:
        v = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None
    signo = "-" if v < 0 else ""
    entero, _, decimales = abs(v).__format__("f").partition(".")
    grupos = []
    while len(entero) > 3:
        grupos.insert(0, entero[-3:])
        entero = entero[:-3]
    if entero:
        grupos.insert(0, entero)
    return signo, ",".join(grupos), (decimales or "00")


@register.filter
def dinero(valor) -> str:
    """Formatea un monto como `$1,234.56`. None / vacío → `—`.

    Sprint 2 UX (item 1, decisión Oscar): trunca los centavos cuando son `.00`
    (`$1,234`); los conserva solo si son distintos de cero (`$1,234.50`). Aplica
    global a todas las cifras del sistema vía `|dinero`/`|dinero_sin_signo`."""
    if valor is None or valor == "":
        return "—"
    partes = _partes_monto(valor)
    if partes is None:
        return str(valor)
    signo, entero_fmt, decimales = partes
    if decimales != "00":
        return f"{signo}${entero_fmt}.{decimales}"[:32]
    return f"{signo}${entero_fmt}"[:32]


@register.filter
def dinero_exacto(valor) -> str:
    """Como `dinero` pero SIEMPRE con los dos centavos: `$1,234.00`.

    LC 2026-08-04 (Oscar): en el documento de la cotización, «IVA trasladado»,
    «Retención de ISR», «Retención de IVA» y «Total» siempre llevan centavos —
    truncarlos en un renglón fiscal se lee raro.
    """
    if valor is None or valor == "":
        return "—"
    partes = _partes_monto(valor)
    if partes is None:
        return str(valor)
    signo, entero_fmt, decimales = partes
    return f"{signo}${entero_fmt}.{decimales}"[:32]


@register.filter
def miles(valor) -> str:
    """Formatea un entero con separador de miles: `55582` → `55,582`. None /
    vacío → `0`. Para tokens y conteos (sin decimales)."""
    if valor is None or valor == "":
        return "0"
    try:
        n = int(valor)
    except (ValueError, TypeError):
        return str(valor)
    signo = "-" if n < 0 else ""
    entero = str(abs(n))
    grupos = []
    while len(entero) > 3:
        grupos.insert(0, entero[-3:])
        entero = entero[:-3]
    if entero:
        grupos.insert(0, entero)
    return f"{signo}{','.join(grupos)}"


@register.filter
def costo_ia(valor) -> str:
    """Costo de IA: 4 decimales con `$`, o `< $0.001` para montos diminutos
    no nulos. `$0.0365`, `< $0.001`, `$0.0000` para cero."""
    from decimal import Decimal as _D
    if valor is None or valor == "":
        return "—"
    try:
        v = _D(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return str(valor)
    if v > 0 and v < _D("0.001"):
        return "< $0.001"
    return f"${v.quantize(_D('0.0001'))}"


@register.filter
def url_segura(valor) -> str:
    """Devuelve `valor` si es una ruta relativa segura (empieza con '/' y no
    con '//'), si no cadena vacía. Usado por el «← Volver» contextual para
    respetar el `?volver=` de dónde viene el usuario sin abrir redirect a
    dominios externos ni inyección (LC 2026-07).

    El criterio vive en `lib.navegacion` desde LC 2026-08-12, para que el
    encabezado y los redirects usen exactamente la misma regla.
    """
    from lib.navegacion import es_ruta_interna

    return str(valor).strip() if es_ruta_interna(valor) else ""


@register.simple_tag
def breadcrumb_items(*args):
    """Construye una lista de items para `_breadcrumb.html` a partir de
    pares posicionales label/url. El último item NO debe tener url.

    Uso:
        {% load forms_helpers %}
        {% breadcrumb_items "La Cartera" as items %}
        {% include "_componentes_tailadmin/_breadcrumb.html" with items=items %}

    Para items con url intermedios:
        {% breadcrumb_items "La Cartera" "/cartera/" "Detalle" as items %}
    Pasa pares (label, url) y termina con un label suelto (sin url).
    """
    items = []
    i = 0
    a = list(args)
    while i < len(a):
        label = a[i]
        # Si hay un siguiente arg que parece URL (empieza con /) y no es el último, lo usa como url
        if i + 1 < len(a) and isinstance(a[i + 1], str) and a[i + 1].startswith("/"):
            items.append({"label": label, "url": a[i + 1]})
            i += 2
        else:
            items.append({"label": label})
            i += 1
    return items


@register.filter
def dinero_sin_signo(valor) -> str:
    """Como `dinero` pero sin el `$` adelante (útil dentro de tablas)."""
    return _quitar_signo(dinero(valor))


@register.filter
def dinero_exacto_sin_signo(valor) -> str:
    """Como `dinero_exacto` (siempre con centavos) pero sin el `$`."""
    return _quitar_signo(dinero_exacto(valor))


def _quitar_signo(formato: str) -> str:
    if formato.startswith("-$"):
        return "-" + formato[2:]
    if formato.startswith("$"):
        return formato[1:]
    return formato


@register.filter
def dinero_corto(valor) -> str:
    """Como `dinero` pero oculta los centavos cuando son .00.
    `95` → `$95`; `95.5` → `$95.50`. Para subtítulos compactos (Oscar V-feedback:
    precio unitario en '$95 x 10 pz' sin .00 salvo que haya centavos)."""
    formato = dinero(valor)
    if formato.endswith(".00"):
        return formato[:-3]
    return formato


# Abreviaturas en español capitalizadas (no dependemos de la locale de Django,
# que las da en minúsculas con punto). Lunes=0.
_DIAS_ABR = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
_MESES_ABR = ("Ene", "Feb", "Mar", "Abr", "May", "Jun",
              "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")


# Paleta estable para pastillas de color por entidad (cliente, etc.). Se usa
# con `.badge badge-hex` vía la custom property --ec. LC revisión buzón:
# «clientes en pastillas de colores chicas». Colores legibles claro/oscuro
# (color-mix los suaviza), variados y deterministas por id.
_PALETA_HASH = (
    "#465fff", "#12b76a", "#f79009", "#f04438", "#7a5af8",
    "#0ba5ec", "#ee46bc", "#eaaa08", "#4e5ba6", "#15b79e",
)


@register.filter
def color_hash(valor) -> str:
    """Hex estable derivado de un id/cadena (LC revisión buzón). Mismo valor →
    mismo color siempre (no usa hash() aleatorio de Python). Vacío → gris."""
    if valor is None or valor == "":
        return "#667085"
    try:
        n = int(valor)
    except (ValueError, TypeError):
        n = sum(ord(c) for c in str(valor))
    return _PALETA_HASH[n % len(_PALETA_HASH)]


# Explícito y no `color_hash`: con el hash, Transferencia y Tarjeta empresa (las
# dos más usadas) salían del mismo color.
_COLOR_METODO = {
    "transferencia": "#465fff", "tarjeta": "#7a5af8", "tarjeta_empresa": "#7a5af8",
    "tarjeta_personal": "#ee46bc", "efectivo": "#12b76a", "efectivo_personal": "#f79009",
    "deposito": "#0ba5ec", "cheque": "#eaaa08", "stripe": "#4e5ba6", "mercadopago": "#15b79e",
}


@register.filter
def color_metodo(valor) -> str:
    """Color fijo del método de pago, el mismo en Ingresos y Egresos. Otro → gris."""
    return _COLOR_METODO.get(valor, "#667085")


@register.filter
def fecha_corta(valor) -> str:
    """Fecha legible en español: `Vie 26 Jun 2026` (día de semana + día + mes + año).

    Acepta `date`/`datetime`; None/"" → `—`. Usado en la lista de Cotizaciones
    (reporte LC: fecha formateada en lugar de ISO)."""
    if valor is None or valor == "":
        return "—"
    try:
        dia_semana = _DIAS_ABR[valor.weekday()]
        return f"{dia_semana} {valor.day:02d} {_MESES_ABR[valor.month - 1]} {valor.year}"
    except (AttributeError, IndexError, TypeError):
        return str(valor)


@register.filter
def medio_url(clave, variante: str = "w400") -> str:
    """URL de una imagen de El Almacén (S-Medios-V1).

    Devuelve la ruta que sirve **El Portero directo del disco** (`/medios/…`,
    cacheable un año e `immutable`) cuando el derivado existe. Si la llave
    todavía no está en el almacén, cae al proxy autenticado de siempre, que la
    materializa al paso — así la siguiente vez ya sale por el camino rápido.

    Uso: `{{ servicio.imagen_file_id|medio_url }}` para la miniatura,
    `|medio_url:"w1000"` para la grande. Ver `lib/almacen.py`.
    """
    if not clave:
        return ""
    from lib import almacen

    return almacen.url(str(clave), variante or "w400")
