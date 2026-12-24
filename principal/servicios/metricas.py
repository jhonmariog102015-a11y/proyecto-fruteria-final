# ==============================================================================
# SERVICIO DE MÉTRICAS Y SINCRONIZACIÓN - principal/servicios/metricas.py
# Calcula métricas reales de inventario, liquidación de proveedores y ganancias
# por período (Día, Mes, Año, General) priorizando DetalleVenta real por ítem.
# ==============================================================================

import hashlib
import time
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import quote
from django.db.models import (
    Count, DecimalField, F, FloatField, Max, Q, Sum, Value,
)
from django.db.models.functions import Cast, Coalesce, NullIf, Round, TruncDate
from django.db.models.signals import post_save, post_delete
from django.utils import timezone
from ..models import (
    Producto,
    Categoria,
    Proveedor,
    PedidoProveedor,
    HistorialMercadoProveedor,
    Venta,
    DetalleVenta,
    limpiar_telefono_whatsapp,
    LoteProducto,
    Merma,
)
from .inventario import conteo_alertas_vencimiento
from .numeros import cantidad_texto, nombre_medio_pago, pesos

_CACHE_METRICAS = {
    "timestamp": 0.0,
    "data": None,
}
# Cada cambio en productos, pedidos o ventas invalida la caché al instante (señales de abajo);
# el tiempo máximo solo cubre cambios hechos desde otro proceso y el cambio de día.
_CACHE_TTL_SECONDS = 60.0


def invalidar_cache_metricas(*args, **kwargs):
    """Invalida inmediatamente la caché en memoria cuando cambia inventario, pedidos o ventas."""
    _CACHE_METRICAS["timestamp"] = 0.0
    _CACHE_METRICAS["data"] = None


for _modelo_auditado in (
    Producto,
    Categoria,
    Proveedor,
    PedidoProveedor,
    HistorialMercadoProveedor,
    Venta,
    DetalleVenta,
    LoteProducto,
    Merma,
):
    post_save.connect(invalidar_cache_metricas, sender=_modelo_auditado)
    post_delete.connect(invalidar_cache_metricas, sender=_modelo_auditado)


