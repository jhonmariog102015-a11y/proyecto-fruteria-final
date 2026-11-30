/* Pruebas de caja_codigos.js (lector de código de barras y etiquetas de balanza).
 * Ejecutar con:  node --test principal/static/js/panel/tests/caja_codigos.test.js
 */
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../caja_codigos.js');

const productos = [
  { id: 1, nombre: 'Banano', codigo: 'A16', codigo_original: 'a16', unidad_medida: 'kg', precio_efectivo: 2500 },
  { id: 2, nombre: 'Tomate', codigo: '123', codigo_original: '123', unidad_medida: 'kg', precio_efectivo: 4000 },
  { id: 3, nombre: 'Arroz 500 g', codigo: '7701234567890', codigo_original: '7701234567890', unidad_medida: 'und', precio_efectivo: 3200 },
  { id: 4, nombre: 'Queso', codigo: '00456', codigo_original: '00456', unidad_medida: 'lb', precio_efectivo: 9000 },
];

function ean(doce) { return doce + C.digitoControlEan13(doce); }

test('dígito de control EAN-13', () => {
  assert.equal(C.digitoControlEan13('400638133393'), 1);   // 4006381333931
  assert.ok(C.esEan13Valido('4006381333931'));
  assert.ok(!C.esEan13Valido('4006381333932'));
  assert.equal(C.digitoControlEan13('12'), -1);
});

test('código exacto sin distinguir mayúsculas', () => {
  const r = C.resolverCodigo(productos, ' a16 ', 'peso');
  assert.equal(r.tipo, 'producto');
  assert.equal(r.producto.id, 1);
  assert.equal(r.cantidad, 1);
  assert.equal(r.pesable, true);
  const arroz = C.resolverCodigo(productos, '7701234567890', 'peso');
  assert.equal(arroz.producto.id, 3);
  assert.equal(arroz.pesable, false);
});

test('etiqueta de balanza con peso en gramos', () => {
  const codigo = ean('200123' + '001250');   // PLU 00123, 1250 g
  const r = C.resolverCodigo(productos, codigo, 'peso');
  assert.equal(r.tipo, 'balanza');
  assert.equal(r.producto.id, 2);
  assert.equal(r.cantidad, 1.25);
});

test('etiqueta de balanza para producto en libras', () => {
  const r = C.resolverCodigo(productos, ean('200456' + '000454'), 'peso');
  assert.equal(r.producto.id, 4);
  assert.equal(r.cantidad, 1.001);
});

test('etiqueta de balanza con precio total', () => {
  const r = C.resolverCodigo(productos, ean('200123' + '005000'), 'precio');   // $5.000 / $4.000 por kg
  assert.equal(r.tipo, 'balanza');
  assert.equal(r.cantidad, 1.25);
});

test('dígito de control inválido no agrega nada', () => {
  const bueno = ean('200123001250');
  const malo = bueno.slice(0, 12) + ((Number(bueno[12]) + 1) % 10);
  const r = C.resolverCodigo(productos, malo, 'peso');
  assert.equal(r.tipo, 'error');
  assert.match(r.mensaje, /dígito de control/);
});

test('PLU que no existe', () => {
  const r = C.resolverCodigo(productos, ean('299999000500'), 'peso');
  assert.equal(r.tipo, 'error');
  assert.match(r.mensaje, /No hay ningún producto con el código 99999/);
});

test('texto que no es código sigue con la búsqueda por nombre', () => {
  assert.equal(C.resolverCodigo(productos, 'bana', 'peso').tipo, 'ninguno');
  assert.equal(C.resolverCodigo(productos, '', 'peso').tipo, 'ninguno');
  assert.ok(C.pareceCodigoDeBarras('7709999999999'));
  assert.ok(!C.pareceCodigoDeBarras('A16'));
});

test('PLU sin ceros a la izquierda', () => {
  assert.equal(C.productoPorPlu(productos, '00123').id, 2);
  assert.equal(C.productoPorPlu(productos, '00456').id, 4);
  assert.equal(C.productoPorPlu(productos, '00016'), null);
});
