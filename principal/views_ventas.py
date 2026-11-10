# ==============================================================================
# VISTAS DE VENTAS, DETALLE DE VENTA Y API EN TIEMPO REAL - principal/views_ventas.py
# Gestiona transacciones de venta con DetalleVenta real, descuento/restauración
# atómica de stock y separación estricta entre API administrativa y API pública.
# ==============================================================================

import csv
import hashlib
import json
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.contrib.auth.models import User
from django.db import transaction
from django.http import HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from .models import Producto, Venta, DetalleVenta
from .permisos import personal_requerido
from .servicios.metricas import _calcular_metricas_reales


def _extraer_datos_venta(post_data):
    """
    Extrae, sanea y valida los campos numéricos y de estado de una transacción de venta,
    previniendo errores 500 por valores vacíos o malformados.
    """
    id_cliente_raw = post_data.get('id_cliente', '')
    origen_venta = (post_data.get('origen_venta') or 'Tienda Física').strip()
    subtotal_raw = str(post_data.get('subtotal') or '0').strip()
    descuento_raw = str(post_data.get('descuento') or '0').strip()
    total_neto_raw = str(post_data.get('total_neto') or '').strip()
    medio_pago = (post_data.get('medio_pago') or 'Efectivo').strip()
    estado_venta = (post_data.get('estado_venta') or 'Completada').strip()

    try:
        subtotal = max(Decimal('0.00'), Decimal(subtotal_raw)) if subtotal_raw else Decimal('0.00')
    except Exception:
        subtotal = Decimal('0.00')

    try:
        descuento = max(Decimal('0.00'), Decimal(descuento_raw)) if descuento_raw else Decimal('0.00')
    except Exception:
        descuento = Decimal('0.00')

    if descuento > subtotal:
        descuento = subtotal

    try:
        total_neto = Decimal(total_neto_raw) if total_neto_raw else (subtotal - descuento)
        if total_neto < Decimal('0.00'):
            total_neto = Decimal('0.00')
    except Exception:
        total_neto = subtotal - descuento

    cli_id = int(id_cliente_raw) if id_cliente_raw and str(id_cliente_raw).strip().isdigit() else None

    return {
        'id_cliente': cli_id,
        'origen_venta': origen_venta,
        'subtotal': subtotal,
        'descuento': descuento,
        'total_neto': total_neto,
        'medio_pago': medio_pago,
        'estado_venta': estado_venta,
    }


def _extraer_items_post_venta(post_data):
    """
    Extrae las líneas de productos enviados desde el modal del Dashboard ('items_json'
    o selección directa 'producto_id' + 'cantidad_fruta').
    """
    items_raw = post_data.get('items_json', '').strip()
    if items_raw:
        try:
            parsed = json.loads(items_raw)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass

    prod_id = str(post_data.get('producto_id') or post_data.get('nv_sel_fruta') or '').strip()
    cant_raw = str(post_data.get('cantidad_fruta') or post_data.get('nv_cant_fruta') or '').strip()
    if prod_id.isdigit() and cant_raw:
        try:
            cant = Decimal(cant_raw.replace(',', '.'))
            if cant > 0:
                return [{'id': prod_id, 'cantidad': str(cant)}]
        except Exception:
            pass
    return []


