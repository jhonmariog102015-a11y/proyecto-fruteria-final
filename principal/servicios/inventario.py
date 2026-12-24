# ==============================================================================
# SERVICIO DE BODEGA - principal/servicios/inventario.py
# Único lugar que cambia el stock y mueve los lotes que correspondan.
#
#   - Las entradas de mercancía crean un lote con su fecha de vencimiento.
#   - Las salidas (venta, merma, conteo a la baja) se toman de los lotes que
#     vencen primero (FEFO). Lo que no alcance a cubrir un lote queda "sin lote".
#   - Cada línea de venta guarda de qué lotes salió (DetalleVenta.lotes_salida):
#     al anular la venta, lo vendido regresa a esos mismos lotes.
#   - Las mermas quedan registradas (modelo Merma) para el informe de pérdidas.
#
# Quien llama debe estar dentro de transaction.atomic() y haber bloqueado el
# producto con select_for_update().
# ==============================================================================

import math
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Min, Q, Sum
from django.db.models.functions import ExtractWeekDay
from django.utils import timezone

from ..models import (
    DetalleVenta,
    LoteProducto,
    Merma,
    PedidoProveedor,
    Producto,
)

TRES_DECIMALES = Decimal('0.001')
CERO = Decimal('0.000')
# Productos.stock_actual tiene 10 dígitos con 3 decimales: por encima no cabe y el panel falla al leerlo.
MAX_STOCK = Decimal('9999999')

MOTIVOS_MERMA = dict(Merma.MOTIVO_CHOICES)
# Unidades que se pueden pedir en fracciones; el resto (und, bandeja…) se redondea hacia arriba.
UNIDADES_FRACCIONABLES = {'kg', 'kilo', 'kilos', 'lb', 'libra', 'libras', 'g', 'gr', 'l', 'lt', 'litro', 'litros'}


class ErrorInventario(ValueError):
    """Error con un mensaje apto para mostrar al usuario."""


def dias_alerta():
    """(rojo, amarillo): días antes del vencimiento en que un lote se marca en cada color."""
    rojo = int(getattr(settings, 'INVENTARIO_DIAS_ALERTA_ROJA', 1))
    amarillo = int(getattr(settings, 'INVENTARIO_DIAS_ALERTA_AMARILLA', 3))
    return rojo, max(rojo, amarillo)


def _q(valor):
    return Decimal(str(valor or 0)).quantize(TRES_DECIMALES)


def texto_cantidad(valor):
    """Cantidad para mensajes: 6,75 · 10 · -68,5 (sin ceros de más, coma decimal)."""
    texto = f"{Decimal(valor).normalize():f}"
    if '.' in texto:
        texto = texto.rstrip('0').rstrip('.')
    return texto.replace('.', ',')


def _actualizar_estado(producto):
    if producto.stock_actual <= CERO:
        producto.estado = 'Agotado'
    elif producto.estado == 'Agotado':
        producto.estado = 'Disponible'


def _guardar_stock(producto, cantidad):
    """Suma `cantidad` (positiva o negativa) al stock del producto y lo guarda."""
    producto.stock_actual = _q(_q(producto.stock_actual) + cantidad)
    _actualizar_estado(producto)
    producto.save(update_fields=['stock_actual', 'estado'])


def vencimiento_sugerido(producto, desde=None):
    """Fecha de vencimiento de un lote que llega hoy, según los días en buen estado del producto."""
    dias = min(int(producto.vida_util_dias or 0), 3650)  # un valor viejo absurdo no da error
    if dias <= 0:
        return None
    return (desde or timezone.localdate()) + timedelta(days=dias)


