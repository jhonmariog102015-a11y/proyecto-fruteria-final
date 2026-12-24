# ==============================================================================
# principal/views/operacion.py
# Herramientas de trabajo diario del panel:
#   - Caja:       cobro en mostrador (sección «Caja» del panel, static/js/panel/caja.js).
#                 Cada cobro trae una referencia (ref_caja): si la misma venta llega dos
#                 veces (reintento sin conexión, doble clic) se devuelve la que ya existe.
#   - Impresión:  habladores (etiquetas de precio) y cierre del día (pantalla, PDF y Excel).
# Reutiliza la lógica de stock de views/ventas.py (descuento por lotes).
# ==============================================================================

import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from io import BytesIO

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_POST

from ..models import DetalleVenta, Merma, Producto, Venta
from ..permisos import descuento_maximo, nivel_finanzas, personal_requerido
from ..servicios.numeros import fila_segura, pesos, es_id, MAX_PESOS, decimal_finito, nombre_medio_pago
from .ventas import _guardar_detalles_venta, _sincronizar_stock_venta

logger = logging.getLogger('principal.operacion')

# (valor que se guarda en la venta, texto corto del botón en la caja)
MEDIOS_PAGO_CAJA = (
    ('Efectivo', 'Efectivo'),
    ('Nequi', 'Nequi'),
    ('Daviplata', 'Daviplata'),
    ('Tarjeta Débito/Crédito', 'Tarjeta'),
    ('Transferencia Bancaria', 'Transferencia'),
)
MEDIOS_PAGO = tuple(valor for valor, _ in MEDIOS_PAGO_CAJA)
ORIGEN_CAJA = 'Tienda Física'
MAX_LINEAS_CAJA = 80
MAX_CANTIDAD_LINEA = Decimal('9999')
MAX_HABLADORES = 120
MAX_RAPIDOS_CAJA = 12
# Una venta guardada sin conexión conserva la hora en que se cobró, si llega dentro de este plazo.
MAX_RETRASO_VENTA_SIN_CONEXION = timedelta(days=3)
PATRON_REF_CAJA = re.compile(r'^[A-Za-z0-9_-]{8,40}$')


def _error(mensaje, estado=400):
    return JsonResponse({'ok': False, 'error': mensaje}, status=estado)


def _leer_json(request):
    try:
        datos = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return datos if isinstance(datos, dict) else None


def _dec(valor, defecto=Decimal('0')):
    return decimal_finito(str(valor if valor is not None else '').replace(',', '.'), defecto)


def _inicio_dia(fecha):
    return timezone.make_aware(datetime.combine(fecha, datetime.min.time()))


def _fecha_pedida(request):
    """Día del parámetro ?fecha=AAAA-MM-DD (hoy si falta o no es válido)."""
    hoy = timezone.localdate()
    try:
        fecha = datetime.strptime(request.GET.get('fecha', ''), '%Y-%m-%d').date()
    except ValueError:
        return hoy
    # Años como 0001 o 9999 desbordan los cálculos de fechas (error 500).
    return fecha if datetime(2000, 1, 1).date() <= fecha <= hoy else hoy


def mas_vendidos_ids(dias=30, limite=MAX_RAPIDOS_CAJA):
    """Productos más vendidos (por cantidad) de los últimos días: botones rápidos de la caja."""
    desde = _inicio_dia(timezone.localdate() - timedelta(days=dias))
    return list(
        DetalleVenta.objects.filter(
            venta__estado_venta='Completada', venta__fecha_venta__gte=desde, producto__isnull=False,
        ).values('producto_id').annotate(total=Sum('cantidad')).order_by('-total')
        .values_list('producto_id', flat=True)[:limite]
    )


