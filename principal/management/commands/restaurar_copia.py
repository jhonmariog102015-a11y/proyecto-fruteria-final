"""
Restaura una copia de seguridad cifrada (reemplaza TODOS los datos de la tienda).

    python manage.py restaurar_copia ARCHIVO

Pide la clave de la copia y que escriba RESTAURAR. Antes de aplicar guarda una copia de
los datos actuales (cifrada con la misma clave) en la carpeta de respaldos.
"""

from getpass import getpass
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from principal.servicios import respaldos


class Command(BaseCommand):
    help = 'Restaura una copia de seguridad cifrada (reemplaza todos los datos de la tienda).'

    def add_arguments(self, parser):
        parser.add_argument('archivo', help='Ruta del archivo .respaldo')
        parser.add_argument('--clave', help='Clave de la copia (si no se da, se pide sin mostrarla).')
        parser.add_argument('--si', action='store_true', help='No pedir confirmación (para scripts).')

    def handle(self, *args, **opciones):
        ruta = Path(opciones['archivo'])
        if not ruta.is_file():
            raise CommandError(f'No existe el archivo {ruta}')
        clave = opciones['clave'] or getpass('Clave de la copia: ')

        try:
            paquete = respaldos.leer_respaldo(ruta.read_bytes(), clave)
        except respaldos.ErrorRespaldo as exc:
            raise CommandError(str(exc))

        resumen = respaldos.resumen(paquete)
        fecha = resumen['creado'].strftime('%d/%m/%Y %H:%M') if resumen['creado'] else 'desconocida'
        self.stdout.write(f'Copia creada el {fecha} por {resumen["creado_por"]}:')
        for nombre, total in resumen['conteos']:
            self.stdout.write(f'  {nombre}: {total}')
        self.stdout.write(self.style.WARNING('Esto REEMPLAZA todos los datos actuales de la tienda.'))

        if not opciones['si'] and input('Escriba RESTAURAR para continuar: ').strip() != 'RESTAURAR':
            raise CommandError('Restauración cancelada. No se cambió nada.')

        previa = respaldos.guardar_en_carpetas(
            respaldos.crear_respaldo(clave, creado_por='copia previa a restaurar'),
            respaldos.nombre_archivo('antes_de_restaurar'),
            carpetas=[respaldos.carpeta_local()],
        )[0]
        self.stdout.write(f'Copia de los datos actuales guardada en: {previa}')

        try:
            respaldos.restaurar_respaldo(paquete)
        except Exception as exc:  # la transacción ya revirtió todo
            raise CommandError(f'No se pudo restaurar (no se cambió nada): {exc}')
        self.stdout.write(self.style.SUCCESS('Copia restaurada. Las sesiones abiertas deben volver a iniciar sesión.'))
