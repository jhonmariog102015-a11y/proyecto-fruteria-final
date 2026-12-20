# ==============================================================================
# principal/servicios/catalogo.py
# Arreglos de datos del catálogo que se revisan antes de aplicarlos:
#   - propuesta_tipos(): la línea (tipo_item) que le corresponde a cada producto según su
#     categoría (las del Excel: «Granos y Abarrotes» → G, «Empaques e Insumos» → E…).
#   - grupos_duplicados() / unir_categorias(): categorías repetidas con el mismo nombre.
# Los usan los comandos clasificar_productos y unir_categorias.
# ==============================================================================

import unicodedata
from collections import defaultdict

from django.db import transaction
from django.db.models import Count

from ..models import Categoria, Producto


def clave_categoria(nombre):
    """'  Cítricos ' → 'citricos': sin espacios de más, minúsculas y sin tildes."""
    texto = unicodedata.normalize('NFKD', ' '.join(str(nombre or '').split()).lower())
    return ''.join(c for c in texto if not unicodedata.combining(c))


# Línea de cada categoría. Las 7 primeras son las que crea importar_excel (CATEGORIAS_POR_TIPO);
# las demás son categorías de frutas que se crearon a mano en el panel.
TIPO_POR_CATEGORIA = {
    'perecederos y fruver': 'P',
    'hortalizas y hierbas': 'H',
    'granos y abarrotes': 'G',
    'empaques e insumos': 'E',
    'otros campesinos': 'O',
    'otros complementarios': 'OC',
    'ofertas y especiales': 'OFS',
    'frutas': 'P', 'citricos': 'P', 'tropicales': 'P', 'exoticas': 'P', 'importadas': 'P', 'berries': 'P',
    'verduras': 'P', 'hortalizas': 'H', 'hierbas': 'H', 'granos': 'G', 'abarrotes': 'G', 'empaques': 'E',
}
# Si la categoría no dice nada, el nombre de algunos insumos sí.
PREFIJOS_EMPAQUE = ('BOLSA', 'BANDEJA', 'VINIPEL', 'ROLLO', 'VASO', 'TAPA', 'CAJA ', 'ETIQUETA', 'PAPEL')


def propuesta_tipos():
    """
    Una fila por producto: (producto, tipo actual, tipo propuesto, motivo). El tipo propuesto es
    el de su categoría; si la categoría no tiene regla, se mira el nombre; si tampoco, se deja igual.
    """
    filas = []
    for p in Producto.objects.select_related('categoria').order_by('categoria__nombre', 'nombre'):
        categoria = p.categoria.nombre if p.categoria_id else ''
        propuesto = TIPO_POR_CATEGORIA.get(clave_categoria(categoria))
        if propuesto:
            motivo = f'Categoría «{categoria}»'
        elif (p.nombre or '').strip().upper().startswith(PREFIJOS_EMPAQUE):
            propuesto, motivo = 'E', 'El nombre es de un empaque o insumo'
        else:
            propuesto, motivo = p.tipo_item, f'La categoría «{categoria}» no tiene regla: se deja igual'
        filas.append((p, p.tipo_item, propuesto, motivo))
    return filas


def aplicar_tipos(filas):
    """Guarda los tipos propuestos que cambian. Devuelve cuántos productos cambiaron."""
    cambios = [(p, nuevo) for p, actual, nuevo, _ in filas if nuevo != actual]
    with transaction.atomic():
        for p, nuevo in cambios:
            Producto.objects.filter(pk=p.pk).update(tipo_item=nuevo)
    return len(cambios)


def grupos_duplicados():
    """
    Categorías con el mismo nombre (sin contar mayúsculas, tildes ni espacios). En cada grupo se
    conserva la que tiene más productos (si empatan, la más antigua). Devuelve [(conservar, [otras])].
    """
    grupos = defaultdict(list)
    for cat in Categoria.objects.annotate(n=Count('productos')).order_by('id_categoria'):
        grupos[clave_categoria(cat.nombre)].append(cat)
    resultado = []
    for cats in grupos.values():
        if len(cats) > 1:
            conservar = sorted(cats, key=lambda c: (-c.n, c.id_categoria))[0]
            resultado.append((conservar, [c for c in cats if c.pk != conservar.pk]))
    return resultado


def unir_categorias(grupos):
    """Pasa los productos de las repetidas a la que se conserva y borra las repetidas."""
    movidos = 0
    with transaction.atomic():
        for conservar, otras in grupos:
            for cat in otras:
                movidos += Producto.objects.filter(categoria=cat).update(categoria=conservar)
                cat.delete()
    return movidos
