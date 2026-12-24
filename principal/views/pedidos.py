# ==============================================================================
# principal/views/pedidos.py
# Proveedores y pedidos de mercado por sede: recepción, nuevo día de mercado y orden de pedido.
# ==============================================================================

from datetime import date
from decimal import Decimal
from urllib.parse import quote
from django.contrib import messages
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from ..forms import ProveedorForm
from ..models import HistorialMercadoProveedor, PedidoProveedor, Producto, Proveedor, limpiar_telefono_whatsapp
from ..permisos import admin_requerido, bodega_requerido, es_administrador, es_bodega, personal_requerido
from ..servicios import inventario
from ..servicios.navegacion import redirigir_dashboard
from ..servicios.numeros import cantidad_texto, es_id, pesos, MAX_CANTIDAD, MAX_PESOS, decimal_finito



def _costo_unitario_pedido(producto, costo_bulto):
    """Costo por kg/unidad útil del bulto recibido (descontando la merma del bulto)."""
    utiles = producto.unidades_utiles_bulto
    if costo_bulto and costo_bulto > 0 and utiles and utiles > 0:
        return round(Decimal(str(costo_bulto)) / utiles, 2)
    return producto.costo_compra


def _fecha_vencimiento_post(request, producto):
    """Vencimiento escrito en el formulario de recepción; si no viene, el sugerido por el producto."""
    texto = str(request.POST.get('fecha_vencimiento') or '').strip()
    if texto:
        # La misma regla de la entrada en Bodega: fecha real, no pasada y razonable. Se lanza
        # ErrorInventario porque se llama dentro del try que deshace la recepción.
        try:
            fecha = date.fromisoformat(texto)
        except ValueError:
            raise inventario.ErrorInventario('La fecha de vencimiento no es válida.') from None
        if fecha < timezone.localdate() or fecha.year > 2100:
            raise inventario.ErrorInventario('Revise la fecha de vencimiento: ya pasó o es demasiado lejana.')
        return fecha
    return inventario.vencimiento_sugerido(producto)

