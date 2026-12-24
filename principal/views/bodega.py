# ==============================================================================
# principal/views/bodega.py
# Sección «Bodega» del panel: vencimientos por lote, mermas y reabastecimiento.
# Responde JSON (lo dibuja static/js/panel/bodega.js) y solo se consulta al abrir cada
# pestaña, así el panel no carga estos datos si nadie los mira.
# ==============================================================================

import json
import re
import logging
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from ..models import LoteProducto, Producto
from ..permisos import bodega_requerido
from ..servicios import inventario
from ..servicios.numeros import es_id, MAX_PESOS, decimal_finito

logger = logging.getLogger('principal.bodega')

MAX_CANTIDAD = Decimal('999999')
DIAS_HISTORIA = (7, 14, 30)


def _error(mensaje, estado=400):
    return JsonResponse({'ok': False, 'error': mensaje}, status=estado)


def _leer_json(request):
    try:
        datos = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return datos if isinstance(datos, dict) else None


# «1.500» con punto de miles se leía como 1,5 (y un conteo así registraba una merma enorme).
PATRON_MILES = re.compile(r'^\d{1,3}(\.\d{3})+$')
AYUDA_CANTIDAD = ' Escríbala sin punto de miles: 1500, o 1,5 si lleva decimales.'


def _no_es_entero(producto, cantidad):
    """Lo que no se pesa ni se mide (unidad, bandeja, paquete…) va en números enteros."""
    unidad = str(producto.unidad_medida or '').strip().lower()
    return unidad not in inventario.UNIDADES_FRACCIONABLES and cantidad != cantidad.to_integral_value()


def _dec(valor, defecto=Decimal('-1')):
    texto = str(valor if valor is not None else '').strip()
    if PATRON_MILES.match(texto):
        return defecto
    return decimal_finito(texto.replace(',', '.'), defecto)


def _entero(valor, permitidos=None, defecto=None, minimo=1, maximo=60):
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return defecto
    if permitidos is not None:
        return n if n in permitidos else defecto
    return min(max(n, minimo), maximo)


def _fecha(texto):
    texto = str(texto or '').strip()
    if not texto:
        return None
    try:
        fecha = date.fromisoformat(texto)
    except ValueError:
        return False
    return fecha if 2000 <= fecha.year <= 2100 else False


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
@bodega_requerido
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


@bodega_requerido
@require_GET
def mermas_api(request):
    dias = _entero(request.GET.get('dias'), permitidos=DIAS_HISTORIA, defecto=30)
    return JsonResponse({'ok': True, 'motivos': inventario.MOTIVOS_MERMA, **inventario.resumen_mermas(dias)})


@bodega_requerido
@require_GET
def reabastecer_api(request):
    dias = _entero(request.GET.get('dias'), permitidos=DIAS_HISTORIA, defecto=14)
    cobertura = _entero(request.GET.get('cobertura'), defecto=3, minimo=1, maximo=14)
    return JsonResponse({'ok': True, **inventario.sugerencias_reabastecimiento(dias, cobertura)})


@bodega_requerido
@require_GET
def lotes_producto_api(request, id_producto):
    """Lotes con existencias de un producto (para elegir de cuál sale una merma)."""
    producto = get_object_or_404(Producto, pk=id_producto)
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
    })


# ------------------------------------------------------------------------------
# Acciones
# ------------------------------------------------------------------------------
def _producto_bloqueado(datos):
    raw = str((datos or {}).get('producto', '')).strip()
    if not es_id(raw):
        return None
    return Producto.objects.select_for_update().filter(pk=int(raw)).first()


def _respuesta_ok(producto, mensaje):
    producto.refresh_from_db()
    return JsonResponse({'ok': True, 'mensaje': mensaje, 'producto': _producto_json(producto)})


@bodega_requerido
@require_POST
def registrar_merma_api(request):
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')
    cantidad = _dec(datos.get('cantidad'))
    if cantidad <= 0 or cantidad > MAX_CANTIDAD:
        return _error('Escriba una cantidad válida.' + AYUDA_CANTIDAD)
    with transaction.atomic():
        producto = _producto_bloqueado(datos)
        if producto is None:
            return _error('Elija un producto.')
        if _no_es_entero(producto, cantidad):
            return _error(f'{producto.nombre} se cuenta por unidades: escriba un número entero.')
        lote = None
        if es_id(str(datos.get('lote') or '')):
            lote = LoteProducto.objects.select_for_update().filter(pk=int(datos['lote']), producto=producto).first()
            if lote is None:
                return _error('Ese lote no existe para este producto.')
        try:
            if datos.get('motivo') == 'conteo':  # ese motivo lo pone solo el conteo físico
                return _error('Elija el motivo de la merma.')
            inventario.registrar_merma(producto, cantidad, datos.get('motivo'), request.user, lote=lote,
                                       nota=str(datos.get('nota') or '').strip())
        except inventario.ErrorInventario as exc:
            return _error(str(exc))
    logger.info('Merma de %s %s (%s) por %s', cantidad, producto.nombre, datos.get('motivo'), request.user.username)
    return _respuesta_ok(producto, f'Merma registrada: {_n(cantidad)} {producto.unidad_medida} de {producto.nombre}.')


