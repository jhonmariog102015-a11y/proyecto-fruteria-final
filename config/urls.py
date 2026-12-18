# ==============================================================================
# ENRUTADOR PRINCIPAL DEL PROYECTO (config/urls.py)
# Define el mapa de navegación y la correspondencia entre URLs y vistas de Django.
# ==============================================================================
# NOTA TÉCNICA PARA EL EQUIPO (GAES):
# 1. Se eliminaron las rutas temporales sin uso ('/admin-preview/...') y se
#    unificaron las vistas de error 404 y 500 ('error_404_view', 'error_500_view').
# 2. Se integró 'CustomLoginView' para redirigir inteligentemente según el rol
#    del usuario (personal operativo -> '/dashboard/', cliente -> '/').
# 3. Se agregaron las rutas de integración de las 8 hojas del Excel precios_(2).xlsm:
#    - Planilla de pedidos por sede y liquidación ('/dashboard/proveedor/pedido/guardar/')
#    - Confirmación de recepción Ped vs Recb -> Stock ('/dashboard/proveedor/pedido/<id>/recibir/')
#    - Macro Sub FILTRAR() / Limpiar planilla ('/dashboard/proveedor/pedido/macro-limpiar/')
#    - Orden de Pedido imprimible y WhatsApp ('/dashboard/proveedor/orden-pedido/')
# ==============================================================================

from django.conf import settings
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from django.contrib.auth import views as auth_views
from principal.views import (
    inicio,
    catalogo_frutas_view,
    dashboard_view,
    crear_producto_dashboard,
    editar_producto_dashboard,
    eliminar_producto_dashboard,
    crear_categoria_dashboard,
    eliminar_categoria_dashboard,
    crear_usuario_dashboard,
    editar_usuario_dashboard,
    eliminar_usuario_dashboard,
    enlace_recuperacion_usuario,
    respaldos_view,
    respaldo_descargar_view,
    respaldo_servidor_view,
    respaldo_archivo_view,
    respaldo_revisar_view,
    respaldo_cancelar_view,
    respaldo_restaurar_view,
    exportar_inventario_csv,
    exportar_ventas_csv,
    recibo_venta_view,
    registrar_pedido_whatsapp,
    catalogo_tiempo_real_api,
    estado_tiempo_real_api,
    CustomLoginView,
    RecuperarClaveView,
    admin_login_limitado,
    crear_proveedor_dashboard,
    editar_proveedor_dashboard,
    eliminar_proveedor_dashboard,
    guardar_pedido_proveedor_dashboard,
    confirmar_recepcion_pedido_dashboard,
    macro_limpiar_pedidos_dashboard,
    orden_pedido_proveedor_view,
    error_404_view,
    logout_view,
    crear_venta_dashboard,
    editar_venta_dashboard,
    eliminar_venta_dashboard,
    caja_registrar_venta,
    habladores_view,
    cierre_dia_view,
    cierre_excel,
    vencimientos_api,
    mermas_api,
    reabastecer_api,
    lotes_producto_api,
    registrar_merma_api,
    registrar_entrada_api,
    registrar_conteo_api,
    dar_baja_lote_api,
    cambiar_vencimiento_api,
)

# Sin un servidor de correo real (sin internet o sin contraseña SMTP en .env) la página de
# recuperación indica pedir al administrador un enlace generado desde el panel.
CORREO_DISPONIBLE = 'console' not in settings.MAILERS.get('default', {}).get('BACKEND', '')