@bodega_requerido
def guardar_pedido_proveedor_dashboard(request):
    """
    PLANILLA DE PEDIDOS POR SEDE Y LIQUIDACIÓN (HOJAS 2, 4, 6 Y 7 DE precios_(2).xlsm)
    ----------------------------------------------------------------------------------
    Registra o actualiza un pedido de mercado por sedes (Tibasosa, Nobsa, Fira,
    Aquitania, La 14, La 18, Santa Rosa), calcula la liquidación del proveedor y
    actualiza el costo real unitario. El precio de venta público solo se modifica si
    el administrador marca confirmación explícita ('actualizar_precio_venta').
    """
    if request.method == 'POST':
        id_pedido = request.POST.get('id_pedido', '').strip()
        producto_id = (request.POST.get('producto_id') or request.POST.get('id_producto') or '').strip()
        proveedor_id = (request.POST.get('proveedor_id') or request.POST.get('id_proveedor') or '').strip()
        estado_pago = request.POST.get('estado_pago', 'Pendiente').strip() or 'Pendiente'
        confirmar_stock = request.POST.get('confirmar_recepcion_stock') in ('on', 'true', '1')
        # Cambiar el precio de venta al público es solo del administrador (el bodeguero no).
        confirmar_cambio_precio = (request.POST.get('actualizar_precio_venta') in ('on', 'true', '1')
                                   and es_administrador(request.user))

        def _dec(key, default='0'):
            raw = str(request.POST.get(key, default) or default).strip().replace(',', '.')
            return max(Decimal('0.0'), decimal_finito(raw, Decimal(default)))

        # Topes: un valor absurdo se guardaría y dejaría el panel en error al leerlo.
        topes = {campo: MAX_CANTIDAD for campo in ('cant_tibasosa', 'cant_nobsa', 'cant_fira', 'cant_aquitania',
                                                   'cant_la14', 'cant_la18', 'cant_santa_rosa', 'cantidad_recibida')}
        topes.update({campo: MAX_PESOS for campo in ('costo_bulto', 'pago_mercado_anterior', 'monto_abonado')})
        if any(_dec(campo) > tope for campo, tope in topes.items()):
            messages.error(request, "Hay una cantidad o un valor fuera de rango en el pedido. Revise los números.")
            return redirigir_dashboard(request, 'proveedores')

        if not es_id(producto_id):
            messages.error(request, "Debes seleccionar un producto válido para registrar el pedido.")
            return redirigir_dashboard(request, 'proveedores')

        with transaction.atomic():
            producto = get_object_or_404(Producto.objects.select_for_update(), pk=int(producto_id))
            proveedor = (
                get_object_or_404(Proveedor, pk=int(proveedor_id))
                if es_id(proveedor_id)
                else (producto.proveedor or Proveedor.objects.first())
            )
            if not proveedor:
                messages.error(request, "Debes registrar al menos un proveedor aliado antes de crear un pedido.")
                return redirigir_dashboard(request, 'proveedores')

            cant_tib = _dec('cant_tibasosa')
            cant_nob = _dec('cant_nobsa')
            cant_fir = _dec('cant_fira')
            cant_aqu = _dec('cant_aquitania')
            cant_l14 = _dec('cant_la14')
            cant_l18 = _dec('cant_la18')
            cant_sro = _dec('cant_santa_rosa')
            cant_recb = _dec('cantidad_recibida')
            costo_bulto_nuevo = _dec('costo_bulto')
            pago_ant = _dec('pago_mercado_anterior')
            monto_abonado = _dec('monto_abonado')

            # Regla PRECIO BASE (Hoja 2 Col AB): Si el costo bulto enviado es 0, usar el costo bulto vigente del producto
            if costo_bulto_nuevo <= 0:
                costo_bulto_nuevo = (
                    producto.costo_bulto
                    if producto.costo_bulto > 0
                    else (producto.costo_compra * producto.unidades_utiles_bulto)
                )

            if es_id(id_pedido):
                pedido = get_object_or_404(PedidoProveedor.objects.select_for_update(), pk=int(id_pedido))
                if pedido.recibido_confirmado:
                    # La mercancía ya entró a la bodega (con su lote y su costo): cambiar el producto o
                    # las cantidades dejaría el inventario descuadrado. Solo se registra el pago.
                    if pedido.producto_id != producto.pk or pedido.proveedor_id != proveedor.pk:
                        messages.error(request, "Ese pedido ya se recibió: no se puede cambiar el producto ni "
                                                "el proveedor. Registre un pedido nuevo.")
                        return redirigir_dashboard(request, 'proveedores')
                    if estado_pago == 'Pagado':
                        monto_abonado = pedido.total_liquidacion  # pagado = abonó exactamente el total
                    elif monto_abonado > pedido.total_liquidacion:
                        messages.error(request, "El abono es mayor que el total del pedido.")
                        return redirigir_dashboard(request, 'proveedores')
                    pedido.monto_abonado = monto_abonado
                    pedido.estado_pago = estado_pago if estado_pago in ('Pendiente', 'Abonado', 'Pagado') else 'Pendiente'
                    if 'pago_mercado_anterior' in request.POST:
                        pedido.pago_mercado_anterior = pago_ant
                    pedido.save()
                    messages.success(request, f"Se guardó el pago del pedido de {producto.nombre}. Como ya se "
                                              "recibió, las cantidades y el costo no cambian.")
                    return redirigir_dashboard(request, 'proveedores')
                pedido.producto = producto
                pedido.proveedor = proveedor
            else:
                pedido = PedidoProveedor(producto=producto, proveedor=proveedor)

            pedido.cant_tibasosa = cant_tib
            pedido.cant_nobsa = cant_nob
            pedido.cant_fira = cant_fir
            pedido.cant_aquitania = cant_aqu
            pedido.cant_la14 = cant_l14
            pedido.cant_la18 = cant_l18
            pedido.cant_santa_rosa = cant_sro
            pedido.cantidad_recibida = cant_recb
            pedido.costo_bulto = costo_bulto_nuevo
            if estado_pago == 'Pagado':
                monto_abonado = pedido.total_liquidacion  # pagado = abonó exactamente el total
            elif monto_abonado > pedido.total_liquidacion:
                messages.error(request, "El abono es mayor que el total del pedido.")
                return redirigir_dashboard(request, 'proveedores')
            pedido.monto_abonado = monto_abonado
            pedido.estado_pago = estado_pago if estado_pago in ('Pendiente', 'Abonado', 'Pagado') else 'Pendiente'
            # Solo se toca 'Mercado anterior' si el formulario lo envía (permite guardarlo en 0).
            if 'pago_mercado_anterior' in request.POST or not pedido.pk:
                pedido.pago_mercado_anterior = pago_ant

            unidades_ingreso = Decimal('0')
            if confirmar_stock and not pedido.recibido_confirmado:
                bultos_efectivos = cant_recb if cant_recb > 0 else pedido.cantidad_pedida
                if bultos_efectivos > 0 and producto.unidades_utiles_bulto <= 0:
                    transaction.set_rollback(True)
                    messages.error(request, f"{producto.nombre} no tiene configurada la medida del bulto: "
                                            "complétela en el producto antes de recibir.")
                    return redirigir_dashboard(request, 'proveedores')
                if bultos_efectivos > 0:
                    pedido.cantidad_recibida = bultos_efectivos
                    unidades_ingreso = round(bultos_efectivos * producto.unidades_utiles_bulto, 2)
                    pedido.recibido_confirmado = True

            pedido.save()
            if unidades_ingreso > 0:
                # Entra como un lote nuevo (con su vencimiento).
                try:
                    inventario.registrar_entrada(
                        producto, unidades_ingreso, request.user, pedido=pedido, proveedor=proveedor,
                        costo_unitario=_costo_unitario_pedido(producto, costo_bulto_nuevo),
                        fecha_vencimiento=_fecha_vencimiento_post(request, producto),
                        nota=f'Pedido #{pedido.pk}: {cantidad_texto(pedido.cantidad_recibida)} bultos',
                    )
                except inventario.ErrorInventario as exc:
                    transaction.set_rollback(True)
                    messages.error(request, str(exc))
                    return redirigir_dashboard(request, 'proveedores')

            # Sincronizar vínculo Producto -> Proveedor y costo real unitario.
            # El costo del producto solo cambia cuando la mercancía LLEGA (se recibe en esta misma
            # solicitud): un pedido que apenas se anota no debe mover el costo del inventario ni las
            # ganancias. Al recibirlo después, confirmar_recepcion_pedido_dashboard lo actualiza.
            # El precio de venta público solo se sobrescribe si el usuario lo confirma explícitamente
            # o si el producto no tenía precio de venta configurado.
            # El proveedor de la hoja DATOS es el proveedor habitual: en el Excel real ~22% de las filas de
            # pedido se compran a un proveedor distinto de DATOS, por lo que solo se asigna si no tenía uno.
            if producto.proveedor_id is None:
                producto.proveedor = proveedor
            if costo_bulto_nuevo > 0 and unidades_ingreso > 0:
                if producto.costo_bulto > 0 and costo_bulto_nuevo != producto.costo_bulto:
                    producto.costo_bulto_anterior = producto.costo_bulto
                producto.costo_bulto = costo_bulto_nuevo
                producto.costo_compra = producto.costo_unitario_real_bulto
                # Poner precio a un producto que no lo tenía también es del administrador.
                sin_precio = (producto.precio_venta_unitario or Decimal('0.00')) <= Decimal('0.00')
                if confirmar_cambio_precio or (sin_precio and es_administrador(request.user)):
                    nuevo_precio = producto.precio_venta_sugerido_hoja3
                    if nuevo_precio > producto.costo_compra and not producto.en_oferta:
                        if producto.precio_venta_unitario != nuevo_precio:
                            producto.precio_venta_anterior = producto.precio_venta_unitario
                        producto.precio_venta_unitario = nuevo_precio
            producto.save()

        messages.success(
            request,
            f"¡Pedido de '{producto.nombre}' ({producto.codigo_mostrar}) con {proveedor.razon_social} guardado! "
            f"Pedido: {cantidad_texto(pedido.cantidad_pedida)} bultos • Liquidación: {pesos(pedido.total_liquidacion)} COP."
        )
    return redirigir_dashboard(request, 'proveedores')


