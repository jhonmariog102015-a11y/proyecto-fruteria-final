# ==============================================================================
# principal/tema.py
# Interruptor del DISEÑO DE PRUEBA (rediseño completo pendiente de aprobación).
#
#   ?tema=prueba   → muestra el rediseño (se recuerda con la cookie 'tema_prueba')
#   ?tema=oficial  → vuelve al diseño oficial
#
# Solo funciona con TEMA_PRUEBA_DISPONIBLE=True (por defecto igual a DEBUG): en producción
# el rediseño no existe para nadie. Las plantillas del rediseño viven en
# principal/templates_prueba/ con las mismas rutas que las oficiales; si una no existe
# ahí, se usa la oficial. Para adoptarlo: copiar esas plantillas y static/prueba/ sobre
# las oficiales. Para descartarlo: borrar templates_prueba/, static/prueba/ y este archivo.
# ==============================================================================

from contextvars import ContextVar
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.http import Http404
from django.template.loaders.filesystem import Loader as CargadorArchivos

COOKIE_TEMA = 'tema_prueba'
CARPETA_PLANTILLAS = Path(__file__).resolve().parent / 'templates_prueba'

_tema_prueba = ContextVar('tema_prueba', default=False)


def tema_prueba_activo():
    return _tema_prueba.get()


def _disponible():
    return bool(getattr(settings, 'TEMA_PRUEBA_DISPONIBLE', False))


class TemaPruebaMiddleware:
    """Activa el rediseño durante la petición si la cookie (o ?tema=prueba) lo pide."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not _disponible():
            request.tema_prueba = False
            return self.get_response(request)

        pedido = request.GET.get('tema')
        activo = request.COOKIES.get(COOKIE_TEMA) == '1'
        if pedido == 'prueba':
            activo = True
        elif pedido == 'oficial':
            activo = False

        request.tema_prueba = activo
        token = _tema_prueba.set(activo)
        try:
            respuesta = self.get_response(request)
        finally:
            _tema_prueba.reset(token)

        if pedido == 'prueba':
            respuesta.set_cookie(COOKIE_TEMA, '1', max_age=30 * 24 * 3600, samesite='Lax', httponly=True)
        elif pedido == 'oficial':
            respuesta.delete_cookie(COOKIE_TEMA, samesite='Lax')
        return respuesta


class CargadorTema(CargadorArchivos):
    """Busca primero en templates_prueba/, pero solo mientras el rediseño está activo.

    No va dentro del cargador con caché: así una plantilla de prueba nunca se sirve a
    quien está viendo el diseño oficial (ni al revés).
    """

    def get_dirs(self):
        return [CARPETA_PLANTILLAS] if tema_prueba_activo() else []


def solo_tema_prueba(vista):
    """Las funciones nuevas del rediseño no existen (404) mientras se usa el diseño oficial."""

    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not tema_prueba_activo():
            raise Http404('Disponible solo en el diseño de prueba.')
        return vista(request, *args, **kwargs)

    return envoltura


def contexto_tema(request):
    """Procesador de contexto: las plantillas saben si el rediseño está activo."""
    return {'tema_prueba': tema_prueba_activo()}