# ------------------------------------------------------------------------------
# Caja
# ------------------------------------------------------------------------------
def _respuesta_venta(venta, avisos=(), repetida=False):
    total = venta.total_neto or Decimal('0')
    recibido = venta.efectivo_recibido or Decimal('0')
    # En pesos enteros: con un total de $4.434,5 y «Exacto» ($4.435) no se anuncia un cambio de $1.
    cambio = ((recibido - total) if (venta.medio_pago == 'Efectivo' and recibido) else Decimal('0')).quantize(Decimal('1'), rounding=ROUND_DOWN)
    datos = {
        'ok': True,
        'id_venta': venta.id_venta,
        'codigo': f'VTA-{venta.id_venta}',
        'ref_caja': venta.ref_caja,
        'total': float(total),
        'cambio': float(max(cambio, Decimal('0'))),
        'avisos': list(avisos),
        'recibo_url': reverse('dashboard_recibo_venta', args=[venta.id_venta]),
    }
    if repetida:
        datos['repetida'] = True
    return JsonResponse(datos)


def _precio_cobrado(prod, precio_enviado, sin_conexion):
    """
    Precio de la línea. Siempre el de la base, salvo en una venta hecha SIN CONEXIÓN (ref_caja y
    hora de cobro pasada) que trae el precio con que se cobró: si es el precio normal o el
    anterior del producto, se respeta, para que no cambie de precio ni se rechace si el precio se
    actualizó antes de que se enviara. El precio de oferta solo vale si la oferta está vigente.
    Un precio inventado se ignora. La rebaja frente al precio actual cuenta dentro del tope de
    descuento del personal (caja_registrar_venta), así que no sirve para saltárselo.
    """
    actual = prod.precio_efectivo or Decimal('0')
    if not sin_conexion or precio_enviado in (None, ''):
        return actual
    enviado = _dec(precio_enviado)
    if enviado <= 0 or enviado > MAX_PESOS:
        return actual
    enviado = enviado.quantize(Decimal('0.01'))
    validos = {(p or Decimal('0')).quantize(Decimal('0.01')) for p in
               (prod.precio_venta_unitario, prod.precio_venta_anterior, actual)}
    return enviado if enviado in validos else actual


def _hora_de_cobro(valor):
    """Hora en que se cobró una venta enviada después (sin conexión); ahora si no es creíble."""
    ahora = timezone.now()
    try:
        fecha = parse_datetime(str(valor or '')) if valor else None
    except ValueError:  # forma de fecha pero imposible (2026-02-30): se usa la hora actual
        fecha = None
    if fecha is None:
        return ahora
    if timezone.is_naive(fecha):
        fecha = timezone.make_aware(fecha)
    if fecha > ahora + timedelta(minutes=5) or fecha < ahora - MAX_RETRASO_VENTA_SIN_CONEXION:
        return ahora
    return min(fecha, ahora)


