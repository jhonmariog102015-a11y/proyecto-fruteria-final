# ==============================================================================
# principal/views/panel.py
# Panel administrativo: contexto del dashboard, productos, categorías y exportación de inventario.
# ==============================================================================

import csv
from decimal import Decimal
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from ..servicios.numeros import fila_segura, numero_csv
from ..forms import CategoriaForm, ProductoForm
from ..models import Categoria, Cliente, PerfilUsuario, Producto, Proveedor
from ..permisos import (
    admin_requerido, es_administrador, es_bodega, nivel_finanzas, personal_requerido, porcentaje_descuento_personal,
)
from ..servicios import inventario
from ..servicios.metricas import _calcular_metricas_reales
from ..servicios.navegacion import redirigir_dashboard
from .api import datos_estado_tiempo_real
from .operacion import MEDIOS_PAGO_CAJA, mas_vendidos_ids
from .respaldos import contexto_respaldos
from .ventas import ancho_ticket_por_defecto


def _contexto_dashboard(request):
    """
    Construye el contexto común del panel administrativo:
    métricas reales de inventario, ventas y proveedores + usuarios activos por rol.
    No escribe en la base de datos (los perfiles los garantiza la señal post_save de User).
    """
    metricas = _calcular_metricas_reales()

    proveedores = list(Proveedor.objects.all().order_by('razon_social'))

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

    conteos = perfiles_usuarios.aggregate(
        total_activos=Count('pk'),
        total_admins=Count('pk', filter=Q(orden_rol=1)),
        total_superadmins=Count('pk', filter=Q(usuario__is_superuser=True)),
        total_bodegueros=Count('pk', filter=Q(orden_rol=2)),
        total_cajeros=Count('pk', filter=Q(orden_rol=3)),
        total_staff=Count('pk', filter=Q(usuario__is_staff=True)),
    )

    # Las cuentas desactivadas se listan aparte para poder reactivarlas (antes desaparecían del panel).
    perfiles_inactivos = (
        PerfilUsuario.objects.select_related('usuario')
        .filter(Q(estado='inactivo') | Q(usuario__is_active=False))
        .exclude(rol='cliente', usuario__is_superuser=False)
        .order_by('usuario__username')
    ) if es_administrador(request.user) else PerfilUsuario.objects.none()

    return {
        **metricas,
        **conteos,
        'proveedores': proveedores,
        'perfiles_usuarios': perfiles_usuarios,
        'perfiles_inactivos': perfiles_inactivos,
        'clientes': Cliente.objects.all(),
        'total_proveedores': len(proveedores),
        'es_admin': es_administrador(request.user),
        'es_bodega': es_bodega(request.user),
    }


@personal_requerido
def dashboard_view(request):
    """
    PANEL ADMINISTRATIVO PRIVADO ('/dashboard/')
    --------------------------------------------
    Resumen, inventario, ventas, proveedores y usuarios con métricas reales.
    No escribe en la base de datos durante peticiones GET.
    """
    contexto = _contexto_dashboard(request)
    perfil = getattr(request.user, 'perfil', None)
    contexto['rol_usuario'] = perfil.nombre_rol if perfil else ('Super Admin' if request.user.is_superuser else 'Personal')
    # Datos que consume static/js/panel/dashboard.js (mismas claves que /api/estado-tiempo-real/)
    # Para el personal que no es administrador se usa la versión sin costos ni ganancias.
    en_vivo = datos_estado_tiempo_real(contexto, nivel=nivel_finanzas(request.user))
    contexto['datos_panel'] = {
        'serie_30_dias': en_vivo['serie_30_dias'],
        'periodos_comparados': en_vivo['periodos_comparados'],
        'top_productos': en_vivo['top_productos'],
        'top_productos_catalogo': en_vivo['top_productos_catalogo'],
        'top_productos_es_estimado': en_vivo['top_productos_es_estimado'],
        'medios_pago': en_vivo['medios_pago'],
        'pendientes': en_vivo['pendientes'],
        'inventario': {
            'inversion': float(contexto['inversion_total']),
            'valor_venta': float(contexto['valor_venta_potencial']),
            'ganancia': float(contexto['ganancia_potencial']),
        } if contexto['es_admin'] else {},
    }
    contexto['productos_resumen'] = en_vivo['productos_resumen']
    contexto['ventas_json'] = en_vivo['ventas']
    if request.user.is_superuser:
        contexto['respaldo'] = contexto_respaldos(request)
    if contexto['es_admin']:
        # Enlace de recuperación recién generado (se muestra una sola vez en la sección Usuarios).
        contexto['enlace_recuperacion'] = request.session.pop('enlace_recuperacion', None)
    # Caja (static/js/panel/caja.js): medios de pago, botones rápidos y cómo leer la balanza.
    contexto['caja_medios'] = MEDIOS_PAGO_CAJA
    contexto['caja_config'] = {
        'url_cobrar': reverse('op_caja_venta'),
        'usuario': request.user.username,
        'rapidos': mas_vendidos_ids(),
        'balanza_modo': 'precio' if getattr(settings, 'CAJA_BALANZA_MODO', 'peso') == 'precio' else 'peso',
        'ancho_ticket': ancho_ticket_por_defecto(),
        # Tope de descuento: la caja lo revisa antes de cobrar (también sin conexión).
        'descuento_max_pct': None if contexto['es_admin'] else float(porcentaje_descuento_personal()),
    }
    # Versión de los datos en vivo: la primera consulta del panel no repite lo que ya trae la página.
    contexto['version_datos'] = en_vivo['version']
    return render(request, 'principal/panel/dashboard.html', contexto)


