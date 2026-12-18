# ==============================================================================
# principal/views/cuentas.py
# Inicio y cierre de sesión del personal. La tienda no tiene registro de clientes:
# los pedidos se hacen por WhatsApp sin crear cuenta.
# ==============================================================================

from django.contrib import admin
from django.contrib.auth import logout, views as auth_views
from django.core.exceptions import NON_FIELD_ERRORS
from django.forms.utils import ErrorDict
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.html import escape
from django.views.decorators.http import require_POST
from ..forms import FormularioAccesoPersonal
from ..servicios import limites

MENSAJE_BLOQUEO = (
    'Demasiados intentos fallidos. Por seguridad espere 15 minutos antes de volver a intentar '
    'o pida a un administrador un enlace para cambiar la contraseña.'
)


class CustomLoginView(auth_views.LoginView):
    """
    INICIO DE SESIÓN DEL PERSONAL: solo cuentas de administración, bodega o caja
    (FormularioAccesoPersonal rechaza cualquier otra). Sin 'next' se entra al panel.
    """
    template_name = 'principal/cuentas/login.html'
    authentication_form = FormularioAccesoPersonal

    def get_default_redirect_url(self):
        return str(reverse_lazy('dashboard'))

    def _claves(self):
        ip = limites.ip_cliente(self.request)
        usuario = (self.request.POST.get('username') or '').strip()
        return ip, usuario

    def post(self, request, *args, **kwargs):
        ip, usuario = self._claves()
        if (limites.excedido('login_ip', limites.LOGIN_POR_IP, ip)
                or limites.excedido('login_usuario', limites.LOGIN_POR_USUARIO, ip, usuario)):
            # Formulario sin datos: no se verifica la contraseña mientras dura el bloqueo.
            form = self.get_form_class()(request, initial={'username': usuario})
            form._errors = ErrorDict({NON_FIELD_ERRORS: form.error_class([MENSAJE_BLOQUEO])})
            respuesta = self.render_to_response(self.get_context_data(form=form))
            respuesta.status_code = 429
            return respuesta
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        ip, usuario = self._claves()
        limites.registrar('login_ip', limites.LOGIN_POR_IP, ip)
        limites.registrar('login_usuario', limites.LOGIN_POR_USUARIO, ip, usuario)
        return super().form_invalid(form)

    def form_valid(self, form):
        ip, usuario = self._claves()
        limites.limpiar('login_usuario', ip, usuario)
        return super().form_valid(form)


MENSAJE_RECUPERAR_BLOQUEO = (
    'Ya se pidieron varios enlaces de recuperación. Revise su correo (también la carpeta de spam) '
    'o espere una hora antes de pedir otro.'
)


class RecuperarClaveView(auth_views.PasswordResetView):
    """
    Recuperación de contraseña por correo con límite de envíos por IP y por dirección: evita
    usar el formulario para llenar de correos la bandeja de alguien (o la cuota de Gmail).
    Se cuenta cada solicitud, exista o no la cuenta, para no revelar qué correos están registrados.
    """

    def post(self, request, *args, **kwargs):
        ip = limites.ip_cliente(request)
        correo = (request.POST.get('email') or '').strip().lower()
        if (limites.excedido('recuperar_ip', limites.RECUPERAR_POR_IP, ip)
                or (correo and limites.excedido('recuperar_correo', limites.RECUPERAR_POR_CORREO, correo))):
            form = self.get_form()
            form.add_error('email', MENSAJE_RECUPERAR_BLOQUEO)
            respuesta = self.render_to_response(self.get_context_data(form=form))
            respuesta.status_code = 429
            return respuesta
        limites.registrar('recuperar_ip', limites.RECUPERAR_POR_IP, ip)
        if correo:
            limites.registrar('recuperar_correo', limites.RECUPERAR_POR_CORREO, correo)
        return super().post(request, *args, **kwargs)


def admin_login_limitado(request, extra_context=None):
    """
    /admin/login/ con el mismo límite de intentos que el login del panel (cuentan juntos:
    probar contraseñas en uno también bloquea el otro).
    """
    if request.method != 'POST':
        return admin.site.login(request, extra_context)
    ip = limites.ip_cliente(request)
    usuario = (request.POST.get('username') or '').strip()
    if (limites.excedido('login_ip', limites.LOGIN_POR_IP, ip)
            or limites.excedido('login_usuario', limites.LOGIN_POR_USUARIO, ip, usuario)):
        return HttpResponse(
            f'<!doctype html><html lang="es"><meta charset="utf-8"><title>Demasiados intentos</title>'
            f'<p>{escape(MENSAJE_BLOQUEO)}</p></html>', status=429)
    respuesta = admin.site.login(request, extra_context)
    if respuesta.status_code == 200:
        # El formulario volvió a mostrarse: la contraseña o el usuario no sirvieron.
        limites.registrar('login_ip', limites.LOGIN_POR_IP, ip)
        limites.registrar('login_usuario', limites.LOGIN_POR_USUARIO, ip, usuario)
    elif respuesta.status_code in (301, 302):
        limites.limpiar('login_usuario', ip, usuario)
    return respuesta


@require_POST
def logout_view(request):
    logout(request)
    return redirect('index')
