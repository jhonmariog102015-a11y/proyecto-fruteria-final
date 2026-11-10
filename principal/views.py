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
from django.db import transaction
from django.db.models.deletion import ProtectedError
from .models import (
    Producto, Categoria, Proveedor, PedidoProveedor,
    HistorialMercadoProveedor, PerfilUsuario, Venta, DetalleVenta, Cliente,
    limpiar_telefono_whatsapp,
)
from .forms import ProductoForm, CategoriaForm, ProveedorForm
from .permisos import (  # noqa: F401  (reexport para compatibilidad con config/urls.py y pruebas)
    es_administrador, es_personal_operativo, personal_requerido, PersonalRequeridoMixin,
)
from .servicios.metricas import (  # noqa: F401
    _calcular_metricas_reales, _sincronizar_datos_excel_iniciales, invalidar_cache_metricas,
)
from .views_pedidos import (  # noqa: F401
    guardar_pedido_proveedor_dashboard, confirmar_recepcion_pedido_dashboard,
    macro_limpiar_pedidos_dashboard, orden_pedido_proveedor_view,
    crear_proveedor_dashboard, editar_proveedor_dashboard, eliminar_proveedor_dashboard,
)
from .views_ventas import (  # noqa: F401
    _extraer_datos_venta, crear_venta_dashboard, editar_venta_dashboard,
    eliminar_venta_dashboard, exportar_ventas_csv, recibo_venta_view,
    registrar_pedido_whatsapp, catalogo_tiempo_real_api, estado_tiempo_real_api,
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




@personal_requerido
def dashboard_view(request):
    """
    PANEL ADMINISTRATIVO PRIVADO ('/dashboard/')
    --------------------------------------------
    Gestión integral del negocio con métricas reales de inventario, liquidación
    de proveedores con merma (Hojas 1..8 de precios_(2).xlsm) y ganancias por periodo.
    No ejecuta siembra destructiva ni inventa datos durante peticiones GET.
    """
    User = get_user_model()
    metricas = _calcular_metricas_reales()
    total_usuarios = User.objects.count()

    proveedores = list(Proveedor.objects.all().order_by('razon_social'))
    total_proveedores = len(proveedores)
    total_prov_activos = sum(1 for pr in proveedores if pr.estado == 'Activo')
    total_prov_inactivos = total_proveedores - total_prov_activos
    total_prov_con_telefono = sum(1 for pr in proveedores if limpiar_telefono_whatsapp(pr.telefono))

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
    ELIMINACIÓN DE PRODUCTO DESDE EL DASHBOARD (PROTEGIDA CONTRA PÉRDIDA DE HISTORIAL)
    """
    if request.method == 'POST':
        producto = get_object_or_404(Producto, pk=id_producto)
        nombre = producto.nombre
        try:
            with transaction.atomic():
                producto.delete()
            messages.success(request, f"El producto '{nombre}' fue eliminado del catálogo.")
        except ProtectedError:
            messages.warning(
                request,
                f"No se puede eliminar '{nombre}' porque tiene pedidos a proveedor o ventas registradas. "
                "Puedes marcar su estado como 'Agotado' para conservar el historial contable."
            )
    return redirect('dashboard')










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
        try:
            with transaction.atomic():
                producto.delete()
            messages.success(request, "El producto se elimino correctamente.")
        except ProtectedError:
            messages.warning(
                request,
                "No se puede eliminar el producto porque tiene pedidos o detalles de venta asociados.",
            )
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
