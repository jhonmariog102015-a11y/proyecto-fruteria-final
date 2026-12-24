# ==============================================================================
# principal/views/usuarios.py
# Gestión de usuarios del personal y sus roles (solo administradores).
#
# Superusuarios: el rol «admin» da los permisos de administrador del panel, pero NO
# convierte a nadie en superusuario (el superusuario es el único que entra a /admin/ y
# no tiene ninguna restricción). Por eso:
#   - Desde el panel nunca se crea ni se asciende un superusuario: eso se hace en /admin/
#     (al que solo entra otro superusuario) o con 'manage.py createsuperuser'.
#   - Solo un superusuario puede editar, cambiar la contraseña, desactivar, cambiar el rol,
#     eliminar o generar un enlace de recuperación de otro superusuario.
# ==============================================================================

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.views.decorators.http import require_POST
from ..models import PerfilUsuario
from ..permisos import ROLES_PERSONAL, admin_requerido, es_administrador
from ..servicios.navegacion import redirigir_dashboard

MENSAJE_SOLO_SUPERUSUARIO = 'Solo un superusuario puede modificar la cuenta de otro superusuario.'


def puede_gestionar(actor, objetivo):
    """Un superusuario solo lo gestiona otro superusuario."""
    return actor.is_superuser or not objetivo.is_superuser


def error_datos_usuario(username, email, telefono, first_name, last_name, actual=None):
    """
    Revisa lo escrito en el formulario de usuario. Devuelve el mensaje de error o None.
    Antes se guardaba cualquier cosa (correo «no-es-correo», teléfono de 100 letras, el mismo
    usuario o correo con otras mayúsculas, que confundía el inicio de sesión).
    """
    if len(username) > 150 or len(first_name) > 150 or len(last_name) > 150:
        return 'El usuario, el nombre y el apellido pueden tener máximo 150 caracteres.'
    # Un nombre de usuario viejo que ya existía (p. ej. con espacio) se puede conservar al editar.
    if actual is None or username != actual.username:
        try:
            UnicodeUsernameValidator()(username)
        except ValidationError:
            return 'El nombre de usuario solo puede tener letras, números y los signos @ . + - _ (sin espacios).'
    # Igual con el correo: cuentas viejas comparten correo o lo tienen mal escrito; si no se
    # cambia, se pueden editar (teléfono, rol, estado) sin obligar a corregirlo.
    correo_cambia = actual is None or email.lower() != (actual.email or '').lower()
    if correo_cambia:
        try:
            validate_email(email)
        except ValidationError:
            return f"El correo '{email}' no es válido."
        if len(email) > 254:
            return 'El correo es demasiado largo.'
    if len(telefono) > 20:
        return 'El teléfono puede tener máximo 20 caracteres.'
    otros = User.objects.exclude(pk=actual.pk) if actual is not None else User.objects.all()
    # casefold en Python: en SQLite «iexact» no iguala mayúsculas con tilde o ñ (Ñoño / ÑOÑO).
    if actual is None or username.casefold() != actual.username.casefold():
        clave = username.casefold()
        if any(u.casefold() == clave for u in otros.values_list('username', flat=True)):
            return f"El nombre de usuario '{username}' ya está registrado."
    if correo_cambia:
        clave = email.casefold()
        if any((e or '').casefold() == clave for e in otros.values_list('email', flat=True)):
            return f"El correo electrónico '{email}' ya está registrado en otra cuenta."
    return None