@bodega_requerido
@require_POST
def registrar_entrada_api(request):
    """Mercancía que llega sin pedido (p. ej. comprada en la plaza): crea un lote."""
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')
    cantidad = _dec(datos.get('cantidad'))
    if cantidad <= 0 or cantidad > MAX_CANTIDAD:
        return _error('Escriba una cantidad válida.' + AYUDA_CANTIDAD)
    vence = _fecha(datos.get('fecha_vencimiento'))
    if vence is False:
        return _error('La fecha de vencimiento no es válida.')
    costo = _dec(datos.get('costo_unitario'), Decimal('-1'))
    costo_escrito = str(datos.get('costo_unitario') if datos.get('costo_unitario') is not None else '').strip()
    if costo > MAX_PESOS or (costo_escrito and costo < 0):
        return _error('El costo unitario no es válido.' + AYUDA_CANTIDAD)
    with transaction.atomic():
        producto = _producto_bloqueado(datos)
        if producto is None:
            return _error('Elija un producto.')
        if _no_es_entero(producto, cantidad):
            return _error(f'{producto.nombre} se cuenta por unidades: escriba un número entero.')
        if vence is not None and vence < timezone.localdate():
            return _error('Esa fecha de vencimiento ya pasó: revísela (lo vencido se registra como merma).')
        try:
            inventario.registrar_entrada(
                producto, cantidad, request.user,
                costo_unitario=costo if costo >= 0 else None,
                fecha_vencimiento=vence,
                proveedor=producto.proveedor,
                nota=str(datos.get('nota') or '').strip() or 'Entrada manual',
            )
        except inventario.ErrorInventario as exc:
            return _error(str(exc))
    logger.info('Entrada de %s %s por %s', cantidad, producto.nombre, request.user.username)
    return _respuesta_ok(producto, f'Entraron {_n(cantidad)} {producto.unidad_medida} de {producto.nombre}.')


@bodega_requerido
@require_POST
def registrar_conteo_api(request):
    """Conteo físico: el stock queda igual a lo contado (si falta, sale de los lotes que vencen primero)."""
    datos = _leer_json(request)
    if datos is None:
        return _error('Solicitud no válida.')
    contado = _dec(datos.get('cantidad'))
    if contado < 0 or contado > MAX_CANTIDAD:
        return _error('Escriba lo que contó (0 o más).' + AYUDA_CANTIDAD)
    with transaction.atomic():
        producto = _producto_bloqueado(datos)
        if producto is None:
            return _error('Elija un producto.')
        if _no_es_entero(producto, contado):
            return _error(f'{producto.nombre} se cuenta por unidades: escriba un número entero.')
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


@bodega_requerido
@require_POST
def dar_baja_lote_api(request, id_lote):
    """Saca de la bodega lo que queda de un lote (por defecto: se venció)."""
    datos = _leer_json(request) if request.body.strip() else {}
    if datos is None:
        return _error('Solicitud no válida.')
    motivo = datos.get('motivo') or 'vencido'
    if not isinstance(motivo, str) or motivo not in inventario.MOTIVOS_MERMA or motivo == 'conteo':
        return _error('Elija el motivo de la merma.')
    with transaction.atomic():
        lote = LoteProducto.objects.select_for_update().filter(pk=id_lote).first()
        if lote is None:
            return _error('Ese lote no existe.', 404)
        producto = Producto.objects.select_for_update().get(pk=lote.producto_id)
        if lote.cantidad_disponible <= 0:
            return _error('Ese lote ya no tiene existencias.')
        # Se da de baja TODO lo que queda del lote, como merma (también si el stock del sistema
        # estaba más bajo): la pérdida queda registrada y el lote no se queda a medias.
        cantidad = lote.cantidad_disponible
        try:
            inventario.registrar_merma(producto, cantidad, motivo, request.user, lote=lote,
                                       nota=f'Baja del lote {lote.codigo}')
        except inventario.ErrorInventario as exc:
            return _error(str(exc))
    logger.info('Baja del lote %s (%s) por %s', lote.codigo, producto.nombre, request.user.username)
    return _respuesta_ok(producto, f'Se dio de baja el lote {lote.codigo}: {_n(cantidad)} {producto.unidad_medida}.')


@bodega_requerido
@require_POST
def cambiar_vencimiento_api(request, id_lote):
    datos = _leer_json(request) if request.body.strip() else {}
    if datos is None:
        return _error('Solicitud no válida.')
    vence = _fecha(datos.get('fecha_vencimiento'))
    if vence is False:
        return _error('La fecha no es válida.')
    with transaction.atomic():
        lote = LoteProducto.objects.select_for_update().select_related('producto').filter(pk=id_lote).first()
        if lote is None:
            return _error('Ese lote no existe.', 404)
        lote.fecha_vencimiento = vence
        lote.save(update_fields=['fecha_vencimiento'])
    texto = vence.strftime('%d/%m/%Y') if vence else 'sin fecha'
    return JsonResponse({'ok': True, 'mensaje': f'El lote {lote.codigo} ahora vence: {texto}.',
                         'lote': inventario.lote_json(lote)})
