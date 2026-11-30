"""
Vistas de la app principal, agrupadas por área:

  tienda    páginas públicas y errores      cuentas   login y logout del personal
  panel     dashboard, productos, CSV        usuarios  personal y roles
  pedidos   proveedores y mercado            ventas    ventas del panel
  api       endpoints JSON                   gestion   CRUD de /gestion/
  respaldos copias de seguridad cifradas    bodega    lotes, mermas, reabastecer, kardex

Se reexportan aquí para que config/urls.py y principal/urls.py importen desde
"principal.views" sin conocer el módulo concreto.
"""

from .tienda import (  # noqa: F401
    inicio,
    catalogo_frutas_view,
    error_404_view,
    error_500_view,
)
from .cuentas import (  # noqa: F401
    CustomLoginView,
    logout_view,
)
from .panel import (  # noqa: F401
    dashboard_view,
    crear_producto_dashboard,
    editar_producto_dashboard,
    eliminar_producto_dashboard,
    crear_categoria_dashboard,
    eliminar_categoria_dashboard,
    exportar_inventario_csv,
)
from .usuarios import (  # noqa: F401
    crear_usuario_dashboard,
    editar_usuario_dashboard,
    eliminar_usuario_dashboard,
    enlace_recuperacion_usuario,
)
from .respaldos import (  # noqa: F401
    respaldos_view,
    respaldo_descargar_view,
    respaldo_servidor_view,
    respaldo_archivo_view,
    respaldo_revisar_view,
    respaldo_cancelar_view,
    respaldo_restaurar_view,
)
from .gestion import (  # noqa: F401
    producto_listar,
    producto_crear,
    producto_editar,
    producto_eliminar,
    CategoriaListaView,
    CategoriaCrearView,
    CategoriaEditarView,
    CategoriaEliminarView,
)
from .pedidos import (  # noqa: F401
    guardar_pedido_proveedor_dashboard,
    confirmar_recepcion_pedido_dashboard,
    macro_limpiar_pedidos_dashboard,
    orden_pedido_proveedor_view,
    crear_proveedor_dashboard,
    editar_proveedor_dashboard,
    eliminar_proveedor_dashboard,
)
from .ventas import (  # noqa: F401
    crear_venta_dashboard,
    editar_venta_dashboard,
    eliminar_venta_dashboard,
    exportar_ventas_csv,
    recibo_venta_view,
)
from .api import (  # noqa: F401
    registrar_pedido_whatsapp,
    catalogo_tiempo_real_api,
    estado_tiempo_real_api,
)
from .bodega import (  # noqa: F401
    vencimientos_api,
    mermas_api,
    reabastecer_api,
    kardex_api,
    exportar_kardex_csv,
    registrar_merma_api,
    registrar_entrada_api,
    registrar_conteo_api,
    dar_baja_lote_api,
    cambiar_vencimiento_api,
)
# Herramientas del rediseño de prueba (responden 404 fuera de ?tema=prueba)
from .operacion import (  # noqa: F401
    hoy_api,
    caja_registrar_venta,
    venta_detalle_api,
    venta_cambiar_estado,
    producto_ajustar_stock,
    producto_accion_rapida,
    habladores_view,
    cierre_dia_view,
)
