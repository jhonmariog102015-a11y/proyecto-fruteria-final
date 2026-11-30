# ==============================================================================
# principal/views/operacion.py
# Herramientas de trabajo diario del rediseño de prueba (solo con ?tema=prueba):
#   - Hoy:        ventas por hora (hoy vs ayer), pedidos de la tienda y más vendidos
#   - Caja:       cobro rápido en mostrador con cálculo del cambio
#   - Pedidos:    confirmar o anular los pedidos que llegan desde la canasta (WhatsApp)
#   - Inventario: ajuste rápido de stock, oferta y disponibilidad
#   - Impresión:  habladores (etiquetas de precio) y cierre del día
# Reutiliza la lógica de stock de views/ventas.py: nada de esto cambia cómo funciona
# el diseño oficial.
# ==============================================================================

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from ..models import DetalleVenta, MovimientoInventario as Mov, Producto, Venta
from ..permisos import es_administrador, personal_requerido
from ..servicios import inventario, respaldos
from ..servicios.numeros import decimal_finito
from ..tema import solo_tema_prueba
from .ventas import ESTADOS_VENTA_VALIDOS, _guardar_detalles_venta, _sincronizar_stock_venta

logger = logging.getLogger('principal.operacion')

MEDIOS_PAGO = ('Efectivo', 'Nequi', 'Daviplata', 'Tarjeta Débito/Crédito', 'Transferencia Bancaria')
ORIGEN_TIENDA_WEB = 'WhatsApp'
MAX_LINEAS_CAJA = 80
MAX_CANTIDAD_LINEA = Decimal('9999')
MAX_HABLADORES = 120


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


def _lineas_venta(venta):
    return [
        {
            'producto_id': d.producto_id,
            'nombre': d.nombre_producto or (d.producto.nombre if d.producto else 'Producto'),
            'cantidad': float(d.cantidad),
            'unidad': d.producto.unidad_medida if d.producto else '',
            'precio': float(d.precio_unitario),
            'subtotal': float(d.subtotal),
        }
        for d in venta.detalles.all()
    ]


def _venta_json(venta):
    local = timezone.localtime(venta.fecha_venta)
    return {
        'id_venta': venta.id_venta,
        'codigo': f'VTA-{venta.id_venta}',
        'estado': venta.estado_venta or 'Completada',
        'origen': venta.origen_venta,
        'medio_pago': venta.medio_pago,
        'fecha': local.strftime('%d/%m/%Y'),
        'hora': local.strftime('%I:%M %p'),
        'fecha_iso': local.isoformat(),
        'subtotal': float(venta.subtotal or 0),
        'descuento': float(venta.descuento or 0),
        'total': float(venta.total_neto or 0),
        'cajero': venta.id_usuario_cajero.username if venta.id_usuario_cajero else 'Tienda web',
        'lineas': _lineas_venta(venta),
    }


def _producto_json(p):
    return {
        'id': p.id_producto,
        'nombre': p.nombre,
        'stock_actual': float(p.stock_actual),
        'estado': p.estado,
        'agotado': p.estado == 'Agotado' or p.stock_actual <= 0,
        'en_oferta': bool(p.en_oferta),
        'oferta_vigente': bool(p.oferta_vigente),
        'precio_efectivo': float(p.precio_efectivo or 0),
    }