@admin_requerido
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
            with transaction.atomic():
                prod.save()
                inventario.registrar_cambio_directo(prod, Decimal('0'), request.user, creado=True)
            messages.success(request, f"¡Producto '{prod.nombre}' ({prod.codigo_mostrar}) creado exitosamente en el catálogo!")
        else:
            errores = [f"{err}" for lista in form.errors.values() for err in lista]
            messages.error(request, f"Error al crear el producto: {' '.join(errores)}")

    return redirigir_dashboard(request, 'inventario')


@admin_requerido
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

            # El stock no está en el formulario de edición (ver ProductoForm): se guarda el que tiene
            # la base en este momento, con lo que se haya vendido mientras el formulario estaba abierto.
            with transaction.atomic():
                prod.stock_actual = Producto.objects.select_for_update().values_list(
                    'stock_actual', flat=True).get(pk=prod.pk)
                prod.save()
            messages.success(request, f"¡Producto '{prod.nombre}' ({prod.codigo_mostrar}) actualizado con éxito!")
        else:
            errores = [f"{err}" for lista in form.errors.values() for err in lista]
            messages.error(request, f"Error al actualizar el producto: {' '.join(errores)}")

    return redirigir_dashboard(request, 'inventario')


@admin_requerido
def eliminar_producto_dashboard(request, id_producto):
    """
    ELIMINACIÓN DE PRODUCTO DESDE EL DASHBOARD (PROTEGIDA CONTRA PÉRDIDA DE HISTORIAL)
    """
    if request.method == 'POST':
        producto = get_object_or_404(Producto, pk=id_producto)
        nombre = producto.nombre
        try:
            with transaction.atomic():
                # Los lotes solo reparten el stock: se van con el producto. Si tiene ventas, pedidos
                # o mermas, PROTECT lo impide y la transacción deja los lotes como estaban.
                producto.lotes.all().delete()
                producto.delete()
            messages.success(request, f"El producto '{nombre}' fue eliminado del catálogo.")
        except ProtectedError:
            messages.warning(
                request,
                f"No se puede eliminar '{nombre}' porque tiene pedidos a proveedor, ventas, lotes o mermas registrados. "
                "Puedes marcar su estado como 'Agotado' para conservar el historial contable."
            )
    return redirigir_dashboard(request, 'inventario')


@admin_requerido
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
    return redirigir_dashboard(request, 'inventario')


def _eliminar_categoria_vacia(request, categoria):
    """
    Elimina una categoría solo si no tiene productos (evita el borrado en cascada de
    productos y el ProtectedError por historial). Retorna True si se eliminó.
    """
    nombre = categoria.nombre
    try:
        with transaction.atomic():
            if categoria.productos.exists():
                messages.warning(request, f"No se puede eliminar '{nombre}' porque contiene productos asociados.")
                return False
            categoria.delete()
    except ProtectedError:
        messages.warning(request, f"No se puede eliminar '{nombre}' porque tiene historial asociado.")
        return False
    messages.success(request, f"Categoría '{nombre}' eliminada con éxito.")
    return True


@admin_requerido
def eliminar_categoria_dashboard(request, id_categoria):
    """
    ELIMINACIÓN DE CATEGORÍA DESDE EL DASHBOARD
    """
    if request.method == 'POST':
        categoria = get_object_or_404(Categoria, pk=id_categoria)
        _eliminar_categoria_vacia(request, categoria)
    return redirigir_dashboard(request, 'inventario')


@admin_requerido
def exportar_inventario_csv(request):
    """
    EXPORTACIÓN DE INVENTARIO Y HABLADORES DE PRECIO COMPATIBLE CON EXCEL (UTF-8-SIG)
    Incluye las columnas de la Hoja DATOS, Merma, Hoja3 y Alerta ¿Cambió $ Venta?.
    """
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    fecha_str = timezone.localdate().strftime('%Y-%m-%d')
    response['Content-Disposition'] = f'attachment; filename="inventario_al_paso_{fecha_str}.csv"'
    response.write('\ufeff')  # BOM una sola vez para que Excel detecte UTF-8

    writer = csv.writer(response, delimiter=';')
    writer.writerow(fila_segura([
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
    ]))

    productos = Producto.objects.select_related('categoria', 'proveedor').all().order_by('id_producto')
    for p in productos:
        inversion_prod = float(p.costo_compra * p.stock_actual)
        venta_prod = float(p.precio_efectivo * p.stock_actual)
        writer.writerow(fila_segura([
            p.id_producto,
            p.nombre,
            p.categoria.nombre if p.categoria else 'General',
            p.codigo_mostrar,
            p.etiqueta_tipo_item,
            p.proveedor.razon_social if p.proveedor else 'Sin asignar',
            numero_csv(p.costo_bulto, 2),
            numero_csv(p.medida_bulto, 2),
            numero_csv(p.merma_kg, 2),
            numero_csv(p.unidades_utiles_bulto, 2),
            numero_csv(p.factor_utilidad, 2),
            numero_csv(p.costo_compra, 2),
            numero_csv(p.precio_venta_anterior, 2),
            numero_csv(p.precio_venta_unitario, 2),
            'SI' if p.cambio_precio_venta else 'NO',
            'Sí' if p.oferta_vigente else 'No',
            numero_csv(p.precio_efectivo, 2),
            numero_csv(p.margen_ganancia, 2),
            numero_csv(p.porcentaje_margen, 1) + "%",
            numero_csv(p.stock_actual, 3),
            p.unidad_medida,
            p.estado,
            p.origen,
            numero_csv(inversion_prod, 2),
            numero_csv(venta_prod, 2)
        ]))

    return response
