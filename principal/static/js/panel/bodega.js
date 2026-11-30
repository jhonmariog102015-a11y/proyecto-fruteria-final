/* ============================================================================
 * BODEGA (principal/static/js/panel/bodega.js)
 * Pestañas de la sección Bodega: vencimientos por lote, qué pedir, mermas y
 * kardex. Cada pestaña pide sus datos a /dashboard/bodega/… al abrirse y se
 * vuelve a pedir cuando el panel recibe datos nuevos (evento
 * «panel:datos-actualizados» de dashboard.js). Usa escaparHtml y formatearCOP
 * de modales.js.
 * ========================================================================== */
(function () {
  'use strict';

  const esc = (v) => escaparHtml(v);
  const cop = (v) => formatearCOP(v);
  const num = (v) => (Number(v) || 0).toLocaleString('es-CO', { maximumFractionDigits: 3 });
  const num1 = (v) => (Number(v) || 0).toLocaleString('es-CO', { maximumFractionDigits: 1 });
  const $ = (id) => document.getElementById(id);

  const NIVELES = {
    vencido: ['pn-badge--danger', 'Vencido'],
    rojo: ['pn-badge--danger', 'Rojo'],
    amarillo: ['pn-badge--warn', 'Amarillo'],
    ok: ['pn-badge--ok', 'Al día'],
  };

  const estado = {
    pestana: 'vencimientos',
    productos: [],
    lotes: [],
    filtroLotes: 'todos',
    reab: null,
    diasMermas: 30,
    kardex: { producto: '', tipo: '', pagina: 1 },
    accion: null,
    cargando: {},
    repetir: {},
    cargadoAlgunaVez: false,
  };

  // --------------------------------------------------------------------------
  // Utilidades
  // --------------------------------------------------------------------------
  function csrf() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  async function pedir(url, opciones = {}) {
    const resp = await fetch(url, {
      method: opciones.body ? 'POST' : 'GET',
      credentials: 'same-origin',
      cache: 'no-store',
      headers: {
        Accept: 'application/json',
        ...(opciones.body ? { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() } : {}),
      },
      body: opciones.body ? JSON.stringify(opciones.body) : undefined,
    });
    const tipo = resp.headers.get('content-type') || '';
    if (resp.redirected || !tipo.includes('application/json')) {
      throw new Error('La sesión expiró. Recarga la página e inicia sesión.');
    }
    const datos = await resp.json();
    if (!resp.ok || !datos.ok) throw new Error(datos.error || 'No se pudo completar la acción.');
    return datos;
  }

  function aviso(texto, tipo = 'ok') {
    const el = $('bdAviso');
    if (!el) return;
    el.textContent = texto;
    el.dataset.tipo = tipo;
    el.hidden = false;
    clearTimeout(aviso.t);
    aviso.t = setTimeout(() => { el.hidden = true; }, 6000);
  }

  function seccionVisible() {
    const sec = $('seccion-bodega');
    return sec && !sec.hidden;
  }

  function badgeNivel(lote) {
    const [clase, texto] = NIVELES[lote.nivel] || NIVELES.ok;
    let cuando;
    if (lote.dias === null || lote.dias === undefined) cuando = 'Sin fecha';
    else if (lote.dias < 0) cuando = `Venció hace ${-lote.dias} ${lote.dias === -1 ? 'día' : 'días'}`;
    else if (lote.dias === 0) cuando = 'Vence hoy';
    else if (lote.dias === 1) cuando = 'Vence mañana';
    else cuando = `En ${lote.dias} días`;
    return `<span class="pn-badge ${clase}" title="${esc(texto)}">${esc(cuando)}</span><small class="pn-muted pn-block">${esc(lote.vence)}</small>`;
  }

  function filaVacia(tabla, columnas, texto) {
    const tbody = document.querySelector(`#${tabla} tbody`);
    if (tbody) tbody.innerHTML = `<tr><td colspan="${columnas}" class="pn-empty">${esc(texto)}</td></tr>`;
  }

  // --------------------------------------------------------------------------
  // Vencimientos
  // --------------------------------------------------------------------------
  async function cargarVencimientos() {
    const d = await pedir('/dashboard/bodega/vencimientos/');
    estado.lotes = d.lotes;
    const r = d.resumen;
    const rojo = r.vencido + r.rojo;
    setBd('rojo', rojo);
    setBd('amarillo', r.amarillo);
    setBd('riesgo', cop(r.valor_en_riesgo));
    $('bdKpiRojo')?.classList.toggle('pn-kpi--danger', rojo > 0);
    $('bdKpiAmarillo')?.classList.toggle('pn-kpi--warn', r.amarillo > 0);
    const umbral = $('bdUmbral');
    if (umbral) {
      umbral.textContent = `Rojo: ya venció o vence en ${d.dias_rojo} día(s) o menos. Amarillo: vence en ${d.dias_amarillo} días o menos. Las salidas (ventas y mermas) se toman primero del lote que vence antes.`;
    }
    const conteo = { todos: d.lotes.length, rojo, amarillo: r.amarillo, ok: r.ok };
    document.querySelectorAll('#bdFiltrosLotes .pn-chip').forEach(c => {
      const span = c.querySelector('span');
      if (span) span.textContent = conteo[c.dataset.filtro] ?? 0;
    });
    pintarLotes();
  }

  function pintarLotes() {
    const f = estado.filtroLotes;
    const lista = estado.lotes.filter(l => f === 'todos' || l.nivel === f || (f === 'rojo' && l.nivel === 'vencido'));
    if (!estado.lotes.length) {
      filaVacia('bdTablaLotes', 6, 'No hay lotes con fecha de vencimiento. Se crean al recibir pedidos o registrar entradas de productos que vencen.');
      return;
    }
    if (!lista.length) {
      filaVacia('bdTablaLotes', 6, 'Ningún lote en este color.');
      return;
    }
    document.querySelector('#bdTablaLotes tbody').innerHTML = lista.map(l => `
      <tr class="pn-row bd-nivel-${esc(l.nivel)}">
        <td><strong>${esc(l.producto)}</strong><small class="pn-muted pn-block">${esc(l.codigo)}${l.proveedor ? ' · ' + esc(l.proveedor) : ''}</small></td>
        <td>${badgeNivel(l)}</td>
        <td class="num"><strong>${num(l.disponible)}</strong> ${esc(l.unidad)}<small class="pn-muted pn-block">de ${num(l.inicial)}</small></td>
        <td class="num">${cop(l.valor)}</td>
        <td>${esc(l.ingreso)}</td>
        <td class="acciones">
          <button type="button" class="pn-icon-btn" data-lote-merma="${l.id}" data-producto="${l.producto_id}">Merma</button>
          <button type="button" class="pn-icon-btn" data-lote-fecha="${l.id}" data-vence="${esc(l.vence_iso)}">Cambiar fecha</button>
          <button type="button" class="pn-icon-btn pn-icon-btn--danger" data-lote-baja="${l.id}" data-texto="${esc(`${num(l.disponible)} ${l.unidad} de ${l.producto} (${l.codigo})`)}">Dar de baja</button>
          <button type="button" class="pn-icon-btn" data-kardex="${l.producto_id}">Kardex</button>
        </td>
      </tr>`).join('');
  }

  async function darDeBaja(id, texto) {
    if (!window.confirm(`¿Dar de baja ${texto}? Se registra como merma por vencimiento.`)) return;
    try {
      const d = await pedir(`/dashboard/bodega/lote/${id}/baja/`, { body: { motivo: 'vencido' } });
      aviso(d.mensaje);
      recargar(true);
    } catch (e) { aviso(e.message, 'error'); }
  }

  async function cambiarFecha(id, actual) {
    const nueva = window.prompt('Nueva fecha de vencimiento (AAAA-MM-DD). Déjela vacía si el lote no vence:', actual || '');
    if (nueva === null) return;
    try {
      const d = await pedir(`/dashboard/bodega/lote/${id}/vencimiento/`, { body: { fecha_vencimiento: nueva.trim() } });
      aviso(d.mensaje);
      recargar(true);
    } catch (e) { aviso(e.message, 'error'); }
  }

  // --------------------------------------------------------------------------
  // Qué pedir
  // --------------------------------------------------------------------------
  async function cargarReabastecer() {
    const dias = $('bdDias')?.value || 14;
    const cobertura = $('bdCobertura')?.value || 3;
    const d = await pedir(`/dashboard/bodega/reabastecer/?dias=${dias}&cobertura=${cobertura}`);
    estado.reab = d;
    const nota = $('bdNotaReab');
    if (nota) {
      if (!d.dias_con_historia) {
        nota.textContent = 'Todavía no hay ventas completadas para calcular el consumo: solo aparecen los productos que están en o bajo el mínimo.';
      } else if (d.dias_con_historia < d.dias) {
        nota.textContent = `Solo hay ${d.dias_con_historia} día(s) de ventas: el cálculo mejora cuando haya más historia.`;
      } else {
        nota.textContent = '';
      }
      nota.hidden = !nota.textContent;
    }
    if (!d.productos.length) {
      filaVacia('bdTablaReab', 7, `Con el stock actual y lo que viene en camino alcanza para los próximos ${d.cobertura} día(s).`);
    } else {
      document.querySelector('#bdTablaReab tbody').innerHTML = d.productos.map(p => {
        const clase = p.nivel === 'urgente' ? 'pn-badge--danger' : (p.nivel === 'pronto' ? 'pn-badge--warn' : 'pn-badge--ok');
        const alcanza = p.dias_restantes === null ? 'Sin ventas' : (p.dias_restantes < 1 ? 'Menos de 1 día' : `${num1(p.dias_restantes)} días`);
        const bultos = p.bultos ? `<small class="pn-muted pn-block">${p.bultos} ${p.bultos === 1 ? 'bulto' : 'bultos'} de ${num(p.unidades_por_bulto)}</small>` : '';
        const vencido = p.vencido > 0 ? `<small class="pn-text-danger pn-block">${num(p.vencido)} vencido</small>` : '';
        return `
          <tr class="pn-row">
            <td><strong>${esc(p.nombre)}</strong><small class="pn-muted pn-block">#${esc(p.codigo)}${p.proveedor ? ' · ' + esc(p.proveedor) : ''}</small></td>
            <td class="num">${num(p.stock_util)} ${esc(p.unidad)}${vencido}</td>
            <td class="num">${num1(p.consumo_diario)}${p.merma > 0 ? `<small class="pn-muted pn-block">incluye merma</small>` : ''}</td>
            <td><span class="pn-badge ${clase}">${esc(alcanza)}</span></td>
            <td class="num">${p.por_llegar > 0 ? num(p.por_llegar) : '—'}</td>
            <td class="num"><strong>${num(p.sugerido)} ${esc(p.unidad)}</strong>${bultos}</td>
            <td class="num">${cop(p.costo_estimado)}</td>
          </tr>`;
      }).join('');
    }
    const total = $('bdTotalReab');
    if (total) total.textContent = cop(d.costo_total);
  }

  async function copiarPedido() {
    const d = estado.reab;
    if (!d || !d.productos.length) { aviso('No hay nada que pedir con estos filtros.', 'error'); return; }
    const grupos = {};
    d.productos.forEach(p => { (grupos[p.proveedor || 'Sin proveedor'] = grupos[p.proveedor || 'Sin proveedor'] || []).push(p); });
    const texto = Object.entries(grupos).map(([prov, lista]) =>
      `*${prov}*\n` + lista.map(p => `• ${p.nombre}: ${p.bultos ? `${p.bultos} ${p.bultos === 1 ? 'bulto' : 'bultos'}` : `${num(p.sugerido)} ${p.unidad}`}`).join('\n')
    ).join('\n\n');
    try {
      await navigator.clipboard.writeText(texto);
      aviso('Lista copiada: pégala en WhatsApp.');
    } catch (e) {
      window.prompt('Copia la lista:', texto);
    }
  }

  // --------------------------------------------------------------------------
  // Mermas
  // --------------------------------------------------------------------------
  function barras(lista, etiqueta, valor) {
    if (!lista.length) return '<li class="pn-muted">Sin mermas en este período.</li>';
    const max = Math.max(...lista.map(valor), 1);
    return lista.map(x => `
      <li>
        <span class="bd-barra-texto">${etiqueta(x)}</span>
        <span class="bd-barra"><span style="width:${Math.max(3, (valor(x) / max) * 100)}%"></span></span>
        <strong>${cop(valor(x))}</strong>
      </li>`).join('');
  }

  async function cargarMermas() {
    const d = await pedir(`/dashboard/bodega/mermas/?dias=${estado.diasMermas}`);
    if (estado.diasMermas === 30) {
      setBd('merma', cop(d.valor_total));
      setBd('merma-pct', d.porcentaje_sobre_vendido === null ? 'a costo' : `${num(d.porcentaje_sobre_vendido)} % de lo vendido (a costo)`);
    }
    const resumen = $('bdResumenMermas');
    if (resumen) {
      resumen.textContent = `${d.registros} registro(s) en ${d.dias} días: ${cop(d.valor_total)} a costo` +
        (d.porcentaje_sobre_vendido === null ? '.' : `, ${num(d.porcentaje_sobre_vendido)} % de lo que se vendió.`);
    }
    $('bdMermasMotivo').innerHTML = barras(d.por_motivo, x => `${esc(x.texto)} <small class="pn-muted">(${x.registros})</small>`, x => x.valor);
    $('bdMermasProducto').innerHTML = barras(d.por_producto, x => `${esc(x.nombre)} <small class="pn-muted">${num(x.cantidad)} ${esc(x.unidad)}</small>`, x => x.valor);
    if (!d.recientes.length) {
      filaVacia('bdTablaMermas', 6, 'Sin mermas registradas en este período.');
    } else {
      document.querySelector('#bdTablaMermas tbody').innerHTML = d.recientes.map(m => `
        <tr class="pn-row">
          <td>${esc(m.fecha)}</td>
          <td><strong>${esc(m.producto)}</strong>${m.lote ? `<small class="pn-muted pn-block">${esc(m.lote)}</small>` : ''}</td>
          <td>${esc(m.motivo_texto)}${m.nota ? `<small class="pn-muted pn-block">${esc(m.nota)}</small>` : ''}</td>
          <td class="num">${num(-m.cantidad)} ${esc(m.unidad)}</td>
          <td class="num">${cop(m.valor)}</td>
          <td>${esc(m.usuario || '—')}</td>
        </tr>`).join('');
    }
  }

  // --------------------------------------------------------------------------
  // Kardex
  // --------------------------------------------------------------------------
  async function cargarKardex() {
    const k = estado.kardex;
    const resumen = $('bdKardexResumen');
    const csv = document.querySelector('[data-bd-csv]');
    if (csv) csv.href = '/dashboard/bodega/kardex/exportar/' + (k.producto ? `?producto=${encodeURIComponent(k.producto)}` : '');
    if (!k.producto) {
      filaVacia('bdTablaKardex', 8, 'Elige un producto para ver su kardex.');
      $('bdKardexPager').innerHTML = '';
      if (resumen) resumen.hidden = true;
      return;
    }
    const d = await pedir(`/dashboard/bodega/kardex/${encodeURIComponent(k.producto)}/?pagina=${k.pagina}&tipo=${encodeURIComponent(k.tipo)}`);
    const p = d.producto;
    if (resumen) {
      const sinLote = Math.max(0, p.stock - d.stock_en_lotes);
      resumen.innerHTML = `Stock: <strong>${num(p.stock)} ${esc(p.unidad)}</strong> · en ${d.lotes.length} lote(s): ${num(d.stock_en_lotes)}` +
        (sinLote > 0.0005 ? ` · sin lote: ${num(sinLote)}` : '') +
        ` · ${p.vida_util_dias ? `dura ${p.vida_util_dias} días` : 'no vence'}`;
      resumen.hidden = false;
    }
    if (!d.movimientos.length) {
      filaVacia('bdTablaKardex', 8, 'Este producto aún no tiene movimientos.');
    } else {
      document.querySelector('#bdTablaKardex tbody').innerHTML = d.movimientos.map(m => `
        <tr class="pn-row bd-mov-${esc(m.tipo)}">
          <td>${esc(m.fecha)}</td>
          <td>${esc(m.tipo_texto)}${m.motivo_texto ? `<small class="pn-muted pn-block">${esc(m.motivo_texto)}</small>` : ''}${m.venta_id ? `<small class="pn-muted pn-block">VTA-${Number(m.venta_id)}</small>` : ''}</td>
          <td class="num">${m.cantidad > 0 ? `<span class="pn-text-ok">+${num(m.cantidad)}</span>` : ''}</td>
          <td class="num">${m.cantidad < 0 ? `<span class="pn-text-danger">${num(m.cantidad)}</span>` : ''}</td>
          <td class="num"><strong>${num(m.saldo)}</strong></td>
          <td>${esc(m.lote || '—')}</td>
          <td>${esc(m.usuario || '—')}</td>
          <td>${esc(m.nota)}</td>
        </tr>`).join('');
    }
    const pager = $('bdKardexPager');
    if (pager) {
      pager.innerHTML = d.paginas > 1 ? `
        <span>Página ${d.pagina} de ${d.paginas} · ${d.total} movimientos</span>
        <span class="pn-pager-btns">
          <button type="button" data-p="${d.pagina - 1}" ${d.pagina <= 1 ? 'disabled' : ''}>‹ Más recientes</button>
          <button type="button" data-p="${d.pagina + 1}" ${d.pagina >= d.paginas ? 'disabled' : ''}>Más antiguos ›</button>
        </span>` : `<span>${d.total} ${d.total === 1 ? 'movimiento' : 'movimientos'}</span>`;
      pager.querySelectorAll('button[data-p]').forEach(b => b.addEventListener('click', () => {
        estado.kardex.pagina = Number(b.dataset.p);
        cargar('kardex');
      }));
    }
  }

  function abrirKardex(idProducto) {
    window.mostrarSeccion('bodega');
    activarPestana('kardex');
    estado.kardex = { producto: String(idProducto), tipo: '', pagina: 1 };
    const sel = $('bdKardexProducto');
    if (sel) sel.value = String(idProducto);
    const tipo = $('bdKardexTipo');
    if (tipo) tipo.value = '';
    estado.cargadoAlgunaVez = true;
    recargar(true);
  }

  // --------------------------------------------------------------------------
  // Formulario (entrada / merma / conteo)
  // --------------------------------------------------------------------------
  const ACCIONES = {
    entrada: { titulo: 'Entrada de mercancía', cantidad: 'Cantidad que llegó *', boton: 'Sumar al stock', url: '/dashboard/bodega/entrada/' },
    merma: { titulo: 'Registrar merma', cantidad: 'Cantidad perdida *', boton: 'Registrar merma', url: '/dashboard/bodega/merma/' },
    conteo: { titulo: 'Conteo físico', cantidad: 'Cantidad contada en bodega *', boton: 'Guardar conteo', url: '/dashboard/bodega/conteo/' },
  };

  function productoPorId(id) {
    return estado.productos.find(p => String(p.id) === String(id));
  }

  function hoyMas(dias) {
    const d = new Date();
    d.setDate(d.getDate() + dias);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }

  async function alCambiarProductoForm() {
    const p = productoPorId($('bdCampoProducto').value);
    const info = $('bdCampoStock');
    if (info) info.textContent = p ? `En el sistema: ${num(p.stock_actual)} ${p.unidad_medida || ''}` : '';
    if (estado.accion === 'entrada') {
      $('bdCampoVence').value = p && Number(p.vida_util_dias) > 0 ? hoyMas(Number(p.vida_util_dias)) : '';
    }
    if (estado.accion === 'merma') {
      const sel = $('bdCampoLote');
      sel.innerHTML = '<option value="">El que vence primero</option>';
      if (!p) return;
      try {
        const d = await pedir(`/dashboard/bodega/kardex/${p.id}/?pagina=1`);
        sel.innerHTML += d.lotes.map(l => `<option value="${l.id}">${esc(l.codigo)} · quedan ${num(l.disponible)} · ${l.vence ? 'vence ' + esc(l.vence) : 'sin fecha'}</option>`).join('');
        if (estado.loteElegido) sel.value = String(estado.loteElegido);
      } catch (e) { /* sin lotes: se usa el que vence primero */ }
    }
  }

  function abrirFormulario(accion, opciones = {}) {
    const cfg = ACCIONES[accion];
    if (!cfg) return;
    estado.accion = accion;
    estado.loteElegido = opciones.lote || null;
    $('bdModalTitulo').textContent = cfg.titulo;
    $('bdEtiquetaCantidad').textContent = cfg.cantidad;
    $('bdFormGuardar').textContent = cfg.boton;
    document.querySelectorAll('#bdForm [data-solo]').forEach(el => { el.hidden = el.dataset.solo !== accion; });
    const sel = $('bdCampoProducto');
    sel.innerHTML = '<option value="">Elige un producto…</option>' + estado.productos
      .slice().sort((a, b) => String(a.nombre).localeCompare(String(b.nombre), 'es'))
      .map(p => `<option value="${Number(p.id)}">${esc(p.nombre)} (#${esc(p.codigo)})</option>`).join('');
    sel.value = opciones.producto ? String(opciones.producto) : (estado.kardex.producto || '');
    ['bdCampoCantidad', 'bdCampoNota', 'bdCampoCosto'].forEach(id => { const el = $(id); if (el) el.value = ''; });
    $('bdCampoMotivo').value = opciones.motivo || 'danado';
    $('bdFormError').hidden = true;
    alCambiarProductoForm();
    $('modalBodega').classList.add('open');
    setTimeout(() => (sel.value ? $('bdCampoCantidad') : sel).focus(), 50);
  }

  function cerrarFormulario() {
    $('modalBodega').classList.remove('open');
  }

  async function enviarFormulario(e) {
    e.preventDefault();
    const cfg = ACCIONES[estado.accion];
    const error = $('bdFormError');
    const cuerpo = {
      producto: $('bdCampoProducto').value,
      cantidad: $('bdCampoCantidad').value.trim(),
      nota: $('bdCampoNota').value.trim(),
    };
    if (!cuerpo.producto) { error.textContent = 'Elige un producto.'; error.hidden = false; return; }
    if (!cuerpo.cantidad) { error.textContent = 'Escribe la cantidad.'; error.hidden = false; return; }
    if (estado.accion === 'merma') {
      cuerpo.motivo = $('bdCampoMotivo').value;
      cuerpo.lote = $('bdCampoLote').value;
    } else if (estado.accion === 'entrada') {
      cuerpo.fecha_vencimiento = $('bdCampoVence').value;
      cuerpo.costo_unitario = $('bdCampoCosto').value.trim();
    }
    const boton = $('bdFormGuardar');
    boton.disabled = true;
    try {
      const d = await pedir(cfg.url, { body: cuerpo });
      const p = productoPorId(cuerpo.producto);
      if (p && d.producto) p.stock_actual = d.producto.stock;
      cerrarFormulario();
      aviso(d.mensaje);
      recargar(true);
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
    } finally {
      boton.disabled = false;
    }
  }

  // --------------------------------------------------------------------------
  // Pestañas y carga
  // --------------------------------------------------------------------------
  const CARGAS = {
    vencimientos: cargarVencimientos,
    reabastecer: cargarReabastecer,
    mermas: cargarMermas,
    kardex: cargarKardex,
  };

  async function cargar(pestana) {
    // Si ya hay una consulta en curso (p. ej. se cambió un filtro), se repite al terminar
    // para que la tabla muestre siempre lo último que se eligió.
    if (estado.cargando[pestana]) { estado.repetir[pestana] = true; return; }
    estado.cargando[pestana] = true;
    try {
      await CARGAS[pestana]();
    } catch (e) {
      aviso(e.message, 'error');
    } finally {
      estado.cargando[pestana] = false;
      if (estado.repetir[pestana]) {
        estado.repetir[pestana] = false;
        cargar(pestana);
      }
    }
  }

  function recargar(forzar = false) {
    if (!forzar && !seccionVisible()) return;
    cargar(estado.pestana);
    // Los indicadores de arriba (rojo, amarillo, mermas) se mantienen al día aunque se mire otra pestaña.
    if (estado.pestana !== 'vencimientos') cargar('vencimientos');
    if (estado.pestana !== 'mermas') cargar('mermas');
  }

  function activarPestana(nombre) {
    estado.pestana = nombre;
    const sec = $('seccion-bodega');
    sec.querySelectorAll('.pn-tab').forEach(t => {
      const activa = t.dataset.tab === nombre;
      t.classList.toggle('active', activa);
      t.setAttribute('aria-selected', activa ? 'true' : 'false');
    });
    sec.querySelectorAll('.pn-tabpanel').forEach(p => { p.hidden = p.dataset.tabpanel !== nombre; });
  }

  function setBd(clave, valor) {
    const el = document.querySelector(`[data-bd="${clave}"]`);
    if (el) el.textContent = valor;
  }

  function llenarSelectKardex() {
    const sel = $('bdKardexProducto');
    if (!sel) return;
    const actual = sel.value || estado.kardex.producto;
    sel.innerHTML = '<option value="">Elige un producto…</option>' + estado.productos
      .slice().sort((a, b) => String(a.nombre).localeCompare(String(b.nombre), 'es'))
      .map(p => `<option value="${Number(p.id)}">${esc(p.nombre)} · ${num(p.stock_actual)} ${esc(p.unidad_medida || '')}</option>`).join('');
    sel.value = actual;
  }

  // Desde Resumen («Necesita atención») o desde el botón Kardex de Inventario.
  window.bodegaIr = function (filtro) {
    activarPestana('vencimientos');
    estado.filtroLotes = ['rojo', 'amarillo', 'ok'].includes(filtro) ? filtro : 'todos';
    document.querySelectorAll('#bdFiltrosLotes .pn-chip').forEach(c => c.classList.toggle('active', c.dataset.filtro === estado.filtroLotes));
    pintarLotes();
    estado.cargadoAlgunaVez = true;
    recargar(true);
  };
  window.abrirKardexProducto = abrirKardex;

  document.addEventListener('DOMContentLoaded', () => {
    const sec = $('seccion-bodega');
    if (!sec) return;
    try { estado.productos = JSON.parse($('data-inventario')?.textContent || '[]'); } catch (e) { estado.productos = []; }
    llenarSelectKardex();

    sec.querySelectorAll('.pn-tab').forEach(t => t.addEventListener('click', () => {
      activarPestana(t.dataset.tab);
      cargar(t.dataset.tab);
    }));
    document.querySelectorAll('#bdFiltrosLotes .pn-chip').forEach(c => c.addEventListener('click', () => {
      estado.filtroLotes = c.dataset.filtro;
      document.querySelectorAll('#bdFiltrosLotes .pn-chip').forEach(x => x.classList.toggle('active', x === c));
      pintarLotes();
    }));
    document.querySelectorAll('#bdPeriodoMermas button').forEach(b => b.addEventListener('click', () => {
      estado.diasMermas = Number(b.dataset.dias);
      document.querySelectorAll('#bdPeriodoMermas button').forEach(x => x.classList.toggle('active', x === b));
      cargar('mermas');
    }));
    $('bdDias')?.addEventListener('change', () => cargar('reabastecer'));
    $('bdCobertura')?.addEventListener('change', () => cargar('reabastecer'));
    $('bdCopiarPedido')?.addEventListener('click', copiarPedido);
    $('bdKardexProducto')?.addEventListener('change', (e) => {
      estado.kardex = { producto: e.target.value, tipo: $('bdKardexTipo').value, pagina: 1 };
      cargar('kardex');
    });
    $('bdKardexTipo')?.addEventListener('change', (e) => {
      estado.kardex.tipo = e.target.value;
      estado.kardex.pagina = 1;
      cargar('kardex');
    });

    document.querySelectorAll('[data-bd-accion]').forEach(b => b.addEventListener('click', () => abrirFormulario(b.dataset.bdAccion)));
    document.querySelectorAll('[data-bd-cerrar]').forEach(b => b.addEventListener('click', cerrarFormulario));
    $('modalBodega')?.addEventListener('click', (e) => { if (e.target.id === 'modalBodega') cerrarFormulario(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('modalBodega')?.classList.contains('open')) cerrarFormulario(); });
    $('bdForm')?.addEventListener('submit', enviarFormulario);
    $('bdCampoProducto')?.addEventListener('change', alCambiarProductoForm);

    // Botones dentro de las tablas (se dibujan de nuevo con cada carga).
    sec.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.loteBaja) darDeBaja(b.dataset.loteBaja, b.dataset.texto);
      else if (b.dataset.loteFecha) cambiarFecha(b.dataset.loteFecha, b.dataset.vence);
      else if (b.dataset.loteMerma) abrirFormulario('merma', { producto: b.dataset.producto, lote: b.dataset.loteMerma, motivo: 'vencido' });
      else if (b.dataset.kardex) abrirKardex(b.dataset.kardex);
    });

    // Al abrir la sección por primera vez se cargan sus datos; luego, con cada cambio del panel.
    document.querySelectorAll('.pn-nav-item[data-section="bodega"]').forEach(b => b.addEventListener('click', () => {
      if (!estado.cargadoAlgunaVez) { estado.cargadoAlgunaVez = true; recargar(true); }
    }));
    if ((window.location.hash || '') === '#bodega') { estado.cargadoAlgunaVez = true; recargar(true); }
    window.addEventListener('hashchange', () => {
      if (window.location.hash === '#bodega' && !estado.cargadoAlgunaVez) { estado.cargadoAlgunaVez = true; recargar(true); }
    });

    document.addEventListener('panel:datos-actualizados', (e) => {
      if (e.detail && Array.isArray(e.detail.productos)) {
        estado.productos = e.detail.productos;
        llenarSelectKardex();
      }
      if (seccionVisible()) recargar();
    });
  });
})();