# ------------------------------------------------------------------------------
# Hoy
# ------------------------------------------------------------------------------
@solo_tema_prueba
@personal_requerido
@require_GET
def hoy_api(request):
    """Datos de la pantalla «Hoy»: ventas por hora, pedidos de la tienda y más vendidos."""
    hoy = timezone.localdate()
    ayer = hoy - timedelta(days=1)

    por_hora = {'hoy': [0.0] * 24, 'ayer': [0.0] * 24}
    completadas = Venta.objects.filter(
        estado_venta='Completada', fecha_venta__gte=_inicio_dia(ayer), fecha_venta__lt=_inicio_dia(hoy + timedelta(days=1)),
    ).only('fecha_venta', 'total_neto')
    for v in completadas:
        local = timezone.localtime(v.fecha_venta)
        clave = 'hoy' if local.date() == hoy else 'ayer'
        por_hora[clave][local.hour] += float(v.total_neto or 0)

    pendientes = (
        Venta.objects.filter(estado_venta='Pendiente', origen_venta=ORIGEN_TIENDA_WEB)
        .select_related('id_usuario_cajero').prefetch_related('detalles__producto')
        .order_by('-fecha_venta')[:40]
    )

    desde = _inicio_dia(hoy - timedelta(days=30))
    mas_vendidos = list(
        DetalleVenta.objects.filter(
            venta__estado_venta='Completada', venta__fecha_venta__gte=desde, producto__isnull=False,
        ).values('producto_id').annotate(total=Sum('cantidad')).order_by('-total').values_list('producto_id', flat=True)[:12]
    )

    ultima_copia = None
    if es_administrador(request.user):
        copias = respaldos.listar_copias()
        if copias:
            ultima_copia = copias[0]['fecha'].isoformat()

    return JsonResponse({
        'ok': True,
        'por_hora': por_hora,
        'pedidos_tienda': [_venta_json(v) for v in pendientes],
        'mas_vendidos': mas_vendidos,
        'es_admin': es_administrador(request.user),
        'ultima_copia': ultima_copia,
    })


# ------------------------------------------------------------------------------
# Caja rápida
# ------------------------------------------------------------------------------
@solo_tema_prueba
@personal_requerido
@require_POST
def caja_registrar_venta(request):
    """Cobra una venta de mostrador. Los precios salen de la base de datos, no del navegador."""
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')

    items = datos.get('items')
    if not isinstance(items, list) or not items:
        return _error('Agregue al menos un producto.')
    if len(items) > MAX_LINEAS_CAJA:
        return _error('Demasiados productos en una sola venta.')

    ids = []
    for item in items:
        raw = str((item or {}).get('id', '')).strip() if isinstance(item, dict) else ''
        if raw.isdigit():
            ids.append(int(raw))
    productos = {p.id_producto: p for p in Producto.objects.filter(pk__in=ids)}

    lineas, subtotal, avisos = [], Decimal('0.00'), []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw = str(item.get('id', '')).strip()
        prod = productos.get(int(raw)) if raw.isdigit() else None
        cantidad = _dec(item.get('cantidad'))
        if not prod:
            return _error('Uno de los productos ya no existe. Actualice la página.')
        if cantidad <= 0 or cantidad > MAX_CANTIDAD_LINEA:
            return _error(f'Cantidad no válida para {prod.nombre}.')
        precio = prod.precio_efectivo or Decimal('0')
        if precio <= 0:
            return _error(f'{prod.nombre} no tiene precio de venta.')
        if cantidad > prod.stock_actual:
            avisos.append(f'{prod.nombre}: se vendió más de lo que había en inventario.')
        cantidad = round(cantidad, 3)
        lineas.append({'id': prod.id_producto, 'precio': str(precio), 'cantidad': str(cantidad)})
        subtotal += round(precio * cantidad, 2)

    descuento = min(max(_dec(datos.get('descuento')), Decimal('0.00')), subtotal)
    total = subtotal - descuento
    medio = str(datos.get('medio_pago') or 'Efectivo').strip()
    if medio not in MEDIOS_PAGO:
        return _error('Medio de pago no válido.')
    recibido = _dec(datos.get('recibido'))
    if medio == 'Efectivo' and recibido and recibido < total:
        return _error('El dinero recibido no alcanza para el total.')

    with transaction.atomic():
        venta = Venta.objects.create(
            id_usuario_cajero=request.user,
            origen_venta='Tienda Física',
            subtotal=subtotal,
            descuento=descuento,
            total_neto=total,
            medio_pago=medio,
            estado_venta='Completada',
        )
        _guardar_detalles_venta(venta, lineas, request.user)
        _sincronizar_stock_venta(venta, usuario=request.user)

    cambio = (recibido - total) if (medio == 'Efectivo' and recibido) else Decimal('0')
    logger.info('Caja: venta %s por %s registrada por %s', venta.id_venta, total, request.user.username)
    return JsonResponse({
        'ok': True,
        'id_venta': venta.id_venta,
        'codigo': f'VTA-{venta.id_venta}',
        'total': float(total),
        'cambio': float(cambio),
        'avisos': avisos,
        'recibo_url': f'/dashboard/venta/{venta.id_venta}/recibo/',
    })