@login_required
def crear_usuario_dashboard(request):
    """
    CRUD REGISTROS Y ROLES: CREACIÓN DE USUARIO DESDE EL DASHBOARD (FBV)
    """
    if not es_administrador(request.user):
        messages.error(request, 'Acceso denegado: Únicamente los administradores tienen permiso para registrar nuevos usuarios.')
        return redirigir_dashboard(request, 'usuarios')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        telefono = request.POST.get('telefono', '').strip()
        rol = request.POST.get('rol', 'cajero').strip().lower()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not username or not email or not password:
            messages.error(request, 'El nombre de usuario, correo electrónico y contraseña son obligatorios.')
            return redirigir_dashboard(request, 'usuarios')

        if password != confirm_password:
            messages.error(request, 'Las contraseñas ingresadas no coinciden.')
            return redirigir_dashboard(request, 'usuarios')

        error = error_datos_usuario(username, email, telefono, first_name, last_name)
        if error:
            messages.error(request, error)
            return redirigir_dashboard(request, 'usuarios')

        if rol not in ROLES_PERSONAL:
            rol = 'cajero'

        try:
            validate_password(password, user=User(username=username, email=email, first_name=first_name, last_name=last_name))
        except ValidationError as e:
            messages.error(request, ' '.join(e.messages))
            return redirigir_dashboard(request, 'usuarios')

        with transaction.atomic():
            nuevo_usuario = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                is_staff=True,
                is_superuser=False,  # ver la nota al inicio del archivo
            )
            perfil, _ = PerfilUsuario.objects.update_or_create(
                usuario=nuevo_usuario,
                defaults={
                    'telefono': telefono,
                    'rol': rol,
                    'estado': 'activo'
                }
            )

        rol_nombre = perfil.nombre_rol
        messages.success(request, f"¡Usuario '{username}' registrado exitosamente con rol de {rol_nombre}!")

    return redirigir_dashboard(request, 'usuarios')


@login_required
def editar_usuario_dashboard(request, user_id):
    """
    CRUD REGISTROS Y ROLES: EDICIÓN DE USUARIO Y ROL (FBV CON get_object_or_404)
    """
    if not es_administrador(request.user):
        messages.error(request, 'Acceso denegado: Únicamente los administradores tienen permiso para modificar usuarios y roles.')
        return redirigir_dashboard(request, 'usuarios')

    target_user = get_object_or_404(User, pk=user_id)
    if not puede_gestionar(request.user, target_user):
        messages.error(request, MENSAJE_SOLO_SUPERUSUARIO)
        return redirigir_dashboard(request, 'usuarios')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        telefono = request.POST.get('telefono', '').strip()
        rol = request.POST.get('rol', '').strip().lower()
        estado = request.POST.get('estado', 'activo').strip().lower()
        nueva_password = request.POST.get('nueva_password', '').strip()

        if not username or not email:
            messages.error(request, 'El nombre de usuario y correo electrónico no pueden estar vacíos.')
            return redirigir_dashboard(request, 'usuarios')

        error = error_datos_usuario(username, email, telefono, first_name, last_name, actual=target_user)
        if error:
            messages.error(request, error)
            return redirigir_dashboard(request, 'usuarios')

        if rol not in ROLES_PERSONAL:
            rol = getattr(getattr(target_user, 'perfil', None), 'rol', 'cajero')

        if estado not in ['activo', 'inactivo']:
            estado = 'activo'

        if request.user.pk == target_user.pk:
            if estado == 'inactivo':
                messages.error(request, 'No puedes desactivar tu propia cuenta mientras estás en sesión activa.')
                return redirigir_dashboard(request, 'usuarios')
            if rol != 'admin' and target_user.is_superuser:
                messages.warning(request, 'No puedes degradar tu propio rol de Super Admin en sesión.')
                rol = 'admin'

        target_user.username = username
        target_user.first_name = first_name
        target_user.last_name = last_name
        target_user.email = email

        # Solo los roles internos tienen acceso al panel: un 'cliente' editado no gana is_staff.
        # El panel nunca da el superusuario; quitarlo sí (solo llega aquí un superusuario, porque
        # puede_gestionar lo exige) cuando a un superusuario se le baja el rol.
        if target_user.is_superuser and rol != 'admin':
            target_user.is_superuser = False
        target_user.is_staff = rol in ROLES_PERSONAL

        target_user.is_active = (estado != 'inactivo')

        if nueva_password:
            try:
                validate_password(nueva_password, user=target_user)
            except ValidationError as e:
                messages.error(request, ' '.join(e.messages))
                return redirigir_dashboard(request, 'usuarios')
            target_user.set_password(nueva_password)

        with transaction.atomic():
            target_user.save()
            perfil, _ = PerfilUsuario.objects.get_or_create(usuario=target_user)
            perfil.rol = rol
            perfil.estado = estado
            perfil.telefono = telefono
            perfil.save()

        messages.success(request, f"¡Usuario '{target_user.username}' y rol '{perfil.nombre_rol}' actualizados exitosamente!")

    return redirigir_dashboard(request, 'usuarios')


