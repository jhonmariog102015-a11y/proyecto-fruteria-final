"""Comando diagrama_er: el diagrama entidad-relación (docs/diagrama_er.md) sale de los modelos reales."""

import re
import tempfile
from io import StringIO
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from principal.management.commands.diagrama_er import FIN, INICIO, generar_mermaid

DOCUMENTO = Path(settings.BASE_DIR) / 'docs' / 'diagrama_er.md'


def _ejecutar(*args):
    salida = StringIO()
    call_command('diagrama_er', *args, stdout=salida)
    return salida.getvalue()


class DiagramaErTests(SimpleTestCase):
    def test_aparecen_todos_los_modelos_con_su_llave_primaria(self):
        texto = _ejecutar()
        self.assertTrue(texto.startswith('```mermaid\nerDiagram'))
        modelos = list(apps.get_app_config('principal').get_models()) + [get_user_model()]
        for modelo in modelos:
            with self.subTest(modelo=modelo.__name__):
                tabla = modelo._meta.db_table
                self.assertRegex(texto, rf'\n    {re.escape(tabla)} \{{\n')
                self.assertIn(f' {modelo._meta.pk.column} PK', texto)

    def test_relaciones_con_su_cardinalidad(self):
        texto = generar_mermaid()
        self.assertIn('ventas }o--|| auth_user : "id_usuario_cajero"', texto)        # obligatoria
        self.assertIn('detalles_venta }o--|| ventas : "venta"', texto)
        self.assertIn('detalles_venta }o--o| productos : "producto"', texto)       # opcional
        self.assertIn('perfiles_usuario |o--|| auth_user : "usuario"', texto)      # uno a uno
        self.assertIn('mermas }o--o| lotes_productos : "lote"', texto)
        self.assertNotIn('movimientos_inventario', texto)
        self.assertIn('varchar40 ref_caja UK "opcional"', texto)

    def test_no_muestra_contrasenas(self):
        self.assertNotIn('password', generar_mermaid())

    def test_el_documento_del_repositorio_esta_al_dia(self):
        """Si falla: venv\\Scripts\\python.exe manage.py diagrama_er --archivo docs/diagrama_er.md"""
        self.assertIn('al día', _ejecutar('--archivo', str(DOCUMENTO), '--revisar'))

    def test_reemplaza_solo_el_bloque_marcado(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'er.md'
            ruta.write_text(f'# Título\n\n{INICIO}\nviejo\n{FIN}\n\nTexto que se conserva.\n', encoding='utf-8')
            with self.assertRaises(CommandError):
                _ejecutar('--archivo', str(ruta), '--revisar')
            self.assertIn('actualizado', _ejecutar('--archivo', str(ruta)))
            nuevo = ruta.read_text(encoding='utf-8')
            self.assertTrue(nuevo.startswith('# Título'))
            self.assertTrue(nuevo.endswith('Texto que se conserva.\n'))
            self.assertNotIn('viejo', nuevo)
            self.assertIn('ya estaba al día', _ejecutar('--archivo', str(ruta)))

    def test_errores_de_archivo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            sin_marcas = Path(carpeta) / 'sin_marcas.md'
            sin_marcas.write_text('nada', encoding='utf-8')
            with self.assertRaisesMessage(CommandError, 'no tiene las marcas'):
                _ejecutar('--archivo', str(sin_marcas))
            with self.assertRaisesMessage(CommandError, 'No existe'):
                _ejecutar('--archivo', str(Path(carpeta) / 'no_existe.md'))
