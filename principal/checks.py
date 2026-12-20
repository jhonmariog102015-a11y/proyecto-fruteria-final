# ==============================================================================
# principal/checks.py
# Avisos de configuración propios de la tienda ('manage.py check --deploy').
# ==============================================================================

from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.compatibility, deploy=True)
def revisar_contacto_tienda(app_configs, **kwargs):
    if getattr(settings, 'TIENDA_WHATSAPP', ''):
        return []
    return [Warning(
        'TIENDA_WHATSAPP no está configurado: la tienda no muestra el botón de WhatsApp y los '
        'clientes no pueden enviar sus pedidos.',
        hint='Agregue en el .env el número con código de país, solo dígitos (p. ej. TIENDA_WHATSAPP=57300...).',
        id='principal.W001',
    )]
