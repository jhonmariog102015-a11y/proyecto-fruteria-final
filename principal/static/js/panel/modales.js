/**
 * ============================================================================
 * MODALES DEL PANEL ADMINISTRATIVO (principal/static/js/panel/modales.js)
 * ============================================================================
 * Funciones globales que usan los formularios de templates/principal/panel/
 * partials/modales.html (onclick="abrirModal…"):
 *   1. Productos: cálculo de precio con merma, margen y ofertas.
 *   2. Categorías y proveedores.
 *   3. Usuarios y roles.
 *   4. Ventas y calculadora de frutas por peso.
 *   5. Pedidos a proveedores por sede.
 *   6. Utilidades compartidas (formato COP, escape HTML, menú lateral móvil).
 * El comportamiento propio del panel (secciones, gráficas, sincronización) vive
 * en panel/dashboard.js, que se carga después de este archivo.
 * ============================================================================
 */

// ============================================================================
// 0. UTILIDADES COMPARTIDAS
// ============================================================================
function normalizarTexto(texto) {
  return String(texto || '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .trim();
}

function formatearCOP(valor) {
  // Mismo formato que el filtro de plantilla |cop: '$12.500' / '-$3.200'
  const entero = Math.round(Number(valor) || 0);
  return (entero < 0 ? '-$' : '$') + Math.abs(entero).toLocaleString('es-CO');
}

// Escapa texto antes de insertarlo con innerHTML o dentro de atributos (previene XSS).
function escaparHtml(valor) {
  return String(valor ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function toggleDashboardSidebar(open) {
  const sidebar = document.getElementById('dashSidebar') || document.querySelector('.sidebar');
  const overlay = document.getElementById('dashSidebarOverlay');
  const menuBtn = document.getElementById('btnDashboardMenu');
  if (!sidebar) return;

  const shouldOpen = (open !== undefined) ? Boolean(open) : !sidebar.classList.contains('sidebar-open');
  if (shouldOpen) {
    sidebar.classList.add('sidebar-open');
    if (overlay) overlay.classList.add('open');
    if (menuBtn) menuBtn.setAttribute('aria-expanded', 'true');
    document.body.classList.add('dash-drawer-locked');
  } else {
    sidebar.classList.remove('sidebar-open');
    if (overlay) overlay.classList.remove('open');
    if (menuBtn) menuBtn.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('dash-drawer-locked');
  }
}

// ============================================================================
// 1. MODALES DE PRODUCTOS, MERMA Y REDONDEO COMERCIAL (Hoja3)
// ============================================================================
// NOTA TÉCNICA PARA EL EQUIPO (GAES):
// Se integró la fórmula financiera de las hojas 'PEDIDO - PAGOS - PRECIOS',
// 'PEDIDO GRANOS' y 'Hoja3' del libro precios_(2).xlsm:
//   Unidades Útiles = Medida Bulto - Merma
//   Costo Unitario Real = Costo Bulto / Unidades Útiles
//   Precio Venta Sugerido = Redondear_100(Costo Unitario Real * Factor Utilidad)
// ============================================================================

function redondearHoja3(valor, modo = 'cercano') {
  const num = Number(valor) || 0;
  if (num <= 0) return 0;
  const paso = num < 1000 ? 50 : 100;
  if (modo === 'arriba') {
    return Math.ceil(num / paso) * paso;
  }
  return Math.round(num / paso) * paso;
}

function calcularPrecioConMermaModal(prefijo) {
  const esNuevo = prefijo === 'nuevo';
  const idCostoBulto = esNuevo ? 'nuevo_costo_bulto' : 'edit_costo_bulto';
  const idMedida = esNuevo ? 'nuevo_medida_bulto' : 'edit_medida_bulto';
  const idMerma = esNuevo ? 'nuevo_merma' : 'edit_merma';
  const idFactor = esNuevo ? 'nuevo_factor_utilidad' : 'edit_factor_utilidad';
  const idRedondeo = esNuevo ? 'nuevo_redondeo' : 'edit_redondeo';
  const idModoRedondeo = esNuevo ? 'nuevo_modo_redondeo' : 'edit_modo_redondeo';
  const idCostoUnit = esNuevo ? 'nuevo_costo' : 'edit_costo';
  const idPrecioUnit = esNuevo ? 'nuevo_precio' : 'edit_precio';
  const idResumen = esNuevo ? 'resumenMermaNuevo' : 'resumenMermaEdit';

  const costoBulto = parseFloat(document.getElementById(idCostoBulto)?.value) || 0;
  const medida = parseFloat(document.getElementById(idMedida)?.value) || 1;
  const merma = parseFloat(document.getElementById(idMerma)?.value) || 0;
  const factor = parseFloat(document.getElementById(idFactor)?.value) || 1.35;
  const usarRedondeo = document.getElementById(idRedondeo)?.checked !== false;
  const modoRedondeo = document.getElementById(idModoRedondeo)?.value || 'cercano';

  const unidadesUtiles = Math.max(0.01, medida - merma);
  const resumenEl = document.getElementById(idResumen);

  if (costoBulto > 0) {
    const costoUnitarioReal = costoBulto / unidadesUtiles;
    const precioExacto = costoUnitarioReal * factor;
    const inputCosto = document.getElementById(idCostoUnit);
    const inputPrecio = document.getElementById(idPrecioUnit);
    if (inputCosto) inputCosto.value = costoUnitarioReal.toFixed(2);

    let precioFinal = parseFloat(inputPrecio?.value) || Math.round(precioExacto);
    if (modoRedondeo !== 'manual') {
      precioFinal = usarRedondeo ? redondearHoja3(precioExacto, modoRedondeo) : Math.round(precioExacto);
      if (inputPrecio) inputPrecio.value = precioFinal.toFixed(2);
    }

    if (resumenEl) {
      resumenEl.innerHTML = `
        Unidades útiles: <strong>${unidadesUtiles.toFixed(1)}</strong> (${medida} - ${merma} merma) •
        Costo real: <strong>$${Math.round(costoUnitarioReal).toLocaleString('es-CO')}</strong> •
        Exacto: $${Math.round(precioExacto).toLocaleString('es-CO')} →
        <strong>Venta Hoja3 (${modoRedondeo}): $${precioFinal.toLocaleString('es-CO')} COP</strong>
      `;
    }

    if (esNuevo) {
      calcularMargenNuevo();
    } else {
      calcularMargenEditar();
    }
  } else if (resumenEl) {
    resumenEl.innerHTML = `
      Unidades útiles: <strong>${unidadesUtiles.toFixed(1)}</strong> •
      Si Costo Bulto es <strong>0</strong>, el sistema conserva automáticamente el <strong>PRECIO BASE</strong> anterior.
    `;
  }
}

function abrirModalNuevoProducto() {
  document.getElementById('modalNuevoProducto').classList.add('open');
  document.getElementById('nuevo_nombre').focus();
}

function cerrarModalNuevoProducto() {
  document.getElementById('modalNuevoProducto').classList.remove('open');
}

function toggleOfertaNuevo() {
  const chk = document.getElementById('nuevo_en_oferta');
  const wrap = document.getElementById('wrapOfertaNuevo');
  wrap.style.display = chk.checked ? 'block' : 'none';
  if (!chk.checked) {
    document.getElementById('nuevo_precio_oferta').value = '';
  }
  calcularMargenNuevo();
}

function calcularMargenNuevo() {
  const costo = parseFloat(document.getElementById('nuevo_costo').value) || 0;
  const precio = parseFloat(document.getElementById('nuevo_precio').value) || 0;
  const enOferta = document.getElementById('nuevo_en_oferta').checked;
  const precioOferta = parseFloat(document.getElementById('nuevo_precio_oferta').value) || 0;

  const precioEfectivo = (enOferta && precioOferta > 0) ? precioOferta : precio;
  const ganancia = precioEfectivo - costo;
  const margenPorcentaje = costo > 0 ? ((ganancia / costo) * 100).toFixed(1) : '0.0';

  const valBox = document.getElementById('calcValNuevo');
  valBox.textContent = `+$${Math.round(ganancia).toLocaleString('es-CO')} COP (${margenPorcentaje}%)`;
  valBox.style.color = ganancia >= 0 ? '#15803d' : '#dc2626';
}

function abrirModalEditar(btn) {
  const id = btn.getAttribute('data-id');
  const codigo = btn.getAttribute('data-codigo') || '';
  const tipo = btn.getAttribute('data-tipo') || 'P';
  const proveedorId = btn.getAttribute('data-proveedor') || '';
  const nombre = btn.getAttribute('data-nombre');
  const catId = btn.getAttribute('data-categoria');
  const costoBulto = btn.getAttribute('data-costo-bulto') || '';
  const medidaBulto = btn.getAttribute('data-medida-bulto') || '1';
  const merma = btn.getAttribute('data-merma') || '0';
  const factorUtilidad = btn.getAttribute('data-factor-utilidad') || '1.35';
  const redondeo = btn.getAttribute('data-redondeo') !== 'false';
  const modoRedondeo = btn.getAttribute('data-modo-redondeo') || 'cercano';
  const costo = btn.getAttribute('data-costo');
  const precio = btn.getAttribute('data-precio');
  const enOferta = btn.getAttribute('data-oferta') === 'true';
  const precioOferta = btn.getAttribute('data-precio-oferta');
  const stock = btn.getAttribute('data-stock');
  const stockMin = btn.getAttribute('data-stock-min');
  const unidad = btn.getAttribute('data-unidad');
  const origen = btn.getAttribute('data-origen');
  const imagen = btn.getAttribute('data-imagen');
  const estado = btn.getAttribute('data-estado');

  document.getElementById('formEditarProducto').action = `/dashboard/producto/${id}/editar/`;

  document.getElementById('edit_nombre').value = nombre || '';
  if (document.getElementById('edit_codigo')) document.getElementById('edit_codigo').value = codigo;
  if (document.getElementById('edit_tipo_item')) document.getElementById('edit_tipo_item').value = tipo;
  if (document.getElementById('edit_proveedor')) document.getElementById('edit_proveedor').value = proveedorId;
  document.getElementById('edit_categoria').value = catId || '';
  if (document.getElementById('edit_costo_bulto')) document.getElementById('edit_costo_bulto').value = parseFloat(costoBulto) || 0;
  if (document.getElementById('edit_medida_bulto')) document.getElementById('edit_medida_bulto').value = parseFloat(medidaBulto) || 1;
  if (document.getElementById('edit_merma')) document.getElementById('edit_merma').value = parseFloat(merma) || 0;
  if (document.getElementById('edit_factor_utilidad')) document.getElementById('edit_factor_utilidad').value = parseFloat(factorUtilidad) || 1.35;
  if (document.getElementById('edit_redondeo')) document.getElementById('edit_redondeo').checked = redondeo;
  if (document.getElementById('edit_modo_redondeo')) document.getElementById('edit_modo_redondeo').value = modoRedondeo;

  document.getElementById('edit_costo').value = parseFloat(costo) || '';
  document.getElementById('edit_precio').value = parseFloat(precio) || '';
  document.getElementById('edit_stock').value = parseFloat(stock) || 0;
  document.getElementById('edit_stock_min').value = parseFloat(stockMin) || 0;
  const vidaUtil = document.getElementById('edit_vida_util');
  if (vidaUtil) vidaUtil.value = parseInt(btn.getAttribute('data-vida-util'), 10) || 0;
  document.getElementById('edit_unidad').value = unidad || 'kg';
  document.getElementById('edit_origen').value = origen || '';
  document.getElementById('edit_imagen').value = imagen || '';
  document.getElementById('edit_estado').value = estado || 'Disponible';

  const chkOferta = document.getElementById('edit_en_oferta');
  chkOferta.checked = enOferta;
  document.getElementById('wrapOfertaEditar').style.display = enOferta ? 'block' : 'none';
  document.getElementById('edit_precio_oferta').value = precioOferta || '';

  const mNum = parseFloat(medidaBulto) || 1;
  const mermaNum = parseFloat(merma) || 0;
  const utiles = Math.max(0.01, mNum - mermaNum);
  const resumenEdit = document.getElementById('resumenMermaEdit');
  if (resumenEdit) {
    resumenEdit.innerHTML = `Unidades útiles actuales: <strong>${utiles.toFixed(1)} ${unidad || 'kg'}</strong> (${mNum} - ${mermaNum} merma) • Costo Bulto: <strong>$${Math.round(parseFloat(costoBulto) || 0).toLocaleString('es-CO')}</strong>`;
  }

  calcularMargenEditar();
  document.getElementById('modalEditarProducto').classList.add('open');
}

function cerrarModalEditar() {
  document.getElementById('modalEditarProducto').classList.remove('open');
}

function toggleOfertaEditar() {
  const chk = document.getElementById('edit_en_oferta');
  const wrap = document.getElementById('wrapOfertaEditar');
  wrap.style.display = chk.checked ? 'block' : 'none';
  if (!chk.checked) {
    document.getElementById('edit_precio_oferta').value = '';
  }
  calcularMargenEditar();
}

function calcularMargenEditar() {
  const costo = parseFloat(document.getElementById('edit_costo').value) || 0;
  const precio = parseFloat(document.getElementById('edit_precio').value) || 0;
  const enOferta = document.getElementById('edit_en_oferta').checked;
  const precioOferta = parseFloat(document.getElementById('edit_precio_oferta').value) || 0;

  const precioEfectivo = (enOferta && precioOferta > 0) ? precioOferta : precio;
  const ganancia = precioEfectivo - costo;
  const margenPorcentaje = costo > 0 ? ((ganancia / costo) * 100).toFixed(1) : '0.0';

  const valBox = document.getElementById('calcValEditar');
  valBox.textContent = `+$${Math.round(ganancia).toLocaleString('es-CO')} COP (${margenPorcentaje}%)`;
  valBox.style.color = ganancia >= 0 ? '#15803d' : '#dc2626';
}

function abrirModalEliminar(btn) {
  const id = btn.getAttribute('data-id');
  const nombre = btn.getAttribute('data-nombre');
  document.getElementById('formEliminarProducto').action = `/dashboard/producto/${id}/eliminar/`;
  document.getElementById('eliminarNombreProducto').textContent = `"${nombre}"`;
  document.getElementById('modalEliminarProducto').classList.add('open');
}

function cerrarModalEliminar() {
  document.getElementById('modalEliminarProducto').classList.remove('open');
}

// ============================================================================
// 2. MODALES DE CATEGORÍAS Y PROVEEDORES AGRÍCOLAS
// ============================================================================
function abrirModalNuevaCategoria() {
  document.getElementById('modalNuevaCategoria').classList.add('open');
  document.getElementById('cat_nombre').focus();
}

function cerrarModalNuevaCategoria() {
  document.getElementById('modalNuevaCategoria').classList.remove('open');
}

function abrirModalNuevoProveedor() {
  document.getElementById('modalNuevoProveedor').classList.add('open');
  const input = document.getElementById('nuevo_prov_razon');
  if (input) input.focus();
}

function cerrarModalNuevoProveedor() {
  document.getElementById('modalNuevoProveedor').classList.remove('open');
}

function abrirModalEditarProveedor(btn) {
  const id = btn.getAttribute('data-id');
  document.getElementById('formEditarProveedor').action = `/dashboard/proveedor/${id}/editar/`;
  document.getElementById('edit_prov_razon').value = btn.getAttribute('data-razon') || '';
  document.getElementById('edit_prov_nit').value = btn.getAttribute('data-nit') || '';
  document.getElementById('edit_prov_contacto').value = btn.getAttribute('data-contacto') || '';
  document.getElementById('edit_prov_telefono').value = btn.getAttribute('data-telefono') || '';
  document.getElementById('edit_prov_email').value = btn.getAttribute('data-email') || '';
  document.getElementById('edit_prov_calif').value = btn.getAttribute('data-calificacion') || '5.0';
  document.getElementById('edit_prov_estado').value = btn.getAttribute('data-estado') || 'Activo';
  document.getElementById('modalEditarProveedor').classList.add('open');
}

function cerrarModalEditarProveedor() {
  document.getElementById('modalEditarProveedor').classList.remove('open');
}

function abrirModalEliminarProveedor(btn) {
  const id = btn.getAttribute('data-id');
  document.getElementById('formEliminarProveedor').action = `/dashboard/proveedor/${id}/eliminar/`;
  document.getElementById('eliminarRazonProveedor').textContent = `"${btn.getAttribute('data-razon')}"`;
  document.getElementById('modalEliminarProveedor').classList.add('open');
}

function cerrarModalEliminarProveedor() {
  document.getElementById('modalEliminarProveedor').classList.remove('open');
}

// ============================================================================
// 3. MODALES DE USUARIOS Y ROLES (RBAC)
// ============================================================================
function abrirModalNuevoUsuario() {
  const modal = document.getElementById('modalNuevoUsuario');
  if (modal) {
    modal.classList.add('open');
    const input = document.getElementById('nuevo_usu_username');
    if (input) input.focus();
  }
}

function cerrarModalNuevoUsuario() {
  const modal = document.getElementById('modalNuevoUsuario');
  if (modal) modal.classList.remove('open');
}

function abrirModalEditarUsuario(btn) {
  const id = btn.getAttribute('data-id');
  const username = btn.getAttribute('data-username');
  const firstname = btn.getAttribute('data-firstname');
  const lastname = btn.getAttribute('data-lastname');
  const email = btn.getAttribute('data-email');
  const telefono = btn.getAttribute('data-telefono');
  const rol = btn.getAttribute('data-rol');
  const estado = btn.getAttribute('data-estado');

  document.getElementById('formEditarUsuario').action = `/dashboard/usuario/${id}/editar/`;
  document.getElementById('edit_usu_username').value = username || '';
  document.getElementById('edit_usu_firstname').value = firstname || '';
  document.getElementById('edit_usu_lastname').value = lastname || '';
  document.getElementById('edit_usu_email').value = email || '';
  document.getElementById('edit_usu_telefono').value = telefono || '';
  document.getElementById('edit_usu_rol').value = rol || 'cajero';
  document.getElementById('edit_usu_estado').value = estado || 'activo';
  document.getElementById('edit_usu_password').value = '';

  document.getElementById('modalEditarUsuario').classList.add('open');
}

function cerrarModalEditarUsuario() {
  const modal = document.getElementById('modalEditarUsuario');
  if (modal) modal.classList.remove('open');
}

function abrirModalEliminarUsuario(btn) {
  const id = btn.getAttribute('data-id');
  const username = btn.getAttribute('data-username');
  const rol = btn.getAttribute('data-rol');

  document.getElementById('formEliminarUsuario').action = `/dashboard/usuario/${id}/eliminar/`;
  document.getElementById('eliminarNombreUsuario').textContent = `@${username}`;
  document.getElementById('eliminarRolUsuario').textContent = `Rol asignado: ${rol ? rol.toUpperCase() : 'USUARIO'}`;

  document.getElementById('modalEliminarUsuario').classList.add('open');
}

function cerrarModalEliminarUsuario() {
  const modal = document.getElementById('modalEliminarUsuario');
  if (modal) modal.classList.remove('open');
}

// ============================================================================
// 4. MODALES DE VENTAS Y CALCULADORA DE FRUTAS POR PESO (CON DETALLEVENTA)
// ============================================================================
let itemsNuevaVentaModal = [];

function actualizarInputItemsNuevaVenta() {
  const inputJson = document.getElementById('nueva_venta_items_json');
  if (inputJson) {
    inputJson.value = JSON.stringify(itemsNuevaVentaModal);
  }
}

function abrirModalNuevaVenta() {
  const modal = document.getElementById('modalNuevaVenta');
  if (modal) {
    itemsNuevaVentaModal = [];
    actualizarInputItemsNuevaVenta();
    const sub = document.getElementById('nueva_venta_subtotal');
    const desc = document.getElementById('nueva_venta_descuento');
    if (sub) { sub.value = '0'; sub.readOnly = false; }
    if (desc) desc.value = '0';
    modal.classList.add('open');
    recalcularTotalesNuevaVenta();
  }
}

function cerrarModalNuevaVenta() {
  const modal = document.getElementById('modalNuevaVenta');
  if (modal) modal.classList.remove('open');
}

function recalcularTotalesNuevaVenta() {
  const sub = parseFloat(document.getElementById('nueva_venta_subtotal').value) || 0;
  let desc = parseFloat(document.getElementById('nueva_venta_descuento').value) || 0;
  if (desc > sub) {
    desc = sub;
    document.getElementById('nueva_venta_descuento').value = desc.toFixed(2);
  }
  const total = Math.max(0, sub - desc);
  document.getElementById('nueva_venta_total').value = total.toFixed(2);
  document.getElementById('nv_lbl_total').textContent = '$' + total.toLocaleString('es-CO', { minimumFractionDigits: 0, maximumFractionDigits: 2 }) + ' COP';
}

function sumarFrutaNuevaVenta() {
  const sel = document.getElementById('nv_sel_fruta');
  const opt = sel?.options[sel.selectedIndex];
  const idProd = opt?.value || '';
  const precio = parseFloat(opt?.getAttribute('data-precio')) || 0;
  const cant = parseFloat(document.getElementById('nv_cant_fruta').value) || 0;
  if (precio > 0 && cant > 0) {
    const monto = precio * cant;
    let sub = parseFloat(document.getElementById('nueva_venta_subtotal').value) || 0;
    sub += monto;
    document.getElementById('nueva_venta_subtotal').value = sub.toFixed(2);
    if (idProd) {
      const existente = itemsNuevaVentaModal.find(it => String(it.id) === String(idProd));
      if (existente) {
        existente.cantidad = Number((existente.cantidad + cant).toFixed(3));
      } else {
        itemsNuevaVentaModal.push({
          id: parseInt(idProd, 10),
          nombre: (opt.textContent || '').trim(),
          precio: precio,
          cantidad: cant
        });
      }
      actualizarInputItemsNuevaVenta();
      // Con productos, el subtotal lo calcula el servidor con los precios vigentes.
      document.getElementById('nueva_venta_subtotal').readOnly = true;
    }
    recalcularTotalesNuevaVenta();
  }
}

// Selecciona un valor en un <select>; si no existe entre las opciones (p. ej. ventas
// 'WhatsApp' / 'Transferencia' creadas desde la tienda), lo agrega para no perderlo al guardar.
function seleccionarOpcionConservando(idSelect, valor) {
  const select = document.getElementById(idSelect);
  if (!select) return;
  const existe = Array.from(select.options).some(o => o.value === valor);
  if (!existe && valor) {
    select.add(new Option(valor, valor));
  }
  select.value = valor;
}

function abrirModalEditarVenta(btn) {
  const id = btn.getAttribute('data-id');
  const cliente = btn.getAttribute('data-cliente') || '';
  const origen = btn.getAttribute('data-origen') || 'Tienda Física';
  const medio = btn.getAttribute('data-medio') || 'Efectivo';
  const subtotal = parseFloat(btn.getAttribute('data-subtotal')) || 0;
  const descuento = parseFloat(btn.getAttribute('data-descuento')) || 0;
  const total = parseFloat(btn.getAttribute('data-total')) || 0;
  const estado = btn.getAttribute('data-estado') || 'Completada';

  document.getElementById('formEditarVenta').action = `/dashboard/venta/${id}/editar/`;
  document.getElementById('lblEditarIdVenta').textContent = `#VTA-${id}`;
  seleccionarOpcionConservando('edit_venta_origen', origen);
  document.getElementById('edit_venta_cliente').value = cliente;
  seleccionarOpcionConservando('edit_venta_medio', medio);
  document.getElementById('edit_venta_estado').value = estado;
  document.getElementById('edit_venta_subtotal').value = subtotal.toFixed(2);
  // Una venta con productos tiene el subtotal fijado por sus líneas: solo se edita el descuento.
  document.getElementById('edit_venta_subtotal').readOnly = (parseInt(btn.getAttribute('data-lineas'), 10) || 0) > 0;
  document.getElementById('edit_venta_descuento').value = descuento.toFixed(2);
  document.getElementById('edit_venta_total').value = total.toFixed(2);
  document.getElementById('edit_lbl_total').textContent = '$' + total.toLocaleString('es-CO', { minimumFractionDigits: 0, maximumFractionDigits: 2 }) + ' COP';

  const modal = document.getElementById('modalEditarVenta');
  if (modal) modal.classList.add('open');
}

function cerrarModalEditarVenta() {
  const modal = document.getElementById('modalEditarVenta');
  if (modal) modal.classList.remove('open');
}

function recalcularTotalesEditarVenta() {
  const sub = parseFloat(document.getElementById('edit_venta_subtotal').value) || 0;
  let desc = parseFloat(document.getElementById('edit_venta_descuento').value) || 0;
  if (desc > sub) {
    desc = sub;
    document.getElementById('edit_venta_descuento').value = desc.toFixed(2);
  }
  const total = Math.max(0, sub - desc);
  document.getElementById('edit_venta_total').value = total.toFixed(2);
  document.getElementById('edit_lbl_total').textContent = '$' + total.toLocaleString('es-CO', { minimumFractionDigits: 0, maximumFractionDigits: 2 }) + ' COP';
}

function abrirModalEliminarVenta(btn) {
  const id = btn.getAttribute('data-id');
  const total = parseFloat(btn.getAttribute('data-total')) || 0;
  const cajero = btn.getAttribute('data-cajero') || '';

  document.getElementById('formEliminarVenta').action = `/dashboard/venta/${id}/eliminar/`;
  document.getElementById('eliminarIdVenta').textContent = `#VTA-${id}`;
  document.getElementById('eliminarTotalVenta').textContent = `Total Neto: $${total.toLocaleString('es-CO', { minimumFractionDigits: 0, maximumFractionDigits: 2 })} COP • Cajero: ${cajero}`;

  const modal = document.getElementById('modalEliminarVenta');
  if (modal) modal.classList.add('open');
}

function cerrarModalEliminarVenta() {
  const modal = document.getElementById('modalEliminarVenta');
  if (modal) modal.classList.remove('open');
}

// ============================================================================
// 5. MODAL DE PEDIDOS A PROVEEDORES POR SEDE
// ============================================================================
function sincronizarProductoModalPedido() {
  const selProd = document.getElementById('ped_producto');
  if (!selProd) return;
  const opt = selProd.options[selProd.selectedIndex];
  if (!opt) return;

  const provId = opt.getAttribute('data-proveedor');
  const costoBulto = parseFloat(opt.getAttribute('data-costo-bulto')) || 0;

  const selProv = document.getElementById('ped_proveedor');
  if (selProv && provId) {
    selProv.value = provId;
  }

  const inputCosto = document.getElementById('ped_costo_bulto');
  if (inputCosto && (!parseFloat(inputCosto.value) || parseFloat(inputCosto.value) === 0)) {
    inputCosto.value = costoBulto;
  }
  recalcularModalPedidoSedes();
}

function recalcularModalPedidoSedes() {
  const tib = parseFloat(document.getElementById('ped_tib')?.value) || 0;
  const nob = parseFloat(document.getElementById('ped_nob')?.value) || 0;
  const fir = parseFloat(document.getElementById('ped_fir')?.value) || 0;
  const aqu = parseFloat(document.getElementById('ped_aqu')?.value) || 0;
  const la14 = parseFloat(document.getElementById('ped_la14')?.value) || 0;
  const la18 = parseFloat(document.getElementById('ped_la18')?.value) || 0;
  const sr = parseFloat(document.getElementById('ped_santarosa')?.value) || 0;
  const totalPed = tib + nob + fir + aqu + la14 + la18 + sr;

  const costoBulto = parseFloat(document.getElementById('ped_costo_bulto')?.value) || 0;
  const recb = parseFloat(document.getElementById('ped_recb')?.value) || 0;
  const bultosLiq = recb > 0 ? recb : totalPed;
  const totalLiq = bultosLiq * costoBulto;

  const lbl = document.getElementById('lblTotalBultosModalPedido');
  if (lbl) {
    lbl.textContent = `Total Ped: ${totalPed} bulto(s) • Liquidación: $${Math.round(totalLiq).toLocaleString('es-CO')} COP`;
  }
}

function abrirModalPedidoProveedor() {
  const modal = document.getElementById('modalPedidoProveedor');
  if (!modal) return;

  const titulo = document.getElementById('tituloModalPedidoProveedor');
  if (titulo) titulo.textContent = 'Registrar Pedido por Sedes y Liquidación (PEDIDO-PAGOS)';

  document.getElementById('ped_id_pedido').value = '';
  document.getElementById('ped_tib').value = '0';
  document.getElementById('ped_nob').value = '0';
  document.getElementById('ped_fir').value = '0';
  document.getElementById('ped_aqu').value = '0';
  document.getElementById('ped_la14').value = '0';
  document.getElementById('ped_la18').value = '0';
  if (document.getElementById('ped_santarosa')) document.getElementById('ped_santarosa').value = '0';
  document.getElementById('ped_recb').value = '0';
  document.getElementById('ped_pago_ant').value = '0';
  if (document.getElementById('ped_monto_abonado')) document.getElementById('ped_monto_abonado').value = '0';
  document.getElementById('ped_estado_pago').value = 'Pendiente';
  const chkStock = document.getElementById('ped_confirmar_stock');
  if (chkStock) chkStock.checked = false;
  const chkPrecio = document.getElementById('ped_actualizar_precio');
  if (chkPrecio) chkPrecio.checked = false;

  sincronizarProductoModalPedido();
  modal.classList.add('open');
}

function abrirModalEditarPedidoProveedor(btn) {
  const modal = document.getElementById('modalPedidoProveedor');
  if (!modal) return;

  const titulo = document.getElementById('tituloModalPedidoProveedor');
  if (titulo) titulo.textContent = 'Modificar Pedido por Sedes y Recepción (Ped vs Recb)';

  document.getElementById('ped_id_pedido').value = btn.getAttribute('data-id') || '';
  document.getElementById('ped_producto').value = btn.getAttribute('data-producto') || '';
  document.getElementById('ped_proveedor').value = btn.getAttribute('data-proveedor') || '';
  document.getElementById('ped_tib').value = parseFloat(btn.getAttribute('data-tib')) || 0;
  document.getElementById('ped_nob').value = parseFloat(btn.getAttribute('data-nob')) || 0;
  document.getElementById('ped_fir').value = parseFloat(btn.getAttribute('data-fir')) || 0;
  document.getElementById('ped_aqu').value = parseFloat(btn.getAttribute('data-aqu')) || 0;
  document.getElementById('ped_la14').value = parseFloat(btn.getAttribute('data-la14')) || 0;
  document.getElementById('ped_la18').value = parseFloat(btn.getAttribute('data-la18')) || 0;
  if (document.getElementById('ped_santarosa')) {
    document.getElementById('ped_santarosa').value = parseFloat(btn.getAttribute('data-santarosa')) || 0;
  }
  document.getElementById('ped_recb').value = parseFloat(btn.getAttribute('data-recb')) || 0;
  document.getElementById('ped_costo_bulto').value = parseFloat(btn.getAttribute('data-costo-bulto')) || 0;
  document.getElementById('ped_pago_ant').value = parseFloat(btn.getAttribute('data-pago-ant')) || 0;
  if (document.getElementById('ped_monto_abonado')) {
    document.getElementById('ped_monto_abonado').value = parseFloat(btn.getAttribute('data-monto-abonado')) || 0;
  }
  document.getElementById('ped_estado_pago').value = btn.getAttribute('data-estado-pago') || 'Pendiente';

  const chkStock = document.getElementById('ped_confirmar_stock');
  if (chkStock) chkStock.checked = false;
  const chkPrecio = document.getElementById('ped_actualizar_precio');
  if (chkPrecio) chkPrecio.checked = false;

  recalcularModalPedidoSedes();
  modal.classList.add('open');
}

function cerrarModalPedidoProveedor() {
  const modal = document.getElementById('modalPedidoProveedor');
  if (modal) modal.classList.remove('open');
}

// ============================================================================
// 6. CIERRE GLOBAL DE MODALES (TECLA ESCAPE Y CLIC EN EL FONDO)
// ============================================================================
function cerrarTodosLosModales() {
  document.querySelectorAll('.dash-modal-overlay.open').forEach(m => m.classList.remove('open'));
}

document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape') {
    cerrarTodosLosModales();
    toggleDashboardSidebar(false);
  }
});

document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.dash-modal-overlay').forEach(overlay => {
    overlay.addEventListener('click', function (e) {
      if (e.target === this) this.classList.remove('open');
    });
  });

  window.addEventListener('resize', () => {
    if (window.innerWidth > 992) toggleDashboardSidebar(false);
  });
});