def _calcular_metricas_reales(usar_cache=False):
    """
    MOTOR CENTRAL DE MÉTRICAS REALES (PRODUCTOS, INVENTARIO, LIQUIDACIÓN PROVEEDORES Y GANANCIAS)
    ---------------------------------------------------------------------------------------------
    1. Valoración real del catálogo completo y parámetros de merma/bulto (Hojas 1, 2, 5 y 8).
    2. Liquidación de pedidos por proveedor, saldos pendientes y comparativo entre mercados.
    3. Ganancias netas reales calculadas línea por línea desde DetalleVenta (y respaldo ponderado
       únicamente para ventas históricas resumidas sin detalle).
    """
    ahora_ts = time.monotonic()
    if usar_cache and _CACHE_METRICAS["data"] is not None:
        if (ahora_ts - _CACHE_METRICAS["timestamp"]) < _CACHE_TTL_SECONDS:
            return _CACHE_METRICAS["data"]

    productos = list(Producto.objects.select_related('categoria', 'proveedor').all().order_by('id_producto'))
    categorias = list(Categoria.objects.annotate(num_productos=Count('productos')).order_by('nombre'))
    total_productos = len(productos)
    total_ofertas = sum(1 for p in productos if p.oferta_vigente)

    total_perecederos_p = sum(1 for p in productos if p.tipo_item in ('P', 'H'))
    total_granos_g = sum(1 for p in productos if p.tipo_item == 'G')
    total_empaques_e = sum(1 for p in productos if p.tipo_item == 'E')
    total_cambio_precio = sum(1 for p in productos if p.cambio_precio_venta)

    productos_bajo_stock = [p for p in productos if p.en_bajo_stock]
    total_bajo_stock = len(productos_bajo_stock)
    # Los «Próximamente» o sin precio no se venden todavía: no cuentan como agotados (van aparte).
    total_agotados = sum(1 for p in productos if p.agotado)
    total_proximamente = sum(1 for p in productos if p.proximamente)

    # Valoración exacta de cada producto en bodega
    inversion_total = sum((p.costo_compra * p.stock_actual) for p in productos) or Decimal('0.00')
    valor_venta_potencial = sum((p.precio_efectivo * p.stock_actual) for p in productos) or Decimal('0.00')
    ganancia_potencial = valor_venta_potencial - inversion_total
    margen_promedio = round((ganancia_potencial / inversion_total * 100), 1) if inversion_total > 0 else Decimal('0.0')

    suma_precios_unit = sum(p.precio_efectivo for p in productos) or Decimal('0.00')
    suma_margenes_unit = sum(p.margen_ganancia for p in productos) or Decimal('0.00')
    if valor_venta_potencial > 0:
        ratio_ganancia_venta = ganancia_potencial / valor_venta_potencial
    elif suma_precios_unit > 0:
        ratio_ganancia_venta = suma_margenes_unit / suma_precios_unit
    else:
        ratio_ganancia_venta = Decimal('0.30')

    productos_resumen = []
    for p in productos:
        inv_p = round(p.costo_compra * p.stock_actual, 2)
        val_p = round(p.precio_efectivo * p.stock_actual, 2)
        gan_p = round(val_p - inv_p, 2)
        tel_prov = limpiar_telefono_whatsapp(p.proveedor.telefono) if p.proveedor else ''
        productos_resumen.append({
            'id': p.id_producto,
            'id_producto': p.id_producto,
            'codigo': p.codigo_mostrar,
            'codigo_original': p.codigo or '',
            'tipo_item': p.tipo_item,
            'etiqueta_tipo_item': p.etiqueta_tipo_item,
            'nombre': p.nombre,
            'categoria': p.categoria.nombre if p.categoria else 'General',
            'categoria_id': p.categoria_id,
            'proveedor_id': p.proveedor.id_proveedor if p.proveedor else None,
            'proveedor_nombre': p.proveedor.razon_social if p.proveedor else 'Sin asignar',
            'proveedor_telefono': tel_prov,
            'costo_bulto': float(p.costo_bulto),
            'costo_bulto_anterior': float(p.costo_bulto_anterior),
            'medida_bulto': float(p.medida_bulto),
            'merma_kg': float(p.merma_kg),
            'unidades_utiles_bulto': float(p.unidades_utiles_bulto),
            'factor_utilidad': float(p.factor_utilidad),
            'porcentaje_utilidad_objetivo': int(p.porcentaje_utilidad_objetivo),
            'precio_venta_calculado_exacto': float(p.precio_venta_calculado_exacto),
            'precio_venta_sugerido_hoja3': float(p.precio_venta_sugerido_hoja3),
            'precio_venta_anterior': float(p.precio_venta_anterior),
            'cambio_precio_venta': bool(p.cambio_precio_venta),
            'diferencia_precio_venta': float(p.diferencia_precio_venta),
            'cambio_costo_compra': bool(p.cambio_costo_compra),
            'diferencia_costo_bulto': float(p.diferencia_costo_bulto),
            'redondeo_comercial': bool(p.redondeo_comercial),
            'modo_redondeo': getattr(p, 'modo_redondeo', 'cercano'),
            'costo_compra': float(p.costo_compra),
            'precio_venta_unitario': float(p.precio_venta_unitario),
            'precio_oferta': float(p.precio_oferta) if p.precio_oferta else None,
            'en_oferta': bool(p.en_oferta),  # lo que está marcado (formulario de edición)
            'oferta_vigente': bool(p.oferta_vigente),  # lo que de verdad se cobra (panel, filtros)
            'precio_efectivo': float(p.precio_efectivo),
            'porcentaje_descuento': int(p.porcentaje_descuento),
            'margen_unitario': float(p.margen_ganancia),
            'porcentaje_margen': float(round(p.porcentaje_margen, 1)),
            'stock_actual': float(p.stock_actual),
            'vida_util_dias': p.vida_util_dias,
            'stock_minimo': float(p.stock_minimo),
            'unidad_medida': p.unidad_medida,
            'origen': p.origen,
            'imagen_url': p.imagen_url or '',
            'estado': p.estado,
            'en_bajo_stock': bool(p.en_bajo_stock),
            'visible_en_tienda': bool(p.visible_en_tienda),
            'agotado': bool(p.agotado),
            'proximamente': bool(p.proximamente),
            'inversion_stock': float(inv_p),
            'venta_stock': float(val_p),
            'ganancia_stock': float(gan_p),
        })

    # Liquidación de Pedidos a Proveedores (Hojas 2, 3, 4, 6 y 7: RESUMEN PAGOS + Hoja4)
    pedidos_proveedores = list(
        PedidoProveedor.objects.select_related('producto', 'proveedor').order_by('-id_pedido')
    )
    total_bultos_pedidos = sum((ped.cantidad_pedida for ped in pedidos_proveedores), Decimal('0.0'))
    total_bultos_recibidos = sum((ped.cantidad_recibida for ped in pedidos_proveedores), Decimal('0.0'))
    total_items_requeridos_si = sum(1 for ped in pedidos_proveedores if ped.requerido == 'SI')

    mapa_resumen_prov = {}
    for ped in pedidos_proveedores:
        pid = ped.proveedor_id
        if pid not in mapa_resumen_prov:
            mapa_resumen_prov[pid] = {
                'id_proveedor': pid,
                'razon_social': ped.proveedor.razon_social,
                'telefono': ped.proveedor.telefono or '',
                'mercado_anterior': Decimal('0.00'),
                'mercado_actual': Decimal('0.00'),
                'monto_abonado': Decimal('0.00'),
                'saldo_pendiente': Decimal('0.00'),
                'bultos_pedidos': Decimal('0.0'),
                'bultos_recibidos': Decimal('0.0'),
                'items_requeridos': [],
            }
        entry = mapa_resumen_prov[pid]
        entry['mercado_anterior'] += Decimal(str(ped.pago_mercado_anterior or 0))
        entry['mercado_actual'] += ped.total_liquidacion
        entry['monto_abonado'] += Decimal(str(ped.monto_abonado or 0))
        entry['saldo_pendiente'] += ped.saldo_pendiente
        entry['bultos_pedidos'] += ped.cantidad_pedida
        entry['bultos_recibidos'] += ped.cantidad_recibida
        if ped.cantidad_pedida > 0:
            entry['items_requeridos'].append(
                f"• {ped.producto.codigo_mostrar} {ped.producto.nombre}: {cantidad_texto(ped.cantidad_pedida)} bultos "
                f"({pesos(ped.total_liquidacion)})"
            )

    resumen_pagos_proveedores = []
    total_liquidacion_mercado_actual = Decimal('0.00')
    total_liquidacion_mercado_anterior = Decimal('0.00')

    for entry in mapa_resumen_prov.values():
        m_ant = entry['mercado_anterior']
        m_act = entry['mercado_actual']
        tot_mercados = m_ant + m_act
        diff_m = m_act - m_ant
        total_liquidacion_mercado_actual += m_act
        total_liquidacion_mercado_anterior += m_ant

        tel_clean = limpiar_telefono_whatsapp(entry['telefono'])
        lineas_wa = '\n'.join(entry['items_requeridos']) if entry['items_requeridos'] else '• Sin pedidos pendientes'
        texto_wa = (
            f"Hola *{entry['razon_social']}*, enviamos la *Orden de Pedido - Al Paso Frutería*:\n"
            f"{lineas_wa}\n"
            f"*Total Liquidación Estimada:* {pesos(m_act)} COP"
        )
        wa_url = f"https://wa.me/{tel_clean}?text={quote(texto_wa)}" if tel_clean else ""

        resumen_pagos_proveedores.append({
            'id_proveedor': entry['id_proveedor'],
            'razon_social': entry['razon_social'],
            'telefono': entry['telefono'] if tel_clean else '',
            'mercado_anterior': m_ant,
            'mercado_actual': m_act,
            'monto_abonado': entry['monto_abonado'],
            'saldo_pendiente': entry['saldo_pendiente'],
            'total_mercados': tot_mercados,
            'diferencia_mercados': diff_m,
            'bultos_pedidos': entry['bultos_pedidos'],
            'bultos_recibidos': entry['bultos_recibidos'],
            'items_count': len(entry['items_requeridos']),
            'whatsapp_orden_url': wa_url,
        })

    diferencia_mercados_total = total_liquidacion_mercado_actual - total_liquidacion_mercado_anterior
    total_liquidacion_acumulada = total_liquidacion_mercado_actual + total_liquidacion_mercado_anterior

    chart_cat_labels = [cat.nombre for cat in categorias if cat.num_productos > 0]
    chart_cat_data = [cat.num_productos for cat in categorias if cat.num_productos > 0]

    # Ventas y ganancias por Día, Mes, Año y General. Todo se suma en la base de datos
    # (antes se cargaban TODAS las ventas con sus detalles en memoria en cada consulta).
    hoy = timezone.localdate()
    resumen_ventas = _resumen_ventas_sql(hoy, ratio_ganancia_venta)
    ventas_enriquecidas = _ventas_recientes_json(hoy, ratio_ganancia_venta)

    actual = resumen_ventas['actual']
    dia, mes, anio, general = actual['dia'], actual['mes'], actual['anio'], actual['general']
    total_ventas_count = general['ventas']
    total_ventas_ingresos = general['ingresos']
    total_ventas_anuladas = resumen_ventas['anuladas']
    ticket_promedio = round(total_ventas_ingresos / total_ventas_count, 2) if total_ventas_count > 0 else Decimal('0.00')

    def _pct(gan, ing):
        if ing and ing > 0:
            return float(round((gan / ing) * 100, 1))
        return 0.0

    def _periodo(label, acc):
        return {
            'label': label,
            'ventas_count': acc['ventas'],
            'ingresos': float(round(acc['ingresos'], 2)),
            'costo': float(round(acc['costo'], 2)),
            'ganancia': float(round(acc['ganancia'], 2)),
            'margen_pct': _pct(acc['ganancia'], acc['ingresos']),
        }

    ganancias_periodos = {
        'dia': _periodo('Ventas de Hoy (Día)', dia),
        'mes': _periodo('Ventas del Mes Actual', mes),
        'anio': _periodo('Ventas del Año Actual', anio),
        'general': _periodo('Todas las Ventas Registradas', general),
        'catalogo': {
            'label': 'Proyección Total en Bodega',
            'ventas_count': total_productos,
            'ingresos': float(round(valor_venta_potencial, 2)),
            'costo': float(round(inversion_total, 2)),
            'ganancia': float(round(ganancia_potencial, 2)),
            'margen_pct': float(margen_promedio),
        }
    }

    datos_panel_extra = _calcular_datos_panel(resumen_ventas, hoy, productos, pedidos_proveedores)

    resultado = {
        **datos_panel_extra,
        'productos': productos,
        'productos_resumen': productos_resumen,
        'categorias': categorias,
        'ventas_json': ventas_enriquecidas,
        'limite_ventas_panel': LIMITE_VENTAS_PANEL,
        'total_productos': total_productos,
        'total_ofertas': total_ofertas,
        'total_perecederos_p': total_perecederos_p,
        'total_granos_g': total_granos_g,
        'total_empaques_e': total_empaques_e,
        'total_cambio_precio': total_cambio_precio,
        'total_bajo_stock': total_bajo_stock,
        'productos_bajo_stock': productos_bajo_stock,
        'total_agotados': total_agotados,
        'total_proximamente': total_proximamente,
        'inversion_total': inversion_total,
        'valor_venta_potencial': valor_venta_potencial,
        'ganancia_potencial': ganancia_potencial,
        'margen_promedio': margen_promedio,
        'chart_cat_labels': chart_cat_labels,
        'chart_cat_data': chart_cat_data,
        'total_ventas_count': total_ventas_count,
        'total_ventas_anuladas': total_ventas_anuladas,
        'total_ventas_ingresos': total_ventas_ingresos,
        'ventas_hoy_count': dia['ventas'],
        'ventas_hoy_ingresos': dia['ingresos'],
        'ticket_promedio': ticket_promedio,
        'ganancias_periodos': ganancias_periodos,
        'pedidos_proveedores': pedidos_proveedores,
        'resumen_pagos_proveedores': resumen_pagos_proveedores,
        'total_liquidacion_mercado_actual': total_liquidacion_mercado_actual,
        'total_liquidacion_mercado_anterior': total_liquidacion_mercado_anterior,
        'diferencia_mercados_total': diferencia_mercados_total,
        'total_liquidacion_acumulada': total_liquidacion_acumulada,
        'total_bultos_pedidos': total_bultos_pedidos,
        'total_bultos_recibidos': total_bultos_recibidos,
        'total_items_requeridos_si': total_items_requeridos_si,
    }
    _CACHE_METRICAS["timestamp"] = ahora_ts
    _CACHE_METRICAS["data"] = resultado
    return resultado