def _consumir_lotes(producto, cantidad, lote_preferido=None, vencidos_al_final=False):
    """
    Descuenta `cantidad` (positiva) de los lotes con existencias (vence primero, sale primero).
    Con vencidos_al_final (ventas), lo ya vencido sale de último: no se vende mercancía vencida
    mientras haya fresca, y lo vencido queda en Vencimientos para darlo de baja como merma.
    Devuelve [(lote, cantidad_tomada), ...]; lo que ningún lote cubre va como (None, resto).
    """
    lotes = list(
        LoteProducto.objects.select_for_update()
        .filter(producto=producto, cantidad_disponible__gt=0)
        .order_by(F('fecha_vencimiento').asc(nulls_last=True), 'fecha_ingreso', 'id_lote')
    )
    if vencidos_al_final:
        hoy = timezone.localdate()
        lotes.sort(key=lambda lote: bool(lote.fecha_vencimiento and lote.fecha_vencimiento < hoy))
    if lote_preferido is not None:
        lotes.sort(key=lambda lote: lote.pk != lote_preferido.pk)

    partes, restante = [], _q(cantidad)
    for lote in lotes:
        if restante <= CERO:
            break
        tomar = min(restante, lote.cantidad_disponible)
        lote.cantidad_disponible = _q(lote.cantidad_disponible - tomar)
        lote.save(update_fields=['cantidad_disponible'])
        partes.append((lote, tomar))
        restante -= tomar
    if restante > CERO:
        partes.append((None, restante))
    return partes


def _crear_lote(producto, cantidad, *, costo_unitario=None, fecha_vencimiento=None, proveedor=None,
                pedido=None, nota=''):
    if fecha_vencimiento is None:
        fecha_vencimiento = vencimiento_sugerido(producto)
    costo = Decimal(str(costo_unitario if costo_unitario is not None else (producto.costo_compra or 0)))
    return LoteProducto.objects.create(
        producto=producto,
        proveedor=proveedor or getattr(pedido, 'proveedor', None),
        pedido=pedido,
        fecha_vencimiento=fecha_vencimiento,
        cantidad_inicial=cantidad,
        cantidad_disponible=cantidad,
        costo_unitario=costo,
        nota=nota[:200],
    )


# ------------------------------------------------------------------------------
# Operaciones con nombre (lo que usan las vistas)
# ------------------------------------------------------------------------------
def descontar_detalle(detalle, producto):
    """
    Saca del stock lo vendido en una línea de venta (FEFO) y anota en la línea de qué
    lotes salió, para poder devolverlo a esos mismos lotes si la venta se anula.
    """
    cantidad = _q(detalle.cantidad)
    if cantidad <= CERO:
        return
    partes = _consumir_lotes(producto, cantidad, vencidos_al_final=True)
    detalle.lotes_salida = [
        {'lote': lote.pk, 'cantidad': str(tomado)} for lote, tomado in partes if lote is not None
    ]
    detalle.save(update_fields=['lotes_salida'])
    _guardar_stock(producto, -cantidad)


def reintegrar_detalle(detalle, producto):
    """Devuelve lo vendido en la línea a los lotes de donde salió; lo que falte entra sin lote."""
    restante = _q(detalle.cantidad)
    if restante <= CERO:
        return
    salidas = []
    for fila in detalle.lotes_salida or []:
        try:
            salidas.append((int(fila['lote']), _q(fila['cantidad'])))
        except (KeyError, TypeError, ValueError, ArithmeticError):
            continue
    lotes = {lote.pk: lote for lote in LoteProducto.objects.select_for_update().filter(
        producto=producto, pk__in=[pk for pk, _ in salidas])}
    for pk, cantidad in salidas:
        lote = lotes.get(pk)
        if lote is None or restante <= CERO or cantidad <= CERO:
            continue
        porcion = min(restante, cantidad)
        lote.cantidad_disponible = _q(lote.cantidad_disponible + porcion)
        lote.save(update_fields=['cantidad_disponible'])
        restante -= porcion
    detalle.lotes_salida = []
    detalle.save(update_fields=['lotes_salida'])
    _guardar_stock(producto, _q(detalle.cantidad))


