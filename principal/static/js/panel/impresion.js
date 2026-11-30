/* ============================================================================
 * HOJAS IMPRIMIBLES (principal/static/js/panel/impresion.js)
 * Cierre del día y habladores: el botón [data-imprimir] abre el cuadro de
 * impresión (desde ahí también se elige «Guardar como PDF»), y la fecha del
 * cierre se aplica apenas se cambia.
 * ========================================================================== */
(function () {
  'use strict';
  document.querySelectorAll('[data-imprimir]').forEach(b => b.addEventListener('click', () => window.print()));
  const fecha = document.getElementById('cierreFecha');
  if (fecha) fecha.addEventListener('change', () => { if (fecha.value) fecha.form.submit(); });
})();
