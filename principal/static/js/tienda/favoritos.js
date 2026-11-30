/**
 * ==============================================================================
 * FRUTAS FAVORITAS Y MENÚ DE USUARIO (principal/static/js/tienda/favoritos.js)
 * Al Paso Frutería — Favoritos en LocalStorage (precios y disponibilidad se
 * actualizan con el evento 'catalogo:actualizado' de canasta.js) y menú de usuario.
 * ==============================================================================
 */

(function () {
    'use strict';

    const FAV_STORAGE_KEY = 'al_paso_frutas_favoritas';
    const IMAGEN_RESPALDO = '/static/img/productos/default_fruta.jpg';

    function escaparHtml(valor) {
        return String(valor ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    // 1. Cargar favoritos desde LocalStorage
    function getFavorites() {
        try {
            const raw = localStorage.getItem(FAV_STORAGE_KEY);
            return raw ? JSON.parse(raw) : [];
        } catch (e) {
            return [];
        }
    }

    function saveFavorites(favs) {
        try {
            localStorage.setItem(FAV_STORAGE_KEY, JSON.stringify(favs));
        } catch (e) {
            console.error('Error guardando favoritos:', e);
        }
        updateFavoritesUI();
    }

    function isFavorite(id) {
        const strId = String(id);
        const favs = getFavorites();
        return favs.some(item => String(item.id) === strId);
    }

    window.toggleFavorite = function (fruitData) {
        if (!fruitData || !fruitData.id) return;
        const strId = String(fruitData.id);
        let favs = getFavorites();
        const existingIdx = favs.findIndex(item => String(item.id) === strId);

        if (existingIdx >= 0) {
            favs.splice(existingIdx, 1);
            saveFavorites(favs);
            if (window.showToast) {
                window.showToast(`Quitaste "${fruitData.nombre || 'Fruta'}" de tus favoritos`);
            }
        } else {
            favs.push({
                id: strId,
                nombre: fruitData.nombre || 'Fruta Fresca',
                precio: fruitData.precio || '0',
                imagen: fruitData.imagen || '',
                unidad: fruitData.unidad || 'kg',
                origen: fruitData.origen || 'Boyacá'
            });
            saveFavorites(favs);
            if (window.showToast) {
                window.showToast(`❤️ ¡"${fruitData.nombre || 'Fruta'}" guardada en tus favoritas!`, 'Ver Favoritos', () => {
                    if (window.openFavDrawer) window.openFavDrawer();
                });
            }
        }
    };

    // 2. Actualizar UI de Favoritos (Badges y botones en tarjetas)
    function updateFavoritesUI() {
        const favs = getFavorites();
        const favBadge = document.getElementById('favBadge');
        if (favBadge) {
            favBadge.textContent = favs.length;
        }

        // Actualizar estados visuales de los corazones en las tarjetas
        document.querySelectorAll('.btn-card-fav').forEach(btn => {
            const id = btn.dataset.id;
            if (id && isFavorite(id)) {
                btn.classList.add('is-fav');
                btn.setAttribute('aria-label', 'Quitar de favoritos');
                btn.setAttribute('title', 'Quitar de favoritos');
            } else {
                btn.classList.remove('is-fav');
                btn.setAttribute('aria-label', 'Agregar a favoritos');
                btn.setAttribute('title', 'Agregar a favoritos');
            }
        });

        renderFavItems();
    }

    // 3. Renderizar Lista en el Drawer de Favoritos
    function renderFavItems() {
        const list = document.getElementById('favItemsList');
        const emptyState = document.getElementById('favEmptyState');
        if (!list) return;

        const favs = getFavorites();
        list.innerHTML = '';
        if (emptyState) emptyState.classList.toggle('oculto', favs.length > 0);
        if (favs.length === 0) return;

        favs.forEach(fruit => {
            const item = document.createElement('div');
            item.className = 'fav-item-row' + (fruit.agotado ? ' fav-item-agotado' : '');
            const precio = '$' + Math.round(parseFloat(fruit.precio) || 0).toLocaleString('es-CO');
            item.innerHTML = `
                <div class="fav-item-img">
                    <img src="${escaparHtml(fruit.imagen || IMAGEN_RESPALDO)}" alt="${escaparHtml(fruit.nombre)}" onerror="this.onerror=null;this.src='${IMAGEN_RESPALDO}';">
                </div>
                <div class="fav-item-details">
                    <h4>${escaparHtml(fruit.nombre)}</h4>
                    <span class="fav-item-price">${precio} / ${escaparHtml(fruit.unidad || 'kg')}</span>
                    <small class="fav-item-origin">${fruit.agotado ? 'Agotado por ahora' : '📍 ' + escaparHtml(fruit.origen || 'Cosecha Boyacá')}</small>
                </div>
                <div class="fav-item-actions">
                    <button type="button" class="btn-fav-add-cart" data-id="${escaparHtml(fruit.id)}" title="Añadir a mi canasta" ${fruit.agotado ? 'disabled' : ''}>
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M12 5v14M5 12h14"/></svg>
                        <span>Pedir</span>
                    </button>
                    <button type="button" class="btn-fav-remove" data-id="${escaparHtml(fruit.id)}" title="Eliminar de favoritos" aria-label="Eliminar">✕</button>
                </div>
            `;
            list.appendChild(item);
        });
    }

    // 4. Control del Drawer de Favoritos
    window.openFavDrawer = function () {
        const drawer = document.getElementById('favDrawer');
        const overlay = document.getElementById('favOverlay');
        if (drawer) drawer.classList.add('open');
        if (overlay) overlay.classList.add('open');
        document.body.classList.add('sin-scroll');
    };

    window.closeFavDrawer = function () {
        const drawer = document.getElementById('favDrawer');
        const overlay = document.getElementById('favOverlay');
        if (drawer) drawer.classList.remove('open');
        if (overlay) overlay.classList.remove('open');
        document.body.classList.remove('sin-scroll');
    };

    // Precios y disponibilidad en vivo (evento emitido por canasta.js cada 15 s).
    document.addEventListener('catalogo:actualizado', (e) => {
        const porId = e.detail;
        if (!(porId instanceof Map)) return;
        let cambio = false;
        const favs = getFavorites().map(fav => {
            const p = porId.get(String(fav.id));
            const agotado = !p || Boolean(p.agotado);
            const precio = p ? String(p.precio_efectivo) : fav.precio;
            if (fav.agotado !== agotado || String(fav.precio) !== precio) {
                cambio = true;
                return { ...fav, agotado, precio, nombre: p ? p.nombre : fav.nombre };
            }
            return fav;
        });
        if (cambio) saveFavorites(favs);
    });

    // 5. Inicialización de eventos al cargar el DOM
    document.addEventListener('DOMContentLoaded', () => {
        updateFavoritesUI();

        // Botón abrir drawer de favoritos
        const favToggleBtn = document.getElementById('favToggleBtn');
        if (favToggleBtn) {
            favToggleBtn.addEventListener('click', (e) => {
                e.preventDefault();
                window.openFavDrawer();
            });
        }

        // Botón cerrar drawer de favoritos
        const closeFavBtn = document.getElementById('closeFavBtn');
        if (closeFavBtn) {
            closeFavBtn.addEventListener('click', window.closeFavDrawer);
        }

        const favOverlay = document.getElementById('favOverlay');
        if (favOverlay) {
            favOverlay.addEventListener('click', window.closeFavDrawer);
        }

        // Clics globales (Delegación)
        document.addEventListener('click', (e) => {
            // Corazón en tarjeta de frutas
            const btnFav = e.target.closest('.btn-card-fav');
            if (btnFav) {
                e.preventDefault();
                e.stopPropagation();
                const fruitData = {
                    id: btnFav.dataset.id,
                    nombre: btnFav.dataset.nombre,
                    precio: btnFav.dataset.precio,
                    imagen: btnFav.dataset.imagen,
                    unidad: btnFav.dataset.unidad,
                    origen: btnFav.dataset.origen
                };
                window.toggleFavorite(fruitData);
                return;
            }

            // Añadir al pedido desde el drawer de favoritos
            const btnAddFav = e.target.closest('.btn-fav-add-cart');
            if (btnAddFav) {
                e.preventDefault();
                const fav = getFavorites().find(item => String(item.id) === String(btnAddFav.dataset.id));
                if (!fav) return;
                const cardDom = document.querySelector(`.fruit-card[data-id="${CSS.escape(String(fav.id))}"]`);
                if (fav.agotado || (cardDom && cardDom.classList.contains('card-agotada'))) {
                    if (typeof window.showToast === 'function') {
                        window.showToast(`${fav.nombre} está agotado por ahora.`, null, null, 'warning');
                    }
                    return;
                }
                if (window.addToCart) {
                    window.addToCart({
                        id: fav.id,
                        nombre: fav.nombre,
                        precio: parseFloat(fav.precio) || 0,
                        imagen: fav.imagen,
                        unidad: fav.unidad || 'kg'
                    });
                }
                return;
            }

            // Quitar de favoritos desde el drawer
            const btnRemoveFav = e.target.closest('.btn-fav-remove');
            if (btnRemoveFav) {
                e.preventDefault();
                const id = btnRemoveFav.dataset.id;
                let favs = getFavorites().filter(item => String(item.id) !== String(id));
                saveFavorites(favs);
                return;
            }

            // Popover de Usuario (Hombre)
            const userTrigger = e.target.closest('#navUserTrigger');
            const userWrap = document.getElementById('navUserWrap');
            if (userTrigger && userWrap) {
                if (userTrigger.tagName.toLowerCase() === 'button' || window.innerWidth <= 992) {
                    e.preventDefault();
                    e.stopPropagation();
                    userWrap.classList.toggle('active');
                }
            } else if (!e.target.closest('#navUserWrap')) {
                const uWrap = document.getElementById('navUserWrap');
                if (uWrap) uWrap.classList.remove('active');
            }
        });

        // Cerrar con Escape
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                window.closeFavDrawer();
                const userWrap = document.getElementById('navUserWrap');
                if (userWrap) userWrap.classList.remove('active');
            }
        });
    });
})();
