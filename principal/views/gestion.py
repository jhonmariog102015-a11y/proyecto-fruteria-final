# ==============================================================================
# principal/views/gestion.py
# CRUD de productos y categorías en /gestion/ (vistas basadas en funciones y en clases).
# ==============================================================================

from decimal import Decimal
from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView
from ..forms import CategoriaForm, ProductoForm
from ..models import Categoria, Producto
from ..permisos import AdminRequeridoMixin, PersonalRequeridoMixin, admin_requerido, personal_requerido
from ..servicios import inventario
from .panel import _eliminar_categoria_vacia


@personal_requerido
def producto_listar(request):
    productos = Producto.objects.select_related("categoria").order_by("nombre")
    return render(
        request,
        "principal/gestion/productos/lista.html",
        {"productos": productos, "titulo": "Gestion de productos"},
    )


@admin_requerido
def producto_crear(request):
    datos = request.POST if request.method == "POST" else None
    formulario = ProductoForm(datos)
    if request.method == "POST":
        if formulario.is_valid():
            with transaction.atomic():
                producto = formulario.save()
                inventario.registrar_cambio_directo(producto, Decimal("0"), request.user, creado=True)
            messages.success(request, "El producto se creo correctamente.")
            return redirect("principal:producto_listar")
        messages.error(request, "Revisa los errores del formulario.")
    return render(
        request,
        "principal/gestion/productos/formulario.html",
        {"formulario": formulario, "titulo": "Crear producto"},
    )


@admin_requerido
def producto_editar(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    datos = request.POST if request.method == "POST" else None
    formulario = ProductoForm(datos, instance=producto)
    if request.method == "POST":
        if formulario.is_valid():
            # El formulario de edición no trae el stock (ver ProductoForm): se guarda el que tiene la
            # base en este momento, con lo vendido mientras el formulario estaba abierto.
            with transaction.atomic():
                formulario.instance.stock_actual = Producto.objects.select_for_update().values_list(
                    'stock_actual', flat=True).get(pk=producto.pk)
                formulario.save()
            messages.success(request, "El producto se actualizo correctamente.")
            return redirect("principal:producto_listar")
        messages.error(request, "Revisa los errores del formulario.")
    return render(
        request,
        "principal/gestion/productos/formulario.html",
        {
            "formulario": formulario,
            "producto": producto,
            "titulo": "Editar producto",
        },
    )


@admin_requerido
def producto_eliminar(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    if request.method == "POST":
        try:
            with transaction.atomic():
                # Igual que en el panel: los lotes se van con el producto si no tiene historial.
                producto.lotes.all().delete()
                producto.delete()
            messages.success(request, "El producto se elimino correctamente.")
        except ProtectedError:
            messages.warning(
                request,
                "No se puede eliminar el producto porque tiene pedidos, ventas, lotes o mermas asociados.",
            )
        return redirect("principal:producto_listar")
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET", "POST"])
    return render(
        request,
        "principal/gestion/productos/confirmar_eliminar.html",
        {"objeto": producto, "titulo": "Eliminar producto"},
    )


class CategoriaListaView(PersonalRequeridoMixin, ListView):
    model = Categoria
    template_name = "principal/gestion/categorias/lista.html"
    context_object_name = "categorias"
    ordering = ["nombre"]

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Gestion de categorias"
        return contexto


class CategoriaCrearView(AdminRequeridoMixin, SuccessMessageMixin, CreateView):
    model = Categoria
    form_class = CategoriaForm
    template_name = "principal/gestion/categorias/formulario.html"
    success_url = reverse_lazy("principal:categoria_listar")
    success_message = "La categoria «%(nombre)s» se creo correctamente."

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Crear categoria"
        return contexto


class CategoriaEditarView(AdminRequeridoMixin, SuccessMessageMixin, UpdateView):
    model = Categoria
    form_class = CategoriaForm
    template_name = "principal/gestion/categorias/formulario.html"
    success_url = reverse_lazy("principal:categoria_listar")
    success_message = "La categoria «%(nombre)s» se actualizo correctamente."

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Editar categoria"
        return contexto


class CategoriaEliminarView(AdminRequeridoMixin, DeleteView):
    model = Categoria
    template_name = "principal/gestion/categorias/confirmar_eliminar.html"
    success_url = reverse_lazy("principal:categoria_listar")

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["titulo"] = "Eliminar categoria"
        return contexto

    def form_valid(self, form):
        # Nunca borrar en cascada los productos de la categoría.
        _eliminar_categoria_vacia(self.request, self.object)
        return redirect(self.success_url)
