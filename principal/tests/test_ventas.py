"""Ventas, stock, API en tiempo real y pedido por WhatsApp."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.models import Categoria, Producto, Venta


class VentasTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username='cajero_test',
            email='cajero@fruteria.com',
            password='password123',
            is_staff=True
        )
        self.venta = Venta.objects.create(
            id_usuario_cajero=self.user,
            origen_venta='Tienda Física',
            subtotal=Decimal('15000.00'),
            descuento=Decimal('1000.00'),
            total_neto=Decimal('14000.00'),
            medio_pago='Efectivo',
            estado_venta='Completada'
        )

    def test_modelo_venta_str(self):
        self.assertIn(str(self.venta.id_venta), str(self.venta))
        self.assertIn('14000.00', str(self.venta))

    def test_dashboard_resumen_muestra_filtro_ganancias_y_tablas_reales(self):
        """Verifica que el Resumen muestre el filtro de ganancias (Día/Mes/Año) y elimine el módulo secundario."""
        # Las ganancias solo las ve un administrador (ver test_panel.FinanzasSoloAdminTests).
        self.client.force_login(get_user_model().objects.create_superuser('jefe_ventas', password='x'))
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="pnPeriodo"')
        self.assertContains(response, 'id="pnChartSerie"')
        self.assertContains(response, 'id="pnChartTop"')
        self.assertContains(response, 'id="data-panel"')
        # El buscador vive solo en Inventario (con sugerencias), no en la barra superior.
        self.assertNotContains(response, 'id="pnBuscar"')
        self.assertContains(response, 'id="pnBuscarInventario"')
        self.assertContains(response, 'id="pnSugerencias"')
        html = response.content.decode()
        self.assertGreater(html.index('id="pnBuscarInventario"'), html.index('id="seccion-inventario"'))
        self.assertLess(html.index('id="pnBuscarInventario"'), html.index('id="seccion-ventas"'))

    def test_api_estado_tiempo_real_devuelve_metricas_y_ganancias_reales(self):
        """Verifica el endpoint de tiempo real con ganancias por Día, Mes, Año y General (requiere personal autenticado)."""
        # Las ganancias solo las ve un administrador (ver test_panel.FinanzasSoloAdminTests).
        self.client.force_login(get_user_model().objects.create_superuser('jefe_ventas', password='x'))
        response = self.client.get(reverse('api_estado_tiempo_real'))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['ok'])
        self.assertIn('ganancias_periodos', data)
        for periodo in ('dia', 'mes', 'anio', 'general', 'catalogo'):
            self.assertIn(periodo, data['ganancias_periodos'])
            self.assertIn('ganancia', data['ganancias_periodos'][periodo])
        self.assertGreaterEqual(data['ganancias_periodos']['dia']['ingresos'], 14000.0)
        self.assertGreaterEqual(len(data['ventas']), 1)

    def test_api_estado_tiempo_real_protegida_y_catalogo_publico_seguro(self):
        """Verifica que usuarios anónimos o clientes no puedan leer costos/ganancias en /api/estado-tiempo-real/, pero sí /api/catalogo-tiempo-real/."""
        self.client.logout()
        resp_privada_anon = self.client.get(reverse('api_estado_tiempo_real'))
        self.assertEqual(resp_privada_anon.status_code, 302)

        resp_publica = self.client.get(reverse('api_catalogo_tiempo_real'))
        self.assertEqual(resp_publica.status_code, 200)
        data_pub = resp_publica.json()
        self.assertTrue(data_pub['ok'])
        self.assertIn('productos_resumen', data_pub)
        self.assertNotIn('ganancias_periodos', data_pub)
        self.assertNotIn('ventas', data_pub)
        for item in data_pub['productos_resumen']:
            self.assertNotIn('costo_compra', item)
            self.assertNotIn('ganancia_stock', item)

    def _crear_producto_tienda(self, nombre, precio):
        cat = Categoria.objects.create(nombre=f'Cat {nombre}')
        return Producto.objects.create(
            nombre=nombre, categoria=cat, costo_compra=Decimal('1000.00'),
            precio_venta_unitario=Decimal(precio), stock_actual=Decimal('50.000'),
        )

    def test_api_pedido_whatsapp_actualiza_y_elimina_en_tiempo_real(self):
        """Verifica que si el cliente modifica su pedido en el carrito, la venta se actualice en tiempo real."""
        import json
        pina = self._crear_producto_tienda('Piña Golden', '7500.00')
        # 1. Crear pedido inicial
        resp_crear = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'total': 15000,
                'items': [{'id': str(pina.pk), 'nombre': 'Piña Golden', 'precio': 7500, 'cantidad': 2}],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_crear.status_code, 201)
        id_venta = resp_crear.json()['id_venta']

        # 2. Modificar cantidades del pedido existente en tiempo real
        resp_mod = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'id_venta': id_venta,
                'total': 30000,
                'items': [{'id': str(pina.pk), 'nombre': 'Piña Golden', 'precio': 7500, 'cantidad': 4}],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_mod.status_code, 200)
        self.assertTrue(resp_mod.json()['updated'])
        venta_db = Venta.objects.get(pk=id_venta)
        self.assertEqual(venta_db.total_neto, Decimal('30000.00'))

        # 3. Vaciar carrito elimina el pedido pendiente en tiempo real
        resp_del = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'id_venta': id_venta,
                'total': 0,
                'items': [],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_del.status_code, 200)
        self.assertTrue(resp_del.json()['eliminada'])
        self.assertFalse(Venta.objects.filter(pk=id_venta).exists())

    def test_dashboard_muestra_ventas(self):
        self.client.login(username='cajero_test', password='password123')
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Historial de ventas')
        self.assertContains(response, 'seccion-ventas')
        self.assertContains(response, 'modalNuevaVenta')
        self.assertContains(response, 'modalEditarVenta')
        self.assertContains(response, 'modalEliminarVenta')
        self.assertContains(response, 'abrirModalNuevaVenta')

    def test_crear_venta_dashboard(self):
        # Descuento del 14 %: más de lo que puede dar un cajero (ver VentasPorRolTests).
        self.client.force_login(get_user_model().objects.create_superuser('jefe_crear', password='x'))
        response = self.client.post(reverse('dashboard_crear_venta'), {
            'origen_venta': 'Tienda Virtual',
            'subtotal': '35000',
            'descuento': '5000',
            'total_neto': '30000',
            'medio_pago': 'Transferencia Bancaria',
            'estado_venta': 'Completada'
        })
        self.assertRedirects(response, '/dashboard/#ventas')
        self.assertTrue(Venta.objects.filter(origen_venta='Tienda Virtual', total_neto=Decimal('30000.00')).exists())

    def test_editar_venta_dashboard(self):
        # Editar o anular ventas es solo de administrador (ver VentasPorRolTests).
        self.client.force_login(get_user_model().objects.create_superuser('jefe_editar', password='x'))
        response = self.client.post(reverse('dashboard_editar_venta', args=[self.venta.pk]), {
            'origen_venta': 'Venta Mayorista',
            'subtotal': '50000',
            'descuento': '10000',
            'total_neto': '40000',
            'medio_pago': 'Nequi',
            'estado_venta': 'Completada'
        })
        self.assertRedirects(response, '/dashboard/#ventas')
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.origen_venta, 'Venta Mayorista')
        self.assertEqual(self.venta.total_neto, Decimal('40000.00'))

    def test_eliminar_venta_dashboard(self):
        # Eliminar ventas es una acción exclusiva de administradores
        self.user.perfil.rol = 'admin'
        self.user.perfil.save()
        self.client.login(username='cajero_test', password='password123')
        response = self.client.post(reverse('dashboard_eliminar_venta', args=[self.venta.pk]))
        self.assertRedirects(response, '/dashboard/#ventas')
        self.assertFalse(Venta.objects.filter(pk=self.venta.pk).exists())

    def test_login_redireccion_inteligente_por_rol(self):
        """El login es solo del personal: una cuenta de cliente no entra y el personal va al '/dashboard/'."""
        User = get_user_model()
        cliente = User.objects.create_user(username='cliente_tienda', password='password123', is_staff=False)
        cliente.perfil.rol = 'cliente'
        cliente.perfil.save()

        resp_cliente = self.client.post(reverse('login_direct'), {
            'username': 'cliente_tienda',
            'password': 'password123',
        })
        self.assertEqual(resp_cliente.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

        resp_cajero = self.client.post(reverse('login_direct'), {
            'username': 'cajero_test',
            'password': 'password123',
        })
        self.assertRedirects(resp_cajero, reverse('dashboard'))

    def test_api_pedido_whatsapp_registra_venta_pendiente(self):
        """Verifica que el endpoint de WhatsApp cree automáticamente una Venta Pendiente."""
        import json
        mango = self._crear_producto_tienda('Mango Tommy', '12250.00')
        resp = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'total': 24500,
                'items': [{'id': str(mango.pk), 'nombre': 'Mango Tommy', 'precio': 12250, 'cantidad': 2}],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertTrue(data['ok'])
        venta_creada = Venta.objects.get(pk=data['id_venta'])
        self.assertEqual(venta_creada.origen_venta, 'WhatsApp')
        self.assertEqual(venta_creada.estado_venta, 'Pendiente')
        self.assertEqual(venta_creada.total_neto, Decimal('24500.00'))

    def test_exportar_ventas_csv_y_recibo_venta(self):
        """Verifica la exportación de ventas a CSV y el comprobante imprimible."""
        self.client.login(username='cajero_test', password='password123')
        resp_csv = self.client.get(reverse('dashboard_exportar_ventas_csv'))
        self.assertEqual(resp_csv.status_code, 200)
        self.assertIn('text/csv', resp_csv['Content-Type'])
        contenido_csv = resp_csv.content.decode('utf-8-sig')
        self.assertIn(f'#VTA-{self.venta.id_venta}', contenido_csv)

        resp_recibo = self.client.get(reverse('dashboard_recibo_venta', args=[self.venta.id_venta]))
        self.assertEqual(resp_recibo.status_code, 200)
        self.assertContains(resp_recibo, f'#VTA-{self.venta.id_venta}')
        self.assertContains(resp_recibo, 'Imprimir / Guardar PDF')

    def test_catalogo_frutas_muestra_estado_agotado(self):
        """Verifica que los productos sin stock o en estado Agotado deshabiliten el botón de compra."""
        cat = Categoria.objects.create(nombre='Tropicales Test')
        Producto.objects.create(
            nombre='Maracuyá Sin Stock',
            categoria=cat,
            costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('3800.00'),
            stock_actual=Decimal('0.000'),
            stock_minimo=Decimal('5.000'),
            estado='Agotado',
        )
        resp = self.client.get(reverse('catalogo_frutas'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'badge-agotado')
        self.assertContains(resp, 'add-btn-disabled')


class Revision3VentasTests(TestCase):
    """Revisión del 24 dic: líneas fuera del catálogo, productos sin precio y pedidos web cobrados hoy."""

    def setUp(self):
        import json
        from datetime import timedelta
        from django.utils import timezone
        from principal.models import PerfilUsuario
        self.json = json
        self.cajero = get_user_model().objects.create_user('caja_r3', password='x', is_staff=True)
        PerfilUsuario.objects.filter(usuario=self.cajero).update(rol='cajero')
        cat = Categoria.objects.create(nombre='Frutas')
        self.mango = Producto.objects.create(categoria=cat, nombre='Mango', costo_compra=Decimal('1000'),
                                             precio_venta_unitario=Decimal('10000'), stock_actual=Decimal('10'))
        self.sin_precio = Producto.objects.create(categoria=cat, nombre='Bandeja', costo_compra=Decimal('0'),
                                                  precio_venta_unitario=Decimal('0'), estado='Próximamente')
        self.hace_un_mes = timezone.now() - timedelta(days=30)

    def _crear(self, items, **extra):
        datos = {'items_json': self.json.dumps(items), 'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo',
                 'estado_venta': 'Completada', 'subtotal': '0', 'descuento': '0'}
        datos.update(extra)
        return self.client.post(reverse('dashboard_crear_venta'), datos)

    def test_linea_que_no_es_del_catalogo_se_rechaza(self):
        self.client.force_login(self.cajero)
        self._crear([{'id': self.mango.pk, 'cantidad': '1'}, {'id': '99999999', 'nombre': 'ajuste', 'precio': '-9000', 'cantidad': '1'}])
        self._crear([{'id': '99999999', 'nombre': 'R5 Mango', 'precio': '1', 'cantidad': '1'}])
        self.assertFalse(Venta.objects.exists())
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('10.000'))

    def test_producto_sin_precio_no_se_vende(self):
        self.client.force_login(self.cajero)
        self._crear([{'id': self.sin_precio.pk, 'cantidad': '50'}])
        self.assertFalse(Venta.objects.exists())
        self.sin_precio.refresh_from_db()
        self.assertEqual(self.sin_precio.stock_actual, Decimal('0.000'))

    def test_pedido_web_cobrado_hoy_cuenta_hoy(self):
        from django.utils import timezone
        venta = Venta.objects.create(id_usuario_cajero=self.cajero, origen_venta='WhatsApp', subtotal=Decimal('5000'),
                                     total_neto=Decimal('5000'), estado_venta='Pendiente')
        Venta.objects.filter(pk=venta.pk).update(fecha_venta=self.hace_un_mes)
        self.client.force_login(get_user_model().objects.create_superuser('jefe_r3', password='x'))
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), {
            'origen_venta': 'WhatsApp', 'medio_pago': 'Efectivo', 'estado_venta': 'Completada',
            'subtotal': '5000', 'descuento': '0'})
        venta.refresh_from_db()
        self.assertEqual(timezone.localtime(venta.fecha_venta).date(), timezone.localdate())


class Verificacion3VentasTests(Revision3VentasTests):
    """Verificación del 24 dic: cantidades minúsculas, ventas de $0 al editar y fechas de ventas de la tienda."""

    def test_cantidades_minusculas_o_en_cero(self):
        self.client.force_login(self.cajero)
        self._crear([{'id': self.mango.pk, 'cantidad': '0.0004'}])
        self._crear([{'id': self.mango.pk, 'cantidad': '0'}])
        self.assertFalse(Venta.objects.exists())

    def test_editar_no_deja_venta_rapida_en_cero_ni_mueve_la_fecha(self):
        from django.utils import timezone
        venta = Venta.objects.create(id_usuario_cajero=self.cajero, origen_venta='Tienda Física',
                                     subtotal=Decimal('5000'), total_neto=Decimal('5000'), estado_venta='Pendiente')
        Venta.objects.filter(pk=venta.pk).update(fecha_venta=self.hace_un_mes)
        self.client.force_login(get_user_model().objects.create_superuser('jefe_v3v', password='x'))
        url = reverse('dashboard_editar_venta', args=[venta.pk])
        base = {'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'descuento': '0'}
        self.client.post(url, {**base, 'estado_venta': 'Completada', 'subtotal': '0'})
        venta.refresh_from_db()
        self.assertEqual(venta.subtotal, Decimal('5000.00'))
        self.client.post(url, {**base, 'estado_venta': 'Completada', 'subtotal': '5000'})
        venta.refresh_from_db()
        self.assertEqual(venta.estado_venta, 'Completada')
        self.assertLess(timezone.localtime(venta.fecha_venta).date(), timezone.localdate())
