"""Ejecutores avanzados — escritura financiera y de proceso (Fase B,
sprint S-Chalán-Scope-OCR).

Mismo contrato que `basicos.py`: cada función toma
`(accion: DictadoAccion, usuario: Usuario, contexto: dict)`, aplica el cambio
y lanza `ValueError` si el payload es inválido, la entidad no existe **o el
usuario no tiene permiso**.

Regla de seguridad #2 (defensa en profundidad): además de que el prompt
enumera solo lo permitido por rol (`dictado_catalogo.comandos_para`), cada
ejecutor financiero re-chequea el permiso con `lib.permisos` ANTES de tocar
la DB. El Chalán nunca aplica sin confirmación humana (eso lo garantiza
`services.aplicar`); esto garantiza que un rol sin permiso no escriba aunque
el LLM proponga la acción.
"""

from __future__ import annotations

import contextlib
import re
from datetime import date as _date
from datetime import timedelta as _timedelta
from decimal import Decimal, InvalidOperation

from . import _gate, registrar
from .basicos import _limpiar_slug, _resolver_cliente, _resolver_proyecto

# ── Helpers comunes ───────────────────────────────────────────────────────────

def _exigir(condicion: bool, mensaje: str) -> None:
    if not condicion:
        raise ValueError(mensaje)


def _monto(payload: dict, clave: str = "monto") -> Decimal:
    valor = payload.get(clave)
    try:
        monto = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (TypeError, ValueError, InvalidOperation) as exc:
        raise ValueError(f"`{clave}` inválido: {valor}") from exc
    if monto <= 0:
        raise ValueError(f"`{clave}` debe ser mayor a cero.")
    return monto


def _fecha(payload: dict, clave: str = "fecha"):
    fecha_str = payload.get(clave)
    fecha = _date.today()
    if fecha_str:
        with contextlib.suppress(ValueError):
            fecha = _date.fromisoformat(str(fecha_str)[:10])
    return fecha


_RE_FOLIO = re.compile(r"^F\s*-?\s*(\d+)$")


def _factura_por_codigo(codigo: str):
    """Factura por su código interno (FAC-AAAA-NNNN) o por el folio que se ve
    en pantalla y en el CFDI («F-106», «F106» o sólo «106»): la gente dicta el
    folio, casi nunca el código interno."""
    from apps.facturacion.models import Factura
    codigo = str(codigo or "").strip().upper()
    _exigir(bool(codigo), "Falta `codigo` de la factura (FAC-… o su folio F-###).")
    fac = Factura.objects.filter(codigo__iexact=codigo).first()
    if fac is None:
        m = _RE_FOLIO.match(codigo)
        folio = m.group(1) if m else (codigo if codigo.isdigit() else None)
        if folio:
            fac = Factura.objects.filter(folio_numero=int(folio)).first()
    _exigir(fac is not None, f"Factura `{codigo}` no encontrada.")
    return fac


def _cotizacion_por_codigo(codigo: str):
    from apps.cotizaciones.models import Cotizacion
    codigo = (codigo or "").strip().upper()
    _exigir(bool(codigo), "Falta `codigo` de la cotización.")
    cot = Cotizacion.objects.filter(codigo__iexact=codigo).first()
    _exigir(cot is not None, f"Cotización `{codigo}` no encontrada.")
    return cot


def _egreso_por_codigo(codigo: str):
    from apps.tesoreria.models import Egreso
    codigo = (codigo or "").strip().upper()
    _exigir(bool(codigo), "Falta `codigo` del egreso.")
    eg = Egreso.objects.filter(codigo__iexact=codigo).first()
    _exigir(eg is not None, f"Egreso `{codigo}` no encontrado.")
    return eg


def _ingreso_por_codigo(codigo: str):
    from apps.tesoreria.models import Ingreso
    codigo = (codigo or "").strip().upper()
    _exigir(bool(codigo), "Falta `codigo` del ingreso.")
    ing = Ingreso.objects.filter(codigo__iexact=codigo).first()
    _exigir(ing is not None, f"Ingreso `{codigo}` no encontrado.")
    return ing


