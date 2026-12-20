"""Configuración (config/settings.py): valores seguros por defecto."""

import os
import subprocess
import sys
import tempfile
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
    "    print('BD=%s' % s.DATABASES['default']['NAME'])\n"
    "    print('DEBUG=%s' % s.DEBUG)\n"
    "except Exception as exc:\n"
    "    print('ERROR=%s' % type(exc).__name__)\n"
)


def _cargar(linea=-1, **variables):
    entorno = {k: v for k, v in os.environ.items() if k not in ('DJANGO_DEBUG', 'SECRET_KEY', 'DJANGO_DB_NAME')}
    entorno.update(variables)
    resultado = subprocess.run([sys.executable, '-c', CARGAR], cwd=RAIZ, env=entorno, capture_output=True,
                               text=True, timeout=60)
    return resultado.stdout.strip().splitlines()[linea]


class DebugPorDefectoTests(SimpleTestCase):
    def test_sin_variable_es_produccion(self):
        self.assertEqual(_cargar(SECRET_KEY='x' * 60), 'DEBUG=False')

    def test_sin_variable_ni_clave_no_arranca(self):
        self.assertEqual(_cargar(), 'ERROR=ImproperlyConfigured')

    def test_sin_env_el_mensaje_explica_como_crearlo(self):
        """Hallazgo 11: sin .env el error dice qué hacer (no se vuelve a DEBUG=True por defecto)."""
        guion = CARGAR.replace("print('ERROR=%s' % type(exc).__name__)", "print('ERROR=%s' % exc)")
        guion = guion.replace("import sys, environ\n", "import sys, environ, os.path\n"
                              "_existe = os.path.exists\n"
                              "os.path.exists = lambda p: False if str(p).endswith('.env') else _existe(p)\n")
        entorno = {k: v for k, v in os.environ.items() if k not in ('DJANGO_DEBUG', 'SECRET_KEY', 'DJANGO_DB_NAME')}
        entorno['PYTHONIOENCODING'] = 'utf-8'
        salida = subprocess.run([sys.executable, '-c', guion], cwd=RAIZ, env=entorno, capture_output=True,
                                text=True, encoding='utf-8', timeout=60).stdout
        self.assertIn('No se encontró el archivo .env', salida)
        self.assertIn('copy .env.example .env', salida)

    def test_desarrollo_se_pide_explicitamente(self):
        self.assertEqual(_cargar(DJANGO_DEBUG='True'), 'DEBUG=True')
        self.assertEqual(_cargar(DJANGO_DEBUG='False', SECRET_KEY='x' * 60), 'DEBUG=False')


class BaseDeDatosTests(SimpleTestCase):
    def test_nombre_definitivo_por_defecto_y_configurable(self):
        self.assertEqual(_cargar(0, DJANGO_DEBUG='True'), f"BD={RAIZ / 'fruteria.sqlite3'}")
        self.assertEqual(_cargar(0, DJANGO_DEBUG='True', DJANGO_DB_NAME='db_prueba.sqlite3'),
                         f"BD={RAIZ / 'db_prueba.sqlite3'}")
        absoluta = Path(tempfile.gettempdir()) / 'otra.sqlite3'
        self.assertEqual(_cargar(0, DJANGO_DEBUG='True', DJANGO_DB_NAME=str(absoluta)), f'BD={absoluta}')

    def test_wal_e_immediate_en_un_archivo_real(self):
        from django.conf import settings
        from django.db.backends.sqlite3.base import DatabaseWrapper
        with tempfile.TemporaryDirectory() as carpeta:
            ajustes = {**settings.DATABASES['default'], 'NAME': str(Path(carpeta) / 'prueba.sqlite3')}
            conexion = DatabaseWrapper(ajustes, alias='prueba_wal')
            try:
                with conexion.cursor() as cursor:
                    cursor.execute('PRAGMA journal_mode')
                    self.assertEqual(cursor.fetchone()[0], 'wal')
                self.assertEqual(conexion.transaction_mode, 'IMMEDIATE')
            finally:
                conexion.close()
