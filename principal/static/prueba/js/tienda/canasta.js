/**
 * ==============================================================================
 * CANASTA — DISEÑO DE PRUEBA (principal/static/prueba/js/tienda/canasta.js)
 * Copia adaptada de js/tienda/canasta.js (la oficial no cambia). Novedades:
 *   - Cantidades por medias: kg y lb suben/bajan de 0,5 en 0,5; unidades de 1 en 1.
 *   - Datos de entrega (nombre, domicilio o recoger, dirección, notas) que viajan en el
 *     mensaje de WhatsApp y se recuerdan en este navegador (no se guardan en el servidor).
 *   - El precio anterior de una oferta aparece aunque la oferta empiece con la página abierta.
 * Se mantiene el resto del flujo: pedido 'Pendiente' sincronizado con /api/pedido-whatsapp/,
 * 'finalizar' al enviar, y precios/disponibilidad en vivo cada 15 s.
 * ==============================================================================
 */
(function () {
  'use strict';

  const STORAGE_KEY = 'el_paso_frutas_cart';
  const ACTIVE_ORDER_KEY = 'el_paso_active_venta_id';
  const ENTREGA_KEY = 'al_paso_datos_entrega';
  const WHATSAPP_PHONE = '573001234567';
  const INTERVALO_CATALOGO_MS = 15000;
  const IMAGEN_RESPALDO = '/static/img/productos/default_fruta.jpg';

  let cart = [];
  let activeVentaId = null;
  let syncTimer = null;

  // ---------------------------------------------------------------------------
  // Utilidades
  // ---------------------------------------------------------------------------
  const esc = (valor) => String(valor ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const cop = (valor) => '$' + Math.round(Number(valor) || 0).toLocaleString('es-CO');
  const cantidadTexto = (n) => (Number(n) || 0).toLocaleString('es-CO', { maximumFractionDigits: 2 });

  function paso(unidad) {
    const u = String(unidad || '').toLowerCase();
    return (u === 'kg' || u === 'lb') ? 0.5 : 1;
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

  // ---------------------------------------------------------------------------
  // Estado
  // ---------------------------------------------------------------------------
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
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(cart)); } catch (e) { /* sin espacio */ }
    updateCartUI();
    if (triggerServerSync) programarSincronizacionPedido();
  }

  const getCartTotal = () => cart.reduce((t, item) => t + item.precio * (item.cantidad || 1), 0);

  // ---------------------------------------------------------------------------
  // Avisos. nivel: 'success' (por defecto), 'info', 'warning' o 'error'.
  // ---------------------------------------------------------------------------
  window.showToast = function (mensaje, actionText, actionCallback, nivel, clave) {
    let contenedor = document.getElementById('toastContainer');
    if (!contenedor) {
      contenedor = document.createElement('div');
      contenedor.id = 'toastContainer';
      contenedor.className = 'pt-avisos';
      document.body.appendChild(contenedor);
    }
    if (clave) contenedor.querySelectorAll('.pt-aviso').forEach(t => { if (t.dataset.clave === clave) t.remove(); });

    const tipo = ['error', 'warning', 'info'].includes(nivel) ? nivel : 'success';
    const conAccion = actionText && typeof actionCallback === 'function';
    const aviso = document.createElement('div');
    aviso.className = `pt-aviso pt-aviso--${tipo}`;
    if (clave) aviso.dataset.clave = clave;
    aviso.setAttribute('role', tipo === 'error' ? 'alert' : 'status');
    aviso.innerHTML = `<p>${esc(mensaje)}</p>${conAccion ? `<button type="button">${esc(actionText)}</button>` : ''}`;

    const timer = setTimeout(quitar, tipo === 'error' || tipo === 'warning' ? 6000 : 3500);
    function quitar() {
      clearTimeout(timer);
      aviso.classList.add('saliendo');
      setTimeout(() => aviso.remove(), 250);
    }
    if (conAccion) aviso.querySelector('button').addEventListener('click', () => { actionCallback(); quitar(); });
    contenedor.appendChild(aviso);
  };

  // ---------------------------------------------------------------------------
  // Hoja de la canasta
  // ---------------------------------------------------------------------------
  window.openCartDrawer = function () {
    document.getElementById('cartDrawer')?.classList.add('open');
    document.getElementById('cartOverlay')?.classList.add('open');
    document.body.classList.add('sin-scroll');
    renderCartItems();
    setTimeout(() => document.getElementById('closeCartBtn')?.focus(), 50);
  };

  window.closeCartDrawer = function () {
    const abierta = document.getElementById('cartDrawer')?.classList.contains('open');
    document.getElementById('cartDrawer')?.classList.remove('open');
    document.getElementById('cartOverlay')?.classList.remove('open');
    if (abierta && !document.getElementById('favDrawer')?.classList.contains('open')) {
      document.body.classList.remove('sin-scroll');
    }
  };

  window.addToCart = function (producto) {
    if (!producto || !producto.id) return;
    const id = String(producto.id);
    let item = cart.find(p => String(p.id) === id);
    if (item) {
      item.cantidad = Math.round(((item.cantidad || 0) + paso(item.unidad)) * 100) / 100;
    } else {
      item = {
        id,
        nombre: producto.nombre || 'Producto',
        precio: parseFloat(producto.precio) || 0,
        unidad: producto.unidad || 'kg',
        imagen: producto.imagen || '',
        cantidad: 1,
      };
      cart.push(item);
    }
    saveCart();
    const texto = item.cantidad !== 1
      ? `${item.nombre}: ${cantidadTexto(item.cantidad)} ${item.unidad} en tu canasta`
      : `${item.nombre} agregado a tu canasta`;
    window.showToast(texto, 'Ver canasta', () => window.openCartDrawer(), 'success', `canasta-${id}`);
  };

  window.changeCartQty = function (id, direccion) {
    const item = cart.find(p => String(p.id) === String(id));
    if (!item) return;
    const nueva = Math.round(((item.cantidad || 0) + Math.sign(direccion) * paso(item.unidad)) * 100) / 100;
    if (nueva <= 0) cart = cart.filter(p => String(p.id) !== String(id));
    else item.cantidad = nueva;
    saveCart();
  };

  window.removeFromCart = function (id) {
    cart = cart.filter(p => String(p.id) !== String(id));
    saveCart();
  };

  window.vaciarCarrito = async function () {
    if (cart.length === 0) return;
    if (!window.confirm('¿Vaciar la canasta y empezar un pedido nuevo?')) return;
    const pedidoAnterior = activeVentaId;
    cart = [];
    saveCart(false);
    guardarPedidoActivo(null);
    if (pedidoAnterior) {
      try { await enviarPedido({ id_venta: pedidoAnterior, total: 0, items: [] }); } catch (e) { /* sin conexión */ }
    }
    window.showToast('Canasta vaciada. Lista para un pedido nuevo.', null, null, 'info');
  };

  function renderCartItems() {
    const lista = document.getElementById('cartItemsList');
    if (!lista) return;
    const vacia = cart.length === 0;
    document.getElementById('cartEmptyMessage')?.classList.toggle('oculto', !vacia);
    document.getElementById('btnClearCart')?.classList.toggle('oculto', vacia);
    document.getElementById('ptEntrega')?.classList.toggle('oculto', vacia);
    const total = document.getElementById('cartTotalAmount');
    if (total) total.textContent = cop(getCartTotal());
    const btn = document.getElementById('btnSendWhatsapp');
    if (btn) { btn.classList.toggle('disabled', vacia); btn.disabled = vacia; }

    lista.innerHTML = cart.map(item => {
      const idSeguro = esc(String(item.id).replace(/[^\w-]/g, ''));
      const imagen = esc(item.imagen || IMAGEN_RESPALDO);
      const unidad = esc(item.unidad || 'kg');
      return `
        <li class="pt-linea" data-id="${idSeguro}">
          <img src="${imagen}" alt="" loading="lazy" onerror="this.onerror=null;this.src='${IMAGEN_RESPALDO}';">
          <div class="pt-linea-info">
            <strong>${esc(item.nombre)}</strong>
            <small>${cop(item.precio)} por ${unidad}</small>
          </div>
          <div class="pt-cantidad" role="group" aria-label="Cantidad de ${esc(item.nombre)}">
            <button type="button" data-cambiar="-1" aria-label="Menos">−</button>
            <output>${cantidadTexto(item.cantidad)} <small>${unidad}</small></output>
            <button type="button" data-cambiar="1" aria-label="Más">+</button>
          </div>
          <strong class="pt-linea-subtotal">${cop(item.precio * (item.cantidad || 1))}</strong>
          <button type="button" class="pt-linea-quitar" data-quitar aria-label="Quitar ${esc(item.nombre)}">✕</button>
        </li>`;
    }).join('');
  }

  function updateCartUI() {
    const productos = cart.length;
    const badge = document.getElementById('cartBadge');
    if (badge) badge.textContent = productos;

    const barra = document.getElementById('mobileCartBar');
    if (barra) {
      barra.classList.toggle('visible', productos > 0);
      document.body.classList.toggle('has-mobile-cart', productos > 0);
      const n = document.getElementById('mobileCartCount');
      const t = document.getElementById('mobileCartTotal');
      if (n) n.textContent = productos;
      if (t) t.textContent = cop(getCartTotal());
    }
    renderCartItems();
  }

  function actualizarIndicadorPedidoActivo() {
    const badge = document.getElementById('cartLiveOrderBadge');
    if (!badge) return;
    const visible = Boolean(activeVentaId && cart.length > 0);
    badge.hidden = !visible;
    if (visible) badge.textContent = `Pedido #VTA-${activeVentaId} guardado`;
  }

  // ---------------------------------------------------------------------------
  // Datos de entrega (solo en este navegador)
  // ---------------------------------------------------------------------------
  function formularioEntrega() { return document.getElementById('ptEntrega'); }

  function leerEntrega() {
    const f = formularioEntrega();
    if (!f) return {};
    return {
      modo: f.querySelector('input[name="modo"]:checked')?.value || 'domicilio',
      nombre: f.nombre.value.trim(),
      direccion: f.direccion.value.trim(),
      notas: f.notas.value.trim(),
    };
  }

  function prepararEntrega() {
    const f = formularioEntrega();
    if (!f) return;
    const guardado = leerAlmacen(ENTREGA_KEY, {}) || {};
    if (guardado.nombre) f.nombre.value = guardado.nombre;
    if (guardado.direccion) f.direccion.value = guardado.direccion;
    const modo = f.querySelector(`input[name="modo"][value="${guardado.modo === 'recoger' ? 'recoger' : 'domicilio'}"]`);
    if (modo) modo.checked = true;

    const aplicarModo = () => {
      const domicilio = leerEntrega().modo === 'domicilio';
      f.querySelectorAll('[data-solo-domicilio]').forEach(el => { el.hidden = !domicilio; });
    };
    aplicarModo();
    f.addEventListener('change', aplicarModo);
    f.addEventListener('input', () => {
      const d = leerEntrega();
      try { localStorage.setItem(ENTREGA_KEY, JSON.stringify({ modo: d.modo, nombre: d.nombre, direccion: d.direccion })); } catch (e) { /* */ }
      const error = document.getElementById('ptEntregaError');
      if (error) error.hidden = true;
    });
    f.addEventListener('submit', (e) => e.preventDefault());
  }

  function validarEntrega() {
    const d = leerEntrega();
    const error = document.getElementById('ptEntregaError');
    let mensaje = '';
    let campo = null;
    if (!d.nombre) { mensaje = 'Escribe tu nombre para que sepamos de quién es el pedido.'; campo = 'nombre'; }
    else if (d.modo === 'domicilio' && !d.direccion) { mensaje = 'Escribe la dirección y el barrio para el domicilio.'; campo = 'direccion'; }
    if (error) { error.textContent = mensaje; error.hidden = !mensaje; }
    if (campo) formularioEntrega()?.[campo]?.focus();
    return !mensaje;
  }

  // ---------------------------------------------------------------------------
  // Sincronización del pedido con el servidor
  // ---------------------------------------------------------------------------
  async function enviarPedido(cuerpo) {
    const resp = await fetch('/api/pedido-whatsapp/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
      body: JSON.stringify(cuerpo),
    });
    if (!resp.ok) return null;
    return resp.json();
  }

  function programarSincronizacionPedido() {
    if (syncTimer) clearTimeout(syncTimer);
    syncTimer = setTimeout(() => sincronizarPedidoConServidor(), 250);
  }

  async function sincronizarPedidoConServidor(finalizar = false) {
    if (syncTimer) { clearTimeout(syncTimer); syncTimer = null; }
    if (cart.length === 0 && !activeVentaId) return null;
    try {
      const data = await enviarPedido({
        id_venta: activeVentaId,
        total: Math.round(getCartTotal()),
        items: cart.map(({ id, cantidad }) => ({ id, cantidad })),
        finalizar: Boolean(finalizar),
      });
      if (data && data.ok) {
        if (data.eliminada || cart.length === 0 || data.finalizado) guardarPedidoActivo(null);
        else if (data.id_venta) guardarPedidoActivo(data.id_venta);
        return data;
      }
    } catch (e) { /* sin conexión: se reintenta con el próximo cambio */ }
    return null;
  }

  // ---------------------------------------------------------------------------
  // Precios y disponibilidad en vivo
  // ---------------------------------------------------------------------------
  function actualizarTarjeta(card, p) {
    const agotado = Boolean(p.agotado);
    card.dataset.precio = p.precio_efectivo;
    card.classList.toggle('card-agotada', agotado);

    const precio = card.querySelector('.price-val');
    if (precio) {
      precio.textContent = cop(p.precio_efectivo);
      precio.classList.toggle('price-val-oferta', Boolean(p.en_oferta));
    }
    let anterior = card.querySelector('.price-old');
    if (!anterior && p.en_oferta && precio) {
      anterior = document.createElement('del');
      anterior.className = 'price-old';
      precio.insertAdjacentElement('afterend', anterior);
    }
    if (anterior) {
      anterior.textContent = cop(p.precio_regular);
      anterior.classList.toggle('oculto', !p.en_oferta);
    }
    const estado = card.querySelector('[data-estado-producto]');
    if (estado) {
      const regular = Number(p.precio_regular) || 0;
      const rebaja = regular > 0 ? Math.round((1 - (Number(p.precio_efectivo) || 0) / regular) * 100) : 0;
      estado.textContent = agotado ? 'Agotado' : (p.en_oferta ? (rebaja > 0 ? `−${rebaja}%` : 'Oferta') : 'Fresco');
      estado.className = `pt-sello ${agotado ? 'badge-agotado pt-sello--agotado' : (p.en_oferta ? 'pt-sello--oferta' : '')}`;
    }
    const boton = card.querySelector('.add-btn');
    if (boton) {
      boton.disabled = agotado;
      boton.classList.toggle('add-btn-disabled', agotado);
      boton.textContent = agotado ? 'Agotado' : '＋ Agregar';
      boton.title = agotado ? 'Producto agotado temporalmente' : `Agregar ${p.nombre}`;
    }
  }

  async function sincronizarCatalogo() {
    if (document.hidden) return;
    try {
      const resp = await fetch('/api/catalogo-tiempo-real/', { headers: { Accept: 'application/json' }, cache: 'no-store' });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.ok || !Array.isArray(data.productos_resumen)) return;
      const porId = new Map(data.productos_resumen.map(p => [String(p.id), p]));

      document.querySelectorAll('.fruit-card[data-id]').forEach(card => {
        const p = porId.get(String(card.dataset.id));
        if (p) actualizarTarjeta(card, p);
      });

      let cambio = false;
      const retirados = [];
      cart = cart.filter(item => {
        const p = porId.get(String(item.id));
        if (!p || p.agotado) { retirados.push(item.nombre); cambio = true; return false; }
        const nuevo = Number(p.precio_efectivo) || 0;
        if (nuevo > 0 && Math.round(item.precio) !== Math.round(nuevo)) {
          item.precio = nuevo;
          item.nombre = p.nombre;
          cambio = true;
        }
        return true;
      });
      if (cambio) saveCart(true);
      if (retirados.length) window.showToast(`Se agotó y salió de tu canasta: ${retirados.join(', ')}`, null, null, 'warning');
      if (activeVentaId && data.pedido_activo_existe === false) guardarPedidoActivo(null);
      document.dispatchEvent(new CustomEvent('catalogo:actualizado', { detail: porId }));
    } catch (e) { /* silencioso ante fallos de red */ }
  }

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

  // ---------------------------------------------------------------------------
  // Envío por WhatsApp
  // ---------------------------------------------------------------------------
  function mensajeWhatsapp(idPedido) {
    const d = leerEntrega();
    const ref = idPedido ? ` #VTA-${idPedido}` : '';
    const lineas = [`¡Hola, Al Paso Frutería! Quiero confirmar mi pedido${ref}:`, ''];
    cart.forEach((item, i) => {
      lineas.push(`${i + 1}. ${item.nombre} — ${cantidadTexto(item.cantidad)} ${item.unidad || 'kg'} — ${cop(item.precio * (item.cantidad || 1))}`);
    });
    lineas.push('', `Total estimado: ${cop(getCartTotal())} COP`, '');
    lineas.push(`Nombre: ${d.nombre}`);
    lineas.push(d.modo === 'recoger' ? 'Entrega: lo recojo en la tienda' : `Entrega a domicilio: ${d.direccion}`);
    if (d.notas) lineas.push(`Notas: ${d.notas}`);
    lineas.push('', '¡Gracias!');
    return lineas.join('\n');
  }

  function prepararEnvio() {
    const btn = document.getElementById('btnSendWhatsapp');
    if (!btn) return;
    btn.addEventListener('click', async () => {
      if (cart.length === 0 || btn.disabled) return;
      if (!validarEntrega()) return;
      btn.disabled = true;
      try {
        if (!activeVentaId) await sincronizarPedidoConServidor();
        const idPedido = activeVentaId;
        const url = `https://wa.me/${WHATSAPP_PHONE}?text=${encodeURIComponent(mensajeWhatsapp(idPedido))}`;
        window.open(url, '_blank', 'noopener');
        await sincronizarPedidoConServidor(true);
        cart = [];
        saveCart(false);
        guardarPedidoActivo(null);
        window.closeCartDrawer();
        window.showToast(idPedido
          ? `Pedido #VTA-${idPedido} enviado. Te respondemos por WhatsApp.`
          : 'Pedido enviado. Te respondemos por WhatsApp.');
      } finally {
        renderCartItems();
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Inicio
  // ---------------------------------------------------------------------------
  document.addEventListener('DOMContentLoaded', () => {
    prepararEntrega();
    updateCartUI();
    actualizarIndicadorPedidoActivo();
    prepararEnvio();

    sincronizarCatalogo();
    setInterval(sincronizarCatalogo, INTERVALO_CATALOGO_MS);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) sincronizarCatalogo(); });

    document.getElementById('cartToggleBtn')?.addEventListener('click', (e) => { e.preventDefault(); window.openCartDrawer(); });
    document.getElementById('closeCartBtn')?.addEventListener('click', window.closeCartDrawer);
    document.getElementById('cartOverlay')?.addEventListener('click', window.closeCartDrawer);
    document.getElementById('btnClearCart')?.addEventListener('click', window.vaciarCarrito);
    document.getElementById('mobileCartBar')?.addEventListener('click', window.openCartDrawer);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') window.closeCartDrawer(); });

    // Cantidades y quitar dentro de la canasta (un solo manejador)
    document.getElementById('cartItemsList')?.addEventListener('click', (e) => {
      const linea = e.target.closest('.pt-linea');
      if (!linea) return;
      const cambiar = e.target.closest('[data-cambiar]');
      if (cambiar) window.changeCartQty(linea.dataset.id, Number(cambiar.dataset.cambiar));
      else if (e.target.closest('[data-quitar]')) window.removeFromCart(linea.dataset.id);
    });

    // Botón «Agregar» de cualquier tarjeta (.fruit-card con data-id, data-nombre y data-precio)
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
