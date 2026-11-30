"""
Copia de seguridad cifrada de todos los datos de la tienda.

    python manage.py copia_seguridad                      # crea una copia (usa RESPALDO_CLAVE del .env)
    python manage.py copia_seguridad --verificar ARCHIVO  # comprueba que una copia se puede abrir

Guarda la copia en RESPALDO_CARPETA y, si está configurada, en RESPALDO_CARPETA_NUBE
(carpeta de OneDrive o Google Drive, que la sube sola a la nube). Conserva solo las
últimas RESPALDO_CONSERVAR copias automáticas de cada carpeta.
Para hacerla todos los días, prográmelo en el Programador de tareas de Windows con:
    venv\\Scripts\\python.exe -X utf8 manage.py copia_seguridad
"""

from getpass import getpass
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from principal.servicios import respaldos


class Command(BaseCommand):
    help = 'Crea una copia de seguridad cifrada de la tienda o verifica una existente.'

    def add_arguments(self, parser):
        parser.add_argument('--verificar', metavar='ARCHIVO', help='Solo comprueba que la copia se puede descifrar.')

    def handle(self, *args, **opciones):
        if opciones['verificar']:
            return self._verificar(Path(opciones['verificar']))

        clave = settings.RESPALDO_CLAVE
        if not clave:
            raise CommandError('Defina RESPALDO_CLAVE en el archivo .env (mínimo 12 caracteres).')
        try:
            contenido = respaldos.crear_respaldo(clave, creado_por='copia automática')
        except respaldos.ErrorRespaldo as exc:
            raise CommandError(str(exc))

        nombre = respaldos.nombre_archivo()
        for ruta in respaldos.guardar_en_carpetas(contenido, nombre):
            borradas = respaldos.limpiar_antiguas(ruta.parent, settings.RESPALDO_CONSERVAR)
            extra = f' ({borradas} copia(s) antigua(s) eliminada(s))' if borradas else ''
            self.stdout.write(self.style.SUCCESS(f'Copia guardada: {ruta}{extra}'))

    def _verificar(self, ruta):
        if not ruta.is_file():
            raise CommandError(f'No existe el archivo {ruta}')
        clave = settings.RESPALDO_CLAVE or getpass('Clave de la copia: ')
        try:
            resumen = respaldos.resumen(respaldos.leer_respaldo(ruta.read_bytes(), clave))
        except respaldos.ErrorRespaldo as exc:
            raise CommandError(str(exc))
        fecha = resumen['creado'].strftime('%d/%m/%Y %H:%M') if resumen['creado'] else 'desconocida'
        self.stdout.write(self.style.SUCCESS(f'Copia válida, creada el {fecha}.'))
        for nombre, total in resumen['conteos']:
            self.stdout.write(f'  {nombre}: {total}')
