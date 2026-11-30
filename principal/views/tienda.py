# ==============================================================================
# principal/views/tienda.py
# Páginas públicas de la tienda y páginas de error.
# ==============================================================================

from django.shortcuts import render
from django.utils.text import slugify
from django.views.decorators.csrf import ensure_csrf_cookie
from ..models import Producto


def _productos_vitrina():
    """Productos visibles en la tienda con su categoría precargada (una sola consulta)."""
    return (
        Producto.visibles_en_tienda()
        .select_related('categoria')
        .order_by('id_producto')
    )


def _categorias_con_productos(productos):
    """
    Agrupa los productos visibles por categoría y asigna a cada producto 'slug_categoria'.
    Solo aparecen categorías que tienen productos a la venta, y las que comparten nombre
    (p. ej. dos 'Cítricos' en la base de datos) se muestran una sola vez.
    """
    categorias = {}
    for producto in productos:
        nombre = producto.categoria.nombre.strip() if producto.categoria_id else 'Otros'
        slug = slugify(nombre) or 'otros'
        producto.slug_categoria = slug
        if slug not in categorias:
            categorias[slug] = {'slug': slug, 'nombre': nombre, 'total': 0}
        categorias[slug]['total'] += 1
    return sorted(categorias.values(), key=lambda c: c['nombre'].lower())


# ensure_csrf_cookie: el carrito registra el pedido con un POST (/api/pedido-whatsapp/).
# Sin esta cookie, a un visitante que nunca abrió el login el servidor le respondía 403
# y su pedido no llegaba al panel.
@ensure_csrf_cookie
def inicio(request):
    """
    VISTA PRINCIPAL / LANDING PAGE ('/' y '/inicio/')
    """
    context = {
        'titulo': 'Al Paso Frutería — Mercado Campesino',
        'total_productos': Producto.visibles_en_tienda().count(),
    }
    return render(request, 'principal/tienda/inicio.html', context)


@ensure_csrf_cookie
def catalogo_frutas_view(request):
    """
    CATÁLOGO INTERACTIVO DE FRUTAS ('/catalogo-frutas/')
    ----------------------------------------------------
    Excluye los insumos internos de operación (tipo_item='E': Empaques, Bolsas, Vinipel)
    para que solo sean visibles en el panel (inventario, proveedores y resumen).
    """
    productos = list(_productos_vitrina())
    context = {
        'titulo': 'Catálogo de Frutas Frescas — Al Paso Frutería',
        'productos': productos,
        'categorias': _categorias_con_productos(productos),
        'total_productos': len(productos),
    }
    return render(request, 'principal/tienda/catalogo.html', context)


def error_404_view(request, exception=None):
    return render(request, 'principal/errores/404.html', status=404)


def error_500_view(request):
    return render(request, 'principal/errores/500.html', status=500)
