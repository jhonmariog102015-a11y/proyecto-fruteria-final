# ==============================================================================
# PERMISOS Y CONTROL DE ACCESO (RBAC) - principal/permisos.py
# Extraido de views.py para evitar importaciones circulares entre modulos de vistas.
# ==============================================================================

import csv
import json
from decimal import Decimal, InvalidOperation
from functools import wraps
from urllib.parse import quote
from django.contrib import messages
from django.contrib.auth import get_user_model, logout, login as auth_login, views as auth_views
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import Count, Case, When, Value, IntegerField
from django.http import HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from .models import (
    Producto, Categoria, Proveedor, PedidoProveedor,
    PerfilUsuario, Venta, Cliente
)
from .forms import ProductoForm, CategoriaForm, ProveedorForm


def es_administrador(user):
    """
    Control de acceso RBAC: Verifica si el usuario autenticado tiene rol de Super Admin
    o rol administrativo en PerfilUsuario.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    perfil = getattr(user, 'perfil', None)
    return perfil is not None and (perfil.rol == 'admin' or getattr(perfil, 'es_admin', False))


def es_personal_operativo(user):
    """
    Control de acceso RBAC: Verifica que el usuario pertenezca al personal interno
    (Super Admin, Bodeguero, Cajero o is_staff=True), impidiendo que clientes públicos
    accedan al panel administrativo o modifiquen el inventario.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    perfil = getattr(user, 'perfil', None)
    return perfil is not None and perfil.rol in ('admin', 'bodeguero', 'cajero')


def personal_requerido(view_func):
    """
    Decorador de seguridad para vistas operativas y del dashboard:
    1. Si el usuario es anónimo, redirige al login (/accounts/login/).
    2. Si el usuario tiene rol 'cliente' sin privilegios de staff, bloquea el acceso
       y lo redirige a la tienda principal con un mensaje informativo.
    """
    @wraps(view_func)
    @login_required
    def _wrapped_view(request, *args, **kwargs):
        if not es_personal_operativo(request.user):
            messages.error(
                request,
                "Acceso restringido: esta sección es exclusiva para el personal operativo de Al Paso Frutería."
            )
            return redirect('index')
        return view_func(request, *args, **kwargs)
    return _wrapped_view


class PersonalRequeridoMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Mixin de control de acceso operativo para Vistas Basadas en Clases (CBV)."""

    def test_func(self):
        return es_personal_operativo(self.request.user)

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return super().handle_no_permission()
        messages.error(
            self.request,
            "Acceso restringido: esta sección es exclusiva para el personal operativo de Al Paso Frutería."
        )
        return redirect('index')