@personal_requerido
@require_POST
def caja_registrar_venta(request):
    """Cobra una venta de mostrador. Los precios salen de la base de datos, no del navegador."""
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')

    ref = str(datos.get('ref_caja') or '').strip()
    if ref:
        if not PATRON_REF_CAJA.match(ref):
            return _error('Referencia de la caja no válida.')
        existente = Venta.objects.filter(ref_caja=ref).first()
        if existente:
            return _respuesta_venta(existente, repetida=True)

    items = datos.get('items')
    if not isinstance(items, list) or not items:
        return _error('Agregue al menos un producto.')
    if len(items) > MAX_LINEAS_CAJA:
        return _error('Demasiados productos en una sola venta.')

    ids = []
    for item in items:
        raw = str((item or {}).get('id', '')).strip() if isinstance(item, dict) else ''
        if es_id(raw):
            ids.append(int(raw))
    productos = {p.id_producto: p for p in Producto.objects.filter(pk__in=ids)}

    lineas, subtotal, avisos = [], Decimal('0.00'), []
    rebaja_precio = Decimal('0.00')  # lo que se cobró por debajo del precio actual (ventas sin conexión)
    hora_cobro = _hora_de_cobro(datos.get('cobrada_en')) if ref else timezone.now()
    sin_conexion = bool(ref) and hora_cobro < timezone.now() - timedelta(seconds=30)
    for item in items:
        if not isinstance(item, dict):
            return _error('Solicitud no válida.')
        raw = str(item.get('id', '')).strip()
        prod = productos.get(int(raw)) if es_id(raw) else None
        cantidad = _dec(item.get('cantidad'))
        if not prod:
            return _error('Uno de los productos ya no existe. Actualice la página.')
        # Se mira el tope antes de redondear (1e25 no se puede redondear) y se redondea antes de
        # validar el mínimo (0,0004 → 0).
        if cantidad > MAX_CANTIDAD_LINEA or round(cantidad, 3) <= 0:
            return _error(f'Cantidad no válida para {prod.nombre}.')
        cantidad = round(cantidad, 3)
        precio = _precio_cobrado(prod, item.get('precio'), sin_conexion)
        if precio < (prod.precio_efectivo or 0):
            rebaja_precio += round((prod.precio_efectivo - precio) * cantidad, 2)
        if precio <= 0:
            return _error(f'{prod.nombre} no tiene precio de venta.')
        if cantidad > prod.stock_actual:
            avisos.append(f'{prod.nombre}: se vendió más de lo que había en inventario.')
        lineas.append({'id': prod.id_producto, 'precio': str(precio), 'cantidad': str(cantidad)})
        subtotal += round(precio * cantidad, 2)

    descuento = min(max(_dec(datos.get('descuento')), Decimal('0.00')), subtotal)
    tope = descuento_maximo(request.user, subtotal + rebaja_precio)
    if descuento + rebaja_precio > tope:
        if rebaja_precio:
            return _error(f"Esta venta se cobró a un precio anterior {pesos(rebaja_precio)} más bajo; con el "
                          f"descuento pasa el tope de {pesos(tope)}. Pida ayuda a un administrador.")
        return _error(f"El descuento máximo que puede dar es {pesos(tope)}. Para más, pida ayuda a un administrador.")
    total = subtotal - descuento
    if total <= 0:
        return _error('El total de la venta debe ser mayor que cero.')
    medio = str(datos.get('medio_pago') or 'Efectivo').strip()
    if medio not in MEDIOS_PAGO:
        return _error('Medio de pago no válido.')
    recibido = max(_dec(datos.get('recibido')), Decimal('0'))
    if recibido > MAX_PESOS:
        return _error('El dinero recibido no es válido.')
    if medio == 'Efectivo' and recibido and recibido < total:
        return _error('El dinero recibido no alcanza para el total.')

    try:
        with transaction.atomic():
            venta = Venta.objects.create(
                id_usuario_cajero=request.user,
                origen_venta=ORIGEN_CAJA,
                fecha_venta=hora_cobro,
                subtotal=subtotal,
                descuento=descuento,
                total_neto=total,
                medio_pago=medio,
                efectivo_recibido=round(recibido, 2) if (medio == 'Efectivo' and recibido) else None,
                estado_venta='Completada',
                ref_caja=ref or None,
            )
            _guardar_detalles_venta(venta, lineas, request.user, precios_validados=True)
            _sincronizar_stock_venta(venta, usuario=request.user)
    except IntegrityError:
        # Dos envíos de la misma venta al mismo tiempo: el otro ya la guardó.
        existente = Venta.objects.filter(ref_caja=ref).first() if ref else None
        if existente is None:
            raise
        return _respuesta_venta(existente, repetida=True)

    logger.info('Caja: venta %s por %s registrada por %s', venta.id_venta, total, request.user.username)
    return _respuesta_venta(venta, avisos)


# ------------------------------------------------------------------------------
# Impresión: habladores
# ------------------------------------------------------------------------------
@personal_requerido
@require_GET
def habladores_view(request):
    """Etiquetas de precio para imprimir: ?ids=1,2,3 o ?cambio=1 (precios que cambiaron)."""
    productos = Producto.objects.select_related('categoria').order_by('nombre')
    if request.GET.get('cambio') == '1':
        productos = [p for p in productos if p.precio_venta_anterior and p.precio_venta_anterior != p.precio_venta_unitario]
        titulo = 'Precios que cambiaron'
    else:
        ids = [int(x) for x in request.GET.get('ids', '').split(',') if es_id(x.strip())][:MAX_HABLADORES]
        productos = list(productos.filter(pk__in=ids)) if ids else []
        titulo = 'Productos seleccionados'
    # Un hablador de $0 no sirve en la vitrina: solo productos con precio.
    productos = [p for p in productos if (p.precio_efectivo or 0) > 0]
    return render(request, 'principal/operacion/habladores.html', {
        'productos': productos[:MAX_HABLADORES], 'titulo': titulo, 'fecha': timezone.localdate(),
    })