# ------------------------------------------------------------------------------
# Pedidos de la tienda
# ------------------------------------------------------------------------------
@solo_tema_prueba
@personal_requerido
@require_GET
def venta_detalle_api(request, id_venta):
    venta = get_object_or_404(
        Venta.objects.select_related('id_usuario_cajero').prefetch_related('detalles__producto'), pk=id_venta,
    )
    return JsonResponse({'ok': True, 'venta': _venta_json(venta)})


@solo_tema_prueba
@personal_requerido
@require_POST
def venta_cambiar_estado(request, id_venta):
    """Confirma (Completada: descuenta stock) o anula (devuelve stock) una venta."""
    datos = _leer_json(request)
    estado = (datos or {}).get('estado')
    if estado not in ESTADOS_VENTA_VALIDOS:
        return _error('Estado no válido.')
    with transaction.atomic():
        venta = get_object_or_404(Venta.objects.select_for_update(), pk=id_venta)
        if venta.estado_venta != estado:
            venta.estado_venta = estado
            # Los pedidos web llegan a nombre del primer administrador: quien lo confirma lo atiende.
            if estado == 'Completada' and venta.origen_venta == ORIGEN_TIENDA_WEB:
                venta.id_usuario_cajero = request.user
            venta.save()
            _sincronizar_stock_venta(venta, usuario=request.user)
    logger.info('Venta %s pasó a %s por %s', venta.id_venta, estado, request.user.username)
    venta = Venta.objects.select_related('id_usuario_cajero').prefetch_related('detalles__producto').get(pk=id_venta)
    return JsonResponse({'ok': True, 'venta': _venta_json(venta)})


# ------------------------------------------------------------------------------
# Inventario: acciones rápidas
# ------------------------------------------------------------------------------
def _estado_por_stock(prod):
    if prod.stock_actual <= 0:
        prod.estado = 'Agotado'
    elif prod.estado == 'Agotado':
        prod.estado = 'Disponible'


@solo_tema_prueba
@personal_requerido
@require_POST
def producto_ajustar_stock(request, id_producto):
    """Suma, resta o fija (conteo físico) el stock de un producto."""
    datos = _leer_json(request) or {}
    modo = datos.get('modo')
    cantidad = _dec(datos.get('cantidad'), Decimal('-1'))
    if modo not in ('sumar', 'restar', 'fijar'):
        return _error('Acción no válida.')
    if cantidad < 0 or cantidad > Decimal('999999') or (modo != 'fijar' and cantidad == 0):
        return _error('Escriba una cantidad válida.')
    with transaction.atomic():
        prod = get_object_or_404(Producto.objects.select_for_update(), pk=id_producto)
        anterior = prod.stock_actual
        if modo == 'sumar':
            inventario.registrar_entrada(prod, cantidad, request.user, nota='Ajuste rápido: sumar')
        elif modo == 'restar':
            inventario.mover(prod, -min(cantidad, max(anterior, Decimal('0'))), Mov.AJUSTE,
                             usuario=request.user, nota='Ajuste rápido: restar')
        else:
            inventario.ajustar_por_conteo(prod, cantidad, request.user)
    logger.info('Stock de %s: %s → %s (%s) por %s', prod.nombre, anterior, prod.stock_actual, modo, request.user.username)
    return JsonResponse({'ok': True, 'producto': _producto_json(prod)})


@solo_tema_prueba
@personal_requerido
@require_POST
def producto_accion_rapida(request, id_producto):
    """Activa o quita la oferta, o marca el producto como agotado o disponible."""
    accion = (_leer_json(request) or {}).get('accion')
    with transaction.atomic():
        prod = get_object_or_404(Producto.objects.select_for_update(), pk=id_producto)
        if accion == 'oferta_on':
            if not prod.precio_oferta or not (0 < prod.precio_oferta < prod.precio_venta_unitario):
                return _error('Primero defina un precio de oferta menor al precio normal (botón Editar).')
            prod.en_oferta = True
        elif accion == 'oferta_off':
            prod.en_oferta = False
        elif accion == 'agotado':
            prod.estado = 'Agotado'
        elif accion == 'disponible':
            if prod.stock_actual <= 0:
                return _error('No hay stock: ajuste el inventario antes de marcarlo disponible.')
            prod.estado = 'Disponible'
        else:
            return _error('Acción no válida.')
        prod.save()
    logger.info('Acción %s sobre %s por %s', accion, prod.nombre, request.user.username)
    return JsonResponse({'ok': True, 'producto': _producto_json(prod)})


