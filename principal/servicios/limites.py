# ==============================================================================
# principal/servicios/limites.py
# Límite de intentos por IP (y por usuario en el login) para frenar ataques de fuerza
# bruta a las contraseñas y el envío masivo de pedidos falsos desde la tienda.
# Usa la caché de Django (en memoria del proceso: sirve con waitress, que usa un solo
# proceso). Se desactiva en las pruebas con LIMITES_INTENTOS_ACTIVOS=False.
# ==============================================================================

from django.conf import settings
from django.core.cache import cache

# (máximo de intentos, ventana en segundos)
LOGIN_POR_USUARIO = (5, 15 * 60)       # 5 contraseñas erradas para un mismo usuario desde una IP
LOGIN_POR_IP = (20, 15 * 60)           # 20 contraseñas erradas desde una misma IP
PEDIDO_PETICIONES_POR_IP = (120, 10 * 60)  # la canasta sincroniza en cada cambio
PEDIDO_NUEVOS_POR_IP = (30, 60 * 60)   # pedidos nuevos (no actualizaciones) por hora
RECUPERAR_POR_CORREO = (3, 60 * 60)    # correos de recuperación de contraseña a una misma dirección
RECUPERAR_POR_IP = (10, 60 * 60)       # solicitudes de recuperación desde una misma IP


def activos():
    return getattr(settings, 'LIMITES_INTENTOS_ACTIVOS', True)


def ip_cliente(request):
    """
    IP del visitante. Solo se usa X-Forwarded-For si el sitio está detrás de un proxy, y en ese
    caso se toma el valor que agregó el último proxy de confianza (PROXIES_CONFIABLES, contando
    desde la derecha): los de la izquierda los puede escribir el propio visitante para saltarse
    los límites.
    """
    if getattr(settings, 'SECURE_PROXY_SSL_HEADER', None):
        partes = [p.strip() for p in request.META.get('HTTP_X_FORWARDED_FOR', '').split(',') if p.strip()]
        confiables = max(1, int(getattr(settings, 'PROXIES_CONFIABLES', 1)))
        if len(partes) >= confiables:
            return partes[-confiables][:45]
    return (request.META.get('REMOTE_ADDR') or 'desconocida')[:45]


def _clave(nombre, *partes):
    return 'limite:' + nombre + ':' + ':'.join(str(p).lower()[:150] for p in partes)


def excedido(nombre, limite, *partes):
    """True si ya se alcanzó el máximo de intentos de esa clave en la ventana actual."""
    if not activos():
        return False
    maximo, _ventana = limite
    return (cache.get(_clave(nombre, *partes)) or 0) >= maximo


def registrar(nombre, limite, *partes):
    """Suma un intento. La ventana empieza con el primer intento."""
    if not activos():
        return
    _maximo, ventana = limite
    clave = _clave(nombre, *partes)
    if not cache.add(clave, 1, ventana):
        try:
            cache.incr(clave)
        except ValueError:  # expiró justo entre add e incr
            cache.add(clave, 1, ventana)


def limpiar(nombre, *partes):
    cache.delete(_clave(nombre, *partes))
