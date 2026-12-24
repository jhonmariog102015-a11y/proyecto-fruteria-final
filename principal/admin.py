# ==============================================================================
# CONFIGURACIÓN DEL PANEL ADMINISTRATIVO DE DJANGO (principal/admin.py)
# ==============================================================================
# NOTA TÉCNICA PARA EL EQUIPO (GAES):
# - Se eliminó la duplicidad de código donde 'PerfilUsuarioInline' y
#   'CustomUserAdmin' estaban declarados dos veces en este archivo.
# - Se añadió soporte visual (insignia azul) para el rol 'cliente' en el listado
#   de usuarios y perfiles del administrador.
# - Se registró 'PedidoProveedor' y los nuevos campos de merma, bulto y proveedor
#   provenientes del libro Excel precios_(2).xlsm.
# - El acceso a '/admin/' está restringido exclusivamente a Super Administradores
#   mediante 'superuser_only_has_permission'.
# ==============================================================================

from typing import ClassVar

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from .models import (
    Categoria, Proveedor, Producto, PedidoProveedor, HistorialMercadoProveedor,
    Cliente, RegistroLogin, PerfilUsuario, Venta, DetalleVenta, LoteProducto, Merma
)
from .forms import CategoriaForm
from .servicios import inventario


class FruteriaAdminMediaMixin:
    """Inyecta estilos responsivos en Django Admin para evitar desbordes horizontales."""

    class Media:
        css = {
            "all": ("css/admin/admin_custom.css",)
        }


class CategoriaAdminForm(CategoriaForm):
    """La validación del panel (no deja crear «frutas» si ya existe «Frutas»), con los campos de /admin/."""
    class Meta(CategoriaForm.Meta):
        widgets: ClassVar[dict] = {}


@admin.register(Categoria)
class CategoriaAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    form = CategoriaAdminForm
    list_display = ('id_categoria', 'nombre', 'descripcion')
    search_fields = ('nombre',)


@admin.register(Proveedor)
class ProveedorAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = ('id_proveedor', 'razon_social', 'nit_rut', 'contacto_nombre', 'telefono', 'calificacion_estrellas', 'estado')
    search_fields = ('razon_social', 'nit_rut', 'contacto_nombre')
    list_filter = ('estado',)


@admin.register(Producto)
class ProductoAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = (
        'id_producto',
        'codigo',
        'nombre',
        'tipo_item',
        'categoria',
        'proveedor',
        'costo_bulto',
        'medida_bulto',
        'merma_kg',
        'costo_compra',
        'precio_venta_unitario',
        'en_oferta',
        'precio_oferta',
        'mostrar_margen',
        'stock_actual',
        'estado'
    )
    search_fields = ('codigo', 'nombre', 'categoria__nombre', 'proveedor__razon_social', 'origen')
    list_filter = ('tipo_item', 'categoria', 'proveedor', 'en_oferta', 'estado', 'unidad_medida')
    # El stock no se edita aquí: se mueve con ventas, entradas, mermas y el conteo de Bodega.
    list_editable = ('costo_compra', 'precio_venta_unitario', 'en_oferta', 'precio_oferta', 'estado')

    def get_readonly_fields(self, request, obj=None):
        campos = tuple(super().get_readonly_fields(request, obj))
        return campos + ('stock_actual',) if obj is not None else campos

    fieldsets = (
        ('Información General y Hoja DATOS', {
            'fields': ('codigo', 'tipo_item', 'nombre', 'categoria', 'proveedor', 'imagen_url', 'origen', 'unidad_medida', 'brix_minimo')
        }),
        ('Liquidación por Bulto/Paca, Merma y Redondeo (Hojas 2, 5 y Hoja3)', {
            'fields': ('costo_bulto', 'costo_bulto_anterior', 'medida_bulto', 'merma_kg', 'factor_utilidad', 'precio_venta_anterior', 'redondeo_comercial', 'modo_redondeo')
        }),
        ('Estructura de Precios, Costos y Ofertas (Margen de Ganancia)', {
            'fields': ('costo_compra', 'precio_venta_unitario', 'en_oferta', 'precio_oferta'),
            'description': 'Establezca el costo de compra al proveedor y el precio de venta para garantizar el margen de rentabilidad.'
        }),
        ('Inventario y Control de Existencias', {
            'fields': ('stock_actual', 'stock_minimo', 'estado')
        }),
    )

    @admin.display(description="Margen de Ganancia")
    def mostrar_margen(self, obj):
        """Muestra el margen en pesos y el porcentaje de rentabilidad con código de color"""
        margen = obj.margen_ganancia
        pct = obj.porcentaje_margen
        if margen > 0:
            color = "#1b5e20"
            badge_bg = "#e8f5e9"
            signo = "+"
        elif margen == 0:
            color = "#616161"
            badge_bg = "#f5f5f5"
            signo = ""
        else:
            color = "#b71c1c"
            badge_bg = "#ffebee"
            signo = ""
        margen_str = f"{signo}${margen:,.0f}".replace(',', '.')
        pct_str = f"({pct:+.1f}%)"
        return format_html(
            '<span style="background:{}; padding: 3px 8px; border-radius: 4px; display: inline-block;">'
            '<strong style="color: {};">{}</strong> '
            '<small style="color: #333; font-weight:600;">{}</small>'
            '</span>',
            badge_bg, color, margen_str, pct_str
        )


    def save_model(self, request, obj, form, change):
        if change:
            # El stock es de solo lectura al editar: se conserva el de la base (con lo ya vendido).
            obj.stock_actual = Producto.objects.filter(pk=obj.pk).values_list('stock_actual', flat=True).first()
            super().save_model(request, obj, form, change)
            return
        super().save_model(request, obj, form, change)
        # Producto nuevo con stock: ese stock entra como su primer lote.
        inventario.registrar_cambio_directo(obj, 0, request.user, creado=True)


