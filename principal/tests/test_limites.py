"""Límite de intentos: login por fuerza bruta y pedidos públicos masivos."""

import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from principal.models import Categoria, PerfilUsuario, Producto, RegistroLogin, Venta
from principal.servicios import limites


@override_settings(LIMITES_INTENTOS_ACTIVOS=True)
class LimiteLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.cajero = User.objects.create_user('cajero_lim', 'lim@fruteria.co', 'Clave#Cajero2026', is_staff=True)
        PerfilUsuario.objects.filter(usuario=self.cajero).update(rol='cajero')

    def _intentar(self, clave, usuario='cajero_lim', ip='10.0.0.1'):
        return self.client.post(reverse('login'), {'username': usuario, 'password': clave}, REMOTE_ADDR=ip)

    def test_bloquea_tras_cinco_claves_erradas_del_mismo_usuario(self):
        for _ in range(5):
            self.assertEqual(self._intentar('mala').status_code, 200)
        respuesta = self._intentar('Clave#Cajero2026')
        self.assertEqual(respuesta.status_code, 429)
        self.assertContains(respuesta, 'Demasiados intentos', status_code=429)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_bloqueo_no_verifica_la_clave_ni_llena_el_registro(self):
        for _ in range(5):
            self._intentar('mala')
        antes = RegistroLogin.objects.count()
        self._intentar('otra-mala')
        self.assertEqual(RegistroLogin.objects.count(), antes)

    def test_otra_ip_no_queda_bloqueada(self):
        for _ in range(5):
            self._intentar('mala', ip='10.0.0.1')
        respuesta = self._intentar('Clave#Cajero2026', ip='10.0.0.2')
        self.assertRedirects(respuesta, reverse('dashboard'), fetch_redirect_response=False)

    def test_ingreso_correcto_reinicia_el_conteo_del_usuario(self):
        for _ in range(4):
            self._intentar('mala')
        self.assertEqual(self._intentar('Clave#Cajero2026').status_code, 302)
        self.client.logout()
        for _ in range(4):
            self.assertEqual(self._intentar('mala').status_code, 200)

    def _intentar_admin(self, clave, usuario='jefe_lim', ip='10.0.0.1'):
        return self.client.post('/admin/login/', {'username': usuario, 'password': clave}, REMOTE_ADDR=ip)

    def test_admin_login_tambien_se_bloquea(self):
        get_user_model().objects.create_superuser('jefe_lim', 'jefe@fruteria.co', 'Clave#Jefe2026')
        self.assertEqual(self.client.get('/admin/login/').status_code, 200)
        for _ in range(5):
            self.assertEqual(self._intentar_admin('mala').status_code, 200)
        respuesta = self._intentar_admin('Clave#Jefe2026')
        self.assertEqual(respuesta.status_code, 429)
        self.assertContains(respuesta, 'Demasiados intentos', status_code=429)
        self.assertNotIn('_auth_user_id', self.client.session)
        # Desde otra IP sí entra.
        self.assertEqual(self._intentar_admin('Clave#Jefe2026', ip='10.0.0.9').status_code, 302)

    def test_admin_y_panel_comparten_el_conteo(self):
        for _ in range(3):
            self._intentar('mala')
        for _ in range(2):
            self.client.post('/admin/login/', {'username': 'cajero_lim', 'password': 'mala'}, REMOTE_ADDR='10.0.0.1')
        self.assertEqual(self._intentar('Clave#Cajero2026').status_code, 429)

    def test_admin_login_correcto_reinicia_el_conteo(self):
        get_user_model().objects.create_superuser('jefe_lim', 'jefe@fruteria.co', 'Clave#Jefe2026')
        for _ in range(4):
            self._intentar_admin('mala')
        self.assertEqual(self._intentar_admin('Clave#Jefe2026').status_code, 302)
        self.client.logout()
        for _ in range(4):
            self.assertEqual(self._intentar_admin('mala').status_code, 200)

    def test_limite_por_ip_con_usuarios_distintos(self):
        for i in range(limites.LOGIN_POR_IP[0]):
            self._intentar('mala', usuario=f'inventado{i}')
        self.assertEqual(self._intentar('Clave#Cajero2026').status_code, 429)


