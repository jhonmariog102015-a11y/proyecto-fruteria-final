# ==============================================================================
# SERVICIO DE MÉTRICAS Y SINCRONIZACIÓN - principal/servicios/metricas.py
# Calcula métricas reales de inventario, liquidación de proveedores y ganancias
# por período (Día, Mes, Año, General) priorizando DetalleVenta real por ítem.
# ==============================================================================

import time
from decimal import Decimal
from urllib.parse import quote
from django.db.models import Count
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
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
)

_CACHE_METRICAS = {
    "timestamp": 0.0,
    "data": None,
}
_CACHE_TTL_SECONDS = 2.0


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
):
    post_save.connect(invalidar_cache_metricas, sender=_modelo_auditado)
    post_delete.connect(invalidar_cache_metricas, sender=_modelo_auditado)


def _sincronizar_datos_excel_iniciales():
    """
    Auxiliar legado (SOLO para uso explícito en comandos de demostración/semilla).
    Ya NO se ejecuta durante el ciclo GET de /dashboard/ para no inventar ni sobrescribir datos.
    """
    return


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
    total_ofertas = sum(1 for p in productos if p.en_oferta)

    total_perecederos_p = sum(1 for p in productos if p.tipo_item in ('P', 'H'))
    total_granos_g = sum(1 for p in productos if p.tipo_item == 'G')
    total_empaques_e = sum(1 for p in productos if p.tipo_item == 'E')
    total_cambio_precio = sum(1 for p in productos if p.cambio_precio_venta)

    productos_bajo_stock = [p for p in productos if p.stock_actual <= p.stock_minimo]
    total_bajo_stock = len(productos_bajo_stock)
    total_agotados = sum(1 for p in productos if p.stock_actual <= 0 or p.estado == 'Agotado')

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
            'tipo_item': p.tipo_item,
            'etiqueta_tipo_item': p.etiqueta_tipo_item,
            'nombre': p.nombre,
            'categoria': p.categoria.nombre if p.categoria else 'General',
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
            'en_oferta': bool(p.en_oferta),
            'precio_efectivo': float(p.precio_efectivo),
            'porcentaje_descuento': int(p.porcentaje_descuento),
            'margen_unitario': float(p.margen_ganancia),
            'porcentaje_margen': float(round(p.porcentaje_margen, 1)),
            'stock_actual': float(p.stock_actual),
            'stock_minimo': float(p.stock_minimo),
            'unidad_medida': p.unidad_medida,
            'origen': p.origen,
            'estado': p.estado,
            'visible_en_tienda': bool(p.visible_en_tienda),
            'agotado': bool(p.stock_actual <= 0 or p.estado == 'Agotado'),
            'inversion_stock': float(inv_p),
            'venta_stock': float(val_p),
            'ganancia_stock': float(gan_p),
            'inversion_total_prod': float(inv_p),
            'valor_venta_prod': float(val_p),
            'ganancia_total_prod': float(gan_p),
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
                f"• {ped.producto.codigo_mostrar} {ped.producto.nombre}: {ped.cantidad_pedida:g} bultos (${ped.total_liquidacion:,.0f})"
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
            f"*Total Liquidación Estimada:* ${m_act:,.0f} COP"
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

    chart_cat_labels = [cat.nombre for cat in categorias if cat.num_productos > 0]
    chart_cat_data = [cat.num_productos for cat in categorias if cat.num_productos > 0]

    chart_prod_labels = [p.nombre for p in productos]
    chart_prod_costos = [float(p.costo_compra) for p in productos]
    chart_prod_precios = [float(p.precio_efectivo) for p in productos]
    chart_prod_margenes = [float(p.margen_ganancia) for p in productos]

    # Ventas y cálculo de ganancias por Día, Mes, Año y General (priorizando DetalleVenta real)
    ahora_local = timezone.localtime(timezone.now())
    hoy = ahora_local.date()
    ventas = list(
        Venta.objects.select_related('id_usuario_cajero')
        .prefetch_related('detalles')
        .all()
        .order_by('-fecha_venta')
    )

    ventas_enriquecidas = []
    ingresos_dia = Decimal('0.00')
    ganancia_dia = Decimal('0.00')
    costo_dia = Decimal('0.00')
    count_dia = 0

    ingresos_mes = Decimal('0.00')
    ganancia_mes = Decimal('0.00')
    costo_mes = Decimal('0.00')
    count_mes = 0

    ingresos_anio = Decimal('0.00')
    ganancia_anio = Decimal('0.00')
    costo_anio = Decimal('0.00')
    count_anio = 0

    total_ventas_ingresos = Decimal('0.00')
    total_ventas_ganancia = Decimal('0.00')
    total_ventas_costo = Decimal('0.00')
    count_general_activas = 0

    for v in ventas:
        f_local = timezone.localtime(v.fecha_venta) if v.fecha_venta else ahora_local
        es_hoy = (f_local.date() == hoy)
        es_mes = (f_local.year == hoy.year and f_local.month == hoy.month)
        es_anio = (f_local.year == hoy.year)

        neto = v.total_neto or Decimal('0.00')
        detalles_v = list(v.detalles.all())

        if v.estado_venta == 'Anulada':
            ganancia_v = Decimal('0.00')
            costo_v = Decimal('0.00')
            es_exacta = bool(detalles_v)
        elif detalles_v:
            # Ganancia y costo 100% reales tomados de los ítems vendidos en DetalleVenta
            costo_v = round(sum((d.costo_total for d in detalles_v), Decimal('0.00')), 2)
            ganancia_v = round(neto - costo_v, 2)
            es_exacta = True
        else:
            # Respaldo ponderado solo para ventas resumidas sin desglose de ítems
            ganancia_v = round(neto * ratio_ganancia_venta, 2)
            costo_v = round(neto - ganancia_v, 2)
            es_exacta = False

        v.ganancia_estimada = ganancia_v
        v.costo_estimado = costo_v
        v.es_ganancia_exacta = es_exacta
        v.es_hoy = es_hoy
        v.es_mes = es_mes
        v.es_anio = es_anio

        if v.estado_venta != 'Anulada':
            count_general_activas += 1
            total_ventas_ingresos += neto
            total_ventas_ganancia += ganancia_v
            total_ventas_costo += costo_v

            if es_hoy:
                count_dia += 1
                ingresos_dia += neto
                ganancia_dia += ganancia_v
                costo_dia += costo_v
            if es_mes:
                count_mes += 1
                ingresos_mes += neto
                ganancia_mes += ganancia_v
                costo_mes += costo_v
            if es_anio:
                count_anio += 1
                ingresos_anio += neto
                ganancia_anio += ganancia_v
                costo_anio += costo_v

        ventas_enriquecidas.append({
            'id_venta': v.id_venta,
            'cajero': v.id_usuario_cajero.username.capitalize() if v.id_usuario_cajero else 'Sistema',
            'id_cliente': v.id_cliente,
            'fecha_str': f_local.strftime('%d/%m/%Y'),
            'hora_str': f_local.strftime('%H:%M %p'),
            'origen_venta': v.origen_venta or 'Tienda Física',
            'medio_pago': v.medio_pago or 'Efectivo',
            'subtotal': float(v.subtotal or 0),
            'descuento': float(v.descuento or 0),
            'total_neto': float(neto),
            'costo_estimado': float(costo_v),
            'ganancia_estimada': float(ganancia_v),
            'es_ganancia_exacta': es_exacta,
            'items_count': len(detalles_v),
            'estado_venta': v.estado_venta or 'Completada',
            'es_hoy': es_hoy,
            'es_mes': es_mes,
            'es_anio': es_anio,
        })

    total_ventas_count = len(ventas)
    ticket_promedio = round(total_ventas_ingresos / count_general_activas, 2) if count_general_activas > 0 else Decimal('0.00')

    def _pct(gan, ing):
        if ing and ing > 0:
            return float(round((gan / ing) * 100, 1))
        return 0.0

    margen_venta_pct = _pct(total_ventas_ganancia, total_ventas_ingresos) or float(round(ratio_ganancia_venta * 100, 1))

    ganancias_periodos = {
        'dia': {
            'label': 'Ventas de Hoy (Día)',
            'count': count_dia,
            'ventas_count': count_dia,
            'ingresos': float(round(ingresos_dia, 2)),
            'costo': float(round(costo_dia, 2)),
            'ganancia': float(round(ganancia_dia, 2)),
            'margen_pct': _pct(ganancia_dia, ingresos_dia),
        },
        'mes': {
            'label': 'Ventas del Mes Actual',
            'count': count_mes,
            'ventas_count': count_mes,
            'ingresos': float(round(ingresos_mes, 2)),
            'costo': float(round(costo_mes, 2)),
            'ganancia': float(round(ganancia_mes, 2)),
            'margen_pct': _pct(ganancia_mes, ingresos_mes),
        },
        'anio': {
            'label': 'Ventas del Año Actual',
            'count': count_anio,
            'ventas_count': count_anio,
            'ingresos': float(round(ingresos_anio, 2)),
            'costo': float(round(costo_anio, 2)),
            'ganancia': float(round(ganancia_anio, 2)),
            'margen_pct': _pct(ganancia_anio, ingresos_anio),
        },
        'general': {
            'label': 'Todas las Ventas Registradas',
            'count': count_general_activas,
            'ventas_count': count_general_activas,
            'ingresos': float(round(total_ventas_ingresos, 2)),
            'costo': float(round(total_ventas_costo, 2)),
            'ganancia': float(round(total_ventas_ganancia, 2)),
            'margen_pct': _pct(total_ventas_ganancia, total_ventas_ingresos),
        },
        'catalogo': {
            'label': 'Proyección Total en Bodega',
            'count': total_productos,
            'ventas_count': total_productos,
            'ingresos': float(round(valor_venta_potencial, 2)),
            'costo': float(round(inversion_total, 2)),
            'ganancia': float(round(ganancia_potencial, 2)),
            'margen_pct': float(margen_promedio),
        }
    }

    historial_mercados = list(
        HistorialMercadoProveedor.objects.select_related('producto', 'proveedor').order_by('-fecha_mercado', '-id_historial')[:50]
    )

    resultado = {
        'productos': productos,
        'productos_resumen': productos_resumen,
        'categorias': categorias,
        'ventas': ventas,
        'ventas_json': ventas_enriquecidas,
        'total_productos': total_productos,
        'total_ofertas': total_ofertas,
        'total_perecederos_p': total_perecederos_p,
        'total_granos_g': total_granos_g,
        'total_empaques_e': total_empaques_e,
        'total_cambio_precio': total_cambio_precio,
        'total_bajo_stock': total_bajo_stock,
        'productos_bajo_stock': productos_bajo_stock,
        'total_agotados': total_agotados,
        'inversion_total': inversion_total,
        'inversion_total_cop': f"{int(inversion_total):,}".replace(",", "."),
        'valor_venta_potencial': valor_venta_potencial,
        'ganancia_potencial': ganancia_potencial,
        'margen_promedio': margen_promedio,
        'ratio_ganancia_pct': round(Decimal(str(margen_venta_pct)), 1),
        'chart_cat_labels': chart_cat_labels,
        'chart_cat_data': chart_cat_data,
        'chart_prod_labels': chart_prod_labels,
        'chart_prod_costos': chart_prod_costos,
        'chart_prod_precios': chart_prod_precios,
        'chart_prod_margenes': chart_prod_margenes,
        'total_ventas_count': total_ventas_count,
        'total_ventas_ingresos': total_ventas_ingresos,
        'total_ventas_ganancia': total_ventas_ganancia,
        'ventas_hoy_count': count_dia,
        'ventas_hoy_ingresos': ingresos_dia,
        'ganancia_dia': ganancia_dia,
        'ingresos_mes': ingresos_mes,
        'ganancia_mes': ganancia_mes,
        'count_mes': count_mes,
        'ingresos_anio': ingresos_anio,
        'ganancia_anio': ganancia_anio,
        'count_anio': count_anio,
        'ticket_promedio': ticket_promedio,
        'ganancias_periodos': ganancias_periodos,
        'pedidos_proveedores': pedidos_proveedores,
        'historial_mercados': historial_mercados,
        'resumen_pagos_proveedores': resumen_pagos_proveedores,
        'total_liquidacion_mercado_actual': total_liquidacion_mercado_actual,
        'total_liquidacion_mercado_anterior': total_liquidacion_mercado_anterior,
        'diferencia_mercados_total': diferencia_mercados_total,
        'total_bultos_pedidos': total_bultos_pedidos,
        'total_bultos_recibidos': total_bultos_recibidos,
        'total_items_requeridos_si': total_items_requeridos_si,
    }
    _CACHE_METRICAS["timestamp"] = ahora_ts
    _CACHE_METRICAS["data"] = resultado
    return resultado