def _sincronizar_stock_venta(venta, revertir=False):
    """
    Aplica o revierte de forma atómica el descuento de stock de los productos asociados
    a una Venta a través de sus registros DetalleVenta.
    """
    detalles = list(venta.detalles.select_related('producto').all())
    if not detalles:
        return

    debe_descontar = (not revertir) and (venta.estado_venta == 'Completada')

    if debe_descontar and not venta.stock_descontado:
        for d in detalles:
            if d.producto_id:
                prod = Producto.objects.select_for_update().filter(pk=d.producto_id).first()
                if prod:
                    nuevo_stock = max(Decimal('0.000'), round(Decimal(str(prod.stock_actual or 0)) - d.cantidad, 3))
                    prod.stock_actual = nuevo_stock
                    if nuevo_stock <= Decimal('0.000'):
                        prod.estado = 'Agotado'
                    prod.save()
        venta.stock_descontado = True
        venta.save(update_fields=['stock_descontado'])

    elif (not debe_descontar) and venta.stock_descontado:
        for d in detalles:
            if d.producto_id:
                prod = Producto.objects.select_for_update().filter(pk=d.producto_id).first()
                if prod:
                    nuevo_stock = round(Decimal(str(prod.stock_actual or 0)) + d.cantidad, 3)
                    prod.stock_actual = nuevo_stock
                    if nuevo_stock > Decimal('0.000') and prod.estado == 'Agotado':
                        prod.estado = 'Disponible'
                    prod.save()
        venta.stock_descontado = False
        if not revertir:
            venta.save(update_fields=['stock_descontado'])


def _guardar_detalles_venta(venta, items_list):
    """
    Reconstruye las líneas DetalleVenta de una venta a partir de una lista de diccionarios
    [{'id': ..., 'nombre': ..., 'precio': ..., 'cantidad': ...}], tomando el costo real
    del producto en base de datos.
    """
    if not isinstance(items_list, list) or not items_list:
        return

    if venta.stock_descontado:
        _sincronizar_stock_venta(venta, revertir=True)

    venta.detalles.all().delete()

    for item in items_list:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get('id') or item.get('producto_id') or '').strip()
        try:
            cantidad = Decimal(str(item.get('cantidad', 1)).replace(',', '.'))
        except Exception:
            cantidad = Decimal('0.000')
        if cantidad <= Decimal('0.000'):
            continue

        prod = Producto.objects.filter(pk=int(raw_id)).first() if raw_id.isdigit() else None
        try:
            precio_item = Decimal(str(item.get('precio', 0)))
        except Exception:
            precio_item = Decimal('0.00')

        if prod:
            nombre_prod = prod.nombre
            if precio_item <= Decimal('0.00'):
                precio_item = prod.precio_efectivo
            costo_unit = prod.costo_unitario_real_bulto if prod.costo_bulto > 0 else prod.costo_compra
        else:
            nombre_prod = str(item.get('nombre') or 'Producto Frutería')[:120]
            # Si no existe el producto en BD, estimar costo al 68% del precio de venta
            costo_unit = round(precio_item * Decimal('0.68'), 2) if precio_item > 0 else Decimal('0.00')

        subtotal_linea = round(cantidad * precio_item, 2)
        DetalleVenta.objects.create(
            venta=venta,
            producto=prod,
            nombre_producto=nombre_prod,
            cantidad=cantidad,
            precio_unitario=precio_item,
            costo_unitario=costo_unit,
            subtotal=subtotal_linea,
        )


@personal_requerido
def crear_venta_dashboard(request):
    """
    CRUD VENTAS: REGISTRO DE NUEVA TRANSACCIÓN DESDE EL DASHBOARD CON DETALLE Y STOCK ATÓMICO
    """
    if request.method == 'POST':
        with transaction.atomic():
            datos = _extraer_datos_venta(request.POST)
            items_post = _extraer_items_post_venta(request.POST)
            nueva_venta = Venta.objects.create(
                id_usuario_cajero=request.user,
                **datos
            )
            if items_post:
                _guardar_detalles_venta(nueva_venta, items_post)
            _sincronizar_stock_venta(nueva_venta)

        messages.success(
            request,
            f"¡Venta #VTA-{nueva_venta.id_venta} registrada exitosamente por ${nueva_venta.total_neto:,.2f} COP!"
        )

    return redirect('/dashboard/#ventas')


