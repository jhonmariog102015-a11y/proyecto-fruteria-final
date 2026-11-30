# ==============================================================================
# principal/views/bodega.py
# Sección «Bodega» del panel: vencimientos por lote, mermas, reabastecimiento y kardex.
# Responde JSON (lo dibuja static/js/panel/bodega.js) y solo se consulta al abrir cada
# pestaña, así el panel no carga estos datos si nadie los mira.
# ==============================================================================

import csv
import json
import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from ..models import LoteProducto, MovimientoInventario as Mov, Producto
from ..permisos import personal_requerido
from ..servicios import inventario
from ..servicios.numeros import decimal_finito

logger = logging.getLogger('principal.bodega')

MAX_CANTIDAD = Decimal('999999')
MOVIMIENTOS_POR_PAGINA = 50
DIAS_HISTORIA = (7, 14, 30)
MAX_DIAS_EXPORTAR = 366


def _error(mensaje, estado=400):
    return JsonResponse({'ok': False, 'error': mensaje}, status=estado)


def _leer_json(request):
    try:
        datos = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return datos if isinstance(datos, dict) else None


def _dec(valor, defecto=Decimal('-1')):
    return decimal_finito(str(valor if valor is not None else '').replace(',', '.'), defecto)


def _entero(valor, permitidos=None, defecto=None, minimo=1, maximo=60):
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return defecto
    if permitidos is not None:
        return n if n in permitidos else defecto
    return min(max(n, minimo), maximo)


def _fecha(texto):
    texto = (texto or '').strip()
    if not texto:
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return False


_n = inventario.texto_cantidad


def _producto_json(p):
    return {
        'id': p.pk,
        'nombre': p.nombre,
        'codigo': p.codigo_mostrar,
        'unidad': p.unidad_medida,
        'stock': float(p.stock_actual),
        'stock_minimo': float(p.stock_minimo),
        'vida_util_dias': p.vida_util_dias,
        'costo_compra': float(p.costo_compra),
        'estado': p.estado,
    }


# ------------------------------------------------------------------------------
# Consultas
# ------------------------------------------------------------------------------
@personal_requerido
@require_GET
def vencimientos_api(request):
    """Lotes con existencias que tienen fecha de vencimiento, del que vence primero al último."""
    hoy = timezone.localdate()
    rojo, amarillo = inventario.dias_alerta()
    lotes = [
        inventario.lote_json(lote, hoy)
        for lote in inventario.lotes_con_vencimiento()
        .select_related('producto', 'proveedor').order_by('fecha_vencimiento', 'fecha_ingreso', 'pk')[:400]
    ]
    resumen = {'vencido': 0, 'rojo': 0, 'amarillo': 0, 'ok': 0, 'valor_en_riesgo': 0.0}
    for lote in lotes:
        resumen[lote['nivel']] += 1
        if lote['nivel'] in ('vencido', 'rojo', 'amarillo'):
            resumen['valor_en_riesgo'] += lote['valor']
    resumen['valor_en_riesgo'] = round(resumen['valor_en_riesgo'], 2)
    return JsonResponse({
        'ok': True, 'hoy': hoy.isoformat(), 'dias_rojo': rojo, 'dias_amarillo': amarillo,
        'resumen': resumen, 'lotes': lotes,
    })


@personal_requerido
@require_GET
def mermas_api(request):
    dias = _entero(request.GET.get('dias'), permitidos=DIAS_HISTORIA, defecto=30)
    return JsonResponse({'ok': True, 'motivos': inventario.MOTIVOS_MERMA, **inventario.resumen_mermas(dias)})


@personal_requerido
@require_GET
def reabastecer_api(request):
    dias = _entero(request.GET.get('dias'), permitidos=DIAS_HISTORIA, defecto=14)
    cobertura = _entero(request.GET.get('cobertura'), defecto=3, minimo=1, maximo=14)
    return JsonResponse({'ok': True, **inventario.sugerencias_reabastecimiento(dias, cobertura)})


@personal_requerido
@require_GET
def kardex_api(request, id_producto):
    producto = get_object_or_404(Producto, pk=id_producto)
    movimientos = Mov.objects.filter(producto=producto).select_related('producto', 'lote', 'usuario')
    tipo = request.GET.get('tipo') or ''
    if tipo in dict(Mov.TIPO_CHOICES):
        movimientos = movimientos.filter(tipo=tipo)
    pagina = Paginator(movimientos.order_by('-fecha', '-pk'), MOVIMIENTOS_POR_PAGINA).get_page(request.GET.get('pagina'))
    hoy = timezone.localdate()
    lotes = [
        inventario.lote_json(lote, hoy)
        for lote in producto.lotes.filter(cantidad_disponible__gt=0).select_related('producto', 'proveedor')
    ]
    return JsonResponse({
        'ok': True,
        'producto': _producto_json(producto),
        'lotes': lotes,
        'stock_en_lotes': round(sum(l['disponible'] for l in lotes), 3),
        'movimientos': [inventario.movimiento_json(m) for m in pagina],
        'pagina': pagina.number,
        'paginas': pagina.paginator.num_pages,
        'total': pagina.paginator.count,
    })