def _resolver_cuenta(clave: str):
    """Cuenta contable por código, slot (caja/banco/cxc/stripe_saldo…) o nombre."""
    from apps.contaduria.models import CuentaContable
    clave = _limpiar_slug((clave or "").strip())
    _exigir(bool(clave), "Falta la cuenta contable.")
    cta = (
        CuentaContable.objects.filter(codigo__iexact=clave, activa=True).first()
        or CuentaContable.objects.filter(slot=clave.lower(), activa=True).first()
        or CuentaContable.objects.filter(nombre__icontains=clave, activa=True).first()
    )
    _exigir(cta is not None, f"Cuenta `{clave}` no encontrada.")
    return cta


# ── Documentos comerciales: líneas + impuestos (cotización / factura) ─────────

def _servicio_por_nombre(nombre, contexto=None):
    """Servicio del Catálogo por `@accion_N`, nombre exacto o icontains. None si
    no se da nombre (línea libre sin FK a servicio)."""
    if not nombre:
        return None
    from apps.el_catalogo.models import Servicio
    nombre = _limpiar_slug(str(nombre).strip())
    # Capa 1: referencia a un servicio creado en el mismo dictado.
    from .basicos import _ref_anterior
    ref_id = _ref_anterior(nombre, contexto, "servicio")
    if ref_id:
        srv = Servicio.objects.filter(pk=ref_id).first()
        if srv:
            return srv
    return (
        Servicio.objects.filter(nombre__iexact=nombre, activo=True).first()
        or Servicio.objects.filter(nombre__icontains=nombre, activo=True).first()
    )


def _tasas_a_aplicar(payload: dict):
    """Tasas impositivas a aplicar. `impuestos` puede ser:
    - ausente / 'default' → las marcadas `aplicable_default`.
    - lista vacía → ninguna.
    - lista de nombres/ids → esas (las que existan).
    """
    from ajustes.models.tasa import TasaImpositiva
    imp = payload.get("impuestos", "default")
    if isinstance(imp, list):
        out = []
        for x in imp:
            clave = str(x).strip()
            t = TasaImpositiva.objects.filter(nombre__iexact=clave).first()
            if t is None and clave.isdigit():
                t = TasaImpositiva.objects.filter(pk=int(clave)).first()
            if t:
                out.append(t)
        return out
    return list(TasaImpositiva.objects.filter(aplicable_default=True))


def _crear_lineas(modelo_item, *, parent_attr: str, parent, items: list, contexto=None) -> int:
    """Crea las líneas de un documento (CotizacionItem / FacturaItem). Devuelve
    cuántas creó. Cada item: {descripcion, precio_unitario, cantidad?,
    descuento_porcentaje?, servicio?}."""
    creadas = 0
    for orden, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        descripcion = (it.get("descripcion") or "").strip()
        servicio = _servicio_por_nombre(it.get("servicio"), contexto)
        if not descripcion and servicio:
            descripcion = servicio.nombre
        _exigir(bool(descripcion), f"La línea {orden + 1} necesita `descripcion`.")
        precio = _monto(it, "precio_unitario")
        cantidad = it.get("cantidad")
        try:
            cantidad = Decimal(str(cantidad if cantidad not in (None, "") else 1)).quantize(Decimal("0.01"))
        except (TypeError, ValueError, InvalidOperation) as exc:
            raise ValueError(f"`cantidad` inválida en la línea {orden + 1}.") from exc
        _exigir(cantidad > 0, f"La `cantidad` de la línea {orden + 1} debe ser > 0.")
        desc_pct = it.get("descuento_porcentaje") or 0
        try:
            desc_pct = Decimal(str(desc_pct)).quantize(Decimal("0.01"))
        except (TypeError, ValueError, InvalidOperation):
            desc_pct = Decimal("0.00")
        modelo_item.objects.create(**{
            parent_attr: parent, "orden": orden,
            "servicio": servicio,
            "descripcion": descripcion[:500],
            "cantidad": cantidad,
            "unidad": "pz",  # #12: unidad única consolidada.
            "precio_unitario": precio,
            "descuento_porcentaje": desc_pct,
        })
        creadas += 1
    _exigir(creadas > 0, "El documento necesita al menos una línea válida en `items`.")
    return creadas


def _regimen_fiscal(proyecto=None) -> str:
    """Régimen fiscal del documento que se está dictando.

    Hereda el del proyecto si viene uno; si no, «IVA y Retenciones», que es el
    default del despacho (Oscar 2026-07-25) y también el del modelo.
    """
    regimen = getattr(proyecto, "regimen_fiscal", "") or ""
    return regimen or "honorarios"