@admin.register(LoteProducto)
class LoteProductoAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = ('id_lote', 'producto', 'proveedor', 'fecha_ingreso', 'fecha_vencimiento',
                    'cantidad_inicial', 'cantidad_disponible', 'costo_unitario')
    list_filter = ('fecha_vencimiento',)
    search_fields = ('producto__nombre', 'producto__codigo')
    raw_id_fields = ('producto', 'proveedor', 'pedido')


@admin.register(Merma)
class MermaAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    """Las mermas son un registro histórico: se consultan, no se editan (se registran en Bodega)."""
    list_display = ('fecha', 'producto', 'motivo', 'cantidad', 'costo_unitario', 'lote', 'usuario', 'nota')
    list_filter = ('motivo',)
    search_fields = ('producto__nombre', 'producto__codigo', 'nota')
    date_hierarchy = 'fecha'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(PedidoProveedor)
class PedidoProveedorAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = (
        'id_pedido',
        'fecha_mercado',
        'producto',
        'proveedor',
        'cantidad_pedida',
        'cantidad_recibida',
        'recibido_confirmado',
        'costo_bulto',
        'total_liquidacion',
        'monto_abonado',
        'saldo_pendiente',
        'estado_pago',
    )
    list_filter = ('fecha_mercado', 'proveedor', 'recibido_confirmado', 'estado_pago')
    search_fields = ('producto__nombre', 'producto__codigo', 'proveedor__razon_social')


@admin.register(HistorialMercadoProveedor)
class HistorialMercadoProveedorAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = (
        'id_historial',
        'fecha_cierre',
        'fecha_mercado',
        'producto',
        'proveedor',
        'bultos_pedidos',
        'bultos_recibidos',
        'costo_bulto',
        'total_liquidacion',
        'monto_abonado',
        'estado_pago',
    )
    list_filter = ('fecha_mercado', 'proveedor', 'estado_pago')
    search_fields = ('producto__codigo', 'producto__nombre', 'proveedor__razon_social')


class DetalleVentaInline(admin.TabularInline):
    model = DetalleVenta
    extra = 0
    readonly_fields = ('subtotal', 'costo_total', 'ganancia_neta')


@admin.register(Cliente)
class ClienteAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = ('id_cliente', 'tipo_cliente', 'cupo_credito', 'puntos_fidelidad')
    list_filter = ('tipo_cliente',)


@admin.register(Venta)
class VentaAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    inlines = (DetalleVentaInline,)
    list_display = (
        'id_venta',
        'id_usuario_cajero',
        'fecha_venta',
        'origen_venta',
        'medio_pago',
        'subtotal',
        'descuento',
        'total_neto',
        'estado_venta'
    )
    list_filter = ('estado_venta', 'medio_pago', 'origen_venta', 'fecha_venta')
    search_fields = ('id_venta', 'id_usuario_cajero__username', 'medio_pago')
    ordering = ('-fecha_venta',)


@admin.register(DetalleVenta)
class DetalleVentaAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = (
        'id_detalle',
        'venta',
        'nombre_producto',
        'cantidad',
        'precio_unitario',
        'costo_unitario',
        'subtotal',
        'costo_total',
        'ganancia_neta',
    )
    list_filter = ('venta__fecha_venta', 'venta__estado_venta')
    search_fields = ('nombre_producto', 'producto__codigo')


@admin.register(RegistroLogin)
class RegistroLoginAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = ('fecha_creacion', 'identificador', 'rol', 'telefono', 'estado', 'ip_origen')
    list_filter = ('estado', 'rol', 'fecha_creacion')
    search_fields = ('identificador', 'telefono', 'ip_origen')
    readonly_fields = ('fecha_creacion', 'identificador', 'telefono', 'rol', 'estado', 'ip_origen')

    def has_add_permission(self, request):
        return False


