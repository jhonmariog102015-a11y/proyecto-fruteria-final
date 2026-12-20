# Manual de usuario — Panel de Al Paso Frutería

Este manual es para el personal de la tienda: cajeros, bodegueros y administradores. Explica cómo usar el panel día a día, sin términos técnicos.

> Las imágenes se tomaron con datos de prueba (productos y usuarios inventados). En su equipo verá sus propios productos.

## Contenido

1. [Entrar al panel](#1-entrar-al-panel)
2. [Resumen y «Necesita atención»](#2-resumen-y-necesita-atención)
3. [Caja: cobrar en el mostrador](#3-caja-cobrar-en-el-mostrador)
4. [Ventas](#4-ventas)
5. [Inventario](#5-inventario)
6. [Bodega](#6-bodega)
7. [Proveedores y recepción de pedidos](#7-proveedores-y-recepción-de-pedidos)
8. [Cierre del día](#8-cierre-del-día)
9. [Usuarios y roles](#9-usuarios-y-roles)
10. [Copias de seguridad](#10-copias-de-seguridad)
11. [Preguntas frecuentes](#11-preguntas-frecuentes)
12. [Si algo sale mal](#12-si-algo-sale-mal)

---

## 1. Entrar al panel

1. Abra la página de la tienda y vaya a **Iniciar sesión** (o directamente a `/accounts/login/`).
2. Escriba su **usuario o correo** y su **contraseña**, y pulse **Iniciar Sesión**.
3. El personal entra directo al panel. Si escribe mal la contraseña 5 veces seguidas, el sistema lo hace esperar 15 minutos antes de dejarlo intentar de nuevo.

![Pantalla de inicio de sesión](img/login.png)

* **¿Olvidó la contraseña?** Use «¿Olvidaste tu contraseña?». Si la tienda no tiene correo configurado, pídale al administrador un **enlace de recuperación** (lo genera en *Usuarios*); sirve una sola vez y vence en 1 hora.
* **Para salir**, use el botón de la puerta, abajo a la izquierda, junto a su nombre. Al cerrar el navegador la sesión también se cierra.

## 2. Resumen y «Necesita atención»

Es la primera pantalla. Arriba se elige el período: **Hoy, Este mes, Este año o Todo**.

![Resumen del panel](img/panel_resumen.png)

* **Necesita atención:** tarjetas con lo que hay que resolver hoy. Al tocar una, el panel lo lleva a la lista correspondiente:
  * *Productos agotados* y *Con stock bajo* → Inventario.
  * *Pedidos por recibir* → Proveedores.
  * *Ventas pendientes* → Ventas.
  * *Precios que cambiaron* → Inventario (recuerde cambiar los habladores).
  * *Lotes vencidos o por vencer* (rojo) y *Lotes que vencen pronto* (amarillo) → Bodega.
* **Indicadores:** ventas, ganancia neta, ticket promedio y costo de lo vendido, comparados con el período anterior.
* **Gráficas:** ventas y ganancia de los últimos 30 días y los productos que más ganancia dejan.
* El panel se **actualiza solo cada 10 segundos** (arriba a la derecha dice «En tiempo real»). No hace falta recargar la página para ver una venta nueva.

## 3. Caja: cobrar en el mostrador

Menú **Caja**. En cualquier parte del panel, la tecla **F2** lleva al buscador de la caja.

![Caja con una venta en curso](img/caja_venta.png)

### Paso a paso

1. **Agregue los productos**, de cualquiera de estas formas:
   * Escriba parte del nombre (por ejemplo «mang») y pulse **Enter**, o elija con las flechas y Enter.
   * Escriba el **código** del producto y pulse Enter.
   * Pase el **lector de código de barras**: el lector escribe el código y pulsa Enter solo; el producto se agrega de una vez.
   * Toque uno de los botones de **Los más vendidos**.
2. **Productos por peso** (kg o lb): al agregarlos, el cursor queda en la cantidad; escriba el peso (por ejemplo `1,5`) y pulse Enter para volver al buscador.
3. Ajuste cantidades con **−** y **+** o escribiéndolas. La **✕** quita el producto.
4. Si hay rebaja, escríbala en **Descuento** (en pesos).
5. Elija el **medio de pago**: Efectivo, Nequi, Daviplata, Tarjeta o Transferencia.
6. En **efectivo**, escriba lo que entregó el cliente en **Recibido** o use los botones de billetes (**Exacto, $10.000, $20.000…**; se suman si toca varios). La caja muestra el **Cambio**. Si el dinero no alcanza, el botón Cobrar no se deja usar.
7. Pulse **Cobrar**. Aparece el recuadro verde con el número de la venta y el cambio que debe devolver.
8. **Imprimir recibo** abre el ticket. **Nueva venta** deja la caja lista para el siguiente cliente.

![Venta cobrada](img/caja_cobrada.png)

Los precios siempre salen del sistema: aunque alguien cambie algo en la pantalla, se cobra el precio registrado. Si se vende más de lo que figura en inventario, la venta se registra igual y aparece un aviso para revisar el stock.

### En celular o tablet

La caja también se puede usar en un celular o tablet: el menú se abre con el botón de las tres rayas, arriba a la izquierda, y la venta en curso queda debajo de los productos.

<img src="img/caja_celular.png" alt="Caja en un celular" width="300">

### Lector de código de barras

* Funciona cualquier lector USB que «escriba» como un teclado.
* El código del producto en el sistema debe ser **igual** al del código de barras (por ejemplo `7701234567890`).
* Si el código no existe, la caja dice **«No hay ningún producto con el código …»** y no agrega nada. Revise el código del producto en Inventario.

### Balanza (etiquetas con peso o precio)

Las balanzas imprimen etiquetas que empiezan por **2** (13 números). La caja las entiende solas:

* Los números 2 a 6 son el **PLU** (el código del producto en la balanza).
* Los números 7 a 12 son el **peso en gramos** o el **precio**, según cómo esté configurada la tienda.
* Si la etiqueta se leyó mal (el último número de control no cuadra), la caja avisa y no agrega nada: pase la etiqueta otra vez.

> **Importante:** para que una etiqueta de balanza encuentre su producto, el producto necesita un **código numérico igual al PLU de la balanza**. Por ejemplo, si en la balanza el tomate es el PLU `00123`, en Inventario el código del tomate debe ser `123` (o `00123`). Los códigos con letras, como `P08` o `A16`, sirven para el lector de barras y para buscar, pero no para la balanza.

### Ticket de 58 u 80 mm

* Arriba de la caja, en **Ticket**, elija el ancho del papel de su impresora: **58 mm** u **80 mm**. El equipo lo recuerda.
* Al imprimir, elija la impresora de tickets y los márgenes «Ninguno». También puede **guardar el ticket como PDF**.
* **Imprimir al cobrar:** si marca esta casilla, el ticket se abre para imprimir apenas se cobra cada venta. Si el navegador bloquea la ventana, permita las ventanas emergentes para esta página.

![Ticket de 58 mm](img/recibo_58mm.png)

### Sin conexión: «ventas por enviar»

Si se cae internet o el servidor no responde justo al cobrar:

1. La caja muestra **«Sin conexión: la venta quedó guardada en este equipo y se enviará sola»**. Entregue el producto y el cambio normalmente y siga con el siguiente cliente.
2. Arriba aparece **«N ventas por enviar»** (y un número junto a *Caja* en el menú).
3. El equipo reintenta **cada 20 segundos** y apenas vuelve la conexión. Las ventas se envían en orden y **nunca se registran dos veces**, aunque se reintente muchas veces. Se registran con la hora en que se cobraron.
4. Si una venta guardada no se puede registrar (por ejemplo, porque borraron uno de sus productos), queda marcada en rojo con el motivo en la lista **Ventas guardadas en este equipo**. Puede corregir el problema y usar **Enviar ahora**, o **Descartar** la venta (pide confirmación y no se puede deshacer).

![Venta guardada sin conexión](img/caja_sin_conexion.png)

> **No borre los datos del navegador** ni cambie de equipo mientras haya ventas por enviar: están guardadas solo en ese computador. El recibo de esas ventas se puede imprimir después, desde *Ventas*, cuando ya se hayan enviado.

## 4. Ventas

Menú **Ventas**: indicadores del período, cómo pagan los clientes y el **historial de ventas**.

![Historial de ventas](img/ventas.png)

* Filtre por estado: **Todas, Completadas, Pendientes, Anuladas**.
* **+ Nueva venta** registra una venta a mano (por ejemplo un pedido por WhatsApp).
* **Recibo** abre el ticket de cualquier venta para reimprimirlo.
* **Editar** permite cambiar productos, cantidades, descuento, medio de pago y estado.
* **Anular una venta:** en *Editar*, cambie el estado a **Anulada** y guarde. El stock de esos productos vuelve a la bodega (a los mismos lotes) y la venta deja de sumar en los totales.
* Una venta **Pendiente** no descuenta stock hasta que se marque como **Completada**.
* **Eliminar** (solo administradores) borra la venta y devuelve el stock. Es preferible anular, para que quede el historial.
* **Descargar Excel (CSV)** baja el historial completo.

## 5. Inventario

Menú **Inventario**: todos los productos con su stock, costo, precio y margen.

![Inventario](img/inventario.png)

* **Buscar:** escriba nombre o código (la tecla **/** lleva al buscador). Enter filtra la tabla.
* **Filtros:** Fruver, Granos, Empaques, Precio cambió, En oferta, Stock bajo, Agotados.
* **+ Nuevo producto:** nombre, categoría, código, costo del bulto, medida y merma del bulto, factor de utilidad, precio, unidad (kg, lb, und…), stock mínimo y **Días en buen estado**.
* **Editar:** el mismo formulario para un producto existente.
* **Días en buen estado:** cuántos días dura el producto desde que llega. Con este dato el sistema **propone la fecha de vencimiento** de cada lote que entra. Póngalo en 0 si el producto no vence (por ejemplo, empaques).

![Editar un producto](img/inventario_editar.png)

* **Precio de venta:** se calcula desde el costo del bulto descontando la merma y redondeando a $100. Si cambia, el producto aparece en *Precios que cambiaron*.
* **Imprimir habladores:** el botón de arriba abre las etiquetas de precio (3 × 3 por hoja carta) de los productos cuyo precio cambió, listas para imprimir y poner en la vitrina.
* **Descargar Excel (CSV)** baja el inventario completo.

## 6. Bodega

Menú **Bodega**: vencimientos por lote, qué pedir y mermas.

### Colores de vencimiento

* **Rojo:** el lote ya venció o vence hoy o mañana. Hay que venderlo ya o darlo de baja.
* **Amarillo:** vence en los próximos días (3 o menos). Conviene ponerlo en oferta.
* **Al día:** todavía tiene tiempo.

Las ventas y mermas **salen primero del lote que vence antes**.

![Lotes por vencer](img/bodega_vencimientos.png)

### Acciones

* **+ Entrada de mercancía:** elija el producto, la cantidad que llegó, la **fecha de vencimiento** (se propone sola con los días en buen estado) y, si quiere, el costo. Crea un lote nuevo y suma al stock.
* **Registrar merma:** producto, cantidad perdida, **motivo** (se venció, golpeado o dañado, se pasó de maduro, pérdida o robo, consumo interno o muestra, otro) y, si quiere, de qué lote sale.
* **Conteo físico:** escriba lo que contó en la bodega; el sistema deja el stock igual a lo contado. Si contó **menos**, la diferencia sale del lote que vence primero y queda como **merma** con motivo *Faltante en el conteo físico* (aparece en el informe de Mermas). Si contó **más**, el sobrante entra como un lote nuevo.
* En cada lote de la tabla:
  * **Merma:** registra una pérdida de ese lote.
  * **Cambiar fecha:** corrige la fecha de vencimiento (déjela vacía si el lote no vence).
  * **Dar de baja:** saca todo lo que queda del lote como merma por vencimiento (pide confirmación).

### Qué pedir

Pestaña **Qué pedir**: sugiere cuánto pedir según lo que se vende cada día de la semana, la merma, lo que ya viene en camino y el stock mínimo. Lo vencido no cuenta como stock.

* Elija cuántos **días de ventas** mirar (7, 14 o 30) y para cuántos **días** quiere tener mercancía.
* **Copiar lista** copia el pedido agrupado por proveedor, listo para **pegar en WhatsApp**.

### Mermas

Pestaña **Mermas**: lo que se perdió en 7, 14 o 30 días, valorado a costo, por motivo y por producto, con las mermas recientes.

![Mermas](img/bodega_mermas.png)

## 7. Proveedores y recepción de pedidos

Menú **Proveedores**, con tres pestañas: **Pedido del día**, **Pagos a proveedores** y **Directorio**.

* **Pedido del día:** la planilla del mercado. Con **+ Registrar pedido** se anota cuántos bultos se piden de cada producto por sede (Tibasosa, Nobsa, Firavitoba, Aquitania, La 14, La 18, Santa Rosa).
* **Recibir la mercancía** (en la misma planilla): cuando llega el pedido, escriba los **bultos que llegaron**, revise la **fecha en que vence el lote** (se propone con los días en buen estado del producto) y pulse **Recibir**. El sistema suma al inventario lo útil de cada bulto (descontando la merma) y crea el lote con esa fecha de vencimiento, que luego se ve en Bodega. El **costo del producto** se actualiza en ese momento (al recibir), no al anotar el pedido: así un pedido que todavía no llega no cambia el valor del inventario ni las ganancias.
* **Orden de pedido (imprimir / WhatsApp):** hoja imprimible del pedido, general o por proveedor, con botón para enviarla por WhatsApp.
* **Iniciar nuevo día de mercado** limpia la planilla para el siguiente mercado.
* **Pagos a proveedores:** cuánto se le debe a cada uno en este mercado y en el anterior, y los abonos.
* **Directorio:** datos de cada proveedor (NIT, contacto, teléfono, estado). **+ Nuevo proveedor** agrega uno.

## 8. Cierre del día

Desde **Caja → Cierre del día** o **Ventas → Cierre del día**.

![Cierre del día](img/cierre_dia.png)

* Muestra lo **vendido** (neto, bruto y descuentos), el número de ventas y el ticket promedio, el **efectivo esperado** en la caja, la ganancia, las ventas **por medio de pago** y **por cajero**, los productos vendidos, las **anuladas**, las **pendientes** y las **mermas** del día.
* Cambie de día con **‹ Día anterior / Día siguiente ›** o eligiendo la fecha.
* **Descargar Excel:** archivo `cierre_AAAA-MM-DD.xlsx` con las hojas *Resumen, Ventas, Productos, Anuladas y Mermas*.
* **Guardar PDF / Imprimir:** abre el cuadro de impresión en tamaño A4. En «Destino» elija **Guardar como PDF** para guardarlo en el equipo, o su impresora para imprimirlo. Abajo queda el espacio para la firma de quien entrega la caja.

**Para cuadrar la caja:** compare el *Efectivo esperado* con lo que hay en el cajón (más la base con la que se abrió). Si hay ventas por enviar en algún equipo, espere a que se envíen antes de cerrar.

## 9. Usuarios y roles

Menú **Usuarios** (solo administradores).

| Rol | Qué puede hacer |
|---|---|
| **Super Admin** (superusuario) | Todo lo del administrador, más la administración técnica (`/admin/`). Solo otro superusuario puede editar, desactivar, borrar o generar un enlace de clave para su cuenta. Se crea con `manage.py createsuperuser` o desde `/admin/`, nunca desde el panel. |
| **Administrador** | Todo el panel: usuarios, eliminar productos, categorías y ventas, cambiar precios. No entra a `/admin/`, no maneja copias de seguridad ni puede tocar cuentas de superusuario. |
| **Bodeguero** | Bodega (entradas, mermas, conteos, lotes), pedidos a proveedores y recepción de mercancía, caja y ventas nuevas. Ve el inventario, pero no crea ni edita productos ni precios. |
| **Cajero** | Caja y ventas nuevas. Consulta el inventario (sin costos) y el cierre del día, sin cambiar nada. No ve la sección Bodega ni los pagos a proveedores. |

Reglas comunes a cajero y bodeguero:

* **Descuentos:** como máximo el **10 %** de la venta (el administrador no tiene tope; el porcentaje se cambia con `DESCUENTO_MAXIMO_PERSONAL_PCT`).
* **Ventas ya registradas:** solo un administrador las edita, anula o elimina. Si un cliente devuelve algo, avise al administrador.
* **Productos, precios, costos y categorías:** solo el administrador los crea o los cambia.

* **+ Nuevo usuario:** nombre, usuario, correo, rol y contraseña (mínimo 8 caracteres, que no sea fácil de adivinar).
* **Editar:** cambiar datos, rol o desactivar la cuenta. Un usuario desactivado no puede entrar, pero sus ventas se conservan.
* **Enlace de clave:** genera un enlace de un solo uso (vence en 1 hora) para que la persona ponga una contraseña nueva. Entréguelo en persona o por un medio seguro.

## 10. Copias de seguridad

Menú **Copias de seguridad** (solo superusuarios: una copia lleva todos los usuarios con sus contraseñas cifradas). Todas las copias van **cifradas**: sin la clave no se pueden abrir, y si se pierde la clave **no hay forma de recuperarla**.

* **Descargar una copia:** escriba una clave (y guárdela en un lugar seguro) y descargue el archivo. Guárdelo fuera de este computador (memoria USB, nube).
* **Crear copia en el servidor:** guarda una copia en la carpeta de respaldos del equipo (y en la nube si está configurada).
* **Restaurar una copia:** suba el archivo y escriba su clave. Primero verá qué contiene; **nada cambia hasta que confirme**. Antes de restaurar, el sistema guarda una copia de lo que hay ahora.
* Se recomienda una copia automática diaria (el técnico la programa en Windows).

## 11. Preguntas frecuentes

**¿Por qué el producto no aparece en la tienda en línea?**
Los productos sin precio o del tipo *Empaques* no se muestran en la tienda. Revise el precio y el tipo en Inventario.

**Vendí algo que figuraba agotado, ¿qué hago?**
La venta queda registrada. Haga un **Conteo físico** en Bodega para dejar el stock como está realmente.

**¿Cómo corrijo una venta mal cobrada?**
En *Ventas*, **Editar** la venta (o anularla y cobrarla de nuevo en la caja). El stock se ajusta solo.

**La etiqueta de la balanza dice «No hay ningún producto con el código 00123».**
El producto no tiene un código numérico igual al PLU de la balanza. Edítelo en Inventario y ponga ese número como código.

**¿Puedo usar la caja en dos computadores al mismo tiempo?**
Sí. Cada equipo guarda sus propias ventas por enviar y todas llegan al mismo sistema.

**¿Por qué el ticket sale cortado o muy pequeño?**
Revise que el ancho elegido en la caja (58 u 80 mm) sea el de su papel, y que en el cuadro de impresión los márgenes estén en «Ninguno» y la escala en 100 %.

**¿Qué significan los colores rojo y amarillo de Bodega?**
Rojo: vencido o vence hoy o mañana. Amarillo: vence en los próximos 3 días.

## 12. Si algo sale mal

| Lo que pasa | Qué hacer |
|---|---|
| Arriba a la derecha dice **«Sin conexión»** | Revise internet o que el computador del servidor esté encendido. La caja sigue cobrando y guarda las ventas para enviarlas después. |
| Dice **«Sesión expirada — recarga la página»** | Recargue la página (F5) e inicie sesión de nuevo. Las ventas por enviar no se pierden. |
| **«N ventas por enviar»** no baja | Revise la conexión y pulse **Enviar ahora** en la lista. Si una venta aparece en rojo, lea el motivo: corríjalo o descártela. |
| No deja **iniciar sesión** | Revise mayúsculas y el usuario. Tras 5 intentos fallidos espere 15 minutos. Si no recuerda la contraseña, pida un enlace de clave al administrador. |
| El lector de barras **no agrega nada** | Haga clic en el buscador de la caja (o pulse F2) antes de pasar el lector. Revise que el código del producto sea igual al del código de barras. |
| El **ticket no se imprime** al cobrar | Permita las ventanas emergentes para esta página en el navegador, o use **Imprimir recibo**. |
| Un número del panel **no cuadra** | Espere unos segundos (el panel se actualiza solo) o recargue la página. Si sigue mal, haga un **conteo físico** del producto en Bodega. |
| Aparece la página de error **«Interrupción en la cosecha»** (error 500) | Anote qué estaba haciendo y la hora, y avise al administrador. No repita la acción varias veces. |
| Se borró algo por error | El administrador puede **restaurar una copia de seguridad** (se pierde lo hecho después de esa copia). |
