/* ============================================================================
 * PANEL — DISEÑO DE PRUEBA (principal/static/prueba/js/panel/panel.js)
 * Reemplaza a js/panel/dashboard.js solo en el rediseño (la oficial no cambia).
 * Usa de js/panel/modales.js: abrirModal*, escaparHtml, formatearCOP, normalizarTexto,
 * sincronizarProductoModalPedido y toggleDashboardSidebar.
 *
 * Secciones: Hoy · Caja · Pedidos · Inventario · Reportes · Proveedores · Usuarios · Copias.
 * Herramientas nuevas (solo con ?tema=prueba): /dashboard/op/…  (views/operacion.py)
 * ========================================================================== */
(function () {
  'use strict';

  // --------------------------------------------------------------------------
  // Estado y utilidades
  // --------------------------------------------------------------------------
  const leerJson = (id, defecto) => {
    const el = document.getElementById(id);
    if (!el) return defecto;
    try { return JSON.parse(el.textContent); } catch (e) { return defecto; }
  };

  const estado = {
    datos: leerJson('data-panel', {}),
    ventas: leerJson('data-ventas-json', []),
    productos: [],
    porId: new Map(),
    periodo: 'mes',
    seccion: 'hoy',
    version: document.body.dataset.version || '',
    firmaOperacion: '',
    graficas: {},
    hoy: null,
    inventario: { filtro: 'todos', orden: null, dir: 'asc', pagina: 1, abiertos: new Set(), termino: '', seleccion: new Set() },
    ventasTabla: { filtro: 'todos', pagina: 1 },
    usuarios: { filtro: 'todos' },
    soloPedidos: false,
  };

  const POR_PAGINA = 25;
  const ES_ADMIN = document.body.dataset.esAdmin === '1';
  const esc = (v) => escaparHtml(v);
  const cop = (v) => formatearCOP(v);
  const normalizar = (t) => normalizarTexto(t);
  const numero = (v) => (Number(v) || 0).toLocaleString('es-CO', { maximumFractionDigits: 3 });
  const pct = (v) => `${(Number(v) || 0).toLocaleString('es-CO', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`;
  const setTexto = (id, texto) => { const el = document.getElementById(id); if (el) el.textContent = texto; };
  const paso = (unidad) => (['kg', 'lb'].includes(String(unidad || '').toLowerCase()) ? 0.5 : 1);

  function copCorto(valor) {
    const n = Number(valor) || 0;
    const abs = Math.abs(n);
    const signo = n < 0 ? '-' : '';
    if (abs >= 1e6) return `${signo}$${(abs / 1e6).toLocaleString('es-CO', { maximumFractionDigits: 1 })} M`;
    if (abs >= 1e3) return `${signo}$${Math.round(abs / 1e3).toLocaleString('es-CO')} mil`;
    return `${signo}$${Math.round(abs).toLocaleString('es-CO')}`;
  }

  function csrf() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (m) return decodeURIComponent(m[1]);
    return document.querySelector('input[name="csrfmiddlewaretoken"]')?.value || '';
  }

  async function pedirJson(url, opciones = {}) {
    const resp = await fetch(url, {
      cache: 'no-store',
      ...opciones,
      headers: { Accept: 'application/json', ...(opciones.body ? { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() } : {}) },
    });
    const tipo = resp.headers.get('content-type') || '';
    if (resp.redirected || !tipo.includes('application/json')) throw new Error('La sesión venció. Recarga la página e inicia sesión.');
    const datos = await resp.json();
    if (!resp.ok || !datos.ok) throw new Error(datos.error || 'No se pudo completar la acción.');
    return datos;
  }
  const enviarJson = (url, cuerpo) => pedirJson(url, { method: 'POST', body: JSON.stringify(cuerpo) });

  function aviso(texto, tipo = 'ok') {
    const caja = document.getElementById('ppAvisos');
    if (!caja) return;
    const el = document.createElement('p');
    el.className = `pp-aviso pp-aviso--${tipo}`;
    el.setAttribute('role', tipo === 'error' ? 'alert' : 'status');
    el.textContent = texto;
    caja.appendChild(el);
    setTimeout(() => { el.classList.add('saliendo'); setTimeout(() => el.remove(), 250); }, tipo === 'error' ? 6000 : 3500);
  }

  function pintarDelta(el, actual, anterior, etiqueta, opciones = {}) {
    if (!el) return;
    el.className = 'pn-delta';
    const a = Number(actual) || 0;
    const b = Number(anterior) || 0;
    if (anterior === undefined || anterior === null || estado.periodo === 'general' && !opciones.forzar) {
      el.textContent = opciones.forzar ? '' : 'Histórico completo';
      el.classList.add('pn-delta--flat');
      return;
    }
    if (b === 0) {
      el.textContent = a > 0 ? `Sin datos ${etiqueta.replace('vs ', 'de ')}` : `Igual ${etiqueta}`;
      el.classList.add('pn-delta--flat');
      return;
    }
    const cambio = ((a - b) / Math.abs(b)) * 100;
    const flecha = cambio > 0.05 ? '▲' : (cambio < -0.05 ? '▼' : '•');
    el.textContent = `${flecha} ${Math.abs(cambio).toLocaleString('es-CO', { maximumFractionDigits: 1 })} % ${etiqueta}`;
    if (opciones.neutral || Math.abs(cambio) <= 0.05) el.classList.add('pn-delta--flat');
    else el.classList.add(cambio > 0 ? 'pn-delta--up' : 'pn-delta--down');
  }

  function prepararProductos(lista) {
    estado.productos = (Array.isArray(lista) ? lista : []).map(p => ({
      ...p,
      _busqueda: normalizar(`${p.codigo} ${p.nombre} ${p.categoria} ${p.proveedor_id ? p.proveedor_nombre : ''}`),
    }));
    estado.porId = new Map(estado.productos.map(p => [String(p.id), p]));
  }

  // --------------------------------------------------------------------------
  // Navegación entre secciones
  // --------------------------------------------------------------------------
  const SECCIONES = {
    hoy: ['Hoy', 'Lo que pasa en la tienda y lo que hay que hacer'],
    caja: ['Caja', 'Cobra en el mostrador: busca, suma y calcula el cambio'],
    pedidos: ['Pedidos de la tienda', 'Lo que los clientes piden desde la página por WhatsApp'],
    inventario: ['Inventario', 'Existencias, precios y ajustes rápidos'],
    reportes: ['Reportes', 'Cómo va el negocio por período'],
    proveedores: ['Proveedores', 'Pedido del día, recepción de mercancía y pagos'],
    usuarios: ['Usuarios', 'Personal con acceso al panel'],
    respaldos: ['Copias de seguridad', 'Descargar, guardar y restaurar copias cifradas'],
  };
  // Las vistas del servidor siguen redirigiendo a las secciones del diseño oficial.
  const ALIAS = { resumen: 'hoy', ventas: 'reportes' };

  window.mostrarSeccion = function (id) {
    let clave = String(id || 'hoy').replace('seccion-', '');
    clave = ALIAS[clave] || clave;
    if (!document.getElementById('seccion-' + clave)) clave = 'hoy';
    estado.seccion = clave;

    document.querySelectorAll('.pn-section').forEach(sec => {
      const activa = sec.id === 'seccion-' + clave;
      sec.hidden = !activa;
      sec.classList.toggle('active', activa);
    });
    document.querySelectorAll('.pp-nav-item[data-section]').forEach(btn => {
      const activa = btn.dataset.section === clave;
      btn.classList.toggle('active', activa);
      if (activa) btn.setAttribute('aria-current', 'page'); else btn.removeAttribute('aria-current');
    });
    const [titulo, sub] = SECCIONES[clave];
    setTexto('pnTitulo', titulo);
    setTexto('pnSubtitulo', sub);
    document.title = `${titulo} — Al Paso Frutería · Panel`;
    const periodo = document.getElementById('pnPeriodo');
    if (periodo) periodo.hidden = clave !== 'reportes';
    if (history.replaceState) history.replaceState(null, '', '#' + clave);
    window.scrollTo({ top: 0 });
    Object.values(estado.graficas).forEach(g => g && g.resize());
    if (clave === 'caja') setTimeout(() => document.getElementById('ppCajaBuscar')?.focus(), 60);
  };

  function irConFiltro(seccion, filtro) {
    window.mostrarSeccion(seccion);
    if (seccion === 'inventario' && filtro) {
      estado.inventario.filtro = filtro;
      estado.inventario.pagina = 1;
      activarFiltro('pnFiltrosInventario', filtro);
      renderInventario();
    } else if (seccion === 'proveedores' && filtro === 'pedido') {
      activarTab('pedido');
      const sw = document.getElementById('pnSoloPedidos');
      if (sw) { sw.checked = true; estado.soloPedidos = true; }
      filtrarPedidos();
    }
  }

  function activarFiltro(grupoId, filtro) {
    document.querySelectorAll(`#${grupoId} [data-filtro]`).forEach(b => {
      const activo = b.dataset.filtro === filtro;
      b.classList.toggle('active', activo);
      b.setAttribute('aria-pressed', String(activo));
    });
  }

  // --------------------------------------------------------------------------
  // Hoy
  // --------------------------------------------------------------------------
  function renderFecha() {
    const ahora = new Date();
    const hora = ahora.getHours();
    const saludo = hora < 12 ? 'Buenos días' : (hora < 19 ? 'Buenas tardes' : 'Buenas noches');
    const fecha = ahora.toLocaleDateString('es-CO', { weekday: 'long', day: 'numeric', month: 'long' });
    setTexto('ppFecha', `${saludo}, ${document.body.dataset.usuario || ''} · ${fecha}`);
  }

  function renderHoyCifras() {
    const d = (estado.datos.periodos_comparados || {}).dia || {};
    const ant = d.anterior || {};
    setTexto('ppHoyIngresos', cop(d.ingresos));
    setTexto('ppHoyVentas', String(d.ventas || 0));
    setTexto('ppHoyTicket', cop(d.ticket));
    setTexto('ppHoyGanancia', cop(d.ganancia));
    setTexto('ppHoyMargen', pct(d.margen_pct));
    const forzar = { forzar: true };
    pintarDelta(document.getElementById('ppHoyDelta'), d.ingresos, ant.ingresos ?? 0, 'vs ayer', forzar);
    pintarDelta(document.getElementById('ppHoyVentasDelta'), d.ventas, ant.ventas ?? 0, 'vs ayer', forzar);
    pintarDelta(document.getElementById('ppHoyTicketDelta'), d.ticket, ant.ticket ?? 0, 'vs ayer', forzar);
  }

  function renderTareas() {
    const lista = document.getElementById('ppTareas');
    if (!lista) return;
    const agotados = estado.productos.filter(p => p.agotado).length;
    const bajos = estado.productos.filter(p => !p.agotado && p.en_bajo_stock).length;
    const cambios = estado.productos.filter(p => p.cambio_precio_venta).length;
    const pend = estado.datos.pendientes || {};
    const pedidosTienda = estado.hoy ? estado.hoy.pedidos_tienda.length : null;

    const tareas = [];
    if (pedidosTienda) tareas.push({ tono: 'naranja', n: pedidosTienda, texto: 'pedidos de la tienda por confirmar', boton: 'Revisar', ir: 'pedidos' });
    if (agotados) tareas.push({ tono: 'rojo', n: agotados, texto: 'productos agotados', boton: 'Ver y pedir', ir: 'inventario', filtro: 'agotado' });
    if (bajos) tareas.push({ tono: 'ambar', n: bajos, texto: 'con stock bajo', boton: 'Ver', ir: 'inventario', filtro: 'bajo' });
    if (pend.pedidos_por_recibir) tareas.push({ tono: 'azul', n: pend.pedidos_por_recibir, texto: 'pedidos a proveedor por recibir', boton: 'Recibir', ir: 'proveedores', filtro: 'pedido' });
    if (cambios) tareas.push({ tono: 'gris', n: cambios, texto: 'precios cambiaron: cambia los habladores', boton: 'Imprimir', href: '/dashboard/op/habladores/?cambio=1' });
    if (estado.hoy && estado.hoy.es_admin) {
      const ultima = estado.hoy.ultima_copia ? new Date(estado.hoy.ultima_copia) : null;
      const horas = ultima ? (Date.now() - ultima.getTime()) / 36e5 : Infinity;
      if (horas > 24) {
        tareas.push({ tono: 'gris', n: '!', texto: ultima ? 'La última copia de seguridad tiene más de un día' : 'Aún no hay copias de seguridad en el servidor', boton: 'Hacer copia', ir: 'respaldos' });
      }
    }

    setTexto('ppTareasResumen', tareas.length ? `${tareas.length} pendiente${tareas.length === 1 ? '' : 's'}` : '');
    if (!tareas.length) {
      lista.innerHTML = '<li class="pp-tarea pp-tarea--lista"><span class="pp-tarea-num">✓</span><p>Todo al día. Buen trabajo.</p></li>';
      return;
    }
    lista.innerHTML = tareas.map(t => `
      <li class="pp-tarea pp-tarea--${t.tono}">
        <span class="pp-tarea-num pb-serif">${esc(t.n)}</span>
        <p>${esc(t.texto)}</p>
        ${t.href
          ? `<a class="pp-boton-fila" href="${esc(t.href)}" target="_blank" rel="noopener">${esc(t.boton)} ↗</a>`
          : `<button type="button" class="pp-boton-fila" data-ir="${esc(t.ir)}"${t.filtro ? ` data-filtro="${esc(t.filtro)}"` : ''}>${esc(t.boton)}</button>`}
      </li>`).join('');
  }

  function renderUltimas() {
    const lista = document.getElementById('ppUltimas');
    if (!lista) return;
    const filas = (estado.ventas || []).slice(0, 7);
    lista.innerHTML = filas.length ? filas.map(v => `
      <li>
        <span><strong>#${Number(v.id_venta)}</strong> <small>${esc(v.hora_str)}${v.es_hoy ? '' : ` · ${esc(v.fecha_str)}`} · ${esc(v.origen_venta)}</small></span>
        <span>${cop(v.total_neto)} ${insigniaVenta(v.estado_venta)}</span>
      </li>`).join('') : '<li class="pp-vacio">Aún no hay ventas.</li>';
  }

  function insigniaVenta(e) {
    const est = e || 'Completada';
    const clase = est === 'Completada' ? 'pp-estado--ok' : (est === 'Pendiente' ? 'pp-estado--alerta' : '');
    return `<span class="pp-estado ${clase}">${esc(est)}</span>`;
  }

  async function cargarHoy() {
    try {
      estado.hoy = await pedirJson('/dashboard/op/hoy/');
    } catch (e) {
      estado.hoy = estado.hoy || { pedidos_tienda: [], por_hora: { hoy: [], ayer: [] }, mas_vendidos: [] };
    }
    renderTareas();
    renderHoras();
    renderPedidosTienda();
    renderRapidos();
  }

  // --------------------------------------------------------------------------
  // Gráficas
  // --------------------------------------------------------------------------
  const COLORES = (() => {
    const css = getComputedStyle(document.body);
    const v = (n, d) => (css.getPropertyValue(n) || d).trim();
    return {
      serie1: v('--pn-serie-1', '#2a78d6'), serie2: v('--pn-serie-2', '#eb6834'),
      neutra: v('--pn-serie-neutra', '#b9b19c'), texto: v('--pn-text-2', '#4A463D'), texto3: v('--pn-text-3', '#7A7466'), grid: '#ece6d6',
    };
  })();

  function configurarChartJs() {
    if (typeof Chart === 'undefined') return;
    Chart.defaults.font.family = "'Inter', system-ui, sans-serif";
    Chart.defaults.font.size = 12;
    Chart.defaults.color = COLORES.texto;
    Chart.defaults.plugins.tooltip.backgroundColor = '#1B1A17';
    Chart.defaults.plugins.tooltip.padding = 10;
    Chart.defaults.plugins.tooltip.cornerRadius = 3;
    Chart.defaults.plugins.legend.labels.boxWidth = 10;
    Chart.defaults.plugins.legend.labels.boxHeight = 10;
  }

  const ejeDinero = {
    beginAtZero: true,
    grid: { color: COLORES.grid, drawTicks: false },
    border: { display: false },
    ticks: { callback: (v) => copCorto(v), padding: 8, color: COLORES.texto3, maxTicksLimit: 5 },
  };

  function grafica(clave, canvasId, config) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === 'undefined') return;
    const actual = estado.graficas[clave];
    if (actual) {
      actual.data.labels = config.data.labels;
      config.data.datasets.forEach((ds, i) => {
        if (actual.data.datasets[i]) { actual.data.datasets[i].data = ds.data; actual.data.datasets[i].label = ds.label; }
      });
      actual.options = config.options;
      actual.update();
      return;
    }
    estado.graficas[clave] = new Chart(canvas, config);
  }

  function renderHoras() {
    const horas = (estado.hoy && estado.hoy.por_hora) || { hoy: [], ayer: [] };
    const desde = 6;
    const hasta = 20;
    const etiquetas = [];
    for (let h = desde; h <= hasta; h++) etiquetas.push(`${h % 12 === 0 ? 12 : h % 12}${h < 12 ? 'a' : 'p'}`);
    const recorte = (arr) => etiquetas.map((_, i) => Number((arr || [])[desde + i]) || 0);
    grafica('horas', 'ppChartHoras', {
      data: {
        labels: etiquetas,
        datasets: [
          { type: 'bar', label: 'Hoy', data: recorte(horas.hoy), backgroundColor: '#4CAF70', borderRadius: 2, maxBarThickness: 16, order: 2 },
          { type: 'line', label: 'Ayer', data: recorte(horas.ayer), borderColor: 'rgba(240, 235, 216, .75)', borderDash: [4, 4], borderWidth: 2, pointRadius: 0, tension: 0.3, order: 1 },
        ],
      },
      options: {
        // Va sobre el bloque verde oscuro: textos y líneas claros.
        responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { position: 'top', align: 'end', labels: { color: 'rgba(240, 235, 216, .85)' } },
          tooltip: { callbacks: { label: (c) => ` ${c.dataset.label}: ${cop(c.raw)}` } },
        },
        scales: {
          x: { grid: { display: false }, border: { display: false }, ticks: { color: 'rgba(240, 235, 216, .6)', maxRotation: 0 } },
          y: { beginAtZero: true, border: { display: false }, grid: { color: 'rgba(255, 255, 255, .1)', drawTicks: false },
               ticks: { callback: (v) => copCorto(v), padding: 8, color: 'rgba(240, 235, 216, .6)', maxTicksLimit: 4 } },
        },
      },
    });
  }

  // --------------------------------------------------------------------------
  // Reportes (período, cifras, gráficas e historial)
  // --------------------------------------------------------------------------
  const TEXTO_PERIODO = { dia: 'hoy', mes: 'este mes', anio: 'este año', general: 'en total' };
  const TEXTO_ANTERIOR = { dia: 'vs ayer', mes: 'vs mes anterior', anio: 'vs año anterior', general: '' };
  const datosPeriodo = () => (estado.datos.periodos_comparados || {})[estado.periodo] || { ingresos: 0, ganancia: 0, costo: 0, ventas: 0, ticket: 0, margen_pct: 0 };

  function renderPeriodo() {
    document.querySelectorAll('#pnPeriodo button').forEach(b => {
      const activo = b.dataset.periodo === estado.periodo;
      b.classList.toggle('active', activo);
      b.setAttribute('aria-pressed', String(activo));
    });
    document.querySelectorAll('[data-texto-periodo]').forEach(el => { el.textContent = TEXTO_PERIODO[estado.periodo]; });
    const p = datosPeriodo();
    const ant = p.anterior;
    const et = TEXTO_ANTERIOR[estado.periodo];
    setTexto('pnKpiIngresos', cop(p.ingresos));
    setTexto('pnKpiVentasN', `${p.ventas} ${p.ventas === 1 ? 'venta' : 'ventas'}`);
    setTexto('pnKpiGanancia', cop(p.ganancia));
    setTexto('pnKpiMargen', pct(p.margen_pct));
    setTexto('pnKpiTicket', cop(p.ticket));
    setTexto('pnKpiCosto', cop(p.costo));
    pintarDelta(document.getElementById('pnDeltaIngresos'), p.ingresos, ant && ant.ingresos, et);
    pintarDelta(document.getElementById('pnDeltaGanancia'), p.ganancia, ant && ant.ganancia, et);
    pintarDelta(document.getElementById('pnDeltaTicket'), p.ticket, ant && ant.ticket, et);
    pintarDelta(document.getElementById('pnDeltaCosto'), p.costo, ant && ant.costo, et, { neutral: true });
    renderTop();
    renderMedios();
    renderTablaVentas();
  }

  function renderSerie() {
    const serie = estado.datos.serie_30_dias || [];
    grafica('serie', 'pnChartSerie', {
      data: {
        labels: serie.map(d => d.etiqueta),
        datasets: [
          { type: 'bar', label: 'Ingresos', data: serie.map(d => d.ingresos), backgroundColor: COLORES.serie1, borderRadius: 2, maxBarThickness: 16, order: 2 },
          { type: 'line', label: 'Ganancia', data: serie.map(d => d.ganancia), borderColor: COLORES.serie2, backgroundColor: COLORES.serie2, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.25, order: 1 },
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { position: 'top', align: 'end' },
          tooltip: { callbacks: {
            title: (items) => { const d = serie[items[0].dataIndex]; return d ? `${d.etiqueta} · ${d.ventas} ${d.ventas === 1 ? 'venta' : 'ventas'}` : ''; },
            label: (c) => ` ${c.dataset.label}: ${cop(c.raw)}`,
          } },
        },
        scales: { x: { grid: { display: false }, border: { display: false }, ticks: { autoSkip: true, maxTicksLimit: 10, maxRotation: 0, color: COLORES.texto3 } }, y: ejeDinero },
      },
    });
    const tabla = document.getElementById('pnTablaSerie');
    if (tabla) tabla.innerHTML = serie.slice().reverse().map(d => `<tr><td>${esc(d.etiqueta)}</td><td class="num">${d.ventas}</td><td class="num">${cop(d.ingresos)}</td><td class="num">${cop(d.ganancia)}</td></tr>`).join('');
  }

  function renderTop() {
    const estimado = estado.datos.top_productos_es_estimado;
    const lista = estimado ? (estado.datos.top_productos_catalogo || []) : ((estado.datos.top_productos || {})[estado.periodo] || []);
    setTexto('pnTopSub', estimado ? 'Estimado por unidad (aún no hay ventas con detalle)' : `Top 10 por ganancia ${TEXTO_PERIODO[estado.periodo]}`);
    const canvas = document.getElementById('pnChartTop');
    const vacio = document.getElementById('pnTopVacio');
    if (vacio) vacio.hidden = lista.length > 0;
    if (canvas) canvas.parentElement.hidden = lista.length === 0;
    if (!lista.length) return;
    const recortar = (t) => (t.length > 20 ? t.slice(0, 19) + '…' : t);
    grafica('top', 'pnChartTop', {
      type: 'bar',
      data: { labels: lista.map(p => recortar(p.nombre)), datasets: [{ label: 'Ganancia', data: lista.map(p => p.ganancia), backgroundColor: COLORES.serie2, borderRadius: 2, maxBarThickness: 18 }] },
      options: {
        indexAxis: 'y', responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false }, tooltip: { callbacks: { title: (i) => lista[i[0].dataIndex]?.nombre || '', label: (c) => ` Ganancia: ${cop(c.raw)}` } } },
        scales: { x: { ...ejeDinero, ticks: { ...ejeDinero.ticks, maxTicksLimit: 4 } }, y: { grid: { display: false }, border: { display: false } } },
      },
    });
  }

  function renderMedios() {
    const lista = (estado.datos.medios_pago || {})[estado.periodo] || [];
    const canvas = document.getElementById('pnChartMedios');
    const vacio = document.getElementById('pnMediosVacio');
    if (vacio) vacio.hidden = lista.length > 0;
    if (canvas) canvas.parentElement.hidden = lista.length === 0;
    if (!lista.length) return;
    grafica('medios', 'pnChartMedios', {
      type: 'bar',
      data: { labels: lista.map(m => m.medio), datasets: [{ label: 'Ingresos', data: lista.map(m => m.ingresos), backgroundColor: COLORES.serie1, borderRadius: 2, maxBarThickness: 20 }] },
      options: {
        indexAxis: 'y', responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => ` ${cop(c.raw)} · ${lista[c.dataIndex].ventas} venta(s)` } } },
        scales: { x: { ...ejeDinero, ticks: { ...ejeDinero.ticks, maxTicksLimit: 4 } }, y: { grid: { display: false }, border: { display: false } } },
      },
    });
  }

  function renderValorInventario() {
    const inv = estado.datos.inventario || {};
    const costo = Math.max(0, Number(inv.inversion) || 0);
    const ganancia = Math.max(0, Number(inv.ganancia) || 0);
    const total = costo + ganancia;
    const c = document.getElementById('pnStackCosto');
    const g = document.getElementById('pnStackGanancia');
    if (c) c.style.width = total ? `${(costo / total) * 100}%` : '0';
    if (g) g.style.width = total ? `${(ganancia / total) * 100}%` : '0';
  }

  function ventaEnPeriodo(v) {
    if (estado.periodo === 'dia') return v.es_hoy;
    if (estado.periodo === 'mes') return v.es_mes;
    if (estado.periodo === 'anio') return v.es_anio;
    return true;
  }

  function renderTablaVentas() {
    const tbody = document.getElementById('pnVentasBody');
    if (!tbody) return;
    const filtro = estado.ventasTabla.filtro;
    const filas = (estado.ventas || []).filter(v => ventaEnPeriodo(v) && (filtro === 'todos' || (v.estado_venta || 'Completada') === filtro));
    const paginas = Math.max(1, Math.ceil(filas.length / POR_PAGINA));
    estado.ventasTabla.pagina = Math.min(estado.ventasTabla.pagina, paginas);
    const inicio = (estado.ventasTabla.pagina - 1) * POR_PAGINA;
    const pagina = filas.slice(inicio, inicio + POR_PAGINA);
    tbody.innerHTML = pagina.length ? pagina.map(v => {
      const anulada = v.estado_venta === 'Anulada';
      const ganancia = anulada ? '<span class="pp-sub">—</span>'
        : `${cop(v.ganancia_estimada)}${v.es_ganancia_exacta ? '' : ' <small class="pp-sub" title="Venta sin detalle de productos">estimada</small>'}`;
      const eliminar = ES_ADMIN ? `<button type="button" class="pp-boton-fila pp-boton-fila--peligro" data-id="${Number(v.id_venta)}" data-total="${Number(v.total_neto)}" data-cajero="${esc(v.cajero)}" onclick="abrirModalEliminarVenta(this)">Eliminar</button>` : '';
      return `
        <tr>
          <td data-titulo="Venta"><strong>#${Number(v.id_venta)}</strong>${v.id_cliente ? `<small class="pp-sub">Cliente #${Number(v.id_cliente)}</small>` : ''}</td>
          <td data-titulo="Fecha">${esc(v.fecha_str)}<small class="pp-sub">${esc(v.hora_str)}</small></td>
          <td data-titulo="Cajero">${esc(v.cajero)}</td>
          <td data-titulo="Canal">${esc(v.origen_venta)}<small class="pp-sub">${esc(v.medio_pago)}</small></td>
          <td data-titulo="Total" class="num"><strong>${cop(v.total_neto)}</strong>${Number(v.descuento) > 0 ? `<small class="pp-sub">Desc. ${cop(v.descuento)}</small>` : ''}</td>
          <td data-titulo="Ganancia" class="num">${ganancia}</td>
          <td data-titulo="Estado">${insigniaVenta(v.estado_venta)}</td>
          <td class="acciones">
            <a class="pp-boton-fila" href="/dashboard/venta/${Number(v.id_venta)}/recibo/" target="_blank" rel="noopener">Recibo</a>
            <button type="button" class="pp-boton-fila" data-id="${Number(v.id_venta)}" data-cliente="${v.id_cliente ? Number(v.id_cliente) : ''}"
              data-origen="${esc(v.origen_venta)}" data-medio="${esc(v.medio_pago)}" data-subtotal="${Number(v.subtotal)}"
              data-descuento="${Number(v.descuento)}" data-total="${Number(v.total_neto)}" data-estado="${esc(v.estado_venta)}"
              onclick="abrirModalEditarVenta(this)">Editar</button>
            ${eliminar}
          </td>
        </tr>`;
    }).join('') : '<tr><td colspan="8" class="pp-vacio">No hay ventas con estos filtros.</td></tr>';
    pintarPaginas('pnTablaVentas', filas.length, estado.ventasTabla.pagina, (p) => { estado.ventasTabla.pagina = p; renderTablaVentas(); });
  }

  function pintarPaginas(tablaId, total, pagina, alCambiar) {
    const cont = document.querySelector(`[data-pager-de="${tablaId}"]`);
    if (!cont) return;
    const paginas = Math.max(1, Math.ceil(total / POR_PAGINA));
    if (total <= POR_PAGINA) { cont.innerHTML = total ? `<span>${total} ${total === 1 ? 'registro' : 'registros'}</span>` : ''; return; }
    const desde = (pagina - 1) * POR_PAGINA + 1;
    const hasta = Math.min(total, pagina * POR_PAGINA);
    cont.innerHTML = `
      <span>${desde}–${hasta} de ${total}</span>
      <span class="pp-paginas-botones">
        <button type="button" data-p="${pagina - 1}" ${pagina <= 1 ? 'disabled' : ''}>‹ Anterior</button>
        <span>Página ${pagina} de ${paginas}</span>
        <button type="button" data-p="${pagina + 1}" ${pagina >= paginas ? 'disabled' : ''}>Siguiente ›</button>
      </span>`;
    cont.querySelectorAll('button[data-p]').forEach(b => b.addEventListener('click', () => alCambiar(Number(b.dataset.p))));
  }

  // --------------------------------------------------------------------------
  // Buscador con sugerencias (inventario y caja)
  // --------------------------------------------------------------------------
  function puntaje(p, t) {
    const nombre = normalizar(p.nombre);
    const codigo = normalizar(p.codigo);
    if (codigo === t) return 0;
    if (nombre.startsWith(t)) return 1;
    if (nombre.split(/[\s(/-]+/).some(w => w.startsWith(t))) return 2;
    if (codigo.startsWith(t)) return 3;
    if (p._busqueda.includes(t)) return 4;
    return -1;
  }

  function buscarProductos(texto) {
    const t = normalizar(texto).trim();
    if (!t) return [];
    const res = [];
    estado.productos.forEach(p => { const s = puntaje(p, t); if (s >= 0) res.push([s, p]); });
    res.sort((a, b) => a[0] - b[0] || String(a[1].nombre).localeCompare(String(b[1].nombre), 'es'));
    return res.map(r => r[1]);
  }

  function resaltar(texto, termino) {
    const letras = [...String(texto || '')];
    const normal = letras.map(c => c.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, ''));
    const t = normalizar(termino).trim();
    if (!t || normal.some(c => c.length !== 1)) return esc(texto);
    const pos = normal.join('').indexOf(t);
    if (pos < 0) return esc(texto);
    return `${esc(letras.slice(0, pos).join(''))}<mark>${esc(letras.slice(pos, pos + t.length).join(''))}</mark>${esc(letras.slice(pos + t.length).join(''))}`;
  }

  function insigniaStock(p) {
    const u = esc(p.unidad_medida || 'kg');
    if (p.agotado) return '<span class="pp-estado pp-estado--peligro">Agotado</span>';
    if (p.en_bajo_stock) return `<span class="pp-estado pp-estado--alerta">${numero(p.stock_actual)} ${u}</span>`;
    return `<span class="pp-estado pp-estado--ok">${numero(p.stock_actual)} ${u}</span>`;
  }

  /**
   * Conecta un campo de búsqueda con su lista de sugerencias.
   * alElegir(producto) se llama al tocar una sugerencia o con Enter; alVerTodos(texto) es opcional.
   */
  function crearBuscador({ input, caja, maximo = 8, alElegir, alVerTodos, alVaciar }) {
    if (!input || !caja) return null;
    const b = { resultados: [], activo: -1, texto: '' };

    function pintar() {
      if (!b.texto.trim()) { cerrar(); return; }
      const visibles = b.resultados.slice(0, maximo);
      if (b.activo >= visibles.length) b.activo = visibles.length ? 0 : -1;
      const total = b.resultados.length;
      caja.innerHTML = !total ? `<p class="pp-sug-vacio">Ningún producto coincide con «${esc(b.texto)}».</p>` :
        `<p class="pp-sug-cabeza">${total} ${total === 1 ? 'producto' : 'productos'}${total > maximo ? ` · los ${maximo} más parecidos` : ''}</p>`
        + visibles.map((p, i) => `
          <button type="button" class="pp-sug${i === b.activo ? ' active' : ''}" role="option" id="${caja.id}-${i}" data-i="${i}" aria-selected="${i === b.activo}">
            <span class="pp-sug-inicial" aria-hidden="true">${esc((p.nombre || '?').charAt(0).toUpperCase())}</span>
            <span class="pp-sug-nombre"><strong>${resaltar(p.nombre, b.texto)}</strong><small>#${resaltar(p.codigo, b.texto)} · ${esc(p.categoria || 'General')}</small></span>
            <span>${insigniaStock(p)}</span>
            <span class="pp-sug-precio"><strong>${cop(p.precio_efectivo)}</strong><small>por ${esc(p.unidad_medida || 'kg')}</small></span>
          </button>`).join('')
        + (alVerTodos && total > 1 ? `<button type="button" class="pp-sug-todos" data-todos>Ver los ${total} en la tabla →</button>` : '');
      caja.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      if (b.activo >= 0) input.setAttribute('aria-activedescendant', `${caja.id}-${b.activo}`);
    }
    function cerrar() {
      caja.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
      b.activo = -1;
    }
    function elegir(i) {
      const p = b.resultados[i];
      if (!p) return;
      input.value = '';
      b.texto = '';
      cerrar();
      alElegir(p);
    }
    input.addEventListener('input', () => {
      b.texto = input.value;
      b.resultados = buscarProductos(input.value);
      b.activo = b.resultados.length ? 0 : -1;
      pintar();
    });
    input.addEventListener('focus', () => { if (input.value.trim()) pintar(); });
    input.addEventListener('blur', () => setTimeout(cerrar, 120));
    input.addEventListener('search', () => { if (!input.value) { cerrar(); alVaciar && alVaciar(); } });
    input.addEventListener('keydown', (e) => {
      const n = Math.min(b.resultados.length, maximo);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        if (!n) return;
        e.preventDefault();
        b.activo = (b.activo + (e.key === 'ArrowDown' ? 1 : -1) + n) % n;
        pintar();
        document.getElementById(`${caja.id}-${b.activo}`)?.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (!caja.hidden && b.activo >= 0) elegir(b.activo);
        else if (alVerTodos && input.value.trim()) { alVerTodos(input.value); cerrar(); }
      } else if (e.key === 'Escape' && !caja.hidden) {
        e.preventDefault();
        cerrar();
      }
    });
    caja.addEventListener('mousedown', (e) => {
      const item = e.target.closest('.pp-sug');
      const todos = e.target.closest('[data-todos]');
      if (!item && !todos) return;
      e.preventDefault();
      if (item) elegir(Number(item.dataset.i));
      else { alVerTodos(input.value); cerrar(); }
    });
    return {
      refrescar() { if (b.texto.trim()) { b.resultados = buscarProductos(b.texto); if (!caja.hidden) pintar(); } },
    };
  }

  // --------------------------------------------------------------------------
  // Inventario
  // --------------------------------------------------------------------------
  const ORDEN = {
    nombre: p => (p.nombre || '').toLowerCase(),
    stock: p => Number(p.stock_actual) || 0,
    precio: p => Number(p.precio_efectivo) || 0,
    margen: p => Number(p.porcentaje_margen) || 0,
  };

  function tipo(p) { const t = String(p.tipo_item || 'P').toUpperCase(); return t === 'H' ? 'P' : t; }
  function coincideFiltro(p, filtro) {
    switch (filtro) {
      case 'P': case 'G': case 'E': return tipo(p) === filtro;
      case 'cambio': return Boolean(p.cambio_precio_venta);
      case 'oferta': return Boolean(p.en_oferta);
      case 'bajo': return Boolean(p.en_bajo_stock);
      case 'agotado': return Boolean(p.agotado);
      default: return true;
    }
  }

  function listaInventario() {
    const { filtro, orden, dir, termino } = estado.inventario;
    const lista = estado.productos.filter(p => coincideFiltro(p, filtro) && (!termino || p._busqueda.includes(termino)));
    if (orden && ORDEN[orden]) {
      const f = dir === 'asc' ? 1 : -1;
      lista.sort((a, b) => { const va = ORDEN[orden](a); const vb = ORDEN[orden](b); return (typeof va === 'string' ? va.localeCompare(vb, 'es') : va - vb) * f; });
    }
    return lista;
  }

  function filaInventario(p) {
    const u = esc(p.unidad_medida || 'kg');
    const id = Number(p.id);
    const abierto = estado.inventario.abiertos.has(String(p.id));
    const seleccionado = estado.inventario.seleccion.has(String(p.id));
    const margen = Number(p.porcentaje_margen) || 0;
    const tonoMargen = margen >= 30 ? 'ok' : (margen >= 15 ? 'alerta' : 'peligro');
    // Una oferta solo aplica si rebaja el precio; si quedó mayor (p. ej. tras importar el Excel) se avisa.
    const ofertaVigente = p.en_oferta && Number(p.precio_oferta) > 0 && Number(p.precio_oferta) < Number(p.precio_venta_unitario);
    const precio = ofertaVigente
      ? `<strong class="pp-oferta-texto">${cop(p.precio_oferta)}</strong><s class="pp-sub">${cop(p.precio_venta_unitario)}</s>`
      : `<strong>${cop(p.precio_venta_unitario)}</strong>${p.en_oferta ? `<small class="pp-sub pp-alerta-texto" title="El precio de oferta (${cop(p.precio_oferta)}) no es menor que el normal: la tienda cobra el precio normal">Oferta sin efecto</small>` : ''}`;
    const cambio = p.cambio_precio_venta
      ? `<small class="pp-sub ${Number(p.diferencia_precio_venta) > 0 ? 'pp-alerta-texto' : 'pp-ok'}">${Number(p.diferencia_precio_venta) > 0 ? '▲' : '▼'} antes ${cop(p.precio_venta_anterior)}</small>` : '';
    const minimo = Number(p.stock_minimo) > 0
      ? `<span class="pp-medidor ${p.en_bajo_stock ? 'pp-medidor--alerta' : ''}" title="Mínimo ${numero(p.stock_minimo)} ${u}"><i style="width:${Math.max(4, Math.min(100, (Number(p.stock_actual) / (Number(p.stock_minimo) * 2)) * 100))}%"></i></span>` : '';
    const eliminar = ES_ADMIN ? `<button type="button" class="pp-menu-fila-item pp-menu-fila-item--peligro" data-id="${id}" data-nombre="${esc(p.nombre)}" onclick="abrirModalEliminar(this)">Eliminar</button>` : '';
    return `
      <tr class="pn-row${seleccionado ? ' pp-fila-seleccionada' : ''}" data-id="${id}">
        <td class="pp-col-check"><input type="checkbox" data-seleccionar ${seleccionado ? 'checked' : ''} aria-label="Seleccionar ${esc(p.nombre)}"></td>
        <td data-titulo="Producto">
          <div class="pp-producto">
            <strong>${esc(p.nombre)}</strong>
            <small class="pp-sub">#${esc(p.codigo)} · ${esc(p.categoria || 'General')}${p.visible_en_tienda ? '' : ' · <em>oculto en tienda</em>'}</small>
          </div>
        </td>
        <td data-titulo="Existencias">
          <div class="pp-existencias">
            ${p.agotado ? '<span class="pp-estado pp-estado--peligro">Agotado</span>' : `<span><strong>${numero(p.stock_actual)}</strong> ${u}</span>`}
            ${minimo}
            <button type="button" class="pp-ajustar" data-ajustar aria-label="Ajustar existencias de ${esc(p.nombre)}">Ajustar</button>
          </div>
        </td>
        <td data-titulo="Precio" class="num">${precio}<small class="pp-sub">por ${u}</small>${cambio}</td>
        <td data-titulo="Margen" class="num"><span class="pp-estado pp-estado--${tonoMargen}">${pct(margen)}</span><small class="pp-sub">${cop(p.margen_unitario)} / ${u}</small></td>
        <td data-titulo="Estado rápido">
          <div class="pp-interruptores">
            <button type="button" class="pp-conmutador${p.en_oferta ? ' activo' : ''}" data-rapido="${p.en_oferta ? 'oferta_off' : 'oferta_on'}" aria-pressed="${Boolean(p.en_oferta)}" title="${p.en_oferta ? 'Quitar la oferta' : 'Activar la oferta (necesita precio de oferta)'}">Oferta</button>
            <button type="button" class="pp-conmutador${p.agotado ? ' activo activo--peligro' : ''}" data-rapido="${p.agotado ? 'disponible' : 'agotado'}" aria-pressed="${Boolean(p.agotado)}" title="${p.agotado ? 'Marcar disponible' : 'Marcar agotado'}">Agotado</button>
          </div>
        </td>
        <td class="acciones">
          <button type="button" class="pp-boton-fila" data-detalle aria-expanded="${abierto}">Detalle</button>
          <button type="button" class="pp-boton-fila"
            data-id="${id}" data-codigo="${esc(p.codigo_original)}" data-tipo="${esc(p.tipo_item || 'P')}"
            data-proveedor="${p.proveedor_id ?? ''}" data-nombre="${esc(p.nombre)}" data-categoria="${p.categoria_id ?? ''}"
            data-costo-bulto="${Number(p.costo_bulto) || 0}" data-medida-bulto="${Number(p.medida_bulto) || 0}"
            data-merma="${Number(p.merma_kg) || 0}" data-factor-utilidad="${Number(p.factor_utilidad) || 0}"
            data-redondeo="${p.redondeo_comercial ? 'true' : 'false'}" data-modo-redondeo="${esc(p.modo_redondeo || 'cercano')}"
            data-costo="${Number(p.costo_compra) || 0}" data-precio="${Number(p.precio_venta_unitario) || 0}"
            data-oferta="${p.en_oferta ? 'true' : 'false'}" data-precio-oferta="${p.precio_oferta ?? ''}"
            data-stock="${Number(p.stock_actual) || 0}" data-stock-min="${Number(p.stock_minimo) || 0}"
            data-unidad="${u}" data-origen="${esc(p.origen)}" data-imagen="${esc(p.imagen_url)}" data-estado="${esc(p.estado)}"
            onclick="abrirModalEditar(this)">Editar</button>
          ${eliminar}
        </td>
      </tr>
      <tr class="pp-fila-detalle"${abierto ? '' : ' hidden'}>
        <td colspan="7">
          <dl class="pp-detalle">
            <div><dt>Proveedor</dt><dd>${esc(p.proveedor_id ? p.proveedor_nombre : 'Sin asignar')}</dd></div>
            <div><dt>Costo unitario</dt><dd>${cop(p.costo_compra)} / ${u}</dd></div>
            <div><dt>Costo del bulto</dt><dd>${cop(p.costo_bulto)}</dd></div>
            <div><dt>Medida del bulto</dt><dd>${numero(p.medida_bulto)} ${u}</dd></div>
            <div><dt>Merma</dt><dd>${numero(p.merma_kg)} ${u}</dd></div>
            <div><dt>Útil por bulto</dt><dd>${numero(p.unidades_utiles_bulto)} ${u}</dd></div>
            <div><dt>Factor de utilidad</dt><dd>×${(Number(p.factor_utilidad) || 0).toLocaleString('es-CO', { minimumFractionDigits: 2 })}</dd></div>
            <div><dt>Precio exacto</dt><dd>${cop(p.precio_venta_calculado_exacto)}</dd></div>
            <div><dt>Stock mínimo</dt><dd>${numero(p.stock_minimo)} ${u}</dd></div>
            <div><dt>Origen</dt><dd>${esc(p.origen || '—')}</dd></div>
          </dl>
        </td>
      </tr>`;
  }

  function renderInventario() {
    const tbody = document.querySelector('#pnTablaInventario tbody');
    if (!tbody) return;
    const lista = listaInventario();
    pintarNotaBusqueda(lista.length);
    const paginas = Math.max(1, Math.ceil(lista.length / POR_PAGINA));
    estado.inventario.pagina = Math.min(estado.inventario.pagina, paginas);
    const inicio = (estado.inventario.pagina - 1) * POR_PAGINA;
    const pagina = lista.slice(inicio, inicio + POR_PAGINA);
    tbody.innerHTML = !estado.productos.length ? '<tr><td colspan="7" class="pp-vacio">Aún no hay productos. Usa «+ Producto».</td></tr>'
      : (!lista.length ? '<tr><td colspan="7" class="pp-vacio">Ningún producto coincide con la búsqueda o el filtro.</td></tr>' : pagina.map(filaInventario).join(''));
    const todos = document.getElementById('ppSelTodos');
    if (todos) todos.checked = pagina.length > 0 && pagina.every(p => estado.inventario.seleccion.has(String(p.id)));
    pintarPaginas('pnTablaInventario', lista.length, estado.inventario.pagina, (p) => {
      estado.inventario.pagina = p;
      renderInventario();
      document.getElementById('pnTablaInventario')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    pintarSeleccion();
  }

  function renderConteos() {
    document.querySelectorAll('#pnFiltrosInventario [data-filtro]').forEach(b => {
      const n = b.querySelector('span');
      if (n) n.textContent = estado.productos.filter(p => coincideFiltro(p, b.dataset.filtro)).length;
    });
    const nav = document.getElementById('ppNavInventario');
    if (nav) {
      const n = estado.productos.filter(p => p.agotado || p.en_bajo_stock).length;
      nav.textContent = n;
      nav.hidden = n === 0;
    }
  }

  function pintarNotaBusqueda(cantidad) {
    const nota = document.getElementById('pnNotaBusqueda');
    if (!nota) return;
    nota.hidden = !estado.inventario.termino;
    if (estado.inventario.termino) {
      nota.innerHTML = `Mostrando ${cantidad} ${cantidad === 1 ? 'producto' : 'productos'} con «${esc(estado.inventario.textoTabla || estado.inventario.termino)}». <button type="button" class="pp-enlace" data-quitar-busqueda>Quitar búsqueda</button>`;
    }
  }

  function irAProducto(id) {
    const inv = estado.inventario;
    let lista = listaInventario();
    if (!lista.some(p => String(p.id) === String(id))) {
      inv.filtro = 'todos';
      inv.termino = '';
      activarFiltro('pnFiltrosInventario', 'todos');
      lista = listaInventario();
    }
    const indice = lista.findIndex(p => String(p.id) === String(id));
    if (indice < 0) return;
    inv.pagina = Math.floor(indice / POR_PAGINA) + 1;
    renderInventario();
    const fila = document.querySelector(`#pnTablaInventario tr.pn-row[data-id="${Number(id)}"]`);
    if (!fila) return;
    fila.scrollIntoView({ behavior: 'smooth', block: 'center' });
    fila.classList.remove('pp-fila-encontrada');
    void fila.offsetWidth;
    fila.classList.add('pp-fila-encontrada');
    setTimeout(() => fila.classList.remove('pp-fila-encontrada'), 3200);
  }

  function pintarSeleccion() {
    const n = estado.inventario.seleccion.size;
    const barra = document.getElementById('ppSeleccion');
    if (barra) barra.hidden = n === 0;
    setTexto('ppSeleccionTexto', `${n} ${n === 1 ? 'producto seleccionado' : 'productos seleccionados'}`);
  }

  function actualizarProducto(datos) {
    const p = estado.porId.get(String(datos.id));
    if (!p) return;
    p.stock_actual = datos.stock_actual;
    p.estado = datos.estado;
    p.agotado = datos.agotado;
    p.en_oferta = datos.en_oferta;
    p.precio_efectivo = datos.precio_efectivo;
    p.en_bajo_stock = Number(p.stock_minimo) > 0 && Number(p.stock_actual) <= Number(p.stock_minimo);
    renderInventario();
    renderConteos();
    renderTareas();
  }

  async function accionRapida(id, accion, boton) {
    if (boton) boton.disabled = true;
    try {
      const r = await enviarJson(`/dashboard/op/producto/${Number(id)}/rapido/`, { accion });
      actualizarProducto(r.producto);
      const textos = { oferta_on: 'Oferta activada', oferta_off: 'Oferta quitada', agotado: 'Marcado como agotado', disponible: 'Marcado como disponible' };
      aviso(`${r.producto.nombre}: ${textos[accion]}.`);
    } catch (e) {
      aviso(e.message, 'error');
      if (boton) boton.disabled = false;
    }
  }

  // Panelito de ajuste de stock
  const ajuste = { id: null };
  function abrirAjuste(id, ancla) {
    const p = estado.porId.get(String(id));
    const panel = document.getElementById('ppAjuste');
    if (!p || !panel) return;
    ajuste.id = String(id);
    setTexto('ppAjusteTitulo', p.nombre);
    setTexto('ppAjusteActual', `Hay ${numero(p.stock_actual)} ${p.unidad_medida || 'kg'} en el sistema`);
    const cantidad = document.getElementById('ppAjusteCantidad');
    cantidad.value = '';
    cantidad.step = String(paso(p.unidad_medida));
    document.getElementById('ppAjusteError').hidden = true;
    panel.hidden = false;
    const r = ancla.getBoundingClientRect();
    const ancho = panel.offsetWidth;
    const alto = panel.offsetHeight;
    const abajo = r.bottom + 6 + alto < window.innerHeight;
    panel.style.top = `${abajo ? r.bottom + 6 : Math.max(12, r.top - alto - 6)}px`;
    panel.style.left = `${Math.max(12, Math.min(r.left, document.documentElement.clientWidth - ancho - 12))}px`;
    cantidad.focus();
  }
  function cerrarAjuste() { const panel = document.getElementById('ppAjuste'); if (panel) panel.hidden = true; ajuste.id = null; }
  async function guardarAjuste() {
    if (!ajuste.id) return;
    const modo = document.querySelector('input[name="ppAjusteModo"]:checked')?.value || 'sumar';
    const cantidad = document.getElementById('ppAjusteCantidad').value;
    const error = document.getElementById('ppAjusteError');
    const boton = document.getElementById('ppAjusteGuardar');
    boton.disabled = true;
    try {
      const r = await enviarJson(`/dashboard/op/producto/${Number(ajuste.id)}/stock/`, { modo, cantidad });
      cerrarAjuste();
      actualizarProducto(r.producto);
      aviso(`${r.producto.nombre}: ahora hay ${numero(r.producto.stock_actual)}.`);
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
    } finally {
      boton.disabled = false;
    }
  }

  function prepararInventario() {
    buscadorInventario = crearBuscador({
      input: document.getElementById('pnBuscarInventario'),
      caja: document.getElementById('pnSugerencias'),
      alElegir: (p) => irAProducto(p.id),
      alVerTodos: (texto) => {
        estado.inventario.termino = normalizar(texto).trim();
        estado.inventario.textoTabla = texto.trim();
        estado.inventario.filtro = 'todos';
        estado.inventario.pagina = 1;
        activarFiltro('pnFiltrosInventario', 'todos');
        renderInventario();
      },
      alVaciar: () => { if (estado.inventario.termino) { estado.inventario.termino = ''; renderInventario(); } },
    });

    document.querySelectorAll('#pnFiltrosInventario [data-filtro]').forEach(b => b.addEventListener('click', () => {
      activarFiltro('pnFiltrosInventario', b.dataset.filtro);
      estado.inventario.filtro = b.dataset.filtro;
      estado.inventario.pagina = 1;
      renderInventario();
    }));
    document.querySelectorAll('#pnTablaInventario .pp-orden').forEach(b => b.addEventListener('click', () => {
      const inv = estado.inventario;
      inv.dir = (inv.orden === b.dataset.orden && inv.dir === 'asc') ? 'desc' : 'asc';
      inv.orden = b.dataset.orden;
      document.querySelectorAll('#pnTablaInventario .pp-orden').forEach(x => x.removeAttribute('data-dir'));
      b.dataset.dir = inv.dir;
      renderInventario();
    }));

    const tbody = document.querySelector('#pnTablaInventario tbody');
    tbody?.addEventListener('click', (e) => {
      const fila = e.target.closest('tr.pn-row');
      if (!fila) return;
      const id = fila.dataset.id;
      const detalle = e.target.closest('[data-detalle]');
      if (detalle) {
        const abrir = detalle.getAttribute('aria-expanded') !== 'true';
        detalle.setAttribute('aria-expanded', String(abrir));
        if (abrir) estado.inventario.abiertos.add(id); else estado.inventario.abiertos.delete(id);
        const sig = fila.nextElementSibling;
        if (sig && sig.classList.contains('pp-fila-detalle')) sig.hidden = !abrir;
        return;
      }
      const rapido = e.target.closest('[data-rapido]');
      if (rapido) { accionRapida(id, rapido.dataset.rapido, rapido); return; }
      const ajustar = e.target.closest('[data-ajustar]');
      if (ajustar) abrirAjuste(id, ajustar);
    });
    tbody?.addEventListener('change', (e) => {
      const check = e.target.closest('[data-seleccionar]');
      if (!check) return;
      const fila = check.closest('tr.pn-row');
      if (check.checked) estado.inventario.seleccion.add(fila.dataset.id); else estado.inventario.seleccion.delete(fila.dataset.id);
      fila.classList.toggle('pp-fila-seleccionada', check.checked);
      pintarSeleccion();
    });
    document.getElementById('ppSelTodos')?.addEventListener('change', (e) => {
      document.querySelectorAll('#pnTablaInventario tbody [data-seleccionar]').forEach(c => {
        c.checked = e.target.checked;
        const id = c.closest('tr.pn-row').dataset.id;
        if (e.target.checked) estado.inventario.seleccion.add(id); else estado.inventario.seleccion.delete(id);
        c.closest('tr.pn-row').classList.toggle('pp-fila-seleccionada', e.target.checked);
      });
      pintarSeleccion();
    });
    document.getElementById('ppSelQuitar')?.addEventListener('click', () => { estado.inventario.seleccion.clear(); renderInventario(); });
    document.getElementById('ppSelHabladores')?.addEventListener('click', () => {
      const ids = [...estado.inventario.seleccion].slice(0, 120).join(',');
      window.open(`/dashboard/op/habladores/?ids=${encodeURIComponent(ids)}`, '_blank', 'noopener');
    });
    document.getElementById('pnNotaBusqueda')?.addEventListener('click', (e) => {
      if (!e.target.closest('[data-quitar-busqueda]')) return;
      estado.inventario.termino = '';
      const input = document.getElementById('pnBuscarInventario');
      if (input) input.value = '';
      renderInventario();
    });

    document.getElementById('ppAjusteCancelar')?.addEventListener('click', cerrarAjuste);
    document.getElementById('ppAjusteGuardar')?.addEventListener('click', guardarAjuste);
    document.getElementById('ppAjusteCantidad')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); guardarAjuste(); }
      if (e.key === 'Escape') cerrarAjuste();
    });
    window.addEventListener('scroll', () => { if (ajuste.id) cerrarAjuste(); }, { passive: true });
    document.addEventListener('mousedown', (e) => {
      const panel = document.getElementById('ppAjuste');
      if (panel && !panel.hidden && !panel.contains(e.target) && !e.target.closest('[data-ajustar]')) cerrarAjuste();
    });
  }

  // --------------------------------------------------------------------------
  // Caja rápida
  // --------------------------------------------------------------------------
  const CLAVE_CAJA = 'al_paso_caja_en_curso';
  const caja = { lineas: [] };
  try { caja.lineas = JSON.parse(sessionStorage.getItem(CLAVE_CAJA) || '[]') || []; } catch (e) { caja.lineas = []; }

  function guardarCaja() {
    try { sessionStorage.setItem(CLAVE_CAJA, JSON.stringify(caja.lineas)); } catch (e) { /* */ }
    renderCaja();
  }

  function agregarACaja(p) {
    const linea = caja.lineas.find(l => String(l.id) === String(p.id));
    if (linea) linea.cantidad = Math.round((linea.cantidad + paso(p.unidad_medida)) * 1000) / 1000;
    else caja.lineas.push({ id: String(p.id), nombre: p.nombre, unidad: p.unidad_medida || 'kg', cantidad: 1 });
    document.getElementById('ppCajaListo').hidden = true;
    guardarCaja();
    if (p.agotado) aviso(`${p.nombre} figura agotado en el sistema; revisa el inventario después.`, 'alerta');
  }

  function totalesCaja() {
    const subtotal = caja.lineas.reduce((t, l) => {
      const p = estado.porId.get(String(l.id));
      return t + (p ? Number(p.precio_efectivo) || 0 : 0) * l.cantidad;
    }, 0);
    const descuento = Math.min(Math.max(Number(document.getElementById('ppCajaDescuento')?.value) || 0, 0), subtotal);
    return { subtotal, descuento, total: subtotal - descuento };
  }

  function medioCaja() { return document.querySelector('input[name="ppMedio"]:checked')?.value || 'Efectivo'; }

  function renderCaja() {
    const lista = document.getElementById('ppCajaLineas');
    if (!lista) return;
    caja.lineas = caja.lineas.filter(l => estado.porId.has(String(l.id)));
    lista.innerHTML = caja.lineas.map(l => {
      const p = estado.porId.get(String(l.id));
      const precio = Number(p.precio_efectivo) || 0;
      return `
        <li class="pp-linea-caja" data-id="${esc(l.id)}">
          <div class="pp-linea-caja-nombre"><strong>${esc(p.nombre)}</strong><small>${cop(precio)} / ${esc(p.unidad_medida || 'kg')}${p.agotado ? ' · <em>agotado</em>' : ''}</small></div>
          <div class="pp-cantidad-caja">
            <button type="button" data-cambiar="-1" aria-label="Menos">−</button>
            <input type="number" value="${l.cantidad}" min="0" step="${paso(p.unidad_medida)}" inputmode="decimal" aria-label="Cantidad de ${esc(p.nombre)}" data-cantidad>
            <button type="button" data-cambiar="1" aria-label="Más">+</button>
          </div>
          <strong class="pp-linea-caja-total">${cop(precio * l.cantidad)}</strong>
          <button type="button" class="pp-quitar" data-quitar aria-label="Quitar ${esc(p.nombre)}">✕</button>
        </li>`;
    }).join('');
    document.getElementById('ppCajaVacio').hidden = caja.lineas.length > 0;
    actualizarTotalesCaja();
  }

  function actualizarTotalesCaja() {
    const { subtotal, total } = totalesCaja();
    setTexto('ppCajaSubtotal', cop(subtotal));
    setTexto('ppCajaTotal', cop(total));
    const efectivo = medioCaja() === 'Efectivo';
    document.getElementById('ppCajaEfectivo').hidden = !efectivo;
    const recibido = Number(document.getElementById('ppCajaRecibido').value) || 0;
    const cambio = recibido - total;
    const el = document.getElementById('ppCajaCambio');
    el.textContent = recibido ? cop(Math.max(0, cambio)) : '$0';
    el.classList.toggle('pp-alerta-texto', Boolean(recibido) && cambio < 0);
    const boton = document.getElementById('ppCajaCobrar');
    boton.disabled = caja.lineas.length === 0 || total <= 0 || (efectivo && recibido > 0 && cambio < 0);
    boton.textContent = caja.lineas.length ? `Cobrar ${cop(total)}` : 'Cobrar';
  }

  function renderRapidos() {
    const cont = document.getElementById('ppCajaRapidos');
    if (!cont) return;
    let ids = (estado.hoy && estado.hoy.mas_vendidos) || [];
    let productos = ids.map(id => estado.porId.get(String(id))).filter(Boolean);
    if (productos.length < 12) {
      const extra = estado.productos.filter(p => !p.agotado && p.visible_en_tienda && !productos.includes(p)).slice(0, 12 - productos.length);
      productos = productos.concat(extra);
    }
    cont.innerHTML = productos.length ? productos.map(p => `
      <button type="button" class="pp-rapido${p.agotado ? ' pp-rapido--agotado' : ''}" data-id="${Number(p.id)}">
        <strong>${esc(p.nombre)}</strong>
        <span>${cop(p.precio_efectivo)} <small>/ ${esc(p.unidad_medida || 'kg')}</small></span>
      </button>`).join('') : '<p class="pp-vacio">Aún no hay productos.</p>';
  }

  async function cobrar() {
    const boton = document.getElementById('ppCajaCobrar');
    const error = document.getElementById('ppCajaError');
    const { descuento } = totalesCaja();
    error.hidden = true;
    boton.disabled = true;
    try {
      const r = await enviarJson('/dashboard/op/venta/', {
        items: caja.lineas.map(l => ({ id: l.id, cantidad: l.cantidad })),
        medio_pago: medioCaja(),
        descuento,
        recibido: medioCaja() === 'Efectivo' ? (Number(document.getElementById('ppCajaRecibido').value) || 0) : 0,
      });
      caja.lineas = [];
      document.getElementById('ppCajaDescuento').value = 0;
      document.getElementById('ppCajaRecibido').value = '';
      guardarCaja();
      setTexto('ppCajaListoTexto', `Venta #${r.id_venta} por ${cop(r.total)}`);
      setTexto('ppCajaListoCambio', r.cambio > 0 ? `Devuelve ${cop(r.cambio)} de cambio.` : 'Sin cambio.');
      document.getElementById('ppCajaRecibo').href = r.recibo_url;
      document.getElementById('ppCajaListo').hidden = false;
      (r.avisos || []).forEach(a => aviso(a, 'alerta'));
      aviso(`Venta #${r.id_venta} registrada.`);
      sincronizar(true);
      cargarHoy();
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
      actualizarTotalesCaja();
    }
  }

  function prepararCaja() {
    crearBuscador({
      input: document.getElementById('ppCajaBuscar'),
      caja: document.getElementById('ppCajaSugerencias'),
      maximo: 7,
      alElegir: agregarACaja,
    });
    document.getElementById('ppCajaRapidos')?.addEventListener('click', (e) => {
      const b = e.target.closest('.pp-rapido');
      const p = b && estado.porId.get(String(b.dataset.id));
      if (p) agregarACaja(p);
    });
    const lista = document.getElementById('ppCajaLineas');
    lista?.addEventListener('click', (e) => {
      const li = e.target.closest('.pp-linea-caja');
      if (!li) return;
      const linea = caja.lineas.find(l => String(l.id) === li.dataset.id);
      if (!linea) return;
      if (e.target.closest('[data-quitar]')) { caja.lineas = caja.lineas.filter(l => l !== linea); guardarCaja(); return; }
      const cambiar = e.target.closest('[data-cambiar]');
      if (cambiar) {
        const nueva = Math.round((linea.cantidad + Number(cambiar.dataset.cambiar) * paso(linea.unidad)) * 1000) / 1000;
        if (nueva <= 0) caja.lineas = caja.lineas.filter(l => l !== linea); else linea.cantidad = nueva;
        guardarCaja();
      }
    });
    lista?.addEventListener('change', (e) => {
      const input = e.target.closest('[data-cantidad]');
      if (!input) return;
      const linea = caja.lineas.find(l => String(l.id) === input.closest('.pp-linea-caja').dataset.id);
      const valor = Math.round((Number(String(input.value).replace(',', '.')) || 0) * 1000) / 1000;
      if (valor <= 0) caja.lineas = caja.lineas.filter(l => l !== linea); else linea.cantidad = valor;
      guardarCaja();
    });
    ['ppCajaDescuento', 'ppCajaRecibido'].forEach(id => document.getElementById(id)?.addEventListener('input', actualizarTotalesCaja));
    document.querySelectorAll('input[name="ppMedio"]').forEach(r => r.addEventListener('change', actualizarTotalesCaja));
    document.getElementById('ppCajaBilletes')?.addEventListener('click', (e) => {
      const b = e.target.closest('[data-billete]');
      if (!b) return;
      const recibido = document.getElementById('ppCajaRecibido');
      recibido.value = b.dataset.billete === 'exacto' ? Math.round(totalesCaja().total) : (Number(recibido.value) || 0) + Number(b.dataset.billete);
      actualizarTotalesCaja();
    });
    document.getElementById('ppCajaCobrar')?.addEventListener('click', cobrar);
    document.getElementById('ppCajaVaciar')?.addEventListener('click', () => {
      if (caja.lineas.length && !confirm('¿Vaciar la venta en curso?')) return;
      caja.lineas = [];
      guardarCaja();
    });
    document.getElementById('ppCajaNueva')?.addEventListener('click', () => {
      document.getElementById('ppCajaListo').hidden = true;
      document.getElementById('ppCajaBuscar')?.focus();
    });
  }

  // --------------------------------------------------------------------------
  // Pedidos de la tienda
  // --------------------------------------------------------------------------
  function haceCuanto(iso) {
    const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
    if (min < 1) return 'hace un momento';
    if (min < 60) return `hace ${min} min`;
    const h = Math.round(min / 60);
    if (h < 24) return `hace ${h} h`;
    const d = Math.round(h / 24);
    return `hace ${d} día${d === 1 ? '' : 's'}`;
  }

  function renderPedidosTienda() {
    const cont = document.getElementById('ppPedidosLista');
    const pedidos = (estado.hoy && estado.hoy.pedidos_tienda) || [];
    const nav = document.getElementById('ppNavPedidos');
    if (nav) { nav.textContent = pedidos.length; nav.hidden = pedidos.length === 0; }
    if (!cont) return;
    cont.innerHTML = pedidos.length ? pedidos.map(v => `
      <article class="pp-pedido" data-id="${Number(v.id_venta)}">
        <header>
          <p class="pp-pedido-codigo pb-serif">#${esc(v.codigo)}</p>
          <p class="pp-pedido-cuando">${esc(haceCuanto(v.fecha_iso))} · ${esc(v.hora)}</p>
        </header>
        <ul class="pp-pedido-lineas">
          ${v.lineas.map(l => `<li><span>${numero(l.cantidad)} ${esc(l.unidad)} · ${esc(l.nombre)}</span><span>${cop(l.subtotal)}</span></li>`).join('') || '<li class="pp-sub">Sin productos</li>'}
        </ul>
        <p class="pp-pedido-total"><span>Total</span><strong class="pb-serif">${cop(v.total)}</strong></p>
        <footer>
          <button type="button" class="pb-btn pb-btn--verde pb-btn--chico" data-estado-pedido="Completada">Confirmar y descontar</button>
          <button type="button" class="pb-btn pb-btn--suave pb-btn--chico" data-estado-pedido="Anulada">Anular</button>
          <a class="pp-enlace" href="/dashboard/venta/${Number(v.id_venta)}/recibo/" target="_blank" rel="noopener">Recibo ↗</a>
        </footer>
      </article>`).join('')
      : '<div class="pp-vacio-grande"><p class="pb-serif">No hay pedidos pendientes.</p><small>Cuando un cliente arme su canasta en la tienda, aparecerá aquí.</small></div>';
  }

  function prepararPedidos() {
    document.getElementById('ppPedidosLista')?.addEventListener('click', async (e) => {
      const b = e.target.closest('[data-estado-pedido]');
      if (!b) return;
      const tarjeta = b.closest('.pp-pedido');
      const nuevo = b.dataset.estadoPedido;
      if (nuevo === 'Anulada' && !confirm('¿Anular este pedido? El cliente no lo recibirá.')) return;
      tarjeta.querySelectorAll('button').forEach(x => { x.disabled = true; });
      try {
        await enviarJson(`/dashboard/op/venta/${Number(tarjeta.dataset.id)}/estado/`, { estado: nuevo });
        tarjeta.classList.add('saliendo');
        aviso(nuevo === 'Completada' ? 'Pedido confirmado: se descontó el inventario.' : 'Pedido anulado.');
        await cargarHoy();
        sincronizar(true);
      } catch (err) {
        aviso(err.message, 'error');
        tarjeta.querySelectorAll('button').forEach(x => { x.disabled = false; });
      }
    });
  }

  // --------------------------------------------------------------------------
  // Proveedores y usuarios
  // --------------------------------------------------------------------------
  function activarTab(nombre) {
    document.querySelectorAll('.pn-tab').forEach(t => {
      const activa = t.dataset.tab === nombre;
      t.classList.toggle('active', activa);
      t.setAttribute('aria-selected', String(activa));
    });
    document.querySelectorAll('.pn-tabpanel').forEach(p => { p.hidden = p.dataset.tabpanel !== nombre; });
  }

  function filtrarPedidos() {
    document.querySelectorAll('#pnTablaPedidos tbody tr.pn-row').forEach(f => { f.hidden = estado.soloPedidos && f.dataset.requerido !== 'SI'; });
  }

  function filtrarUsuarios() {
    const rol = estado.usuarios.filtro;
    document.querySelectorAll('#pnTablaUsuarios .pn-row').forEach(f => { f.hidden = !(rol === 'todos' || f.dataset.rol === rol); });
  }

  function renderSugeridos() {
    const lista = document.getElementById('ppSugeridos');
    if (!lista) return;
    const conPedido = new Set((lista.dataset.conPedido || '').split(',').filter(Boolean));
    const sugeridos = estado.productos
      .filter(p => (p.agotado || p.en_bajo_stock) && !conPedido.has(String(p.id)) && tipo(p) !== 'E')
      .sort((a, b) => Number(b.agotado) - Number(a.agotado) || String(a.nombre).localeCompare(String(b.nombre), 'es'))
      .slice(0, 12);
    lista.innerHTML = sugeridos.length ? sugeridos.map(p => `
      <li>
        <span><strong>${esc(p.nombre)}</strong><small class="pp-sub">${p.agotado ? 'Agotado' : `Quedan ${numero(p.stock_actual)} ${esc(p.unidad_medida)}`} · ${esc(p.proveedor_id ? p.proveedor_nombre : 'sin proveedor')}</small></span>
        <button type="button" class="pp-boton-fila pp-boton-fila--verde" data-pedir="${Number(p.id)}">Pedir</button>
      </li>`).join('') : '<li class="pp-vacio">Nada pendiente: todo lo agotado o bajo ya tiene pedido.</li>';
  }

  function prepararProveedores() {
    document.querySelectorAll('.pn-tab').forEach(t => t.addEventListener('click', () => activarTab(t.dataset.tab)));
    document.getElementById('pnSoloPedidos')?.addEventListener('change', (e) => { estado.soloPedidos = e.target.checked; filtrarPedidos(); });
    document.getElementById('ppSugeridos')?.addEventListener('click', (e) => {
      const b = e.target.closest('[data-pedir]');
      if (!b) return;
      abrirModalPedidoProveedor();
      const select = document.getElementById('ped_producto');
      if (select) {
        select.value = b.dataset.pedir;
        if (typeof sincronizarProductoModalPedido === 'function') sincronizarProductoModalPedido();
      }
    });
    document.querySelectorAll('#pnFiltrosUsuarios [data-filtro]').forEach(b => b.addEventListener('click', () => {
      activarFiltro('pnFiltrosUsuarios', b.dataset.filtro);
      estado.usuarios.filtro = b.dataset.filtro;
      filtrarUsuarios();
    }));
    document.getElementById('rsCopiar')?.addEventListener('click', async (e) => {
      const campo = document.getElementById('rsEnlace');
      try { await navigator.clipboard.writeText(campo.value); } catch (err) { campo.select(); document.execCommand('copy'); }
      e.currentTarget.textContent = '¡Copiado!';
    });
  }

  function llenarListasProductos() {
    const pedido = document.getElementById('ped_producto');
    if (pedido) {
      const actual = pedido.value;
      pedido.innerHTML = estado.productos.map(p => `<option value="${Number(p.id)}" data-proveedor="${p.proveedor_id ?? ''}" data-costo-bulto="${Number(p.costo_bulto) || 0}">#${esc(p.codigo)} - ${esc(p.nombre)} (Bulto: ${cop(p.costo_bulto)})</option>`).join('');
      if (actual) pedido.value = actual;
    }
    const venta = document.getElementById('nv_sel_fruta');
    if (venta) {
      const actual = venta.value;
      venta.innerHTML = '<option value="" data-precio="0">-- Elegir producto --</option>' + estado.productos.map(p => `<option value="${Number(p.id)}" data-precio="${Number(p.precio_efectivo) || 0}">${esc(p.nombre)} (${cop(p.precio_efectivo)}/${esc(p.unidad_medida)})</option>`).join('');
      venta.value = actual;
    }
  }

  // --------------------------------------------------------------------------
  // Tiempo real
  // --------------------------------------------------------------------------
  let enCurso = false;
  let detenida = false;
  let temporizador = null;
  const firma = (data) => JSON.stringify([(data.pendientes || {}).pedidos_por_recibir]);

  function indicador(e) {
    const pill = document.getElementById('liveSyncIndicator');
    if (!pill) return;
    const textos = { ok: 'En tiempo real', error: 'Sin conexión', sesion: 'Sesión vencida — recarga' };
    pill.dataset.estado = e;
    pill.innerHTML = `<span class="live-sync-dot"></span> ${esc(textos[e] || textos.ok)}`;
  }

  async function sincronizar(forzar = false) {
    if (enCurso || detenida || (document.hidden && !forzar)) return;
    enCurso = true;
    try {
      const url = estado.version && !forzar ? `/api/estado-tiempo-real/?version=${encodeURIComponent(estado.version)}` : '/api/estado-tiempo-real/';
      const resp = await fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' });
      const tipoR = resp.headers.get('content-type') || '';
      if (resp.redirected || !tipoR.includes('application/json')) { detenida = true; clearInterval(temporizador); indicador('sesion'); return; }
      if (!resp.ok) { indicador('error'); return; }
      const data = await resp.json();
      if (!data || !data.ok) { indicador('error'); return; }
      indicador('ok');
      if (data.sin_cambios || data.version === estado.version) return;
      estado.version = data.version;
      estado.ventas = data.ventas || [];
      estado.datos = {
        ...estado.datos,
        serie_30_dias: data.serie_30_dias, periodos_comparados: data.periodos_comparados,
        top_productos: data.top_productos, top_productos_catalogo: data.top_productos_catalogo,
        top_productos_es_estimado: data.top_productos_es_estimado, medios_pago: data.medios_pago, pendientes: data.pendientes,
        inventario: { inversion: data.resumen_kpis?.inversion_total, valor_venta: data.resumen_kpis?.valor_venta_potencial, ganancia: data.resumen_kpis?.ganancia_potencial },
      };
      const rk = data.resumen_kpis || {};
      setTexto('pnInvCosto', cop(rk.inversion_total));
      setTexto('pnInvGanancia', cop(rk.ganancia_potencial));
      setTexto('pnInvVenta', cop(rk.valor_venta_potencial));
      prepararProductos(data.productos_resumen);
      buscadorInventario && buscadorInventario.refrescar();
      renderTodo();
      const f = firma(data);
      if (estado.firmaOperacion && f !== estado.firmaOperacion) document.getElementById('pnAvisoRecarga').hidden = false;
      estado.firmaOperacion = f;
    } catch (e) {
      indicador('error');
    } finally {
      enCurso = false;
    }
  }
  let buscadorInventario = null;

  function renderTodo() {
    renderHoyCifras();
    renderUltimas();
    renderTareas();
    renderSerie();
    renderPeriodo();
    renderValorInventario();
    renderInventario();
    renderConteos();
    renderSugeridos();
    renderCaja();
    renderRapidos();
    llenarListasProductos();
  }

  // --------------------------------------------------------------------------
  // Arranque
  // --------------------------------------------------------------------------
  document.addEventListener('DOMContentLoaded', () => {
    configurarChartJs();
    renderFecha();
    prepararProductos(leerJson('data-inventario', []));
    estado.firmaOperacion = firma({ pendientes: estado.datos.pendientes });

    document.querySelectorAll('.pp-nav-item[data-section]').forEach(b => b.addEventListener('click', () => window.mostrarSeccion(b.dataset.section)));
    document.addEventListener('click', (e) => {
      const ir = e.target.closest('[data-ir]');
      if (ir && !ir.closest('#pnTablaInventario')) irConFiltro(ir.dataset.ir, ir.dataset.filtro);
    });
    document.querySelectorAll('#pnPeriodo [data-periodo]').forEach(b => b.addEventListener('click', () => {
      estado.periodo = b.dataset.periodo;
      estado.ventasTabla.pagina = 1;
      renderPeriodo();
    }));
    document.querySelectorAll('#pnFiltrosVentas [data-filtro]').forEach(b => b.addEventListener('click', () => {
      activarFiltro('pnFiltrosVentas', b.dataset.filtro);
      estado.ventasTabla.filtro = b.dataset.filtro;
      estado.ventasTabla.pagina = 1;
      renderTablaVentas();
    }));

    prepararInventario();
    prepararCaja();
    prepararPedidos();
    prepararProveedores();
    renderTodo();

    // Atajos: F2 abre la caja y enfoca su buscador; «/» enfoca el buscador del inventario.
    document.addEventListener('keydown', (e) => {
      if (e.key === 'F2') {
        e.preventDefault();
        if (estado.seccion !== 'caja') window.mostrarSeccion('caja');
        else document.getElementById('ppCajaBuscar')?.focus();
        return;
      }
      if (e.key === '/' && estado.seccion === 'inventario' && !e.target.closest('input, textarea, select, [contenteditable="true"]')) {
        e.preventDefault();
        document.getElementById('pnBuscarInventario')?.focus();
      }
    });

    window.addEventListener('hashchange', () => window.mostrarSeccion((location.hash || '').replace('#', '')));
    window.mostrarSeccion((location.hash || '').replace('#', '') || 'hoy');

    cargarHoy();
    setInterval(cargarHoy, 30000);
    temporizador = setInterval(sincronizar, 10000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) { sincronizar(); cargarHoy(); } });
    sincronizar();
  });
})();