@personal_requerido
@require_GET
def exportar_kardex_csv(request):
    """Kardex de todos los productos (o de uno) entre dos fechas, para abrir en Excel."""
    hoy = timezone.localdate()
    desde, hasta = _fecha(request.GET.get('desde')), _fecha(request.GET.get('hasta'))
    if desde is False or hasta is False:
        return HttpResponse('Fecha no válida.', status=400)
    desde = desde or (hoy - timedelta(days=30))
    hasta = hasta or hoy
    if hasta < desde:
        desde, hasta = hasta, desde
    desde = max(desde, hasta - timedelta(days=MAX_DIAS_EXPORTAR))

    tz = timezone.get_current_timezone()
    inicio = timezone.make_aware(datetime.combine(desde, time.min), tz)
    fin = timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min), tz)
    movimientos = (Mov.objects.filter(fecha__gte=inicio, fecha__lt=fin)
                   .select_related('producto', 'lote', 'usuario').order_by('producto__nombre', 'fecha', 'pk'))
    producto_id = request.GET.get('producto')
    if producto_id and str(producto_id).isdigit():
        movimientos = movimientos.filter(producto_id=int(producto_id))

    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="kardex_{desde:%Y%m%d}_{hasta:%Y%m%d}.csv"'
    respuesta.write('﻿')
    escritor = csv.writer(respuesta, delimiter=';')
    escritor.writerow(['Fecha', 'Código', 'Producto', 'Unidad', 'Movimiento', 'Motivo', 'Entra', 'Sale', 'Saldo',
                       'Costo unitario', 'Valor', 'Lote', 'Venta', 'Registró', 'Nota'])
    for m in movimientos.iterator(chunk_size=1000):
        fila = inventario.movimiento_json(m)
        escritor.writerow([
            fila['fecha'], m.producto.codigo_mostrar, fila['producto'], fila['unidad'], fila['tipo_texto'],
            fila['motivo_texto'],
            f"{m.cantidad:.3f}".replace('.', ',') if m.cantidad > 0 else '',
            f"{-m.cantidad:.3f}".replace('.', ',') if m.cantidad < 0 else '',
            f"{m.saldo:.3f}".replace('.', ','), f"{m.costo_unitario:.2f}".replace('.', ','),
            f"{m.valor:.2f}".replace('.', ','), fila['lote'],
            f"VTA-{m.venta_id}" if m.venta_id else '', fila['usuario'], m.nota,
        ])
    return respuesta


# ------------------------------------------------------------------------------
# Acciones
# ------------------------------------------------------------------------------
def _producto_bloqueado(datos):
    raw = str((datos or {}).get('producto', '')).strip()
    if not raw.isdigit():
        return None
    return Producto.objects.select_for_update().filter(pk=int(raw)).first()


def _respuesta_ok(producto, mensaje):
    producto.refresh_from_db()
    return JsonResponse({'ok': True, 'mensaje': mensaje, 'producto': _producto_json(producto)})


@personal_requerido
@require_POST
def registrar_merma_api(request):
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')
    cantidad = _dec(datos.get('cantidad'))
    if cantidad <= 0 or cantidad > MAX_CANTIDAD:
        return _error('Escriba una cantidad válida.')
    with transaction.atomic():
        producto = _producto_bloqueado(datos)
        if producto is None:
            return _error('Elija un producto.')
        lote = None
        if str(datos.get('lote') or '').isdigit():
            lote = LoteProducto.objects.select_for_update().filter(pk=int(datos['lote']), producto=producto).first()
            if lote is None:
                return _error('Ese lote no existe para este producto.')
        try:
            inventario.registrar_merma(producto, cantidad, datos.get('motivo'), request.user, lote=lote,
                                       nota=str(datos.get('nota') or '').strip())
        except inventario.ErrorInventario as exc:
            return _error(str(exc))
    logger.info('Merma de %s %s (%s) por %s', cantidad, producto.nombre, datos.get('motivo'), request.user.username)
    return _respuesta_ok(producto, f'Merma registrada: {_n(cantidad)} {producto.unidad_medida} de {producto.nombre}.')


