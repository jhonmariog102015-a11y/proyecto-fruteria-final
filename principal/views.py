# ==============================================================================
# CONTROLADOR DE VISTAS (principal/views.py)
# Gestiona la lógica de negocio, consultas al ORM y renderizado de plantillas.
# ==============================================================================
# NOTA TÉCNICA PARA EL EQUIPO (GAES - AUDITORÍA DE CALIDAD, SEGURIDAD Y EXCEL):
# 1. Control de Acceso Basado en Roles (RBAC): Se implementaron la función
#    'es_personal_operativo', el decorador '@personal_requerido' y el mixin
#    'PersonalRequeridoMixin' para proteger '/dashboard/', '/gestion/' y '/ventas/'
#    frente a cuentas públicas registradas como 'cliente'.
# 2. Integración Completa de las 8 Hojas del Libro Excel (precios_(2).xlsm):
#    - Hoja 1 (DATOS): Conexión Producto <-> Proveedor, Código, Línea [P/G/E/O], Medida y Merma.
#    - Hoja 2 (PEDIDO-PAGOS-PRECIOS + Macro FILTRAR): Cálculo con merma, alerta ¿Cambió $ Venta?,
#      fórmula de respaldo PRECIO BASE (si compra hoy = 0 conserva precio anterior) y filtro > 0.
#    - Hoja 3 (Orden pedido): Generador imprimible y envío directo a WhatsApp por proveedor.
#    - Hoja 4 (Formato Pedidos Ped vs Recb): Al confirmar recibidos (Recb) suma automáticamente
#      los kilos/unidades útiles (Medida - Merma) al stock_actual de #inventario.
#    - Hoja 5 (PEDIDO GRANOS) y Hoja 8 (Hoja3): Cálculo de pacas sin merma y redondeo comercial
#      automático a múltiplos de $50 / $100 COP.
#    - Hoja 6 (Hoja4) y Hoja 7 (RESUMEN PAGOS): Tabla dinámica de liquidación por proveedor
#      y comparativo entre fechas de mercado conectado con #resumen.
# ==============================================================================

import csv
import json
from decimal import Decimal, InvalidOperation
from functools import wraps
from urllib.parse import quote
from django.contrib import messages
from django.contrib.auth import get_user_model, logout, login as auth_login, views as auth_views
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import Count, Case, When, Value, IntegerField
from django.http import HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from .models import (
    Producto, Categoria, Proveedor, PedidoProveedor,
    PerfilUsuario, Venta, Cliente
)
from .forms import ProductoForm, CategoriaForm, ProveedorForm


def es_administrador(user):
    """
    Control de acceso RBAC: Verifica si el usuario autenticado tiene rol de Super Admin
    o rol administrativo en PerfilUsuario.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    perfil = getattr(user, 'perfil', None)
    return perfil is not None and (perfil.rol == 'admin' or getattr(perfil, 'es_admin', False))


def es_personal_operativo(user):
    """
    Control de acceso RBAC: Verifica que el usuario pertenezca al personal interno
    (Super Admin, Bodeguero, Cajero o is_staff=True), impidiendo que clientes públicos
    accedan al panel administrativo o modifiquen el inventario.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    perfil = getattr(user, 'perfil', None)
    return perfil is not None and perfil.rol in ('admin', 'bodeguero', 'cajero')


def personal_requerido(view_func):
    """
    Decorador de seguridad para vistas operativas y del dashboard:
    1. Si el usuario es anónimo, redirige al login (/accounts/login/).
    2. Si el usuario tiene rol 'cliente' sin privilegios de staff, bloquea el acceso
       y lo redirige a la tienda principal con un mensaje informativo.
    """
    @wraps(view_func)
    @login_required
    def _wrapped_view(request, *args, **kwargs):
        if not es_personal_operativo(request.user):
            messages.error(
                request,
                "Acceso restringido: esta sección es exclusiva para el personal operativo de Al Paso Frutería."
            )
            return redirect('index')
        return view_func(request, *args, **kwargs)
    return _wrapped_view


class PersonalRequeridoMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Mixin de control de acceso operativo para Vistas Basadas en Clases (CBV)."""

    def test_func(self):
        return es_personal_operativo(self.request.user)

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return super().handle_no_permission()
        messages.error(
            self.request,
            "Acceso restringido: esta sección es exclusiva para el personal operativo de Al Paso Frutería."
        )
        return redirect('index')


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


def _sincronizar_datos_excel_iniciales():
    """
    Inicializa de forma no destructiva los metadatos de la Hoja DATOS (código, proveedor,
    medida bulto, merma, factor utilidad y planilla inicial de pedidos por sede) cuando
    los productos aún no tienen proveedor asignado, sin alterar precios ni stocks existentes.
    """
    proveedores = list(Proveedor.objects.order_by('id_proveedor'))
    productos = list(Producto.objects.select_related('categoria', 'proveedor').order_by('id_producto'))
    if not proveedores or not productos:
        return

    plantillas_excel = [
        ("A16", "P", Decimal("21.00"), Decimal("2.00"), Decimal("1.40"), Decimal("-600.00")),
        ("F04", "P", Decimal("11.00"), Decimal("1.00"), Decimal("1.45"), Decimal("0.00")),
        ("A32", "P", Decimal("10.00"), Decimal("1.00"), Decimal("1.50"), Decimal("-500.00")),
        ("M01", "P", Decimal("23.00"), Decimal("2.00"), Decimal("1.40"), Decimal("0.00")),
        ("N05", "P", Decimal("25.00"), Decimal("2.00"), Decimal("1.35"), Decimal("0.00")),
        ("L02", "P", Decimal("22.00"), Decimal("2.00"), Decimal("1.45"), Decimal("-400.00")),
        ("K01", "P", Decimal("10.00"), Decimal("0.50"), Decimal("1.50"), Decimal("0.00")),
        ("P18", "P", Decimal("20.00"), Decimal("2.00"), Decimal("1.40"), Decimal("-300.00")),
        ("B02", "P", Decimal("20.00"), Decimal("2.00"), Decimal("1.35"), Decimal("0.00")),
        ("M14", "P", Decimal("18.00"), Decimal("1.50"), Decimal("1.40"), Decimal("0.00")),
    ]

    for idx, prod in enumerate(productos):
        cambio = False
        tpl = plantillas_excel[idx % len(plantillas_excel)]
        if not prod.proveedor_id:
            prod.proveedor = proveedores[idx % len(proveedores)]
            cambio = True
        if not prod.codigo:
            prod.codigo = tpl[0] if idx < len(plantillas_excel) else f"P{prod.id_producto:02d}"
            cambio = True
        if prod.costo_bulto <= 0 and prod.costo_compra > 0:
            medida = tpl[2]
            merma = tpl[3]
            utiles = max(Decimal("1.00"), medida - merma)
            prod.medida_bulto = medida
            prod.merma_kg = merma
            prod.factor_utilidad = tpl[4]
            prod.costo_bulto = round(prod.costo_compra * utiles, 2)
            diff_ant = tpl[5]
            prod.costo_bulto_anterior = max(Decimal("1000.00"), prod.costo_bulto + (diff_ant * Decimal("10")))
            prod.precio_venta_anterior = max(Decimal("500.00"), prod.precio_venta_unitario + diff_ant)
            cambio = True
        if cambio:
            prod.save()

    if not PedidoProveedor.objects.exists():
        sedes_demo = [
            (Decimal("2.0"), Decimal("1.0"), Decimal("0.0"), Decimal("1.0"), Decimal("2.0"), Decimal("2.0"), Decimal("8.0"), True, Decimal("489000.00")),
            (Decimal("1.0"), Decimal("1.0"), Decimal("1.0"), Decimal("0.0"), Decimal("2.0"), Decimal("1.0"), Decimal("5.0"), False, Decimal("390000.00")),
            (Decimal("3.0"), Decimal("2.0"), Decimal("1.0"), Decimal("1.0"), Decimal("3.0"), Decimal("2.0"), Decimal("12.0"), True, Decimal("520000.00")),
            (Decimal("1.0"), Decimal("0.0"), Decimal("1.0"), Decimal("1.0"), Decimal("2.0"), Decimal("1.0"), Decimal("6.0"), True, Decimal("310000.00")),
            (Decimal("0.0"), Decimal("0.0"), Decimal("0.0"), Decimal("0.0"), Decimal("0.0"), Decimal("0.0"), Decimal("0.0"), False, Decimal("185000.00")),
        ]
        for idx, prod in enumerate(productos[:min(len(productos), 6)]):
            prov = prod.proveedor or proveedores[idx % len(proveedores)]
            sd = sedes_demo[idx % len(sedes_demo)]
            bulto_val = prod.costo_bulto if prod.costo_bulto > 0 else max(Decimal("45000.00"), prod.costo_compra * Decimal("18"))
            PedidoProveedor.objects.create(
                producto=prod,
                proveedor=prov,
                cant_tibasosa=sd[0],
                cant_nobsa=sd[1],
                cant_fira=sd[2],
                cant_aquitania=sd[3],
                cant_la14=sd[4],
                cant_la18=sd[5],
                cantidad_recibida=sd[6],
                recibido_confirmado=sd[7],
                costo_bulto=bulto_val,
                pago_mercado_anterior=sd[8],
                estado_pago="Pendiente",
            )


def inicio(request):
    """
    VISTA PRINCIPAL / LANDING PAGE ('/' y '/inicio/')
    """
    context = {
        'titulo': 'Al Paso Frutería — Mercado Campesino',
        'total_productos': Producto.objects.exclude(tipo_item='E').count(),
    }
    return render(request, 'principal/index.html', context)


def catalogo_frutas_view(request):
    """
    CATÁLOGO INTERACTIVO DE FRUTAS ('/catalogo-frutas/')
    ----------------------------------------------------
    NOTA TÉCNICA (HOJA DATOS):
    Excluye los insumos internos de operación (tipo_item='E': Empaques, Bolsas, Vinipel)
    para que solo sean visibles en #inventario, #proveedores y #resumen administrativo.
    """
    productos = (
        Producto.objects.select_related('categoria', 'proveedor')
        .exclude(tipo_item='E')
        .order_by('id_producto')
    )
    categorias = Categoria.objects.all().order_by('nombre')
    context = {
        'titulo': 'Catálogo de Frutas Frescas — Al Paso Frutería',
        'productos': productos,
        'categorias': categorias,
        'total_productos': productos.count(),
    }
    return render(request, 'principal/catalogo_frutas.html', context)


def _calcular_metricas_reales():
    """
    MOTOR CENTRAL DE MÉTRICAS REALES (PRODUCTOS, INVENTARIO, LIQUIDACIÓN PROVEEDORES Y GANANCIAS)
    ---------------------------------------------------------------------------------------------
    Calcula en tiempo real a partir de la base de datos:
    1. Valoración real del catálogo completo y parámetros de merma/bulto (Hojas 1, 2, 5 y 8).
    2. Liquidación de pedidos por proveedor y comparativo entre mercados (Hojas 2, 3, 4, 6 y 7).
    3. Ganancias netas reales de todo lo vendido filtradas por DÍA, MES, AÑO y General.
    """
    productos = list(Producto.objects.select_related('categoria', 'proveedor').all().order_by('id_producto'))
    categorias = list(Categoria.objects.annotate(num_productos=Count('productos')).order_by('nombre'))
    total_productos = len(productos)
    total_ofertas = sum(1 for p in productos if p.en_oferta)

    total_perecederos_p = sum(1 for p in productos if p.tipo_item == 'P')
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
            'proveedor_telefono': p.proveedor.telefono if p.proveedor else '',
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
                'bultos_pedidos': Decimal('0.0'),
                'bultos_recibidos': Decimal('0.0'),
                'items_requeridos': [],
            }
        entry = mapa_resumen_prov[pid]
        entry['mercado_anterior'] += Decimal(str(ped.pago_mercado_anterior or 0))
        entry['mercado_actual'] += ped.total_liquidacion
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

        tel_clean = ''.join(ch for ch in entry['telefono'] if ch.isdigit())
        if tel_clean and not tel_clean.startswith('57'):
            tel_clean = '57' + tel_clean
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
            'telefono': entry['telefono'],
            'mercado_anterior': m_ant,
            'mercado_actual': m_act,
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

    # Ventas y cálculo real de ganancias por Día, Mes, Año y General
    ahora_local = timezone.localtime(timezone.now())
    hoy = ahora_local.date()
    ventas = list(Venta.objects.select_related('id_usuario_cajero').all().order_by('-fecha_venta'))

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
        if v.estado_venta == 'Anulada':
            ganancia_v = Decimal('0.00')
            costo_v = Decimal('0.00')
        else:
            ganancia_v = round(neto * ratio_ganancia_venta, 2)
            costo_v = round(neto - ganancia_v, 2)

        v.ganancia_estimada = ganancia_v
        v.costo_estimado = costo_v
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
            'estado_venta': v.estado_venta or 'Completada',
            'es_hoy': es_hoy,
            'es_mes': es_mes,
            'es_anio': es_anio,
        })

    total_ventas_count = len(ventas)
    ticket_promedio = round(total_ventas_ingresos / count_general_activas, 2) if count_general_activas > 0 else Decimal('0.00')
    margen_venta_pct = float(round(ratio_ganancia_venta * 100, 1))

    ganancias_periodos = {
        'dia': {
            'label': 'Ventas de Hoy (Día)',
            'count': count_dia,
            'ventas_count': count_dia,
            'ingresos': float(round(ingresos_dia, 2)),
            'costo': float(round(costo_dia, 2)),
            'ganancia': float(round(ganancia_dia, 2)),
            'margen_pct': margen_venta_pct if ingresos_dia > 0 else 0.0,
        },
        'mes': {
            'label': 'Ventas del Mes Actual',
            'count': count_mes,
            'ventas_count': count_mes,
            'ingresos': float(round(ingresos_mes, 2)),
            'costo': float(round(costo_mes, 2)),
            'ganancia': float(round(ganancia_mes, 2)),
            'margen_pct': margen_venta_pct if ingresos_mes > 0 else 0.0,
        },
        'anio': {
            'label': 'Ventas del Año Actual',
            'count': count_anio,
            'ventas_count': count_anio,
            'ingresos': float(round(ingresos_anio, 2)),
            'costo': float(round(costo_anio, 2)),
            'ganancia': float(round(ganancia_anio, 2)),
            'margen_pct': margen_venta_pct if ingresos_anio > 0 else 0.0,
        },
        'general': {
            'label': 'Todas las Ventas Registradas',
            'count': count_general_activas,
            'ventas_count': count_general_activas,
            'ingresos': float(round(total_ventas_ingresos, 2)),
            'costo': float(round(total_ventas_costo, 2)),
            'ganancia': float(round(total_ventas_ganancia, 2)),
            'margen_pct': margen_venta_pct if total_ventas_ingresos > 0 else 0.0,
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

    return {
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
        'ratio_ganancia_pct': round(ratio_ganancia_venta * 100, 1),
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
        'resumen_pagos_proveedores': resumen_pagos_proveedores,
        'total_liquidacion_mercado_actual': total_liquidacion_mercado_actual,
        'total_liquidacion_mercado_anterior': total_liquidacion_mercado_anterior,
        'diferencia_mercados_total': diferencia_mercados_total,
        'total_bultos_pedidos': total_bultos_pedidos,
        'total_bultos_recibidos': total_bultos_recibidos,
        'total_items_requeridos_si': total_items_requeridos_si,
    }


@personal_requerido
def dashboard_view(request):
    """
    PANEL ADMINISTRATIVO PRIVADO ('/dashboard/')
    --------------------------------------------
    Gestión integral del negocio con métricas reales de inventario, liquidación
    de proveedores con merma (Hojas 1..8 de precios_(2).xlsm) y ganancias por periodo.
    """
    User = get_user_model()
    _sincronizar_datos_excel_iniciales()
    metricas = _calcular_metricas_reales()
    total_usuarios = User.objects.count()

    proveedores = Proveedor.objects.all().order_by('razon_social')
    total_proveedores = proveedores.count()
    total_prov_activos = proveedores.filter(estado='Activo').count()
    total_prov_inactivos = total_proveedores - total_prov_activos
    total_prov_con_telefono = proveedores.exclude(telefono__isnull=True).exclude(telefono='').count()

    for u in User.objects.filter(perfil__isnull=True):
        rol_def = 'admin' if u.is_superuser else ('bodeguero' if u.is_staff else 'cliente')
        PerfilUsuario.objects.get_or_create(
            usuario=u,
            defaults={'rol': rol_def, 'estado': 'activo'}
        )

    perfiles_usuarios = PerfilUsuario.objects.select_related('usuario').filter(
        estado='activo',
        usuario__is_active=True
    ).exclude(
        rol='cliente',
        usuario__is_superuser=False
    ).annotate(
        orden_rol=Case(
            When(usuario__is_superuser=True, then=Value(1)),
            When(rol='admin', then=Value(1)),
            When(rol='bodeguero', then=Value(2)),
            When(rol='cajero', then=Value(3)),
            default=Value(4),
            output_field=IntegerField()
        )
    ).order_by('orden_rol', 'usuario__username')

    total_activos = perfiles_usuarios.count()
    total_superadmins = perfiles_usuarios.filter(orden_rol=1).count()
    total_bodegueros = perfiles_usuarios.filter(orden_rol=2).count()
    total_cajeros = perfiles_usuarios.filter(orden_rol=3).count()
    total_staff = perfiles_usuarios.filter(usuario__is_staff=True).count()

    context = {
        **metricas,
        'proveedores': proveedores,
        'perfiles_usuarios': perfiles_usuarios,
        'clientes': Cliente.objects.all(),
        'total_usuarios': total_usuarios,
        'total_proveedores': total_proveedores,
        'total_prov_activos': total_prov_activos,
        'total_prov_inactivos': total_prov_inactivos,
        'total_prov_con_telefono': total_prov_con_telefono,
        'total_activos': total_activos,
        'total_superadmins': total_superadmins,
        'total_bodegueros': total_bodegueros,
        'total_cajeros': total_cajeros,
        'total_admins': total_activos,
        'total_admins_activos': total_activos,
        'total_staff': total_staff,
        'es_admin': es_administrador(request.user),
    }
    return render(request, 'principal/dashboard.html', context)


@personal_requerido
def crear_producto_dashboard(request):
    """
    CREACIÓN DIRECTA DE PRODUCTOS DESDE EL DASHBOARD CON LIQUIDACIÓN DE MERMA Y HOJA3
    """
    if request.method == 'POST':
        form = ProductoForm(request.POST)
        if form.is_valid():
            prod = form.save(commit=False)
            if prod.costo_bulto and prod.costo_bulto > 0 and prod.costo_bulto_anterior <= 0:
                prod.costo_bulto_anterior = prod.costo_bulto
            if prod.precio_venta_anterior <= 0:
                prod.precio_venta_anterior = prod.precio_venta_unitario
            prod.save()
            messages.success(request, f"¡Producto '{prod.nombre}' ({prod.codigo_mostrar}) creado exitosamente en el catálogo!")
        else:
            errores = [f"{err}" for lista in form.errors.values() for err in lista]
            messages.error(request, f"Error al crear el producto: {' '.join(errores)}")

    return redirect('dashboard')


@personal_requerido
def editar_producto_dashboard(request, id_producto):
    """
    EDICIÓN RÁPIDA DE PRECIOS, COSTOS POR BULTO, MERMA, OFERTAS Y STOCK DESDE EL DASHBOARD
    --------------------------------------------------------------------------------------
    Aplica la Fórmula de Respaldo del Excel (PRECIO BASE / $ BASE VENTAS de Hojas 2 y 5):
    - Si el costo del bulto o precio de venta cambia respecto al vigente, guarda el anterior
      en costo_bulto_anterior / precio_venta_anterior para activar la alerta '¿Cambió $ Venta?'.
    - Si costo_bulto se envía en 0 (no se compró hoy), conserva el costo_bulto anterior.
    """
    if request.method == 'POST':
        producto = get_object_or_404(Producto, pk=id_producto)
        precio_previo = producto.precio_venta_unitario
        bulto_previo = producto.costo_bulto

        form = ProductoForm(request.POST, instance=producto)
        if form.is_valid():
            prod = form.save(commit=False)
            # Regla PRECIO BASE (Hoja 2 Col AB): Si no se digitó compra de bulto hoy (0), conservar anterior
            if (not prod.costo_bulto or prod.costo_bulto <= 0) and bulto_previo > 0:
                prod.costo_bulto = bulto_previo
            elif prod.costo_bulto != bulto_previo and bulto_previo > 0:
                prod.costo_bulto_anterior = bulto_previo

            if prod.precio_venta_unitario != precio_previo and precio_previo > 0:
                prod.precio_venta_anterior = precio_previo

            prod.save()
            messages.success(request, f"¡Producto '{prod.nombre}' ({prod.codigo_mostrar}) actualizado con éxito!")
        else:
            errores = [f"{err}" for lista in form.errors.values() for err in lista]
            messages.error(request, f"Error al actualizar el producto: {' '.join(errores)}")

    return redirect('dashboard')


@personal_requerido
def eliminar_producto_dashboard(request, id_producto):
    """
    ELIMINACIÓN DE PRODUCTO DESDE EL DASHBOARD
    """
    if request.method == 'POST':
        producto = get_object_or_404(Producto, pk=id_producto)
        nombre = producto.nombre
        producto.delete()
        messages.success(request, f"El producto '{nombre}' fue eliminado del catálogo.")
    return redirect('dashboard')


@personal_requerido
def guardar_pedido_proveedor_dashboard(request):
    """
    PLANILLA DE PEDIDOS POR SEDE Y LIQUIDACIÓN (HOJAS 2, 4, 6 Y 7 DE precios_(2).xlsm)
    ----------------------------------------------------------------------------------
    Registra o actualiza un pedido de mercado por sedes (Tibasosa, Nobsa, Fira,
    Aquitania, La 14, La 18), calcula la liquidación del proveedor y, si se indica
    un nuevo costo de bulto (> 0), actualiza el costo y precio sugerido (Hoja3) del producto.
    """
    if request.method == 'POST':
        id_pedido = request.POST.get('id_pedido', '').strip()
        producto_id = (request.POST.get('producto_id') or request.POST.get('id_producto') or '').strip()
        proveedor_id = (request.POST.get('proveedor_id') or request.POST.get('id_proveedor') or '').strip()
        estado_pago = request.POST.get('estado_pago', 'Pendiente').strip() or 'Pendiente'
        confirmar_stock = request.POST.get('confirmar_recepcion_stock') in ('on', 'true', '1')

        def _dec(key, default='0'):
            raw = str(request.POST.get(key, default) or default).strip().replace(',', '.')
            try:
                return max(Decimal('0.0'), Decimal(raw))
            except Exception:
                return Decimal(default)

        producto = get_object_or_404(Producto, pk=producto_id) if producto_id.isdigit() else None
        if not producto:
            messages.error(request, "Debes seleccionar un producto válido para registrar el pedido.")
            return redirect('/dashboard/#proveedores')

        proveedor = (
            get_object_or_404(Proveedor, pk=proveedor_id)
            if proveedor_id.isdigit()
            else (producto.proveedor or Proveedor.objects.first())
        )
        if not proveedor:
            messages.error(request, "Debes registrar al menos un proveedor aliado antes de crear un pedido.")
            return redirect('/dashboard/#proveedores')

        cant_tib = _dec('cant_tibasosa')
        cant_nob = _dec('cant_nobsa')
        cant_fir = _dec('cant_fira')
        cant_aqu = _dec('cant_aquitania')
        cant_l14 = _dec('cant_la14')
        cant_l18 = _dec('cant_la18')
        cant_recb = _dec('cantidad_recibida')
        costo_bulto_nuevo = _dec('costo_bulto')
        pago_ant = _dec('pago_mercado_anterior')

        # Regla PRECIO BASE (Hoja 2 Col AB): Si el costo bulto enviado es 0, usar el costo bulto vigente del producto
        if costo_bulto_nuevo <= 0:
            costo_bulto_nuevo = producto.costo_bulto if producto.costo_bulto > 0 else (producto.costo_compra * producto.unidades_utiles_bulto)

        if id_pedido.isdigit():
            pedido = get_object_or_404(PedidoProveedor, pk=int(id_pedido))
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
        pedido.cantidad_recibida = cant_recb
        pedido.costo_bulto = costo_bulto_nuevo
        pedido.estado_pago = estado_pago if estado_pago in ('Pendiente', 'Pagado') else 'Pendiente'
        if pago_ant > 0 or not pedido.pk:
            pedido.pago_mercado_anterior = pago_ant

        if confirmar_stock and not pedido.recibido_confirmado:
            bultos_efectivos = cant_recb if cant_recb > 0 else pedido.cantidad_pedida
            if bultos_efectivos > 0:
                pedido.cantidad_recibida = bultos_efectivos
                unidades_ingreso = round(bultos_efectivos * producto.unidades_utiles_bulto, 2)
                producto.stock_actual = round(Decimal(str(producto.stock_actual or 0)) + unidades_ingreso, 3)
                if producto.stock_actual > 0 and producto.estado == 'Agotado':
                    producto.estado = 'Disponible'
                pedido.recibido_confirmado = True

        pedido.save()

        # Sincronizar vínculo Producto -> Proveedor y actualizar precio con Merma + Redondeo Hoja3 si cambió costo_bulto
        if producto.proveedor_id != proveedor.id_proveedor:
            producto.proveedor = proveedor
        if costo_bulto_nuevo > 0 and costo_bulto_nuevo != producto.costo_bulto:
            if producto.costo_bulto > 0:
                producto.costo_bulto_anterior = producto.costo_bulto
            producto.costo_bulto = costo_bulto_nuevo
            producto.costo_compra = producto.costo_unitario_real_bulto
            nuevo_precio = producto.precio_venta_sugerido_hoja3
            if nuevo_precio > producto.costo_compra:
                producto.precio_venta_anterior = producto.precio_venta_unitario
                producto.precio_venta_unitario = nuevo_precio
        producto.save()

        messages.success(
            request,
            f"¡Pedido de '{producto.nombre}' ({producto.codigo_mostrar}) con {proveedor.razon_social} guardado! "
            f"Pedido: {pedido.cantidad_pedida:g} bultos • Liquidación: ${pedido.total_liquidacion:,.0f} COP."
        )
    return redirect('/dashboard/#proveedores')


@personal_requerido
def confirmar_recepcion_pedido_dashboard(request, id_pedido):
    """
    PUENTE #PROVEEDORES -> #INVENTARIO (HOJA 4: FORMATO PEDIDOS Ped vs Recb)
    ------------------------------------------------------------------------
    Verifica los bultos recibidos (Recb), calcula los kilos/unidades útiles descontando
    la merma del bulto [ Recb * (Medida - Merma) ] y los suma automáticamente al
    stock_actual del producto en #inventario, actualizando su costo y precio redondeado.
    """
    if request.method == 'POST':
        pedido = get_object_or_404(PedidoProveedor.objects.select_related('producto', 'proveedor'), pk=id_pedido)
        producto = pedido.producto

        recb_raw = str(request.POST.get('cantidad_recibida', '') or '').strip().replace(',', '.')
        try:
            recb_val = Decimal(recb_raw) if recb_raw else pedido.cantidad_recibida
        except Exception:
            recb_val = pedido.cantidad_recibida

        if recb_val <= 0 and pedido.cantidad_pedida > 0:
            recb_val = pedido.cantidad_pedida

        pedido.cantidad_recibida = recb_val
        unidades_ingreso = round(recb_val * producto.unidades_utiles_bulto, 2)

        if not pedido.recibido_confirmado and unidades_ingreso > 0:
            producto.stock_actual = round(Decimal(str(producto.stock_actual or 0)) + unidades_ingreso, 3)
            if producto.stock_actual > 0 and producto.estado == 'Agotado':
                producto.estado = 'Disponible'

        # Actualizar costo y precio con Merma + Hoja3 solo si costo_bulto > 0 (Fórmula Respaldo PRECIO BASE)
        if pedido.costo_bulto > 0:
            if producto.costo_bulto > 0 and producto.costo_bulto != pedido.costo_bulto:
                producto.costo_bulto_anterior = producto.costo_bulto
            producto.costo_bulto = pedido.costo_bulto
            nuevo_costo_unit = producto.costo_unitario_real_bulto
            nuevo_precio_venta = producto.precio_venta_sugerido_hoja3
            if nuevo_precio_venta > nuevo_costo_unit:
                if producto.precio_venta_unitario != nuevo_precio_venta:
                    producto.precio_venta_anterior = producto.precio_venta_unitario
                producto.costo_compra = nuevo_costo_unit
                producto.precio_venta_unitario = nuevo_precio_venta

        producto.save()
        pedido.recibido_confirmado = True
        pedido.save()

        messages.success(
            request,
            f"¡Recepción confirmada ({recb_val:g} bultos de {producto.nombre})! "
            f"Se sumaron +{unidades_ingreso:g} {producto.unidad_medida} útiles (descontando merma) al Stock de #inventario."
        )
    return redirect('/dashboard/#proveedores')


@personal_requerido
def macro_limpiar_pedidos_dashboard(request):
    """
    MACRO VBA Sub FILTRAR() -> LIMPIAR PLANILLA PARA NUEVO MERCADO Y ROTAR HOJA4
    ----------------------------------------------------------------------------
    Equivalente web a Range("H8245:N8305").ClearContents de Module2 en precios_(2).xlsm:
    1. Traslada el total liquidado actual al campo 'pago_mercado_anterior' (Hoja4).
    2. Reinicia en 0 las cantidades por sede (Tibasosa, Nobsa, Fira, Aquitania, La 14, La 18)
       y el estado de recepción para iniciar un nuevo día de mercado.
    """
    if request.method == 'POST':
        pedidos = PedidoProveedor.objects.all()
        for ped in pedidos:
            liq_actual = ped.total_liquidacion
            if liq_actual > 0:
                ped.pago_mercado_anterior = liq_actual
            ped.cant_tibasosa = Decimal('0.0')
            ped.cant_nobsa = Decimal('0.0')
            ped.cant_fira = Decimal('0.0')
            ped.cant_aquitania = Decimal('0.0')
            ped.cant_la14 = Decimal('0.0')
            ped.cant_la18 = Decimal('0.0')
            ped.cantidad_recibida = Decimal('0.0')
            ped.recibido_confirmado = False
            ped.estado_pago = 'Pendiente'
            ped.fecha_mercado = timezone.localdate()
            ped.save()
        messages.success(
            request,
            "¡Macro ejecutada! Se guardó el acumulado en Mercado Anterior (Hoja4) y se limpiaron las cantidades por sede para el nuevo pedido."
        )
    return redirect('/dashboard/#proveedores')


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
    if proveedor_id.isdigit():
        proveedor_filtro = get_object_or_404(Proveedor, pk=int(proveedor_id))
        qs = qs.filter(proveedor=proveedor_filtro)

    pedidos_activos = [ped for ped in qs if ped.cantidad_pedida > 0]
    total_bultos = sum((ped.cantidad_pedida for ped in pedidos_activos), Decimal('0.0'))
    total_recibidos = sum((ped.cantidad_recibida for ped in pedidos_activos), Decimal('0.0'))
    total_liquidacion = sum((ped.total_liquidacion for ped in pedidos_activos), Decimal('0.00'))

    whatsapp_url = ""
    if proveedor_filtro and proveedor_filtro.telefono:
        tel_clean = ''.join(ch for ch in proveedor_filtro.telefono if ch.isdigit())
        if tel_clean and not tel_clean.startswith('57'):
            tel_clean = '57' + tel_clean
        lineas = [
            f"• {p.producto.codigo_mostrar} {p.producto.nombre}: {p.cantidad_pedida:g} bultos"
            for p in pedidos_activos
        ]
        msg = (
            f"Hola *{proveedor_filtro.razon_social}*, compartimos la *Orden de Pedido - Al Paso Frutería*:\n"
            + ("\n".join(lineas) if lineas else "• Sin bultos pendientes")
            + f"\n*Total Estimado:* ${total_liquidacion:,.0f} COP"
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
    }
    return render(request, 'principal/proveedores/orden_pedido.html', context)


@personal_requerido
def crear_categoria_dashboard(request):
    """
    CREACIÓN DE CATEGORÍA DESDE EL DASHBOARD CON VALIDACIÓN
    """
    if request.method == 'POST':
        form = CategoriaForm(request.POST)
        if form.is_valid():
            cat = form.save()
            messages.success(request, f"¡Categoría '{cat.nombre}' creada exitosamente!")
        else:
            errores = [f"{err}" for lista in form.errors.values() for err in lista]
            messages.error(request, f"Error al crear la categoría: {' '.join(errores)}")
    return redirect('dashboard')


@personal_requerido
def eliminar_categoria_dashboard(request, id_categoria):
    """
    ELIMINACIÓN DE CATEGORÍA DESDE EL DASHBOARD
    """
    if request.method == 'POST':
        categoria = get_object_or_404(Categoria, pk=id_categoria)
        if categoria.productos.exists():
            messages.warning(request, f"No se puede eliminar '{categoria.nombre}' porque contiene productos asociados.")
        else:
            nombre = categoria.nombre
            categoria.delete()
            messages.success(request, f"Categoría '{nombre}' eliminada con éxito.")
    return redirect('dashboard')


@login_required
def crear_usuario_dashboard(request):
    """
    CRUD REGISTROS Y ROLES: CREACIÓN DE USUARIO DESDE EL DASHBOARD (FBV)
    """
    if not es_administrador(request.user):
        messages.error(request, 'Acceso denegado: Únicamente los administradores tienen permiso para registrar nuevos usuarios.')
        return redirect('/dashboard/#usuarios')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        telefono = request.POST.get('telefono', '').strip()
        rol = request.POST.get('rol', 'cajero').strip().lower()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not username or not email or not password:
            messages.error(request, 'El nombre de usuario, correo electrónico y contraseña son obligatorios.')
            return redirect('/dashboard/#usuarios')

        if password != confirm_password:
            messages.error(request, 'Las contraseñas ingresadas no coinciden.')
            return redirect('/dashboard/#usuarios')

        if User.objects.filter(username=username).exists():
            messages.error(request, f"El nombre de usuario '{username}' ya está registrado.")
            return redirect('/dashboard/#usuarios')

        if User.objects.filter(email=email).exists():
            messages.error(request, f"El correo electrónico '{email}' ya se encuentra en uso.")
            return redirect('/dashboard/#usuarios')

        if rol not in ['admin', 'bodeguero', 'cajero']:
            rol = 'cajero'

        es_super = (rol == 'admin')
        nuevo_usuario = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            is_staff=True,
            is_superuser=es_super
        )

        perfil, _ = PerfilUsuario.objects.update_or_create(
            usuario=nuevo_usuario,
            defaults={
                'telefono': telefono,
                'rol': rol,
                'estado': 'activo'
            }
        )

        rol_nombre = perfil.nombre_rol
        messages.success(request, f"¡Usuario '{username}' registrado exitosamente con rol de {rol_nombre}!")

    return redirect('/dashboard/#usuarios')


@login_required
def editar_usuario_dashboard(request, user_id):
    """
    CRUD REGISTROS Y ROLES: EDICIÓN DE USUARIO Y ROL (FBV CON get_object_or_404)
    """
    if not es_administrador(request.user):
        messages.error(request, 'Acceso denegado: Únicamente los administradores tienen permiso para modificar usuarios y roles.')
        return redirect('/dashboard/#usuarios')

    target_user = get_object_or_404(User, pk=user_id)

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        telefono = request.POST.get('telefono', '').strip()
        rol = request.POST.get('rol', '').strip().lower()
        estado = request.POST.get('estado', 'activo').strip().lower()
        nueva_password = request.POST.get('nueva_password', '').strip()

        if not username or not email:
            messages.error(request, 'El nombre de usuario y correo electrónico no pueden estar vacíos.')
            return redirect('/dashboard/#usuarios')

        if User.objects.filter(username=username).exclude(pk=target_user.pk).exists():
            messages.error(request, f"El nombre de usuario '{username}' ya pertenece a otra cuenta.")
            return redirect('/dashboard/#usuarios')

        if User.objects.filter(email=email).exclude(pk=target_user.pk).exists():
            messages.error(request, f"El correo electrónico '{email}' ya está registrado en otra cuenta.")
            return redirect('/dashboard/#usuarios')

        if rol not in ['admin', 'bodeguero', 'cajero']:
            rol = getattr(getattr(target_user, 'perfil', None), 'rol', 'cajero')

        if estado not in ['activo', 'inactivo']:
            estado = 'activo'

        if request.user.pk == target_user.pk:
            if estado == 'inactivo':
                messages.error(request, 'No puedes desactivar tu propia cuenta mientras estás en sesión activa.')
                return redirect('/dashboard/#usuarios')
            if rol != 'admin' and target_user.is_superuser:
                messages.warning(request, 'No puedes degradar tu propio rol de Super Admin en sesión.')
                rol = 'admin'

        target_user.username = username
        target_user.first_name = first_name
        target_user.last_name = last_name
        target_user.email = email

        if rol == 'admin':
            target_user.is_superuser = True
            target_user.is_staff = True
        else:
            target_user.is_superuser = False
            target_user.is_staff = True

        target_user.is_active = (estado != 'inactivo')

        if nueva_password:
            target_user.set_password(nueva_password)

        target_user.save()

        perfil, _ = PerfilUsuario.objects.get_or_create(usuario=target_user)
        perfil.rol = rol
        perfil.estado = estado
        perfil.telefono = telefono
        perfil.save()

        messages.success(request, f"¡Usuario '{target_user.username}' y rol '{perfil.nombre_rol}' actualizados exitosamente!")

    return redirect('/dashboard/#usuarios')


@login_required
def eliminar_usuario_dashboard(request, user_id):
    """
    CRUD REGISTROS Y ROLES: ELIMINACIÓN DEFINITIVA CON CONFIRMACIÓN POST
    """
    if not es_administrador(request.user):
        messages.error(request, 'Acceso denegado: Únicamente los administradores tienen permiso para eliminar usuarios del sistema.')
        return redirect('/dashboard/#usuarios')

    if request.method == 'POST':
        target_user = get_object_or_404(User, pk=user_id)

        if request.user.pk == target_user.pk:
            messages.error(request, 'Acción no permitida: no puedes eliminar tu propia cuenta de administrador en sesión.')
            return redirect('/dashboard/#usuarios')

        nombre_eliminado = target_user.username
        target_user.delete()
        messages.success(request, f"El usuario '{nombre_eliminado}' y su rol han sido eliminados correctamente.")
    else:
        messages.warning(request, 'La eliminación de usuarios requiere confirmación mediante petición POST.')

    return redirect('/dashboard/#usuarios')


@personal_requerido
def exportar_inventario_csv(request):
    """
    EXPORTACIÓN DE INVENTARIO Y HABLADORES DE PRECIO COMPATIBLE CON EXCEL (UTF-8-SIG)
    Incluye las columnas de la Hoja DATOS, Merma, Hoja3 y Alerta ¿Cambió $ Venta?.
    """
    response = HttpResponse(content_type='text/csv; charset=utf-8-sig')
    fecha_str = timezone.now().strftime('%Y-%m-%d')
    response['Content-Disposition'] = f'attachment; filename="inventario_el_paso_{fecha_str}.csv"'

    writer = csv.writer(response, delimiter=';')
    writer.writerow([
        'ID Producto',
        'Nombre del Producto',
        'Categoría',
        'Código (DATOS)',
        'Línea Operativa',
        'Proveedor Aliado',
        'Costo Bulto / Paca ($ COP)',
        'Medida Bulto',
        'Merma (Kg)',
        'Unidades Útiles',
        'Factor % Utilidad',
        'Costo Unitario Compra ($ COP)',
        'Precio Venta Anterior ($ COP)',
        'Precio Venta Vigente ($ COP)',
        '¿Cambió $ Venta?',
        'En Oferta',
        'Precio Efectivo ($ COP)',
        'Margen Ganancia ($ COP)',
        'Porcentaje Margen (%)',
        'Stock Actual',
        'Unidad de Medida',
        'Estado',
        'Origen / Cosecha',
        'Inversión Total Lote ($ COP)',
        'Valor Comercial Lote ($ COP)'
    ])

    productos = Producto.objects.select_related('categoria', 'proveedor').all().order_by('id_producto')
    for p in productos:
        inversion_prod = float(p.costo_compra * p.stock_actual)
        venta_prod = float(p.precio_efectivo * p.stock_actual)
        writer.writerow([
            p.id_producto,
            p.nombre,
            p.categoria.nombre if p.categoria else 'General',
            p.codigo_mostrar,
            p.etiqueta_tipo_item,
            p.proveedor.razon_social if p.proveedor else 'Sin asignar',
            f"{p.costo_bulto:.2f}",
            f"{p.medida_bulto:.2f}",
            f"{p.merma_kg:.2f}",
            f"{p.unidades_utiles_bulto:.2f}",
            f"{p.factor_utilidad:.2f}",
            f"{p.costo_compra:.2f}",
            f"{p.precio_venta_anterior:.2f}",
            f"{p.precio_venta_unitario:.2f}",
            'SI' if p.cambio_precio_venta else 'NO',
            'Sí' if p.en_oferta else 'No',
            f"{p.precio_efectivo:.2f}",
            f"{p.margen_ganancia:.2f}",
            f"{p.porcentaje_margen:.1f}%",
            f"{p.stock_actual:.3f}",
            p.unidad_medida,
            p.estado,
            p.origen,
            f"{inversion_prod:.2f}",
            f"{venta_prod:.2f}"
        ])

    return response


@personal_requerido
def crear_proveedor_dashboard(request):
    """
    REGISTRO DE NUEVO PROVEEDOR AGRÍCOLA DESDE EL DASHBOARD
    """
    if request.method == 'POST':
        form = ProveedorForm(request.POST)
        if form.is_valid():
            prov = form.save()
            messages.success(request, f"¡Proveedor '{prov.razon_social}' registrado con éxito!")
        else:
            errores = [f"{err}" for lista in form.errors.values() for err in lista]
            messages.error(request, f"Error al registrar el proveedor: {' '.join(errores)}")
    return redirect('dashboard')


@personal_requerido
def editar_proveedor_dashboard(request, id_proveedor):
    """
    EDICIÓN DE PROVEEDOR AGRÍCOLA EXISTENTE
    """
    if request.method == 'POST':
        proveedor = get_object_or_404(Proveedor, pk=id_proveedor)
        form = ProveedorForm(request.POST, instance=proveedor)
        if form.is_valid():
            prov = form.save()
            messages.success(request, f"¡Proveedor '{prov.razon_social}' actualizado con éxito!")
        else:
            errores = [f"{err}" for lista in form.errors.values() for err in lista]
            messages.error(request, f"Error al actualizar el proveedor: {' '.join(errores)}")
    return redirect('dashboard')


@personal_requerido
def eliminar_proveedor_dashboard(request, id_proveedor):
    """
    ELIMINACIÓN DE PROVEEDOR AGRÍCOLA
    """
    if request.method == 'POST':
        proveedor = get_object_or_404(Proveedor, pk=id_proveedor)
        razon = proveedor.razon_social
        proveedor.delete()
        messages.success(request, f"El proveedor '{razon}' fue eliminado exitosamente.")
    return redirect('dashboard')


@personal_requerido
def crear_venta_dashboard(request):
    """
    CRUD VENTAS: REGISTRO DE NUEVA TRANSACCIÓN DESDE EL DASHBOARD (MODAL / VENTANA)
    """
    if request.method == 'POST':
        datos = _extraer_datos_venta(request.POST)
        nueva_venta = Venta.objects.create(
            id_usuario_cajero=request.user,
            **datos
        )
        messages.success(request, f"¡Venta #VTA-{nueva_venta.id_venta} registrada exitosamente por ${nueva_venta.total_neto:,.2f} COP!")

    return redirect('/dashboard/#ventas')


@personal_requerido
def editar_venta_dashboard(request, id_venta):
    """
    CRUD VENTAS: MODIFICACIÓN DE VENTA DESDE EL DASHBOARD (MODAL / VENTANA)
    """
    venta = get_object_or_404(Venta, pk=id_venta)
    if request.method == 'POST':
        datos = _extraer_datos_venta(request.POST)
        for campo, valor in datos.items():
            setattr(venta, campo, valor)
        venta.save()

        messages.success(request, f"¡Venta #VTA-{venta.id_venta} actualizada exitosamente!")

    return redirect('/dashboard/#ventas')


@personal_requerido
def eliminar_venta_dashboard(request, id_venta):
    """
    CRUD VENTAS: ELIMINACIÓN DE VENTA DESDE EL DASHBOARD (MODAL / VENTANA POST)
    """
    if request.method == 'POST':
        venta = get_object_or_404(Venta, pk=id_venta)
        num_venta = venta.id_venta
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
        Venta.objects.select_related('id_usuario_cajero'),
        pk=id_venta,
    )
    return render(request, 'principal/ventas/recibo_venta.html', {'venta': venta})


def registrar_pedido_whatsapp(request):
    """
    ENDPOINT API: REGISTRO Y ACTUALIZACIÓN EN TIEMPO REAL DE PEDIDOS DEL CARRITO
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

    venta_existente = None
    if id_venta_raw and str(id_venta_raw).isdigit():
        venta_existente = Venta.objects.filter(pk=int(id_venta_raw)).first()

    if monto <= Decimal('0.00'):
        if venta_existente and venta_existente.estado_venta == 'Pendiente':
            vid = venta_existente.id_venta
            venta_existente.delete()
            request.session.pop('active_venta_id', None)
            return JsonResponse({'ok': True, 'deleted': True, 'eliminada': True, 'id_venta': None, 'eliminado': vid}, status=200)
        return JsonResponse({'ok': False, 'error': 'Monto de pedido inválido.'}, status=400)

    if venta_existente:
        venta_existente.subtotal = monto
        venta_existente.total_neto = max(Decimal('0.00'), monto - (venta_existente.descuento or Decimal('0.00')))
        venta_existente.fecha_venta = timezone.now()
        venta_existente.save()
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
    request.session['active_venta_id'] = nueva_venta.id_venta
    return JsonResponse({
        'ok': True,
        'updated': False,
        'id_venta': nueva_venta.id_venta,
        'codigo': f'#VTA-{nueva_venta.id_venta}',
        'total_neto': float(nueva_venta.total_neto),
    }, status=201)


