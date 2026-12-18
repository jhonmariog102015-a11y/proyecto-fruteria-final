(() => {
  'use strict';
  const cuenta = document.querySelector('.ap-cuenta');
  if (!cuenta) return;
  const perfil = cuenta.querySelector('.ap-perfil');
  const acciones = new Map([
    ['producto', ['inventario', window.abrirModalNuevoProducto]],
    ['venta', ['ventas', window.abrirModalNuevaVenta]],
    ['pedido', ['proveedores', window.abrirModalPedidoProveedor]]
  ]);

  function abrirAccion(clave) {
    const accion = acciones.get(clave);
    if (!accion || typeof accion[1] !== 'function') return;
    window.mostrarSeccion(accion[0]);
    accion[1]();
  }

  function cerrar() {
    cuenta.open = false;
    perfil.focus({preventScroll:true});
  }

  document.addEventListener('click', evento => {
    if (!cuenta.contains(evento.target)) cuenta.open = false;
  });
  document.addEventListener('focusin', evento => {
    if (!cuenta.contains(evento.target)) cuenta.open = false;
  });
  document.addEventListener('keydown', evento => {
    if (evento.key === 'Escape' && cuenta.open) cerrar();
  });
  cuenta.addEventListener('click', evento => {
    const enlace = evento.target.closest('a');
    if (!enlace || evento.ctrlKey || evento.metaKey || evento.shiftKey || evento.altKey) return;
    cerrar();
    if (acciones.has(enlace.dataset.accion)) {
      evento.preventDefault();
      abrirAccion(enlace.dataset.accion);
    }
  });
  cuenta.addEventListener('toggle', () => {
    if (cuenta.open) return;
    cuenta.querySelectorAll('details').forEach(grupo => { grupo.open = false; });
  });

  document.addEventListener('DOMContentLoaded', () => {
    const url = new URL(location.href);
    const clave = url.searchParams.get('abrir');
    if (!acciones.has(clave)) return;
    url.searchParams.delete('abrir');
    history.replaceState(null, '', url);
    abrirAccion(clave);
  });
})();
