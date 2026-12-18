# Diagrama entidad-relación — Al Paso Frutería

Este diagrama sale de los modelos reales del proyecto (`principal/models.py` y el usuario de Django).
**No se edita a mano:** cuando cambie un modelo, se regenera con

```bash
venv\Scripts\python.exe manage.py diagrama_er --archivo docs/diagrama_er.md
```

y la prueba `principal/tests/test_diagrama_er.py` avisa si quedó desactualizado.

Cómo leerlo:

* Cada caja es una tabla de la base de datos, con su nombre real (`db_table`).
* `PK` es la llave primaria, `FK` una llave foránea (a qué tabla apunta va en el comentario), `UK` un valor que no se puede repetir y «opcional» un campo que puede quedar vacío.
* Las líneas indican cuántos registros se relacionan: `}o--||` = «muchos (o ninguno) de un lado, exactamente uno del otro»; `}o--o|` = «muchos con uno o ninguno» (la llave foránea es opcional); `|o--||` = «uno a uno».

<!-- inicio diagrama -->
```mermaid
erDiagram
    auth_user {
        int id PK
        datetime last_login "opcional"
        bool is_superuser
        varchar150 username UK
        varchar150 first_name
        varchar150 last_name
        varchar254 email
        bool is_staff
        bool is_active
        datetime date_joined
    }
    categorias {
        bigint id_categoria PK
        varchar60 nombre
        text descripcion "opcional"
    }
    proveedores {
        bigint id_proveedor PK
        varchar150 razon_social
        varchar30 nit_rut UK
        varchar100 contacto_nombre "opcional"
        varchar20 telefono "opcional"
        varchar100 email "opcional"
        decimal calificacion_estrellas
        varchar20 estado
    }
    productos {
        bigint id_producto PK
        bigint categoria_id FK "→ categorias"
        bigint proveedor_id FK "opcional, → proveedores"
        varchar20 codigo
        varchar5 tipo_item
        varchar100 nombre
        varchar10 icono_emoji
        varchar500 imagen_url "opcional"
        varchar150 origen
        varchar20 unidad_medida
        decimal brix_minimo
        decimal stock_actual
        decimal stock_minimo
        int vida_util_dias
        decimal costo_bulto
        decimal costo_bulto_anterior
        decimal medida_bulto
        decimal merma_kg
        decimal factor_utilidad
        decimal precio_venta_anterior
        bool redondeo_comercial
        varchar15 modo_redondeo
        decimal costo_compra
        decimal precio_venta_unitario
        bool en_oferta
        decimal precio_oferta "opcional"
        varchar20 estado
    }
    pedidos_proveedores {
        bigint id_pedido PK
        date fecha_mercado
        bigint producto_id FK "→ productos"
        bigint proveedor_id FK "→ proveedores"
        decimal cant_tibasosa
        decimal cant_nobsa
        decimal cant_fira
        decimal cant_aquitania
        decimal cant_la14
        decimal cant_la18
        decimal cant_santa_rosa
        decimal cantidad_recibida
        bool recibido_confirmado
        decimal costo_bulto
        decimal pago_mercado_anterior
        decimal monto_abonado
        varchar20 estado_pago
    }
    historial_mercados_proveedores {
        bigint id_historial PK
        bigint pedido_origen_id FK "opcional, → pedidos_proveedores"
        bigint producto_id FK "→ productos"
        bigint proveedor_id FK "→ proveedores"
        date fecha_mercado
        datetime fecha_cierre
        decimal cant_tibasosa
        decimal cant_nobsa
        decimal cant_fira
        decimal cant_aquitania
        decimal cant_la14
        decimal cant_la18
        decimal cant_santa_rosa
        decimal bultos_pedidos
        decimal bultos_recibidos
        decimal costo_bulto
        decimal total_liquidacion
        decimal monto_abonado
        varchar20 estado_pago
    }
    clientes {
        bigint id_cliente PK
        varchar10 tipo_cliente
        decimal cupo_credito
        int puntos_fidelidad
    }
    registros_login {
        bigint id PK
        int usuario_id FK "opcional, → auth_user"
        varchar150 identificador
        varchar20 telefono "opcional"
        varchar30 rol "opcional"
        varchar20 estado
        datetime fecha_creacion
        ip ip_origen "opcional"
    }
    perfiles_usuario {
        bigint id PK
        int usuario_id FK "→ auth_user"
        varchar20 telefono "opcional"
        varchar30 rol
        varchar20 estado
        datetime fecha_creacion
    }
    ventas {
        int id_venta PK
        int id_cliente "opcional"
        int id_usuario_cajero FK "→ auth_user"
        varchar40 origen_venta
        datetime fecha_venta
        decimal subtotal
        decimal descuento "opcional"
        decimal total_neto
        varchar30 medio_pago
        varchar30 estado_venta "opcional"
        bool stock_descontado
        varchar40 ref_caja UK "opcional"
        decimal efectivo_recibido "opcional"
        decimal costo_lineas
        decimal subtotal_lineas
        int num_lineas
    }
    detalles_venta {
        bigint id_detalle PK
        int venta_id FK "→ ventas"
        bigint producto_id FK "opcional, → productos"
        varchar120 nombre_producto
        decimal cantidad
        decimal precio_unitario
        decimal costo_unitario
        decimal subtotal
        jsonfield lotes_salida
    }
    lotes_productos {
        bigint id_lote PK
        bigint producto_id FK "→ productos"
        bigint proveedor_id FK "opcional, → proveedores"
        bigint pedido_id FK "opcional, → pedidos_proveedores"
        datetime fecha_ingreso
        date fecha_vencimiento "opcional"
        decimal cantidad_inicial
        decimal cantidad_disponible
        decimal costo_unitario
        varchar200 nota
    }
    mermas {
        bigint id_merma PK
        bigint producto_id FK "→ productos"
        bigint lote_id FK "opcional, → lotes_productos"
        datetime fecha
        varchar12 motivo
        decimal cantidad
        decimal costo_unitario
        int usuario_id FK "opcional, → auth_user"
        varchar200 nota
    }
    productos }o--|| categorias : "categoria"
    productos }o--o| proveedores : "proveedor"
    pedidos_proveedores }o--|| productos : "producto"
    pedidos_proveedores }o--|| proveedores : "proveedor"
    historial_mercados_proveedores }o--o| pedidos_proveedores : "pedido_origen"
    historial_mercados_proveedores }o--|| productos : "producto"
    historial_mercados_proveedores }o--|| proveedores : "proveedor"
    registros_login }o--o| auth_user : "usuario"
    perfiles_usuario |o--|| auth_user : "usuario"
    ventas }o--|| auth_user : "id_usuario_cajero"
    detalles_venta }o--|| ventas : "venta"
    detalles_venta }o--o| productos : "producto"
    lotes_productos }o--|| productos : "producto"
    lotes_productos }o--o| proveedores : "proveedor"
    lotes_productos }o--o| pedidos_proveedores : "pedido"
    mermas }o--|| productos : "producto"
    mermas }o--o| lotes_productos : "lote"
    mermas }o--o| auth_user : "usuario"
```
<!-- fin diagrama -->

