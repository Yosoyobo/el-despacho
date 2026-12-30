"""Catálogo de comandos que El Dictado puede ejecutar.

Fuente única de verdad para la UI de Los Chalanes (qué SÍ y qué NO puede
hacer un dictado). El prompt del Dictado y los ejecutores reales viven en
`apps.el_dictado.*` (Taller); este módulo está en `lib/` para que La
Gerencia lo pueda importar sin acoplarse al proyecto Taller.

Si agregas un ejecutor nuevo en `apps/el_dictado/ejecutores/`, agrégalo
también aquí y al prompt en `apps/el_dictado/prompt.py`.
"""

from __future__ import annotations

REFERENCIAS_ENTRE_ACCIONES = (
    "Si una acción depende de una entidad creada por otra acción del MISMO "
    "dictado, el Chalán puede usar `@accion_N` (donde N es el índice de la "
    "acción que la creó) en lugar de un slug. Ej: crear proyecto + asignar "
    "líder en un solo dictado — el segundo usa `proyecto_slug: \"@accion_0\"`. "
    "Si el Chalán adivina un slug parecido al nombre, el sistema también "
    "hace fuzzy match contra las entidades recién creadas."
)

# Cómo se identifica a un cliente en cualquier comando (LC 2026-07-26).
IDENTIFICAR_CLIENTE = (
    "Al cliente le puedes hablar como quieras: su nombre corto, el nombre con "
    "el que lo llamamos, CUALQUIERA de sus razones sociales de facturación (un "
    "cliente puede tener varias) o su RFC. Da igual acentos, puntuación y el "
    "«S.A. de C.V.»: «MARKETING VEINTITRÉS GRADOS, S.A. DE C.V.» liga a "
    "Optimist. Si el texto pega con dos clientes distintos, el Chalán lo dice "
    "en lugar de adivinar."
)