def _descuento_global(payload: dict) -> Decimal:
    valor = payload.get("descuento_global_porcentaje") or 0
    try:
        return Decimal(str(valor)).quantize(Decimal("0.01"))
    except (TypeError, ValueError, InvalidOperation):
        return Decimal("0.00")


# ── Tesorería ───────────────────────────────────────────────────────────────

@registrar("registrar_ingreso")
def registrar_ingreso(accion, usuario, contexto=None):
    """Payload: monto, descripcion, cliente_slug?, proyecto_slug?, metodo?, fecha?,
    regimen_fiscal? (iva|honorarios|exento).

    `monto` es lo que se COBRÓ y no cambia; el desglose sale de la misma función
    que la pantalla «Nuevo ingreso». Sin esquema: el del proyecto, o IVA 16%."""
    _gate(usuario, "puede_ver_finanzas", "registrar ingresos")
    from apps.tesoreria.forms import (
        REGIMENES_INGRESO,
        desglosar_ingreso,
        regimen_de_proyecto,
    )
    from apps.tesoreria.models import METODOS_INGRESO, Ingreso

    payload = accion.payload or {}
    monto = _monto(payload)
    descripcion = (payload.get("descripcion") or "").strip()
    _exigir(bool(descripcion), "`descripcion` requerida.")

    cliente = None
    if payload.get("cliente_slug"):
        cliente = _resolver_cliente(payload["cliente_slug"].lower(), contexto)
    proyecto = None
    if payload.get("proyecto_slug"):
        proyecto = _resolver_proyecto(payload["proyecto_slug"], contexto)

    metodo = (payload.get("metodo") or "transferencia").lower()
    if metodo not in dict(METODOS_INGRESO):
        metodo = "transferencia"

    regimen = str(payload.get("regimen_fiscal") or "").strip().lower()
    if regimen not in dict(REGIMENES_INGRESO):
        regimen = regimen_de_proyecto(proyecto) if proyecto else "iva"
    d = desglosar_ingreso(monto, regimen)

    ingreso = Ingreso.objects.create(
        monto=d["monto"], subtotal=d["subtotal"], regimen_fiscal=d["regimen"],
        incluye_iva=d["regimen"] != "exento", descripcion=descripcion[:300], cliente=cliente,
        proyecto=proyecto, metodo=metodo, fecha=_fecha(payload),
        creado_por=usuario,
    )
    accion.entidad_tipo = "ingreso"
    accion.entidad_id = ingreso.pk


@registrar("reembolsar_egreso")
def reembolsar_egreso(accion, usuario, contexto=None):
    """Payload: codigo, banco_o_caja? (banco|caja), metodo?."""
    _gate(usuario, "puede_ver_finanzas", "reembolsar egresos")
    from apps.tesoreria.services import reembolsar_egreso as svc

    payload = accion.payload or {}
    egreso = _egreso_por_codigo(payload.get("codigo"))
    _exigir(egreso.estado_pago == "por_reembolsar",
            f"El egreso {egreso.codigo} no está marcado por reembolsar.")
    banco_o_caja = (payload.get("banco_o_caja") or "banco").lower()
    if banco_o_caja not in {"banco", "caja"}:
        banco_o_caja = "banco"
    metodo = (payload.get("metodo") or "transferencia").lower()
    svc(egreso, metodo=metodo, banco_o_caja=banco_o_caja, actor=usuario)
    accion.entidad_tipo = "egreso"
    accion.entidad_id = egreso.pk


@registrar("anular_egreso")
def anular_egreso(accion, usuario, contexto=None):
    """Payload: codigo, motivo."""
    _gate(usuario, "puede_ver_finanzas", "anular egresos")
    from apps.tesoreria.services import anular_egreso as svc

    payload = accion.payload or {}
    egreso = _egreso_por_codigo(payload.get("codigo"))
    motivo = (payload.get("motivo") or "").strip()
    _exigir(bool(motivo), "`motivo` requerido para anular.")
    svc(egreso, usuario, motivo)
    accion.entidad_tipo = "egreso"
    accion.entidad_id = egreso.pk


@registrar("anular_ingreso")
def anular_ingreso(accion, usuario, contexto=None):
    """Payload: codigo, motivo."""
    _gate(usuario, "puede_ver_finanzas", "anular ingresos")
    from apps.tesoreria.services import anular_ingreso as svc

    payload = accion.payload or {}
    ingreso = _ingreso_por_codigo(payload.get("codigo"))
    motivo = (payload.get("motivo") or "").strip()
    _exigir(bool(motivo), "`motivo` requerido para anular.")
    svc(ingreso, usuario, motivo)
    accion.entidad_tipo = "ingreso"
    accion.entidad_id = ingreso.pk