# ------------------------------------------------------------------------------
# VENTAS CALCULADAS EN LA BASE DE DATOS
# Las sumas por período, la serie de 30 días, los medios de pago y el top de productos
# se hacen con agregaciones SQL: el tiempo ya no crece con el historial completo.
# Solo las ventas más recientes (LIMITE_VENTAS_PANEL) se envían una por una al panel.
# ------------------------------------------------------------------------------
PERIODOS_PANEL = ('dia', 'mes', 'anio', 'general')
LIMITE_VENTAS_PANEL = 1000
_DEC = DecimalField(max_digits=18, decimal_places=2)
_CERO = Value(Decimal('0.00'), output_field=_DEC)


def _inicio_dia(fecha):
    return timezone.make_aware(datetime.combine(fecha, datetime.min.time()))


def _rango(desde, hasta):
    """Q de fecha_venta en [desde, hasta) usando días locales (America/Bogota)."""
    return Q(fecha_venta__gte=_inicio_dia(desde), fecha_venta__lt=_inicio_dia(hasta))


def _mes_siguiente(fecha):
    return fecha.replace(year=fecha.year + 1, month=1, day=1) if fecha.month == 12 else fecha.replace(month=fecha.month + 1, day=1)


def _filtros_periodos(hoy):
    """Filtros del período actual y del anterior (para comparar) de Hoy, Mes y Año."""
    ini_mes = hoy.replace(day=1)
    ini_mes_ant = (ini_mes - timedelta(days=1)).replace(day=1)
    ini_anio = hoy.replace(month=1, day=1)
    actual = {
        'dia': _rango(hoy, hoy + timedelta(days=1)),
        'mes': _rango(ini_mes, _mes_siguiente(ini_mes)),
        'anio': _rango(ini_anio, ini_anio.replace(year=hoy.year + 1)),
        'general': Q(),
    }
    anterior = {
        'dia': _rango(hoy - timedelta(days=1), hoy),
        'mes': _rango(ini_mes_ant, ini_mes),
        'anio': _rango(ini_anio.replace(year=hoy.year - 1), ini_anio),
    }
    return actual, anterior