COMANDOS_DICTADO: list[dict] = [
    {
        "tipo": "crear_proyecto",
        "titulo": "Crear proyecto",
        "ejemplo": 'Crea un proyecto "branding" para $noko-devs.',
        "payload": "nombre, cliente_slug, descripcion?, estado?, fecha_compromiso?, monto_estimado?, monto_cotizado?",
        "gating": "proyectos_crear",
    },
    {
        "tipo": "actualizar_proyecto",
        "titulo": "Actualizar proyecto",
        "ejemplo": "Cambia el estado de #lc-0001 a entregado.",
        "payload": "proyecto_slug, campos: {estado?, monto_cotizado?, fecha_compromiso?, descripcion?}",
        "gating": "proyectos_editar",
    },
    {
        "tipo": "asignar_usuario_proyecto",
        "titulo": "Asignar usuario a proyecto",
        "ejemplo": "Asigna a @ana como líder de #lc-0001.",
        "payload": "proyecto_slug, usuario_slug, rol_en_proyecto? (lider|disenador|produccion|revisor)",
        "gating": "proyectos_asignar",
    },
    {
        "tipo": "agregar_producto_proyecto",
        "titulo": "Agregar producto a un proyecto",
        "ejemplo": 'Agrega 100 playeras a #lc-0001. Los productos se ven SIEMPRE en la página del proyecto, sin importar su estado.',
        "payload": "proyecto_slug (o cliente_slug → su proyecto activo), servicio (nombre del catálogo o @accion_N de un crear_servicio previo), cantidad?, precio_unitario?, costo_unitario?, merma?, proveedor?, nota?",
    },
    {
        "tipo": "crear_cliente",
        "titulo": "Crear cliente",
        "ejemplo": 'Crea un cliente que se llame "NoKo Devs".',
        "payload": "razon_social, razon_social_fiscal? (la del CFDI), rfc?, nombre_contacto?, email_contacto?, telefono?, direccion?, notas?, estado?",
        "gating": "cartera",
    },
    {
        "tipo": "actualizar_cliente",
        "titulo": "Actualizar cliente",
        "ejemplo": "Actualiza el teléfono de $noko-devs a 555-1234.",
        "payload": "cliente_slug, campos: {razon_social?, razon_social_fiscal? (la del CFDI), rfc?, nombre_contacto?, email_contacto?, telefono?, direccion?, notas?, estado?}",
        "gating": "cartera",
    },
    # ── Catálogo: crear productos/variaciones/proveedores (S-Chalan-Barrido).
    # LC #153: crear + EDITAR productos. Borrar/archivar sigue fuera del Chalán
    # (destructivo) — `modificar_catalogo` (genérico) sigue prohibido.
    {
        "tipo": "crear_servicio",
        "titulo": "Crear producto del Catálogo",
        "ejemplo": 'Da de alta el producto "Playera promocional" en la categoría Producción, precio 120, costo 70.',
        "payload": "nombre, precio_base, categoria? (nombre), costo?, descripcion?",
        "gating": "catalogo",
    },
    {
        "tipo": "crear_variacion",
        "titulo": "Crear variación de un producto",
        "ejemplo": 'Agrega a "Playera promocional" la variación "Talla M · 1 tinta", costo 80, con impresión $25.',
        "payload": "servicio (@accion_N o nombre), nombre, costo?, impresion_activa?, impresion_costo?, impresion_descripcion?, descripcion?",
        "gating": "catalogo",
    },
    {
        "tipo": "crear_proveedor",
        "titulo": "Crear proveedor",
        "ejemplo": 'Da de alta al proveedor "Telas del Norte", contacto Luis, tel 555-9090.',
        "payload": ("razon_social, nombre_contacto?, email_contacto?, telefono?, rfc?, direccion?, "
                    "notas?. Con dirección, el pin del mapa se ubica solo"),
        "gating": "catalogo",
    },
    {
        "tipo": "actualizar_servicio",
        "titulo": "Editar un producto del Catálogo",
        "ejemplo": 'Sube el precio de "Playera promocional" a 150. O: "cambia el costo de las tazas a 45".',
        "payload": "servicio (nombre o @accion_N), y lo que cambie: nombre_nuevo?, precio_base?, costo?, descripcion?, disponible?",
        "gating": "catalogo_editar",
    },
    {
        "tipo": "crear_tarea",
        "titulo": "Crear tarea (o entrega/recolección)",
        "ejemplo": 'Crea una tarea en #lc-0001: "diseñar logo", asignada a @ana, vence el 30 de mayo. O: "agenda una entrega de #lc-0009 el viernes y que el sistema asigne al runner".',
        "payload": "proyecto_slug (o cliente_slug si solo sabes el cliente: usa su proyecto activo), titulo, asignado_slug?, fecha_compromiso? (SOLO fecha YYYY-MM-DD), hora? (HH:MM aparte — NUNCA metas la hora en fecha_compromiso), prioridad? (baja|media|alta), tipo? (tarea|entrega|junta|recoger), runner_slug?. Si tipo es entrega|recoger el runner se asigna SOLO al crearla (no agregues una acción asignar_runner aparte).",
    },
    {
        "tipo": "actualizar_tarea",
        "titulo": "Actualizar tarea",
        "ejemplo": "Marca como completa la tarea 42.",
        "payload": "tarea_id (acepta @accion_N), campos: {estado?, prioridad?, asignado_slug?, fecha_compromiso? (YYYY-MM-DD), hora? (HH:MM), tipo?}",
    },
    {
        "tipo": "asignar_runner",
        "titulo": "Asignar runner (entrega/recolección)",
        "ejemplo": "Asigna la entrega de la tarea 87 a @beto. O: 'asigna el runner más libre a la tarea 87'.",
        "payload": "tarea_id (acepta @accion_N), runner_slug? (sin él, el sistema asigna el runner menos cargado). NO lo uses tras crear_tarea/crear_mandado de tipo entrega/recoger — esas YA asignan runner solas.",
    },
    {
        "tipo": "crear_mandado",
        "titulo": "Crear mandado (envío/recolección con dirección o lugar)",
        "ejemplo": 'Manda recoger el material de #LC-0001 en "Av. Reforma 222, CDMX". O: "envía la entrega de #LC-0009 a la Sucursal Centro" (lugar conocido).',
        "payload": "proyecto_slug (un mandado cuelga de un proyecto; si solo sabes el cliente pon cliente_slug y el sistema usa su proyecto activo — si tiene varios te pedirá cuál), titulo, tipo? (entrega|recoger), asignado_slug?, fecha_compromiso? (YYYY-MM-DD), hora? (HH:MM), runner_slug?, y el destino: destino_texto (dirección) | poi (nombre de lugar conocido) | destino_lat+destino_lng. Sin runner_slug se asigna al MÁS CERCANO al destino.",
    },
    {
        "tipo": "crear_recado",
        "titulo": "Crear recado",
        "ejemplo": "Mándale a @ana un recado: que revise #lc-0001 mañana.",
        "payload": "destinatarios_slugs: [...], cuerpo",
    },
    {
        "tipo": "crear_mensaje_buzon",
        "titulo": "Crear mensaje en El Buzón",
        "ejemplo": "Sugerencia urgente para el Buzón (prioridad 9): agregar export de tareas a CSV.",
        "payload": "tipo (sugerencia|problema|otro), asunto, cuerpo, prioridad? (0-10, default 5)",
    },
    {
        "tipo": "registrar_egreso",
        "titulo": "Registrar egreso",
        "ejemplo": "Registra un gasto de $450 en papelería, pagado con tarjeta personal.",
        "payload": "monto, descripcion, centro_de_costo_slug, proyecto_slug?, proveedor_nombre?, pagado_por_slug?, estado_pago?, metodo?, fecha?",
        "gating": "finanzas",
    },
    # ── Fase B (S-Chalán-Scope-OCR): escritura financiera, gateada por permiso.
    {
        "tipo": "registrar_ingreso",
        "titulo": "Registrar ingreso",
        "ejemplo": "Registra un ingreso de $5,000 de $noko-devs por #lc-0001.",
        "payload": "monto, descripcion, cliente_slug?, proyecto_slug?, metodo?, fecha?, regimen_fiscal? (iva|honorarios|exento)",
        "gating": "finanzas",
    },
    # LC 2026-07-25 (Oscar): el Chalán también EDITA/SOBREESCRIBE lo capturado.
    {
        "tipo": "actualizar_ingreso",
        "titulo": "Editar un ingreso (sin cambiar el monto)",
        "ejemplo": "Liga el ingreso ING-2026-0003 al proyecto #lc-0009 y corrige la descripción.",
        "payload": "codigo, campos: {descripcion?, fecha?, metodo?, cliente_slug?, proyecto_slug?}. El MONTO no se puede cambiar (su asiento contable ya existe): para corregirlo se anula el ingreso y se captura de nuevo",
        "gating": "finanzas",
    },
    {
        "tipo": "actualizar_egreso",
        "titulo": "Editar un egreso (sin cambiar el monto)",
        "ejemplo": "Cámbiale el proveedor al egreso EGR-2026-0007 y ponlo como pendiente de pago.",
        "payload": "codigo, campos: {descripcion?, fecha?, metodo?, estado_pago?, centro_de_costo_slug?, proveedor?, proyecto_slug?, solicitado_por_slug?}. El MONTO no se puede cambiar (su asiento contable ya existe): para corregirlo se anula el egreso y se captura de nuevo",
        "gating": "finanzas",
    },
    {
        "tipo": "actualizar_factura",
        "titulo": "Editar una factura en borrador",
        "ejemplo": "La factura F-108 va por $33,770 y vence el 15 de agosto.",
        "payload": "codigo, campos: {concepto?, monto? (importe FINAL con impuestos) | monto_base? (antes de impuestos), fecha_emision?, fecha_vencimiento?, porcentaje_a_facturar?, descuento_global_porcentaje?, notas?, terminos?, cliente_slug?, proyecto_slug?}. Solo en borrador; el monto deja UNA línea-concepto",
        "gating": "facturacion_editar",
    },
    # S-Pendientes-Sep28: resolver los CFDI que llegaron por correo. Siempre
    # propuesta — una persona confirma antes de que se registre nada.
    {
        "tipo": "registrar_egreso_desde_cfdi",
        "titulo": "Registrar el egreso de un CFDI de proveedor",
        "ejemplo": "Registra el egreso de la factura A-1234 de Simil Cuero Plymouth que llegó por correo.",
        "payload": "cfdi (folio fiscal o serie-folio), egreso_codigo? (si ya existe un egreso de ese gasto, lígalo en vez de crear otro), crear_nuevo? (true sólo si de verdad es otro gasto), proveedor? (nombre o @accion_N si su RFC no está en el catálogo), centro_de_costo_slug?, metodo?, estado_pago?, proyecto_slug?, pagado_por_slug?, descripcion?, fecha?. El monto es el TOTAL del comprobante, con IVA; consulta `cfdi_pendientes` antes para no inventar el folio",
        "gating": "finanzas",
    },
    {
        "tipo": "ligar_cfdi_a_factura",
        "titulo": "Ligar un CFDI nuestro a su factura",
        "ejemplo": "El CFDI de Optimist por $1,160 que quedó pendiente es de la factura F-106.",
        "payload": "cfdi (folio fiscal o serie-folio), factura_codigo (FAC-… o el folio F-…). El XML y el folio fiscal quedan guardados en la factura",
        "gating": "facturacion_editar",
    },
    # La Recepción (S5): invitar al portal de clientes. Siempre propuesta: la
    # invitación manda un correo con la llave de entrada, alguien lo confirma.
    {
        "tipo": "invitar_portal",
        "titulo": "Invitar a un contacto al portal de clientes",
        "ejemplo": "Invita al portal a Ana López de $heladeria-la-nieve.",
        "payload": "cliente_slug (o nombre del cliente), contacto (nombre o correo de un contacto que YA está en la ficha del cliente). Le llega un correo con su enlace de entrada; consulta `accesos_portal` antes para no invitar a quien ya entra",
        "gating": "recepcion_invitar",
    },
    {
        "tipo": "reembolsar_egreso",
        "titulo": "Reembolsar egreso",
        "ejemplo": "Reembolsa el egreso EGR-2026-0007 por banco.",
        "payload": "codigo, banco_o_caja? (banco|caja), metodo?",
        "gating": "finanzas",
    },
    {
        "tipo": "anular_egreso",
        "titulo": "Anular egreso",
        "ejemplo": "Anula el egreso EGR-2026-0007: se capturó dos veces.",
        "payload": "codigo, motivo",
        "gating": "finanzas",
    },
    {
        "tipo": "anular_ingreso",
        "titulo": "Anular ingreso",
        "ejemplo": "Anula el ingreso ING-2026-0003: fue un error.",
        "payload": "codigo, motivo",
        "gating": "finanzas",
    },
    {
        "tipo": "emitir_factura",
        "titulo": "Emitir factura",
        "ejemplo": "Emite la factura FAC-2026-0012.",
        "payload": "codigo",
        "gating": "facturacion_emitir",
    },
    {
        "tipo": "cobrar_factura",
        "titulo": "Registrar cobro de factura",
        "ejemplo": "Registra un cobro de $3,000 a la factura FAC-2026-0012 por banco.",
        "payload": "codigo, monto, metodo?, banco_o_caja? (banco|caja), fecha?",
        "gating": "facturacion_cobrar",
    },
    {
        "tipo": "crear_factura",
        "titulo": "Crear factura (borrador)",
        "ejemplo": 'Registra la factura F-106 de MARKETING VEINTITRES GRADOS del 15/04/2026: "Bordado de mandiles proyecto Marriott Bonvoy" por $2,341.87.',
        "payload": "cliente_slug (nombre, cualquiera de sus razones sociales o RFC), concepto, monto_total (una sola cifra dictada = importe FINAL de pago, ya con IVA y retenciones) | monto_base (cuando dicen «+ IVA» = subtotal, los impuestos se suman encima) | items:[{descripcion, precio_unitario, cantidad?, descuento_porcentaje?, servicio?}], proyecto_slug?, fecha_emision?, fecha_vencimiento?, folio?, descuento_global_porcentaje?, notas?, terminos?, impuestos? (default|[nombres]). Nace en régimen «IVA y Retenciones».",
        "gating": "facturacion_crear",
    },
    {
        "tipo": "enviar_cotizacion",
        "titulo": "Enviar cotización",
        "ejemplo": "Marca como enviada la cotización COT-2026-0005.",
        "payload": "codigo, email?",
        "gating": "cotizaciones_enviar",
    },
    {
        "tipo": "aprobar_cotizacion",
        "titulo": "Aprobar cotización",
        "ejemplo": "Aprueba la cotización COT-2026-0005, la aprobó Juan Pérez.",
        "payload": "codigo, nombre, email?, referencia?",
        "gating": "cotizaciones_aprobar",
    },
    {
        "tipo": "rechazar_cotizacion",
        "titulo": "Rechazar cotización",
        "ejemplo": "Rechaza la cotización COT-2026-0005: el cliente eligió otra opción.",
        "payload": "codigo, motivo",
        "gating": "cotizaciones_rechazar",
    },
    {
        "tipo": "crear_cotizacion",
        "titulo": "Crear cotización (borrador)",
        "ejemplo": 'Cotiza a $noko-devs: "Branding completo" — diseño de logo 1 pieza $8,000 y manual de marca 1 pieza $4,000.',
        "payload": "cliente_slug, titulo, items:[{descripcion, precio_unitario, cantidad?, descuento_porcentaje?, servicio?}], proyecto_slug?, descuento_global_porcentaje?, notas?, terminos?, impuestos? (default|[nombres])",
        "gating": "cotizaciones_crear",
    },
    {
        "tipo": "capturar_traspaso",
        "titulo": "Traspaso entre cuentas (contabilidad)",
        "ejemplo": "Traspasa $2,000 de Stripe a banco.",
        "payload": "cuenta_origen, cuenta_destino, monto, descripcion?, fecha?",
        "gating": "contaduria_capturar",
    },
    {
        "tipo": "capturar_ajuste",
        "titulo": "Ajuste de saldo (contabilidad)",
        "ejemplo": "Ajusta el saldo de caja: súbelo $150 por una diferencia de captura.",
        "payload": "cuenta, direccion (sube|baja), monto, motivo, fecha?",
        "gating": "contaduria_capturar",
    },
    {
        "tipo": "enviar_correo",
        "titulo": "Enviar un correo (El Cartero)",
        "ejemplo": "Mándale un correo a $karikari avisando que su pedido está listo para recolección.",
        "payload": "tipo_plantilla (slug de cualquier plantilla activa; «generico» para texto libre), "
                   "cliente_slug? o email?, asunto?, mensaje?",
        "gating": "comunicacion",
    },
    {
        "tipo": "crear_plantilla_correo",
        "titulo": "Crear una plantilla de correo (nace apagada)",
        "ejemplo": "Hazme una plantilla de correo para avisar que el pedido está listo, "
                   "que salga de cobranza@learningcenter.mx.",
        "payload": "nombre, asunto?, cuerpo_html?, descripcion?, remitente_email?, remitente_nombre?",
        "gating": "comunicacion",
    },
    # ── El Checador (S-Chalan-Equipo-UX): el Chalán opera tu asistencia.
    # El actor es siempre quien dicta. Sin GPS (corre en el servidor) → las
    # checadas/visitas quedan sin ubicación; lo más útil es tiempo de proyecto
    # y pedir ajustes de jornada.
    {
        "tipo": "checador_iniciar_jornada",
        "titulo": "Checar entrada (jornada)",
        "ejemplo": "Chécame la entrada.",
        "payload": "(sin payload)",
        "gating": "checador",
    },
    {
        "tipo": "checador_cerrar_jornada",
        "titulo": "Checar salida (jornada)",
        "ejemplo": "Ya me voy, chécame la salida.",
        "payload": "(sin payload)",
        "gating": "checador",
    },
    {
        "tipo": "checador_registrar_tiempo_proyecto",
        "titulo": "Registrar tiempo de proyecto",
        "ejemplo": "Registra 2 horas en #lc-0001 hoy de 10:00 a 12:00.",
        "payload": "proyecto_slug, hora_inicio (HH:MM), hora_fin (HH:MM), fecha?, nota?",
        "gating": "checador",
    },
    {
        "tipo": "checador_iniciar_tiempo_proyecto",
        "titulo": "Iniciar cronómetro de proyecto",
        "ejemplo": "Arranca el cronómetro de #lc-0001.",
        "payload": "proyecto_slug",
        "gating": "checador",
    },
    {
        "tipo": "checador_detener_tiempo_proyecto",
        "titulo": "Detener cronómetro de proyecto",
        "ejemplo": "Detén el cronómetro del proyecto.",
        "payload": "(sin payload)",
        "gating": "checador",
    },
    {
        "tipo": "checador_registrar_visita",
        "titulo": "Registrar visita",
        "ejemplo": "Registra una visita a $karikari.",
        "payload": "cliente_slug? | proveedor_nombre? | tipo? (cliente|proveedor|otro), nota?",
        "gating": "checador",
    },
    {
        "tipo": "checador_solicitar_ajuste_jornada",
        "titulo": "Pedir ajuste de jornada",
        "ejemplo": "Pide ajustar mi jornada de ayer: entré a las 9:00 y salí a las 18:00, olvidé checar.",
        "payload": "fecha (YYYY-MM-DD), hora_entrada? (HH:MM), hora_salida? (HH:MM), motivo",
        "gating": "checador",
    },
    # ── Ola 1 CUI (S-Chalan-MCP-V1): huecos de "lo que se hace con clicks".
    # `archivar_*` es soft-delete REVERSIBLE (restaurar? lo revierte); el borrado
    # permanente sigue en COMANDOS_PROHIBIDOS.
    {
        "tipo": "duplicar_proyecto",
        "titulo": "Duplicar proyecto",
        "ejemplo": 'Duplica #lc-0001 como "Campaña 2".',
        "payload": "proyecto_slug, nombre? (del duplicado)",
        "gating": "proyectos_crear",
    },
    {
        "tipo": "quitar_producto_proyecto",
        "titulo": "Quitar producto de un proyecto",
        "ejemplo": "Quita las playeras de #lc-0001.",
        "payload": "proyecto_slug, producto (nombre del servicio) | producto_id (pk de la línea)",
        "gating": "proyectos_editar",
    },
    {
        # S-KPIs-V2 (2026-09-29). Lo mismo que La Gerencia → Ajustes → KPIs → Metas.
        "tipo": "fijar_meta_kpi",
        "titulo": "Fijar (o quitar) la meta de un KPI",
        "ejemplo": ('Ponle meta de 250 mil a los ingresos del mes. O: "meta de 40 horas a la semana '
                    'para @ana". O: "quítale la meta a los egresos del mes".'),
        "payload": ("kpi_slug (usa listar_kpis), valor (número > 0; con «menos es mejor» es un tope), "
                    "ambito? (despacho|persona|cliente, default despacho), usuario_email? (si persona), "
                    "cliente_slug? (si cliente), quitar? (bool: true borra la meta)."),
        "gating": "kpis",
    },
    {
        "tipo": "archivar_proyecto",
        "titulo": "Archivar (o restaurar) proyecto",
        "ejemplo": 'Archiva #lc-0001. O: "restaura #lc-0001".',
        "payload": "proyecto_slug, restaurar? (bool: true = desarchiva). Reversible; NO borra.",
        "gating": "proyectos_archivar",
    },
    {
        "tipo": "archivar_cliente",
        "titulo": "Archivar (o reactivar) cliente",
        "ejemplo": "Archiva a $karikari. O: \"reactiva a $karikari\".",
        "payload": "cliente_slug, restaurar? (bool: true = reactiva). Reversible; NO borra.",
        "gating": "cartera",
    },
    {
        "tipo": "archivar_tarea",
        "titulo": "Archivar (o desarchivar) tarea",
        "ejemplo": "Archiva la tarea 42.",
        "payload": "tarea_id (acepta @accion_N), restaurar? (bool). Reversible; NO borra.",
    },
    {
        "tipo": "cambiar_estado_mandado",
        "titulo": "Cambiar estado de un mandado (entrega/recolección)",
        "ejemplo": 'Marca en camino el mandado de la tarea 87. O: "márcalo entregado", "cancélalo: dirección equivocada".',
        "payload": "tarea_id (la entrega/recolección), estado (en_camino|entregado|cancelado), motivo? (al cancelar)",
    },
    {
        "tipo": "duplicar_cotizacion",
        "titulo": "Duplicar cotización",
        "ejemplo": "Duplica la cotización COT-2026-0005.",
        "payload": "codigo",
        "gating": "cotizaciones_crear",
    },
    {
        "tipo": "generar_factura_anticipo",
        "titulo": "Generar la factura del anticipo",
        "ejemplo": "Genera la factura del anticipo de COT-2026-0005.",
        "payload": "codigo (cotización aprobada con anticipo configurado)",
        "gating": "facturacion_crear",
    },
    # ── Sprint de pendientes 2026-09-28: los 8 comandos de la rama de julio
    # (Olas 2 y 3 CUI, nunca mergeados), rehechos sobre el código de hoy.
    # Facturación: facturar una cotización, cancelar, duplicar y ligar.
    {
        "tipo": "crear_factura_desde_cotizacion",
        "titulo": "Facturar una cotización",
        "ejemplo": "Genera la factura de la cotización COT-2026-0005.",
        "payload": "codigo (de la cotización; copia sus líneas en una factura borrador, NO es CFDI)",
        "gating": "facturacion_crear",
    },
    {
        "tipo": "cancelar_factura",
        "titulo": "Cancelar factura",
        "ejemplo": "Cancela la factura F-106: se capturó dos veces.",
        "payload": ("codigo (FAC-… o folio F-###), motivo. Una factura con cobros NO "
                    "se cancela por aquí: primero se anulan sus ingresos"),
        "gating": "facturacion_cancelar",
    },
    {
        "tipo": "duplicar_factura",
        "titulo": "Duplicar factura",
        "ejemplo": "Duplica la factura F-106.",
        "payload": "codigo (FAC-… o folio F-###)",
        "gating": "facturacion_crear",
    },
    {
        "tipo": "ligar_factura_proyecto",
        "titulo": "Ligar una factura a un proyecto",
        "ejemplo": "Liga la factura F-106 al proyecto LC-0044.",
        "payload": "codigo (FAC-… o folio F-###), proyecto_slug (slug, código LC-NNNN o @accion_N)",
        "gating": "facturacion_crear",
    },
    # Anular del ciclo comercial-contable (los crear_* ya existen).
    {
        "tipo": "anular_cotizacion",
        "titulo": "Anular cotización",
        "ejemplo": "Anula la cotización COT-2026-0005: el cliente ya no la quiere.",
        "payload": "codigo (COT-AAAA-NNNN), motivo",
        "gating": "cotizaciones_anular",
    },
    {
        "tipo": "anular_asiento",
        "titulo": "Anular movimiento contable",
        "ejemplo": "Anula el movimiento AST-2026-0012: se capturó dos veces.",
        "payload": ("codigo (AST-AAAA-NNNN), motivo. Sólo movimientos capturados a "
                    "mano; los automáticos se corrigen desde su documento de origen"),
        "gating": "contaduria_anular",
    },
    # Editar el Catálogo (contrapartes de crear_proveedor / crear_variacion).
    {
        "tipo": "actualizar_proveedor",
        "titulo": "Editar proveedor",
        "ejemplo": "Cambia el teléfono de Telas del Norte a 555-9090.",
        "payload": ("proveedor (su nombre actual), y sólo lo que cambia: "
                    "razon_social_nueva? (si lo renombran), nombre_contacto?, email_contacto?, "
                    "telefono?, rfc?, direccion?, direccion_fiscal?, notas?. Al cambiar la "
                    "dirección, el pin del mapa se reubica solo (salvo que lo hayan puesto "
                    "a mano)"),
        "gating": "catalogo_proveedores",
    },
    {
        "tipo": "actualizar_variacion",
        "titulo": "Editar variación de un producto",
        "ejemplo": 'Sube el costo de la variación "Talla M" de la Playera a 90.',
        "payload": ("variacion_id | (servicio + variacion), y sólo lo que cambia: "
                    "nombre_nuevo?, costo?, impresion_activa?, impresion_costo?, "
                    "impresion_descripcion?, descripcion?, disponible?"),
        "gating": "catalogo_editar",
    },
    {
        "tipo": "crear_automatizacion",
        "titulo": "Crear una automatización nueva",
        "ejemplo": ("Arma una automatización que revise el buzón de contratos y "
                    "los mande al archivo."),
        "payload": ("nombre + plantilla (buzon_a_despacho | programado_a_despacho "
                    "| webhook_a_despacho) + params; o nombre + nodos + conexiones "
                    "para armarla libre. Nace APAGADA en los dos casos."),
        "gating": "automatizacion",
    },
    {
        "tipo": "activar_automatizacion",
        "titulo": "Prender una automatización",
        "ejemplo": "Prende la automatización de las facturas por correo.",
        "payload": "flujo_id (o nombre)",
        "gating": "automatizacion",
    },
    {
        "tipo": "desactivar_automatizacion",
        "titulo": "Apagar una automatización",
        "ejemplo": "Apaga el aviso automático de cobranza.",
        "payload": "flujo_id (o nombre)",
        "gating": "automatizacion",
    },
    {
        "tipo": "borrar_automatizacion",
        "titulo": "Quitar una automatización",
        "ejemplo": "Quita la automatización de prueba.",
        "payload": "flujo_id (o nombre)",
        "gating": "automatizacion",
    },
    {
        "tipo": "generar_pdf_cotizacion",
        "titulo": "Armar el PDF de una cotización",
        "ejemplo": "Genera el PDF de la COT-2026-0044.",
        "payload": "codigo",
        "gating": "cotizaciones_crear",
    },
    {
        "tipo": "archivar_documento",
        "titulo": "Mandar un documento al archivo",
        "ejemplo": "Archiva la cotización COT-2026-0044.",
        "payload": "codigo",
        "gating": "papeleo_subir",
    },
    {
        "tipo": "convertir_a_pdf",
        "titulo": "Convertir un Word o Excel a PDF",
        "ejemplo": "Convierte a PDF el archivo que subió el proveedor.",
        "payload": "archivo (clave), nombre",
        "gating": "cotizaciones_crear",
    },
    {
        # Sep28: los anexos de la cotización. En el chat no se sube un archivo,
        # pero sí se trae uno que ya está en el archivo del papeleo.
        "tipo": "anexar_a_cotizacion",
        "titulo": "Anexar un documento del papeleo a una cotización",
        "ejemplo": "Anéxale a la COT-2026-0044 la ficha técnica del papeleo #45.",
        "payload": "codigo, documento_id (el número que da buscar_papeleo)",
        "gating": "cotizaciones_anexar",
    },
    {
        # La Caja: el link para que el cliente pague en línea (Stripe/MercadoPago).
        "tipo": "crear_link_pago",
        "titulo": "Crear un link de pago en línea",
        "ejemplo": ("Hazme el link de pago de la factura F120. O: «link de pago del anticipo de la "
                    "COT-2026-0044». O: «cóbrale a Optimist $3,500 de muestras con link»."),
        "payload": ("factura (código o folio) | cotizacion (código, para su anticipo) | "
                    "cliente_slug o proyecto_slug + monto + concepto (monto libre, IVA incluido); "
                    "enviar_correo? (true = se lo manda al correo del cliente)"),
        "gating": "caja_crear_link",
    },
]
# Mapa de gating → helper de permisos. "abierto" = todos los roles del Taller.
def _gating_checks():
    from lib import permisos
    return {
        "abierto": lambda u: True,
        # S-KPIs-V2: poner/quitar metas de KPI (lo mismo que La Gerencia → KPIs).
        "kpis": permisos.puede_configurar_kpis,
        # S-Chalan-Barrido: gating granular para crear entidades.
        # S-Deuda-Permisos: antes "admin" → `es_admin` (por rol). Los mismos
        # permisos que en pantalla: crear y duplicar, `proyectos.crear`; asignar,
        # `proyectos.asignar`; actualizar, `proyectos.editar` (y si trae un
        # `estado`, el ejecutor pide además `proyectos.cambiar_estado`);
        # archivar, `proyectos.archivar`.
        "proyectos_crear": permisos.puede_crear_proyecto,
        "proyectos_asignar": permisos.puede_asignar_proyecto,
        "proyectos_editar": permisos.puede_gestionar_proyectos,
        "proyectos_archivar": permisos.puede_archivar_proyecto,
        "cartera": permisos.puede_editar_cartera,
        "catalogo": permisos.puede_crear_catalogo,
        # LC #153: editar productos del Catálogo (además de crear).
        "catalogo_editar": permisos.puede_editar_catalogo,
        # La ficha del proveedor se edita con `catalogo.gestionar_categorias`
        # en pantalla; dictando se pide lo mismo.
        "catalogo_proveedores": permisos.puede_editar_proveedores,
        "finanzas": permisos.puede_ver_finanzas,
        "facturacion_emitir": permisos.puede_emitir_facturacion,
        # LC 2026-07-25: editar/sobreescribir facturas en borrador.
        "facturacion_editar": permisos.puede_editar_facturacion,
        "facturacion_cobrar": permisos.puede_cobrar_facturacion,
        "facturacion_crear": permisos.puede_crear_facturacion,
        "facturacion_cancelar": permisos.puede_cancelar_facturacion,
        "cotizaciones_anular": permisos.puede_anular_cotizaciones,
        "contaduria_anular": permisos.puede_anular_contaduria,
        "cotizaciones_enviar": permisos.puede_enviar_cotizaciones,
        "cotizaciones_aprobar": permisos.puede_aprobar_cotizaciones,
        "cotizaciones_rechazar": permisos.puede_rechazar_cotizaciones,
        "cotizaciones_crear": permisos.puede_crear_cotizaciones,
        "contaduria_capturar": permisos.puede_capturar_contaduria,
        # V6 Bloque 7B: correo a clientes — permiso granular (comunicacion).
        "comunicacion": permisos.puede_enviar_correo,
        # S-Chalan-Equipo-UX: acciones del Checador (jornada/tiempo/visitas).
        "checador": permisos.puede_checar,
        # Prender o apagar una automatización es tocar la voz del
        # despacho: un flujo activo le escribe a clientes.
        "automatizacion": permisos.puede_acceder_ajustes,
        # Mandar un documento al archivo del papeleo.
        "papeleo_subir": permisos.puede_subir_papeleo,
        # Anexar a una cotización un documento del papeleo: cambia el PDF que ve
        # el cliente (editar cotizaciones) Y lee el archivo (ver papeleo). Con
        # uno solo no alcanza — el ejecutor pide los dos también.
        "cotizaciones_anexar": lambda u: (permisos.puede_editar_cotizaciones(u)
                                          and permisos.puede_ver_papeleo(u)),
        # La Recepción: mandarle a un contacto su invitación al portal.
        "recepcion_invitar": permisos.puede_invitar_portal,
        # La Caja: generar (y mandar) un link de pago en línea.
        "caja_crear_link": permisos.puede_crear_link_caja,
    }