# ── Facturación ───────────────────────────────────────────────────────────────

@registrar("emitir_factura")
def emitir_factura(accion, usuario, contexto=None):
    """Payload: codigo."""
    _gate(usuario, "puede_emitir_facturacion", "emitir facturas")
    from apps.facturacion.services import emitir_factura as svc

    fac = _factura_por_codigo((accion.payload or {}).get("codigo"))
    svc(fac, usuario)  # el service valida estado=borrador
    accion.entidad_tipo = "factura"
    accion.entidad_id = fac.pk


@registrar("cobrar_factura")
def cobrar_factura(accion, usuario, contexto=None):
    """Payload: codigo, monto, metodo?, banco_o_caja? (banco|caja), fecha?."""
    _gate(usuario, "puede_cobrar_facturacion", "registrar cobros")
    from apps.facturacion.services import registrar_cobro

    payload = accion.payload or {}
    fac = _factura_por_codigo(payload.get("codigo"))
    monto = _monto(payload)
    metodo = (payload.get("metodo") or "transferencia").lower()
    banco_o_caja = (payload.get("banco_o_caja") or "banco").lower()
    if banco_o_caja not in {"banco", "caja"}:
        banco_o_caja = "banco"
    registrar_cobro(
        fac, monto=monto, fecha=_fecha(payload), metodo=metodo,
        actor=usuario, banco_o_caja=banco_o_caja,
    )
    accion.entidad_tipo = "factura"
    accion.entidad_id = fac.pk


@registrar("crear_factura")
def crear_factura(accion, usuario, contexto=None):
    """Crea una factura comercial en BORRADOR. NO emite y NO es un CFDI (§16).

    Tres formas de capturarla, según cómo venga dictada la cifra:

    - **`monto_total`** — el importe FINAL del documento, ya con IVA y
      retenciones (lo normal al registrar una factura que ya existe: es lo que
      dice el CFDI). El sistema despeja la base para que el total calce al
      centavo.
    - **`monto_base`** — el importe ANTES de impuestos; el IVA y las
      retenciones se calculan encima.
    - **`items`** — desglose línea por línea: `[{descripcion,
      precio_unitario, cantidad?, descuento_porcentaje?, servicio?}]`.

    Payload: cliente_slug (nombre comercial, razón social fiscal o slug),
    concepto|titulo, monto_total? | monto_base? | items?, proyecto_slug?,
    fecha_emision?, fecha_vencimiento?, folio?,
    descuento_global_porcentaje?, notas?, terminos?, impuestos?.
    """
    _gate(usuario, "puede_crear_facturacion", "crear facturas")
    from apps.facturacion.models import Factura, FacturaImpuesto, FacturaItem
    from apps.facturacion.services import fijar_linea_concepto, fijar_total_con_impuestos
    from django.db import transaction

    payload = accion.payload or {}
    cliente = _resolver_cliente((payload.get("cliente_slug") or "").lower(), contexto)
    concepto = (payload.get("concepto") or payload.get("titulo") or "").strip()
    _exigir(bool(concepto), "Falta el `concepto` de la factura.")
    items = payload.get("items")
    tiene_items = isinstance(items, list) and bool(items)
    # Una sola cifra dictada = importe FINAL de pago (Oscar 2026-07-25). Por eso
    # un `monto` pelón se trata como `monto_total`, no como base.
    total_crudo = payload.get("monto_total")
    if total_crudo in (None, ""):
        total_crudo = payload.get("monto")
    tiene_total = total_crudo not in (None, "")
    tiene_base = payload.get("monto_base") not in (None, "")
    _exigir(
        tiene_items or tiene_total or tiene_base,
        "Dime el monto de la factura (una sola cifra = importe final con "
        "impuestos; `monto_base` si los impuestos van encima) o pásame sus "
        "`items`.",
    )
    proyecto = _resolver_proyecto(payload["proyecto_slug"], contexto) if payload.get("proyecto_slug") else None

    with transaction.atomic():
        fac = Factura(
            cliente=cliente, proyecto=proyecto,
            concepto=concepto[:200], titulo=concepto[:200], estado="borrador",
            regimen_fiscal=_regimen_fiscal(proyecto),
            fecha_emision=_fecha(payload, "fecha_emision"),
            descuento_global_porcentaje=_descuento_global(payload),
            notas=(payload.get("notas") or ""), terminos=(payload.get("terminos") or ""),
            creado_por=usuario,
        )
        if payload.get("fecha_vencimiento"):
            fac.fecha_vencimiento = _fecha(payload, "fecha_vencimiento")
        else:
            # 30 días desde la emisión (el default del modelo cuenta desde hoy,
            # que no sirve al capturar una factura de hace meses).
            fac.fecha_vencimiento = fac.fecha_emision + _timedelta(days=30)
        folio = _folio(payload)
        if folio:
            _exigir(
                not Factura.objects.filter(folio_numero=folio).exists(),
                f"El folio F{folio} ya está usado por otra factura.",
            )
            fac.folio_numero = folio
        fac.save()  # genera codigo FAC-YYYY-NNNN bajo atomic
        for tasa in _tasas_a_aplicar(payload):
            FacturaImpuesto.objects.get_or_create(factura=fac, tasa=tasa)
        if tiene_items:
            _crear_lineas(FacturaItem, parent_attr="factura", parent=fac,
                          items=items, contexto=contexto)
        elif tiene_total:
            # El monto dictado ya trae impuestos: se despeja la base.
            fijar_total_con_impuestos(fac, _monto({"monto": total_crudo}))
        else:
            # El monto dictado es la base: los impuestos se suman encima.
            fijar_linea_concepto(fac, monto=_monto(payload, "monto_base"))

    accion.entidad_tipo = "factura"
    accion.entidad_id = fac.pk


