/* ============================================================================
 * TICKET DE VENTA (principal/static/js/panel/recibo.js)
 * - Ajusta la hoja (@page) al ancho del papel (58 u 80 mm) y al alto del
 *   contenido: CSS no acepta «alto automático» en @page, así que se mide aquí.
 * - Botón «Imprimir» y, con ?imprimir=1 (opción «Imprimir al cobrar» de la
 *   caja), abre el cuadro de impresión apenas carga la página.
 * ========================================================================== */
(function () {
  'use strict';
  const MM_POR_PX = 25.4 / 96;

  function ajustarHoja() {
    const ticket = document.querySelector('.ticket');
    if (!ticket) return;
    const ancho = document.body.classList.contains('ticket-58') ? 58 : 80;
    const alto = Math.ceil(ticket.getBoundingClientRect().height * MM_POR_PX) + 4;
    let estilo = document.getElementById('ticketHoja');
    if (!estilo) {
      estilo = document.createElement('style');
      estilo.id = 'ticketHoja';
      document.head.appendChild(estilo);
    }
    estilo.textContent = `@page { size: ${ancho}mm ${Math.max(alto, 40)}mm; margin: 0; }`;
  }

  function imprimir() {
    ajustarHoja();
    window.print();
  }

  window.addEventListener('beforeprint', ajustarHoja);
  document.getElementById('btnImprimirRecibo')?.addEventListener('click', imprimir);
  window.addEventListener('load', () => {
    ajustarHoja();
    if (document.body.dataset.imprimir === '1') setTimeout(imprimir, 250);
  });
})();
