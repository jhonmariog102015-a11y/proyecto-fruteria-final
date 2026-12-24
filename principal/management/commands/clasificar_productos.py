"""
Asigna a cada producto su línea (tipo_item: P, H, G, E, O, OC, OFS) según su categoría.

    python manage.py clasificar_productos              # solo revisa: escribe el CSV con la propuesta
    python manage.py clasificar_productos --aplicar    # guarda los cambios

El CSV (producto, tipo actual, tipo propuesto, motivo) queda en la carpeta respaldos/, que no se
sube a git. Revíselo antes de aplicar: los productos que pasan a «E» (empaques e insumos) dejan
de mostrarse en la tienda.
"""

import csv
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from principal.models import Producto
from principal.servicios.catalogo import aplicar_tipos, propuesta_tipos

NOMBRES = dict(Producto.TIPO_ITEM_CHOICES)


class Command(BaseCommand):
    help = 'Propone (y con --aplicar guarda) la línea de cada producto según su categoría.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Guarda los cambios (sin esto solo revisa).')
        parser.add_argument('--archivo', help='Ruta del CSV de revisión (por defecto respaldos/clasificacion_productos_FECHA.csv).')

    def handle(self, *args, **opciones):
        filas = propuesta_tipos()
        archivo = Path(opciones['archivo'] or Path(settings.BASE_DIR) / 'respaldos' /
                       f"clasificacion_productos_{timezone.localdate():%Y-%m-%d}.csv")
        archivo.parent.mkdir(parents=True, exist_ok=True)
        with open(archivo, 'w', newline='', encoding='utf-8-sig') as f:
            escritor = csv.writer(f, delimiter=';')
            escritor.writerow(['ID', 'Código', 'Producto', 'Categoría', 'Tipo actual', 'Tipo propuesto', 'Cambia', 'Motivo'])
            for p, actual, nuevo, motivo in filas:
                escritor.writerow([p.pk, p.codigo or '', p.nombre, p.categoria.nombre if p.categoria_id else '',
                                   actual, nuevo, 'Sí' if nuevo != actual else 'No', motivo])

        cambios = Counter((actual, nuevo) for _, actual, nuevo, _ in filas if nuevo != actual)
        self.stdout.write(f'{len(filas)} productos revisados; {sum(cambios.values())} cambiarían de línea:')
        for (actual, nuevo), n in sorted(cambios.items(), key=lambda x: -x[1]):
            self.stdout.write(f'  {n:4d}  {actual} → {nuevo} ({NOMBRES.get(nuevo, nuevo)})')
        # Solo cuentan los que HOY se ven en la tienda (los «Próximamente» ya estaban ocultos).
        ocultos = sum(1 for p, actual, nuevo, _ in filas if nuevo == 'E' and actual != 'E' and p.visible_en_tienda)
        if ocultos:
            self.stdout.write(f'  Ojo: {ocultos} producto(s) pasan a Empaques (E) y dejan de verse en la tienda.')
        self.stdout.write(f'Detalle: {archivo}')

        if opciones['aplicar']:
            guardados = aplicar_tipos(filas)
            self.stdout.write(self.style.SUCCESS(f'Listo: {guardados} producto(s) actualizados.'))
        else:
            self.stdout.write('Solo revisión: no se cambió nada. Para guardar use --aplicar.')
