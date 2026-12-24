/**
 * ==============================================================================
 * CANASTA UNIVERSAL Y NOTIFICACIONES (principal/static/js/tienda/canasta.js)
 * Al Paso Frutería — Canasta en LocalStorage, pedido en vivo y envío por WhatsApp.
 *
 * Flujo del pedido:
 * 1. Cada cambio en la canasta sincroniza el pedido 'Pendiente' (POST /api/pedido-whatsapp/).
 * 2. Al pedir por WhatsApp se envía 'finalizar': el pedido queda guardado en el panel,
 *    la canasta se vacía y la siguiente compra crea un pedido NUEVO (no pisa el anterior).
 * 3. "Vaciar canasta" borra la canasta y el pedido pendiente que aún no se envió.
 * 4. Cada 15 s (solo con la pestaña visible) se consultan precios y disponibilidad
 *    (/api/catalogo-tiempo-real/) para actualizar tarjetas, canasta y favoritos.
 * ==============================================================================
 */

(function () {
    'use strict';

    const STORAGE_KEY = 'el_paso_frutas_cart';
    const ACTIVE_ORDER_KEY = 'el_paso_active_venta_id';
    // Número de la tienda (TIENDA_WHATSAPP en el .env); sin él la plantilla no dibuja el botón.
    const WHATSAPP_PHONE = (document.body.dataset.whatsapp || '').replace(/\D/g, '');
    const INTERVALO_CATALOGO_MS = 15000;
    const IMAGEN_RESPALDO = '/static/img/productos/default_fruta.jpg';

    let cart = [];
    let activeVentaId = null;
    let syncTimer = null;

    // ---------------------------------------------------------------------
    // Utilidades
    // ---------------------------------------------------------------------
    function escaparHtml(valor) {
        return String(valor ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function formatearCOP(valor) {
        return '$' + Math.round(Number(valor) || 0).toLocaleString('es-CO');
    }

    function leerAlmacen(clave, defecto) {
        try {
            const raw = localStorage.getItem(clave);
            return raw === null ? defecto : JSON.parse(raw);
        } catch (e) {
            return defecto;
        }
    }

    function getCsrfToken() {
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        if (match) return decodeURIComponent(match[1]);
        const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        return input ? input.value : '';
    }

    // ---------------------------------------------------------------------
    // Estado
    // ---------------------------------------------------------------------
    cart = leerAlmacen(STORAGE_KEY, []);
    if (!Array.isArray(cart)) cart = [];
    activeVentaId = parseInt(leerAlmacen(ACTIVE_ORDER_KEY, null), 10) || null;
    if (cart.length === 0) activeVentaId = null;

    function guardarPedidoActivo(id) {
        activeVentaId = id || null;
        try {
            if (activeVentaId) localStorage.setItem(ACTIVE_ORDER_KEY, String(activeVentaId));
            else localStorage.removeItem(ACTIVE_ORDER_KEY);
        } catch (e) { /* almacenamiento lleno o bloqueado */ }
        actualizarIndicadorPedidoActivo();
    }

    function saveCart(triggerServerSync = true) {
        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(cart));
        } catch (e) {
            console.error('Error guardando la canasta:', e);
        }
        updateCartUI();
        if (triggerServerSync) programarSincronizacionPedido();
    }

    function getCartCount() {
        return cart.reduce((total, item) => total + (item.cantidad || 1), 0);
    }

    function getCartTotal() {
        return cart.reduce((total, item) => total + (item.precio * (item.cantidad || 1)), 0);
    }

    // ---------------------------------------------------------------------
    // Notificaciones (toasts). nivel: 'success' (por defecto), 'info', 'warning' o 'error'.
    // clave (opcional): un toast nuevo con la misma clave reemplaza al anterior en vez de apilarse.
    // ---------------------------------------------------------------------
    window.showToast = function (mensaje, actionText, actionCallback, nivel, clave) {
        let container = document.getElementById('toastContainer');
        if (!container) {
            container = document.createElement('div');
            container.id = 'toastContainer';
            container.className = 'toast-container';
            document.body.appendChild(container);
        }
        if (clave) {
            container.querySelectorAll('.toast-alert').forEach(t => {
                if (t.dataset.clave === clave) t.remove();
            });
        }

        const tipo = ['error', 'warning', 'info'].includes(nivel) ? nivel : 'success';
        const icono = { success: '✓', info: 'i', warning: '!', error: '!' }[tipo];
        const conAccion = actionText && typeof actionCallback === 'function';

        const toast = document.createElement('div');
        toast.className = `toast-alert toast-alert--${tipo}`;
        if (clave) toast.dataset.clave = clave;
        toast.setAttribute('role', tipo === 'error' ? 'alert' : 'status');
        toast.innerHTML = `
            <div class="toast-icon">${icono}</div>
            <div class="toast-text">${escaparHtml(mensaje)}</div>
            ${conAccion ? `<button type="button" class="toast-action-btn">${escaparHtml(actionText)}</button>` : ''}
        `;

        const duracion = tipo === 'error' || tipo === 'warning' ? 6000 : 3500;
        const timer = setTimeout(() => quitar(), duracion);
        function quitar() {
            clearTimeout(timer);
            toast.classList.add('hiding');
            setTimeout(() => toast.remove(), 300);
        }

        if (conAccion) {
            toast.querySelector('.toast-action-btn').addEventListener('click', () => {
                actionCallback();
                quitar();
            });
        }
        container.appendChild(toast);
    };

    // ---------------------------------------------------------------------
    // Panel lateral de la canasta
    // ---------------------------------------------------------------------
    window.openCartDrawer = function () {
        document.querySelectorAll('.toast-alert:has(.toast-action-btn)').forEach(toast => toast.remove());
        document.getElementById('cartDrawer')?.classList.add('open');
        document.getElementById('cartOverlay')?.classList.add('open');
        renderCartItems();
    };

    window.closeCartDrawer = function () {
        document.getElementById('cartDrawer')?.classList.remove('open');
        document.getElementById('cartOverlay')?.classList.remove('open');
    };

    const paso = unidad => String(unidad).toLowerCase() === 'kg' ? 0.5 : 1;

    window.addToCart = function (producto) {
        if (!producto || !producto.id) return;

        const id = String(producto.id);
        const ficha = document.getElementById('producto-' + id);
        const stock = Number(ficha?.dataset.stock);
        const inicial = stock < 1 ? paso(producto.unidad) : 1;
        let item = cart.find(p => String(p.id) === id);
        if (ficha && (ficha.classList.contains('card-agotada') || (item?.cantidad || 0) + inicial > stock)) {
            window.showToast('No hay más existencias disponibles.');
            return;
        }
        if (item) {
            item.cantidad = (item.cantidad || 1) + inicial;
        } else {
            item = {
                id: id,
                nombre: producto.nombre || 'Fruta fresca',
                precio: parseFloat(producto.precio) || 0,
                unidad: producto.unidad || 'kg',
                imagen: producto.imagen || '',
                cantidad: inicial,
            };
            cart.push(item);
        }
        saveCart();

        // Varios clics seguidos actualizan una sola notificación con la cantidad total.
        const texto = item.cantidad > 1
            ? `${item.nombre}: ${item.cantidad} ${item.unidad} en tu canasta`
            : `¡${item.nombre} agregado a la canasta!`;
        window.showToast(texto, 'Ver canasta', () => window.openCartDrawer(), 'success', `canasta-${id}`);
    };

    window.changeCartQty = function (id, delta) {
        const idStr = String(id);
        const item = cart.find(p => String(p.id) === idStr);
        if (!item) return;
        const nueva = (item.cantidad || 1) + delta * paso(item.unidad);
        const stock = Number(document.getElementById('producto-' + idStr)?.dataset.stock);
        if (delta > 0 && nueva > stock) {
            window.showToast('No hay más existencias disponibles.');
            return;
        }
        item.cantidad = nueva;
        if (item.cantidad <= 0) cart = cart.filter(p => String(p.id) !== idStr);
        saveCart();
    };

    window.removeFromCart = function (id) {
        const idStr = String(id);
        cart = cart.filter(p => String(p.id) !== idStr);
        saveCart();
    };

    // Vacía la canasta e inicia un pedido nuevo (borra el pedido pendiente aún no enviado).
    window.vaciarCarrito = async function () {
        if (cart.length === 0) return;
        if (!window.confirm('¿Deseas vaciar tu canasta e iniciar un nuevo pedido?')) return;

        const pedidoAnterior = activeVentaId;
        cart = [];
        saveCart(false);
        guardarPedidoActivo(null);

        if (pedidoAnterior) {
            try {
                await enviarPedido({ id_venta: pedidoAnterior, total: 0, items: [] });
            } catch (e) { /* sin conexión: el pedido pendiente queda para el personal */ }
        }
        window.showToast('Canasta vaciada. Lista para un nuevo pedido.', null, null, 'info');
    };

    function renderCartItems() {
        const list = document.getElementById('cartItemsList');
        if (!list) return;

        const emptyMsg = document.getElementById('cartEmptyMessage');
        const totalAmount = document.getElementById('cartTotalAmount');
        const btnWhatsapp = document.getElementById('btnSendWhatsapp');
        const btnVaciar = document.getElementById('btnClearCart');
        const vacia = cart.length === 0;

        list.innerHTML = '';
        emptyMsg?.classList.toggle('oculto', !vacia);
        btnVaciar?.classList.toggle('oculto', vacia);
        if (totalAmount) totalAmount.textContent = formatearCOP(getCartTotal());
        if (btnWhatsapp) {
            btnWhatsapp.classList.toggle('disabled', vacia);
            btnWhatsapp.disabled = vacia;
        }

        cart.forEach(item => {
            const subtotal = item.precio * (item.cantidad || 1);
            // El id va dentro de un onclick: solo se permiten letras, números y guiones.
            const idSeguro = String(item.id).replace(/[^\w-]/g, '');
            const imagen = escaparHtml(item.imagen || IMAGEN_RESPALDO);

            const itemDiv = document.createElement('div');
            itemDiv.className = 'cart-item';
            itemDiv.innerHTML = `
                <div class="cart-item-visual">
                    <img src="${imagen}" alt="${escaparHtml(item.nombre)}" onerror="this.onerror=null;this.src='${IMAGEN_RESPALDO}';">
                </div>
                <div class="cart-item-details">
                    <div class="cart-item-title">${escaparHtml(item.nombre)}</div>
                    <div class="cart-item-unit">${formatearCOP(item.precio)} / ${escaparHtml(item.unidad || 'kg')}</div>
                </div>
                <div class="cart-item-controls">
                    <button type="button" class="qty-btn" aria-label="Quitar ${paso(item.unidad)} ${escaparHtml(item.unidad)}" onclick="window.changeCartQty('${idSeguro}', -1)">-</button>
                    <span class="qty-val">${item.cantidad || 1}</span>
                    <button type="button" class="qty-btn" aria-label="Agregar ${paso(item.unidad)} ${escaparHtml(item.unidad)}" onclick="window.changeCartQty('${idSeguro}', 1)">+</button>
                </div>
                <div class="cart-item-subtotal">${formatearCOP(subtotal)}</div>
                <button type="button" class="cart-item-remove" onclick="window.removeFromCart('${idSeguro}')" title="Quitar" aria-label="Quitar de la canasta">✕</button>
            `;
            list.appendChild(itemDiv);
        });
    }

    function updateCartUI() {
        const count = getCartCount();
        const total = getCartTotal();

        const badge = document.getElementById('cartBadge');
        if (badge) badge.textContent = count;
        document.dispatchEvent(new CustomEvent('canasta:actualizada', {
            detail: { total, cantidades: new Map(cart.map(i => [String(i.id), i.cantidad])) },
        }));

        // Barra inferior fija en celulares
        const mobileBar = document.getElementById('mobileCartBar');
        if (mobileBar) {
            mobileBar.classList.toggle('visible', count > 0);
            document.body.classList.toggle('has-mobile-cart', count > 0);
            const mobileCount = document.getElementById('mobileCartCount');
            const mobileTotal = document.getElementById('mobileCartTotal');
            if (mobileCount) mobileCount.textContent = count;
            if (mobileTotal) mobileTotal.textContent = formatearCOP(total);
        }

        renderCartItems();
    }

    function actualizarIndicadorPedidoActivo() {
        const header = document.querySelector('.cart-drawer-header h3');
        if (!header) return;
        let badge = document.getElementById('cartLiveOrderBadge');
        if (activeVentaId && cart.length > 0) {
            if (!badge) {
                badge = document.createElement('span');
                badge.id = 'cartLiveOrderBadge';
                badge.className = 'cart-live-badge';
                header.appendChild(badge);
            }
            badge.textContent = `Pedido #VTA-${activeVentaId} en vivo`;
        } else if (badge) {
            badge.remove();
        }
    }

    // ---------------------------------------------------------------------
    // Sincronización del pedido con el servidor
    // ---------------------------------------------------------------------
    async function enviarPedido(cuerpo) {
        const resp = await fetch('/api/pedido-whatsapp/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify(cuerpo),
        });
        if (!resp.ok) return null;
        return resp.json();
    }

    function programarSincronizacionPedido() {
        if (syncTimer) clearTimeout(syncTimer);
        syncTimer = setTimeout(() => sincronizarPedidoConServidor(), 250);
    }

    // Una sola petición a la vez: con la red lenta, dos envíos sin número de pedido creaban
    // dos pedidos «Pendiente» para la misma canasta.
    let syncEnCurso = null;

    async function sincronizarPedidoConServidor(finalizar = false) {
        if (syncTimer) {
            clearTimeout(syncTimer);
            syncTimer = null;
        }
        while (syncEnCurso) {
            try { await syncEnCurso; } catch (e) { /* se reintenta abajo */ }
        }
        if (cart.length === 0 && !activeVentaId) return null;
        syncEnCurso = enviarCanasta(finalizar);
        try {
            return await syncEnCurso;
        } finally {
            syncEnCurso = null;
        }
    }

    async function enviarCanasta(finalizar) {
        try {
            const data = await enviarPedido({
                id_venta: activeVentaId,
                total: Math.round(getCartTotal()),
                items: cart.map(({ id, cantidad }) => ({ id, cantidad })),
                finalizar: Boolean(finalizar),
            });
            if (data && data.ok) {
                if (data.eliminada || cart.length === 0 || data.finalizado) {
                    guardarPedidoActivo(null);
                } else if (data.id_venta) {
                    guardarPedidoActivo(data.id_venta);
                }
                return data;
            }
        } catch (e) {
            // Sin conexión: se reintenta con el próximo cambio de la canasta.
        }
        return null;
    }

    // ---------------------------------------------------------------------
    // Precios y disponibilidad en vivo (tarjetas del catálogo, canasta y favoritos)
    // ---------------------------------------------------------------------
    function actualizarTarjeta(card, p) {
        const agotado = Boolean(p.agotado);
        card.dataset.precio = p.precio_efectivo;
        card.dataset.stock = p.stock_actual;
        card.dataset.oferta = p.en_oferta ? '1' : '0';
        const etiqueta = card.querySelector('.descuento');
        if (etiqueta) etiqueta.textContent = '-' + p.porcentaje_descuento + '%';
        const favorito = card.querySelector('.btn-card-fav');
        if (favorito) favorito.dataset.precio = p.precio_efectivo;
        card.classList.toggle('card-agotada', agotado);

        const priceVal = card.querySelector('.price-val');
        if (priceVal) {
            priceVal.textContent = formatearCOP(p.precio_efectivo);
            priceVal.classList.toggle('price-val-oferta', Boolean(p.en_oferta));
        }
        const precioAnterior = card.querySelector('.price-old');
        if (precioAnterior) {
            precioAnterior.textContent = formatearCOP(p.precio_regular);
            precioAnterior.classList.toggle('oculto', !p.en_oferta);
        }

        const addBtn = card.querySelector('.add-btn');
        if (addBtn) {
            addBtn.disabled = agotado;
            addBtn.classList.toggle('add-btn-disabled', agotado);
            addBtn.textContent = agotado ? '✕' : '＋';
            addBtn.setAttribute('aria-label', agotado ? p.nombre + ' agotado' : 'Añadir ' + p.nombre);
            addBtn.title = agotado ? 'Producto agotado temporalmente' : `Añadir ${p.nombre}`;
        }
    }

    async function sincronizarCatalogoClientesTiempoReal() {
        if (document.hidden) return;
        try {
            const resp = await fetch('/api/catalogo-tiempo-real/', {
                headers: { 'Accept': 'application/json' },
                cache: 'no-store',
            });
            if (!resp.ok) return;
            const data = await resp.json();
            if (!data || !data.ok || !Array.isArray(data.productos_resumen)) return;

            const porId = new Map(data.productos_resumen.map(p => [String(p.id), p]));

            document.querySelectorAll('.fruit-card[data-id]').forEach(card => {
                const p = porId.get(String(card.dataset.id));
                if (p) actualizarTarjeta(card, p);
                else card.remove();
            });

            // Canasta: precios nuevos y retiro de productos agotados u ocultos.
            let cambio = false;
            const retirados = [];
            const ajustados = [];
            cart = cart.filter(item => {
                const p = porId.get(String(item.id));
                if (!p || p.agotado) {
                    retirados.push(item.nombre);
                    cambio = true;
                    return false;
                }
                // Si quedan menos existencias de las que hay en la canasta, se ajusta a lo disponible.
                const disponible = Number(p.stock_actual);
                if (Number.isFinite(disponible) && disponible > 0 && item.cantidad > disponible) {
                    const p1 = paso(item.unidad);
                    item.cantidad = Math.max(p1 === 1 ? Math.floor(disponible) : Math.round(disponible * 1000) / 1000, 0);
                    ajustados.push(item.nombre);
                    cambio = true;
                    if (item.cantidad <= 0) return false;
                }
                const nuevoPrecio = Number(p.precio_efectivo) || 0;
                if (nuevoPrecio > 0 && Math.round(item.precio) !== Math.round(nuevoPrecio)) {
                    item.precio = nuevoPrecio;
                    item.nombre = p.nombre;
                    cambio = true;
                }
                return true;
            });
            if (cambio) saveCart(true);
            if (retirados.length) {
                window.showToast(`Se quitó de tu canasta (agotado): ${retirados.join(', ')}`, null, null, 'warning');
            } else if (ajustados.length) {
                window.showToast(`Quedan menos existencias: se ajustó la cantidad de ${ajustados.join(', ')}`, null, null, 'warning');
            }

            // Si el personal ya completó, anuló o eliminó el pedido, la canasta inicia uno nuevo.
            if (activeVentaId && data.pedido_activo_existe === false) {
                guardarPedidoActivo(null);
            }

            // Favoritos y otras vistas escuchan este evento para actualizar sus precios.
            document.dispatchEvent(new CustomEvent('catalogo:actualizado', { detail: porId }));
        } catch (e) {
            // Silencioso ante fallos de red
        }
    }

    // Varias pestañas abiertas del mismo navegador comparten la canasta.
    window.addEventListener('storage', (e) => {
        if (e.key === STORAGE_KEY) {
            cart = leerAlmacen(STORAGE_KEY, []);
            if (!Array.isArray(cart)) cart = [];
            updateCartUI();
        } else if (e.key === ACTIVE_ORDER_KEY) {
            activeVentaId = parseInt(e.newValue, 10) || null;
            actualizarIndicadorPedidoActivo();
        }
    });

    // ---------------------------------------------------------------------
    // Envío por WhatsApp
    // ---------------------------------------------------------------------
    function mensajeWhatsapp(idPedido) {
        const ref = idPedido ? ` (Pedido #VTA-${idPedido})` : '';
        const lineas = [`¡Hola, Al Paso Frutería! Deseo confirmar mi pedido${ref}:`, ''];
        cart.forEach((item, index) => {
            const sub = formatearCOP(item.precio * (item.cantidad || 1));
            lineas.push(`${index + 1}. ${item.nombre} x ${item.cantidad} ${item.unidad || 'kg'} — ${sub}`);
        });
        lineas.push('', `Total estimado: ${formatearCOP(getCartTotal())} COP`);
        lineas.push('¿Tienen disponibilidad para envío hoy? ¡Gracias!');
        return lineas.join('\n');
    }

    function setupWhatsappCheckout() {
        const btn = document.getElementById('btnSendWhatsapp');
        if (!btn) return;

        btn.addEventListener('click', async () => {
            if (cart.length === 0 || btn.disabled) return;
            btn.disabled = true;

            try {
                // Normalmente el pedido ya existe (se sincroniza 250 ms después de cada cambio).
                // Solo se espera al servidor si todavía no tiene número.
                if (!activeVentaId) await sincronizarPedidoConServidor();
                const idPedido = activeVentaId;

                // Se abre WhatsApp de inmediato para que el navegador no bloquee la ventana.
                const url = `https://wa.me/${WHATSAPP_PHONE}?text=${encodeURIComponent(mensajeWhatsapp(idPedido))}`;
                window.open(url, '_blank', 'noopener');

                // Confirma el pedido en el servidor y deja la canasta lista para uno nuevo.
                const confirmado = await sincronizarPedidoConServidor(true);
                if (!confirmado?.finalizado) {
                    window.showToast('No se pudo confirmar el pedido. Conservamos tu canasta.', null, null, 'warning');
                    return;
                }
                cart = [];
                saveCart(false);
                guardarPedidoActivo(null);
                window.closeCartDrawer();
                window.showToast(
                    idPedido
                        ? `¡Pedido #VTA-${idPedido} registrado! Envía el mensaje en WhatsApp para completar tu pedido.`
                        : '¡Pedido registrado! Envía el mensaje en WhatsApp para completar tu pedido.'
                );
            } finally {
                renderCartItems();
            }
        });
    }

    // ---------------------------------------------------------------------
    // Inicialización
    // ---------------------------------------------------------------------
    document.addEventListener('DOMContentLoaded', () => {
        updateCartUI();
        actualizarIndicadorPedidoActivo();
        setupWhatsappCheckout();

        sincronizarCatalogoClientesTiempoReal();
        setInterval(sincronizarCatalogoClientesTiempoReal, INTERVALO_CATALOGO_MS);
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) sincronizarCatalogoClientesTiempoReal();
        });

        document.getElementById('cartToggleBtn')?.addEventListener('click', (e) => {
            e.preventDefault();
            window.openCartDrawer();
        });
        document.getElementById('closeCartBtn')?.addEventListener('click', window.closeCartDrawer);
        document.getElementById('cartOverlay')?.addEventListener('click', window.closeCartDrawer);
        document.getElementById('btnClearCart')?.addEventListener('click', window.vaciarCarrito);
        document.getElementById('mobileCartBar')?.addEventListener('click', window.openCartDrawer);

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') window.closeCartDrawer();
        });

        // Botón "+" de cualquier tarjeta de producto (.fruit-card con data-id, data-nombre y data-precio)
        document.addEventListener('click', (e) => {
            const btn = e.target.closest('.add-btn');
            if (!btn || btn.disabled || btn.classList.contains('add-btn-disabled')) return;
            const card = btn.closest('.fruit-card');
            if (!card) return;
            e.preventDefault();
            window.addToCart({
                id: card.dataset.id,
                nombre: card.dataset.nombre || card.querySelector('h3')?.textContent.trim(),
                precio: parseFloat(card.dataset.precio) || 0,
                unidad: card.dataset.unidad || 'kg',
                imagen: card.querySelector('img')?.getAttribute('src') || '',
            });
        });
    });
})();
