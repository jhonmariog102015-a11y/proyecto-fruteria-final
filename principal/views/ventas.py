# ==============================================================================
# principal/views/ventas.py
# Ventas desde el panel: detalle por producto, descuento y reversión de stock, CSV y recibo.
# ==============================================================================

from decimal import ROUND_DOWN, Decimal
import csv
import json
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from ..models import Cliente, DetalleVenta, Producto, Venta
from ..permisos import admin_requerido, descuento_maximo, personal_requerido
from ..servicios.navegacion import redirigir_dashboard
from ..servicios import inventario
from ..servicios.numeros import fila_segura, numero_csv, pesos, es_id, MAX_CANTIDAD, MAX_PESOS, decimal_finito as _decimal_finito


ESTADOS_VENTA_VALIDOS = ('Completada', 'Pendiente', 'Anulada')
ANCHOS_TICKET = ('58', '80')


def ancho_ticket_por_defecto():
    """Ancho del papel de la impresora de tickets (settings.CAJA_ANCHO_TICKET: 58 u 80 mm)."""
    return 58 if str(getattr(settings, 'CAJA_ANCHO_TICKET', 80)) == '58' else 80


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
    if subtotal > MAX_PESOS or descuento > MAX_PESOS:
        raise ValueError('El valor de la venta no es válido.')
    subtotal = subtotal.quantize(Decimal('0.01'))
    descuento = descuento.quantize(Decimal('0.01'))
    if descuento > subtotal:
        descuento = subtotal
    total_neto = subtotal - descuento

    cli_id = int(id_cliente_raw) if id_cliente_raw and es_id(str(id_cliente_raw).strip()) else None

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
    if es_id(prod_id) and cant_raw:
        cant = _decimal_finito(cant_raw.replace(',', '.'))
        if cant > 0:
            return [{'id': prod_id, 'cantidad': str(cant)}]
    return []


def _sincronizar_stock_venta(venta, revertir=False, usuario=None):
    """
    Aplica o revierte de forma atómica el descuento de stock de los productos asociados
    a una Venta a través de sus registros DetalleVenta. Lo vendido sale de los lotes que
    vencen primero y cada línea anota de cuáles salió; al revertir, regresa a esos mismos lotes.
    """
    detalles = list(venta.detalles.all())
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
                    inventario.descontar_detalle(d, prod)
        venta.stock_descontado = True
        venta.save(update_fields=['stock_descontado'])

    elif (not debe_descontar) and venta.stock_descontado:
        for d in detalles:
            if d.producto_id:
                prod = Producto.objects.select_for_update().filter(pk=d.producto_id).first()
                if prod:
                    inventario.reintegrar_detalle(d, prod)
        # Se guarda siempre (también al revertir para rehacer las líneas): si la venta queda
        # Anulada o Pendiente con stock_descontado=1, eliminarla después devolvería el stock dos veces.
        venta.stock_descontado = False
        venta.save(update_fields=['stock_descontado'])


def _guardar_detalles_venta(venta, items_list, usuario=None, precios_validados=False):
    """
    Reconstruye las líneas DetalleVenta de una venta a partir de una lista de diccionarios
    [{'id': ..., 'nombre': ..., 'precio': ..., 'cantidad': ...}], tomando el costo real
    del producto en base de datos.
    """
    if not isinstance(items_list, list) or not items_list:
        return

    if venta.stock_descontado:
        _sincronizar_stock_venta(venta, revertir=True, usuario=usuario)

    venta.detalles.all().delete()

    guardadas = 0
    for item in items_list:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get('id') or item.get('producto_id') or '').strip()
        cantidad = _decimal_finito(str(item.get('cantidad', 1)).replace(',', '.'), Decimal('0.000'))
        if cantidad > MAX_CANTIDAD:
            raise ValueError('Una de las cantidades de la venta no es válida.')
        # Se redondea a gramos antes de validar: 0,0004 kg ya no queda como una línea de $1.
        cantidad = cantidad.quantize(Decimal('0.001'))
        if cantidad <= Decimal('0.000'):
            continue

        prod = Producto.objects.filter(pk=int(raw_id)).first() if es_id(raw_id) else None
        if prod is None:
            # Solo productos del catálogo: una línea libre con precio del navegador (incluso
            # negativo) permitía cobrar cualquier cifra y saltarse el tope de descuento.
            raise ValueError('Uno de los productos de la venta no existe. Actualice la página.')
        nombre_prod = prod.nombre
        # El precio sale SIEMPRE de la base (una rebaja va en «Descuento»), salvo en la caja, que ya
        # validó el precio con que se cobró (operacion._precio_cobrado).
        precio_item = (_decimal_finito(item.get('precio')) if precios_validados
                       else (prod.precio_efectivo or Decimal('0.00')))
        if precio_item <= 0:
            raise ValueError(f'{prod.nombre} no tiene precio de venta: no se puede vender todavía.')
        costo_unit = prod.costo_unitario_real_bulto if prod.costo_bulto > 0 else prod.costo_compra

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
        guardadas += 1
    if not guardadas:
        raise ValueError('La venta no tiene ningún producto con cantidad válida.')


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
        try:
            with transaction.atomic():
                items_post = _extraer_items_post_venta(request.POST)
                nueva_venta = Venta.objects.create(
                    id_usuario_cajero=request.user,
                    **datos
                )
                if items_post:
                    _guardar_detalles_venta(nueva_venta, items_post, request.user)
                elif nueva_venta.subtotal < 1:
                    # Venta rápida por monto: sin productos, el valor tiene que ser de al menos $1.
                    raise ValueError('Escriba el valor de la venta (mínimo $1) o agregue productos.')
                _cuadrar_totales_con_lineas(nueva_venta, _decimal_finito(request.POST.get('descuento')))
                # Cajeros y bodegueros: descuento limitado (permisos.descuento_maximo).
                tope = descuento_maximo(request.user, nueva_venta.subtotal)
                if nueva_venta.descuento > tope:
                    transaction.set_rollback(True)
                    messages.error(request, f"El descuento máximo que puede dar es {pesos(tope)}. "
                                            "Para un descuento mayor pida ayuda a un administrador.")
                    return redirigir_dashboard(request, 'ventas')
                _sincronizar_stock_venta(nueva_venta, usuario=request.user)
        except ValueError as exc:  # cantidad fuera de rango en las líneas (el atomic ya deshizo todo)
            messages.error(request, str(exc))
            return redirigir_dashboard(request, 'ventas')

        messages.success(
            request,
            f"¡Venta #VTA-{nueva_venta.id_venta} registrada exitosamente por {pesos(nueva_venta.total_neto)} COP!"
        )

    return redirigir_dashboard(request, 'ventas')