# ------------------------------------------------------------------------------
# Cierre del día (pantalla / PDF y Excel)
# ------------------------------------------------------------------------------
def _datos_cierre(fecha):
    """Cifras del día: ventas, medios de pago, cajeros, productos, anuladas, pendientes y mermas."""
    ventas = list(
        Venta.objects.filter(fecha_venta__gte=_inicio_dia(fecha), fecha_venta__lt=_inicio_dia(fecha + timedelta(days=1)))
        .select_related('id_usuario_cajero').prefetch_related('detalles__producto').order_by('fecha_venta')
    )
    completadas = [v for v in ventas if (v.estado_venta or 'Completada') == 'Completada']

    por_medio, por_cajero = defaultdict(lambda: [0, Decimal('0')]), defaultdict(lambda: [0, Decimal('0')])
    productos = defaultdict(lambda: {'cantidad': Decimal('0'), 'unidad': '', 'total': Decimal('0'),
                                     'costo': Decimal('0'), 'con_costo': True})
    total = bruto = costo = descuentos = Decimal('0')
    for v in completadas:
        neto = v.total_neto or Decimal('0')
        total += neto
        bruto += v.subtotal or Decimal('0')
        descuentos += v.descuento or Decimal('0')
        medio = nombre_medio_pago(v.medio_pago)
        por_medio[medio][0] += 1
        por_medio[medio][1] += neto
        cajero = v.id_usuario_cajero.username if v.id_usuario_cajero else 'Tienda web'
        por_cajero[cajero][0] += 1
        por_cajero[cajero][1] += neto
        for d in v.detalles.all():
            fila = productos[d.nombre_producto or 'Producto']
            fila['cantidad'] += d.cantidad
            fila['unidad'] = fila['unidad'] or (d.producto.unidad_medida if d.producto else '')
            fila['total'] += d.subtotal
            fila['costo'] += d.costo_total
            if not d.costo_unitario:
                fila['con_costo'] = False
            costo += d.costo_total

    mermas = list(
        Merma.objects.filter(fecha__gte=_inicio_dia(fecha), fecha__lt=_inicio_dia(fecha + timedelta(days=1)))
        .select_related('producto', 'usuario').order_by('fecha')
    )
    efectivo = por_medio.get('Efectivo', [0, Decimal('0')])[1]

    return {
        'fecha': fecha,
        'ventas': ventas,
        'completadas': completadas,
        'total': total,
        'bruto': bruto,
        'costo': round(costo, 2),
        'ganancia': round(total - costo, 2),
        'descuentos': descuentos,
        'num_ventas': len(completadas),
        'ticket': round(total / len(completadas), 2) if completadas else Decimal('0'),
        'efectivo_esperado': efectivo,
        'por_medio': sorted(((k, n, t) for k, (n, t) in por_medio.items()), key=lambda x: -x[2]),
        'por_cajero': sorted(((k, n, t) for k, (n, t) in por_cajero.items()), key=lambda x: -x[2]),
        'productos': sorted(
            ({'nombre': k, 'cantidad': f['cantidad'], 'unidad': f['unidad'], 'total': f['total'],
              'costo': round(f['costo'], 2) if f['con_costo'] else None,
              'ganancia': round(f['total'] - f['costo'], 2) if f['con_costo'] else None}
             for k, f in productos.items()),
            key=lambda x: -x['total'],
        ),
        'anuladas': [v for v in ventas if v.estado_venta == 'Anulada'],
        'pendientes': [v for v in ventas if v.estado_venta == 'Pendiente'],
        'mermas': mermas,
        'valor_mermas': sum((m.valor for m in mermas), Decimal('0')),
    }


