from django.apps import AppConfig


class PrincipalConfig(AppConfig):
    name = 'principal'

    def ready(self):
        from . import checks  # noqa: F401  (registra los avisos de configuración)