@bodega_requerido
def confirmar_recepcion_pedido_dashboard(request, id_pedido):
    """
    PUENTE #PROVEEDORES -> #INVENTARIO (HOJA 4: FORMATO PEDIDOS Ped vs Recb)
    ------------------------------------------------------------------------
    Verifica los bultos recibidos (Recb) con bloqueo transaccional (select_for_update)
    para impedir duplicación por doble clic, suma los kilos/unidades útiles descontando
    la merma del bulto [ Recb * (Medida - Merma) ] al stock_actual de #inventario y
    actualiza el costo unitario real (cambiando precio público solo si se solicita).
    """
    if request.method == 'POST':
        confirmar_cambio_precio = (request.POST.get('actualizar_precio_venta') in ('on', 'true', '1')
                                   and es_administrador(request.user))
        recibidos = decimal_finito(str(request.POST.get('cantidad_recibida', '') or '').strip().replace(',', '.'),
                                   Decimal('0'))
        if recibidos > MAX_CANTIDAD:
            messages.error(request, "La cantidad recibida no es válida.")
            return redirigir_dashboard(request, 'proveedores')
        with transaction.atomic():
            pedido = get_object_or_404(
                PedidoProveedor.objects.select_for_update().select_related('producto', 'proveedor'),
                pk=id_pedido,
            )
            producto = get_object_or_404(Producto.objects.select_for_update(), pk=pedido.producto_id)

            ya_estaba_recibido = pedido.recibido_confirmado
            recb_raw = str(request.POST.get('cantidad_recibida', '') or '').strip().replace(',', '.')
            recb_val = max(Decimal('0'), decimal_finito(recb_raw, pedido.cantidad_recibida))

            if recb_val <= 0 and pedido.cantidad_pedida > 0:
                recb_val = pedido.cantidad_pedida

            unidades_ingreso = round(recb_val * producto.unidades_utiles_bulto, 2)
            if not ya_estaba_recibido:
                # Antes se marcaba «recibido» (y cambiaba el costo) aunque no entrara nada al inventario.
                if recb_val <= 0:
                    messages.error(request, "Escriba cuántos bultos llegaron.")
                    return redirigir_dashboard(request, 'proveedores')
                if unidades_ingreso <= 0:
                    messages.error(request, f"{producto.nombre} no tiene configurada la medida del bulto: "
                                            "complétela en el producto antes de recibir.")
                    return redirigir_dashboard(request, 'proveedores')
                pedido.cantidad_recibida = recb_val

            if not ya_estaba_recibido and unidades_ingreso > 0:
                try:
                    inventario.registrar_entrada(
                        producto, unidades_ingreso, request.user, pedido=pedido, proveedor=pedido.proveedor,
                        costo_unitario=_costo_unitario_pedido(producto, pedido.costo_bulto),
                        fecha_vencimiento=_fecha_vencimiento_post(request, producto),
                        nota=f'Pedido #{pedido.pk}: {cantidad_texto(recb_val)} bultos',
                    )
                except inventario.ErrorInventario as exc:
                    transaction.set_rollback(True)
                    messages.error(request, str(exc))
                    return redirigir_dashboard(request, 'proveedores')

            # Actualizar costo unitario real con Merma (solo la primera vez que llega la mercancía);
            # precio público solo bajo confirmación o si no tenía precio.
            if pedido.costo_bulto > 0 and not ya_estaba_recibido:
                if producto.costo_bulto > 0 and producto.costo_bulto != pedido.costo_bulto:
                    producto.costo_bulto_anterior = producto.costo_bulto
                producto.costo_bulto = pedido.costo_bulto
                nuevo_costo_unit = producto.costo_unitario_real_bulto
                producto.costo_compra = nuevo_costo_unit
                sin_precio = (producto.precio_venta_unitario or Decimal('0.00')) <= Decimal('0.00')
                if confirmar_cambio_precio or (sin_precio and es_administrador(request.user)):
                    nuevo_precio_venta = producto.precio_venta_sugerido_hoja3
                    if nuevo_precio_venta > nuevo_costo_unit and not producto.en_oferta:
                        if producto.precio_venta_unitario != nuevo_precio_venta:
                            producto.precio_venta_anterior = producto.precio_venta_unitario
                        producto.precio_venta_unitario = nuevo_precio_venta

            producto.save()
            pedido.recibido_confirmado = True
            pedido.save()

        if ya_estaba_recibido:
            messages.info(
                request,
                f"El pedido de {producto.nombre} ya estaba recibido: no se sumó stock de nuevo."
            )
        else:
            messages.success(
                request,
                f"¡Recepción confirmada ({cantidad_texto(recb_val)} bultos de {producto.nombre})! "
                f"Se sumaron +{cantidad_texto(unidades_ingreso)} {producto.unidad_medida} útiles (descontando merma) al inventario."
            )
    return redirigir_dashboard(request, 'proveedores')