# Ganancia histórica: cada línea de venta (DetalleVenta) guarda el costo unitario del momento en que
# se vendió, y las métricas usan ese costo, así que cambiar después el costo del producto no altera
# la ganancia de ventas pasadas. Solo las ventas antiguas SIN líneas de productos (ventas rápidas por
# monto o anteriores al detalle) se estiman con el margen promedio del catálogo de HOY: esa cifra sí
# cambia cuando cambian los costos, y el panel la marca como «estimada».
def _ventas_completadas(ratio):
    """
    Ventas completadas con su costo real (líneas) y, para las ventas antiguas sin detalle
    de productos, la ganancia estimada con el margen promedio del catálogo (ratio).
    """
    return Venta.objects.filter(estado_venta='Completada').annotate(
        ganancia_estimada=Round(
            Cast(F('total_neto'), FloatField()) * Value(float(ratio), output_field=FloatField()), 2,
            output_field=_DEC,
        ),
    ).order_by()


def _sumas(prefijo, q):
    """Agregaciones de un período: nº ventas, ingresos, costo real y neto de ventas sin detalle."""
    return {
        f'{prefijo}__n': Count('pk', filter=q),
        f'{prefijo}__ing': Sum('total_neto', filter=q),
        f'{prefijo}__cos': Sum('costo_lineas', filter=q & Q(num_lineas__gt=0)),
        f'{prefijo}__sin': Sum('total_neto', filter=q & Q(num_lineas=0)),
        f'{prefijo}__gsin': Sum('ganancia_estimada', filter=q & Q(num_lineas=0)),
    }


