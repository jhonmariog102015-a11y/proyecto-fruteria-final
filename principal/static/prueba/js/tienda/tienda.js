/**
 * TIENDA — DISEÑO DE PRUEBA (principal/static/prueba/js/tienda/tienda.js)
 * Indicador «Abierto / Cerrado» de la cabecera según el horario publicado:
 *   lunes a sábado 6:30 a. m. – 6:00 p. m.; domingos y festivos 7:00 a. m. – 1:00 p. m.
 * (Los festivos no se detectan: se usa el horario del día de la semana.)
 */
(function () {
  'use strict';

  const HORARIO = {
    0: [7 * 60, 13 * 60],          // domingo
    1: [6 * 60 + 30, 18 * 60], 2: [6 * 60 + 30, 18 * 60], 3: [6 * 60 + 30, 18 * 60],
    4: [6 * 60 + 30, 18 * 60], 5: [6 * 60 + 30, 18 * 60], 6: [6 * 60 + 30, 18 * 60],
  };

  function hora(minutos) {
    const h = Math.floor(minutos / 60);
    const m = minutos % 60;
    const sufijo = h < 12 ? 'a. m.' : 'p. m.';
    const h12 = h % 12 === 0 ? 12 : h % 12;
    return `${h12}:${String(m).padStart(2, '0')} ${sufijo}`;
  }

  function horaColombia() {
    // La tienda está en Colombia: se calcula con esa hora aunque el visitante esté en otro país.
    const partes = new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/Bogota', weekday: 'short', hour: 'numeric', minute: 'numeric', hourCycle: 'h23',
    }).formatToParts(new Date());
    const valor = (tipo) => partes.find(p => p.type === tipo)?.value;
    const dia = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(valor('weekday'));
    return { dia, minutos: Number(valor('hour')) * 60 + Number(valor('minute')) };
  }

  function actualizarHorario() {
    const el = document.getElementById('ptHorario');
    if (!el) return;
    let ahora;
    try { ahora = horaColombia(); } catch (e) { return; }
    const [abre, cierra] = HORARIO[ahora.dia];
    let texto;
    let estado;
    if (ahora.minutos >= abre && ahora.minutos < cierra) {
      estado = cierra - ahora.minutos <= 45 ? 'por-cerrar' : 'abierto';
      texto = `Abierto · cierra a las ${hora(cierra)}`;
    } else if (ahora.minutos < abre) {
      estado = 'cerrado';
      texto = `Cerrado · abre hoy a las ${hora(abre)}`;
    } else {
      const manana = (ahora.dia + 1) % 7;
      estado = 'cerrado';
      texto = `Cerrado · abre mañana a las ${hora(HORARIO[manana][0])}`;
    }
    el.dataset.estado = estado;
    const span = el.querySelector('.pt-horario-texto');
    if (span) span.textContent = texto;
  }

  document.addEventListener('DOMContentLoaded', () => {
    actualizarHorario();
    setInterval(actualizarHorario, 60000);
  });
})();