@admin_requerido
def macro_limpiar_pedidos_dashboard(request):
    """
    MACRO VBA Sub FILTRAR() -> ARCHIVAR HISTORIAL Y LIMPIAR PLANILLA PARA NUEVO MERCADO
    -----------------------------------------------------------------------------------
    1. Guarda un registro inmutable en HistorialMercadoProveedor por cada pedido con movimiento,
       preservando todas las fechas de mercado sin pérdida de historial financiero.
    2. Traslada el total liquidado actual al campo 'pago_mercado_anterior' (Hoja4).
    3. Reinicia en 0 las cantidades por sede y el estado de recepción para el nuevo día de mercado.
    """
    if request.method == 'POST':
        archivados = 0
        por_pagar = Decimal('0.00')
        with transaction.atomic():
            pedidos = list(PedidoProveedor.objects.select_for_update().select_related('producto', 'proveedor'))
            if not any(p.cantidad_pedida > 0 or p.total_liquidacion > 0 for p in pedidos):
                # Ejecutarla otra vez (doble clic) borraba «Mercado anterior» dejándolo en $0.
                messages.info(request, "La planilla ya está limpia: no hay pedidos del día para archivar.")
                return redirigir_dashboard(request, 'proveedores')
            for ped in pedidos:
                por_pagar += ped.saldo_pendiente
                liq_actual = ped.total_liquidacion
                if ped.cantidad_pedida > 0 or liq_actual > 0:
                    HistorialMercadoProveedor.objects.create(
                        pedido_origen=ped,
                        producto=ped.producto,
                        proveedor=ped.proveedor,
                        fecha_mercado=ped.fecha_mercado or timezone.localdate(),
                        cant_tibasosa=ped.cant_tibasosa,
                        cant_nobsa=ped.cant_nobsa,
                        cant_fira=ped.cant_fira,
                        cant_aquitania=ped.cant_aquitania,
                        cant_la14=ped.cant_la14,
                        cant_la18=ped.cant_la18,
                        cant_santa_rosa=ped.cant_santa_rosa,
                        bultos_pedidos=ped.cantidad_pedida,
                        bultos_recibidos=ped.cantidad_recibida,
                        costo_bulto=ped.costo_bulto,
                        total_liquidacion=liq_actual,
                        monto_abonado=ped.monto_abonado,
                        estado_pago=ped.estado_pago,
                    )
                    archivados += 1
                # 'Mercado anterior' refleja siempre el último mercado, aunque haya sido $0.
                ped.pago_mercado_anterior = liq_actual
                ped.cant_tibasosa = Decimal('0.0')
                ped.cant_nobsa = Decimal('0.0')
                ped.cant_fira = Decimal('0.0')
                ped.cant_aquitania = Decimal('0.0')
                ped.cant_la14 = Decimal('0.0')
                ped.cant_la18 = Decimal('0.0')
                ped.cant_santa_rosa = Decimal('0.0')
                ped.cantidad_recibida = Decimal('0.0')
                ped.monto_abonado = Decimal('0.00')
                ped.recibido_confirmado = False
                ped.estado_pago = 'Pendiente'
                ped.fecha_mercado = timezone.localdate()
                ped.save()
        aviso_deuda = (f" Quedaron {pesos(por_pagar)} sin pagar a proveedores: están en el Historial de Mercados."
                       if por_pagar > 0 else "")
        messages.success(
            request,
            f"¡Macro ejecutada! Se archivaron {archivados} registros en el Historial de Mercados, "
            "se actualizó Mercado Anterior (Hoja4) y se limpió la planilla para el nuevo pedido." + aviso_deuda
        )
    return redirigir_dashboard(request, 'proveedores')