def comandos_para(usuario) -> list[dict]:
    """Comandos del Dictado que el usuario puede ejecutar según su rol.

    El prompt enumera solo lo permitido (regla de seguridad #2); el ejecutor
    re-chequea el permiso al aplicar (defensa en profundidad)."""
    checks = _gating_checks()
    out = []
    for c in COMANDOS_DICTADO:
        fn = checks.get(c.get("gating", "abierto"))
        if fn is None or fn(usuario):
            out.append(c)
    return out

# Acciones que el Chalán nunca puede ejecutar, aunque el LLM las proponga.
# El service `interpretar()` las filtra en `TIPOS_PROHIBIDOS` antes de
# persistir; aquí se documentan para la UI.
COMANDOS_PROHIBIDOS: list[dict] = [
    {
        "tipo": "modificar_ajustes",
        "razon": "Las credenciales (La Bóveda) solo se editan desde Los Ajustes.",
    },
    {
        "tipo": "modificar_catalogo",
        "razon": ("El Chalán crea productos, variaciones y proveedores y edita campos "
                  "puntuales; borrar, archivar o reorganizar el Catálogo se hace en su pantalla."),
    },
    {
        "tipo": "modificar_tasas",
        "razon": "Las tasas impositivas requieren validación contable manual.",
    },
    {
        "tipo": "modificar_centro_costo",
        "razon": "Los centros de costo los administra La Gerencia.",
    },
    {
        "tipo": "modificar_permisos",
        "razon": "Solo super_admin asigna permisos desde El Directorio.",
    },
    {
        "tipo": "operar_nomina",
        "razon": ("Calcular, cerrar y pagar la nómina, y capturar sueldos o préstamos, se hace con "
                  "los botones de la pantalla Nómina; El Chalán sólo la consulta."),
    },
    {
        "tipo": "eliminar_entidad",
        "razon": "El dictado nunca borra — soft-delete o anulación se hacen desde su módulo.",
    },
    {
        "tipo": "timbrar_cfdi",
        "razon": "El Despacho no timbra; el contador externo emite el CFDI aparte.",
    },
    {
        "tipo": "cancelar_factura_cobrada",
        "razon": "Una factura con cobros no se cancela; primero se anula el ingreso.",
    },
]


