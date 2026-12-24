# ==============================================================================
# PERMISOS Y CONTROL DE ACCESO (RBAC) - principal/permisos.py
# Extraido de views.py para evitar importaciones circulares entre modulos de vistas.
# ==============================================================================

from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect

# Roles internos que pueden entrar al panel administrativo.
ROLES_PERSONAL = ('admin', 'bodeguero', 'cajero')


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
    return perfil is not None and perfil.rol == 'admin'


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
    return perfil is not None and perfil.rol in ROLES_PERSONAL


def es_bodega(user):
    """Administrador o bodeguero: puede mover la bodega (entradas, mermas, conteos, lotes, pedidos)."""
    if es_administrador(user):
        return True
    perfil = getattr(user, 'perfil', None) if user and user.is_authenticated else None
    return perfil is not None and perfil.rol == 'bodeguero'


def nivel_finanzas(user):
    """
    Qué cifras de dinero ve cada rol:
      'admin'  todo (ganancias, márgenes, costos, inversión);
      'bodega' los costos de compra (compra la mercancía), sin ganancias ni márgenes;
      'caja'   solo precios de venta y lo vendido: ni costos ni ganancias.
    """
    if es_administrador(user):
        return 'admin'
    return 'bodega' if es_bodega(user) else 'caja'


def descuento_maximo(user, subtotal):
    """
    Descuento máximo que puede dar este usuario sobre `subtotal`. El administrador, todo; el
    resto del personal, hasta DESCUENTO_MAXIMO_PERSONAL_PCT % (10 % por defecto).
    """
    from decimal import ROUND_DOWN, Decimal
    if es_administrador(user):
        return subtotal
    # A pesos enteros y hacia abajo: el tope que se muestra («máximo $1.807») es el que se acepta.
    return (subtotal * porcentaje_descuento_personal() / Decimal('100')).quantize(Decimal('1'), rounding=ROUND_DOWN)


def porcentaje_descuento_personal():
    from decimal import Decimal
    return Decimal(str(getattr(settings, 'DESCUENTO_MAXIMO_PERSONAL_PCT', 10)))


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


def admin_requerido(view_func):
    """
    Decorador para acciones destructivas (eliminar productos, categorías, proveedores,
    ventas o reiniciar la planilla de mercado): exige personal operativo con rol admin.
    Bodegueros y cajeros reciben un aviso y vuelven al dashboard sin cambios.
    """
    @wraps(view_func)
    @personal_requerido
    def _wrapped_view(request, *args, **kwargs):
        if not es_administrador(request.user):
            messages.error(request, "Solo un administrador puede realizar esta acción.")
            from .servicios.navegacion import redirigir_dashboard
            return redirigir_dashboard(request)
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


class AdminRequeridoMixin(PersonalRequeridoMixin):
    """Como admin_requerido, para CBV: el personal que no es administrador vuelve al panel con un aviso."""

    def test_func(self):
        return es_administrador(self.request.user)

    def handle_no_permission(self):
        if self.request.user.is_authenticated and es_personal_operativo(self.request.user):
            messages.error(self.request, "Solo un administrador puede realizar esta acción.")
            from .servicios.navegacion import redirigir_dashboard
            return redirigir_dashboard(self.request)
        return super().handle_no_permission()


def bodega_requerido(view_func):
    """Acciones de bodega y pedidos a proveedor: administrador o bodeguero."""
    @wraps(view_func)
    @personal_requerido
    def _wrapped_view(request, *args, **kwargs):
        if not es_bodega(request.user):
            mensaje = "Solo un administrador o el bodeguero pueden hacer cambios en la bodega."
            # Las acciones de Bodega responden JSON (bodega.js); los formularios vuelven al panel.
            if request.content_type == 'application/json' or 'application/json' in request.headers.get('Accept', ''):
                return JsonResponse({'ok': False, 'error': mensaje}, status=403)
            messages.error(request, mensaje)
            from .servicios.navegacion import redirigir_dashboard
            return redirigir_dashboard(request)
        return view_func(request, *args, **kwargs)
    return _wrapped_view


def superusuario_requerido(view_func):
    """
    Copias de seguridad: solo superusuarios. Restaurar reemplaza todos los usuarios (con sus
    contraseñas cifradas y si son superusuarios), así que un administrador podría ascenderse con una
    copia editada; y la copia descargada lleva las contraseñas cifradas de todos.
    """
    @wraps(view_func)
    @personal_requerido
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_superuser:
            messages.error(request, "Solo un superusuario puede manejar las copias de seguridad.")
            from .servicios.navegacion import redirigir_dashboard
            return redirigir_dashboard(request)
        return view_func(request, *args, **kwargs)
    return _wrapped_view