def estado_tiempo_real_api(request):
    """
    ENDPOINT API DE SINCRONIZACIÓN EN TIEMPO REAL ('/api/estado-tiempo-real/')
    """
    m = _calcular_metricas_reales()
    firma_partes = [
        f"p:{p['id_producto']}:{p['precio_efectivo']}:{p['stock_actual']}:{p['estado']}:{p['en_oferta']}"
        for p in m['productos_resumen']
    ] + [
        f"v:{v['id_venta']}:{v['total_neto']}:{v['estado_venta']}:{v['medio_pago']}:{v['origen_venta']}"
        for v in m['ventas_json']
    ]
    version_hash = str(hash('|'.join(firma_partes)))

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


class CustomLoginView(auth_views.LoginView):
    """
    VISTA DE INICIO DE SESIÓN CON REDIRECCIÓN INTELIGENTE POR ROL
    """
    template_name = 'principal/login.html'

    def get_default_redirect_url(self):
        user = self.request.user
        if user.is_authenticated and es_personal_operativo(user):
            return str(reverse_lazy('dashboard'))
        if user.is_authenticated:
            nombre = user.first_name or user.username
            messages.success(self.request, f'¡Bienvenido de nuevo a Al Paso Frutería, {nombre}!')
        return str(reverse_lazy('index'))