@login_required
def eliminar_usuario_dashboard(request, user_id):
    """
    CRUD REGISTROS Y ROLES: ELIMINACIÓN DEFINITIVA CON CONFIRMACIÓN POST
    """
    if not es_administrador(request.user):
        messages.error(request, 'Acceso denegado: Únicamente los administradores tienen permiso para eliminar usuarios del sistema.')
        return redirigir_dashboard(request, 'usuarios')

    if request.method == 'POST':
        target_user = get_object_or_404(User, pk=user_id)

        if request.user.pk == target_user.pk:
            messages.error(request, 'Acción no permitida: no puedes eliminar tu propia cuenta de administrador en sesión.')
            return redirigir_dashboard(request, 'usuarios')
        if not puede_gestionar(request.user, target_user):
            messages.error(request, MENSAJE_SOLO_SUPERUSUARIO)
            return redirigir_dashboard(request, 'usuarios')

        nombre_eliminado = target_user.username
        if target_user.ventas.exists() or target_user.mermas_registradas.exists():
            # Borrar al usuario eliminaría su historial de ventas (o dejaría sus mermas sin saber
            # quién las registró): se desactiva en su lugar y se puede reactivar desde «Inactivos».
            target_user.is_active = False
            target_user.save(update_fields=['is_active'])
            PerfilUsuario.objects.filter(usuario=target_user).update(estado='inactivo')
            messages.warning(
                request,
                f"'{nombre_eliminado}' tiene ventas o mermas registradas: se desactivó la cuenta para conservar "
                "el historial. Puede reactivarla en Usuarios › Inactivos."
            )
        else:
            target_user.delete()
            messages.success(request, f"El usuario '{nombre_eliminado}' y su rol han sido eliminados correctamente.")
    else:
        messages.warning(request, 'La eliminación de usuarios requiere confirmación mediante petición POST.')

    return redirigir_dashboard(request, 'usuarios')


@admin_requerido
@require_POST
def enlace_recuperacion_usuario(request, user_id):
    """
    RECUPERACIÓN DE CONTRASEÑA SIN INTERNET
    El administrador genera un enlace de un solo uso para que la persona escriba su nueva
    contraseña (el administrador nunca la conoce). Usa el mismo token de Django que el enlace
    del correo: vence en PASSWORD_RESET_TIMEOUT (1 hora) y deja de servir al cambiar la contraseña.
    """
    usuario = get_object_or_404(User, pk=user_id, is_active=True)
    if getattr(getattr(usuario, 'perfil', None), 'estado', 'activo') == 'inactivo':
        messages.error(request, 'La cuenta está inactiva: reactívela antes de generar el enlace.')
        return redirigir_dashboard(request, 'usuarios')
    if not puede_gestionar(request.user, usuario):
        messages.error(request, MENSAJE_SOLO_SUPERUSUARIO)
        return redirigir_dashboard(request, 'usuarios')
    enlace = request.build_absolute_uri(reverse('password_reset_confirm', kwargs={
        'uidb64': urlsafe_base64_encode(force_bytes(usuario.pk)),
        'token': default_token_generator.make_token(usuario),
    }))
    # Se muestra una sola vez en la sección Usuarios del panel (el panel lo retira de la sesión).
    request.session['enlace_recuperacion'] = {
        'usuario': usuario.get_full_name() or usuario.username,
        'username': usuario.username,
        'enlace': enlace,
        'minutos_vigencia': settings.PASSWORD_RESET_TIMEOUT // 60,
    }
    return redirigir_dashboard(request, 'usuarios')