@admin_requerido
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
        try:
            with transaction.atomic():
                venta = get_object_or_404(Venta.objects.select_for_update(), pk=id_venta)
                # Un pedido web que se cobra hoy cuenta en el cierre de hoy, no en el del día del pedido.
                # Solo pedidos web: una venta de la tienda pasada a Pendiente y otra vez a Completada
                # no debe moverse de su día.
                if (venta.estado_venta == 'Pendiente' and datos.get('estado_venta') == 'Completada'
                        and venta.origen_venta == 'WhatsApp'):
                    venta.fecha_venta = timezone.now()
                for campo, valor in datos.items():
                    setattr(venta, campo, valor)
                venta.save()
                items_post = _extraer_items_post_venta(request.POST)
                if items_post:
                    _guardar_detalles_venta(venta, items_post, request.user)
                _cuadrar_totales_con_lineas(venta, _decimal_finito(request.POST.get('descuento')))
                if not venta.detalles.exists() and venta.subtotal < 1 and venta.estado_venta != 'Anulada':
                    raise ValueError('Una venta sin productos debe ser de al menos $1.')
                _sincronizar_stock_venta(venta, usuario=request.user)
        except ValueError as exc:  # cantidad fuera de rango en las líneas (el atomic ya deshizo todo)
            messages.error(request, str(exc))
            return redirigir_dashboard(request, 'ventas')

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
                _sincronizar_stock_venta(venta, revertir=True, usuario=request.user)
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
    writer.writerow(fila_segura([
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
    ]))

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
        writer.writerow(fila_segura([
            f'#VTA-{v.id_venta}',
            fecha_local,
            cajero_nombre,
            cliente_str,
            v.origen_venta,
            v.medio_pago,
            numero_csv(v.subtotal),
            numero_csv(descuento_val),
            numero_csv(v.total_neto),
            v.estado_venta,
        ]))

    return response


@personal_requerido
def recibo_venta_view(request, id_venta):
    """
    COMPROBANTE / TICKET DE VENTA IMPRIMIBLE
    Pensado para impresoras térmicas: ?ancho=58 o ?ancho=80 (mm; por defecto CAJA_ANCHO_TICKET).
    Con ?imprimir=1 abre el cuadro de impresión apenas carga (opción «Imprimir al cobrar» de la caja).
    """
    venta = get_object_or_404(
        Venta.objects.select_related('id_usuario_cajero').prefetch_related('detalles__producto'),
        pk=id_venta,
    )
    ancho = str(request.GET.get('ancho', '')).strip()
    ancho = int(ancho) if ancho in ANCHOS_TICKET else ancho_ticket_por_defecto()
    recibido = venta.efectivo_recibido if venta.medio_pago == 'Efectivo' and venta.efectivo_recibido else None
    return render(request, 'principal/panel/recibo_venta.html', {
        'venta': venta,
        'lineas': list(venta.detalles.all()),
        'ancho': ancho,
        'otro_ancho': 58 if ancho == 80 else 80,
        'recibido': recibido,
        'cambio': max(recibido - (venta.total_neto or Decimal('0')), Decimal('0')).quantize(Decimal('1'), rounding=ROUND_DOWN) if recibido else None,
        'imprimir': request.GET.get('imprimir') == '1',
    })
