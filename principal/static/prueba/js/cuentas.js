/* ACCESO — DISEÑO DE PRUEBA: botón «Ver / Ocultar» de las contraseñas. */
document.addEventListener('click', (e) => {
  const boton = e.target.closest('[data-ver-clave]');
  if (!boton) return;
  const campo = document.getElementById(boton.dataset.verClave);
  if (!campo) return;
  const mostrar = campo.type === 'password';
  campo.type = mostrar ? 'text' : 'password';
  boton.textContent = mostrar ? 'Ocultar' : 'Ver';
  boton.setAttribute('aria-pressed', String(mostrar));
  campo.focus();
});