@personal_requerido
@require_GET
def cierre_dia_view(request):
    """Reporte del día para imprimir o guardar como PDF: medios de pago, cajeros, productos y mermas."""
    fecha = _fecha_pedida(request)
    datos = _datos_cierre(fecha)
    datos.update({
        'ayer': fecha - timedelta(days=1),
        'manana': fecha + timedelta(days=1) if fecha < timezone.localdate() else None,
        'productos_top': datos['productos'][:25],
        'generado': timezone.localtime(),
        # Ganancia y costo de lo vendido: administrador. Valor de las mermas: administrador y bodeguero.
        've_ganancias': nivel_finanzas(request.user) == 'admin',
        've_costos': nivel_finanzas(request.user) != 'caja',
    })
    return render(request, 'principal/operacion/cierre.html', datos)


FORMATO_COP = '"$"#,##0'
FORMATO_CANTIDAD = '#,##0.###'


def _agregar(hoja, fila):
    """hoja.append sin fórmulas: un nombre o una nota que empiece con «=» queda como texto."""
    hoja.append(fila_segura(fila))


def _hoja(libro, titulo, encabezados, anchos, primera=False):
    from openpyxl.styles import Font, PatternFill

    hoja = libro.active if primera else libro.create_sheet()
    hoja.title = titulo
    _agregar(hoja, encabezados)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='1F7A45')
    for i, ancho in enumerate(anchos, start=1):
        hoja.column_dimensions[hoja.cell(row=1, column=i).column_letter].width = ancho
    hoja.freeze_panes = 'A2'
    return hoja


def _formatear(hoja, columnas, formato, desde=2):
    for col in columnas:
        for fila in range(desde, hoja.max_row + 1):
            hoja.cell(row=fila, column=col).number_format = formato


