/**
 * ==============================================================================
 * CATÁLOGO DE FRUTAS (principal/static/js/tienda/catalogo.js)
 * Al Paso Frutería — Filtros por chips, búsqueda en vivo (sin importar tildes),
 * lectura de parámetros URL (?categoria=..., ?filtro=ofertas, ?q=...) y contador.
 * ==============================================================================
 */

document.addEventListener('DOMContentLoaded', () => {
    const chips = document.querySelectorAll('.filter-chip');
    const cards = document.querySelectorAll('.fruit-card');
    const searchInput = document.getElementById('fruitSearch');
    const counterElem = document.getElementById('contadorReferencias');
    const clearSearchBtn = document.getElementById('clearSearch');
    const noResults = document.getElementById('noResultsMsg');

    let activeFilter = 'all';
    let searchQuery = '';

    // "Limón" y "limon" deben encontrar lo mismo.
    function normalizar(texto) {
        return String(texto || '')
            .normalize('NFD')
            .replace(/[̀-ͯ]/g, '')
            .toLowerCase()
            .trim();
    }

    // Texto de búsqueda de cada tarjeta: nombre, origen y categoría (se calcula una vez).
    cards.forEach(card => {
        const titulo = card.querySelector('h3')?.textContent || '';
        const origen = card.querySelector('.fruit-origin')?.textContent || '';
        card.dataset.busqueda = normalizar(`${titulo} ${origen} ${card.dataset.nombreCategoria || ''}`);
    });

    function activarChip(chip) {
        chips.forEach(c => c.classList.remove('active'));
        if (chip) chip.classList.add('active');
    }

    function buscarChip(filtro) {
        return Array.from(chips).find(c => c.dataset.filter === filtro) || null;
    }

    function applyFilters() {
        let visibleCount = 0;

        cards.forEach(card => {
            const categorias = (card.dataset.categoria || '').split(/\s+/);
            const coincideCategoria = activeFilter === 'all' || categorias.includes(activeFilter);
            const coincideBusqueda = searchQuery === '' || card.dataset.busqueda.includes(searchQuery);
            const visible = coincideCategoria && coincideBusqueda;
            card.classList.toggle('hidden-card', !visible);
            if (visible) visibleCount++;
        });

        if (counterElem) {
            counterElem.textContent = `MOSTRANDO ${visibleCount} DE ${cards.length} REFERENCIAS`;
        }
        if (noResults) {
            noResults.classList.toggle('visible', visibleCount === 0);
        }
    }

    function mostrarBotonLimpiar() {
        if (clearSearchBtn) clearSearchBtn.classList.toggle('visible', searchQuery.length > 0);
    }

    chips.forEach(chip => {
        chip.addEventListener('click', () => {
            activarChip(chip);
            activeFilter = chip.dataset.filter || 'all';
            applyFilters();
        });
    });

    if (searchInput) {
        searchInput.addEventListener('input', (e) => {
            searchQuery = normalizar(e.target.value);
            mostrarBotonLimpiar();
            applyFilters();
        });
    }

    if (clearSearchBtn) {
        clearSearchBtn.addEventListener('click', () => {
            searchInput.value = '';
            searchQuery = '';
            mostrarBotonLimpiar();
            searchInput.focus();
            applyFilters();
        });
    }

    // Parámetros de la URL (menú, tarjetas de la portada y buscador de la portada)
    const urlParams = new URLSearchParams(window.location.search);
    const urlCat = urlParams.get('categoria');
    const urlFiltro = urlParams.get('filtro');
    const urlQ = urlParams.get('q');

    if (urlFiltro === 'ofertas' && buscarChip('ofertas')) {
        activeFilter = 'ofertas';
        activarChip(buscarChip('ofertas'));
    } else if (urlCat) {
        // Alias de enlaces antiguos del menú
        const aliasesCat = {
            'frutas': 'all',
            'frutas-y-verduras': 'all',
            'granos': 'granos-y-abarrotes',
        };
        const cat = normalizar(urlCat);
        const filtro = aliasesCat[cat] || cat;
        const chip = buscarChip(filtro);
        activeFilter = chip ? filtro : 'all';
        activarChip(chip || buscarChip('all'));
    }

    if (urlQ && searchInput) {
        searchInput.value = urlQ;
        searchQuery = normalizar(urlQ);
        mostrarBotonLimpiar();
    }

    applyFilters();
});
