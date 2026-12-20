"""
Une las categorías repetidas (mismo nombre sin contar mayúsculas, tildes ni espacios).

    python manage.py unir_categorias              # solo muestra qué se uniría
    python manage.py unir_categorias --aplicar    # mueve los productos y borra las repetidas

En cada grupo se conserva la categoría con más productos. La migración 0021 ya une las que tienen
exactamente el mismo nombre (lo necesita para no admitir repetidas); este comando sirve para ver
el detalle y para las que solo se diferencian en tildes.
"""

from django.core.management.base import BaseCommand

from principal.servicios.catalogo import grupos_duplicados, unir_categorias


class Command(BaseCommand):
    help = 'Une las categorías con el mismo nombre (con --aplicar; sin él solo muestra).'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Une las categorías (sin esto solo revisa).')

    def handle(self, *args, **opciones):
        grupos = grupos_duplicados()
        if not grupos:
            self.stdout.write('No hay categorías repetidas.')
            return
        for conservar, otras in grupos:
            detalle = ', '.join(f'#{c.pk} ({c.n} productos)' for c in otras)
            self.stdout.write(f'«{conservar.nombre}»: se conserva #{conservar.pk} ({conservar.n} productos) '
                              f'y se le pasan {detalle}')
        if opciones['aplicar']:
            movidos = unir_categorias(grupos)
            self.stdout.write(self.style.SUCCESS(f'Listo: {movidos} producto(s) movidos.'))
        else:
            self.stdout.write('Solo revisión: no se cambió nada. Para unirlas use --aplicar.')
