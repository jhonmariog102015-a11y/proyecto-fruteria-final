# ==============================================================================
# PERMISOS Y CONTROL DE ACCESO (RBAC) - principal/permisos.py
# Extraido de views.py para evitar importaciones circulares entre modulos de vistas.
# ==============================================================================

from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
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
