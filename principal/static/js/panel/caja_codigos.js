/* ============================================================================
 * CÓDIGOS DE LA CAJA (principal/static/js/panel/caja_codigos.js)
 * Funciones puras (sin tocar la página) que usa caja.js para entender lo que
 * escribe el cajero o el lector de código de barras:
 *   - código exacto del producto (código del panel o el original del Excel);
 *   - etiqueta de balanza: EAN-13 que empieza por 2 →
 *       dígito 1 = 2, dígitos 2 a 6 = PLU, dígitos 7 a 12 = peso en gramos
 *       (modo 'peso') o precio total en pesos (modo 'precio'), dígito 13 = control.
 * Se prueban con: node --test principal/static/js/panel/tests/caja_codigos.test.js
 * ========================================================================== */
(function (raiz) {
  'use strict';

  const UNIDADES_PESO = { kg: 1000, kilo: 1000, kilos: 1000, kgs: 1000, lb: 453.59237, libra: 453.59237, libras: 453.59237, g: 1, gr: 1, gramos: 1 };

  function normalizarCodigo(valor) {
    return String(valor == null ? '' : valor).trim().toUpperCase();
  }

  function sinCerosIzquierda(valor) {
    const limpio = String(valor).replace(/^0+/, '');
    return limpio || '0';
  }

  /** Dígito de control EAN-13 de los 12 primeros dígitos. */
  function digitoControlEan13(doce) {
    const d = String(doce);
    if (!/^\d{12}$/.test(d)) return -1;
    let suma = 0;
    for (let i = 0; i < 12; i++) suma += Number(d[i]) * (i % 2 === 0 ? 1 : 3);
    return (10 - (suma % 10)) % 10;
  }

  function esEan13Valido(codigo) {
    const c = String(codigo);
    return /^\d{13}$/.test(c) && digitoControlEan13(c.slice(0, 12)) === Number(c[12]);
  }

  /** ¿Es una etiqueta de balanza? (13 dígitos que empiezan por 2). */
  function pareceEtiquetaBalanza(codigo) {
    return /^2\d{12}$/.test(String(codigo).trim());
  }

  /**
   * Lee una etiqueta de balanza. Devuelve null si no lo es, o
   * { valida, plu, valor } donde valor son gramos (modo 'peso') o pesos (modo 'precio').
   */
  function leerEtiquetaBalanza(codigo) {
    const c = String(codigo).trim();
    if (!pareceEtiquetaBalanza(c)) return null;
    return { valida: esEan13Valido(c), plu: c.slice(1, 6), valor: Number(c.slice(6, 12)) };
  }

  function esPesable(unidad) {
    return Object.prototype.hasOwnProperty.call(UNIDADES_PESO, String(unidad || '').trim().toLowerCase());
  }

  /** Cantidad en la unidad del producto a partir de gramos (kg → /1000, lb → /453,59). */
  function cantidadDesdeGramos(gramos, unidad) {
    const divisor = UNIDADES_PESO[String(unidad || '').trim().toLowerCase()] || 1000;
    return Math.round((gramos / divisor) * 1000) / 1000;
  }

  function codigosDe(p) {
    return [normalizarCodigo(p.codigo), normalizarCodigo(p.codigo_original)].filter(Boolean);
  }

  /** Producto cuyo código es exactamente el texto (sin distinguir mayúsculas). */
  function productoPorCodigo(productos, texto) {
    const t = normalizarCodigo(texto);
    if (!t) return null;
    return (productos || []).find(p => codigosDe(p).includes(t)) || null;
  }

  /** Producto con ese PLU: igual al código tal cual o sin ceros a la izquierda. */
  function productoPorPlu(productos, plu) {
    const tal = normalizarCodigo(plu);
    const corto = sinCerosIzquierda(tal);
    const lista = productos || [];
    return lista.find(p => codigosDe(p).includes(tal))
      || lista.find(p => codigosDe(p).some(c => /^\d+$/.test(c) && sinCerosIzquierda(c) === corto))
      || null;
  }

  /**
   * Interpreta lo que llegó al buscador al pulsar Enter.
   *   { tipo: 'producto', producto, cantidad: 1, pesable }
   *   { tipo: 'balanza', producto, cantidad }
   *   { tipo: 'error', mensaje }
   *   { tipo: 'ninguno' }   (no es un código conocido: seguir con la búsqueda por nombre)
   */
  function resolverCodigo(productos, texto, modo) {
    const t = String(texto == null ? '' : texto).trim();
    if (!t) return { tipo: 'ninguno' };

    const exacto = productoPorCodigo(productos, t);
    if (exacto) return { tipo: 'producto', producto: exacto, cantidad: 1, pesable: esPesable(exacto.unidad_medida) };

    const etiqueta = leerEtiquetaBalanza(t);
    if (etiqueta) {
      if (!etiqueta.valida) {
        return { tipo: 'error', mensaje: `El código ${t} no se leyó bien (el dígito de control no coincide). Vuelva a pasarlo.` };
      }
      const producto = productoPorPlu(productos, etiqueta.plu);
      if (!producto) return { tipo: 'error', mensaje: `No hay ningún producto con el código ${etiqueta.plu} (etiqueta de balanza ${t}).` };
      let cantidad;
      if (modo === 'precio') {
        const precio = Number(producto.precio_efectivo) || 0;
        if (precio <= 0) return { tipo: 'error', mensaje: `${producto.nombre} no tiene precio de venta.` };
        cantidad = Math.round((etiqueta.valor / precio) * 1000) / 1000;
      } else {
        cantidad = cantidadDesdeGramos(etiqueta.valor, producto.unidad_medida);
      }
      if (!(cantidad > 0)) return { tipo: 'error', mensaje: `La etiqueta ${t} no trae ${modo === 'precio' ? 'precio' : 'peso'}.` };
      return { tipo: 'balanza', producto, cantidad };
    }
    return { tipo: 'ninguno' };
  }

  /** Texto que parece venir de un lector (solo dígitos, 6 o más): no se adivina por nombre. */
  function pareceCodigoDeBarras(texto) {
    return /^\d{6,}$/.test(String(texto || '').trim());
  }

  const api = {
    normalizarCodigo,
    sinCerosIzquierda,
    digitoControlEan13,
    esEan13Valido,
    pareceEtiquetaBalanza,
    leerEtiquetaBalanza,
    esPesable,
    cantidadDesdeGramos,
    productoPorCodigo,
    productoPorPlu,
    resolverCodigo,
    pareceCodigoDeBarras,
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else raiz.CajaCodigos = api;
})(typeof window !== 'undefined' ? window : globalThis);