def registrar_entrada(producto, cantidad, usuario=None, *, costo_unitario=None, fecha_vencimiento=None,
                      proveedor=None, pedido=None, nota=''):
    """Mercancía que llega: crea un lote con su vencimiento y suma al stock. Devuelve el lote."""
    cantidad = _q(cantidad)
    if cantidad <= CERO:
        raise ErrorInventario('La cantidad que entra debe ser mayor que cero.')
    if _q(producto.stock_actual) + cantidad > MAX_STOCK:
        raise ErrorInventario(f'Con esta entrada {producto.nombre} pasaría de {texto_cantidad(MAX_STOCK)} '
                              f'{producto.unidad_medida}: revise la cantidad.')
    lote = _crear_lote(producto, cantidad, costo_unitario=costo_unitario, fecha_vencimiento=fecha_vencimiento,
                       proveedor=proveedor, pedido=pedido, nota=nota)
    # Si el stock estaba negativo (se vendió sin existencias), esa parte ya salió: el lote queda
    # solo con lo que de verdad hay, así la suma de los lotes sigue igual al stock.
    faltante = max(-_q(producto.stock_actual), CERO)
    if faltante > CERO:
        lote.cantidad_disponible = max(cantidad - faltante, CERO)
        lote.save(update_fields=['cantidad_disponible'])
    _guardar_stock(producto, cantidad)
    return lote


def registrar_merma(producto, cantidad, motivo, usuario=None, *, lote=None, nota=''):
    """Saca la merma del stock (primero del lote indicado) y la deja registrada. Devuelve las mermas."""
    cantidad = _q(cantidad)
    if not isinstance(motivo, str) or motivo not in MOTIVOS_MERMA:
        raise ErrorInventario('Elija el motivo de la merma.')
    if cantidad <= CERO:
        raise ErrorInventario('La cantidad de la merma debe ser mayor que cero.')
    if lote is not None:
        if lote.producto_id != producto.pk:
            raise ErrorInventario('El lote no corresponde a ese producto.')
        if cantidad > lote.cantidad_disponible:
            raise ErrorInventario(
                f'El lote {lote.codigo} solo tiene {texto_cantidad(lote.cantidad_disponible)} {producto.unidad_medida}.')
    elif cantidad > max(_q(producto.stock_actual), CERO):
        raise ErrorInventario(
            f'No hay tanto en bodega: el stock de {producto.nombre} es {texto_cantidad(producto.stock_actual)} {producto.unidad_medida}.')

    mermas = _guardar_mermas(producto, _consumir_lotes(producto, cantidad, lote), motivo, usuario, nota)
    _guardar_stock(producto, -cantidad)
    return mermas


def _guardar_mermas(producto, partes, motivo, usuario, nota):
    """Una merma por cada lote del que salió la cantidad (lo que no tenía lote va sin lote)."""
    usuario = usuario if getattr(usuario, 'is_authenticated', False) else None
    ahora = timezone.now()
    mermas = [
        Merma(
            producto=producto, lote=lote_merma, fecha=ahora, motivo=motivo, cantidad=parte,
            costo_unitario=(lote_merma.costo_unitario if (lote_merma and lote_merma.costo_unitario)
                            else (producto.costo_compra or Decimal('0'))),
            usuario=usuario, nota=(nota or '')[:200],
        )
        for lote_merma, parte in partes
    ]
    Merma.objects.bulk_create(mermas)
    return mermas