urlpatterns = [
    # -------------------------------------------------------------------------
    # 1. PANEL DE ADMINISTRACIÓN DE DJANGO (ORM & CRUD Nativo)
    # -------------------------------------------------------------------------
    # Va antes de admin.site.urls: el login de /admin/ con límite de intentos.
    path('admin/login/', admin_login_limitado, name='admin_login_limitado'),
    path('admin/', admin.site.urls),

    # -------------------------------------------------------------------------
    # 2. VISTAS PÚBLICAS DE LA TIENDA WEB (FRONTEND CLIENTES)
    # -------------------------------------------------------------------------
    path('', inicio, name='index'),
    path('inicio/', inicio, name='inicio'),
    path('tienda/', inicio, name='tienda'),

    # Catálogo especializado de frutas con filtrado reactivo por categorías
    path('catalogo-frutas/', catalogo_frutas_view, name='catalogo_frutas'),
    path('catalogo/', catalogo_frutas_view, name='catalogo'),

    # Endpoint API para registrar y actualizar pedidos enviados desde el carrito de WhatsApp
    path('api/pedido-whatsapp/', registrar_pedido_whatsapp, name='api_pedido_whatsapp'),
    # Endpoint API público de vitrina para clientes (sin exponer costos ni ventas privadas)
    path('api/catalogo-tiempo-real/', catalogo_tiempo_real_api, name='api_catalogo_tiempo_real'),
    # Endpoint API administrativo protegido (@personal_requerido) para el Dashboard
    path('api/estado-tiempo-real/', estado_tiempo_real_api, name='api_estado_tiempo_real'),

    # -------------------------------------------------------------------------
    # 3. PANEL DE CONTROL INTERNO (DASHBOARD, INVENTARIO Y PROVEEDORES)
    # -------------------------------------------------------------------------
    path('dashboard/', dashboard_view, name='dashboard'),
    # Antigua URL del diseño en prueba: redirige al panel oficial
    path('dashboard/v2/', RedirectView.as_view(url='/dashboard/', permanent=False)),
    path('dashboard/producto/crear/', crear_producto_dashboard, name='dashboard_crear_producto'),
    path('dashboard/producto/<int:id_producto>/editar/', editar_producto_dashboard, name='dashboard_editar_producto'),
    path('dashboard/producto/<int:id_producto>/eliminar/', eliminar_producto_dashboard, name='dashboard_eliminar_producto'),
    path('dashboard/categoria/crear/', crear_categoria_dashboard, name='dashboard_crear_categoria'),
    path('dashboard/categoria/<int:id_categoria>/eliminar/', eliminar_categoria_dashboard, name='dashboard_eliminar_categoria'),
    # CRUD de Usuarios y Roles (FBV con get_object_or_404 y confirmación POST)
    path('dashboard/usuario/crear/', crear_usuario_dashboard, name='dashboard_crear_usuario'),
    path('dashboard/usuario/<int:user_id>/editar/', editar_usuario_dashboard, name='dashboard_editar_usuario'),
    path('dashboard/usuario/<int:user_id>/eliminar/', eliminar_usuario_dashboard, name='dashboard_eliminar_usuario'),
    path('dashboard/usuario/<int:user_id>/enlace-recuperacion/', enlace_recuperacion_usuario, name='dashboard_enlace_recuperacion'),
    # Copias de seguridad cifradas (solo administradores)
    path('dashboard/respaldos/', respaldos_view, name='dashboard_respaldos'),
    path('dashboard/respaldos/descargar/', respaldo_descargar_view, name='dashboard_respaldo_descargar'),
    path('dashboard/respaldos/servidor/', respaldo_servidor_view, name='dashboard_respaldo_servidor'),
    path('dashboard/respaldos/archivo/<str:nombre>/', respaldo_archivo_view, name='dashboard_respaldo_archivo'),
    path('dashboard/respaldos/revisar/', respaldo_revisar_view, name='dashboard_respaldo_revisar'),
    path('dashboard/respaldos/cancelar/', respaldo_cancelar_view, name='dashboard_respaldo_cancelar'),
    path('dashboard/respaldos/restaurar/', respaldo_restaurar_view, name='dashboard_respaldo_restaurar'),
    # Exportaciones compatibles con Excel (Inventario y Ventas)
    path('dashboard/inventario/exportar-csv/', exportar_inventario_csv, name='dashboard_exportar_inventario_csv'),
    path('dashboard/ventas/exportar-csv/', exportar_ventas_csv, name='dashboard_exportar_ventas_csv'),

    # Gestión de proveedores agrícolas y Planilla de Pedidos / Liquidación Excel
    path('dashboard/proveedor/crear/', crear_proveedor_dashboard, name='dashboard_crear_proveedor'),
    path('dashboard/proveedor/<int:id_proveedor>/editar/', editar_proveedor_dashboard, name='dashboard_editar_proveedor'),
    path('dashboard/proveedor/<int:id_proveedor>/eliminar/', eliminar_proveedor_dashboard, name='dashboard_eliminar_proveedor'),
    path('dashboard/proveedor/pedido/guardar/', guardar_pedido_proveedor_dashboard, name='dashboard_guardar_pedido_proveedor'),
    path('dashboard/proveedor/pedido/<int:id_pedido>/recibir/', confirmar_recepcion_pedido_dashboard, name='dashboard_confirmar_recepcion_pedido'),
    path('dashboard/proveedor/pedido/macro-limpiar/', macro_limpiar_pedidos_dashboard, name='dashboard_macro_limpiar_pedidos'),
    path('dashboard/proveedor/orden-pedido/', orden_pedido_proveedor_view, name='dashboard_orden_pedido'),

    # Gestión de ventas directas desde modal en Dashboard y comprobante imprimible
    path('dashboard/venta/crear/', crear_venta_dashboard, name='dashboard_crear_venta'),
    path('dashboard/venta/<int:id_venta>/editar/', editar_venta_dashboard, name='dashboard_editar_venta'),
    path('dashboard/venta/<int:id_venta>/eliminar/', eliminar_venta_dashboard, name='dashboard_eliminar_venta'),
    path('dashboard/venta/<int:id_venta>/recibo/', recibo_venta_view, name='dashboard_recibo_venta'),

    # --- Bodega: vencimientos, mermas y reabastecimiento (JSON para bodega.js) ---
    path('dashboard/bodega/vencimientos/', vencimientos_api, name='bodega_vencimientos'),
    path('dashboard/bodega/mermas/', mermas_api, name='bodega_mermas'),
    path('dashboard/bodega/reabastecer/', reabastecer_api, name='bodega_reabastecer'),
    path('dashboard/bodega/lotes/<int:id_producto>/', lotes_producto_api, name='bodega_lotes_producto'),
    path('dashboard/bodega/merma/', registrar_merma_api, name='bodega_merma'),
    path('dashboard/bodega/entrada/', registrar_entrada_api, name='bodega_entrada'),
    path('dashboard/bodega/conteo/', registrar_conteo_api, name='bodega_conteo'),
    path('dashboard/bodega/lote/<int:id_lote>/baja/', dar_baja_lote_api, name='bodega_lote_baja'),
    path('dashboard/bodega/lote/<int:id_lote>/vencimiento/', cambiar_vencimiento_api, name='bodega_lote_vencimiento'),

    # --- Caja (static/js/panel/caja.js), habladores y cierre del día ---
    path('dashboard/op/venta/', caja_registrar_venta, name='op_caja_venta'),
    path('dashboard/op/habladores/', habladores_view, name='op_habladores'),
    path('dashboard/op/cierre/', cierre_dia_view, name='op_cierre'),
    path('dashboard/op/cierre/excel/', cierre_excel, name='op_cierre_excel'),

    # -------------------------------------------------------------------------
    # 4. GESTIÓN DE SESIONES Y AUTENTICACIÓN (Con redirección inteligente por rol)
    # -------------------------------------------------------------------------
    path('login/', CustomLoginView.as_view(), name='login_direct'),
    path('accounts/login/', CustomLoginView.as_view(), name='login'),

    path('logout/', logout_view, name='logout_direct'),
    path('accounts/logout/', logout_view, name='logout'),

    # -------------------------------------------------------------------------
    # 5. RECUPERACIÓN DE CONTRASEÑA POR CORREO ELECTRÓNICO (SMTP)
    # -------------------------------------------------------------------------
    path('accounts/password_reset/',
         RecuperarClaveView.as_view(
             template_name='principal/cuentas/password_reset_form.html',
             email_template_name='principal/cuentas/password_reset_email.txt',
             html_email_template_name='principal/cuentas/password_reset_email.html',
             subject_template_name='principal/cuentas/password_reset_subject.txt',
            extra_context={'correo_disponible': CORREO_DISPONIBLE},
         ),
         name='password_reset'),

    path('accounts/password_reset/done/',
         auth_views.PasswordResetDoneView.as_view(
             template_name='principal/cuentas/password_reset_done.html'
         ),
         name='password_reset_done'),

    path('accounts/reset/<uidb64>/<token>/',
         auth_views.PasswordResetConfirmView.as_view(
             template_name='principal/cuentas/password_reset_confirm.html'
         ),
         name='password_reset_confirm'),

    path('accounts/reset/done/',
         auth_views.PasswordResetCompleteView.as_view(
             template_name='principal/cuentas/password_reset_complete.html'
         ),
         name='password_reset_complete'),

    # -------------------------------------------------------------------------
    # 6. MÓDULO DE GESTIÓN CRUD GUÍA 4 (FBV Y CBV)
    # -------------------------------------------------------------------------
    path('gestion/', include('principal.urls')),

    # -------------------------------------------------------------------------
    # 7. RUTAS DE PREVISUALIZACIÓN DE ERRORES DE MARCA
    # -------------------------------------------------------------------------
    # Solo la vista previa del 404: una ruta pública que responda 500 mandaría un correo a
    # DJANGO_ADMINS en cada visita (cualquiera podría llenar la bandeja). El 500 se prueba en
    # principal/tests/test_tienda.py llamando a la vista directamente.
    path('404/', error_404_view, name='error_404_preview'),
]

handler404 = 'principal.views.error_404_view'
handler500 = 'principal.views.error_500_view'