# S-Chalan-Chat-V1: el Chat del Taller (El Chalán, ruta /chalan/) además de
# proponer las acciones de arriba, puede CONSULTAR datos en solo-lectura vía
# herramientas vetadas. Aquí se documentan para la UI de Los Chalanes.
CONSULTAS_CHAT: list[dict] = [
    {"nombre": "listar_kpis / consultar_kpi", "que": "Indicadores del tablero (según el rol)."},
    {"nombre": "mi_tablero_kpis", "que": "Lo que la persona ve en «Tu tablero» del Inicio: cada KPI con su valor, su semáforo y su meta. Pregunta: «¿cómo va mi tablero?»."},
    {"nombre": "metas_kpi", "que": "Las metas de KPIs (del despacho, de una persona o de un cliente) y cómo van hoy: cumplida, en camino, en riesgo o se pasó, medidas proporcional al periodo. Pregunta: «¿qué metas van en riesgo?» o «¿cómo va la meta de ingresos?»."},
    {"nombre": "configuracion_kpi", "que": "Cómo está configurado un KPI en La Gerencia: prendido o apagado, hacia dónde es mejor, umbrales, quién lo ve, sus metas y en qué tableros de rol está (requiere permiso de KPIs). Pregunta: «¿cómo está configurado el KPI de cuentas por cobrar?»."},
    {"nombre": "Constructor de KPIs (La Gerencia)", "que": "Armar un KPI nuevo sin programar (qué contar o sumar, condiciones, periodo, reparto por persona/cliente, porcentajes) NO se hace por chat: es la pantalla La Gerencia → KPIs → Constructor. Ahí El Chalán llena el formulario a partir de una frase («qué porcentaje de las tareas se cierra a tiempo, por persona»). Para una métrica al vuelo en el chat usa consultar_metrica."},
    {"nombre": "fijar_meta_kpi (acción)", "que": "Poner o quitar la meta de un KPI por chat, con confirmación: «ponle meta de 250 mil a los ingresos del mes» (requiere permiso de KPIs). El catálogo, los tableros por rol y los umbrales se configuran en La Gerencia → Ajustes → KPIs; El Chalán sólo los consulta."},
    {"nombre": "consultar_metrica", "que": "Conteos/sumas acotadas (proyectos, tareas, clientes, ingresos/egresos)."},
    {"nombre": "buscar", "que": "Búsqueda libre por texto en proyectos, clientes, facturas y cotizaciones."},
    {"nombre": "buscar_catalogo", "que": "Busca productos y proveedores del Catálogo por nombre (precio, costo, margen, quién los surte). Requiere permiso de Productos. Pregunta: «busca el producto Playera» o «¿qué productos surte Telas del Norte?»."},
    {"nombre": "buscar_proveedor", "que": "Ficha completa de un proveedor: contacto, qué surte con precios y costos, en qué proyectos anda, cuánto se le debe y qué se le ha pagado (el dinero, sólo con permiso de finanzas). Pregunta: «háblame de Simil Cuero Plymouth» o «¿cuánto le debemos a Telas del Norte?»."},
    {"nombre": "detalle_proyecto", "que": "Estatus de un proyecto por código LC-NNNN o nombre."},
    {"nombre": "tareas_de_proyecto / mis_tareas / detalle_tarea", "que": "Tareas de un proyecto, tus tareas abiertas, o el detalle de una."},
    {"nombre": "tareas_de_producto", "que": "Las tareas de un producto DENTRO de un proyecto (las que se crean desde su tarjeta). Pregunta: «¿qué falta de las playeras del LC-0044?»."},
    {"nombre": "quien_esta_en_linea", "que": "Quién del equipo está conectado ahora (en línea = últimos 5 min, ausente = 5-30), en qué pantalla anda cada uno y desde qué aparato, y cuándo fue la última vez de los que se fueron. Pregunta: «¿quién está en línea?», «¿qué está haciendo Jorge?»."},
    {"nombre": "historial_de_actividad", "que": "Qué hizo alguien en un día: a qué hora entró y salió, qué pantallas abrió, qué guardó y cuánto tiempo estuvo activo. Sin persona es el tuyo; el de otro pide el permiso de ver el historial del equipo (dueños). Se guarda un año. Pregunta: «¿qué hice ayer?», «¿qué hizo Jorge el lunes 28?», «¿a qué hora entró Ana hoy?»."},
    {"nombre": "detalle_cliente", "que": "Datos de un cliente (requiere permiso de Clientes)."},
    {"nombre": "listar_plantillas_correo", "que": "Qué plantillas de correo hay listas para mandar y de qué dirección sale cada una. Requiere permiso de Comunicación. Pregunta: «¿qué correos puedo mandar?»."},
    {"nombre": "detalle_factura / detalle_cotizacion / detalle_ingreso", "que": "Estatus por código (requiere permiso). La cotización dice además qué anexos lleva pegados al final del PDF. Pregunta: «¿la COT-2026-0044 ya lleva la ficha técnica?»."},
    {"nombre": "buscar_papeleo / detalle_papeleo / papeleo_de", "que": "Busca en el archivo del papeleo por lo que dicen los documentos adentro, lee uno, o dice qué papeleo tiene un cliente, proyecto o proveedor (requiere permiso de Papeleo). Para anexar uno a una cotización se propone `anexar_a_cotizacion` con su número. Pregunta: «busca la garantía del termo» o «¿qué papeleo tiene Optimist?»."},
    {"nombre": "Papeleo · unir y convertir", "que": "Unir varios documentos del papeleo en un solo PDF NO se pide por chat: es el botón «Unir en un PDF» de la pantalla del Papeleo (marcas las tarjetas). Convertir Word/Excel tampoco hace falta pedirlo: al subir al Papeleo o anexar a una cotización se convierten a PDF solos. El aviso de papeleo nuevo y el ligado automático corren solos (se prenden en Gerencia → Papeleo)."},
    {"nombre": "links_de_pago / pagos_recientes", "que": "La Caja: los links de pago en línea (Stripe / MercadoPago) —de qué factura, anticipo o monto libre, si siguen vigentes y su URL— y los pagos que llegaron: cuáles se registraron solos y cuáles quedaron por revisar y por qué (requiere permiso de La Caja). Pregunta: «¿qué pagos llegaron en línea?», «¿hay pagos por revisar?», «dame el link de pago de la F120». Para hacer uno nuevo, El Chalán propone `crear_link_pago` y tú confirmas; registrar un pago que no cuadró NO se pide por chat: es el botón «Registrar» de La Caja."},
    {"nombre": "contaduria_saldo_cuenta / contaduria_balance", "que": "Saldos contables y balance (requiere permiso de Contaduría)."},
    {"nombre": "contaduria_carga", "que": "Cómo quedó la última carga contable y si cuadró («¿cuadró la carga contable?»). Subirla es en pantalla: Contaduría → Carga contable (requiere permiso de carga contable)."},
    {"nombre": "proximos_eventos", "que": "Entregas y tareas con fecha en los próximos días."},
    {"nombre": "mi_jornada_hoy / mis_horas_semana", "que": "Tu jornada de hoy (entrada/salida/retardo; con el Checador por actividad, también tu última actividad y lo que llevas) y tus horas de los últimos 7 días (El Checador)."},
    {"nombre": "nomina_quincena", "que": "La Nómina de una quincena: si está abierta, calculada o cerrada, el total a pagar, sueldos, bonos y deducciones, cuántos recibos van pagados y el neto, faltas y retardos de cada quien (requiere permiso de Nómina). Pregunta: «¿cuánto es la nómina de esta quincena?» o «¿ya se pagó la nómina?»."},
    {"nombre": "formato_documentos", "que": "Cómo están configurados los PDF: quién los arma, la hoja, el logotipo, la letra y los colores, qué datos del despacho hay capturados y qué partes de cada documento van apagadas (requiere permiso de Documentos). Pregunta: «¿cómo están configuradas las cotizaciones en PDF?» o «¿qué letra usan los documentos?»."},
    {"nombre": "enlace_documento", "que": "El enlace al PDF de un documento: cotización, factura comercial, recibo de pago, comprobante de reembolso, remisión, orden de trabajo o estado de cuenta (requiere el permiso de ese módulo). Pregunta: «pásame el PDF de la factura F12», «el recibo del ingreso ING-2026-0031», «la remisión del proyecto LC-0042» o «el estado de cuenta de Heladería Sur»."},
    {"nombre": "ordenes_de_compra", "que": "Las órdenes de compra a proveedores: a quién, de qué proyecto, si ya se mandó o se recibió, para cuándo y el total (requiere permiso de Compras). Pregunta: «¿qué órdenes de compra siguen sin recibirse?» o «¿qué le pedimos a Crea Blanks?»."},
    {"nombre": "Compras · crear o cambiar una orden", "que": "Crear, editar, marcar enviada o recibida y cancelar una orden de compra NO se pide por chat: es Finanzas → Compras (o «+ Orden de compra» en el proyecto)."},
    {"nombre": "Documentos · cambiar el formato", "que": "Cambiar el logotipo, los colores, la letra, los datos del despacho o lo que lleva cada documento NO se pide por chat: es La Gerencia → Ajustes → Documentos, con vista previa, PDF de prueba y un historial para volver atrás."},
    {"nombre": "mi_recibo", "que": "Tu recibo de nómina de una quincena ya cerrada: sueldo, conceptos, neto, si ya se depositó y el enlace al PDF. Sólo el tuyo; cualquiera lo puede pedir. Pregunta: «¿cuánto me pagaron la quincena pasada?»."},
    {"nombre": "Nómina · calcular, cerrar, pagar", "que": "Calcular o recalcular una quincena, cerrarla, marcar un recibo pagado y capturar sueldos o préstamos NO se pide por chat: son botones de la pantalla Nómina (Finanzas → Nómina). El Chalán sólo la lee."},
    {"nombre": "resumen del calendario", "que": "En la página de Calendario, el botón '🤖 Resumir con El Chalán' arma un resumen ejecutivo de tus próximas entregas y tareas (qué viene, qué urge)."},
    {"nombre": "gasto_ia", "que": "Costo, llamadas y tokens de IA por proveedor."},
    {"nombre": "resumen_finanzas", "que": "Cómo va el negocio en dinero: ingresos/egresos/utilidad del mes, margen y saldos (requiere permiso de Finanzas). Pregunta informal: «¿cómo vamos de finanzas?»."},
    {"nombre": "resumen_cobranza", "que": "Cómo va la cobranza: CxC total, vencido por antigüedad y top deudores (requiere permiso de Finanzas). Pregunta: «¿cómo va la cobranza?»."},
    {"nombre": "resumen_ventas", "que": "Cómo van las ventas: cotizaciones, conversión y pipeline de proyectos (requiere permiso de Cotizaciones). Pregunta: «¿qué opinas de las ventas este mes?»."},
    {"nombre": "resumen_margenes / resumen_rentabilidad", "que": "Cuánto dejó de verdad cada proyecto: vendido, costo real de materiales y procesos, utilidad y margen, más cuáles están debajo del margen sano o en pérdida (requiere permiso de Finanzas). Pregunta: «¿en qué proyectos estamos perdiendo dinero?»."},
    {"nombre": "rentabilidad_proyecto", "que": "La cuenta de UN proyecto: ingreso, costo, utilidad, margen y horas de mano de obra (requiere permiso de Finanzas). Pregunta: «¿cuánto dejó el proyecto de las gorras?»."},
    {"nombre": "resumen_perdidos", "que": "Lo que se perdió: cotizaciones caídas y su monto, proyectos cancelados con su motivo, propuestas enfriadas sin respuesta y trabajos que se ganaron pero dejaron pérdida (requiere permiso de Cotizaciones). Pregunta: «¿por qué estamos perdiendo trabajos?»."},
    {"nombre": "resumen_clientes", "que": "Quién deja más dinero, quién debe más, quién dejó de comprar y el ticket promedio (requiere permiso de Clientes). Pregunta: «¿cuáles son mis mejores clientes?»."},
    {"nombre": "cfdi_pendientes", "que": "Los CFDI que llegaron por correo y esperan que alguien decida: de quién son, por cuánto, por qué no se ligaron solos, qué proveedor o factura parece ser y si ya hay un egreso que casa (requiere permiso de Finanzas). Pregunta: «¿qué facturas de proveedores faltan por registrar?». Para resolverlos, El Chalán propone `registrar_egreso_desde_cfdi` o `ligar_cfdi_a_factura` y tú confirmas."},
    {"nombre": "accesos_portal", "que": "Quién de un cliente puede entrar al portal de clientes (La Recepción) y cuándo entró por última vez, y qué contactos con correo todavía no tienen acceso (requiere permiso del portal). Pregunta: «¿quién tiene acceso al portal de Optimist?». Para dar acceso, El Chalán propone `invitar_portal` y tú confirmas; revocar, copiar o cambiar su enlace se hace en la ficha del cliente. El portal mismo no tiene Chalán para platicar."},
    {"nombre": "documentos_del_cliente", "que": "La papelería que entregan los clientes por el portal —comprobantes de pago, constancia de situación fiscal, acta constitutiva, poderes, identificaciones—: qué le falta a un cliente de lo que se pide, qué subió, si ya se revisó y lo que El Chalán leyó de su constancia (RFC, régimen, CP y si está vigente). Sin cliente, lo que está por revisar en todos (requiere permiso de documentos del portal). Preguntas: «¿qué documentos le faltan a Optimist?», «¿hay comprobantes de pago por revisar?», «¿la constancia de Kari Kari está vigente?». Revisar, rechazar y aplicar la constancia a la ficha se hace en la ficha del cliente, no por chat."},
    {"nombre": "resumen_proveedores", "que": "A quién se le compra más, cuánto se le debe y qué egresos quedaron sin proveedor (requiere permiso de Finanzas). Pregunta: «¿a quién le debemos más?»."},
    {"nombre": "resumen_equipo", "que": "Carga y cumplimiento: tareas pendientes y atrasadas por persona, y horas de la semana — sólo de la gente que tú puedes ver. Pregunta: «¿quién está saturado?» o «¿qué se está entregando tarde?»."},
    {"nombre": "resumen_ia", "que": "Cuánto cuestan Los Chalanes en 30 días, repartido por Chalán, y qué tan seguido fallan los dictados (requiere permiso de Finanzas). Pregunta: «¿cuánto llevamos gastado en IA?»."},
    {"nombre": "kpis_a_mirar_hoy", "que": "Los pocos indicadores que HOY merecen atención —los que están en alerta, se salieron de lo normal o cambiaron fuerte— con el porqué de cada uno. Pregunta: «¿qué debo ver hoy?» o «¿cómo vamos?»."},
    {"nombre": "serie_kpi / comparar_kpi", "que": "Cómo viene un indicador en el tiempo y cuánto cambió contra el periodo anterior. Pregunta: «¿cómo va la utilidad contra el mes pasado?»."},
    {"nombre": "anomalias_kpi", "que": "Qué indicadores se salieron de su comportamiento normal, comparando cada uno contra su propia historia. Pregunta: «¿algo raro esta semana?»."},
    {"nombre": "metas_sugeridas", "que": "Metas realistas para los indicadores que no tienen una, calculadas con lo que de verdad se ha hecho (requiere permiso de Finanzas). Pregunta: «¿qué meta me pongo de ingresos?»."},
    {"nombre": "sugerir_runner", "que": "A qué repartidor conviene darle una entrega y por qué: jornada, pendientes, distancia, si le queda de paso y compromisos con hora. Pregunta: «¿a quién le doy la entrega de las gorras?»."},
    {"nombre": "ruta_del_dia", "que": "Tu vuelta de hoy. Si alguien ya te planeó la ruta, sale ésa —con las citas y las horas estimadas—; si no, se ordenan al vuelo tus mandados abiertos por cercanía. Pregunta: «¿cuál es mi ruta?»."},
    {"nombre": "rutas_planeadas", "que": "El reparto planeado de un día: quién lleva qué, en qué orden, con la cita y la llegada estimada. Requiere permiso de rutas; un runner sólo ve la suya. Pregunta: «¿cómo quedó el reparto de mañana?»."},
    {"nombre": "El Análisis", "que": "La pantalla «El Análisis» del Taller junta los nueve temas con sus cifras exactas y la lectura del Chalán. Se actualiza sola cada mañana y tiene botón «Analizar ahora»."},
    {"nombre": "estado_servidor / specs_servidor", "que": "CPU, memoria, disco, containers, specs (todos los roles)."},
    {"nombre": "ultima_limpieza", "que": "Cuándo se soltó por última vez el caché, la RAM y el disco del servidor, quién lo pidió y qué liberó (todos los roles). Pregunta: «¿cuándo se limpió el servidor?». Correrla NO se pide por chat: es el botón «🧹 Limpiar ahora» de El Site o de la pared del NUC."},
    {"nombre": "📎 imagen", "que": "Adjunta una foto (recibo, ticket) y el Chalán la lee — si el Chalán activo tiene visión."},
]