def ajustar_por_conteo(producto, existencia_real, usuario=None, nota=''):
    """
    Deja el stock igual al conteo físico.
      - Si falta mercancía, sale de los lotes que vencen primero y queda como merma con motivo
        «Faltante en el conteo físico», para que el informe de pérdidas la cuente.
      - Si sobra, entra como un lote nuevo («Sobrante del conteo físico») al costo actual, así la
        suma de los lotes sigue igual al stock.
    """
    existencia_real = _q(existencia_real)
    if existencia_real < CERO:
        raise ErrorInventario('El conteo no puede ser negativo.')
    if existencia_real > MAX_STOCK:
        raise ErrorInventario('El conteo no es válido.')
    diferencia = existencia_real - _q(producto.stock_actual)
    if diferencia == CERO:
        return diferencia
    if diferencia < CERO:
        faltante = -diferencia
        # Si el stock estaba negativo (se vendió sin existencias), solo lo que había es faltante.
        faltante_real = min(faltante, max(_q(producto.stock_actual), CERO))
        if faltante_real > CERO:
            _guardar_mermas(producto, _consumir_lotes(producto, faltante_real), 'conteo', usuario,
                            nota or 'Conteo físico')
    else:
        # Si el stock estaba negativo, lo que se vendió sin existencias no está en ningún lote:
        # el lote nuevo es solo lo contado por encima de lo que había (así lotes = stock).
        sobrante = existencia_real - max(_q(producto.stock_actual), CERO)
        if sobrante > CERO:
            _crear_lote(producto, sobrante, nota=(nota or 'Conteo físico') + ': sobrante')
    _guardar_stock(producto, diferencia)
    return diferencia


def registrar_cambio_directo(producto, stock_anterior, usuario=None, nota='', creado=False):
    """
    Acomoda los lotes a un cambio de stock que ya guardó un formulario (panel, /gestion/ o /admin/).
    Llamar después de producto.save(): el stock no se vuelve a tocar.
      - Producto nuevo con stock: ese stock entra como su primer lote.
      - Stock que baja: sale de los lotes que vencen primero.
      - Stock que sube: queda sin lote (como en un conteo).
    """
    delta = _q(producto.stock_actual) - _q(stock_anterior)
    if delta == CERO:
        return delta
    if delta > CERO and creado:
        _crear_lote(producto, delta, nota=nota or 'Stock al crear el producto')
    elif delta < CERO:
        _consumir_lotes(producto, -delta)
    return delta


# ------------------------------------------------------------------------------
# Vencimientos
# ------------------------------------------------------------------------------
def nivel_vencimiento(fecha_vencimiento, hoy=None):
    """'vencido', 'rojo', 'amarillo', 'ok' o None (el lote no vence)."""
    if fecha_vencimiento is None:
        return None
    hoy = hoy or timezone.localdate()
    rojo, amarillo = dias_alerta()
    dias = (fecha_vencimiento - hoy).days
    if dias < 0:
        return 'vencido'
    if dias <= rojo:
        return 'rojo'
    if dias <= amarillo:
        return 'amarillo'
    return 'ok'


def lotes_con_vencimiento():
    return LoteProducto.objects.filter(cantidad_disponible__gt=0, fecha_vencimiento__isnull=False)


def conteo_alertas_vencimiento(hoy=None):
    """Lotes con existencias en rojo (incluye vencidos) y en amarillo. Una sola consulta."""
    hoy = hoy or timezone.localdate()
    rojo, amarillo = dias_alerta()
    return lotes_con_vencimiento().aggregate(
        rojo=Count('pk', filter=Q(fecha_vencimiento__lte=hoy + timedelta(days=rojo))),
        amarillo=Count('pk', filter=Q(fecha_vencimiento__gt=hoy + timedelta(days=rojo),
                                      fecha_vencimiento__lte=hoy + timedelta(days=amarillo))),
    )


# ------------------------------------------------------------------------------
# Mermas
# ------------------------------------------------------------------------------
def _rango_dias(dias, hoy):
    """Inicio (aware) de hace `dias` días locales y fin = inicio de hoy (días completos)."""
    tz = timezone.get_current_timezone()
    inicio = timezone.make_aware(datetime.combine(hoy - timedelta(days=dias), time.min), tz)
    fin = timezone.make_aware(datetime.combine(hoy, time.min), tz)
    return inicio, fin


def _valor_merma():
    """Valor a costo de una merma. Una expresión nueva por consulta."""
    return ExpressionWrapper(F('cantidad') * F('costo_unitario'),
                             output_field=DecimalField(max_digits=18, decimal_places=5))


