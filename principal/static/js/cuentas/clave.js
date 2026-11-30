/**
 * ==============================================================================
 * MOSTRAR / OCULTAR CONTRASEÑA (principal/static/js/cuentas/clave.js)
 * Usado por el login y la página de nueva contraseña: togglePass('idInput', 'idIcono').
 * ==============================================================================
 */
function togglePass(inputId, iconId) {
    const input = document.getElementById(inputId);
    const icon = document.getElementById(iconId);
    if (!input || !icon) return;
    const mostrar = input.type === 'password';
    input.type = mostrar ? 'text' : 'password';
    icon.classList.toggle('bi-eye', !mostrar);
    icon.classList.toggle('bi-eye-slash', mostrar);
}
