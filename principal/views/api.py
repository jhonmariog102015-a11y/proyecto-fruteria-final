# ==============================================================================
# principal/views/api.py
# Endpoints JSON: pedido público por WhatsApp y sincronización en tiempo real (tienda y panel).
# ==============================================================================

import copy
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
import hashlib
import json
from django.contrib.auth.models import User
from django.db import transaction
from django.http import HttpResponseNotAllowed, JsonResponse
from django.utils import timezone
from ..models import Producto, Venta
from ..permisos import es_personal_operativo, nivel_finanzas, personal_requerido
from ..servicios.metricas import _calcular_metricas_reales
from ..servicios import limites
from ..servicios.numeros import es_id, decimal_finito as _decimal_finito
from .ventas import _guardar_detalles_venta, _sincronizar_stock_venta


MAX_ITEMS_PEDIDO_PUBLICO = 60


MAX_CANTIDAD_ITEM_PUBLICO = Decimal('500')


UNIDADES_ENTERAS = {'und', 'unidad', 'unidades', 'paca', 'bulto'}


def _normalizar_items_publicos(items_raw):
    """
    Sanea los ítems que envía el carrito público: descarta productos inexistentes,
    ocultos en la tienda o agotados, ignora el precio enviado por el navegador y usa el
    precio vigente de la base de datos. Retorna (items_normalizados, total_calculado).
    """
    if not isinstance(items_raw, list):
        return [], Decimal('0.00')

    items_validos = [i for i in items_raw[:MAX_ITEMS_PEDIDO_PUBLICO] if isinstance(i, dict)]
    ids = {
        int(str(i.get('id') or i.get('producto_id') or '').strip())
        for i in items_validos
        if es_id(str(i.get('id') or i.get('producto_id') or '').strip())
    }
    visibles = {p.id_producto: p for p in Producto.visibles_en_tienda().filter(pk__in=ids)}

    # Un mismo producto repetido en la lista se suma en una sola línea.
    pedidos = {}
    for item in items_validos:
        raw_id = str(item.get('id') or item.get('producto_id') or '').strip()
        prod = visibles.get(int(raw_id)) if es_id(raw_id) else None
        cantidad = _decimal_finito(str(item.get('cantidad', 1)).replace(',', '.'), Decimal('0'))
        if not prod or cantidad <= 0 or cantidad > MAX_CANTIDAD_ITEM_PUBLICO:
            continue
        if prod.estado == 'Agotado' or prod.stock_actual <= 0 or prod.precio_efectivo <= 0:
            continue
        pedidos.setdefault(prod.pk, [prod, Decimal('0')])[1] += cantidad

    normalizados = []
    total = Decimal('0.00')
    for prod, cantidad in pedidos.values():
        # Lo que se vende por unidad va en unidades enteras; nunca más de lo que hay en existencia
        # (antes se aceptaba 0,0001 kg o 400 unidades de un producto con 3).
        entero = str(prod.unidad_medida or '').strip().lower() in UNIDADES_ENTERAS
        paso = Decimal('1') if entero else Decimal('0.001')
        cantidad = min(cantidad.quantize(paso, rounding=ROUND_HALF_UP),
                       prod.stock_actual.quantize(paso, rounding=ROUND_DOWN))
        if cantidad <= 0:
            continue
        precio = prod.precio_efectivo
        normalizados.append({
            'id': prod.id_producto,
            'nombre': prod.nombre,
            'precio': str(precio),
            'cantidad': str(cantidad),
        })
        total += precio * cantidad
    return normalizados, round(total, 2)


def _vincular_pedido_a_sesion(request, venta, finalizar):
    """Mantiene el pedido en edición o, si ya se envió por WhatsApp, lo desvincula."""
    if finalizar:
        request.session.pop('active_venta_id', None)
    else:
        request.session['active_venta_id'] = venta.id_venta