def resumen_mermas(dias=30, hoy=None):
    """Mermas de los últimos `dias` días (incluido hoy): totales por motivo y por producto."""
    hoy = hoy or timezone.localdate()
    inicio, _ = _rango_dias(dias - 1, hoy)
    mermas = Merma.objects.filter(fecha__gte=inicio)

    total = mermas.aggregate(valor=Sum(_valor_merma()), registros=Count('pk'))
    valor_total = Decimal(str(total['valor'] or 0))
    costo_vendido = DetalleVenta.objects.filter(
        venta__estado_venta='Completada', venta__fecha_venta__gte=inicio,
    ).aggregate(c=Sum(ExpressionWrapper(F('cantidad') * F('costo_unitario'),
                                        output_field=DecimalField(max_digits=18, decimal_places=5))))['c']
    costo_vendido = Decimal(str(costo_vendido or 0))

    por_motivo = [
        {'motivo': f['motivo'], 'texto': MOTIVOS_MERMA.get(f['motivo'], f['motivo'] or 'Sin motivo'),
         'valor': float(round(f['valor'] or 0, 2)), 'registros': f['registros']}
        for f in mermas.values('motivo').annotate(valor=Sum(_valor_merma()), registros=Count('pk')).order_by('-valor')
    ]
    por_producto = [
        {'producto_id': f['producto_id'], 'nombre': f['producto__nombre'], 'unidad': f['producto__unidad_medida'],
         'cantidad': float(f['total'] or 0), 'valor': float(round(f['valor'] or 0, 2))}
        for f in mermas.values('producto_id', 'producto__nombre', 'producto__unidad_medida')
        .annotate(valor=Sum(_valor_merma()), total=Sum('cantidad')).order_by('-valor')[:15]
    ]
    recientes = [
        merma_json(m) for m in mermas.select_related('producto', 'lote', 'usuario').order_by('-fecha', '-pk')[:100]
    ]
    return {
        'dias': dias,
        'valor_total': float(round(valor_total, 2)),
        'registros': total['registros'],
        'costo_vendido': float(round(costo_vendido, 2)),
        # Cuánto se pierde por cada $100 que se vende (a costo).
        'porcentaje_sobre_vendido': float(round(valor_total / costo_vendido * 100, 1)) if costo_vendido > 0 else None,
        'por_motivo': por_motivo,
        'por_producto': por_producto,
        'recientes': recientes,
    }


def merma_json(m):
    local = timezone.localtime(m.fecha)
    return {
        'id': m.pk,
        'fecha': local.strftime('%d/%m/%Y %H:%M'),
        'fecha_iso': local.isoformat(),
        'motivo': m.motivo,
        'motivo_texto': MOTIVOS_MERMA.get(m.motivo, ''),
        'producto_id': m.producto_id,
        'producto': m.producto.nombre,
        'unidad': m.producto.unidad_medida,
        'cantidad': float(m.cantidad),
        'costo_unitario': float(m.costo_unitario),
        'valor': float(m.valor),
        'lote': m.lote.codigo if m.lote_id and m.lote else '',
        'usuario': (m.usuario.get_full_name() or m.usuario.username) if m.usuario_id and m.usuario else '',
        'nota': m.nota,
    }


def lote_json(lote, hoy=None):
    hoy = hoy or timezone.localdate()
    nivel = nivel_vencimiento(lote.fecha_vencimiento, hoy)
    return {
        'id': lote.pk,
        'codigo': lote.codigo,
        'producto_id': lote.producto_id,
        'producto': lote.producto.nombre,
        'unidad': lote.producto.unidad_medida,
        'proveedor': lote.proveedor.razon_social if lote.proveedor_id and lote.proveedor else '',
        'ingreso': timezone.localtime(lote.fecha_ingreso).strftime('%d/%m/%Y'),
        'vence': lote.fecha_vencimiento.strftime('%d/%m/%Y') if lote.fecha_vencimiento else '',
        'vence_iso': lote.fecha_vencimiento.isoformat() if lote.fecha_vencimiento else '',
        'dias': (lote.fecha_vencimiento - hoy).days if lote.fecha_vencimiento else None,
        'nivel': nivel,
        'inicial': float(lote.cantidad_inicial),
        'disponible': float(lote.cantidad_disponible),
        'costo_unitario': float(lote.costo_unitario),
        'valor': float(round(lote.cantidad_disponible * lote.costo_unitario, 2)),
    }


