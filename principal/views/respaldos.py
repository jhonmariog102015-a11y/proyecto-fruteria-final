# ==============================================================================
# principal/views/respaldos.py
# Copias de seguridad cifradas desde la sección del panel (solo administradores):
# descargar una copia, guardarla en el servidor (y su carpeta en la nube),
# y restaurar subiendo el archivo en dos pasos (revisar → confirmar).
# ==============================================================================

import logging
import secrets
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import FileResponse, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from ..permisos import superusuario_requerido
from ..servicios import respaldos

logger = logging.getLogger('principal.respaldos')

SESION_PENDIENTE = 'respaldo_pendiente'
VIGENCIA_PENDIENTE_SEG = 15 * 60
PALABRA_CONFIRMACION = 'RESTAURAR'


def _carpeta_pendientes():
    return respaldos.carpeta_local() / 'pendientes'


def _borrar_pendiente(request):
    pendiente = request.session.pop(SESION_PENDIENTE, None)
    if pendiente:
        (_carpeta_pendientes() / f"{pendiente['token']}{respaldos.EXTENSION}").unlink(missing_ok=True)


def _limpiar_pendientes_vencidos():
    carpeta = _carpeta_pendientes()
    if carpeta.exists():
        limite = time.time() - VIGENCIA_PENDIENTE_SEG
        for archivo in carpeta.glob(f'*{respaldos.EXTENSION}'):
            if archivo.stat().st_mtime < limite:
                archivo.unlink(missing_ok=True)


def _volver():
    return redirect(f"{reverse('dashboard')}#respaldos")


def contexto_respaldos(request):
    """Datos de la sección "Copias de seguridad" del panel (solo se calcula para administradores)."""
    pendiente = request.session.get(SESION_PENDIENTE)
    if pendiente and time.time() - pendiente['creado'] > VIGENCIA_PENDIENTE_SEG:
        _borrar_pendiente(request)
        pendiente = None
    return {
        'copias': respaldos.listar_copias(),
        'carpeta_local': respaldos.carpeta_local(),
        'carpeta_nube': settings.RESPALDO_CARPETA_NUBE,
        'clave_servidor_configurada': bool(settings.RESPALDO_CLAVE),
        'conservar': settings.RESPALDO_CONSERVAR,
        'minimo_clave': respaldos.LONGITUD_MINIMA_CLAVE,
        'pendiente': pendiente,
        'palabra_confirmacion': PALABRA_CONFIRMACION,
    }


@superusuario_requerido
def respaldos_view(request):
    """La sección vive dentro del panel; esta dirección se conserva por si alguien la guardó."""
    return _volver()


@superusuario_requerido
@require_POST
def respaldo_descargar_view(request):
    """Genera una copia cifrada con la clave que escribe el administrador y la descarga."""
    clave = request.POST.get('clave', '')
    if clave != request.POST.get('clave_confirmacion', ''):
        messages.error(request, 'Las dos claves no coinciden.')
        return _volver()
    try:
        contenido = respaldos.crear_respaldo(clave, creado_por=request.user.username)
    except respaldos.ErrorRespaldo as exc:
        messages.error(request, str(exc))
        return _volver()
    logger.info('Copia descargada por %s', request.user.username)
    respuesta = HttpResponse(contenido, content_type='application/octet-stream')
    respuesta['Content-Disposition'] = f'attachment; filename="{respaldos.nombre_archivo()}"'
    respuesta['Cache-Control'] = 'no-store'
    return respuesta


@superusuario_requerido
@require_POST
def respaldo_servidor_view(request):
    """Guarda una copia en la carpeta local y en la de la nube (usa RESPALDO_CLAVE del .env)."""
    if not settings.RESPALDO_CLAVE:
        messages.error(request, 'Falta RESPALDO_CLAVE en el archivo .env para guardar copias en el servidor.')
        return _volver()
    try:
        contenido = respaldos.crear_respaldo(settings.RESPALDO_CLAVE, creado_por=request.user.username)
        rutas = respaldos.guardar_en_carpetas(contenido, respaldos.nombre_archivo())
        for ruta in rutas:
            respaldos.limpiar_antiguas(ruta.parent, settings.RESPALDO_CONSERVAR)
    except (respaldos.ErrorRespaldo, OSError) as exc:
        messages.error(request, f'No se pudo guardar la copia: {exc}')
        return _volver()
    logger.info('Copia guardada en el servidor por %s: %s', request.user.username, ', '.join(map(str, rutas)))
    destinos = ' y en la carpeta de la nube' if len(rutas) > 1 else ''
    messages.success(request, f'Copia guardada en el servidor{destinos}.')
    return _volver()


@superusuario_requerido
def respaldo_archivo_view(request, nombre):
    """Descarga una copia guardada en el servidor (ya va cifrada)."""
    try:
        ruta = respaldos.ruta_copia_segura(nombre)
    except respaldos.ErrorRespaldo as exc:
        messages.error(request, str(exc))
        return _volver()
    return FileResponse(ruta.open('rb'), as_attachment=True, filename=ruta.name)


