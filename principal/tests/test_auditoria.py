"""Regresiones de la auditoría de seguridad y datos."""

import json as _json
from decimal import Decimal
from django.contrib.auth import authenticate, get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.models import Categoria, DetalleVenta, PedidoProveedor, PerfilUsuario, Producto, Proveedor, Venta


class AuditoriaCorreccionesTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(username='admin_aud', password='Clave#Admin2026', is_staff=True, is_superuser=True)
        self.cajero = User.objects.create_user(username='cajero_aud', password='Clave#Caja2026', is_staff=True)
        self.cajero.perfil.rol = 'cajero'
        self.cajero.perfil.save()
        self.cat = Categoria.objects.create(nombre='Tropicales')
        self.prod = Producto.objects.create(
            nombre='Papaya', categoria=self.cat, costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('4000.00'), stock_actual=Decimal('2.000'),
            factor_utilidad=Decimal('1.40'), merma_kg=Decimal('2.50'),
        )

    # --- B1: autenticación ---------------------------------------------------
    def test_backend_rechaza_contrasenas_fijas_y_no_las_sobrescribe(self):
        User = get_user_model()
        admin = User.objects.create_user(username='admin', password='Clave#Real2026')
        self.assertIsNone(authenticate(username='admin', password='admin123'))
        admin.refresh_from_db()
        self.assertTrue(admin.check_password('Clave#Real2026'))
        self.assertIsNotNone(authenticate(username='admin', password='Clave#Real2026'))

    def test_backend_permite_login_por_correo(self):
        User = get_user_model()
        User.objects.create_user(username='ana', email='ana@fruteria.com', password='Clave#Ana2026')
        self.assertIsNotNone(authenticate(username='ana@fruteria.com', password='Clave#Ana2026'))

    # --- B1: endpoint público de WhatsApp -----------------------------------
    def _pedido(self, payload, client=None):
        return (client or self.client).post(
            reverse('api_pedido_whatsapp'), data=_json.dumps(payload), content_type='application/json'
        )

    def test_whatsapp_usa_precio_de_la_bd_y_no_el_del_navegador(self):
        resp = self._pedido({'total': 1, 'items': [{'id': self.prod.pk, 'precio': 1, 'cantidad': 2}]})
        self.assertEqual(resp.status_code, 201)
        venta = Venta.objects.get(pk=resp.json()['id_venta'])
        self.assertEqual(venta.total_neto, Decimal('8000.00'))
        self.assertEqual(DetalleVenta.objects.get(venta=venta).precio_unitario, Decimal('4000.00'))

    def test_whatsapp_no_modifica_venta_ajena_ni_completada(self):
        venta = Venta.objects.create(
            id_usuario_cajero=self.cajero, origen_venta='Tienda Física', subtotal=Decimal('50000'),
            total_neto=Decimal('50000'), estado_venta='Completada',
        )
        resp = self._pedido({'id_venta': venta.pk, 'items': [{'id': self.prod.pk, 'cantidad': 1}]})
        venta.refresh_from_db()
        self.assertEqual(venta.total_neto, Decimal('50000.00'))
        self.assertNotEqual(resp.json().get('id_venta'), venta.pk)
        # Vaciar el carrito con el id ajeno tampoco la borra
        self._pedido({'id_venta': venta.pk, 'total': 0, 'items': []})
        self.assertTrue(Venta.objects.filter(pk=venta.pk).exists())

    def test_whatsapp_descarta_productos_inexistentes(self):
        resp = self._pedido({'total': 99999, 'items': [{'id': 999999, 'precio': 99999, 'cantidad': 1}]})
        self.assertEqual(resp.status_code, 400)

    # --- B1: XSS en confirm de categoría ------------------------------------
    def test_confirm_de_categoria_escapa_comillas(self):
        Categoria.objects.create(nombre="Frutas');alert(1);//")
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        resp = self.client.get(reverse('dashboard'))
        # El nombre en el texto visible va escapado como HTML (seguro); dentro del confirm()
        # de JavaScript debe ir con escapejs para que la comilla no cierre la cadena.
        self.assertNotContains(resp, "confirm('¿Eliminar la categoría Frutas&#x27;")
        self.assertContains(resp, "confirm('¿Eliminar la categoría Frutas\\u0027)")

    # --- B2: decimales localizados en data-* --------------------------------
    def test_data_attributes_usan_punto_decimal(self):
        # El inventario viaja como JSON (números, no texto localizado): 1.4 nunca se lee como 1.
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        resp = self.client.get(reverse('dashboard'))
        import json
        import re
        bloque = re.search(r'<script id="data-inventario" type="application/json">(.*?)</script>',
                           resp.content.decode(), flags=re.S).group(1)
        producto = next(p for p in json.loads(bloque) if p['id'] == self.prod.pk)
        self.assertEqual(producto['factor_utilidad'], 1.4)
        self.assertEqual(producto['merma_kg'], 2.5)
        self.assertNotContains(resp, 'data-factor-utilidad="1,40"')

    def test_tabla_liquidacion_muestra_proveedor(self):
        prov = Proveedor.objects.create(razon_social='Finca La Esperanza', nit_rut='900111222-3', telefono='3001234567')
        PedidoProveedor.objects.create(producto=self.prod, proveedor=prov, cant_tibasosa=Decimal('2'), costo_bulto=Decimal('50000'))
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        resp = self.client.get(reverse('dashboard'))
        self.assertContains(resp, f'?proveedor={prov.pk}"')
        self.assertContains(resp, '<strong>Finca La Esperanza</strong>')
        self.assertContains(resp, 'https://wa.me/')

    # --- B2: stock simétrico --------------------------------------------------
    def test_reversion_de_stock_es_simetrica(self):
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        self.client.post(reverse('dashboard_crear_venta'), {
            'subtotal': '20000', 'descuento': '0', 'medio_pago': 'Efectivo', 'estado_venta': 'Completada',
            'items_json': _json.dumps([{'id': self.prod.pk, 'precio': 4000, 'cantidad': 5}]),
        })
        venta = Venta.objects.latest('id_venta')
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('-3.000'))
        self.assertEqual(self.prod.estado, 'Agotado')
        self.client.post(reverse('dashboard_eliminar_venta', args=[venta.pk]))
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('2.000'))

    # --- B2: valores no finitos ----------------------------------------------
    def test_valores_nan_no_rompen_ventas_ni_recepcion(self):
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        resp = self.client.post(reverse('dashboard_crear_venta'), {
            'subtotal': 'NaN', 'descuento': 'Infinity', 'medio_pago': 'Efectivo', 'estado_venta': 'Completada',
        })
        self.assertEqual(resp.status_code, 302)
        resp = self._pedido({'total': 'NaN', 'items': [{'id': self.prod.pk, 'cantidad': 'NaN'}]})
        self.assertEqual(resp.status_code, 400)
        prov = Proveedor.objects.create(razon_social='Finca NaN', nit_rut='900000001-1')
        ped = PedidoProveedor.objects.create(producto=self.prod, proveedor=prov, cant_nobsa=Decimal('1'), costo_bulto=Decimal('40000'))
        resp = self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[ped.pk]), {'cantidad_recibida': 'NaN'})
        self.assertEqual(resp.status_code, 302)

    def test_estado_de_venta_invalido_se_rechaza(self):
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        antes = Venta.objects.count()
        self.client.post(reverse('dashboard_crear_venta'), {'subtotal': '1000', 'estado_venta': 'Regalada'})
        self.assertEqual(Venta.objects.count(), antes)

    def test_total_neto_se_recalcula_en_servidor(self):
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        self.client.post(reverse('dashboard_crear_venta'), {
            'subtotal': '10000', 'descuento': '1000', 'total_neto': '1', 'estado_venta': 'Pendiente',
        })
        self.assertEqual(Venta.objects.latest('id_venta').total_neto, Decimal('9000.00'))

    # --- B3: roles y permisos ------------------------------------------------
    def test_cajero_no_puede_eliminar_productos_ni_ventas(self):
        self.client.login(username='cajero_aud', password='Clave#Caja2026')
        self.client.post(reverse('dashboard_eliminar_producto', args=[self.prod.pk]))
        self.assertTrue(Producto.objects.filter(pk=self.prod.pk).exists())
        venta = Venta.objects.create(id_usuario_cajero=self.cajero, subtotal=Decimal('1'), total_neto=Decimal('1'))
        self.client.post(reverse('dashboard_eliminar_venta', args=[venta.pk]))
        self.assertTrue(Venta.objects.filter(pk=venta.pk).exists())

    def test_editar_cliente_no_le_da_acceso_al_panel(self):
        User = get_user_model()
        cliente = User.objects.create_user(username='cliente_aud', email='c@x.com', password='Clave#Cli2026')
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        self.client.post(reverse('dashboard_editar_usuario', args=[cliente.pk]), {
            'username': 'cliente_aud', 'email': 'c@x.com', 'rol': 'invalido', 'estado': 'activo',
        })
        cliente.refresh_from_db()
        self.assertFalse(cliente.is_staff)
        self.assertEqual(cliente.perfil.rol, 'cliente')

    def test_eliminar_usuario_con_ventas_lo_desactiva(self):
        Venta.objects.create(id_usuario_cajero=self.cajero, subtotal=Decimal('1'), total_neto=Decimal('1'))
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        self.client.post(reverse('dashboard_eliminar_usuario', args=[self.cajero.pk]))
        self.cajero.refresh_from_db()
        self.assertFalse(self.cajero.is_active)
        self.assertEqual(Venta.objects.filter(id_usuario_cajero=self.cajero).count(), 1)

    def test_perfil_por_defecto_es_cliente(self):
        User = get_user_model()
        u = User.objects.create_user(username='nuevo_aud', password='Clave#Nuevo2026')
        PerfilUsuario.objects.filter(usuario=u).delete()
        self.assertEqual(PerfilUsuario.objects.create(usuario=u).rol, 'cliente')

    def test_contrasena_debil_rechazada_al_crear_usuario(self):
        User = get_user_model()
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'debil', 'email': 'debil@x.com', 'rol': 'cajero',
            'password': 'password123', 'confirm_password': 'password123',
        })
        self.assertFalse(User.objects.filter(username='debil').exists())

    def test_categoria_cbv_con_productos_no_se_borra_en_cascada(self):
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        resp = self.client.post(reverse('principal:categoria_eliminar', args=[self.cat.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(Producto.objects.filter(pk=self.prod.pk).exists())
        self.assertTrue(Categoria.objects.filter(pk=self.cat.pk).exists())

    # --- B4: cálculos ----------------------------------------------------------
    def test_ventas_anuladas_no_cuentan_como_transacciones(self):
        from principal.servicios.metricas import _calcular_metricas_reales
        Venta.objects.create(id_usuario_cajero=self.cajero, subtotal=Decimal('100'), total_neto=Decimal('100'))
        Venta.objects.create(id_usuario_cajero=self.cajero, subtotal=Decimal('100'), total_neto=Decimal('100'), estado_venta='Anulada')
        m = _calcular_metricas_reales(usar_cache=False)
        self.assertEqual(m['total_ventas_count'], 1)
        self.assertEqual(m['total_ventas_anuladas'], 1)

    # --- Navegación segura ----------------------------------------------------
    def test_next_solo_acepta_rutas_del_dashboard(self):
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        resp = self.client.post(reverse('dashboard_crear_categoria'), {'nombre': 'Nueva', 'next': 'https://evil.example/'})
        self.assertRedirects(resp, '/dashboard/#inventario', fetch_redirect_response=False)
        resp = self.client.post(reverse('dashboard_crear_categoria'), {'nombre': 'Otra', 'next': '//evil.example/dashboard/'})
        self.assertRedirects(resp, '/dashboard/#inventario', fetch_redirect_response=False)

    # --- API en tiempo real -----------------------------------------------------
    def test_api_tiempo_real_expone_version_estable(self):
        self.client.login(username='admin_aud', password='Clave#Admin2026')
        v1 = self.client.get(reverse('api_estado_tiempo_real')).json()['version']
        v2 = self.client.get(reverse('api_estado_tiempo_real')).json()['version']
        self.assertEqual(v1, v2)
        self.prod.stock_actual = Decimal('9.000')
        self.prod.save()
        v3 = self.client.get(reverse('api_estado_tiempo_real')).json()['version']
        self.assertNotEqual(v1, v3)