@personal_requerido
@require_GET
def cierre_excel(request):
    """Cierre del día en Excel: hojas Resumen, Ventas, Productos, Anuladas y Mermas."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    fecha = _fecha_pedida(request)
    d = _datos_cierre(fecha)
    nivel = nivel_finanzas(request.user)
    ve_ganancias, ve_costos = nivel == 'admin', nivel != 'caja'
    libro = Workbook()
    n = float  # openpyxl guarda Decimal sin problema, pero float evita avisos de Excel

    # --- Resumen ---
    hoja = _hoja(libro, 'Resumen', ['Concepto', 'Valor'], [34, 18], primera=True)
    filas_cop = []
    _agregar(hoja, ['Fecha', fecha.strftime('%d/%m/%Y')])
    _agregar(hoja, ['Número de ventas', d['num_ventas']])
    cifras = [('Total bruto', d['bruto']), ('Descuentos', d['descuentos']), ('Total neto', d['total'])]
    if ve_ganancias:
        cifras += [('Costo de lo vendido', d['costo']), ('Ganancia', d['ganancia'])]
    cifras.append(('Ticket promedio', d['ticket']))
    for etiqueta, valor in cifras:
        _agregar(hoja, [etiqueta, n(valor)])
        filas_cop.append(hoja.max_row)
    _agregar(hoja, [])
    _agregar(hoja, ['Por medio de pago', ''])
    hoja.cell(row=hoja.max_row, column=1).font = Font(bold=True)
    for medio, cantidad, valor in d['por_medio']:
        _agregar(hoja, [f'{medio} ({cantidad} venta{"s" if cantidad != 1 else ""})', n(valor)])
        filas_cop.append(hoja.max_row)
    _agregar(hoja, [])
    _agregar(hoja, ['Por cajero', ''])
    hoja.cell(row=hoja.max_row, column=1).font = Font(bold=True)
    for cajero, cantidad, valor in d['por_cajero']:
        _agregar(hoja, [f'{cajero} ({cantidad} venta{"s" if cantidad != 1 else ""})', n(valor)])
        filas_cop.append(hoja.max_row)
    _agregar(hoja, [])
    _agregar(hoja, ['Efectivo esperado en caja', n(d['efectivo_esperado'])])
    hoja.cell(row=hoja.max_row, column=1).font = Font(bold=True)
    filas_cop.append(hoja.max_row)
    if ve_costos:
        _agregar(hoja, ['Mermas del día (a costo)', n(d['valor_mermas'])])
        filas_cop.append(hoja.max_row)
    for fila in filas_cop:
        hoja.cell(row=fila, column=2).number_format = FORMATO_COP

    # --- Ventas ---
    hoja = _hoja(libro, 'Ventas', ['Código', 'Hora', 'Cajero', 'Origen', 'Medio de pago', 'Subtotal', 'Descuento', 'Total'],
                 [12, 10, 18, 16, 22, 14, 14, 14])
    for v in d['completadas']:
        _agregar(hoja, [
            f'VTA-{v.id_venta}', timezone.localtime(v.fecha_venta).strftime('%H:%M'),
            v.id_usuario_cajero.username if v.id_usuario_cajero else 'Tienda web', v.origen_venta, v.medio_pago,
            n(v.subtotal or 0), n(v.descuento or 0), n(v.total_neto or 0),
        ])
    _formatear(hoja, (6, 7, 8), FORMATO_COP)

    # --- Productos ---
    columnas = ['Producto', 'Cantidad', 'Unidad', 'Vendido'] + (['Costo', 'Ganancia'] if ve_ganancias else [])
    hoja = _hoja(libro, 'Productos', columnas, [32, 12, 10, 14, 14, 14][:len(columnas)])
    for p in d['productos']:
        fila = [p['nombre'], n(p['cantidad']), p['unidad'], n(p['total'])]
        if ve_ganancias:
            fila += [n(p['costo']) if p['costo'] is not None else None,
                     n(p['ganancia']) if p['ganancia'] is not None else None]
        _agregar(hoja, fila)
    _formatear(hoja, (2,), FORMATO_CANTIDAD)
    _formatear(hoja, (4, 5, 6) if ve_ganancias else (4,), FORMATO_COP)

    # --- Anuladas ---
    hoja = _hoja(libro, 'Anuladas', ['Código', 'Hora', 'Cajero', 'Origen', 'Medio de pago', 'Total'], [12, 10, 18, 16, 22, 14])
    for v in d['anuladas']:
        _agregar(hoja, [
            f'VTA-{v.id_venta}', timezone.localtime(v.fecha_venta).strftime('%H:%M'),
            v.id_usuario_cajero.username if v.id_usuario_cajero else 'Tienda web', v.origen_venta, v.medio_pago,
            n(v.total_neto or 0),
        ])
    _formatear(hoja, (6,), FORMATO_COP)

    # --- Mermas ---
    # El cajero no ve costos: ni la columna (antes salía «Valor a costo» vacía).
    columnas = ['Hora', 'Producto', 'Cantidad', 'Unidad', 'Motivo'] + (['Valor a costo'] if ve_costos else []) + ['Registró', 'Nota']
    anchos = [10, 30, 12, 10, 24] + ([14] if ve_costos else []) + [16, 30]
    hoja = _hoja(libro, 'Mermas', columnas, anchos)
    for m in d['mermas']:
        fila = [timezone.localtime(m.fecha).strftime('%H:%M'), m.producto.nombre, n(abs(m.cantidad)),
                m.producto.unidad_medida, m.get_motivo_display() or '']
        if ve_costos:
            fila.append(n(m.valor))
        _agregar(hoja, fila + [m.usuario.username if m.usuario else '', m.nota])
    _formatear(hoja, (3,), FORMATO_CANTIDAD)
    if ve_costos:
        _formatear(hoja, (6,), FORMATO_COP)

    salida = BytesIO()
    libro.save(salida)
    respuesta = HttpResponse(
        salida.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    respuesta['Content-Disposition'] = f'attachment; filename="cierre_{fecha.isoformat()}.xlsx"'
    return respuesta