@personal_requerido
def editar_venta_dashboard(request, id_venta):
    """
    CRUD VENTAS: MODIFICACIÓN DE VENTA DESDE EL DASHBOARD CON AJUSTE DE STOCK SI CAMBIA ESTADO
    """
    if request.method == 'POST':
        with transaction.atomic():
            venta = get_object_or_404(Venta.objects.select_for_update(), pk=id_venta)
            datos = _extraer_datos_venta(request.POST)
            for campo, valor in datos.items():
                setattr(venta, campo, valor)
            venta.save()
            items_post = _extraer_items_post_venta(request.POST)
            if items_post:
                _guardar_detalles_venta(venta, items_post)
            _sincronizar_stock_venta(venta)

        messages.success(request, f"¡Venta #VTA-{venta.id_venta} actualizada exitosamente!")

    return redirect('/dashboard/#ventas')


@personal_requerido
def eliminar_venta_dashboard(request, id_venta):
    """
    CRUD VENTAS: ELIMINACIÓN DE VENTA CON RESTAURACIÓN ATÓMICA DE STOCK
    """
    if request.method == 'POST':
        with transaction.atomic():
            venta = get_object_or_404(Venta.objects.select_for_update(), pk=id_venta)
            num_venta = venta.id_venta
            if venta.stock_descontado:
                _sincronizar_stock_venta(venta, revertir=True)
            venta.delete()
        messages.success(request, f"La venta #VTA-{num_venta} fue eliminada del sistema.")
    else:
        messages.warning(request, "La eliminación de venta requiere confirmación POST.")

    return redirect('/dashboard/#ventas')


@personal_requerido
def exportar_ventas_csv(request):
    """
    EXPORTACIÓN DE HISTORIAL DE VENTAS A CSV (COMPATIBLE CON EXCEL)
    """
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    fecha_str = timezone.now().strftime('%Y%m%d_%H%M')
    response['Content-Disposition'] = f'attachment; filename="ventas_al_paso_{fecha_str}.csv"'
    response.write('\ufeff')

    writer = csv.writer(response, delimiter=';')
    writer.writerow([
        'ID Venta',
        'Fecha y Hora',
        'Cajero Responsable',
        'Cliente',
        'Canal / Origen',
        'Medio de Pago',
        'Subtotal (COP)',
        'Descuento (COP)',
        'Total Neto (COP)',
        'Estado',
    ])

    ventas = Venta.objects.select_related('id_usuario_cajero').order_by('-fecha_venta')
    for v in ventas:
        fecha_local = timezone.localtime(v.fecha_venta).strftime('%Y-%m-%d %H:%M') if v.fecha_venta else ''
        cajero_nombre = v.id_usuario_cajero.username if v.id_usuario_cajero else 'Sistema'
        cliente_str = str(v.cliente) if v.cliente else (f'Cliente #{v.id_cliente}' if v.id_cliente else 'Consumidor Final')
        descuento_val = v.descuento or Decimal('0.00')
        writer.writerow([
            f'#VTA-{v.id_venta}',
            fecha_local,
            cajero_nombre,
            cliente_str,
            v.origen_venta,
            v.medio_pago,
            f'{v.subtotal:.2f}',
            f'{descuento_val:.2f}',
            f'{v.total_neto:.2f}',
            v.estado_venta,
        ])

    return response


@personal_requerido
def recibo_venta_view(request, id_venta):
    """
    COMPROBANTE / TIRILLA DE VENTA IMPRIMIBLE
    """
    venta = get_object_or_404(
        Venta.objects.select_related('id_usuario_cajero').prefetch_related('detalles'),
        pk=id_venta,
    )
    return render(request, 'principal/ventas/recibo_venta.html', {'venta': venta})


