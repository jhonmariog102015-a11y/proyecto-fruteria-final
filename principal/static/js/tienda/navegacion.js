// Paneles de ayuda y navegación de la tienda. Los pedidos y favoritos
// mantienen sus propios controles, almacenamiento y sincronización.
document.addEventListener('DOMContentLoaded', () => {
    const panel = document.getElementById('panel');
    const botonMenu = document.querySelector('[data-action="menu"]');

    function abrirPanel(tipo, titulo, contenido) {
        panel.dataset.pagina = tipo;
        panel.querySelector('h2').textContent = titulo;
        panel.querySelector('.contenido').replaceChildren(contenido);
        botonMenu.setAttribute('aria-expanded', String(tipo === 'menu'));
        if (!panel.open) panel.showModal();
        panel.scrollTop = 0;
        panel.querySelector('[data-action="close"]').focus();
    }

    panel.addEventListener('close', () => botonMenu.setAttribute('aria-expanded', 'false'));
    document.addEventListener('tienda:panel', ({detail}) => {
        abrirPanel(detail.tipo, detail.titulo, detail.contenido);
    });
    document.addEventListener('click', event => {
        const accion = event.target.closest('[data-action]')?.dataset.action;
        if (accion === 'help' || accion === 'menu') {
            abrirPanel(accion, accion === 'menu' ? 'Al Paso' : 'Cómo comprar',
                document.getElementById('panel-' + accion).content.cloneNode(true));
        } else if (accion === 'favorites') {
            panel.close();
            document.getElementById('favToggleBtn').click();
        } else if (accion === 'close' || event.target.closest('#panel a') ||
            (event.target === panel && event.clientX < panel.getBoundingClientRect().left)) {
            panel.close();
        }
    });
    function abrirSeccion() {
        if (location.hash === '#como-pedir') document.getElementById('como-pedir').click();
        const historia = document.getElementById('nosotros');
        if (historia && location.hash === '#nosotros') historia.open = true;
    }
    window.addEventListener('hashchange', abrirSeccion);
    abrirSeccion();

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
