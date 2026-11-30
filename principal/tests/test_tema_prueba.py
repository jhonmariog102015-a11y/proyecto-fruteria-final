"""Interruptor del diseño de prueba (principal/tema.py) y contrato de sus plantillas."""

import json
import re
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from principal.models import Categoria, Producto, Venta
from principal.tema import COOKIE_TEMA, tema_prueba_activo

MARCA = 'data-tema="prueba"'


@override_settings(TEMA_PRUEBA_DISPONIBLE=True)
class InterruptorTemaTests(TestCase):
    def setUp(self):
        Categoria.objects.create(nombre='Cítricos')

    def test_sin_parametro_se_ve_el_diseno_oficial(self):
        respuesta = self.client.get(reverse('index'))
        self.assertNotContains(respuesta, MARCA)
        self.assertNotIn(COOKIE_TEMA, respuesta.cookies)

    def test_parametro_activa_y_desactiva_con_cookie(self):
        respuesta = self.client.get(reverse('index') + '?tema=prueba')
        self.assertContains(respuesta, MARCA)
        self.assertEqual(respuesta.cookies[COOKIE_TEMA].value, '1')
        # La cookie mantiene el rediseño en las páginas siguientes
        self.assertContains(self.client.get(reverse('catalogo_frutas')), MARCA)
        respuesta = self.client.get(reverse('catalogo_frutas') + '?tema=oficial')
        self.assertNotContains(respuesta, MARCA)
        self.assertEqual(respuesta.cookies[COOKIE_TEMA].value, '')
        self.assertNotContains(self.client.get(reverse('index')), MARCA)

    @override_settings(TEMA_PRUEBA_DISPONIBLE=False)
    def test_en_produccion_el_parametro_se_ignora(self):
        respuesta = self.client.get(reverse('index') + '?tema=prueba')
        self.assertNotContains(respuesta, MARCA)
        self.assertNotIn(COOKIE_TEMA, respuesta.cookies)

    def test_el_tema_no_queda_activo_fuera_de_la_peticion(self):
        self.client.get(reverse('index') + '?tema=prueba')
        self.assertFalse(tema_prueba_activo())

    def test_alternar_no_mezcla_plantillas_en_cache(self):
        oficial = self.client.get(reverse('index') + '?tema=oficial')
        prueba = self.client.get(reverse('index') + '?tema=prueba')
        de_nuevo_oficial = self.client.get(reverse('index') + '?tema=oficial')
        self.assertNotContains(oficial, MARCA)
        self.assertContains(prueba, MARCA)
        self.assertNotContains(de_nuevo_oficial, MARCA)


@override_settings(TEMA_PRUEBA_DISPONIBLE=True)
class ContratoTiendaPruebaTests(TestCase):
    """Las plantillas del rediseño cumplen lo que exigen los JS y lo que prueba el diseño oficial."""

    def setUp(self):
        self.client.cookies[COOKIE_TEMA] = '1'
        cat = Categoria.objects.create(nombre='Cítricos')
        Producto.objects.create(nombre='Naranja QA', categoria=cat, costo_compra=Decimal('1000'),
                                precio_venta_unitario=Decimal('2000'), stock_actual=Decimal('5'), estado='Disponible')
        Producto.objects.create(nombre='Limón QA', categoria=cat, costo_compra=Decimal('1000'),
                                precio_venta_unitario=Decimal('2500'), stock_actual=Decimal('0'), estado='Agotado')

    def test_inicio_visitante(self):
        respuesta = self.client.get(reverse('index'))
        self.assertContains(respuesta, MARCA)
        for texto in ('Acceso del personal', reverse('login'), 'id="cartDrawer"', 'id="favDrawer"', 'id="ptEntrega"',
                      'btn-nav-login', 'Iniciar Sesión', 'id="como-pedir"', 'id="contacto"'):
            self.assertContains(respuesta, texto)
        self.assertNotContains(respuesta, '/dashboard/')
        self.assertNotContains(respuesta, 'btn-nav-admin')

    def test_inicio_personal(self):
        User = get_user_model()
        User.objects.create_user('caja_tp', 'caja.tp@fruteria.co', 'ClaveSegura-2026', is_staff=True)
        self.client.login(username='caja_tp', password='ClaveSegura-2026')
        respuesta = self.client.get(reverse('index'))
        self.assertContains(respuesta, 'btn-nav-admin')
        self.assertContains(respuesta, 'Panel Admin')
        self.assertNotContains(respuesta, 'btn-nav-login')

    def test_catalogo(self):
        respuesta = self.client.get(reverse('catalogo_frutas'))
        html = respuesta.content.decode()
        self.assertEqual(html.count('data-filter="citricos"'), 1)
        for texto in ('id="fruitSearch"', 'id="clearSearch"', 'id="noResultsMsg"', 'id="contadorReferencias"',
                      'badge-agotado', 'add-btn-disabled', 'data-precio="2000.00"', 'id="ptOrden"', 'id="ptSoloDisponibles"'):
            self.assertIn(texto, html)
        self.assertIn('prueba/js/tienda/catalogo.js', html)

    def test_errores(self):
        self.assertContains(self.client.get('/404/'), 'Esta fruta se cayó del canasto', status_code=404)
        self.assertContains(self.client.get('/500/'), 'Interrupción en la cosecha', status_code=500)

    def test_login_y_recuperacion(self):
        respuesta = self.client.post(reverse('login'), {'username': 'nadie', 'password': 'mala'})
        self.assertContains(respuesta, MARCA)
        self.assertContains(respuesta, 'Usuario, correo o contraseña incorrectos')
        self.assertContains(respuesta, 'name="password"')
        self.assertNotContains(respuesta, 'Regístrate')
        self.assertContains(self.client.get(reverse('password_reset')), MARCA)


