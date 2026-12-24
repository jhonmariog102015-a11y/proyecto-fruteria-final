/* ============================================================================
 * CAJA (principal/static/js/panel/caja.js)
 * Cobro en mostrador de la sección «Caja» del panel:
 *   - buscador por nombre o código (F2), lector de código de barras USB y
 *     etiquetas de balanza (caja_codigos.js), botones de los más vendidos;
 *   - venta en curso con cantidades editables, descuento, medio de pago,
 *     recibido con atajos de billetes y cambio;
 *   - cada cobro lleva una referencia (ref_caja): si se cae la conexión la venta
 *     queda en una cola en este equipo (localStorage) y se reenvía sola cada 20 s
 *     y al volver internet, sin duplicarse;
 *   - recibo para impresora de 58 u 80 mm y opción «Imprimir al cobrar».
 * Usa escaparHtml, formatearCOP y normalizarTexto de modales.js. Los productos
 * vienen de data-inventario y se actualizan con «panel:datos-actualizados».
 * ========================================================================== */
(function () {
  'use strict';

  const C = window.CajaCodigos;
  const esc = (v) => escaparHtml(v);
  const cop = (v) => formatearCOP(v);
  const normalizar = (t) => normalizarTexto(t);
  const num = (v) => (Number(v) || 0).toLocaleString('es-CO', { maximumFractionDigits: 3 });
  const $ = (id) => document.getElementById(id);

  const leerJson = (id, defecto) => {
    const el = document.getElementById(id);
    if (!el) return defecto;
    try { return JSON.parse(el.textContent); } catch (e) { return defecto; }
  };

  const CONFIG = leerJson('data-caja', {}) || {};
  const USUARIO = String(CONFIG.usuario || 'caja');
  const URL_COBRAR = CONFIG.url_cobrar || '/dashboard/op/venta/';
  const MODO_BALANZA = CONFIG.balanza_modo === 'precio' ? 'precio' : 'peso';
  const MAX_SUGERENCIAS = 7;
  const REINTENTO_MS = 20000;

  const CLAVES = {
    venta: `alpaso_caja_venta_${USUARIO}`,          // venta en curso (sessionStorage)
    cola: `alpaso_caja_cola_${USUARIO}`,            // ventas por enviar (localStorage)
    productos: 'alpaso_caja_productos',             // última lista de productos (localStorage)
    ancho: 'alpaso_caja_ancho_ticket',
    imprimir: 'alpaso_caja_imprimir_al_cobrar',
  };

  // --------------------------------------------------------------------------
  // Almacenamiento: cualquier fallo (modo privado, cuota llena) se ignora
  // --------------------------------------------------------------------------
  function leerGuardado(almacen, clave, defecto) {
    try {
      const texto = window[almacen].getItem(clave);
      return texto == null ? defecto : JSON.parse(texto);
    } catch (e) { return defecto; }
  }
  function guardar(almacen, clave, valor) {
    try { window[almacen].setItem(clave, JSON.stringify(valor)); return true; } catch (e) { return false; }
  }

  // --------------------------------------------------------------------------
  // Estado
  // --------------------------------------------------------------------------
  const estado = {
    productos: [],
    porId: new Map(),
    lineas: [],            // [{ id, cantidad }]
    ref: null,             // referencia de la venta en curso (se mantiene en los reintentos)
    cobrando: false,
    cola: [],
    enviandoCola: false,
    buscador: { texto: '', resultados: [], activo: -1 },
  };

  const CAMPOS_GUARDADOS = ['id', 'nombre', 'codigo', 'codigo_original', 'categoria', 'precio_efectivo',
    'precio_venta_unitario', 'precio_oferta', 'en_oferta', 'unidad_medida', 'stock_actual', 'agotado',
    'en_bajo_stock', 'visible_en_tienda'];

  function prepararProductos(lista, guardarCopia) {
    let productos = Array.isArray(lista) ? lista : [];
    if (!productos.length) {
      // Sin datos frescos: se usa la última lista guardada en este equipo.
      const copia = leerGuardado('localStorage', CLAVES.productos, null);
      if (copia && Array.isArray(copia.productos)) productos = copia.productos;
    } else if (guardarCopia) {
      const ligera = productos.map(p => Object.fromEntries(CAMPOS_GUARDADOS.map(k => [k, p[k]])));
      guardar('localStorage', CLAVES.productos, { guardado: new Date().toISOString(), productos: ligera });
    }
    estado.productos = productos.map(p => ({
      ...p,
      _busqueda: normalizar(`${p.codigo} ${p.codigo_original || ''} ${p.nombre} ${p.categoria || ''}`),
    }));
    estado.porId = new Map(estado.productos.map(p => [String(p.id), p]));
  }

  const producto = (id) => estado.porId.get(String(id));
  const precioDe = (p) => Number(p && p.precio_efectivo) || 0;
  const pasoDe = (p) => (p && C.esPesable(p.unidad_medida) ? 0.1 : 1);
  const redondear3 = (n) => Math.round(n * 1000) / 1000;

  // --------------------------------------------------------------------------
  // Avisos
  // --------------------------------------------------------------------------
  function aviso(texto, tipo = 'ok', ms = 7000) {
    const el = $('cjAviso');
    if (!el) return;
    el.textContent = texto;
    el.dataset.tipo = tipo;
    el.hidden = false;
    clearTimeout(aviso.t);
    if (ms) aviso.t = setTimeout(() => { el.hidden = true; }, ms);
  }

  function errorBusqueda(texto) {
    const el = $('cjErrorBusqueda');
    if (!el) return;
    el.textContent = texto || '';
    el.hidden = !texto;
  }

  // --------------------------------------------------------------------------
  // Venta en curso
  // --------------------------------------------------------------------------
  function guardarVenta() {
    guardar('sessionStorage', CLAVES.venta, { lineas: estado.lineas, ref: estado.ref });
  }

  function cambioEnVenta() {
    // Cualquier cambio en la venta la convierte en otra: nueva referencia al cobrar.
    estado.ref = null;
    guardarVenta();
    render();
  }

  function agregar(p, cantidad = 1, opciones = {}) {
    if (!p) return;
    errorBusqueda('');
    $('cjListo').hidden = true;
    const linea = estado.lineas.find(l => String(l.id) === String(p.id));
    // Las etiquetas de balanza son siempre una línea nueva del mismo producto pesado aparte.
    if (linea && !opciones.lineaNueva) linea.cantidad = redondear3(linea.cantidad + cantidad);
    else estado.lineas.push({ id: String(p.id), cantidad: redondear3(cantidad), clave: `${p.id}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}` });
    cambioEnVenta();
    if (p.agotado) aviso(`${p.nombre} figura agotado en el sistema; se cobra igual y conviene revisar el inventario.`, 'alerta');
    if (opciones.enfocarCantidad) {
      const ultima = opciones.lineaNueva ? estado.lineas[estado.lineas.length - 1] : estado.lineas.find(l => String(l.id) === String(p.id));
      const input = document.querySelector(`#cjLineas [data-clave="${CSS.escape(ultima.clave)}"] [data-cantidad]`);
      if (input) { input.focus(); input.select(); }
    }
  }

  function totales() {
    const subtotal = estado.lineas.reduce((t, l) => t + Math.round(precioDe(producto(l.id)) * l.cantidad * 100) / 100, 0);
    const descuento = Math.min(Math.max(Number($('cjDescuento')?.value) || 0, 0), subtotal);
    return { subtotal, descuento, total: subtotal - descuento };
  }

  const medio = () => document.querySelector('input[name="cjMedio"]:checked')?.value || 'Efectivo';
  const recibido = () => Math.max(Number($('cjRecibido')?.value) || 0, 0);

  function render() {
    const lista = $('cjLineas');
    if (!lista) return;
    // Un producto que ya no existe sale de la venta.
    estado.lineas = estado.lineas.filter(l => producto(l.id));
    estado.lineas.forEach(l => { if (!l.clave) l.clave = `${l.id}-${Math.random().toString(36).slice(2, 8)}`; });
    lista.innerHTML = estado.lineas.map(l => {
      const p = producto(l.id);
      const unidad = esc(p.unidad_medida || 'und');
      return `
        <li class="cj-linea" data-clave="${esc(l.clave)}">
          <div class="cj-linea-nombre">
            <strong>${esc(p.nombre)}</strong>
            <small>${cop(precioDe(p))} / ${unidad}${p.agotado ? ' · <em class="pn-text-danger">agotado</em>' : ''}</small>
          </div>
          <div class="cj-cantidad">
            <button type="button" data-cambiar="-1" aria-label="Menos ${esc(p.nombre)}">−</button>
            <input type="number" value="${l.cantidad}" min="0" step="${pasoDe(p)}" inputmode="decimal"
              aria-label="Cantidad de ${esc(p.nombre)} en ${unidad}" data-cantidad>
            <button type="button" data-cambiar="1" aria-label="Más ${esc(p.nombre)}">+</button>
          </div>
          <strong class="cj-linea-total">${cop(precioDe(p) * l.cantidad)}</strong>
          <button type="button" class="pn-icon-btn pn-icon-btn--danger cj-quitar" data-quitar aria-label="Quitar ${esc(p.nombre)}">✕</button>
        </li>`;
    }).join('');
    $('cjVacio').hidden = estado.lineas.length > 0;
    actualizarTotales();
  }

  function actualizarTotales() {
    const { subtotal, total } = totales();
    $('cjSubtotal').textContent = cop(subtotal);
    $('cjTotal').textContent = cop(total);
    const efectivo = medio() === 'Efectivo';
    $('cjEfectivo').hidden = !efectivo;
    const r = recibido();
    const cambio = r - total;
    const el = $('cjCambio');
    // En pesos enteros: «Exacto» redondea el total hacia arriba y no debe anunciar $1 de cambio.
    el.textContent = r ? cop(Math.max(0, Math.floor(cambio))) : '$0';
    el.classList.toggle('pn-text-danger', Boolean(r) && cambio < 0);
    const falta = efectivo && r > 0 && cambio < 0;
    const boton = $('cjCobrar');
    boton.disabled = estado.cobrando || !estado.lineas.length || total <= 0 || falta;
    boton.textContent = estado.cobrando ? 'Cobrando…' : (estado.lineas.length ? `Cobrar ${cop(total)}` : 'Cobrar');
    boton.title = falta ? `Faltan ${cop(-cambio)}` : '';
  }

  function limpiarVenta() {
    estado.lineas = [];
    estado.ref = null;
    $('cjDescuento').value = 0;
    $('cjRecibido').value = '';
    const primero = document.querySelector('input[name="cjMedio"]');
    if (primero) primero.checked = true;
    guardarVenta();
    render();
  }

  // --------------------------------------------------------------------------
  // Botones rápidos (los más vendidos)
  // --------------------------------------------------------------------------
  function renderRapidos() {
    const cont = $('cjRapidos');
    if (!cont) return;
    let lista = (CONFIG.rapidos || []).map(producto).filter(Boolean);
    if (lista.length < 12) {
      const extra = estado.productos.filter(p => !p.agotado && p.visible_en_tienda && precioDe(p) > 0 && !lista.includes(p));
      lista = lista.concat(extra.slice(0, 12 - lista.length));
    }
    cont.innerHTML = lista.length ? lista.map(p => `
      <button type="button" class="cj-rapido${p.agotado ? ' cj-rapido--agotado' : ''}" data-id="${Number(p.id)}">
        <strong>${esc(p.nombre)}</strong>
        <span>${cop(precioDe(p))} <small>/ ${esc(p.unidad_medida || 'und')}</small></span>
      </button>`).join('') : '<p class="pn-muted">Aún no hay productos con precio.</p>';
  }

  // --------------------------------------------------------------------------
  // Buscador (nombre, código, lector de barras y balanza)
  // --------------------------------------------------------------------------
  function puntaje(p, t) {
    const nombre = normalizar(p.nombre);
    const codigo = normalizar(p.codigo);
    if (codigo === t || normalizar(p.codigo_original) === t) return 0;
    if (nombre.startsWith(t)) return 1;
    if (nombre.split(/[\s(/-]+/).some(w => w.startsWith(t))) return 2;
    if (codigo.startsWith(t)) return 3;
    if (p._busqueda.includes(t)) return 4;
    return -1;
  }

  function buscar(texto) {
    const t = normalizar(texto).trim();
    if (!t) return [];
    const res = [];
    // Solo lo que se puede cobrar: los productos sin precio («Próximamente») no se ofrecen.
    estado.productos.forEach(p => { if (precioDe(p) <= 0) return; const s = puntaje(p, t); if (s >= 0) res.push([s, p]); });
    res.sort((a, b) => a[0] - b[0] || String(a[1].nombre).localeCompare(String(b[1].nombre), 'es'));
    return res.map(r => r[1]);
  }

  function sugerenciaHtml(p, i) {
    const unidad = esc(p.unidad_medida || 'und');
    const stock = p.agotado ? '<span class="pn-badge pn-badge--danger">Agotado</span>'
      : `<span class="pn-badge ${p.en_bajo_stock ? 'pn-badge--warn' : 'pn-badge--ok'}">${num(p.stock_actual)} ${unidad}</span>`;
    return `
      <button type="button" class="pn-suggest-item${i === estado.buscador.activo ? ' active' : ''}" role="option"
        id="cjSug${i}" data-i="${i}" aria-selected="${i === estado.buscador.activo}">
        <span class="pn-prod-initial" aria-hidden="true">${esc((p.nombre || '?').charAt(0).toUpperCase())}</span>
        <span class="pn-suggest-main"><strong>${esc(p.nombre)}</strong><small>#${esc(p.codigo)} · ${esc(p.categoria || 'General')}</small></span>
        <span class="pn-suggest-stock">${stock}</span>
        <span class="pn-suggest-price"><strong>${cop(precioDe(p))}</strong><small>por ${unidad}</small></span>
      </button>`;
  }

  function pintarSugerencias() {
    const caja = $('cjSugerencias');
    const input = $('cjBuscar');
    const b = estado.buscador;
    if (!b.texto.trim()) { cerrarSugerencias(); return; }
    const visibles = b.resultados.slice(0, MAX_SUGERENCIAS);
    if (b.activo >= visibles.length) b.activo = visibles.length ? 0 : -1;
    caja.innerHTML = visibles.length
      ? visibles.map(sugerenciaHtml).join('')
      : `<p class="pn-suggest-empty">Ningún producto coincide con «${esc(b.texto)}».</p>`;
    caja.hidden = false;
    input.setAttribute('aria-expanded', 'true');
    if (b.activo >= 0) input.setAttribute('aria-activedescendant', `cjSug${b.activo}`);
    else input.removeAttribute('aria-activedescendant');
  }

  function cerrarSugerencias() {
    const caja = $('cjSugerencias');
    const input = $('cjBuscar');
    if (caja) caja.hidden = true;
    if (input) { input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); }
    estado.buscador.activo = -1;
  }

  function vaciarBuscador() {
    const input = $('cjBuscar');
    input.value = '';
    estado.buscador.texto = '';
    estado.buscador.resultados = [];
    cerrarSugerencias();
  }

  function elegirSugerencia(i) {
    const p = estado.buscador.resultados[i];
    if (!p) return;
    vaciarBuscador();
    agregar(p, 1, { enfocarCantidad: C.esPesable(p.unidad_medida) });
    if (!C.esPesable(p.unidad_medida)) $('cjBuscar').focus();
  }

  function alPulsarEnter() {
    const input = $('cjBuscar');
    const texto = input.value.trim();
    if (!texto) return;
    const r = C.resolverCodigo(estado.productos, texto, MODO_BALANZA);
    if (r.tipo === 'producto') {
      vaciarBuscador();
      agregar(r.producto, 1, { enfocarCantidad: r.pesable });
      if (!r.pesable) input.focus();
      return;
    }
    if (r.tipo === 'balanza') {
      vaciarBuscador();
      agregar(r.producto, r.cantidad, { lineaNueva: true });
      aviso(`${r.producto.nombre}: ${num(r.cantidad)} ${r.producto.unidad_medida || 'kg'} (etiqueta de balanza).`, 'ok', 4000);
      input.focus();
      return;
    }
    if (r.tipo === 'error') {
      errorBusqueda(r.mensaje);
      input.select();
      return;
    }
    // Un código de barras que no se conoce no se reemplaza por un producto «parecido».
    const caja = $('cjSugerencias');
    if (!C.pareceCodigoDeBarras(texto) && !caja.hidden && estado.buscador.activo >= 0) {
      elegirSugerencia(estado.buscador.activo);
      return;
    }
    cerrarSugerencias();
    errorBusqueda(`No hay ningún producto con el código «${texto}».`);
    input.select();
  }

  function prepararBuscador() {
    const input = $('cjBuscar');
    const caja = $('cjSugerencias');
    if (!input || !caja) return;
    const b = estado.buscador;
    input.addEventListener('input', () => {
      errorBusqueda('');
      b.texto = input.value;
      b.resultados = buscar(input.value);
      b.activo = b.resultados.length ? 0 : -1;
      pintarSugerencias();
    });
    input.addEventListener('keydown', (e) => {
      const visibles = Math.min(b.resultados.length, MAX_SUGERENCIAS);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        if (!visibles) return;
        e.preventDefault();
        if (caja.hidden) { pintarSugerencias(); return; }
        b.activo = (b.activo + (e.key === 'ArrowDown' ? 1 : -1) + visibles) % visibles;
        pintarSugerencias();
        $(`cjSug${b.activo}`)?.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        alPulsarEnter();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        vaciarBuscador();
        errorBusqueda('');
      }
    });
    caja.addEventListener('mousedown', (e) => {
      const item = e.target.closest('.pn-suggest-item');
      if (!item) return;
      e.preventDefault();
      elegirSugerencia(Number(item.dataset.i));
    });
    input.addEventListener('blur', () => setTimeout(cerrarSugerencias, 120));
  }

  // --------------------------------------------------------------------------
  // Envío al servidor
  // --------------------------------------------------------------------------
  function csrf() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function nuevaRef() {
    try { if (window.crypto && crypto.randomUUID) return crypto.randomUUID(); } catch (e) { /* sin contexto seguro */ }
    let r = '';
    try {
      const bytes = new Uint8Array(16);
      crypto.getRandomValues(bytes);
      r = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
    } catch (e) {
      r = Date.now().toString(36) + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
    }
    return `cj-${r}`.slice(0, 40);
  }

  /**
   * Envía una venta. Devuelve { ok: true, datos } si el servidor la registró (o ya la tenía),
   * { rechazada: true, error } si el servidor la rechazó (4xx: no tiene sentido reintentar) o
   * { sinConexion: true, error } si no hubo respuesta útil (red caída, servidor caído, sesión vencida).
   */
  async function enviarVenta(payload) {
    let resp;
    try {
      const control = 'AbortController' in window ? new AbortController() : null;
      const espera = control ? setTimeout(() => control.abort(), 15000) : null;
      resp = await fetch(URL_COBRAR, {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
        body: JSON.stringify(payload),
        signal: control ? control.signal : undefined,
      });
      if (espera) clearTimeout(espera);
    } catch (e) {
      return { sinConexion: true, error: 'Sin conexión con el servidor.' };
    }
    const tipo = resp.headers.get('content-type') || '';
    if (resp.redirected || !tipo.includes('application/json')) {
      return { sinConexion: true, error: 'La sesión expiró: inicie sesión de nuevo para enviar las ventas guardadas.' };
    }
    let datos = null;
    try { datos = await resp.json(); } catch (e) { datos = null; }
    if (resp.ok && datos && datos.ok) return { ok: true, datos };
    if (resp.status >= 400 && resp.status < 500 && resp.status !== 408 && resp.status !== 429) {
      return { rechazada: true, error: (datos && datos.error) || `El servidor rechazó la venta (error ${resp.status}).` };
    }
    return { sinConexion: true, error: (datos && datos.error) || `El servidor no respondió bien (error ${resp.status}).` };
  }

  function urlRecibo(base, imprimir) {
    const ancho = $('cjAnchoTicket')?.value || String(CONFIG.ancho_ticket || 80);
    return `${base}?ancho=${encodeURIComponent(ancho)}${imprimir ? '&imprimir=1' : ''}`;
  }

  function mostrarListo(titulo, detalle, reciboUrl) {
    $('cjListoTexto').textContent = titulo;
    $('cjListoCambio').textContent = detalle;
    const enlace = $('cjRecibo');
    enlace.hidden = !reciboUrl;
    if (reciboUrl) enlace.href = urlRecibo(reciboUrl, false);
    $('cjListo').hidden = false;
  }

  async function cobrar() {
    if (estado.cobrando || !estado.lineas.length) return;
    const error = $('cjError');
    error.hidden = true;
    const { subtotal, descuento, total } = totales();
    const efectivo = medio() === 'Efectivo';
    const r = efectivo ? recibido() : 0;
    if (efectivo && r > 0 && r < total) return;
    if (total <= 0) return;
    // Tope de descuento de cajeros y bodegueros (el servidor también lo revisa).
    if (CONFIG.descuento_max_pct !== null && CONFIG.descuento_max_pct !== undefined) {
      const tope = Math.floor(subtotal * CONFIG.descuento_max_pct / 100);
      if (descuento > tope) {
        error.textContent = `El descuento máximo que puede dar es ${cop(tope)}. Para más, pida ayuda a un administrador.`;
        error.hidden = false;
        return;
      }
    }
    if (!estado.ref) { estado.ref = nuevaRef(); guardarVenta(); }

    const payload = {
      ref_caja: estado.ref,
      // El precio cobrado va con la venta: si se envía más tarde (sin conexión) se respeta.
      items: estado.lineas.map(l => ({ id: l.id, cantidad: l.cantidad, precio: precioDe(producto(l.id)) })),
      medio_pago: medio(),
      descuento,
      recibido: r,
      cobrada_en: new Date().toISOString(),
    };
    const resumen = {
      total,
      cambio: r > total ? Math.floor(r - total) : 0,
      medio: medio(),
      productos: estado.lineas.map(l => `${producto(l.id)?.nombre || 'Producto'} × ${num(l.cantidad)}`),
    };

    // La ventana del recibo se abre ya (con el clic), si no el navegador la bloquea.
    const imprimirAlCobrar = $('cjImprimirAlCobrar')?.checked;
    let ventana = null;
    if (imprimirAlCobrar) { try { ventana = window.open('', '_blank'); } catch (e) { ventana = null; } }

    estado.cobrando = true;
    actualizarTotales();
    const res = await enviarVenta(payload);
    estado.cobrando = false;

    if (res.ok) {
      const d = res.datos;
      limpiarVenta();
      mostrarListo(
        `Venta ${d.codigo} por ${cop(d.total)}${d.repetida ? ' (ya estaba registrada)' : ''}`,
        d.cambio > 0 ? `Devuelva ${cop(d.cambio)} de cambio.` : 'Sin cambio.',
        d.recibo_url,
      );
      (d.avisos || []).forEach(a => aviso(a, 'alerta'));
      if (ventana) ventana.location.href = urlRecibo(d.recibo_url, true);
      $('cjNueva').focus();
      return;
    }
    if (ventana) { try { ventana.close(); } catch (e) { /* */ } }

    if (res.rechazada) {
      error.textContent = res.error;
      error.hidden = false;
      estado.ref = null;   // la venta no quedó: al corregirla se cobra con otra referencia
      guardarVenta();
      actualizarTotales();
      return;
    }

    // Sin conexión: la venta queda en este equipo y el cajero sigue con la siguiente.
    encolar({ ref: payload.ref_caja, payload, resumen, creada: new Date().toISOString(), error: null, ultimoIntento: null });
    limpiarVenta();
    mostrarListo(
      'Sin conexión: la venta quedó guardada en este equipo y se enviará sola',
      `${cop(resumen.total)} en ${resumen.medio}${resumen.cambio > 0 ? ` · Devuelva ${cop(resumen.cambio)} de cambio` : ''}. El recibo se podrá imprimir cuando se envíe.`,
      null,
    );
    aviso('Sin conexión: la venta quedó guardada en este equipo y se enviará sola.', 'alerta', 0);
    $('cjNueva').focus();
  }

  // --------------------------------------------------------------------------
  // Cola de ventas sin conexión
  // --------------------------------------------------------------------------
  function guardarCola() {
    if (!guardar('localStorage', CLAVES.cola, estado.cola)) {
      aviso('No se pudo guardar la venta en este equipo (almacenamiento lleno o bloqueado). Anótela en papel.', 'error', 0);
    }
    renderCola();
  }

  function encolar(item) {
    if (estado.cola.some(v => v.ref === item.ref)) return;
    estado.cola.push(item);
    guardarCola();
  }

  function renderCola() {
    const n = estado.cola.length;
    const conError = estado.cola.filter(v => v.error).length;
    const btn = $('cjPendientesBtn');
    const nav = $('pnNavCajaCount');
    if (nav) { nav.textContent = n; nav.hidden = n === 0; }
    if (btn) {
      btn.hidden = n === 0;
      btn.classList.toggle('cj-pendientes--error', conError > 0);
      $('cjPendientesTexto').textContent = `${n} venta${n === 1 ? '' : 's'} por enviar${conError ? ` · ${conError} con error` : ''}`;
    }
    const tarjeta = $('cjCola');
    if (n === 0 && tarjeta) { tarjeta.hidden = true; btn?.setAttribute('aria-expanded', 'false'); }
    if (conError && tarjeta && tarjeta.hidden) { tarjeta.hidden = false; btn?.setAttribute('aria-expanded', 'true'); }
    const lista = $('cjColaLista');
    if (!lista) return;
    lista.innerHTML = estado.cola.map(v => {
      const hora = new Date(v.creada).toLocaleString('es-CO', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
      const productos = (v.resumen && v.resumen.productos) || [];
      return `
        <li class="cj-cola-item${v.error ? ' cj-cola-item--error' : ''}" data-ref="${esc(v.ref)}">
          <div>
            <strong>${cop(v.resumen && v.resumen.total)} · ${esc((v.resumen && v.resumen.medio) || '')}</strong>
            <small>${esc(hora)} · ${esc(productos.slice(0, 3).join(', '))}${productos.length > 3 ? ` y ${productos.length - 3} más` : ''}</small>
            ${v.error ? `<span class="cj-cola-error">No se pudo registrar: ${esc(v.error)}</span>` : '<span class="pn-muted">Esperando conexión…</span>'}
          </div>
          ${v.error ? `<button type="button" class="pn-btn" data-descartar="${esc(v.ref)}">Descartar</button>` : ''}
        </li>`;
    }).join('');
  }

  async function enviarCola() {
    if (estado.enviandoCola) return;
    const pendientes = estado.cola.filter(v => !v.error);
    if (!pendientes.length) return;
    estado.enviandoCola = true;
    let enviadas = 0;
    try {
      for (const venta of pendientes) {
        const res = await enviarVenta(venta.payload);
        venta.ultimoIntento = new Date().toISOString();
        if (res.ok) {
          estado.cola = estado.cola.filter(v => v.ref !== venta.ref);
          enviadas += 1;
          guardarCola();
        } else if (res.rechazada) {
          venta.error = res.error;
          guardarCola();
        } else {
          break;   // sigue sin conexión: se reintenta en el próximo turno, en el mismo orden
        }
      }
    } finally {
      estado.enviandoCola = false;
    }
    if (enviadas) {
      const quedan = estado.cola.length;
      const texto = enviadas === 1 ? 'Se envió 1 venta guardada' : `Se enviaron ${enviadas} ventas guardadas`;
      aviso(`${texto} en este equipo.${quedan ? ` ${quedan === 1 ? 'Queda 1' : `Quedan ${quedan}`} por enviar.` : ''}`, 'ok');
    }
  }

  function descartar(ref) {
    const venta = estado.cola.find(v => v.ref === ref);
    if (!venta) return;
    const texto = `¿Descartar la venta de ${cop(venta.resumen && venta.resumen.total)}? No quedará registrada en el sistema.`;
    if (!window.confirm(texto)) return;
    estado.cola = estado.cola.filter(v => v.ref !== ref);
    guardarCola();
  }

  // --------------------------------------------------------------------------
  // Preferencias del ticket
  // --------------------------------------------------------------------------
  function prepararPreferencias() {
    const ancho = $('cjAnchoTicket');
    if (ancho) {
      const guardado = String(leerGuardado('localStorage', CLAVES.ancho, CONFIG.ancho_ticket || 80));
      ancho.value = guardado === '58' ? '58' : '80';
      ancho.addEventListener('change', () => {
        guardar('localStorage', CLAVES.ancho, ancho.value);
        const enlace = $('cjRecibo');
        if (enlace && enlace.href && !enlace.hidden) enlace.href = urlRecibo(enlace.href.split('?')[0], false);
      });
    }
    const imprimir = $('cjImprimirAlCobrar');
    if (imprimir) {
      imprimir.checked = Boolean(leerGuardado('localStorage', CLAVES.imprimir, false));
      imprimir.addEventListener('change', () => guardar('localStorage', CLAVES.imprimir, imprimir.checked));
    }
  }

  // --------------------------------------------------------------------------
  // Eventos de la venta en curso
  // --------------------------------------------------------------------------
  function lineaDe(el) {
    const li = el.closest('.cj-linea');
    return li ? estado.lineas.find(l => l.clave === li.dataset.clave) : null;
  }

  function prepararVenta() {
    $('cjRapidos')?.addEventListener('click', (e) => {
      const b = e.target.closest('.cj-rapido');
      const p = b && producto(b.dataset.id);
      if (p) agregar(p, 1, { enfocarCantidad: C.esPesable(p.unidad_medida) });
    });
    const lista = $('cjLineas');
    lista.addEventListener('click', (e) => {
      const linea = lineaDe(e.target);
      if (!linea) return;
      if (e.target.closest('[data-quitar]')) {
        estado.lineas = estado.lineas.filter(l => l !== linea);
        cambioEnVenta();
        return;
      }
      const cambiar = e.target.closest('[data-cambiar]');
      if (cambiar) {
        const nueva = redondear3(linea.cantidad + Number(cambiar.dataset.cambiar) * pasoDe(producto(linea.id)));
        if (nueva <= 0) estado.lineas = estado.lineas.filter(l => l !== linea); else linea.cantidad = nueva;
        cambioEnVenta();
      }
    });
    lista.addEventListener('change', (e) => {
      const input = e.target.closest('[data-cantidad]');
      const linea = input && lineaDe(input);
      if (!linea) return;
      const valor = redondear3(Number(String(input.value).replace(',', '.')) || 0);
      if (valor <= 0) estado.lineas = estado.lineas.filter(l => l !== linea); else linea.cantidad = Math.min(valor, 9999);
      cambioEnVenta();
    });
    lista.addEventListener('keydown', (e) => {
      // Enter en la cantidad (p. ej. después de escribir el peso) vuelve al buscador.
      if (e.key === 'Enter' && e.target.closest('[data-cantidad]')) {
        e.preventDefault();
        e.target.dispatchEvent(new Event('change', { bubbles: true }));
        $('cjBuscar').focus();
      }
    });

    $('cjDescuento').addEventListener('input', () => { estado.ref = null; actualizarTotales(); });
    $('cjRecibido').addEventListener('input', actualizarTotales);
    $('cjRecibido').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); if (!$('cjCobrar').disabled) cobrar(); }
    });
    document.querySelectorAll('input[name="cjMedio"]').forEach(r => r.addEventListener('change', () => { estado.ref = null; actualizarTotales(); }));
    $('cjBilletes').addEventListener('click', (e) => {
      const b = e.target.closest('[data-billete]');
      if (!b) return;
      const campo = $('cjRecibido');
      // «Exacto» redondea hacia arriba: con decimales ($443,39) no puede quedar corto.
      campo.value = b.dataset.billete === 'exacto' ? Math.ceil(totales().total) : (Number(campo.value) || 0) + Number(b.dataset.billete);
      actualizarTotales();
    });
    $('cjCobrar').addEventListener('click', cobrar);
    $('cjVaciar').addEventListener('click', () => {
      if (estado.lineas.length && !window.confirm('¿Vaciar la venta en curso?')) return;
      limpiarVenta();
      $('cjListo').hidden = true;
    });
    $('cjNueva').addEventListener('click', () => {
      $('cjListo').hidden = true;
      $('cjBuscar').focus();
    });

    $('cjPendientesBtn')?.addEventListener('click', () => {
      const tarjeta = $('cjCola');
      tarjeta.hidden = !tarjeta.hidden;
      $('cjPendientesBtn').setAttribute('aria-expanded', String(!tarjeta.hidden));
    });
    $('cjColaEnviar')?.addEventListener('click', () => {
      // «Enviar ahora» también reintenta las que tuvieron error (p. ej. después de corregir el producto).
      estado.cola.forEach(v => { v.error = null; });
      guardarCola();
      enviarCola();
    });
    $('cjColaLista')?.addEventListener('click', (e) => {
      const b = e.target.closest('[data-descartar]');
      if (b) descartar(b.dataset.descartar);
    });
  }

  // --------------------------------------------------------------------------
  // Arranque
  // --------------------------------------------------------------------------
  document.addEventListener('DOMContentLoaded', () => {
    if (!$('seccion-caja') || !C) return;

    prepararProductos(leerJson('data-inventario', []), true);
    const guardada = leerGuardado('sessionStorage', CLAVES.venta, null);
    if (guardada && Array.isArray(guardada.lineas)) {
      estado.lineas = guardada.lineas.filter(l => l && l.id && Number(l.cantidad) > 0)
        .map(l => ({ id: String(l.id), cantidad: Number(l.cantidad), clave: l.clave }));
      estado.ref = typeof guardada.ref === 'string' ? guardada.ref : null;
    }
    const cola = leerGuardado('localStorage', CLAVES.cola, []);
    estado.cola = Array.isArray(cola) ? cola.filter(v => v && v.ref && v.payload) : [];

    prepararPreferencias();
    prepararBuscador();
    prepararVenta();
    renderRapidos();
    render();
    renderCola();

    // F2 lleva al buscador de la caja desde cualquier parte del panel.
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'F2') return;
      e.preventDefault();
      if ($('seccion-caja').hidden && typeof window.mostrarSeccion === 'function') window.mostrarSeccion('caja');
      $('cjBuscar').focus();
      $('cjBuscar').select();
    });
    document.addEventListener('panel:seccion', (e) => {
      if (e.detail && e.detail.seccion === 'caja') setTimeout(() => $('cjBuscar')?.focus(), 60);
    });
    if (!$('seccion-caja').hidden) setTimeout(() => $('cjBuscar')?.focus(), 60);

    // Precios y existencias nuevos sin perder la venta en curso.
    document.addEventListener('panel:datos-actualizados', (e) => {
      const lista = e.detail && e.detail.productos;
      if (!Array.isArray(lista) || !lista.length) return;
      prepararProductos(lista, true);
      renderRapidos();
      render();
      if (estado.buscador.texto.trim()) {
        estado.buscador.resultados = buscar(estado.buscador.texto);
        if (!$('cjSugerencias').hidden) pintarSugerencias();
      }
    });

    // Reintentos de la cola: cada 20 segundos, al volver internet y al abrir la página.
    setInterval(enviarCola, REINTENTO_MS);
    window.addEventListener('online', enviarCola);
    window.addEventListener('storage', (e) => {
      // Otra pestaña del mismo equipo cambió la cola.
      if (e.key !== CLAVES.cola) return;
      const nueva = leerGuardado('localStorage', CLAVES.cola, []);
      estado.cola = Array.isArray(nueva) ? nueva : [];
      renderCola();
    });
    enviarCola();
  });
})();