@admin.register(PerfilUsuario)
class PerfilUsuarioAdmin(FruteriaAdminMediaMixin, admin.ModelAdmin):
    list_display = ('usuario', 'mostrar_rol', 'telefono', 'mostrar_estado', 'fecha_creacion')
    list_filter = ('rol', 'estado', 'fecha_creacion')
    search_fields = ('usuario__username', 'usuario__email', 'telefono')
    ordering = ('rol', 'usuario__username')

    @admin.display(description="Rol Asignado", ordering="rol")
    def mostrar_rol(self, obj):
        if obj.usuario.is_superuser:
            return mark_safe('<span style="background:#fee2e2; color:#b91c1c; padding:3px 8px; border-radius:4px; font-weight:700;">Super Admin</span>')
        if obj.rol == 'admin':
            # El rol «admin» NO es superusuario (no entra a /admin/ ni a las copias de seguridad).
            return mark_safe('<span style="background:#ffedd5; color:#9a3412; padding:3px 8px; border-radius:4px; font-weight:700;">Administrador</span>')
        elif obj.rol == 'bodeguero':
            return mark_safe('<span style="background:#fef3c7; color:#b45309; padding:3px 8px; border-radius:4px; font-weight:700;">Bodeguero</span>')
        elif obj.rol == 'cajero':
            return mark_safe('<span style="background:#d1fae5; color:#047857; padding:3px 8px; border-radius:4px; font-weight:700;">Cajero</span>')
        elif obj.rol == 'cliente':
            return mark_safe('<span style="background:#e0f2fe; color:#0369a1; padding:3px 8px; border-radius:4px; font-weight:700;">Cliente</span>')
        return obj.get_rol_display()

    @admin.display(description="Estado", ordering="estado")
    def mostrar_estado(self, obj):
        if obj.estado == 'activo' and obj.usuario.is_active:
            return mark_safe('<span style="background:#d1fae5; color:#065f46; padding:2px 8px; border-radius:4px; font-weight:600;">Activo</span>')
        return mark_safe('<span style="background:#fee2e2; color:#991b1b; padding:2px 8px; border-radius:4px; font-weight:600;">Inactivo</span>')


class PerfilUsuarioInline(admin.StackedInline):
    model = PerfilUsuario
    can_delete = False
    verbose_name_plural = 'Perfil del Usuario (Rol, Teléfono y Estado)'
    fk_name = 'usuario'
    extra = 0


try:
    admin.site.unregister(User)
except admin.sites.NotRegistered:
    pass


@admin.register(User)
class CustomUserAdmin(FruteriaAdminMediaMixin, BaseUserAdmin):
    inlines = (PerfilUsuarioInline,)
    list_display = ('username', 'email', 'mostrar_rol', 'mostrar_telefono', 'mostrar_estado', 'is_staff')
    list_filter = ('is_active', 'is_staff', 'is_superuser', 'perfil__rol', 'perfil__estado')
    search_fields = ('username', 'email', 'first_name', 'last_name', 'perfil__telefono')

    @admin.display(description="Rol en el Sistema", ordering="perfil__rol")
    def mostrar_rol(self, obj):
        if obj.is_superuser:
            return mark_safe('<span style="background:#fee2e2; color:#b91c1c; padding:3px 8px; border-radius:4px; font-weight:700;">Super Admin</span>')
        if hasattr(obj, 'perfil') and obj.perfil.rol == 'admin':
            # El rol «admin» NO es superusuario (no entra a /admin/ ni a las copias de seguridad).
            return mark_safe('<span style="background:#ffedd5; color:#9a3412; padding:3px 8px; border-radius:4px; font-weight:700;">Administrador</span>')
        rol = getattr(obj.perfil, 'rol', None) if hasattr(obj, 'perfil') else None
        if rol == 'bodeguero':
            return mark_safe('<span style="background:#fef3c7; color:#b45309; padding:3px 8px; border-radius:4px; font-weight:700;">Bodeguero</span>')
        elif rol == 'cajero':
            return mark_safe('<span style="background:#d1fae5; color:#047857; padding:3px 8px; border-radius:4px; font-weight:700;">Cajero</span>')
        elif rol == 'cliente':
            return mark_safe('<span style="background:#e0f2fe; color:#0369a1; padding:3px 8px; border-radius:4px; font-weight:700;">Cliente</span>')
        return mark_safe('<span style="color:#64748b;">—</span>')

    @admin.display(description="Teléfono")
    def mostrar_telefono(self, obj):
        return getattr(obj.perfil, 'telefono', '—') if hasattr(obj, 'perfil') else '—'

    @admin.display(description="Estado", ordering="perfil__estado")
    def mostrar_estado(self, obj):
        estado = getattr(obj.perfil, 'estado', 'activo') if hasattr(obj, 'perfil') else ('activo' if obj.is_active else 'inactivo')
        if estado == 'activo' and obj.is_active:
            return mark_safe('<span style="background:#d1fae5; color:#065f46; padding:2px 8px; border-radius:4px; font-weight:600;">Activo</span>')
        return mark_safe('<span style="background:#fee2e2; color:#991b1b; padding:2px 8px; border-radius:4px; font-weight:600;">Inactivo</span>')


def superuser_only_has_permission(request):
    """Garantiza que el panel nativo de Django (/admin/) sea accesible únicamente para Super Admins."""
    return bool(request.user and request.user.is_active and request.user.is_superuser)


admin.site.has_permission = superuser_only_has_permission
