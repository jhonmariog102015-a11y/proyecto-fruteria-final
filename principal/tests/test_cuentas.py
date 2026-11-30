"""Acceso del personal (la tienda no tiene registro de clientes) y autenticación."""

from django.contrib.auth import authenticate, get_user_model
from django.test import TestCase
from django.urls import NoReverseMatch, reverse

from principal.models import PerfilUsuario


class AccesoPersonalTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.cajero = User.objects.create_user('cajero_acceso', 'cajero.acceso@fruteria.co', 'Clave#Cajero2026', is_staff=True)
        PerfilUsuario.objects.filter(usuario=self.cajero).update(rol='cajero')
        self.cliente = User.objects.create_user('cliente_antiguo', 'cliente@correo.co', 'Clave#Cliente2026')

    def test_ya_no_existe_el_registro_de_clientes(self):
        self.assertEqual(self.client.get('/registro/').status_code, 404)
        with self.assertRaises(NoReverseMatch):
            reverse('registro')
        self.assertNotContains(self.client.get(reverse('index')), 'Registrarse')
        self.assertNotContains(self.client.get(reverse('login')), 'Regístrate')

    def test_personal_inicia_sesion_y_entra_al_panel(self):
        respuesta = self.client.post(reverse('login'), {'username': 'cajero_acceso', 'password': 'Clave#Cajero2026'})
        self.assertRedirects(respuesta, reverse('dashboard'), fetch_redirect_response=False)

    def test_cuenta_sin_rol_de_personal_no_puede_entrar(self):
        respuesta = self.client.post(reverse('login'), {'username': 'cliente_antiguo', 'password': 'Clave#Cliente2026'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'El ingreso es solo para el personal')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_credenciales_incorrectas_muestran_mensaje_claro(self):
        respuesta = self.client.post(reverse('login'), {'username': 'cajero_acceso', 'password': 'equivocada'})
        self.assertContains(respuesta, 'Usuario, correo o contraseña incorrectos')

    def test_cerrar_sesion_solo_por_post(self):
        self.client.force_login(self.cajero)
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertRedirects(self.client.post(reverse('logout')), reverse('index'), fetch_redirect_response=False)

    def test_creacion_usuario_crea_perfil_automaticamente(self):
        User = get_user_model()
        u = User.objects.create_user(username='auto_perfil_user', email='auto@fruteria.com', password='Password123!')
        self.assertTrue(hasattr(u, 'perfil'))
        self.assertEqual(u.perfil.rol, 'cliente')
        self.assertEqual(u.perfil.estado, 'activo')

    def test_autenticacion_por_email_y_username(self):
        self.assertEqual(authenticate(username='cajero_acceso', password='Clave#Cajero2026').username, 'cajero_acceso')
        self.assertEqual(authenticate(username='cajero.acceso@fruteria.co', password='Clave#Cajero2026').username, 'cajero_acceso')
