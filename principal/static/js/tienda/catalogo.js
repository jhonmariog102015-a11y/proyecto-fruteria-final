// El servidor entrega las fichas con los precios y las unidades reales.
// La canasta es la única fuente de cantidades, tanto en lista como en cuadrícula.
(() => {
    const grid = document.getElementById('fruitsGrid');
    const cards = Array.from(grid.children);
    const chips = [...document.querySelectorAll('.filter-chip')];
    const categoryPicker = document.getElementById('categoriaMovil');
    const search = document.getElementById('fruitSearch');
    const clear = document.getElementById('clearSearch');
    const options = document.getElementById('sugerencias');
    const sort = document.querySelector('.orden select');
    const dialog = document.getElementById('panel');
    const normalizar = texto => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
    const groups = {
        frutas: /^(frutas|citricos|tropicales|berries|exoticas|importadas)$/,
        hortalizas: /^hortalizas/,
        tuberculos: /^tuberculos/,
    };
    // La importación del inventario también agrupa frutas y verduras en «Perecederos y Fruver».
    // Los accesos de portada reconocen esos artículos sin cambiar su categoría en la base de datos.
    const families = {
        frutas: /^(agraz|arandano|aguacate|agua haz|banano|borojo|ciruela|coco|durazno|feijoa|fresa|granadilla|guanabana|guayaba|kiwi|limon|lulo|mandarina|mang|mango|manz|manzana|maracuya|melon|mora|nar|nara|naranja|papaya|patilla|pera|pina|pitaya|platano|uchuva|uva)s?\b/,
        hortalizas: /^(ahuyama|ahuya|aji|ajo|apio|aromatica|arveja|berenjena|brocoli|calabacin|calabaza|cebolla|champinon|cilantro|coliflor|espinaca|guatila|haba|habichuela|jengibre|laurel|lechuga|mazorca|pepino|pimenton|raices|remolacha|repollo|tomat|tomate|zanahoria|zuquini)s?\b/,
        tuberculos: /^(papa|p criolla|yuca|arracacha|name|batata|cubio|ibia|ulluco|ruba)s?\b/,
    };
    let active = 'all';
    let selected = -1;
    let quantities = new Map();
    let total = 0;

    for (const card of cards) {
        const d = card.dataset;
        d.busqueda = normalizar([d.nombre, d.nombreCategoria, card.querySelector('.fruit-origin').textContent].join(' '));
    }

    function matches(card) {
        const d = card.dataset;
        const category = d.categoria.split(' ')[0];
        if (active === 'ofertas') return d.oferta === '1';
        if (active === 'all' || category === active) return true;
        if (!active.startsWith('grupo-')) return false;
        const group = active.slice(6);
        return groups[group].test(category) || families[group].test(normalizar(d.nombre));
    }

    function filter() {
        const query = normalizar(search.value);
        for (const chip of chips) {
            const chosen = chip.dataset.filter === active;
            chip.classList.toggle('active', chosen);
            chip.setAttribute('aria-pressed', String(chosen));
        }
        if (categoryPicker) {
            categoryPicker.value = active;
            if (categoryPicker.selectedIndex < 0) categoryPicker.value = 'all';
        }
        const result = [];
        for (const card of cards) {
            if (!card.isConnected) continue;
            card.hidden = !matches(card) || !card.dataset.busqueda.includes(query);
            if (!card.hidden) result.push(card);
        }
        clear.hidden = !search.value;
        document.querySelector('.registro button').hidden = !query && active === 'all';
        const label = active.startsWith('grupo-') ? active.slice(6).replace('tuberculos', 'tubérculos') : '';
        const count = result.length === 1 ? '1 producto' : result.length + ' productos';
        document.getElementById('contadorReferencias').textContent = label ? label[0].toUpperCase() + label.slice(1) + ' · ' + count : count;
        document.getElementById('noResultsMsg').hidden = result.length !== 0;
        return result;
    }

    function order() {
        const sorted = cards.filter(card => card.isConnected);
        if (sort.value === 'az') sorted.sort((a, b) => a.dataset.nombre.localeCompare(b.dataset.nombre, 'es'));
        if (['low', 'high'].includes(sort.value)) {
            sorted.sort((a, b) => (a.dataset.precio - b.dataset.precio) * (sort.value === 'low' ? 1 : -1));
        }
        grid.append(...sorted);
    }

    function closeResults() {
        options.hidden = true;
        selected = -1;
        search.removeAttribute('aria-activedescendant');
        search.setAttribute('aria-expanded', 'false');
    }

    function element(tag, text, cls = '') {
        const node = document.createElement(tag);
        node.className = cls;
        node.textContent = text;
        return node;
    }

    function suggest() {
        closeResults();
        const result = filter();
        if (!search.value.trim() || !result.length) return;
        options.replaceChildren();
        for (const card of result.slice(0, 6)) {
            const row = element('div', '');
            row.id = 'op-' + card.dataset.id;
            row.setAttribute('role', 'option');
            row.setAttribute('aria-selected', 'false');
            row.append(element('b', card.dataset.nombre), element('span', card.classList.contains('card-agotada')
                ? 'Agotado' : card.querySelector('.price-val').textContent, 'valor'));
            row.addEventListener('mousedown', event => event.preventDefault());
            row.addEventListener('click', () => {
                closeResults();
                search.value = card.dataset.nombre;
                filter();
                card.querySelector('h3 button').focus({preventScroll: true});
                card.scrollIntoView({block: 'center'});
            });
            options.append(row);
        }
        options.hidden = false;
        search.setAttribute('aria-expanded', 'true');
    }

    search.addEventListener('input', suggest);
    search.addEventListener('focus', suggest);
    search.addEventListener('blur', closeResults);
    search.form.addEventListener('submit', event => {
        event.preventDefault();
        if (selected >= 0) options.children[selected].click();
        else { closeResults(); filter(); }
    });
    search.addEventListener('keydown', event => {
        if (event.key === 'Escape') { event.preventDefault(); closeResults(); return; }
        if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
        event.preventDefault();
        if (options.hidden) suggest();
        if (options.hidden) return;
        const n = options.childElementCount;
        selected = event.key === 'ArrowDown' ? (selected + 1) % n : (selected <= 0 ? n - 1 : selected - 1);
        Array.from(options.children).forEach((row, i) => row.setAttribute('aria-selected', String(i === selected)));
        search.setAttribute('aria-activedescendant', options.children[selected].id);
        options.children[selected].scrollIntoView({block: 'nearest'});
    });
    clear.addEventListener('click', () => { search.value = ''; search.focus(); filter(); });
    sort.addEventListener('change', order);
    categoryPicker?.addEventListener('change', () => {
        active = categoryPicker.value;
        filter();
    });
    chips.forEach(chip => chip.addEventListener('click', () => { active = chip.dataset.filter; filter(); }));

    function updateQuantity(control) {
        const qty = quantities.get(control.dataset.product) || 0;
        control.querySelector('span').textContent = String(qty);
        control.querySelector('button').disabled = !qty;
        const card = document.getElementById('producto-' + control.dataset.product);
        const plus = control.lastElementChild;
        plus.disabled = !card || card.classList.contains('card-agotada') || qty >= Number(card.dataset.stock);
        control.classList.toggle('vacio', !qty);
    }

    function quantity(card) {
        const control = element('div', '', 'qty');
        control.dataset.product = card.dataset.id;
        const minus = element('button', '−');
        const plus = element('button', '+');
        minus.setAttribute('aria-label', 'Quitar ' + card.dataset.nombre);
        plus.setAttribute('aria-label', 'Agregar ' + card.dataset.nombre);
        minus.addEventListener('click', () => window.changeCartQty(card.dataset.id, -1));
        plus.addEventListener('click', () => {
            if (quantities.has(card.dataset.id)) window.changeCartQty(card.dataset.id, 1);
            else card.querySelector('.add-btn').click();
        });
        control.append(minus, element('span', ''), plus);
        updateQuantity(control);
        return control;
    }

    function productRow(card, detail) {
        const row = element('div', '', detail ? 'detalle-producto' : 'veloz');
        const picture = card.querySelector('img').cloneNode();
        picture.alt = '';
        picture.className = 'mini';
        const info = element('div', '');
        const data = card.dataset;
        if (detail) info.append(element('p', [data.nombreCategoria, card.querySelector('.fruit-origin').textContent].filter(Boolean).join(' · ')));
        else info.append(element('h3', data.nombre));
        info.append(card.querySelector('.precio').cloneNode(true));
        row.append(picture, info, card.classList.contains('card-agotada') ? element('span', 'Agotado') : quantity(card));
        return row;
    }

    function updateTotal() {
        const button = dialog.querySelector('.pie-rapido button');
        if (!button) return;
        button.disabled = total <= 0;
        button.textContent = 'Ver mi canasta · $' + total.toLocaleString('es-CO');
    }

    function showProducts(card) {
        const contenido = document.createDocumentFragment();
        const list = card ? [card] : Array.from(grid.children).filter(item => !item.hidden);
        if (!list.length) contenido.append(element('p', 'Sin productos para este filtro.'));
        for (const item of list) contenido.append(productRow(item, Boolean(card)));
        const footer = element('div', '', 'pie-rapido');
        const button = element('button', '', 'boton');
        button.addEventListener('click', () => { dialog.close(); window.openCartDrawer(); });
        footer.append(button);
        contenido.append(footer);
        document.dispatchEvent(new CustomEvent('tienda:panel', {detail: {
            tipo: card ? 'detail' : 'express', titulo: card ? card.dataset.nombre : 'Compra rápida', contenido,
        }}));
        updateTotal();
    }

    document.addEventListener('canasta:actualizada', event => {
        quantities = event.detail.cantidades;
        total = event.detail.total;
        for (const card of cards) {
            const current = card.querySelector('.qty');
            const button = card.querySelector('.add-btn');
            const has = quantities.has(card.dataset.id);
            button.hidden = has;
            if (!has) current?.remove();
            else if (current) updateQuantity(current);
            else button.after(quantity(card));
        }
        dialog.querySelectorAll('.qty').forEach(updateQuantity);
        updateTotal();
    });
    document.addEventListener('catalogo:actualizado', () => {
        filter();
        dialog.querySelectorAll('.qty').forEach(updateQuantity);
    });
    document.addEventListener('click', event => {
        const button = event.target.closest('[data-action]');
        if (!button) return;
        switch (button.dataset.action) {
            case 'view': {
                const list = grid.classList.toggle('lista');
                button.setAttribute('aria-label', list ? 'Ver en cuadrícula' : 'Ver en lista');
                button.querySelector('use').setAttribute('href', list ? '#layout-grid' : '#list');
                break;
            }
            case 'reset':
                active = 'all';
                search.value = '';
                filter();
                break;
            case 'quick': showProducts(null); break;
            case 'detail': showProducts(button.closest('.producto')); break;
        }
    });

    const url = new URLSearchParams(location.search);
    const category = normalizar(url.get('categoria') || '');
    if (url.get('filtro') === 'ofertas') active = 'ofertas';
    else if (Object.hasOwn(groups, url.get('grupo'))) active = 'grupo-' + url.get('grupo');
    else if (category === 'granos') active = 'granos-y-abarrotes';
    else if (chips.some(chip => chip.dataset.filter === category)) active = category;
    search.value = url.get('q') || '';
    filter();
    if (url.has('buscar')) search.focus();
})();
