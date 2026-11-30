# ==============================================================================
# principal/views/ventas.py
# Ventas desde el panel: detalle por producto, descuento y reversión de stock, CSV y recibo.
# ==============================================================================

from decimal import Decimal
import csv
import json
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from ..models import Cliente, DetalleVenta, Producto, Venta
from ..permisos import admin_requerido, personal_requerido
from ..servicios.navegacion import redirigir_dashboard
from ..servicios.numeros import decimal_finito as _decimal_finito


ESTADOS_VENTA_VALIDOS = ('Completada', 'Pendiente', 'Anulada')


def _extraer_datos_venta(post_data):
    """
    Extrae, sanea y valida los campos numéricos y de estado de una transacción de venta,
    previniendo errores 500 por valores vacíos o malformados.
    Lanza ValueError si el estado no es uno de ESTADOS_VENTA_VALIDOS.
    El total neto siempre se recalcula en el servidor como subtotal - descuento.
    """
    id_cliente_raw = post_data.get('id_cliente', '')
    origen_venta = (post_data.get('origen_venta') or 'Tienda Física').strip()[:40] or 'Tienda Física'
    medio_pago = (post_data.get('medio_pago') or 'Efectivo').strip()[:30] or 'Efectivo'
    estado_venta = (post_data.get('estado_venta') or 'Completada').strip()
    if estado_venta not in ESTADOS_VENTA_VALIDOS:
        raise ValueError('Estado de venta no válido.')

    subtotal = max(Decimal('0.00'), _decimal_finito(post_data.get('subtotal')))
    descuento = max(Decimal('0.00'), _decimal_finito(post_data.get('descuento')))
    if descuento > subtotal:
        descuento = subtotal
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
        cant = _decimal_finito(cant_raw.replace(',', '.'))
        if cant > 0:
            return [{'id': prod_id, 'cantidad': str(cant)}]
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
                    # Descuento exacto (sin recortar en 0) para que la reversión sea simétrica
                    # y anular/eliminar la venta devuelva exactamente lo descontado.
                    nuevo_stock = round(Decimal(str(prod.stock_actual or 0)) - d.cantidad, 3)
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
        cantidad = _decimal_finito(str(item.get('cantidad', 1)).replace(',', '.'), Decimal('0.000'))
        if cantidad <= Decimal('0.000'):
            continue

        prod = Producto.objects.filter(pk=int(raw_id)).first() if raw_id.isdigit() else None
        precio_item = _decimal_finito(item.get('precio', 0))

        if prod:
            nombre_prod = prod.nombre
            # El precio de un producto del catálogo sale SIEMPRE de la base de datos (no del
            # navegador): una rebaja se registra en el campo «Descuento» de la venta.
            precio_item = prod.precio_efectivo or Decimal('0.00')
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


def _cuadrar_totales_con_lineas(venta, descuento_pedido):
    """
    Si la venta tiene productos, el subtotal es la suma de sus líneas (calculada en el
    servidor) y no el número que llegó del formulario; el descuento pedido se limita a ese
    subtotal. Así el total, la ganancia y el cierre de caja siempre cuadran con lo vendido.
    Las ventas sin productos (ventas rápidas por monto) conservan el subtotal digitado.
    """
    venta.refresh_from_db(fields=['costo_lineas', 'subtotal_lineas', 'num_lineas'])
    if not venta.num_lineas:
        return
    subtotal = venta.subtotal_lineas
    descuento = min(max(descuento_pedido, Decimal('0.00')), subtotal)
    venta.subtotal = subtotal
    venta.descuento = descuento
    venta.total_neto = subtotal - descuento
    venta.save(update_fields=['subtotal', 'descuento', 'total_neto'])


@personal_requerido
def crear_venta_dashboard(request):
    """
    CRUD VENTAS: REGISTRO DE NUEVA TRANSACCIÓN DESDE EL DASHBOARD CON DETALLE Y STOCK ATÓMICO
    """
    if request.method == 'POST':
        try:
            datos = _extraer_datos_venta(request.POST)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirigir_dashboard(request, 'ventas')
        with transaction.atomic():
            items_post = _extraer_items_post_venta(request.POST)
            nueva_venta = Venta.objects.create(
                id_usuario_cajero=request.user,
                **datos
            )
            if items_post:
                _guardar_detalles_venta(nueva_venta, items_post)
            _cuadrar_totales_con_lineas(nueva_venta, _decimal_finito(request.POST.get('descuento')))
            _sincronizar_stock_venta(nueva_venta)

        messages.success(
            request,
            f"¡Venta #VTA-{nueva_venta.id_venta} registrada exitosamente por ${nueva_venta.total_neto:,.2f} COP!"
        )

    return redirigir_dashboard(request, 'ventas')


@personal_requerido
def editar_venta_dashboard(request, id_venta):
    """
    CRUD VENTAS: MODIFICACIÓN DE VENTA DESDE EL DASHBOARD CON AJUSTE DE STOCK SI CAMBIA ESTADO
    """
    if request.method == 'POST':
        try:
            datos = _extraer_datos_venta(request.POST)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirigir_dashboard(request, 'ventas')
        with transaction.atomic():
            venta = get_object_or_404(Venta.objects.select_for_update(), pk=id_venta)
            for campo, valor in datos.items():
                setattr(venta, campo, valor)
            venta.save()
            items_post = _extraer_items_post_venta(request.POST)
            if items_post:
                _guardar_detalles_venta(venta, items_post)
            _cuadrar_totales_con_lineas(venta, _decimal_finito(request.POST.get('descuento')))
            _sincronizar_stock_venta(venta)

        messages.success(request, f"¡Venta #VTA-{venta.id_venta} actualizada exitosamente!")

    return redirigir_dashboard(request, 'ventas')


@admin_requerido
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

    return redirigir_dashboard(request, 'ventas')


@personal_requerido
def exportar_ventas_csv(request):
    """
    EXPORTACIÓN DE HISTORIAL DE VENTAS A CSV (COMPATIBLE CON EXCEL)
    """
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    fecha_str = timezone.localtime().strftime('%Y%m%d_%H%M')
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

    ventas = list(Venta.objects.select_related('id_usuario_cajero').order_by('-fecha_venta'))
    # Una sola consulta para los clientes (Venta.cliente haría una consulta por fila).
    ids_clientes = {v.id_cliente for v in ventas if v.id_cliente}
    clientes = {c.pk: c for c in Cliente.objects.filter(pk__in=ids_clientes)}
    for v in ventas:
        fecha_local = timezone.localtime(v.fecha_venta).strftime('%Y-%m-%d %H:%M') if v.fecha_venta else ''
        cajero_nombre = v.id_usuario_cajero.username if v.id_usuario_cajero else 'Sistema'
        cliente_obj = clientes.get(v.id_cliente)
        cliente_str = str(cliente_obj) if cliente_obj else (f'Cliente #{v.id_cliente}' if v.id_cliente else 'Consumidor Final')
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
    return render(request, 'principal/panel/recibo_venta.html', {'venta': venta})