def _acumulador_desde(fila, prefijo):
    """
    Convierte las sumas SQL en ingresos, costo y ganancia del período. Las ventas antiguas
    sin detalle de productos usan el margen promedio del catálogo (ratio), como antes.
    """
    d = lambda k: Decimal(str(fila.get(f'{prefijo}__{k}') or 0))  # noqa: E731
    ingresos, costo_real, neto_sin, ganancia_sin = d('ing'), d('cos'), d('sin'), d('gsin')
    costo = costo_real + (neto_sin - ganancia_sin)
    return {
        'ingresos': ingresos,
        'costo': costo,
        'ganancia': ingresos - costo,
        'ventas': int(fila.get(f'{prefijo}__n') or 0),
    }


def _resumen_ventas_sql(hoy, ratio):
    actual_q, anterior_q = _filtros_periodos(hoy)
    completadas = _ventas_completadas(ratio)

    aggs = {}
    for k, q in actual_q.items():
        aggs.update(_sumas(f'a_{k}', q))
    for k, q in anterior_q.items():
        aggs.update(_sumas(f'p_{k}', q))
    fila = completadas.aggregate(**aggs)
    actual = {k: _acumulador_desde(fila, f'a_{k}') for k in actual_q}
    anterior = {k: _acumulador_desde(fila, f'p_{k}') for k in anterior_q}

    # Serie de los últimos 30 días (agrupada por día local).
    inicio_serie = hoy - timedelta(days=29)
    serie = {inicio_serie + timedelta(days=i): _acumulador() for i in range(30)}
    filas_serie = (
        completadas.filter(_rango(inicio_serie, hoy + timedelta(days=1)))
        .annotate(dia=TruncDate('fecha_venta', tzinfo=timezone.get_current_timezone()))
        .values('dia').annotate(**_sumas('s', Q()))
    )
    for f in filas_serie:
        if f['dia'] in serie:
            serie[f['dia']] = _acumulador_desde(f, 's')

    # Medios de pago por período.
    medios = {k: {} for k in PERIODOS_PANEL}
    aggs_medios = {}
    for k, q in actual_q.items():
        aggs_medios[f'{k}__n'] = Count('pk', filter=q)
        aggs_medios[f'{k}__ing'] = Sum('total_neto', filter=q)
    for f in Venta.objects.filter(estado_venta='Completada').order_by().values('medio_pago').annotate(**aggs_medios):
        medio = nombre_medio_pago(f['medio_pago'])
        for k in PERIODOS_PANEL:
            if f[f'{k}__n']:
                m = medios[k].setdefault(medio, {'medio': medio, 'ingresos': Decimal('0.00'), 'ventas': 0})
                m['ingresos'] += Decimal(str(f[f'{k}__ing'] or 0))
                m['ventas'] += f[f'{k}__n']

    # Top de productos: el descuento de cada venta se reparte entre sus líneas en proporción
    # a lo vendido, para que la suma del top cuadre con la ganancia neta del período.
    lineas = DetalleVenta.objects.filter(venta__estado_venta='Completada').annotate(
        ingreso_linea=Coalesce(
            # Cast a REAL: en SQLite, con valores enteros, la división sería entera (truncada).
            Cast(F('subtotal'), FloatField()) * F('venta__total_neto') / NullIf(F('venta__subtotal_lineas'), _CERO),
            F('subtotal'), output_field=_DEC,
        ),
        costo_linea=Round(F('cantidad') * F('costo_unitario'), 2, output_field=_DEC),
    ).order_by()
    aggs_top = {}
    for k, q in actual_q.items():
        qv = Q(**{f'venta__{c}': v for c, v in q.children}) if q.children else Q()
        aggs_top[f'{k}__ing'] = Sum('ingreso_linea', filter=qv)
        aggs_top[f'{k}__cos'] = Sum('costo_linea', filter=qv)
        aggs_top[f'{k}__cant'] = Sum('cantidad', filter=qv)
        aggs_top[f'{k}__n'] = Count('pk', filter=qv)
    top = {k: {} for k in PERIODOS_PANEL}
    for f in lineas.values('producto_id', 'nombre_producto').annotate(**aggs_top):
        clave = f['producto_id'] or f['nombre_producto']
        for k in PERIODOS_PANEL:
            if not f[f'{k}__n']:
                continue
            t = top[k].setdefault(clave, {
                'nombre': f['nombre_producto'] or 'Producto',
                'ganancia': Decimal('0.00'), 'ingresos': Decimal('0.00'), 'cantidad': Decimal('0'),
            })
            ingreso = Decimal(str(f[f'{k}__ing'] or 0))
            t['ingresos'] += ingreso
            t['ganancia'] += ingreso - Decimal(str(f[f'{k}__cos'] or 0))
            t['cantidad'] += Decimal(str(f[f'{k}__cant'] or 0))

    conteos = Venta.objects.aggregate(
        anuladas=Count('pk', filter=Q(estado_venta='Anulada')),
        pendientes=Count('pk', filter=Q(estado_venta='Pendiente')),
    )
    return {
        'actual': actual,
        'anterior': anterior,
        'serie': serie,
        'medios': medios,
        'top': top,
        'hay_detalle': DetalleVenta.objects.filter(venta__estado_venta='Completada').exists(),
        'anuladas': conteos['anuladas'],
        'pendientes': conteos['pendientes'],
    }