# ------------------------------------------------------------------------------
# Impresión: habladores y cierre del día
# ------------------------------------------------------------------------------
@solo_tema_prueba
@personal_requerido
@require_GET
def habladores_view(request):
    """Etiquetas de precio para imprimir: ?ids=1,2,3 o ?cambio=1 (precios que cambiaron)."""
    productos = Producto.objects.select_related('categoria').order_by('nombre')
    if request.GET.get('cambio') == '1':
        productos = [p for p in productos if p.precio_venta_anterior and p.precio_venta_anterior != p.precio_venta_unitario]
        titulo = 'Precios que cambiaron'
    else:
        ids = [int(x) for x in request.GET.get('ids', '').split(',') if x.strip().isdigit()][:MAX_HABLADORES]
        productos = list(productos.filter(pk__in=ids)) if ids else []
        titulo = 'Productos seleccionados'
    return render(request, 'principal/operacion/habladores.html', {
        'productos': list(productos)[:MAX_HABLADORES], 'titulo': titulo, 'fecha': timezone.localdate(),
    })


@solo_tema_prueba
@personal_requerido
@require_GET
def cierre_dia_view(request):
    """Reporte imprimible del día: medios de pago, cajeros, productos, anuladas y pendientes."""
    try:
        fecha = datetime.strptime(request.GET.get('fecha', ''), '%Y-%m-%d').date()
    except ValueError:
        fecha = timezone.localdate()
    ventas = list(
        Venta.objects.filter(fecha_venta__gte=_inicio_dia(fecha), fecha_venta__lt=_inicio_dia(fecha + timedelta(days=1)))
        .select_related('id_usuario_cajero').prefetch_related('detalles').order_by('fecha_venta')
    )
    completadas = [v for v in ventas if (v.estado_venta or 'Completada') == 'Completada']

    por_medio, por_cajero = defaultdict(lambda: [0, Decimal('0')]), defaultdict(lambda: [0, Decimal('0')])
    productos = defaultdict(lambda: {'cantidad': Decimal('0'), 'total': Decimal('0'), 'costo': Decimal('0')})
    total = costo = descuentos = Decimal('0')
    for v in completadas:
        neto = v.total_neto or Decimal('0')
        total += neto
        descuentos += v.descuento or Decimal('0')
        por_medio[v.medio_pago or 'Efectivo'][0] += 1
        por_medio[v.medio_pago or 'Efectivo'][1] += neto
        cajero = v.id_usuario_cajero.username if v.id_usuario_cajero else 'Tienda web'
        por_cajero[cajero][0] += 1
        por_cajero[cajero][1] += neto
        for d in v.detalles.all():
            fila = productos[d.nombre_producto or 'Producto']
            fila['cantidad'] += d.cantidad
            fila['total'] += d.subtotal
            fila['costo'] += d.costo_unitario * d.cantidad
            costo += d.costo_unitario * d.cantidad

    return render(request, 'principal/operacion/cierre.html', {
        'fecha': fecha,
        'ayer': fecha - timedelta(days=1),
        'manana': fecha + timedelta(days=1) if fecha < timezone.localdate() else None,
        'total': total,
        'costo': round(costo, 2),
        'ganancia': round(total - costo, 2),
        'descuentos': descuentos,
        'num_ventas': len(completadas),
        'ticket': round(total / len(completadas), 2) if completadas else Decimal('0'),
        'por_medio': sorted(((k, n, t) for k, (n, t) in por_medio.items()), key=lambda x: -x[2]),
        'por_cajero': sorted(((k, n, t) for k, (n, t) in por_cajero.items()), key=lambda x: -x[2]),
        'productos': sorted(((k, f['cantidad'], f['total'], f['total'] - f['costo']) for k, f in productos.items()),
                            key=lambda x: -x[2])[:25],
        'anuladas': [v for v in ventas if v.estado_venta == 'Anulada'],
        'pendientes': [v for v in ventas if v.estado_venta == 'Pendiente'],
        'generado': timezone.localtime(),
    })