def registrar_pedido_whatsapp(request):
    """
    ENDPOINT API: REGISTRO Y ACTUALIZACIÓN EN TIEMPO REAL DE PEDIDOS DEL CARRITO CON DETALLEVENTA
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, TypeError):
        payload = {}

    items = payload.get('items') or []
    total_raw = payload.get('total', 0)
    id_venta_raw = payload.get('id_venta') or request.session.get('active_venta_id')

    try:
        monto = Decimal(str(total_raw))
    except (InvalidOperation, ValueError, TypeError):
        monto = Decimal('0.00')

    if monto <= Decimal('0.00') and isinstance(items, list):
        acumulado = Decimal('0.00')
        for item in items:
            if isinstance(item, dict):
                try:
                    precio = Decimal(str(item.get('precio', 0)))
                    cantidad = Decimal(str(item.get('cantidad', 1)))
                    if precio > 0 and cantidad > 0:
                        acumulado += precio * cantidad
                except (InvalidOperation, ValueError, TypeError):
                    continue
        monto = acumulado

    with transaction.atomic():
        venta_existente = None
        if id_venta_raw and str(id_venta_raw).isdigit():
            venta_existente = Venta.objects.select_for_update().filter(pk=int(id_venta_raw)).first()

        if monto <= Decimal('0.00'):
            if venta_existente and venta_existente.estado_venta == 'Pendiente':
                vid = venta_existente.id_venta
                if venta_existente.stock_descontado:
                    _sincronizar_stock_venta(venta_existente, revertir=True)
                venta_existente.delete()
                request.session.pop('active_venta_id', None)
                return JsonResponse({'ok': True, 'deleted': True, 'eliminada': True, 'id_venta': None, 'eliminado': vid}, status=200)
            return JsonResponse({'ok': False, 'error': 'Monto de pedido inválido.'}, status=400)

        if venta_existente:
            venta_existente.subtotal = monto
            venta_existente.total_neto = max(Decimal('0.00'), monto - (venta_existente.descuento or Decimal('0.00')))
            venta_existente.fecha_venta = timezone.now()
            venta_existente.save()
            if isinstance(items, list) and items:
                _guardar_detalles_venta(venta_existente, items)
            _sincronizar_stock_venta(venta_existente)
            request.session['active_venta_id'] = venta_existente.id_venta
            return JsonResponse({
                'ok': True,
                'updated': True,
                'id_venta': venta_existente.id_venta,
                'codigo': f'#VTA-{venta_existente.id_venta}',
                'total_neto': float(venta_existente.total_neto),
            }, status=200)

        if request.user.is_authenticated:
            cajero = request.user
        else:
            cajero = (
                User.objects.filter(is_active=True, is_superuser=True).order_by('id').first()
                or User.objects.filter(is_active=True).order_by('id').first()
            )

        if not cajero:
            return JsonResponse({'ok': False, 'error': 'No hay cajero disponible.'}, status=503)

        nueva_venta = Venta.objects.create(
            id_usuario_cajero=cajero,
            origen_venta='WhatsApp',
            medio_pago='Transferencia',
            subtotal=monto,
            descuento=Decimal('0.00'),
            total_neto=monto,
            estado_venta='Pendiente',
        )
        if isinstance(items, list) and items:
            _guardar_detalles_venta(nueva_venta, items)
        request.session['active_venta_id'] = nueva_venta.id_venta

    return JsonResponse({
        'ok': True,
        'updated': False,
        'id_venta': nueva_venta.id_venta,
        'codigo': f'#VTA-{nueva_venta.id_venta}',
        'total_neto': float(nueva_venta.total_neto),
    }, status=201)


def catalogo_tiempo_real_api(request):
    """
    ENDPOINT API PÚBLICO DE VITRINA ('/api/catalogo-tiempo-real/')
    --------------------------------------------------------------
    Expone únicamente datos públicos de vitrina para los clientes (id, nombre,
    precio de venta efectivo, disponibilidad y oferta), ocultando costos de compra,
    márgenes, proveedores, inversiones y ventas privadas del negocio.
    """
    productos = (
        Producto.objects.exclude(tipo_item='E')
        .order_by('id_producto')
    )
    productos_publicos = []
    partes_firma = []
    for p in productos:
        agotado = bool(p.stock_actual <= 0 or p.estado == 'Agotado')
        precio_ef = float(p.precio_efectivo)
        partes_firma.append(f"{p.id_producto}:{precio_ef}:{int(agotado)}:{int(p.en_oferta)}")
        productos_publicos.append({
            'id': p.id_producto,
            'id_producto': p.id_producto,
            'nombre': p.nombre,
            'precio_efectivo': precio_ef,
            'en_oferta': bool(p.en_oferta),
            'porcentaje_descuento': int(p.porcentaje_descuento),
            'stock_actual': float(p.stock_actual),
            'estado': p.estado,
            'agotado': agotado,
        })

    active_id = request.session.get('active_venta_id')
    pedido_activo_existe = False
    if active_id and str(active_id).isdigit():
        pedido_activo_existe = Venta.objects.filter(pk=int(active_id)).exclude(estado_venta='Anulada').exists()

    version_hash = hashlib.sha256('|'.join(partes_firma).encode('utf-8')).hexdigest()[:16]
    return JsonResponse({
        'ok': True,
        'version': version_hash,
        'productos_resumen': productos_publicos,
        'pedido_activo_existe': pedido_activo_existe,
    })


@personal_requerido
def estado_tiempo_real_api(request):
    """
    ENDPOINT API ADMINISTRATIVO DE SINCRONIZACIÓN EN TIEMPO REAL ('/api/estado-tiempo-real/')
    -----------------------------------------------------------------------------------------
    Protegido con @personal_requerido: solo personal operativo (admin, bodeguero, cajero)
    puede acceder a los costos, márgenes, inversiones y listado de ventas.
    Usa SHA-256 determinista para que la versión coincida entre múltiples procesos/workers.
    """
    m = _calcular_metricas_reales(usar_cache=True)
    firma_partes = [
        f"p:{p['id_producto']}:{p['precio_efectivo']}:{p['stock_actual']}:{p['estado']}:{p['en_oferta']}"
        for p in m['productos_resumen']
    ] + [
        f"v:{v['id_venta']}:{v['total_neto']}:{v['estado_venta']}:{v['medio_pago']}:{v['origen_venta']}"
        for v in m['ventas_json']
    ]
    version_hash = hashlib.sha256('|'.join(firma_partes).encode('utf-8')).hexdigest()[:16]

    resumen_data = {
        'total_productos': m['total_productos'],
        'total_ofertas': m['total_ofertas'],
        'total_bajo_stock': m['total_bajo_stock'],
        'total_agotados': m['total_agotados'],
        'inversion_total': float(m['inversion_total']),
        'valor_venta_potencial': float(m['valor_venta_potencial']),
        'ganancia_potencial': float(m['ganancia_potencial']),
        'margen_promedio': float(m['margen_promedio']),
        'ratio_ganancia_pct': float(m['ratio_ganancia_pct']),
        'total_ventas_count': m['total_ventas_count'],
        'total_ventas_ingresos': float(m['total_ventas_ingresos']),
        'total_ventas_ganancia': float(m['total_ventas_ganancia']),
        'ventas_hoy_count': m['ventas_hoy_count'],
        'ventas_hoy_ingresos': float(m['ventas_hoy_ingresos']),
        'ticket_promedio': float(m['ticket_promedio']),
        'chart_cat_labels': m['chart_cat_labels'],
        'chart_cat_data': m['chart_cat_data'],
        'chart_prod_labels': m['chart_prod_labels'],
        'chart_prod_costos': m['chart_prod_costos'],
        'chart_prod_precios': m['chart_prod_precios'],
        'chart_prod_margenes': m['chart_prod_margenes'],
    }

    return JsonResponse({
        'ok': True,
        'version': version_hash,
        'resumen': resumen_data,
        'resumen_kpis': resumen_data,
        'ventas_kpis': {
            'total_ventas_ingresos': float(m['total_ventas_ingresos']),
            'total_ventas_count': m['total_ventas_count'],
            'ventas_hoy_count': m['ventas_hoy_count'],
            'ventas_hoy_ingresos': float(m['ventas_hoy_ingresos']),
            'ticket_promedio': float(m['ticket_promedio']),
        },
        'ganancias_periodos': m['ganancias_periodos'],
        'productos': m['productos_resumen'],
        'productos_resumen': m['productos_resumen'],
        'ventas': m['ventas_json'],
    })