@superusuario_requerido
@require_POST
def respaldo_revisar_view(request):
    """Paso 1 de restaurar: sube el archivo, lo descifra y muestra qué contiene (sin aplicar nada)."""
    _limpiar_pendientes_vencidos()
    _borrar_pendiente(request)
    archivo = request.FILES.get('archivo')
    if not archivo:
        messages.error(request, 'Seleccione el archivo de la copia (.respaldo).')
        return _volver()
    if archivo.size > respaldos.TAMANO_MAXIMO_ARCHIVO:
        messages.error(request, 'El archivo es demasiado grande para ser una copia de esta tienda.')
        return _volver()
    contenido = archivo.read()
    try:
        resumen = respaldos.resumen(respaldos.leer_respaldo(contenido, request.POST.get('clave', '')))
    except respaldos.ErrorRespaldo as exc:
        messages.error(request, str(exc))
        return _volver()

    # Se guarda el archivo CIFRADO (nunca el contenido descifrado) mientras se confirma.
    token = secrets.token_urlsafe(16)
    _carpeta_pendientes().mkdir(parents=True, exist_ok=True)
    (_carpeta_pendientes() / f'{token}{respaldos.EXTENSION}').write_bytes(contenido)
    request.session[SESION_PENDIENTE] = {
        'token': token,
        'creado': time.time(),
        'nombre_archivo': archivo.name[:120],
        'fecha_copia': resumen['creado'].strftime('%d/%m/%Y %I:%M %p') if resumen['creado'] else 'desconocida',
        'creado_por': resumen['creado_por'],
        'conteos': resumen['conteos'],
    }
    return _volver()


@superusuario_requerido
@require_POST
def respaldo_cancelar_view(request):
    _borrar_pendiente(request)
    messages.info(request, 'Restauración cancelada. No se cambió nada.')
    return _volver()


@superusuario_requerido
@require_POST
def respaldo_restaurar_view(request):
    """Paso 2 de restaurar: confirma con la clave, la contraseña del administrador y la palabra RESTAURAR."""
    pendiente = request.session.get(SESION_PENDIENTE)
    if not pendiente or time.time() - pendiente['creado'] > VIGENCIA_PENDIENTE_SEG:
        _borrar_pendiente(request)
        messages.error(request, 'La revisión venció. Vuelva a subir el archivo.')
        return _volver()
    if request.POST.get('confirmacion', '').strip() != PALABRA_CONFIRMACION:
        messages.error(request, f'Escriba {PALABRA_CONFIRMACION} en mayúsculas para confirmar.')
        return _volver()
    if not request.user.check_password(request.POST.get('contrasena', '')):
        messages.error(request, 'Su contraseña de administrador no es correcta.')
        return _volver()

    ruta = _carpeta_pendientes() / f"{pendiente['token']}{respaldos.EXTENSION}"
    if not ruta.is_file():
        _borrar_pendiente(request)
        messages.error(request, 'El archivo subido ya no está disponible. Vuelva a subirlo.')
        return _volver()
    clave = request.POST.get('clave', '')
    try:
        paquete = respaldos.leer_respaldo(ruta.read_bytes(), clave)
        objetos = respaldos.validar_paquete(paquete)
        # Antes de reemplazar nada se guarda cómo está todo ahora (cifrado con la misma clave).
        previa = respaldos.guardar_en_carpetas(
            respaldos.crear_respaldo(clave, creado_por=f'{request.user.username} (antes de restaurar)'),
            respaldos.nombre_archivo('antes_de_restaurar'),
            carpetas=[respaldos.carpeta_local()],
        )[0]
        respaldos.restaurar_respaldo(paquete, objetos)
    except respaldos.ErrorRespaldo as exc:
        messages.error(request, str(exc))
        return _volver()
    except Exception:
        logger.exception('Falló la restauración solicitada por %s', request.user.username)
        messages.error(request, 'No se pudo restaurar la copia. No se cambió nada.')
        return _volver()

    usuario = request.user.username
    ruta.unlink(missing_ok=True)
    respaldos.limpiar_antiguas(respaldos.carpeta_local(), settings.RESPALDO_CONSERVAR)
    logger.warning('Copia restaurada por %s (archivo %s). Copia previa: %s', usuario, pendiente['nombre_archivo'], previa)
    # Los usuarios y contraseñas vuelven a los de la copia: se cierra la sesión por seguridad.
    logout(request)
    messages.success(
        request,
        f'Copia del {pendiente["fecha_copia"]} restaurada. Inicie sesión de nuevo '
        f'(las contraseñas son las que había en la copia). Los datos anteriores quedaron en {previa.name}.'
    )
    return redirect(f"{reverse('login')}?next={reverse('dashboard')}")