BANNER_CHAT = (
    "El Chat (El Chalán) consulta estatus en solo-lectura mediante herramientas "
    "vetadas y propone acciones (las de arriba) que tú confirmas. Nunca ejecuta "
    "nada sin confirmación ni responde fuera del contexto del Taller."
)

# S-Chalan-Agente F1: El Chalán es un agente con tool-use nativo + El Relevo
# (ruteo activo al mejor modelo). Texto único para la UI de Gerencia y Taller.
BANNER_RELEVO = (
    "El Chalán es un AGENTE: usa function-calling nativo del proveedor para "
    "consultar datos y encadenar varios pasos por sí mismo antes de responder "
    "(más confiable que el modo anterior). EL RELEVO rutea el pensamiento al "
    "mejor modelo: usa el Chalán rápido (estación «taller_chat») para datos "
    "simples y escala solo al Chalán potente (estación «taller_chat_profundo») "
    "cuando la tarea pide analizar, comparar, planear o redactar. Configura "
    "ambas estaciones en El Cuadro. Las escrituras siguen pasando por "
    "confirmación humana — el agente nunca aplica nada solo."
)


__all__ = [
    "COMANDOS_DICTADO",
    "COMANDOS_PROHIBIDOS",
    "REFERENCIAS_ENTRE_ACCIONES",
    "IDENTIFICAR_CLIENTE",
    "CONSULTAS_CHAT",
    "BANNER_CHAT",
    "BANNER_RELEVO",
    "comandos_para",
]