@override_settings(LIMITES_INTENTOS_ACTIVOS=True)
class LimitePedidosPublicosTests(TestCase):
    def setUp(self):
        cache.clear()
        get_user_model().objects.create_superuser('admin_lim', 'a@fruteria.co', 'Clave#Admin2026')
        cat = Categoria.objects.create(nombre='Frutas')
        self.prod = Producto.objects.create(
            categoria=cat, nombre='Mango', precio_venta_unitario=Decimal('3000'),
            costo_compra=Decimal('2000'), stock_actual=Decimal('50'),
        )

    def _pedido(self, cliente):
        return cliente.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({'items': [{'id': self.prod.pk, 'cantidad': 1}], 'finalizar': True}),
            content_type='application/json', REMOTE_ADDR='10.0.0.9',
        )

    def test_limita_pedidos_nuevos_por_hora(self):
        maximo = limites.PEDIDO_NUEVOS_POR_IP[0]
        for _ in range(maximo):
            self.assertEqual(self._pedido(self.client).status_code, 201)
        respuesta = self._pedido(self.client)
        self.assertEqual(respuesta.status_code, 429)
        self.assertEqual(Venta.objects.count(), maximo)

    def test_limita_peticiones_por_ip(self):
        cache.set('limite:pedido_peticiones:10.0.0.9', limites.PEDIDO_PETICIONES_POR_IP[0], 600)
        self.assertEqual(self._pedido(self.client).status_code, 429)
        self.assertEqual(Venta.objects.count(), 0)

    def test_desactivado_en_pruebas_por_defecto(self):
        with self.settings(LIMITES_INTENTOS_ACTIVOS=False):
            for _ in range(limites.PEDIDO_NUEVOS_POR_IP[0] + 2):
                self.assertEqual(self._pedido(self.client).status_code, 201)


@override_settings(LIMITES_INTENTOS_ACTIVOS=True, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   MAILERS={'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}})
class LimiteRecuperacionTests(TestCase):
    def setUp(self):
        cache.clear()
        get_user_model().objects.create_user('cajera_rec', 'cajera.rec@fruteria.co', 'Clave#Cajera2026', is_staff=True)

    def _pedir(self, correo='cajera.rec@fruteria.co', ip='10.1.0.1'):
        return self.client.post(reverse('password_reset'), {'email': correo}, REMOTE_ADDR=ip)

    def test_tres_enlaces_por_correo_y_luego_bloquea(self):
        from django.core import mail
        for _ in range(3):
            self.assertRedirects(self._pedir(), reverse('password_reset_done'), fetch_redirect_response=False)
        enviados = len(mail.outbox)
        respuesta = self._pedir(correo='CAJERA.REC@fruteria.co', ip='10.1.0.2')
        self.assertEqual(respuesta.status_code, 429)
        self.assertContains(respuesta, 'varios enlaces de recuperación', status_code=429)
        self.assertEqual(len(mail.outbox), enviados)

    def test_limite_por_ip_aunque_cambie_el_correo(self):
        for i in range(limites.RECUPERAR_POR_IP[0]):
            self._pedir(correo=f'nadie{i}@fruteria.co')
        self.assertEqual(self._pedir(correo='otro@fruteria.co').status_code, 429)
        self.assertEqual(self._pedir(correo='otro@fruteria.co', ip='10.1.0.9').status_code, 302)

    def test_correo_inexistente_tambien_cuenta(self):
        for _ in range(3):
            self._pedir(correo='no.existe@fruteria.co')
        self.assertEqual(self._pedir(correo='no.existe@fruteria.co', ip='10.1.0.3').status_code, 429)


class IpClienteTests(TestCase):
    """Hallazgo 6: detrás de un proxy no se cree lo que el visitante escribe en X-Forwarded-For."""

    def _ip(self, xff=None, remote='10.9.9.9'):
        from django.test import RequestFactory
        meta = {'REMOTE_ADDR': remote}
        if xff is not None:
            meta['HTTP_X_FORWARDED_FOR'] = xff
        return limites.ip_cliente(RequestFactory().get('/', **meta))

    def test_sin_proxy_ignora_la_cabecera(self):
        self.assertEqual(self._ip('1.2.3.4'), '10.9.9.9')

    @override_settings(SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https'), PROXIES_CONFIABLES=1)
    def test_con_un_proxy_usa_el_ultimo_valor(self):
        # El visitante mandó "1.2.3.4"; el proxy agregó su IP real 203.0.113.9 al final.
        self.assertEqual(self._ip('1.2.3.4, 203.0.113.9'), '203.0.113.9')
        self.assertEqual(self._ip('203.0.113.9'), '203.0.113.9')
        self.assertEqual(self._ip(''), '10.9.9.9')

    @override_settings(SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https'), PROXIES_CONFIABLES=2)
    def test_con_dos_proxies(self):
        self.assertEqual(self._ip('1.2.3.4, 203.0.113.9, 10.0.0.2'), '203.0.113.9')
        self.assertEqual(self._ip('10.0.0.2'), '10.9.9.9')

    @override_settings(LIMITES_INTENTOS_ACTIVOS=True, SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https'),
                       PROXIES_CONFIABLES=1)
    def test_cambiar_la_cabecera_no_salta_el_limite(self):
        cache.clear()
        for i in range(limites.LOGIN_POR_IP[0]):
            self.client.post(reverse('login'), {'username': f'x{i}', 'password': 'mala'},
                             HTTP_X_FORWARDED_FOR=f'9.9.9.{i}, 203.0.113.9')
        r = self.client.post(reverse('login'), {'username': 'otro', 'password': 'mala'},
                             HTTP_X_FORWARDED_FOR='8.8.8.8, 203.0.113.9')
        self.assertEqual(r.status_code, 429)