def _ventas_recientes_json(hoy, ratio):
    """Las LIMITE_VENTAS_PANEL ventas más recientes para el historial del panel."""
    recientes = (
        Venta.objects.select_related('id_usuario_cajero')
        .order_by('-fecha_venta', '-id_venta')[:LIMITE_VENTAS_PANEL]
    )
    filas = []
    for v in recientes:
        f_local = timezone.localtime(v.fecha_venta)
        neto = v.total_neto or Decimal('0.00')
        if v.estado_venta == 'Anulada':
            ganancia_v, costo_v, es_exacta = Decimal('0.00'), Decimal('0.00'), v.num_lineas > 0
        elif v.num_lineas:
            costo_v = round(Decimal(str(v.costo_lineas)), 2)
            ganancia_v, es_exacta = round(neto - costo_v, 2), True
        else:
            ganancia_v = round(neto * ratio, 2)
            costo_v, es_exacta = round(neto - ganancia_v, 2), False
        filas.append({
            'id_venta': v.id_venta,
            'cajero': v.id_usuario_cajero.username.capitalize() if v.id_usuario_cajero else 'Sistema',
            'id_cliente': v.id_cliente,
            'fecha_str': f_local.strftime('%d/%m/%Y'),
            'hora_str': f_local.strftime('%I:%M %p'),
            'origen_venta': v.origen_venta or 'Tienda Física',
            'medio_pago': v.medio_pago or 'Efectivo',
            'subtotal': float(v.subtotal or 0),
            'descuento': float(v.descuento or 0),
            'total_neto': float(neto),
            'costo_estimado': float(costo_v),
            'ganancia_estimada': float(ganancia_v),
            'es_ganancia_exacta': es_exacta,
            'items_count': v.num_lineas,
            'estado_venta': v.estado_venta or 'Completada',
            'es_hoy': f_local.date() == hoy,
            'es_mes': (f_local.year, f_local.month) == (hoy.year, hoy.month),
            'es_anio': f_local.year == hoy.year,
        })
    return filas


