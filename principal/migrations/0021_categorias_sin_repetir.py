# Categorías sin repetir.
#
# Antes de agregar la restricción (nombre único sin contar mayúsculas ni espacios) se unen las
# categorías que hoy tienen el mismo nombre: se conserva la que tiene más productos (si empatan,
# la más antigua) y se le pasan los productos de las demás. En la base de la tienda eso une las
# dos «Cítricos» y las dos «Frutas». Para ver el detalle antes de migrar:
#     python manage.py unir_categorias

from collections import defaultdict

import django.db.models.functions.text
from django.db import migrations, models


def unir_repetidas(apps, schema_editor):
    Categoria = apps.get_model('principal', 'Categoria')
    Producto = apps.get_model('principal', 'Producto')
    grupos = defaultdict(list)
    for cat in Categoria.objects.annotate(n=models.Count('productos')).order_by('id_categoria'):
        grupos[(cat.nombre or '').strip().lower()].append(cat)
    for cats in grupos.values():
        if len(cats) < 2:
            continue
        conservar = sorted(cats, key=lambda c: (-c.n, c.id_categoria))[0]
        for cat in cats:
            if cat.pk != conservar.pk:
                Producto.objects.filter(categoria_id=cat.pk).update(categoria_id=conservar.pk)
                cat.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('principal', '0020_motivo_merma_conteo'),
    ]

    operations = [
        migrations.RunPython(unir_repetidas, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='categoria',
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower(django.db.models.functions.text.Trim('nombre')),
                name='categoria_nombre_unico',
            ),
        ),
    ]