def error_404_view(request, exception=None):
    return render(request, 'principal/404.html', status=404)


def error_500_view(request):
    return render(request, 'principal/500.html', status=500)


def logout_view(request):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    logout(request)
    return redirect('index')


def registro_view(request):
    if request.user.is_authenticated:
        return redirect('index')

    form_data = {}

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        email = request.POST.get('email', '').strip()
        telefono = request.POST.get('telefono', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        terminos = request.POST.get('terms')

        form_data = {
            'username': username,
            'email': email,
            'telefono': telefono,
        }

        if not username or not email or not password:
            messages.error(request, 'Por favor completa todos los campos obligatorios.')
            return render(request, 'principal/registro.html', {'form_data': form_data})

        if not terminos:
            messages.error(request, 'Debes aceptar los términos de servicio y políticas de privacidad para registrarte.')
            return render(request, 'principal/registro.html', {'form_data': form_data})

        if password != confirm_password:
            messages.error(request, 'Las contraseñas ingresadas no coinciden.')
            return render(request, 'principal/registro.html', {'form_data': form_data})

        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, 'El correo electrónico ingresado no tiene un formato válido.')
            return render(request, 'principal/registro.html', {'form_data': form_data})

        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, 'El nombre de usuario ya se encuentra registrado.')
            return render(request, 'principal/registro.html', {'form_data': form_data})

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, 'El correo electrónico ya está en uso.')
            return render(request, 'principal/registro.html', {'form_data': form_data})

        try:
            validate_password(password)
        except ValidationError as e:
            for err in e.messages:
                messages.error(request, err)
            return render(request, 'principal/registro.html', {'form_data': form_data})

        nuevo_usuario = User.objects.create_user(
            username=username,
            email=email,
            password=password
        )
        nuevo_usuario.is_staff = False
        nuevo_usuario.is_superuser = False
        nuevo_usuario.save()

        perfil, _ = PerfilUsuario.objects.get_or_create(usuario=nuevo_usuario)
        perfil.telefono = telefono
        perfil.rol = 'cliente'
        perfil.estado = 'activo'
        perfil.save()

        auth_login(request, nuevo_usuario, backend='principal.backends.EmailOrUsernameModelBackend')
        messages.success(request, f'¡Bienvenido a Al Paso Frutería, {username}!')
        return redirect('index')

    return render(request, 'principal/registro.html', {'form_data': form_data})


