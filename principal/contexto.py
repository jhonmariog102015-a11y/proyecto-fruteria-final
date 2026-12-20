# ==============================================================================
# principal/contexto.py
# Datos de la tienda disponibles en todas las plantillas (procesador de contexto).
# ==============================================================================

from django.conf import settings


def tienda(request):
    """
    WhatsApp y teléfono de la tienda (TIENDA_WHATSAPP y TIENDA_TELEFONO del .env).
    Si no están configurados, las plantillas no muestran ni el botón ni el número.
    """
    telefono = getattr(settings, 'TIENDA_TELEFONO', '')
    return {
        'tienda_whatsapp': getattr(settings, 'TIENDA_WHATSAPP', ''),
        'tienda_telefono': telefono,
        'tienda_telefono_enlace': ''.join(c for c in telefono if c.isdigit()),
    }
