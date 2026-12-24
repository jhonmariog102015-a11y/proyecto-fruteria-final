# ==============================================================================
# principal/management/commands/diagrama_er.py
# Genera el diagrama entidad-relación (Mermaid «erDiagram») desde los modelos reales
# de principal/models.py y el usuario de Django (auth_user), para que docs/diagrama_er.md
# nunca quede desactualizado.
#
#   python manage.py diagrama_er                         → imprime el bloque Mermaid
#   python manage.py diagrama_er --archivo docs/diagrama_er.md
#       → reemplaza el bloque entre <!-- inicio diagrama --> y <!-- fin diagrama -->
#   python manage.py diagrama_er --archivo docs/diagrama_er.md --revisar
#       → no escribe nada; falla si el archivo no coincide con los modelos
# ==============================================================================

from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import models

INICIO = '<!-- inicio diagrama -->'
FIN = '<!-- fin diagrama -->'
CAMPOS_OCULTOS = {'password'}   # nunca se muestran en la documentación

TIPOS = [
    (models.BigAutoField, 'bigint'),
    (models.AutoField, 'int'),
    (models.BooleanField, 'bool'),
    (models.DateTimeField, 'datetime'),
    (models.DateField, 'date'),
    (models.DecimalField, 'decimal'),
    (models.BigIntegerField, 'bigint'),
    (models.PositiveIntegerField, 'int'),
    (models.PositiveSmallIntegerField, 'int'),
    (models.IntegerField, 'int'),
    (models.FloatField, 'float'),
    (models.GenericIPAddressField, 'ip'),
    (models.EmailField, 'varchar'),
    (models.URLField, 'varchar'),
    (models.TextField, 'text'),
    (models.CharField, 'varchar'),
]


def modelos_del_diagrama():
    """Todos los modelos de la app principal más el usuario de Django."""
    usuario = get_user_model()
    lista = list(apps.get_app_config('principal').get_models())
    return [usuario] + [m for m in lista if m is not usuario]


def _tipo(campo):
    if campo.is_relation:
        return _tipo(campo.target_field)
    for clase, nombre in TIPOS:
        if isinstance(campo, clase):
            if nombre == 'varchar' and campo.max_length:
                return f'varchar{campo.max_length}'
            return nombre
    return campo.get_internal_type().lower()


def _atributo(campo):
    marcas = []
    if campo.primary_key:
        marcas.append('PK')
    if campo.is_relation:
        marcas.append('FK')
    if campo.unique and not campo.primary_key and not marcas:
        marcas.append('UK')
    comentario = []
    if campo.null and not campo.primary_key:
        comentario.append('opcional')
    if campo.is_relation:
        comentario.append(f'→ {campo.related_model._meta.db_table}')
    texto = f'        {_tipo(campo)} {campo.column}'
    if marcas:
        texto += ' ' + ','.join(marcas)
    if comentario:
        texto += f' "{", ".join(comentario)}"'
    return texto


def _relacion(modelo, campo):
    hijo = modelo._meta.db_table
    padre = campo.related_model._meta.db_table
    lado_hijo = '|o' if campo.one_to_one else '}o'
    lado_padre = 'o|' if campo.null else '||'
    return f'    {hijo} {lado_hijo}--{lado_padre} {padre} : "{campo.name}"'


def generar_mermaid():
    modelos = modelos_del_diagrama()
    incluidos = set(modelos)
    lineas = ['```mermaid', 'erDiagram']
    relaciones = []
    for modelo in modelos:
        lineas.append(f'    {modelo._meta.db_table} {{')
        for campo in modelo._meta.concrete_fields:
            if campo.name in CAMPOS_OCULTOS:
                continue
            lineas.append(_atributo(campo))
            if campo.is_relation and campo.related_model in incluidos:
                relaciones.append(_relacion(modelo, campo))
        lineas.append('    }')
    lineas.extend(relaciones)
    lineas.append('```')
    return '\n'.join(lineas)


class Command(BaseCommand):
    help = 'Genera el diagrama entidad-relación (Mermaid) desde los modelos.'

    def add_arguments(self, parser):
        parser.add_argument('--archivo', help='Archivo .md donde reemplazar el bloque del diagrama.')
        parser.add_argument('--revisar', action='store_true',
                            help='No escribe: termina con error si el archivo está desactualizado.')

    def handle(self, *args, archivo=None, revisar=False, **opciones):
        bloque = generar_mermaid()
        if revisar and not archivo:
            raise CommandError('Con --revisar indique también el archivo: --archivo docs/diagrama_er.md')
        if not archivo:
            self.stdout.write(bloque)
            return

        ruta = Path(archivo)
        if not ruta.is_absolute():
            ruta = Path(settings.BASE_DIR) / ruta
        if not ruta.exists():
            raise CommandError(f'No existe {ruta}.')
        texto = ruta.read_text(encoding='utf-8')
        if INICIO not in texto or FIN not in texto:
            raise CommandError(f'{ruta.name} no tiene las marcas {INICIO} y {FIN}.')
        antes, resto = texto.split(INICIO, 1)
        _, despues = resto.split(FIN, 1)
        nuevo = f'{antes}{INICIO}\n{bloque}\n{FIN}{despues}'

        if revisar:
            if nuevo != texto:
                raise CommandError(f'{ruta.name} está desactualizado: ejecute «manage.py diagrama_er --archivo {archivo}».')
            self.stdout.write(self.style.SUCCESS(f'{ruta.name} está al día con los modelos.'))
            return
        if nuevo == texto:
            self.stdout.write(f'{ruta.name} ya estaba al día.')
            return
        ruta.write_text(nuevo, encoding='utf-8', newline='\n')
        self.stdout.write(self.style.SUCCESS(f'Diagrama actualizado en {ruta.name} ({len(modelos_del_diagrama())} tablas).'))