# ------------------------------------------------------------------------------
# Reabastecimiento
# ------------------------------------------------------------------------------
def _dia_semana_django(fecha):
    """ExtractWeekDay de Django: 1 = domingo … 7 = sábado."""
    return fecha.isoweekday() % 7 + 1


def sugerencias_reabastecimiento(dias=14, cobertura=3, hoy=None, incluir_todos=False):
    """
    Cuánto pedir de cada producto para cubrir los próximos `cobertura` días.

    La demanda sale de las ventas completadas de los últimos `dias` días completos,
    promediada por día de la semana (los fines de semana pesan lo que realmente venden),
    más la merma diaria promedio. A lo que se necesita se le resta el stock útil (sin lo
    vencido) y lo que ya está pedido al proveedor y aún no llega; se suma el stock mínimo.
    """
    hoy = hoy or timezone.localdate()
    tz = timezone.get_current_timezone()
    inicio, fin = _rango_dias(dias, hoy)

    primera = DetalleVenta.objects.filter(venta__estado_venta='Completada').aggregate(
        f=Min('venta__fecha_venta'))['f']
    if primera is not None and primera > inicio:
        inicio = timezone.make_aware(datetime.combine(timezone.localtime(primera, tz).date(), time.min), tz)
    fechas = []
    d = timezone.localtime(inicio, tz).date()
    while primera is not None and d < hoy:
        fechas.append(d)
        d += timedelta(days=1)
    n_dias = len(fechas)
    ocurrencias = defaultdict(int)
    for f in fechas:
        ocurrencias[_dia_semana_django(f)] += 1

    vendido_dow = defaultdict(lambda: defaultdict(Decimal))
    vendido_total = defaultdict(Decimal)
    if n_dias:
        filas = (
            DetalleVenta.objects.filter(
                venta__estado_venta='Completada', venta__fecha_venta__gte=inicio, venta__fecha_venta__lt=fin,
                producto__isnull=False,
            )
            .annotate(dow=ExtractWeekDay('venta__fecha_venta', tzinfo=tz))
            .values('producto_id', 'dow').annotate(q=Sum('cantidad')).order_by()
        )
        for fila in filas:
            vendido_dow[fila['producto_id']][fila['dow']] += fila['q'] or 0
            vendido_total[fila['producto_id']] += fila['q'] or 0

    merma_total = defaultdict(Decimal)
    if n_dias:
        for fila in (Merma.objects.filter(fecha__gte=inicio, fecha__lt=fin)
                     .values('producto_id').annotate(q=Sum('cantidad')).order_by()):
            merma_total[fila['producto_id']] = fila['q'] or 0

    vencido = defaultdict(Decimal)
    for fila in (lotes_con_vencimiento().filter(fecha_vencimiento__lt=hoy)
                 .values('producto_id').annotate(q=Sum('cantidad_disponible')).order_by()):
        vencido[fila['producto_id']] = fila['q'] or 0

    productos = {p.pk: p for p in Producto.objects.select_related('proveedor')}

    por_llegar = defaultdict(Decimal)
    for ped in PedidoProveedor.objects.filter(recibido_confirmado=False):
        prod = productos.get(ped.producto_id)
        if prod and ped.cantidad_pedida > 0:
            por_llegar[ped.producto_id] += ped.cantidad_pedida * prod.unidades_utiles_bulto

    proximos = [_dia_semana_django(hoy + timedelta(days=i)) for i in range(cobertura)]
    resultado = []
    for pid, prod in productos.items():
        total = vendido_total.get(pid, Decimal('0'))
        merma_dia = (merma_total.get(pid, Decimal('0')) / n_dias) if n_dias else Decimal('0')
        consumo_dia = (total / n_dias + merma_dia) if n_dias else Decimal('0')
        promedio_general = (total / n_dias) if n_dias else Decimal('0')
        demanda = Decimal('0')
        for dow in proximos:
            veces = ocurrencias.get(dow, 0)
            base = (vendido_dow[pid].get(dow, Decimal('0')) / veces) if veces else promedio_general
            demanda += base + merma_dia

        stock = max(_q(prod.stock_actual), CERO)
        stock_util = max(stock - vencido.get(pid, CERO), CERO)
        llegando = por_llegar.get(pid, Decimal('0'))
        minimo = _q(prod.stock_minimo)
        sugerido = max(Decimal('0'), demanda + minimo - stock_util - llegando)
        if sugerido > 0 and (prod.unidad_medida or '').strip().lower() not in UNIDADES_FRACCIONABLES:
            sugerido = Decimal(math.ceil(sugerido))  # unidades, bandejas, atados: se piden enteros
        if not incluir_todos and sugerido <= 0:
            continue
        if not incluir_todos and consumo_dia <= 0 and not (minimo > 0 and stock_util <= minimo):
            continue

        utiles = prod.unidades_utiles_bulto
        # Solo se habla de bultos si el producto tiene bulto configurado (costo o más de 1 unidad útil).
        tiene_bulto = bool(utiles and utiles > 0 and ((prod.costo_bulto or 0) > 0 or utiles > 1))
        bultos = math.ceil(sugerido / utiles) if (tiene_bulto and sugerido > 0) else 0
        dias_restantes = float(round(stock_util / consumo_dia, 1)) if consumo_dia > 0 else None
        if stock_util <= 0 or (dias_restantes is not None and dias_restantes < 1):
            nivel = 'urgente'
        elif (dias_restantes is not None and dias_restantes < cobertura) or (minimo > 0 and stock_util <= minimo):
            nivel = 'pronto'
        else:
            nivel = 'ok'
        resultado.append({
            'producto_id': pid,
            'nombre': prod.nombre,
            'codigo': prod.codigo_mostrar,
            'unidad': prod.unidad_medida,
            'proveedor': prod.proveedor.razon_social if prod.proveedor_id else '',
            'stock': float(stock),
            'stock_util': float(stock_util),
            'vencido': float(vencido.get(pid, 0)),
            'por_llegar': float(round(llegando, 3)),
            'stock_minimo': float(minimo),
            'vendido': float(round(total, 3)),
            'merma': float(round(merma_total.get(pid, 0), 3)),
            'consumo_diario': float(round(consumo_dia, 3)),
            'demanda_cobertura': float(round(demanda, 3)),
            'dias_restantes': dias_restantes,
            'sugerido': float(round(sugerido, 3)),
            'unidades_por_bulto': float(utiles or 0),
            'bultos': bultos,
            'costo_estimado': float(round(bultos * prod.costo_bulto, 2)) if (bultos and (prod.costo_bulto or 0) > 0) else
            float(round((bultos * utiles if bultos else sugerido) * (prod.costo_compra or 0), 2)),
            'nivel': nivel,
        })

    orden_nivel = {'urgente': 0, 'pronto': 1, 'ok': 2}
    resultado.sort(key=lambda r: (orden_nivel[r['nivel']],
                                  r['dias_restantes'] if r['dias_restantes'] is not None else 1e9,
                                  r['nombre']))
    return {
        'dias': dias,
        'dias_con_historia': n_dias,
        'cobertura': cobertura,
        'productos': resultado,
        'costo_total': float(round(sum(r['costo_estimado'] for r in resultado), 2)),
    }