def _folio(payload: dict) -> int | None:
    """Folio oficial «F###» dictado como número o como texto («F-106», «F106»)."""
    crudo = payload.get("folio") or payload.get("folio_numero")
    if crudo in (None, ""):
        return None
    digitos = "".join(c for c in str(crudo) if c.isdigit())
    return int(digitos) if digitos else None


# ── Cotizaciones ──────────────────────────────────────────────────────────────

@registrar("enviar_cotizacion")
def enviar_cotizacion(accion, usuario, contexto=None):
    """Payload: codigo, email?."""
    _gate(usuario, "puede_enviar_cotizaciones", "enviar cotizaciones")
    from apps.cotizaciones.services import marcar_enviada

    payload = accion.payload or {}
    cot = _cotizacion_por_codigo(payload.get("codigo"))
    marcar_enviada(cot, usuario, email_destino=(payload.get("email") or "").strip())
    accion.entidad_tipo = "cotizacion"
    accion.entidad_id = cot.pk


@registrar("aprobar_cotizacion")
def aprobar_cotizacion(accion, usuario, contexto=None):
    """Payload: codigo, nombre, email?, referencia?."""
    _gate(usuario, "puede_aprobar_cotizaciones", "aprobar cotizaciones")
    from apps.cotizaciones.services import marcar_aprobada

    payload = accion.payload or {}
    cot = _cotizacion_por_codigo(payload.get("codigo"))
    nombre = (payload.get("nombre") or "").strip()
    _exigir(bool(nombre), "Falta `nombre` de quien aprobó.")
    marcar_aprobada(
        cot, usuario, nombre=nombre,
        email=(payload.get("email") or "").strip(),
        referencia=(payload.get("referencia") or "").strip(),
    )
    accion.entidad_tipo = "cotizacion"
    accion.entidad_id = cot.pk


@registrar("rechazar_cotizacion")
def rechazar_cotizacion(accion, usuario, contexto=None):
    """Payload: codigo, motivo."""
    _gate(usuario, "puede_rechazar_cotizaciones", "rechazar cotizaciones")
    from apps.cotizaciones.services import marcar_rechazada

    payload = accion.payload or {}
    cot = _cotizacion_por_codigo(payload.get("codigo"))
    motivo = (payload.get("motivo") or "").strip()
    _exigir(bool(motivo), "`motivo` requerido para rechazar.")
    marcar_rechazada(cot, usuario, motivo=motivo)
    accion.entidad_tipo = "cotizacion"
    accion.entidad_id = cot.pk


