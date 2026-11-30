/**
 * ==============================================================================
 * NAVEGACIÓN DE LA TIENDA (principal/static/js/tienda/navegacion.js)
 * Menú hamburguesa en celulares, mensajes del servidor como notificaciones y
 * apertura de la canasta con el teclado desde la barra inferior del celular.
 * Se carga después de canasta.js (usa window.showToast y window.openCartDrawer).
 * ==============================================================================
 */

document.addEventListener('DOMContentLoaded', () => {
    // 1. Menú hamburguesa
    const hamburgerBtn = document.getElementById('hamburgerBtn');
    const mainNavLinks = document.getElementById('mainNavLinks');

    if (hamburgerBtn && mainNavLinks) {
        const cerrarMenu = () => {
            hamburgerBtn.classList.remove('open');
            mainNavLinks.classList.remove('active-menu');
            hamburgerBtn.setAttribute('aria-expanded', 'false');
        };

        hamburgerBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            const abierto = hamburgerBtn.classList.toggle('open');
            mainNavLinks.classList.toggle('active-menu', abierto);
            hamburgerBtn.setAttribute('aria-expanded', String(abierto));
        });

        mainNavLinks.querySelectorAll('a').forEach((link) => link.addEventListener('click', cerrarMenu));

        document.addEventListener('click', (e) => {
            if (!mainNavLinks.contains(e.target) && !hamburgerBtn.contains(e.target)) cerrarMenu();
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') cerrarMenu();
        });
        window.addEventListener('resize', () => {
            if (window.innerWidth > 900) cerrarMenu();
        });
    }

    // 2. Mensajes de Django (bienvenida, acceso restringido, etc.)
    document.querySelectorAll('#mensajesServidor li').forEach((li) => {
        if (typeof window.showToast === 'function') {
            window.showToast(li.textContent.trim(), null, null, li.dataset.nivel);
        }
    });

    // 3. Barra inferior de la canasta en celulares: también se abre con el teclado
    const barraCanasta = document.getElementById('mobileCartBar');
    barraCanasta?.addEventListener('keydown', (e) => {
        if ((e.key === 'Enter' || e.key === ' ') && typeof window.openCartDrawer === 'function') {
            e.preventDefault();
            window.openCartDrawer();
        }
    });
});