## Qué guarda cada tabla

| Tabla | Para qué sirve |
|---|---|
| `auth_user` | Usuarios de Django: el personal que entra al panel (administradores, cajeros y bodegueros). La contraseña se guarda cifrada y no aparece en el diagrama. |
| `perfiles_usuario` | Un perfil por usuario (uno a uno) con el rol en la tienda (`admin`, `cajero`, `bodeguero`…) y su estado. |
| `registros_login` | Historial de inicios de sesión, exitosos y fallidos, para auditoría. Si el usuario se borra, el registro queda sin usuario. |
| `categorias` | Grupos de productos que se ven en la tienda (Frutas, Granos…). |
| `proveedores` | Proveedores y campesinos aliados, con NIT/RUT único y calificación. |
| `productos` | El catálogo: código de la hoja DATOS, costos del bulto y merma, precio de venta, oferta, stock actual y mínimo, unidad y **días en buen estado** (`vida_util_dias`), que propone la fecha de vencimiento de cada lote. Cada producto pertenece a una categoría y puede tener un proveedor habitual. |
| `pedidos_proveedores` | La planilla del mercado: cuánto se pide de cada producto por sede, cuánto llegó y cuánto se le paga al proveedor. |
| `historial_mercados_proveedores` | Copia del pedido de cada mercado (precio, cantidades, pagos) para comparar proveedores y precios entre mercados. |
| `clientes` | Clientes registrados. Las ventas los guardan en `ventas.id_cliente` como un número sin llave foránea (la venta de mostrador es «Consumidor final»). |
| `ventas` | Cada venta: cajero (`id_usuario_cajero`), canal, medio de pago, subtotal, descuento, total, estado (Completada, Pendiente o Anulada), si ya descontó el stock, el efectivo recibido y la referencia de la caja (`ref_caja`, única: evita que una venta enviada dos veces sin conexión se registre dos veces). |
| `detalles_venta` | Las líneas de cada venta: producto, cantidad, precio y costo del momento. Guardan el nombre del producto para que la venta no cambie si el producto se renombra, y en `lotes_salida` de qué lotes salió lo vendido. |
| `lotes_productos` | Cada entrada de mercancía con su fecha de vencimiento y lo que queda de ella. Puede venir de un pedido a proveedor. |
| `mermas` | Lo que se perdió (se venció, se dañó, se pasó de maduro…): producto, lote de donde salió, cantidad, costo, motivo y quién la registró. Alimenta el informe de mermas, el cierre del día y la sugerencia de qué pedir. |

## Cómo se relacionan los lotes, las ventas y las mermas

1. **Entra mercancía** (recepción de un pedido o «Entrada de mercancía» en Bodega): se crea un registro en `lotes_productos` con la cantidad y la fecha de vencimiento (y el pedido de origen, si lo hay). `productos.stock_actual` sube.
2. **Se vende** (Caja o Ventas): la venta crea sus `detalles_venta` y, al quedar *Completada*, las unidades salen primero del lote que vence antes (`lotes_productos.cantidad_disponible` baja) y `productos.stock_actual` baja. Cada línea anota en `lotes_salida` de qué lotes salió.
3. **Se anula la venta**: lo vendido regresa a los mismos lotes que dice `lotes_salida`.
4. **Se pierde mercancía** (merma): se registra en `mermas` con el motivo y su valor a costo, y sale del lote que vence primero (o del lote elegido).
5. **Se cuenta la bodega** (conteo físico): el stock queda igual a lo contado; si falta, la diferencia sale de los lotes que vencen primero.