@personal_requerido
@require_POST
def registrar_entrada_api(request):
    """Mercancía que llega sin pedido (p. ej. comprada en la plaza): crea un lote."""
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')
    cantidad = _dec(datos.get('cantidad'))
    if cantidad <= 0 or cantidad > MAX_CANTIDAD:
        return _error('Escriba una cantidad válida.')
    vence = _fecha(datos.get('fecha_vencimiento'))
    if vence is False:
        return _error('La fecha de vencimiento no es válida.')
    costo = _dec(datos.get('costo_unitario'), Decimal('-1'))
    with transaction.atomic():
        producto = _producto_bloqueado(datos)
        if producto is None:
            return _error('Elija un producto.')
        inventario.registrar_entrada(
            producto, cantidad, request.user,
            costo_unitario=costo if costo >= 0 else None,
            fecha_vencimiento=vence,
            proveedor=producto.proveedor,
            nota=str(datos.get('nota') or '').strip() or 'Entrada manual',
        )
    logger.info('Entrada de %s %s por %s', cantidad, producto.nombre, request.user.username)
    return _respuesta_ok(producto, f'Entraron {_n(cantidad)} {producto.unidad_medida} de {producto.nombre}.')


@personal_requerido
@require_POST
def registrar_conteo_api(request):
    """Conteo físico: el stock queda igual a lo contado y la diferencia va al kardex."""
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')
    contado = _dec(datos.get('cantidad'))
    if contado < 0 or contado > MAX_CANTIDAD:
        return _error('Escriba lo que contó (0 o más).')
    with transaction.atomic():
        producto = _producto_bloqueado(datos)
        if producto is None:
            return _error('Elija un producto.')
        diferencia = contado - producto.stock_actual
        inventario.ajustar_por_conteo(producto, contado, request.user,
                                      nota=str(datos.get('nota') or '').strip() or 'Conteo físico')
    logger.info('Conteo de %s: %s (dif. %s) por %s', producto.nombre, contado, diferencia, request.user.username)
    if diferencia == 0:
        mensaje = f'El conteo de {producto.nombre} coincide con el sistema.'
    else:
        signo = '+' if diferencia > 0 else ''
        mensaje = f'Stock de {producto.nombre} ajustado a {_n(contado)} ({signo}{_n(diferencia)} {producto.unidad_medida}).'
    return _respuesta_ok(producto, mensaje)


@personal_requerido
@require_POST
def dar_baja_lote_api(request, id_lote):
    """Saca de la bodega lo que queda de un lote (por defecto: se venció)."""
    datos = _leer_json(request) or {}
    motivo = datos.get('motivo') or 'vencido'
    with transaction.atomic():
        lote = get_object_or_404(LoteProducto.objects.select_for_update(), pk=id_lote)
        producto = Producto.objects.select_for_update().get(pk=lote.producto_id)
        if lote.cantidad_disponible <= 0:
            return _error('Ese lote ya no tiene existencias.')
        cantidad = min(lote.cantidad_disponible, max(producto.stock_actual, Decimal('0')))
        if cantidad <= 0:
            # El sistema dice que no hay stock, pero el lote tiene: se cierra el lote sin mover el stock.
            lote.cantidad_disponible = Decimal('0')
            lote.save(update_fields=['cantidad_disponible'])
            return _respuesta_ok(producto, f'El lote {lote.codigo} quedó cerrado.')
        try:
            inventario.registrar_merma(producto, cantidad, motivo, request.user, lote=lote,
                                       nota=f'Baja del lote {lote.codigo}')
        except inventario.ErrorInventario as exc:
            return _error(str(exc))
    logger.info('Baja del lote %s (%s) por %s', lote.codigo, producto.nombre, request.user.username)
    return _respuesta_ok(producto, f'Se dio de baja el lote {lote.codigo}: {_n(cantidad)} {producto.unidad_medida}.')


@personal_requerido
@require_POST
def cambiar_vencimiento_api(request, id_lote):
    datos = _leer_json(request) or {}
    vence = _fecha(datos.get('fecha_vencimiento'))
    if vence is False:
        return _error('La fecha no es válida.')
    with transaction.atomic():
        lote = get_object_or_404(LoteProducto.objects.select_for_update().select_related('producto'), pk=id_lote)
        lote.fecha_vencimiento = vence
        lote.save(update_fields=['fecha_vencimiento'])
    texto = vence.strftime('%d/%m/%Y') if vence else 'sin fecha'
    return JsonResponse({'ok': True, 'mensaje': f'El lote {lote.codigo} ahora vence: {texto}.',
                         'lote': inventario.lote_json(lote)})
