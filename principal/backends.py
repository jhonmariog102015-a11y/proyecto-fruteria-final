# ==============================================================================
# BACKEND DE AUTENTICACIÓN FLEXIBLE (principal/backends.py)
# Permite iniciar sesión indistintamente con nombre de usuario o correo electrónico.
# ==============================================================================

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model
from django.db.models import Q


class EmailOrUsernameModelBackend(ModelBackend):
    """
    Backend de autenticación que permite a los usuarios acceder al sistema
    ingresando indistintamente su nombre de usuario o su correo electrónico.
    La contraseña se verifica únicamente contra el hash almacenado.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        UserModel = get_user_model()
        if username is None:
            username = kwargs.get(UserModel.USERNAME_FIELD)
        if not username or not password:
            return None

        identificador = str(username).strip()
        user = (
            UserModel.objects.filter(
                Q(username__iexact=identificador) | Q(email__iexact=identificador)
            )
            .order_by('id')
            .first()
        )

        if user is None:
            # Ejecuta el hasher igualmente para no revelar por tiempo de respuesta
            # si el usuario existe o no (mismo criterio que ModelBackend).
            UserModel().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
