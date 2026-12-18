"""Configuración (config/settings.py): valores seguros por defecto."""

import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

RAIZ = Path(__file__).resolve().parents[2]

# Carga config/settings.py en un proceso aparte, como si se ejecutara 'runserver', sin leer el
# .env del computador (así la prueba no depende de lo que cada quien tenga configurado).
CARGAR = (
    "import sys, environ\n"
    "environ.Env.read_env = classmethod(lambda cls, *a, **k: None)\n"
    "sys.argv = ['manage.py', 'runserver']\n"
    "try:\n"
    "    import config.settings as s\n"
    "    print('DEBUG=%s' % s.DEBUG)\n"
    "except Exception as exc:\n"
    "    print('ERROR=%s' % type(exc).__name__)\n"
)


def _cargar(**variables):
    entorno = {k: v for k, v in os.environ.items() if k not in ('DJANGO_DEBUG', 'SECRET_KEY')}
    entorno.update(variables)
    resultado = subprocess.run([sys.executable, '-c', CARGAR], cwd=RAIZ, env=entorno, capture_output=True,
                               text=True, timeout=60)
    return resultado.stdout.strip().splitlines()[-1]


class DebugPorDefectoTests(SimpleTestCase):
    def test_sin_variable_es_produccion(self):
        self.assertEqual(_cargar(SECRET_KEY='x' * 60), 'DEBUG=False')

    def test_sin_variable_ni_clave_no_arranca(self):
        self.assertEqual(_cargar(), 'ERROR=ImproperlyConfigured')

    def test_desarrollo_se_pide_explicitamente(self):
        self.assertEqual(_cargar(DJANGO_DEBUG='True'), 'DEBUG=True')
        self.assertEqual(_cargar(DJANGO_DEBUG='False', SECRET_KEY='x' * 60), 'DEBUG=False')