@override_settings(TEMA_PRUEBA_DISPONIBLE=True)
class ContratoPanelPruebaTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('admin_tp', 'admin.tp@fruteria.co', 'ClaveSegura-2026')
        self.client.force_login(self.admin)
        self.client.cookies[COOKIE_TEMA] = '1'
        cat = Categoria.objects.create(nombre='Frutas TP')
        self.producto = Producto.objects.create(
            nombre='Mango TP', categoria=cat, costo_compra=Decimal('2000'), precio_venta_unitario=Decimal('3500'),
            stock_actual=Decimal('10'), factor_utilidad=Decimal('1.40'), merma_kg=Decimal('2.50'), unidad_medida='kg',
        )

    def test_panel_tiene_secciones_datos_y_formularios(self):
        respuesta = self.client.get(reverse('dashboard'))
        html = respuesta.content.decode()
        self.assertIn(MARCA, html)
        for seccion in ('hoy', 'caja', 'pedidos', 'inventario', 'reportes', 'proveedores', 'usuarios', 'respaldos'):
            self.assertIn(f'id="seccion-{seccion}"', html)
            self.assertIn(f'data-section="{seccion}"', html)
        for texto in ('id="data-panel"', 'id="data-ventas-json"', 'id="pnChartSerie"', 'id="pnChartTop"', 'id="pnChartMedios"',
                      'id="ppChartHoras"', 'id="pnPeriodo"', 'id="modalEditarProducto"', 'id="modalNuevaVenta"',
                      'id="modalPedidoProveedor"', 'Descargar copia cifrada', 'prueba/js/panel/panel.js', 'js/panel/modales.js'):
            self.assertIn(texto, html)
        self.assertNotIn('js/panel/dashboard.js', html)
        # El buscador vive dentro de Inventario
        self.assertGreater(html.index('id="pnBuscarInventario"'), html.index('id="seccion-inventario"'))
        self.assertLess(html.index('id="pnSugerencias"'), html.index('id="seccion-reportes"'))
        # Los números del inventario van con punto decimal para JavaScript
        datos = json.loads(re.search(r'<script id="data-inventario" type="application/json">(.*?)</script>', html, re.S).group(1))
        mango = next(p for p in datos if p['nombre'] == 'Mango TP')
        self.assertEqual(mango['factor_utilidad'], 1.4)
        self.assertEqual(mango['merma_kg'], 2.5)

    def test_cajero_no_ve_usuarios_ni_copias(self):
        User = get_user_model()
        User.objects.create_user('caja_tp2', 'caja2.tp@fruteria.co', 'ClaveSegura-2026', is_staff=True)
        self.client.force_login(User.objects.get(username='caja_tp2'))
        self.client.cookies[COOKIE_TEMA] = '1'
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('id="seccion-caja"', html)
        self.assertNotIn('id="seccion-usuarios"', html)
        self.assertNotIn('id="seccion-respaldos"', html)

    def test_recibo_orden_y_gestion(self):
        venta = Venta.objects.create(id_usuario_cajero=self.admin, subtotal=Decimal('3500'), total_neto=Decimal('3500'))
        recibo = self.client.get(reverse('dashboard_recibo_venta', args=[venta.pk]))
        self.assertContains(recibo, MARCA)
        self.assertContains(recibo, f'#VTA-{venta.pk}')
        self.assertContains(self.client.get(reverse('dashboard_orden_pedido')), MARCA)
        self.assertContains(self.client.get(reverse('principal:producto_listar')), MARCA)

    def test_el_diseno_oficial_del_panel_no_cambia(self):
        del self.client.cookies[COOKIE_TEMA]
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertNotIn(MARCA, html)
        self.assertIn('class="panel-admin"', html)
        self.assertIn('js/panel/dashboard.js', html)
        self.assertIn('id="seccion-resumen"', html)