# ------------------------------------------------------------------------------
# DATOS DEL PANEL (gráficas por día, comparativos entre períodos y top de productos)
# ------------------------------------------------------------------------------
def _acumulador():
    return {'ingresos': Decimal('0.00'), 'costo': Decimal('0.00'), 'ganancia': Decimal('0.00'), 'ventas': 0}


def _cerrar_acumulador(acc):
    ingresos = acc['ingresos']
    return {
        'ingresos': float(round(ingresos, 2)),
        'costo': float(round(acc['costo'], 2)),
        'ganancia': float(round(acc['ganancia'], 2)),
        'ventas': acc['ventas'],
        'ticket': float(round(ingresos / acc['ventas'], 2)) if acc['ventas'] else 0.0,
        'margen_pct': float(round(acc['ganancia'] / ingresos * 100, 1)) if ingresos > 0 else 0.0,
    }


def _firma_pedidos(pedidos_proveedores):
    campos = ('pk', 'producto_id', 'proveedor_id', 'fecha_mercado', 'cantidad_pedida', 'cantidad_recibida',
              'recibido_confirmado', 'costo_bulto', 'pago_mercado_anterior', 'monto_abonado', 'estado_pago')
    filas = sorted(tuple(str(getattr(p, c)) for c in campos) for p in pedidos_proveedores)
    proveedores = list(Proveedor.objects.order_by('pk').values_list())
    historial = HistorialMercadoProveedor.objects.aggregate(n=Count('pk'), ultimo=Max('pk'))
    crudo = repr((filas, proveedores, historial)).encode('utf-8')
    return hashlib.sha256(crudo).hexdigest()[:12]