@personal_requerido
def orden_pedido_proveedor_view(request):
    """
    HOJA 3: ORDEN DE PEDIDO IMPRIMIBLE Y ENVÍO POR WHATSAPP ('/dashboard/proveedor/orden-pedido/')
    ----------------------------------------------------------------------------------------------
    Filtra automáticamente los productos con cantidad requerida > 0 (REQUERIDO = SI, Macro FILTRAR)
    y genera el documento limpio con el logo de Al Paso Mercado Campesino.
    """
    proveedor_id = request.GET.get('proveedor', '').strip()
    qs = PedidoProveedor.objects.select_related('producto', 'proveedor').order_by('proveedor__razon_social', 'producto__nombre')
    proveedor_filtro = None
    if es_id(proveedor_id):
        proveedor_filtro = get_object_or_404(Proveedor, pk=int(proveedor_id))
        qs = qs.filter(proveedor=proveedor_filtro)

    pedidos_activos = [ped for ped in qs if ped.cantidad_pedida > 0]
    total_bultos = sum((ped.cantidad_pedida for ped in pedidos_activos), Decimal('0.0'))
    total_recibidos = sum((ped.cantidad_recibida for ped in pedidos_activos), Decimal('0.0'))
    total_liquidacion = sum((ped.total_liquidacion for ped in pedidos_activos), Decimal('0.00'))

    whatsapp_url = ""
    if proveedor_filtro:
        tel_clean = limpiar_telefono_whatsapp(proveedor_filtro.telefono)
        if tel_clean:
            lineas = [
                f"• {p.producto.codigo_mostrar} {p.producto.nombre}: {cantidad_texto(p.cantidad_pedida)} bultos"
                for p in pedidos_activos
            ]
            msg = (
                f"Hola *{proveedor_filtro.razon_social}*, compartimos la *Orden de Pedido - Al Paso Frutería*:\n"
                + ("\n".join(lineas) if lineas else "• Sin bultos pendientes")
                + (f"\n*Total Estimado:* {pesos(total_liquidacion)} COP" if es_bodega(request.user) else "")
            )
            whatsapp_url = f"https://wa.me/{tel_clean}?text={quote(msg)}"

    context = {
        'pedidos': pedidos_activos,
        'proveedor_filtro': proveedor_filtro,
        'total_bultos': total_bultos,
        'total_recibidos': total_recibidos,
        'total_liquidacion': total_liquidacion,
        'whatsapp_url': whatsapp_url,
        'fecha_hoy': timezone.localtime(timezone.now()),
        # Precios de compra: administrador y bodeguero (el cajero ve solo cantidades).
        've_costos': es_bodega(request.user),
    }
    return render(request, 'principal/panel/orden_pedido.html', context)