def registrar_pedido_whatsapp(request):
    """
    ENDPOINT API: REGISTRO Y ACTUALIZACIÓN EN TIEMPO REAL DE PEDIDOS DEL CARRITO CON DETALLEVENTA
    ------------------------------------------------------------------------------------------
    - Mientras el cliente arma su canasta, el pedido 'Pendiente' se actualiza en vivo.
    - Con 'finalizar': true (pedido enviado por WhatsApp) el pedido queda guardado y se
      libera la sesión: la siguiente canasta crea un pedido NUEVO sin modificar el anterior.
    - Solo se retoma el pedido de la sesión si el navegador envía ese mismo 'id_venta'.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    ip = limites.ip_cliente(request)
    if limites.excedido('pedido_peticiones', limites.PEDIDO_PETICIONES_POR_IP, ip):
        return JsonResponse({'ok': False, 'error': 'Demasiadas solicitudes. Espere unos minutos e intente de nuevo.'}, status=429)
    limites.registrar('pedido_peticiones', limites.PEDIDO_PETICIONES_POR_IP, ip)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, TypeError):
        payload = {}

    if not isinstance(payload, dict):
        payload = {}

    # Precios y total SIEMPRE desde la base de datos: el cliente solo elige productos y cantidades.
    items, monto = _normalizar_items_publicos(payload.get('items'))

    finalizar = payload.get('finalizar') is True

    # Solo se retoma el pedido guardado en la sesión de este navegador y únicamente si el
    # carrito lo pide de forma explícita (id_venta). Sin id_venta se crea un pedido nuevo.
    id_sesion = request.session.get('active_venta_id')
    id_payload = payload.get('id_venta')
    id_venta_raw = id_sesion if (id_payload not in (None, '') and str(id_payload) == str(id_sesion)) else None

    with transaction.atomic():
        venta_existente = None
        if id_venta_raw and es_id(str(id_venta_raw)):
            venta_existente = (
                Venta.objects.select_for_update()
                .filter(pk=int(id_venta_raw), estado_venta='Pendiente', origen_venta='WhatsApp')
                .first()
            )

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
            _vincular_pedido_a_sesion(request, venta_existente, finalizar)
            return JsonResponse({
                'ok': True,
                'updated': True,
                'finalizado': finalizar,
                'id_venta': venta_existente.id_venta,
                'codigo': f'#VTA-{venta_existente.id_venta}',
                'total_neto': float(venta_existente.total_neto),
            }, status=200)

        # Un cliente registrado no es cajero: el pedido web se asigna al personal.
        if es_personal_operativo(request.user):
            cajero = request.user
        else:
            cajero = (
                User.objects.filter(is_active=True, is_superuser=True).order_by('id').first()
                or User.objects.filter(is_active=True).order_by('id').first()
            )

        if not cajero:
            return JsonResponse({'ok': False, 'error': 'No hay cajero disponible.'}, status=503)

        if limites.excedido('pedido_nuevos', limites.PEDIDO_NUEVOS_POR_IP, ip):
            return JsonResponse({'ok': False, 'error': 'Se alcanzó el máximo de pedidos nuevos por hora. Escríbanos por WhatsApp.'}, status=429)
        limites.registrar('pedido_nuevos', limites.PEDIDO_NUEVOS_POR_IP, ip)

        nueva_venta = Venta.objects.create(
            id_usuario_cajero=cajero,
            origen_venta='WhatsApp',
            medio_pago='Transferencia Bancaria',  # el mismo nombre que usa la caja
            subtotal=monto,
            descuento=Decimal('0.00'),
            total_neto=monto,
            estado_venta='Pendiente',
        )
        if isinstance(items, list) and items:
            _guardar_detalles_venta(nueva_venta, items)
        _vincular_pedido_a_sesion(request, nueva_venta, finalizar)

    return JsonResponse({
        'ok': True,
        'updated': False,
        'finalizado': finalizar,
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
        Producto.visibles_en_tienda()
        .order_by('id_producto')
    )
    productos_publicos = []
    partes_firma = []
    for p in productos:
        agotado = bool(p.stock_actual <= 0 or p.estado == 'Agotado')
        precio_ef = float(p.precio_efectivo)
        oferta = p.oferta_vigente
        partes_firma.append(f"{p.id_producto}:{precio_ef}:{int(agotado)}:{int(oferta)}")
        productos_publicos.append({
            'id': p.id_producto,
            'id_producto': p.id_producto,
            'nombre': p.nombre,
            'precio_efectivo': precio_ef,
            'precio_regular': float(p.precio_venta_unitario),
            'en_oferta': oferta,
            'porcentaje_descuento': int(p.porcentaje_descuento),
            'stock_actual': float(p.stock_actual),
            'estado': p.estado,
            'agotado': agotado,
        })

    # El pedido en edición sigue "en vivo" solo mientras esté pendiente: si el personal lo
    # completó, anuló o eliminó en el panel, el carrito empieza un pedido nuevo.
    active_id = request.session.get('active_venta_id')
    pedido_activo_existe = False
    if active_id and es_id(str(active_id)):
        pedido_activo_existe = Venta.objects.filter(
            pk=int(active_id), estado_venta='Pendiente', origen_venta='WhatsApp'
        ).exists()

    version_hash = hashlib.sha256('|'.join(partes_firma).encode('utf-8')).hexdigest()[:16]
    return JsonResponse({
        'ok': True,
        'version': version_hash,
        'productos_resumen': productos_publicos,
        'pedido_activo_existe': pedido_activo_existe,
    })


# Cifras que solo ve un administrador: costos, ganancias, márgenes e inversión en bodega.
KPIS_FINANCIEROS = ('inversion_total', 'valor_venta_potencial', 'ganancia_potencial', 'margen_promedio')
CAMPOS_PERIODO_FINANCIEROS = ('costo', 'ganancia', 'margen_pct')
CAMPOS_VENTA_FINANCIEROS = ('costo_estimado', 'ganancia_estimada', 'es_ganancia_exacta')
CAMPOS_PRODUCTO_FINANCIEROS = ('inversion_stock', 'venta_stock', 'ganancia_stock')
# Margen y utilidad de cada producto: solo el administrador.
CAMPOS_PRODUCTO_MARGEN = ('margen_unitario', 'porcentaje_margen', 'factor_utilidad', 'porcentaje_utilidad_objetivo',
                          'precio_venta_calculado_exacto', 'precio_venta_sugerido_hoja3')
# Costo de compra de cada producto: administrador y bodeguero (el cajero no).
CAMPOS_PRODUCTO_COSTO = ('costo_compra', 'costo_bulto', 'costo_bulto_anterior', 'diferencia_costo_bulto',
                         'cambio_costo_compra')


def _version(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode('utf-8')).hexdigest()[:16]


def quitar_finanzas(payload, nivel='caja'):
    """
    Copia del payload del panel para el personal que no es administrador (ver
    permisos.nivel_finanzas): sin ganancias, márgenes ni inversión; con nivel 'caja'
    tampoco van los costos de compra de cada producto.
    """
    datos = copy.deepcopy({k: v for k, v in payload.items() if k != 'version'})
    datos.pop('ganancias_periodos', None)
    for clave in KPIS_FINANCIEROS:
        datos.get('resumen_kpis', {}).pop(clave, None)
    for dia in datos.get('serie_30_dias', []):
        dia.pop('ganancia', None)
    for periodo in (datos.get('periodos_comparados') or {}).values():
        for p in (periodo, (periodo or {}).get('anterior')):
            for clave in CAMPOS_PERIODO_FINANCIEROS:
                (p or {}).pop(clave, None)
    datos['top_productos'] = {k: [] for k in (datos.get('top_productos') or {})}
    datos['top_productos_catalogo'] = []
    for venta in datos.get('ventas', []):
        for clave in CAMPOS_VENTA_FINANCIEROS:
            venta.pop(clave, None)
    quitar = CAMPOS_PRODUCTO_FINANCIEROS + CAMPOS_PRODUCTO_MARGEN + (CAMPOS_PRODUCTO_COSTO if nivel == 'caja' else ())
    for producto in datos.get('productos_resumen', []):
        for clave in quitar:
            producto.pop(clave, None)
    datos['version'] = _version(datos)
    return datos


def datos_estado_tiempo_real(m=None, nivel='admin'):
    """
    Datos del panel en vivo con su 'version' (SHA-256 del contenido, igual en todos los
    procesos). El panel la recibe al cargar para que su primera consulta ya sea liviana.
    nivel ('admin', 'bodega' o 'caja', ver permisos.nivel_finanzas) decide qué cifras van.
    """
    m = m or _calcular_metricas_reales(usar_cache=True)
    if nivel != 'admin':
        clave = f'_payload_{nivel}'
        if clave not in m:
            m[clave] = quitar_finanzas(datos_estado_tiempo_real(m), nivel)
        return m[clave]
    # Las métricas en caché guardan su propio payload: varias pestañas del panel consultando
    # cada 10 s no vuelven a serializar ni a calcular el hash de ~400 KB.
    if '_payload_tiempo_real' in m:
        return m['_payload_tiempo_real']
    payload = {
        'ok': True,
        'resumen_kpis': {
            'total_productos': m['total_productos'],
            'total_ofertas': m['total_ofertas'],
            'total_bajo_stock': m['total_bajo_stock'],
            'total_agotados': m['total_agotados'],
            'total_cambio_precio': m['total_cambio_precio'],
            'inversion_total': float(m['inversion_total']),
            'valor_venta_potencial': float(m['valor_venta_potencial']),
            'ganancia_potencial': float(m['ganancia_potencial']),
            'margen_promedio': float(m['margen_promedio']),
            'chart_cat_labels': m['chart_cat_labels'],
            'chart_cat_data': m['chart_cat_data'],
        },
        'ventas_kpis': {
            'total_ventas_ingresos': float(m['total_ventas_ingresos']),
            'total_ventas_count': m['total_ventas_count'],
            'total_ventas_anuladas': m['total_ventas_anuladas'],
            'ventas_hoy_count': m['ventas_hoy_count'],
            'ventas_hoy_ingresos': float(m['ventas_hoy_ingresos']),
            'ticket_promedio': float(m['ticket_promedio']),
        },
        'ganancias_periodos': m['ganancias_periodos'],
        'productos_resumen': m['productos_resumen'],
        'ventas': m['ventas_json'],
        'limite_ventas_panel': m['limite_ventas_panel'],
        # Datos del panel (gráficas por día, comparativos, top y pendientes)
        'serie_30_dias': m['serie_30_dias'],
        'periodos_comparados': m['periodos_comparados'],
        'top_productos': m['top_productos'],
        'top_productos_catalogo': m['top_productos_catalogo'],
        'top_productos_es_estimado': m['top_productos_es_estimado'],
        'medios_pago': m['medios_pago'],
        'pendientes': m['pendientes'],
    }
    # La versión resume TODO el contenido: el cliente solo redibuja cuando algo cambió.
    payload['version'] = _version(payload)
    m['_payload_tiempo_real'] = payload
    return payload


@personal_requerido
def estado_tiempo_real_api(request):
    """
    ENDPOINT API ADMINISTRATIVO DE SINCRONIZACIÓN EN TIEMPO REAL ('/api/estado-tiempo-real/')
    -----------------------------------------------------------------------------------------
    Protegido con @personal_requerido: solo personal operativo (admin, bodeguero, cajero).
    Los costos, márgenes, ganancias e inversión solo se envían a un administrador.
    """
    payload = datos_estado_tiempo_real(nivel=nivel_finanzas(request.user))
    # Si el panel ya tiene esta versión no se reenvían ~400 KB cada 10 segundos.
    if request.GET.get('version') == payload['version']:
        return JsonResponse({'ok': True, 'version': payload['version'], 'sin_cambios': True})
    return JsonResponse(payload)