@registrar("crear_cotizacion")
def crear_cotizacion(accion, usuario, contexto=None):
    """Crea una cotización en BORRADOR con líneas e impuestos.

    Payload: cliente_slug, titulo, items: [{descripcion, precio_unitario,
    cantidad?, descuento_porcentaje?, servicio?}], proyecto_slug?,
    descuento_global_porcentaje?, notas?, terminos?, impuestos? ('default' |
    [nombres/ids]).
    """
    _gate(usuario, "puede_crear_cotizaciones", "crear cotizaciones")
    from apps.cotizaciones.models import Cotizacion, CotizacionImpuesto, CotizacionItem
    from apps.cotizaciones.services import emitir_creada
    from django.db import transaction

    payload = accion.payload or {}
    cliente = _resolver_cliente((payload.get("cliente_slug") or "").lower(), contexto)
    titulo = (payload.get("titulo") or "").strip()
    _exigir(bool(titulo), "Falta `titulo` de la cotización.")
    items = payload.get("items")
    _exigir(isinstance(items, list) and bool(items), "Necesitas al menos una línea en `items`.")
    proyecto = _resolver_proyecto(payload["proyecto_slug"], contexto) if payload.get("proyecto_slug") else None

    with transaction.atomic():
        cot = Cotizacion(
            cliente=cliente, proyecto=proyecto, titulo=titulo[:200], estado="borrador",
            regimen_fiscal=_regimen_fiscal(proyecto),
            descuento_global_porcentaje=_descuento_global(payload),
            notas=(payload.get("notas") or ""), terminos=(payload.get("terminos") or ""),
            creado_por=usuario,
        )
        cot.save()  # genera codigo COT-YYYY-NNNN bajo atomic
        _crear_lineas(CotizacionItem, parent_attr="cotizacion", parent=cot, items=items, contexto=contexto)
        for tasa in _tasas_a_aplicar(payload):
            CotizacionImpuesto.objects.get_or_create(cotizacion=cot, tasa=tasa)

    with contextlib.suppress(Exception):
        emitir_creada(cot, usuario)
    accion.entidad_tipo = "cotizacion"
    accion.entidad_id = cot.pk


# ── Contaduría ────────────────────────────────────────────────────────────────

@registrar("capturar_traspaso")
def capturar_traspaso(accion, usuario, contexto=None):
    """Payload: cuenta_origen, cuenta_destino, monto, descripcion?, fecha?."""
    _gate(usuario, "puede_capturar_contaduria", "capturar movimientos contables")
    from apps.contaduria.wizards import registrar_traspaso

    payload = accion.payload or {}
    origen = _resolver_cuenta(payload.get("cuenta_origen"))
    destino = _resolver_cuenta(payload.get("cuenta_destino"))
    asiento = registrar_traspaso(
        cuenta_origen=origen, cuenta_destino=destino, monto=_monto(payload),
        descripcion=(payload.get("descripcion") or "").strip(),
        fecha=_fecha(payload), creado_por=usuario,
    )
    accion.entidad_tipo = "asiento"
    accion.entidad_id = asiento.pk


@registrar("capturar_ajuste")
def capturar_ajuste(accion, usuario, contexto=None):
    """Payload: cuenta, direccion (sube|baja), monto, motivo, fecha?."""
    _gate(usuario, "puede_capturar_contaduria", "capturar movimientos contables")
    from apps.contaduria.wizards import registrar_ajuste

    payload = accion.payload or {}
    cuenta = _resolver_cuenta(payload.get("cuenta"))
    direccion = (payload.get("direccion") or "").lower()
    _exigir(direccion in {"sube", "baja"}, "`direccion` debe ser 'sube' o 'baja'.")
    motivo = (payload.get("motivo") or "").strip()
    _exigir(bool(motivo), "`motivo` requerido para el ajuste.")
    asiento = registrar_ajuste(
        cuenta_objetivo=cuenta, direccion=direccion, monto=_monto(payload),
        motivo=motivo, fecha=_fecha(payload), creado_por=usuario,
    )
    accion.entidad_tipo = "asiento"
    accion.entidad_id = asiento.pk


# ── Comunicaciones (V6 Bloque 7B) ────────────────────────────────────────────

