/* ============================================================================
 * PANEL ADMINISTRATIVO (principal/static/js/panel/dashboard.js)
 * Navegación por secciones, período, gráficas (Chart.js), tablas con filtros,
 * orden y paginación, y sincronización en tiempo real con /api/estado-tiempo-real/.
 * Se carga DESPUÉS de panel/modales.js, del que usa abrirModal*, escaparHtml,
 * formatearCOP, normalizarTexto y toggleDashboardSidebar.
 * ========================================================================== */
(function () {
  'use strict';

  // --------------------------------------------------------------------------
  // Estado
  // --------------------------------------------------------------------------
  const leerJson = (id, defecto) => {
    const el = document.getElementById(id);
    if (!el) return defecto;
    try { return JSON.parse(el.textContent); } catch (e) { return defecto; }
  };

  const estado = {
    datos: leerJson('data-panel', {}),
    ventas: leerJson('data-ventas-json', []),
    periodo: 'mes',
    seccion: 'resumen',
    version: document.body.dataset.version || '',
    firmaOperacion: '',
    graficas: {},
    inventario: { filtro: 'todos', orden: null, dir: 'asc', pagina: 1, abiertos: new Set(), termino: '' },
    productos: [],
    ventasTabla: { filtro: 'todos', pagina: 1 },
    usuarios: { filtro: 'todos' },
    soloPedidos: false,
  };

  const POR_PAGINA = 25;
  const ES_ADMIN = document.body.dataset.esAdmin === '1';
  // Costos de compra: administrador y bodeguero. Márgenes y ganancias: solo administrador.
  const VE_COSTOS = document.body.dataset.esBodega === '1';
  const COLUMNAS_INVENTARIO = 5 + (VE_COSTOS ? 1 : 0) + (ES_ADMIN ? 1 : 0);
  const esc = (v) => escaparHtml(v);
  const cop = (v) => formatearCOP(v);
  const normalizar = (t) => normalizarTexto(t);

  const SECCIONES = {
    resumen: ['Resumen', 'Cómo va el negocio y qué necesita atención'],
    caja: ['Caja', 'Cobra en el mostrador: busca o pasa el lector, suma y calcula el cambio'],
    inventario: ['Inventario', 'Productos, existencias, costos y precios'],
    bodega: ['Bodega', 'Vencimientos por lote, mermas y qué pedir'],
    ventas: ['Ventas', 'Historial de ventas y cómo pagan los clientes'],
    proveedores: ['Proveedores', 'Pedido del día, recepción de mercancía y pagos'],
    usuarios: ['Usuarios', 'Personal con acceso al panel y sus roles'],
    respaldos: ['Copias de seguridad', 'Descargar, guardar y restaurar copias cifradas de la tienda'],
  };

  const TEXTO_PERIODO = { dia: 'de hoy', mes: 'de este mes', anio: 'de este año', general: 'en total' };
  const TEXTO_ANTERIOR = { dia: 'vs ayer', mes: 'vs mes anterior', anio: 'vs año anterior' };
  const SIN_VENTAS_ANTES = { dia: 'Sin ventas ayer', mes: 'Sin ventas el mes anterior', anio: 'Sin ventas el año anterior' };

  // --------------------------------------------------------------------------
  // Formato
  // --------------------------------------------------------------------------
  function copCorto(valor) {
    const n = Number(valor) || 0;
    const abs = Math.abs(n);
    const signo = n < 0 ? '-' : '';
    if (abs >= 1e6) return `${signo}$${(abs / 1e6).toLocaleString('es-CO', { maximumFractionDigits: 1 })} M`;
    if (abs >= 1e3) return `${signo}$${Math.round(abs / 1e3).toLocaleString('es-CO')} mil`;
    return `${signo}$${Math.round(abs).toLocaleString('es-CO')}`;
  }

  function pct(valor) {
    return `${(Number(valor) || 0).toLocaleString('es-CO', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`;
  }

  function pintarDelta(el, actual, anterior, opciones = {}) {
    if (!el) return;
    el.className = 'pn-delta';
    // 0 es un período anterior real (sin ventas): solo «sin dato» muestra «Histórico completo».
    if (estado.periodo === 'general' || anterior == null) {
      el.textContent = 'Histórico completo';
      el.classList.add('pn-delta--flat');
      return;
    }
    const etiqueta = TEXTO_ANTERIOR[estado.periodo];
    const a = Number(actual) || 0;
    const b = Number(anterior) || 0;
    if (b === 0) {
      el.textContent = a > 0 ? SIN_VENTAS_ANTES[estado.periodo] : `Igual ${etiqueta}`;
      el.classList.add('pn-delta--flat');
      return;
    }
    const cambio = ((a - b) / Math.abs(b)) * 100;
    const flecha = cambio > 0.05 ? '▲' : (cambio < -0.05 ? '▼' : '•');
    el.textContent = `${flecha} ${Math.abs(cambio).toLocaleString('es-CO', { maximumFractionDigits: 1 })} % ${etiqueta}`;
    if (opciones.neutral || Math.abs(cambio) <= 0.05) el.classList.add('pn-delta--flat');
    else el.classList.add(cambio > 0 ? 'pn-delta--up' : 'pn-delta--down');
  }

  // --------------------------------------------------------------------------
  // Navegación entre secciones (también se usa desde onclick en la plantilla)
  // --------------------------------------------------------------------------
  window.mostrarSeccion = function (seccionId) {
    let clave = String(seccionId || 'resumen').replace('seccion-', '');
    if (!document.getElementById('seccion-' + clave)) clave = 'resumen';
    estado.seccion = clave;

    document.querySelectorAll('.pn-section').forEach(sec => {
      const activa = sec.id === 'seccion-' + clave;
      sec.hidden = !activa;
      sec.classList.toggle('active', activa);
    });
    document.querySelectorAll('.pn-nav-item[data-section]').forEach(btn => {
      const activa = btn.dataset.section === clave;
      btn.classList.toggle('active', activa);
      if (activa) btn.setAttribute('aria-current', 'page'); else btn.removeAttribute('aria-current');
    });

    const [titulo, sub] = SECCIONES[clave] || SECCIONES.resumen;
    document.getElementById('pnTitulo').textContent = titulo;
    document.getElementById('pnSubtitulo').textContent = sub;
    document.title = `${titulo} — Al Paso Frutería · Panel`;

    // El período solo aplica a Resumen y Ventas
    const selector = document.getElementById('pnPeriodo');
    if (selector) selector.hidden = !(clave === 'resumen' || clave === 'ventas');

    if (history.replaceState) history.replaceState(null, '', '#' + clave);
    window.scrollTo({ top: 0, behavior: 'smooth' });
    if (window.innerWidth <= 992) toggleDashboardSidebar(false);

    // Chart.js necesita redimensionar cuando su contenedor deja de estar oculto
    Object.values(estado.graficas).forEach(g => g && g.resize());
    // Las secciones con su propio script (p. ej. caja.js) saben cuándo se muestran.
    document.dispatchEvent(new CustomEvent('panel:seccion', { detail: { seccion: clave } }));
  };

  function irConFiltro(seccion, filtro) {
    window.mostrarSeccion(seccion);
    if (seccion === 'inventario') {
      activarChip('pnFiltrosInventario', filtro);
      estado.inventario.filtro = filtro;
      estado.inventario.pagina = 1;
      renderInventario();
    } else if (seccion === 'ventas') {
      estado.periodo = 'general';
      marcarPeriodo();
      activarChip('pnFiltrosVentas', filtro);
      estado.ventasTabla.filtro = filtro;
      estado.ventasTabla.pagina = 1;
      renderPeriodo();
    } else if (seccion === 'bodega') {
      if (typeof window.bodegaIr === 'function') window.bodegaIr(filtro);
    } else if (seccion === 'proveedores' && filtro === 'pedido') {
      activarTab('pedido', document.getElementById('seccion-proveedores'));
      const sw = document.getElementById('pnSoloPedidos');
      if (sw) { sw.checked = true; estado.soloPedidos = true; }
      filtrarPedidos();
    }
  }

  function activarChip(grupoId, filtro) {
    document.querySelectorAll(`#${grupoId} .pn-chip`).forEach(c => {
      c.classList.toggle('active', c.dataset.filtro === filtro);
    });
  }

  // --------------------------------------------------------------------------
  // Período
  // --------------------------------------------------------------------------
  function marcarPeriodo() {
    document.querySelectorAll('#pnPeriodo button').forEach(b => {
      const activo = b.dataset.periodo === estado.periodo;
      b.classList.toggle('active', activo);
      b.setAttribute('aria-pressed', activo ? 'true' : 'false');
    });
    document.querySelectorAll('[data-texto-periodo]').forEach(el => {
      el.textContent = TEXTO_PERIODO[estado.periodo] || '';
    });
  }

  function renderPeriodo() {
    marcarPeriodo();
    renderKpisResumen();
    renderTop();
    renderKpisVentas();
    renderMedios();
    renderTablaVentas();
  }

  // --------------------------------------------------------------------------
  // Resumen
  // --------------------------------------------------------------------------
  function datosPeriodo() {
    return (estado.datos.periodos_comparados || {})[estado.periodo] || { ingresos: 0, ganancia: 0, costo: 0, ventas: 0, ticket: 0, margen_pct: 0 };
  }

  function renderKpisResumen() {
    const p = datosPeriodo();
    const ant = p.anterior;
    setTexto('pnKpiIngresos', cop(p.ingresos));
    setTexto('pnKpiVentasN', `${p.ventas} ${p.ventas === 1 ? 'venta' : 'ventas'}`);
    setTexto('pnKpiGanancia', cop(p.ganancia));
    setTexto('pnKpiMargen', pct(p.margen_pct));
    setTexto('pnKpiTicket', cop(p.ticket));
    setTexto('pnKpiCosto', cop(p.costo));
    pintarDelta(document.getElementById('pnDeltaIngresos'), p.ingresos, ant && ant.ingresos);
    pintarDelta(document.getElementById('pnDeltaGanancia'), p.ganancia, ant && ant.ganancia);
    pintarDelta(document.getElementById('pnDeltaTicket'), p.ticket, ant && ant.ticket);
    pintarDelta(document.getElementById('pnDeltaCosto'), p.costo, ant && ant.costo, { neutral: true });
  }

  function renderAtencion() {
    const pend = estado.datos.pendientes || {};
    const valores = {
      agotados: Number(document.querySelector('[data-valor="agotados"]')?.textContent || 0),
      bajo_stock: Number(document.querySelector('[data-valor="bajo_stock"]')?.textContent || 0),
      cambio_precio: Number(document.querySelector('[data-valor="cambio_precio"]')?.textContent || 0),
      pedidos_por_recibir: pend.pedidos_por_recibir || 0,
      ventas_pendientes: pend.ventas_pendientes || 0,
      lotes_rojo: pend.lotes_rojo || 0,
      lotes_amarillo: pend.lotes_amarillo || 0,
    };
    let visibles = 0;
    document.querySelectorAll('.pn-alert[data-cuenta]').forEach(btn => {
      const n = valores[btn.dataset.cuenta] || 0;
      const num = btn.querySelector('.pn-alert-num');
      if (num) num.textContent = n;
      btn.hidden = n <= 0;
      if (n > 0) visibles += 1;
    });
    const ok = document.getElementById('pnTodoEnOrden');
    if (ok) ok.hidden = visibles > 0;
    const nav = document.getElementById('pnNavBodegaCount');
    if (nav) {
      nav.textContent = valores.lotes_rojo;
      nav.hidden = valores.lotes_rojo <= 0;
    }
  }

  function renderInventarioValor() {
    const inv = estado.datos.inventario || {};
    const costo = Math.max(0, Number(inv.inversion) || 0);
    const ganancia = Math.max(0, Number(inv.ganancia) || 0);
    const total = costo + ganancia;
    const segC = document.getElementById('pnStackCosto');
    const segG = document.getElementById('pnStackGanancia');
    if (segC) segC.style.width = total ? `${(costo / total) * 100}%` : '0';
    if (segG) segG.style.width = total ? `${(ganancia / total) * 100}%` : '0';
  }

  function badgeEstadoVenta(est) {
    const e = est || 'Completada';
    const clase = e === 'Completada' ? 'pn-badge--ok' : (e === 'Pendiente' ? 'pn-badge--warn' : 'pn-badge--neutral');
    return `<span class="pn-badge ${clase}">${esc(e)}</span>`;
  }

  function renderUltimasVentas() {
    const tbody = document.getElementById('pnUltimasVentas');
    if (!tbody) return;
    const filas = (estado.ventas || []).slice(0, 8);
    if (!filas.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="pn-empty">Aún no hay ventas registradas.</td></tr>';
      return;
    }
    tbody.innerHTML = filas.map(v => `
      <tr>
        <td><strong>#${Number(v.id_venta)}</strong></td>
        <td>${esc(v.fecha_str)} <small class="pn-muted">${esc(v.hora_str)}</small></td>
        <td>${esc(v.origen_venta)}</td>
        <td class="num"><strong>${cop(v.total_neto)}</strong></td>
        <td>${badgeEstadoVenta(v.estado_venta)}</td>
      </tr>`).join('');
  }

  // --------------------------------------------------------------------------
  // Gráficas (Chart.js)
  // --------------------------------------------------------------------------
  const COLORES = (() => {
    const css = getComputedStyle(document.body);
    const v = (n, d) => (css.getPropertyValue(n) || d).trim();
    return {
      serie1: v('--pn-serie-1', '#2a78d6'),
      serie2: v('--pn-serie-2', '#eb6834'),
      texto: v('--pn-text-2', '#4b5a52'),
      texto3: v('--pn-text-3', '#6f7d75'),
      grid: '#edf1ee',
    };
  })();

  function configurarChartJs() {
    if (typeof Chart === 'undefined') return false;
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.font.size = 12;
    Chart.defaults.color = COLORES.texto;
    Chart.defaults.plugins.tooltip.backgroundColor = '#18211c';
    Chart.defaults.plugins.tooltip.padding = 10;
    Chart.defaults.plugins.tooltip.cornerRadius = 8;
    Chart.defaults.plugins.legend.labels.boxWidth = 12;
    Chart.defaults.plugins.legend.labels.boxHeight = 12;
    Chart.defaults.plugins.legend.labels.useBorderRadius = true;
    Chart.defaults.plugins.legend.labels.borderRadius = 3;
    return true;
  }

  const ejeDinero = {
    beginAtZero: true,
    grid: { color: COLORES.grid, drawTicks: false },
    border: { display: false },
    ticks: { callback: (v) => copCorto(v), padding: 8, color: COLORES.texto3, maxTicksLimit: 6 },
  };

  function crearOActualizar(clave, canvasId, config) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === 'undefined') return null;
    const actual = estado.graficas[clave];
    if (actual) {
      actual.data.labels = config.data.labels;
      config.data.datasets.forEach((ds, i) => {
        if (actual.data.datasets[i]) {
          actual.data.datasets[i].data = ds.data;
          actual.data.datasets[i].label = ds.label;
        }
      });
      // Las opciones se reemplazan también: los tooltips leen la lista del período vigente
      // (si se conservaran, mostrarían nombres y valores de la lista anterior).
      actual.options = config.options;
      actual.update();
      return actual;
    }
    estado.graficas[clave] = new Chart(canvas, config);
    return estado.graficas[clave];
  }

  function renderSerie() {
    const serie = estado.datos.serie_30_dias || [];
    crearOActualizar('serie', 'pnChartSerie', {
      data: {
        labels: serie.map(d => d.etiqueta),
        datasets: [
          {
            type: 'bar', label: 'Ingresos', data: serie.map(d => d.ingresos),
            backgroundColor: COLORES.serie1, borderRadius: 4, maxBarThickness: 18, order: 2,
          },
          // La ganancia solo llega (y solo se dibuja) para un administrador.
          ...(ES_ADMIN ? [{
            type: 'line', label: 'Ganancia', data: serie.map(d => d.ganancia),
            borderColor: COLORES.serie2, backgroundColor: COLORES.serie2, borderWidth: 2,
            pointRadius: 0, pointHoverRadius: 5, pointHitRadius: 12, tension: 0.25, order: 1,
          }] : []),
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { position: 'top', align: 'end', labels: { sort: (a, b) => a.datasetIndex - b.datasetIndex } },
          tooltip: {
            callbacks: {
              title: (items) => {
                const d = serie[items[0].dataIndex];
                return d ? `${d.etiqueta} · ${d.ventas} ${d.ventas === 1 ? 'venta' : 'ventas'}` : '';
              },
              label: (c) => ` ${c.dataset.label}: ${cop(c.raw)}`,
            },
          },
        },
        scales: {
          x: { grid: { display: false }, border: { display: false }, ticks: { autoSkip: true, maxTicksLimit: 10, maxRotation: 0, color: COLORES.texto3 } },
          y: ejeDinero,
        },
      },
    });

    const tabla = document.getElementById('pnTablaSerie');
    if (tabla) {
      tabla.innerHTML = serie.slice().reverse().map(d => `
        <tr><td>${esc(d.etiqueta)}</td><td class="num">${d.ventas}</td><td class="num">${cop(d.ingresos)}</td>${ES_ADMIN ? `<td class="num">${cop(d.ganancia)}</td>` : ''}</tr>`).join('');
    }
  }

  function renderTop() {
    const porPeriodo = (estado.datos.top_productos || {})[estado.periodo] || [];
    const estimado = estado.datos.top_productos_es_estimado;
    const lista = estimado ? (estado.datos.top_productos_catalogo || []) : porPeriodo;
    const sub = document.getElementById('pnTopSub');
    if (sub) {
      sub.textContent = estimado
        ? 'Estimado: ganancia por unidad según el catálogo (aún no hay ventas con detalle de productos)'
        : `Top 10 por ganancia real ${TEXTO_PERIODO[estado.periodo]}`;
    }
    const vacio = document.getElementById('pnTopVacio');
    const canvas = document.getElementById('pnChartTop');
    const sinDatos = lista.length === 0;
    if (vacio) vacio.hidden = !sinDatos;
    if (canvas) canvas.parentElement.hidden = sinDatos;
    if (sinDatos) return;

    const recortar = (t) => (t.length > 22 ? t.slice(0, 21) + '…' : t);
    crearOActualizar('top', 'pnChartTop', {
      type: 'bar',
      data: {
        labels: lista.map(p => recortar(p.nombre)),
        datasets: [{
          label: estimado ? 'Ganancia por unidad' : 'Ganancia', data: lista.map(p => p.ganancia),
          backgroundColor: COLORES.serie2, borderRadius: 4, maxBarThickness: 20,
        }],
      },
      options: {
        indexAxis: 'y', responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              title: (items) => lista[items[0].dataIndex]?.nombre || '',
              label: (c) => {
                const p = lista[c.dataIndex];
                if (estimado) return ` Ganancia por unidad: ${cop(c.raw)}`;
                return [` Ganancia: ${cop(c.raw)}`, ` Vendido: ${cop(p.ingresos)}`, ` Cantidad: ${p.cantidad.toLocaleString('es-CO')}`];
              },
            },
          },
        },
        scales: {
          x: { ...ejeDinero, ticks: { ...ejeDinero.ticks, maxTicksLimit: 5 } },
          y: { grid: { display: false }, border: { display: false }, ticks: { color: COLORES.texto } },
        },
      },
    });
  }

  function renderMedios() {
    const lista = (estado.datos.medios_pago || {})[estado.periodo] || [];
    const vacio = document.getElementById('pnMediosVacio');
    const canvas = document.getElementById('pnChartMedios');
    if (vacio) vacio.hidden = lista.length > 0;
    if (canvas) canvas.parentElement.hidden = lista.length === 0;
    if (!lista.length) return;
    crearOActualizar('medios', 'pnChartMedios', {
      type: 'bar',
      data: {
        labels: lista.map(m => m.medio),
        datasets: [{ label: 'Ingresos', data: lista.map(m => m.ingresos), backgroundColor: COLORES.serie1, borderRadius: 4, maxBarThickness: 22 }],
      },
      options: {
        indexAxis: 'y', responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: (c) => ` ${cop(c.raw)} · ${lista[c.dataIndex].ventas} venta(s)` } },
        },
        scales: { x: { ...ejeDinero, ticks: { ...ejeDinero.ticks, maxTicksLimit: 5 } }, y: { grid: { display: false }, border: { display: false } } },
      },
    });
  }

  // --------------------------------------------------------------------------
  // Ventas
  // --------------------------------------------------------------------------
  function renderKpisVentas() {
    const p = datosPeriodo();
    const ant = p.anterior;
    const valores = { ingresos: cop(p.ingresos), ventas: String(p.ventas), ticket: cop(p.ticket), ganancia: cop(p.ganancia), margen: pct(p.margen_pct) };
    document.querySelectorAll('#seccion-ventas [data-kpi]').forEach(el => {
      el.textContent = valores[el.dataset.kpi] ?? '—';
    });
    document.querySelectorAll('#seccion-ventas [data-delta]').forEach(el => {
      const k = el.dataset.delta;
      pintarDelta(el, p[k], ant && ant[k]);
    });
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
    const filas = (estado.ventas || []).filter(v =>
      ventaEnPeriodo(v) && (filtro === 'todos' || (v.estado_venta || 'Completada') === filtro));

    const paginas = Math.max(1, Math.ceil(filas.length / POR_PAGINA));
    estado.ventasTabla.pagina = Math.min(estado.ventasTabla.pagina, paginas);
    const inicio = (estado.ventasTabla.pagina - 1) * POR_PAGINA;
    const pagina = filas.slice(inicio, inicio + POR_PAGINA);

    if (!pagina.length) {
      tbody.innerHTML = `<tr><td colspan="${ES_ADMIN ? 8 : 7}" class="pn-empty">No hay ventas con estos filtros. Prueba otro período o estado.</td></tr>`;
    } else {
      tbody.innerHTML = pagina.map(v => {
        const anulada = v.estado_venta === 'Anulada';
        const ganancia = anulada
          ? '<span class="pn-muted">—</span>'
          : `${cop(v.ganancia_estimada)}${v.es_ganancia_exacta ? '' : ' <small class="pn-muted" title="Venta sin detalle de productos: ganancia estimada con el margen promedio">estimada</small>'}`;
        const cliente = v.id_cliente ? `<small class="pn-muted pn-block">Cliente #${Number(v.id_cliente)}</small>` : '';
        const eliminar = ES_ADMIN
          ? `<button type="button" class="pn-icon-btn pn-icon-btn--danger" data-id="${Number(v.id_venta)}" data-total="${Number(v.total_neto)}" data-cajero="${esc(v.cajero)}" onclick="abrirModalEliminarVenta(this)">Eliminar</button>`
          : '';
        return `
          <tr>
            <td><strong>#${Number(v.id_venta)}</strong>${cliente}</td>
            <td>${esc(v.fecha_str)}<small class="pn-muted pn-block">${esc(v.hora_str)}</small></td>
            <td>${esc(v.cajero)}</td>
            <td>${esc(v.origen_venta)}<small class="pn-muted pn-block">${esc(v.medio_pago)}</small></td>
            <td class="num"><strong>${cop(v.total_neto)}</strong>${Number(v.descuento) > 0 ? `<small class="pn-muted pn-block">Desc. ${cop(v.descuento)}</small>` : ''}</td>
            ${ES_ADMIN ? `<td class="num">${ganancia}</td>` : ''}
            <td>${badgeEstadoVenta(v.estado_venta)}</td>
            <td class="acciones">
              <a class="pn-icon-btn" href="/dashboard/venta/${Number(v.id_venta)}/recibo/" target="_blank" rel="noopener">Recibo</a>
              ${ES_ADMIN ? `<button type="button" class="pn-icon-btn"
                data-id="${Number(v.id_venta)}" data-cliente="${v.id_cliente ? Number(v.id_cliente) : ''}"
                data-origen="${esc(v.origen_venta)}" data-medio="${esc(v.medio_pago)}"
                data-subtotal="${Number(v.subtotal)}" data-descuento="${Number(v.descuento)}"
                data-total="${Number(v.total_neto)}" data-estado="${esc(v.estado_venta)}"
                data-lineas="${Number(v.items_count) || 0}"
                onclick="abrirModalEditarVenta(this)">Editar</button>` : ''}
              ${eliminar}
            </td>
          </tr>`;
      }).join('');
    }
    // El panel recibe solo las ventas más recientes; avisa cuando el historial está recortado.
    const aviso = document.getElementById('pnVentasLimite');
    if (aviso) aviso.hidden = (estado.ventas || []).length < Number(aviso.dataset.limite || Infinity);
    pintarPaginador('pnTablaVentas', filas.length, estado.ventasTabla.pagina, (p) => {
      estado.ventasTabla.pagina = p;
      renderTablaVentas();
    });
  }

  // --------------------------------------------------------------------------
  // Paginador genérico
  // --------------------------------------------------------------------------
  function pintarPaginador(tablaId, total, pagina, alCambiar) {
    const cont = document.querySelector(`.pn-pager[data-pager-de="${tablaId}"]`);
    if (!cont) return;
    const paginas = Math.max(1, Math.ceil(total / POR_PAGINA));
    if (total <= POR_PAGINA) {
      cont.innerHTML = total ? `<span>${total} ${total === 1 ? 'registro' : 'registros'}</span>` : '';
      return;
    }
    const desde = (pagina - 1) * POR_PAGINA + 1;
    const hasta = Math.min(total, pagina * POR_PAGINA);
    cont.innerHTML = `
      <span>Mostrando ${desde}–${hasta} de ${total}</span>
      <span class="pn-pager-btns">
        <button type="button" data-p="${pagina - 1}" ${pagina <= 1 ? 'disabled' : ''} aria-label="Página anterior">‹ Anterior</button>
        <button type="button" data-p="${pagina + 1}" ${pagina >= paginas ? 'disabled' : ''} aria-label="Página siguiente">Siguiente ›</button>
      </span>`;
    cont.querySelectorAll('button[data-p]').forEach(b => {
      b.addEventListener('click', () => alCambiar(Number(b.dataset.p)));
    });
  }

  // --------------------------------------------------------------------------
  // Inventario: se dibuja desde data-inventario (solo la página visible), con
  // filtros, orden, búsqueda, paginación y detalle. Se actualiza solo en vivo.
  // --------------------------------------------------------------------------
  const ORDEN_INVENTARIO = {
    nombre: p => (p.nombre || '').toLowerCase(),
    stock: p => Number(p.stock_actual) || 0,
    costo: p => Number(p.costo_compra) || 0,
    precio: p => Number(p.precio_efectivo) || 0,
    margen: p => Number(p.porcentaje_margen) || 0,
  };

  function tipoFiltro(p) {
    const t = String(p.tipo_item || 'P').toUpperCase();
    return t === 'H' ? 'P' : t;
  }

  function coincideFiltroInventario(p, filtro) {
    switch (filtro) {
      case 'P': case 'G': case 'E': return tipoFiltro(p) === filtro;
      case 'cambio': return Boolean(p.cambio_precio_venta);
      case 'oferta': return Boolean(p.oferta_vigente);
      case 'bajo': return Boolean(p.en_bajo_stock);
      case 'agotado': return Boolean(p.agotado);
      case 'proximamente': return Boolean(p.proximamente);
      default: return true;
    }
  }

  function prepararProductos(lista) {
    estado.productos = (Array.isArray(lista) ? lista : []).map(p => ({
      ...p,
      _busqueda: normalizar(`${p.codigo} ${p.nombre} ${p.categoria} ${p.proveedor_id ? p.proveedor_nombre : ''}`),
    }));
  }

  function numero(valor) {
    return (Number(valor) || 0).toLocaleString('es-CO', { maximumFractionDigits: 3 });
  }

  function copSigno(valor) {
    const n = Math.round(Number(valor) || 0);
    return n > 0 ? `+${cop(n)}` : cop(n);
  }

  function filaInventario(p) {
    const unidad = esc(p.unidad_medida || 'kg');
    const tags = [
      p.proximamente ? ' · <span class="pn-tag">Próximamente / sin precio</span>' : '',
      p.visible_en_tienda ? '' : ' · <span class="pn-tag">Oculto en tienda</span>',
      p.oferta_vigente ? ' · <span class="pn-tag pn-tag--offer">Oferta</span>' : '',
    ].join('');

    let stock;
    if (p.agotado) {
      stock = '<span class="pn-badge pn-badge--danger">Agotado</span>';
    } else {
      const medidor = p.stock_minimo > 0
        ? `<span class="pn-meter ${p.en_bajo_stock ? 'pn-meter--warn' : ''}" title="Mínimo: ${numero(p.stock_minimo)} ${unidad}"><span data-stock="${Number(p.stock_actual) || 0}" data-minimo="${Number(p.stock_minimo) || 0}"></span></span>`
        : '';
      const aviso = p.en_bajo_stock ? `<small class="pn-text-warn">Bajo el mínimo (${numero(p.stock_minimo)})</small>` : '';
      stock = `<div class="pn-stock"><span><strong>${numero(p.stock_actual)}</strong> ${unidad}</span>${medidor}${aviso}</div>`;
    }

    // Solo una oferta vigente (rebaja de verdad el precio) se muestra tachando el precio normal.
    const precio = p.oferta_vigente
      ? `<strong class="pn-text-offer">${cop(p.precio_oferta)}</strong> <s class="pn-muted">${cop(p.precio_venta_unitario)}</s>`
      : `<strong>${cop(p.precio_venta_unitario)}</strong>`;
    const margen = Number(p.porcentaje_margen) || 0;
    // Sin costo o sin precio el margen no dice nada (salía 0 % en rojo).
    const sinCosto = !(Number(p.costo_compra) > 0) || !(Number(p.precio_efectivo) > 0);
    const claseMargen = margen >= 30 ? 'pn-badge--ok' : (margen >= 15 ? 'pn-badge--warn' : 'pn-badge--danger');
    const sube = Number(p.diferencia_precio_venta) > 0;
    const cambio = p.cambio_precio_venta
      ? `<span class="pn-change ${sube ? 'pn-change--up' : 'pn-change--down'}">${sube ? '▲' : '▼'} ${copSigno(p.diferencia_precio_venta)}</span><small class="pn-muted pn-block">Antes ${cop(p.precio_venta_anterior)}</small>`
      : '<span class="pn-muted">Sin cambios</span>';
    const abierto = estado.inventario.abiertos.has(String(p.id));
    const eliminar = ES_ADMIN
      ? `<button type="button" class="pn-icon-btn pn-icon-btn--danger" data-id="${Number(p.id)}" data-nombre="${esc(p.nombre)}" onclick="abrirModalEliminar(this)">Eliminar</button>`
      : '';

    return `
      <tr class="pn-row" data-id="${Number(p.id)}">
        <td>
          <div class="pn-prod">
            <span class="pn-prod-initial" aria-hidden="true">${esc((p.nombre || '?').charAt(0).toUpperCase())}</span>
            <div><strong>${esc(p.nombre)}</strong><small>#${esc(p.codigo)} · ${esc(p.categoria || 'General')}${tags}</small></div>
          </div>
        </td>
        <td>${stock}</td>
        ${VE_COSTOS ? `<td class="num">${cop(p.costo_compra)}<small class="pn-muted">/${unidad}</small></td>` : ''}
        <td class="num">${precio}</td>
        ${ES_ADMIN ? `<td class="num">${sinCosto ? '<span class="pn-badge">Sin costo</span><small class="pn-muted pn-block">Registre el costo</small>' : `<span class="pn-badge ${claseMargen}">${pct(margen)}</span><small class="pn-muted pn-block">${cop(p.margen_unitario)} por ${unidad}</small>`}</td>` : ''}
        <td>${cambio}</td>
        <td class="acciones">
          <button type="button" class="pn-icon-btn" data-detalle aria-expanded="${abierto}" title="Ver bulto y merma">Detalle</button>
          ${ES_ADMIN ? `<button type="button" class="pn-icon-btn"
            data-id="${Number(p.id)}" data-codigo="${esc(p.codigo_original)}" data-tipo="${esc(p.tipo_item || 'P')}"
            data-proveedor="${p.proveedor_id ?? ''}" data-nombre="${esc(p.nombre)}" data-categoria="${p.categoria_id ?? ''}"
            data-costo-bulto="${Number(p.costo_bulto) || 0}" data-medida-bulto="${Number(p.medida_bulto) || 0}"
            data-merma="${Number(p.merma_kg) || 0}" data-factor-utilidad="${Number(p.factor_utilidad) || 0}"
            data-redondeo="${p.redondeo_comercial ? 'true' : 'false'}" data-modo-redondeo="${esc(p.modo_redondeo || 'cercano')}"
            data-costo="${Number(p.costo_compra) || 0}" data-precio="${Number(p.precio_venta_unitario) || 0}"
            data-oferta="${p.en_oferta ? 'true' : 'false'}" data-precio-oferta="${p.precio_oferta ?? ''}"
            data-stock="${Number(p.stock_actual) || 0}" data-stock-min="${Number(p.stock_minimo) || 0}" data-vida-util="${Number(p.vida_util_dias) || 0}"
            data-unidad="${unidad}" data-origen="${esc(p.origen)}" data-imagen="${esc(p.imagen_url)}" data-estado="${esc(p.estado)}"
            onclick="abrirModalEditar(this)">Editar</button>` : ''}
          ${eliminar}
        </td>
      </tr>
      <tr class="pn-row-detail"${abierto ? '' : ' hidden'}>
        <td colspan="${COLUMNAS_INVENTARIO}">
          <dl class="pn-detail-grid">
            <div><dt>Proveedor</dt><dd>${esc(p.proveedor_id ? p.proveedor_nombre : 'Sin asignar')}</dd></div>
            ${VE_COSTOS ? `<div><dt>Costo del bulto</dt><dd>${cop(p.costo_bulto)}</dd></div>` : ''}
            <div><dt>Medida del bulto</dt><dd>${numero(p.medida_bulto)} ${unidad}</dd></div>
            <div><dt>Merma</dt><dd>${numero(p.merma_kg)} ${unidad}</dd></div>
            <div><dt>Útil por bulto</dt><dd>${numero(p.unidades_utiles_bulto)} ${unidad}</dd></div>
            ${ES_ADMIN ? `<div><dt>Factor de utilidad</dt><dd>×${(Number(p.factor_utilidad) || 0).toLocaleString('es-CO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} (+${Number(p.porcentaje_utilidad_objetivo) || 0} %)</dd></div>
            <div><dt>Precio exacto calculado</dt><dd>${cop(p.precio_venta_calculado_exacto)}</dd></div>` : ''}
            <div><dt>Origen</dt><dd>${esc(p.origen || '—')}</dd></div>
          </dl>
        </td>
      </tr>`;
  }

  function pintarMedidores(contenedor) {
    // Barras de stock frente al mínimo (lleno = el doble del mínimo o más)
    contenedor.querySelectorAll('.pn-meter > span[data-minimo]').forEach(barra => {
      const stock = parseFloat(barra.dataset.stock) || 0;
      const minimo = parseFloat(barra.dataset.minimo) || 0;
      barra.style.width = minimo > 0 ? `${Math.max(4, Math.min(100, (stock / (minimo * 2)) * 100))}%` : '100%';
    });
    contenedor.querySelectorAll('.pn-meter > span[data-total]').forEach(barra => {
      const parte = parseFloat(barra.dataset.stock) || 0;
      const total = parseFloat(barra.dataset.total) || 0;
      barra.style.width = total > 0 ? `${Math.min(100, (parte / total) * 100)}%` : '0';
    });
  }

  function listaInventario() {
    // Productos que muestra la tabla con el filtro, la búsqueda y el orden actuales.
    const { filtro, orden, dir, termino } = estado.inventario;
    const lista = estado.productos.filter(p =>
      coincideFiltroInventario(p, filtro) && (!termino || p._busqueda.includes(termino)));
    if (orden && ORDEN_INVENTARIO[orden]) {
      const clave = ORDEN_INVENTARIO[orden];
      const factor = dir === 'asc' ? 1 : -1;
      lista.sort((a, b) => {
        const va = clave(a), vb = clave(b);
        return (typeof va === 'string' ? va.localeCompare(vb, 'es') : va - vb) * factor;
      });
    }
    return lista;
  }

  function renderInventario() {
    const tbody = document.querySelector('#pnTablaInventario tbody');
    if (!tbody) return;
    const lista = listaInventario();
    pintarNotaBusqueda(lista.length);

    const paginas = Math.max(1, Math.ceil(lista.length / POR_PAGINA));
    estado.inventario.pagina = Math.min(estado.inventario.pagina, paginas);
    const inicio = (estado.inventario.pagina - 1) * POR_PAGINA;

    if (!estado.productos.length) {
      tbody.innerHTML = `<tr><td colspan="${COLUMNAS_INVENTARIO}" class="pn-empty">Aún no hay productos.${ES_ADMIN ? ' Usa «+ Nuevo producto» para crear el primero.' : ''}</td></tr>`;
    } else if (!lista.length) {
      tbody.innerHTML = `<tr><td colspan="${COLUMNAS_INVENTARIO}" class="pn-empty">Ningún producto coincide con la búsqueda o el filtro.</td></tr>`;
    } else {
      tbody.innerHTML = lista.slice(inicio, inicio + POR_PAGINA).map(filaInventario).join('');
      pintarMedidores(tbody);
    }

    pintarPaginador('pnTablaInventario', lista.length, estado.inventario.pagina, (p) => {
      estado.inventario.pagina = p;
      renderInventario();
      document.getElementById('pnTablaInventario')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }

  function renderConteosInventario() {
    // Los números de los filtros (Perecederos, Agotados…) se recalculan con cada actualización.
    document.querySelectorAll('#pnFiltrosInventario .pn-chip').forEach(chip => {
      const contador = chip.querySelector('span');
      if (contador) contador.textContent = estado.productos.filter(p => coincideFiltroInventario(p, chip.dataset.filtro)).length;
    });
  }

  function llenarListasProductos() {
    // Las listas de productos de los formularios (pedido a proveedor y venta) usan los mismos datos.
    const pedido = document.getElementById('ped_producto');
    if (pedido) {
      const actual = pedido.value;
      pedido.innerHTML = estado.productos.map(p =>
        `<option value="${Number(p.id)}" data-proveedor="${p.proveedor_id ?? ''}" data-costo-bulto="${Number(p.costo_bulto) || 0}">#${esc(p.codigo)} - ${esc(p.nombre)} [${esc(p.tipo_item)}] (Bulto: ${cop(p.costo_bulto)})</option>`).join('');
      if (actual) pedido.value = actual;
    }
    const venta = document.getElementById('nv_sel_fruta');
    if (venta) {
      const actual = venta.value;
      // Un producto sin precio («Próximamente») no se puede vender: no se ofrece.
      venta.innerHTML = '<option value="" data-precio="0">-- Elegir fruta del inventario --</option>' + estado.productos.filter(p => !p.proximamente && Number(p.precio_efectivo) > 0).map(p =>
        `<option value="${Number(p.id)}" data-precio="${Number(p.precio_efectivo) || 0}">${esc(p.nombre)} (${cop(p.precio_efectivo)}/${esc(p.unidad_medida)})</option>`).join('');
      venta.value = actual;
    }
  }

  function prepararInventario() {
    document.querySelectorAll('#pnFiltrosInventario .pn-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        activarChip('pnFiltrosInventario', chip.dataset.filtro);
        estado.inventario.filtro = chip.dataset.filtro;
        estado.inventario.pagina = 1;
        renderInventario();
      });
    });
    document.querySelectorAll('#pnTablaInventario .pn-sort').forEach(btn => {
      btn.addEventListener('click', () => {
        const orden = btn.dataset.orden;
        const inv = estado.inventario;
        inv.dir = (inv.orden === orden && inv.dir === 'asc') ? 'desc' : 'asc';
        inv.orden = orden;
        document.querySelectorAll('#pnTablaInventario .pn-sort').forEach(b => b.removeAttribute('data-dir'));
        btn.dataset.dir = inv.dir;
        renderInventario();
      });
    });
    // "Detalle" (bulto y merma): un solo manejador para todas las filas que se dibujen.
    document.querySelector('#pnTablaInventario tbody')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-detalle]');
      if (!btn) return;
      const fila = btn.closest('tr');
      const id = fila.dataset.id;
      const abrir = btn.getAttribute('aria-expanded') !== 'true';
      btn.setAttribute('aria-expanded', String(abrir));
      if (abrir) estado.inventario.abiertos.add(id); else estado.inventario.abiertos.delete(id);
      const detalle = fila.nextElementSibling;
      if (detalle && detalle.classList.contains('pn-row-detail')) detalle.hidden = !abrir;
    });
    pintarMedidores(document);
  }

  // --------------------------------------------------------------------------
  // Proveedores y usuarios
  // --------------------------------------------------------------------------
  function activarTab(nombre, contenedor) {
    // Cada sección tiene sus propias pestañas: solo se tocan las de esa sección.
    const raiz = contenedor || document;
    raiz.querySelectorAll('.pn-tab').forEach(t => {
      const activa = t.dataset.tab === nombre;
      t.classList.toggle('active', activa);
      t.setAttribute('aria-selected', activa ? 'true' : 'false');
    });
    raiz.querySelectorAll('.pn-tabpanel').forEach(p => { p.hidden = p.dataset.tabpanel !== nombre; });
  }

  function filtrarPedidos() {
    document.querySelectorAll('#pnTablaPedidos tbody tr.pn-row').forEach(fila => {
      fila.hidden = estado.soloPedidos && fila.dataset.requerido !== 'SI';
    });
  }

  function filtrarUsuarios() {
    const rol = estado.usuarios.filtro;
    document.querySelectorAll('#pnTablaUsuarios tbody tr.pn-row').forEach(fila => {
      // «Todos» es el personal activo; las cuentas desactivadas solo se ven en «Inactivos».
      fila.hidden = rol === 'todos' ? fila.dataset.rol === 'inactivo' : fila.dataset.rol !== rol;
    });
  }

  // --------------------------------------------------------------------------
  // Buscador del inventario: sugerencias mientras se escribe y salto a la fila
  // --------------------------------------------------------------------------
  const MAX_SUGERENCIAS = 8;
  const buscador = { resultados: [], total: 0, activo: -1, texto: '' };

  function puntajeBusqueda(p, t) {
    // Menor = mejor: código exacto, nombre que empieza igual, una palabra que empieza igual, resto.
    const nombre = normalizar(p.nombre);
    const codigo = normalizar(p.codigo);
    if (codigo === t) return 0;
    if (nombre.startsWith(t)) return 1;
    if (nombre.split(/[\s(/-]+/).some(palabra => palabra.startsWith(t))) return 2;
    if (codigo.startsWith(t)) return 3;
    if (p._busqueda.includes(t)) return 4;
    return -1;
  }

  function buscarProductos(texto) {
    const t = normalizar(texto).trim();
    if (!t) return [];
    const encontrados = [];
    estado.productos.forEach(p => {
      const puntaje = puntajeBusqueda(p, t);
      if (puntaje >= 0) encontrados.push([puntaje, p]);
    });
    encontrados.sort((a, b) => a[0] - b[0] || String(a[1].nombre).localeCompare(String(b[1].nombre), 'es'));
    return encontrados.map(e => e[1]);
  }

  function resaltar(texto, termino) {
    // Marca la parte que coincide sin perder las tildes del nombre original.
    const original = String(texto || '');
    const letras = [...original];
    // Letra por letra (sin recortar espacios) para que las posiciones coincidan con el original.
    const normal = letras.map(c => c.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, ''));
    if (normal.some(c => c.length !== 1)) return esc(original);
    const pos = normal.join('').indexOf(normalizar(termino).trim());
    if (pos < 0 || !termino.trim()) return esc(original);
    const fin = pos + normalizar(termino).trim().length;
    return `${esc(letras.slice(0, pos).join(''))}<mark>${esc(letras.slice(pos, fin).join(''))}</mark>${esc(letras.slice(fin).join(''))}`;
  }

  function sugerenciaHtml(p, i) {
    const unidad = esc(p.unidad_medida || 'kg');
    let stock;
    if (p.agotado) stock = '<span class="pn-badge pn-badge--danger">Agotado</span>';
    else if (p.en_bajo_stock) stock = `<span class="pn-badge pn-badge--warn">${numero(p.stock_actual)} ${unidad}</span>`;
    else stock = `<span class="pn-badge pn-badge--ok">${numero(p.stock_actual)} ${unidad}</span>`;
    const precio = p.oferta_vigente
      ? `<strong class="pn-text-offer">${cop(p.precio_oferta)}</strong><s>${cop(p.precio_venta_unitario)}</s>`
      : `<strong>${cop(p.precio_venta_unitario)}</strong>`;
    return `
      <button type="button" class="pn-suggest-item${i === buscador.activo ? ' active' : ''}" role="option"
        id="pnSug${i}" data-i="${i}" aria-selected="${i === buscador.activo}">
        <span class="pn-prod-initial" aria-hidden="true">${esc((p.nombre || '?').charAt(0).toUpperCase())}</span>
        <span class="pn-suggest-main">
          <strong>${resaltar(p.nombre, buscador.texto)}</strong>
          <small>#${resaltar(p.codigo, buscador.texto)} · ${esc(p.categoria || 'General')}${p.visible_en_tienda ? '' : ' · Oculto en tienda'}</small>
        </span>
        <span class="pn-suggest-stock">${stock}</span>
        <span class="pn-suggest-price">${precio}<small>por ${unidad}</small></span>
      </button>`;
  }

  function pintarSugerencias() {
    const caja = document.getElementById('pnSugerencias');
    const input = document.getElementById('pnBuscarInventario');
    if (!caja || !input) return;
    if (!buscador.texto.trim()) { cerrarSugerencias(); return; }
    const visibles = buscador.resultados.slice(0, MAX_SUGERENCIAS);
    const total = buscador.resultados.length;
    if (buscador.activo >= visibles.length) buscador.activo = visibles.length ? 0 : -1;
    let html;
    if (!total) {
      html = `<p class="pn-suggest-empty">Ningún producto coincide con «${esc(buscador.texto)}».</p>`;
    } else {
      html = `<p class="pn-suggest-head">${total} ${total === 1 ? 'producto' : 'productos'}${total > MAX_SUGERENCIAS ? ` · se muestran los ${MAX_SUGERENCIAS} más parecidos` : ''}</p>`
        + visibles.map(sugerenciaHtml).join('')
        + (total > 1 ? `<button type="button" class="pn-suggest-all" data-todos>Ver los ${total} en la tabla <span aria-hidden="true">→</span></button>` : '');
    }
    caja.innerHTML = html;
    caja.hidden = false;
    input.setAttribute('aria-expanded', 'true');
    if (buscador.activo >= 0) input.setAttribute('aria-activedescendant', `pnSug${buscador.activo}`);
    else input.removeAttribute('aria-activedescendant');
  }

  function cerrarSugerencias() {
    const caja = document.getElementById('pnSugerencias');
    const input = document.getElementById('pnBuscarInventario');
    if (caja) caja.hidden = true;
    if (input) { input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); }
    buscador.activo = -1;
  }

  function pintarNotaBusqueda(cantidad) {
    const nota = document.getElementById('pnNotaBusqueda');
    if (!nota) return;
    const termino = estado.inventario.termino;
    nota.hidden = !termino;
    if (termino) {
      nota.innerHTML = `Tabla filtrada por «${esc(buscador.textoTabla || termino)}»: ${cantidad} ${cantidad === 1 ? 'producto' : 'productos'}.
        <button type="button" class="pn-link" data-quitar-busqueda>Quitar búsqueda</button>`;
    }
  }

  function filtrarTablaPorTexto(texto) {
    estado.inventario.termino = normalizar(texto).trim();
    buscador.textoTabla = texto.trim();
    estado.inventario.filtro = 'todos';
    activarChip('pnFiltrosInventario', 'todos');
    estado.inventario.pagina = 1;
    cerrarSugerencias();
    renderInventario();
  }

  function quitarBusquedaTabla() {
    estado.inventario.termino = '';
    buscador.textoTabla = '';
    estado.inventario.pagina = 1;
    renderInventario();
  }

  function irAProducto(id) {
    // Muestra la página de la tabla donde está el producto y lo resalta.
    const inv = estado.inventario;
    let lista = listaInventario();
    if (!lista.some(p => String(p.id) === String(id))) {
      inv.filtro = 'todos';
      inv.termino = '';
      buscador.textoTabla = '';
      activarChip('pnFiltrosInventario', 'todos');
      lista = listaInventario();
    }
    const indice = lista.findIndex(p => String(p.id) === String(id));
    if (indice < 0) return;
    inv.pagina = Math.floor(indice / POR_PAGINA) + 1;
    renderInventario();

    const fila = document.querySelector(`#pnTablaInventario tr.pn-row[data-id="${Number(id)}"]`);
    if (!fila) return;
    // Esperar a que los encabezados de las fichas estén listos antes de calcular la posición.
    fila.tabIndex = -1;
    fila.focus({ preventScroll: true });
    requestAnimationFrame(() => {
      if (!fila.isConnected) return;
      const inmediato = matchMedia('(max-width: 760px), (prefers-reduced-motion: reduce)').matches;
      fila.scrollIntoView({ behavior: inmediato ? 'instant' : 'smooth', block: 'center' });
    });
    fila.classList.remove('pn-row--encontrada');
    void fila.offsetWidth; // reinicia la animación si se elige el mismo producto dos veces
    fila.classList.add('pn-row--encontrada');
    setTimeout(() => fila.classList.remove('pn-row--encontrada'), 3200);
  }

  function elegirSugerencia(i) {
    const p = buscador.resultados[i];
    const input = document.getElementById('pnBuscarInventario');
    if (!p) return;
    if (input) input.value = '';
    buscador.texto = '';
    cerrarSugerencias();
    irAProducto(p.id);
  }

  function prepararBuscador() {
    const input = document.getElementById('pnBuscarInventario');
    const caja = document.getElementById('pnSugerencias');
    if (!input || !caja) return;

    input.addEventListener('input', () => {
      if (caja.hidden && input.value.trim() && matchMedia('(max-width: 760px)').matches) {
        // Dejar sitio para los resultados encima del teclado del teléfono.
        const alto = window.visualViewport?.height || innerHeight;
        if (input.getBoundingClientRect().bottom > alto / 2) {
          input.scrollIntoView({ block: 'start', behavior: 'instant' });
        }
      }
      buscador.texto = input.value;
      buscador.resultados = buscarProductos(input.value);
      buscador.activo = buscador.resultados.length ? 0 : -1;
      pintarSugerencias();
    });
    input.addEventListener('focus', () => { if (input.value.trim()) pintarSugerencias(); });
    input.addEventListener('keydown', (e) => {
      const visibles = Math.min(buscador.resultados.length, MAX_SUGERENCIAS);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        if (!visibles) return;
        e.preventDefault();
        if (caja.hidden) { pintarSugerencias(); return; }
        const paso = e.key === 'ArrowDown' ? 1 : -1;
        buscador.activo = (buscador.activo + paso + visibles) % visibles;
        pintarSugerencias();
        document.getElementById(`pnSug${buscador.activo}`)?.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (!caja.hidden && buscador.activo >= 0) elegirSugerencia(buscador.activo);
        else if (input.value.trim()) filtrarTablaPorTexto(input.value);
      } else if (e.key === 'Escape') {
        if (!caja.hidden) { e.preventDefault(); cerrarSugerencias(); }
      }
    });
    // La "x" del campo de búsqueda vacía el texto: también se quita el filtro de la tabla.
    input.addEventListener('search', () => {
      if (!input.value) { cerrarSugerencias(); if (estado.inventario.termino) quitarBusquedaTabla(); }
    });

    // mousedown (no click) para elegir antes de que el campo pierda el foco
    caja.addEventListener('mousedown', (e) => {
      const item = e.target.closest('.pn-suggest-item');
      const todos = e.target.closest('[data-todos]');
      if (!item && !todos) return;
      e.preventDefault();
      if (item) elegirSugerencia(Number(item.dataset.i));
      else filtrarTablaPorTexto(input.value);
    });
    caja.addEventListener('mousemove', (e) => {
      const item = e.target.closest('.pn-suggest-item');
      if (!item || Number(item.dataset.i) === buscador.activo) return;
      caja.querySelectorAll('.pn-suggest-item.active').forEach(el => { el.classList.remove('active'); el.setAttribute('aria-selected', 'false'); });
      item.classList.add('active');
      item.setAttribute('aria-selected', 'true');
      buscador.activo = Number(item.dataset.i);
    });
    input.addEventListener('blur', () => setTimeout(cerrarSugerencias, 120));

    document.getElementById('pnNotaBusqueda')?.addEventListener('click', (e) => {
      if (!e.target.closest('[data-quitar-busqueda]')) return;
      input.value = '';
      quitarBusquedaTabla();
      input.focus();
    });

    // Atajo: la tecla «/» enfoca el buscador cuando se está en Inventario.
    document.addEventListener('keydown', (e) => {
      if (e.key !== '/' || estado.seccion !== 'inventario') return;
      const destino = e.target;
      if (destino.closest && destino.closest('input, textarea, select, [contenteditable="true"]')) return;
      e.preventDefault();
      input.focus();
    });
  }

  // --------------------------------------------------------------------------
  // Sincronización en tiempo real
  // --------------------------------------------------------------------------
  function firmaOperacion(data) {
    // Cambios que exigen recargar tablas renderizadas en el servidor (inventario / pedidos)
    const pend = data.pendientes || {};
    return JSON.stringify([pend.pedidos_por_recibir, pend.firma_pedidos]);
  }

  function indicador(estadoSync) {
    const pill = document.getElementById('liveSyncIndicator');
    if (!pill) return;
    const avisos = { error: 'Sin conexión', sesion: 'Sesión expirada. Recarga la página.' };
    const aviso = avisos[estadoSync] || '';
    if (pill.textContent !== aviso) pill.textContent = aviso;
    pill.hidden = !aviso;
  }

  let enCurso = false;
  let detenida = false;
  let temporizador = null;

  async function sincronizar() {
    if (enCurso || detenida || document.hidden) return;
    enCurso = true;
    try {
      // Se envía la versión que ya tenemos: si nada cambió, el servidor responde sin repetir los datos.
      const url = estado.version ? `/api/estado-tiempo-real/?version=${encodeURIComponent(estado.version)}` : '/api/estado-tiempo-real/';
      const resp = await fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' });
      const tipo = resp.headers.get('content-type') || '';
      if (resp.redirected || !tipo.includes('application/json')) {
        detenida = true;
        clearInterval(temporizador);
        indicador('sesion');
        return;
      }
      if (!resp.ok) { indicador('error'); return; }
      const data = await resp.json();
      if (!data || !data.ok) { indicador('error'); return; }
      indicador('ok');
      if (data.sin_cambios) return;

      const firma = firmaOperacion(data);
      if (!estado.version) {
        estado.version = data.version;
        estado.firmaOperacion = firma;
        return;
      }
      if (data.version === estado.version) return;
      estado.version = data.version;

      estado.ventas = data.ventas || [];
      estado.datos = {
        ...estado.datos,
        serie_30_dias: data.serie_30_dias,
        periodos_comparados: data.periodos_comparados,
        top_productos: data.top_productos,
        top_productos_catalogo: data.top_productos_catalogo,
        top_productos_es_estimado: data.top_productos_es_estimado,
        medios_pago: data.medios_pago,
        pendientes: data.pendientes,
        inventario: {
          inversion: data.resumen_kpis?.inversion_total,
          valor_venta: data.resumen_kpis?.valor_venta_potencial,
          ganancia: data.resumen_kpis?.ganancia_potencial,
        },
      };
      const rk = data.resumen_kpis || {};
      // Todas las cifras repetidas en la página (alerta, tarjeta, menú) cambian a la vez.
      const fijar = (sel, valor) => {
        if (valor === undefined) return;
        document.querySelectorAll(sel).forEach(el => { el.textContent = valor; });
      };
      fijar('[data-valor="agotados"]', rk.total_agotados);
      fijar('[data-valor="bajo_stock"]', rk.total_bajo_stock);
      fijar('[data-valor="cambio_precio"]', rk.total_cambio_precio);
      // El color de las tarjetas también sigue a la cifra (antes quedaba amarilla en 0 hasta recargar).
      if (rk.total_bajo_stock !== undefined) document.getElementById('pnKpiBajo')?.classList.toggle('pn-kpi--warn', Number(rk.total_bajo_stock) > 0);
      if (rk.total_agotados !== undefined) document.getElementById('pnKpiAgotados')?.classList.toggle('pn-kpi--danger', Number(rk.total_agotados) > 0);
      const navInv = document.getElementById('pnNavInvCount');
      if (navInv && rk.total_agotados !== undefined) {
        const n = (Number(rk.total_agotados) || 0) + (Number(rk.total_bajo_stock) || 0);
        navInv.textContent = n;
        navInv.hidden = n <= 0;
      }
      if (rk.inversion_total !== undefined) setTexto('pnKpiInvertido', cop(rk.inversion_total));
      if (rk.valor_venta_potencial !== undefined) setTexto('pnKpiVale', cop(rk.valor_venta_potencial));
      setTexto('pnInvCosto', cop(rk.inversion_total));
      setTexto('pnInvGanancia', cop(rk.ganancia_potencial));
      setTexto('pnInvVenta', cop(rk.valor_venta_potencial));

      prepararProductos(data.productos_resumen);
      if (buscador.texto.trim()) {
        // Las sugerencias abiertas muestran el stock y el precio recién actualizados.
        buscador.resultados = buscarProductos(buscador.texto);
        if (!document.getElementById('pnSugerencias')?.hidden) pintarSugerencias();
      }
      renderSerie();
      renderPeriodo();
      renderAtencion();
      renderInventarioValor();
      renderUltimasVentas();
      renderInventario();
      renderConteosInventario();
      llenarListasProductos();

      // La sección Bodega vuelve a pedir su pestaña abierta (vencimientos, mermas…).
      document.dispatchEvent(new CustomEvent('panel:datos-actualizados', { detail: { productos: data.productos_resumen, pendientes: data.pendientes } }));

      if (firma !== estado.firmaOperacion) {
        estado.firmaOperacion = firma;
        const aviso = document.getElementById('pnAvisoRecarga');
        if (aviso) aviso.hidden = false;
      }
    } catch (err) {
      indicador('error');
    } finally {
      enCurso = false;
    }
  }

  // --------------------------------------------------------------------------
  // Utilidades
  // --------------------------------------------------------------------------
  function setTexto(id, texto) {
    const el = document.getElementById(id);
    if (el) el.textContent = texto;
  }

  // Reutiliza los encabezados como etiquetas al apilar las celdas en pantallas pequeñas.
  // Al paginar o sincronizar, solo hay que etiquetar las filas que se acaban de insertar.
  function prepararFichas() {
    document.querySelectorAll('.pn-table-wrap > table.pn-table').forEach(tabla => {
      const cabecera = tabla.tHead?.rows[0];
      if (!cabecera) return;
      const titulos = Array.from(cabecera.cells, celda => celda.textContent.trim());
      function etiquetar(fila) {
        if (fila.nodeName !== 'TR' || fila.cells.length !== titulos.length) return;
        Array.from(fila.cells).forEach((celda, i) => {
          celda.dataset.campo = titulos[i];
        });
      }
      const cambios = new MutationObserver(registros => {
        registros.forEach(registro => registro.addedNodes.forEach(etiquetar));
      });
      for (const grupo of [...tabla.tBodies, tabla.tFoot]) {
        if (!grupo) continue;
        Array.from(grupo.rows).forEach(etiquetar);
        cambios.observe(grupo, { childList: true });
      }
      tabla.classList.add('pn-fichas');
    });
  }

  // --------------------------------------------------------------------------
  // Arranque
  // --------------------------------------------------------------------------
  document.addEventListener('DOMContentLoaded', () => {
    configurarChartJs();
    prepararFichas();

    document.querySelectorAll('#pnPeriodo button').forEach(b => {
      b.addEventListener('click', () => {
        estado.periodo = b.dataset.periodo;
        estado.ventasTabla.pagina = 1;
        renderPeriodo();
      });
    });

    prepararBuscador();

    document.querySelectorAll('.pn-alert[data-ir]').forEach(btn => {
      btn.addEventListener('click', () => irConFiltro(btn.dataset.ir, btn.dataset.filtro));
    });

    document.querySelectorAll('#pnFiltrosVentas .pn-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        activarChip('pnFiltrosVentas', chip.dataset.filtro);
        estado.ventasTabla.filtro = chip.dataset.filtro;
        estado.ventasTabla.pagina = 1;
        renderTablaVentas();
      });
    });

    document.querySelectorAll('#pnFiltrosUsuarios .pn-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        activarChip('pnFiltrosUsuarios', chip.dataset.filtro);
        estado.usuarios.filtro = chip.dataset.filtro;
        filtrarUsuarios();
      });
    });

    document.querySelectorAll('.pn-tab').forEach(tab => tab.addEventListener('click', () => activarTab(tab.dataset.tab, tab.closest('.pn-section'))));
    document.getElementById('pnSoloPedidos')?.addEventListener('change', (e) => {
      estado.soloPedidos = e.target.checked;
      filtrarPedidos();
    });

    // La página ya trae los datos de esta versión: la primera consulta en vivo solo confirma.
    estado.firmaOperacion = firmaOperacion({ pendientes: estado.datos.pendientes });
    prepararProductos(leerJson('data-inventario', []));
    prepararInventario();
    renderInventario();
    llenarListasProductos();
    renderSerie();
    renderPeriodo();
    renderAtencion();
    renderInventarioValor();
    renderUltimasVentas();

    // Abre la sección indicada en la URL (#inventario, #ventas…), p. ej. al volver de guardar un modal.
    window.addEventListener('hashchange', () => window.mostrarSeccion((window.location.hash || '').replace('#', '')));
    const hash = (window.location.hash || '').replace('#', '');
    window.mostrarSeccion(hash || 'resumen');

    // "Copiar enlace" del enlace de recuperación de contraseña (sección Usuarios)
    document.getElementById('rsCopiar')?.addEventListener('click', async (e) => {
      const campo = document.getElementById('rsEnlace');
      try { await navigator.clipboard.writeText(campo.value); } catch (err) { campo.select(); document.execCommand('copy'); }
      e.currentTarget.textContent = '¡Copiado!';
    });

    temporizador = setInterval(sincronizar, 10000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) sincronizar(); });
    sincronizar();
  });
})();
