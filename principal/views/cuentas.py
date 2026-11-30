# ==============================================================================
# principal/views/cuentas.py
# Inicio y cierre de sesión del personal. La tienda no tiene registro de clientes:
# los pedidos se hacen por WhatsApp sin crear cuenta.
# ==============================================================================

from django.contrib.auth import logout, views as auth_views
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST
from ..forms import FormularioAccesoPersonal


class CustomLoginView(auth_views.LoginView):
    """
    INICIO DE SESIÓN DEL PERSONAL: solo cuentas de administración, bodega o caja
    (FormularioAccesoPersonal rechaza cualquier otra). Sin 'next' se entra al panel.
    """
    template_name = 'principal/cuentas/login.html'
    authentication_form = FormularioAccesoPersonal

    def get_default_redirect_url(self):
        return str(reverse_lazy('dashboard'))


@require_POST
def logout_view(request):
    logout(request)
    return redirect('index')
