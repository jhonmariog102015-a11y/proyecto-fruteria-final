# ==============================================================================
# FILTROS DE ROLES - principal/templatetags/roles.py
# Permite a las plantillas públicas distinguir al personal (admin, bodeguero, cajero)
# de un cliente registrado: {% load roles %} ... {% if user|es_personal %}
# ==============================================================================

from django import template

from ..permisos import es_administrador, es_personal_operativo

register = template.Library()


@register.filter
def es_personal(user):
    """True si el usuario puede entrar al panel de control."""
    return es_personal_operativo(user)


@register.filter
def es_admin(user):
    """True si el usuario es administrador (crea, edita y borra productos y categorías)."""
    return es_administrador(user)
