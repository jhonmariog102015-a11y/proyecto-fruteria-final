/**
 * CATÁLOGO — DISEÑO DE PRUEBA (principal/static/prueba/js/tienda/catalogo.js)
 * Copia adaptada de js/tienda/catalogo.js: filtros por categoría, búsqueda sin tildes,
 * parámetros de la URL (?categoria=, ?filtro=ofertas, ?q=) y, como novedad,
 * «Solo disponibles» y ordenar por nombre o precio.
 */
document.addEventListener('DOMContentLoaded', () => {
  const chips = Array.from(document.querySelectorAll('.filter-chip'));
  const grilla = document.getElementById('fruitsGrid');
  const cards = Array.from(document.querySelectorAll('.fruit-card'));
  const buscador = document.getElementById('fruitSearch');
  const contador = document.getElementById('contadorReferencias');
  const limpiar = document.getElementById('clearSearch');
  const sinResultados = document.getElementById('noResultsMsg');
  const soloDisponibles = document.getElementById('ptSoloDisponibles');
  const orden = document.getElementById('ptOrden');

  let filtro = 'all';
  let consulta = '';

  const normalizar = (t) => String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();

  cards.forEach(card => {
    const titulo = card.querySelector('h3')?.textContent || '';
    const origen = card.querySelector('.fruit-origin')?.textContent || '';
    card.dataset.busqueda = normalizar(`${titulo} ${origen} ${card.dataset.nombreCategoria || ''}`);
  });

  const buscarChip = (valor) => chips.find(c => c.dataset.filter === valor) || null;
  function activarChip(chip) {
    chips.forEach(c => { c.classList.toggle('active', c === chip); c.setAttribute('aria-pressed', String(c === chip)); });
  }

  function aplicar() {
    let visibles = 0;
    cards.forEach(card => {
      const categorias = (card.dataset.categoria || '').split(/\s+/);
      const ok = (filtro === 'all' || categorias.includes(filtro))
        && (!consulta || card.dataset.busqueda.includes(consulta))
        && (!soloDisponibles?.checked || !card.classList.contains('card-agotada'));
      card.classList.toggle('hidden-card', !ok);
      if (ok) visibles++;
    });
    if (contador) contador.textContent = `MOSTRANDO ${visibles} DE ${cards.length} REFERENCIAS`;
    sinResultados?.classList.toggle('visible', visibles === 0);
  }

  function ordenar() {
    const criterio = orden?.value || '';
    const valor = {
      '': (c) => Number(c.dataset.orden) || 0,
      'nombre': (c) => normalizar(c.dataset.nombre),
      'precio-asc': (c) => Number(c.dataset.precio) || 0,
      'precio-desc': (c) => -(Number(c.dataset.precio) || 0),
    }[criterio];
    if (!valor || !grilla) return;
    const ordenadas = [...cards].sort((a, b) => {
      const va = valor(a); const vb = valor(b);
      return typeof va === 'string' ? va.localeCompare(vb, 'es') : va - vb;
    });
    ordenadas.forEach(c => grilla.insertBefore(c, sinResultados));
  }

  chips.forEach(chip => chip.addEventListener('click', () => {
    activarChip(chip);
    filtro = chip.dataset.filter || 'all';
    aplicar();
  }));
  buscador?.addEventListener('input', () => {
    consulta = normalizar(buscador.value);
    limpiar?.classList.toggle('visible', consulta.length > 0);
    aplicar();
  });
  limpiar?.addEventListener('click', () => {
    buscador.value = '';
    consulta = '';
    limpiar.classList.remove('visible');
    buscador.focus();
    aplicar();
  });
  soloDisponibles?.addEventListener('change', aplicar);
  orden?.addEventListener('change', () => { ordenar(); aplicar(); });
  // Los precios cambian en vivo: si se ordena por precio, se reordena con cada actualización.
  document.addEventListener('catalogo:actualizado', () => {
    if (orden && orden.value.startsWith('precio')) ordenar();
    if (soloDisponibles?.checked) aplicar();
  });

  const params = new URLSearchParams(window.location.search);
  const urlCat = params.get('categoria');
  const urlQ = params.get('q');
  if (params.get('filtro') === 'ofertas' && buscarChip('ofertas')) {
    filtro = 'ofertas';
    activarChip(buscarChip('ofertas'));
  } else if (urlCat) {
    const alias = { 'frutas': 'all', 'frutas-y-verduras': 'all', 'granos': 'granos-y-abarrotes' };
    const valor = alias[normalizar(urlCat)] || normalizar(urlCat);
    const chip = buscarChip(valor);
    filtro = chip ? valor : 'all';
    activarChip(chip || buscarChip('all'));
  }
  if (urlQ && buscador) {
    buscador.value = urlQ;
    consulta = normalizar(urlQ);
    limpiar?.classList.add('visible');
  }
  aplicar();
});