@bodega_requerido
def crear_proveedor_dashboard(request):
    """
    CREACIÓN DE PROVEEDOR AGRÍCOLA DESDE EL DASHBOARD
    """
    if request.method == 'POST':
        form = ProveedorForm(request.POST)
        if form.is_valid():
            prov = form.save()
            messages.success(request, f"¡Proveedor '{prov.razon_social}' registrado exitosamente!")
        else:
            errores = [f"{campo}: {err}" for campo, lista in form.errors.items() for err in lista]
            messages.error(request, f"No se pudo guardar el proveedor: {' | '.join(errores)}")
    return redirigir_dashboard(request, 'proveedores')


@bodega_requerido
def editar_proveedor_dashboard(request, id_proveedor):
    """
    EDICIÓN DE PROVEEDOR AGRÍCOLA DESDE EL DASHBOARD
    """
    if request.method == 'POST':
        proveedor = get_object_or_404(Proveedor, pk=id_proveedor)
        form = ProveedorForm(request.POST, instance=proveedor)
        if form.is_valid():
            prov = form.save()
            messages.success(request, f"¡Datos del proveedor '{prov.razon_social}' actualizados!")
        else:
            errores = [f"{campo}: {err}" for campo, lista in form.errors.items() for err in lista]
            messages.error(request, f"Error al actualizar proveedor: {' | '.join(errores)}")
    return redirigir_dashboard(request, 'proveedores')


@admin_requerido
def eliminar_proveedor_dashboard(request, id_proveedor):
    """
    ELIMINACIÓN DE PROVEEDOR AGRÍCOLA (PROTEGIDA CONTRA PÉRDIDA DE HISTORIAL FINANCIERO)
    """
    if request.method == 'POST':
        proveedor = get_object_or_404(Proveedor, pk=id_proveedor)
        razon = proveedor.razon_social
        try:
            with transaction.atomic():
                proveedor.delete()
            messages.success(request, f"El proveedor '{razon}' fue eliminado exitosamente.")
        except ProtectedError:
            messages.warning(
                request,
                f"No se puede eliminar al proveedor '{razon}' porque tiene pedidos o historiales de mercado registrados. "
                "Puedes cambiar su estado a 'Inactivo' para conservar la trazabilidad contable."
            )
    return redirigir_dashboard(request, 'proveedores')
