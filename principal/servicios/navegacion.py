# ==============================================================================
# NAVEGACIÓN DEL PANEL - principal/servicios/navegacion.py
# Redirección de vuelta al dashboard tras una acción POST de los modales.
# ==============================================================================

from django.shortcuts import redirect

# Únicos destinos aceptados en el campo 'next' (lista blanca estricta para evitar
# redirecciones abiertas).
DESTINOS_DASHBOARD_PERMITIDOS = ('/dashboard/',)


def redirigir_dashboard(request, ancla=''):
    """
    Redirige al dashboard desde el que se envió el formulario.
    Respeta POST/GET 'next' solo si coincide exactamente con un destino permitido.
    'ancla' es la sección a abrir (p. ej. 'ventas' → '/dashboard/#ventas').
    """
    destino = (request.POST.get('next') or request.GET.get('next') or '').strip()
    if destino not in DESTINOS_DASHBOARD_PERMITIDOS:
        destino = '/dashboard/'
    if ancla:
        destino = f"{destino}#{ancla.lstrip('#')}"
    return redirect(destino)