def _calcular_datos_panel(resumen, hoy, productos, pedidos_proveedores):
    """
    - serie_30_dias: ingresos, costo y ganancia por día (fecha local) de los últimos 30 días.
    - periodos_comparados: totales de Hoy / Mes / Año / Todo con el período anterior para comparar.
    - top_productos: 10 productos con más ganancia real (DetalleVenta) por período.
    - medios_pago: ingresos y nº de ventas por medio de pago por período.
    - pendientes: cosas que requieren acción hoy.
    """
    periodos_comparados = {}
    for k in PERIODOS_PANEL:
        periodos_comparados[k] = _cerrar_acumulador(resumen['actual'][k])
        previo = resumen['anterior'].get(k)
        periodos_comparados[k]['anterior'] = _cerrar_acumulador(previo) if previo else None

    def _top_lista(dic):
        filas = sorted(dic.values(), key=lambda x: x['ganancia'], reverse=True)[:10]
        return [{
            'nombre': f['nombre'], 'ganancia': float(round(f['ganancia'], 2)),
            'ingresos': float(round(f['ingresos'], 2)), 'cantidad': float(f['cantidad']),
        } for f in filas]

    top_productos = {k: _top_lista(resumen['top'][k]) for k in PERIODOS_PANEL}
    # Sin ventas con detalle: se muestra el margen unitario del catálogo, marcado como estimado.
    top_catalogo = [{
        'nombre': p.nombre, 'ganancia': float(round(p.margen_ganancia, 2)),
        'ingresos': float(round(p.precio_efectivo, 2)), 'cantidad': 1.0,
    } for p in sorted(
        (p for p in productos if p.visible_en_tienda and p.precio_efectivo > 0),
        key=lambda p: p.margen_ganancia, reverse=True,
    )[:10]]

    medios_pago = {
        k: sorted(
            ({'medio': m['medio'], 'ingresos': float(round(m['ingresos'], 2)), 'ventas': m['ventas']}
             for m in resumen['medios'][k].values()),
            key=lambda x: x['ingresos'], reverse=True,
        )
        for k in PERIODOS_PANEL
    }

    serie_30_dias = [{
        'fecha': f.isoformat(),
        'etiqueta': f.strftime('%d/%m'),
        'ingresos': float(round(acc['ingresos'], 2)),
        'ganancia': float(round(acc['ganancia'], 2)),
        'ventas': acc['ventas'],
    } for f, acc in sorted(resumen['serie'].items())]

    alertas_lotes = conteo_alertas_vencimiento(hoy)
    pendientes = {
        'pedidos_por_recibir': sum(
            1 for ped in pedidos_proveedores if ped.cantidad_pedida > 0 and not ped.recibido_confirmado
        ),
        'ventas_pendientes': resumen['pendientes'],
        'lotes_rojo': alertas_lotes['rojo'],
        'lotes_amarillo': alertas_lotes['amarillo'],
        # Huella de las tablas de proveedores (se dibujan en el servidor): si cambia cualquier
        # pedido, cantidad, pago o proveedor, el panel ofrece recargar.
        'firma_pedidos': _firma_pedidos(pedidos_proveedores),
    }

    return {
        'serie_30_dias': serie_30_dias,
        'periodos_comparados': periodos_comparados,
        'top_productos': top_productos,
        'top_productos_catalogo': top_catalogo,
        'top_productos_es_estimado': not resumen['hay_detalle'],
        'medios_pago': medios_pago,
        'pendientes': pendientes,
    }