# ==============================================================================
# CRUD SEGURO GUIA 4 (PRODUCTOS Y CATEGORIAS - FBV Y CBV)
# ==============================================================================

@personal_requerido
def producto_listar(request):
    productos = Producto.objects.select_related("categoria").order_by("nombre")
    return render(
        request,
        "principal/productos/lista.html",
        {"productos": productos, "titulo": "Gestion de productos"},
    )


@personal_requerido
def producto_crear(request):
    datos = request.POST if request.method == "POST" else None
    formulario = ProductoForm(datos)
    if request.method == "POST":
        if formulario.is_valid():
            formulario.save()
            messages.success(request, "El producto se creo correctamente.")
            return redirect("principal:producto_listar")
        messages.error(request, "Revisa los errores del formulario.")
    return render(
        request,
        "principal/productos/formulario.html",
        {"formulario": formulario, "titulo": "Crear producto"},
    )


@personal_requerido
def producto_editar(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    datos = request.POST if request.method == "POST" else None
    formulario = ProductoForm(datos, instance=producto)
    if request.method == "POST":
        if formulario.is_valid():
            formulario.save()
            messages.success(request, "El producto se actualizo correctamente.")
            return redirect("principal:producto_listar")
        messages.error(request, "Revisa los errores del formulario.")
    return render(
        request,
        "principal/productos/formulario.html",
        {
            "formulario": formulario,
            "producto": producto,
            "titulo": "Editar producto",
        },
    )


@personal_requerido
def producto_eliminar(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    if request.method == "POST":
        producto.delete()
        messages.success(request, "El producto se elimino correctamente.")
        return redirect("principal:producto_listar")
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET", "POST"])
    return render(
        request,
        "principal/productos/confirmar_eliminar.html",
        {"objeto": producto, "titulo": "Eliminar producto"},
    )


class CategoriaListaView(PersonalRequeridoMixin, ListView):
    model = Categoria
    template_name = "principal/categorias/lista.html"
    context_object_name = "categorias"
    ordering = ["nombre"]

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Gestion de categorias"
        return contexto


class CategoriaCrearView(PersonalRequeridoMixin, SuccessMessageMixin, CreateView):
    model = Categoria
    form_class = CategoriaForm
    template_name = "principal/categorias/formulario.html"
    success_url = reverse_lazy("principal:categoria_listar")
    success_message = "La categoria «%(nombre)s» se creo correctamente."

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Crear categoria"
        return contexto


class CategoriaEditarView(PersonalRequeridoMixin, SuccessMessageMixin, UpdateView):
    model = Categoria
    form_class = CategoriaForm
    template_name = "principal/categorias/formulario.html"
    success_url = reverse_lazy("principal:categoria_listar")
    success_message = "La categoria «%(nombre)s» se actualizo correctamente."

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Editar categoria"
        return contexto


class CategoriaEliminarView(PersonalRequeridoMixin, DeleteView):
    model = Categoria
    template_name = "principal/categorias/confirmar_eliminar.html"
    success_url = reverse_lazy("principal:categoria_listar")

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Eliminar categoria"
        return contexto

    def form_valid(self, form):
        messages.success(self.request, "La categoria se elimino correctamente.")
        return super().form_valid(form)