@registrar("enviar_correo")
def enviar_correo(accion, usuario, contexto=None):
    """Payload: tipo_plantilla (slug de CUALQUIER plantilla activa),
    cliente_slug? / email? (a quién), asunto?, mensaje?.

    A quién se le manda, en orden: el `cliente_slug` (usa su correo registrado)
    o el `email` dictado. Oscar pidió expresamente poder dictar direcciones
    sueltas, así que se permite — pero la dirección viaja en el preview y nada
    sale sin que un humano confirme (services.aplicar). Aquí se re-chequea el
    permiso y se sanea todo el texto libre.
    """
    _gate(usuario, "puede_enviar_correo", "enviar correos")
    from ajustes.models.plantilla_correo import PlantillaCorreo
    from lib import cartero, correo_contexto
    from lib.sanear import sanear_contexto

    payload = accion.payload or {}

    # ── ¿A quién? ────────────────────────────────────────────────────────────
    slug_cliente = (payload.get("cliente_slug") or "").strip().lower()
    email_dictado = (payload.get("email") or "").strip()
    cliente = None
    if slug_cliente:
        cliente = _resolver_cliente(slug_cliente, contexto)
        email = (cliente.email_contacto or "").strip()
        _exigir(
            bool(email),
            f"El cliente «{cliente.razon_social}» no tiene email de contacto registrado. "
            "Regístraselo o dime a qué dirección lo mando.",
        )
    else:
        _exigir(bool(email_dictado),
                "Dime a quién: un cliente (`cliente_slug`) o una dirección (`email`).")
        _exigir("@" in email_dictado and "." in email_dictado.split("@")[-1],
                f"«{email_dictado}» no parece un correo válido.")
        email = email_dictado

    # ── ¿Qué se manda? ───────────────────────────────────────────────────────
    tipo = (payload.get("tipo_plantilla") or "generico").strip().lower()
    from ajustes.plantillas_correo_default import es_de_sistema

    if es_de_sistema(tipo):
        # `obtener` siembra la fila si aún no existe: las de sistema siempre
        # tienen que poder mandarse, aunque nadie las haya abierto nunca.
        plantilla = PlantillaCorreo.obtener(tipo)
        _exigir(plantilla.activa, f"La plantilla «{plantilla.nombre}» está apagada.")
    else:
        plantilla = PlantillaCorreo.objects.filter(slug=tipo, activa=True).first()
        _exigir(
            plantilla is not None,
            f"No hay una plantilla activa llamada «{tipo}». "
            "Revisa Ajustes → Cartero → Plantillas.",
        )

    mensaje = sanear_contexto((payload.get("mensaje") or "").strip())
    asunto_libre = sanear_contexto((payload.get("asunto") or "").strip())
    if plantilla.slug == "generico":
        _exigir(bool(mensaje), "`mensaje` requerido para un correo genérico.")

    extra = {
        "mensaje": mensaje,
        "asunto": asunto_libre or (
            f"Mensaje de Learning Center para {cliente.razon_social}" if cliente
            else "Mensaje de Learning Center"
        ),
    }
    contexto_correo = correo_contexto.armar(
        cliente=cliente, representante=usuario, extra=extra,
    )

    asunto_r, html = plantilla.render(contexto_correo)
    from ajustes.models.alias_remitente import remitente_para

    resultado = cartero.enviar(
        destinatario=email, asunto=asunto_r, html=html,
        # El alias personal sale a nombre de su dueño: si El Chalán manda una
        # plantilla con el alias de otra persona, el correo sale del remitente
        # general en lugar de firmarlo por alguien que no lo mandó.
        #
        # `origen="chalan"` (LC 2026-08-23): si la plantilla no declara alias,
        # el correo sale de la dirección configurada en Ajustes → El Cartero
        # («Cuando escribe El Chalán…») en vez del remitente general.
        remitente=remitente_para(plantilla, usuario,
                                 forzado=payload.get("remitente", ""),
                                 origen="chalan"),
    )
    _exigir(bool(getattr(resultado, "ok", False)),
            f"No se pudo entregar el correo: {getattr(resultado, 'error', 'error desconocido')}")

    accion.entidad_tipo = "correo"
    accion.entidad_id = cliente.pk if cliente else None
    with contextlib.suppress(Exception):
        from lib.portavoz import emitir
        from lib.portavoz_eventos import EventoPortavoz
        emitir(EventoPortavoz(
            tipo="correo.enviado_chalan",
            actor_id=usuario.pk, actor_email=usuario.email,
            payload={
                "cliente_id": cliente.pk if cliente else None,
                "tipo_plantilla": plantilla.slug,
                "destinatario": email,
            },
        ))
