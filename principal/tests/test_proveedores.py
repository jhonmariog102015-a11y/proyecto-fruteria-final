"""Proveedores: formulario y CRUD desde el panel."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.forms import ProveedorForm
from principal.models import Proveedor


class ProveedorFormTestCase(TestCase):
    def test_proveedor_form_valido(self):
        data = {
            'razon_social': 'Finca Villa Diana',
            'nit_rut': '900456789-1',
            'contacto_nombre': 'Carlos Mendoza',
            'telefono': '3124567890',
            'email': 'carlos@villadiana.co',
            'calificacion_estrellas': '4.8',
            'estado': 'Activo'
        }
        form = ProveedorForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_proveedor_form_requiere_razon_y_nit(self):
        form = ProveedorForm(data={'calificacion_estrellas': '5.0'})
        self.assertFalse(form.is_valid())
        self.assertIn('razon_social', form.errors)
        self.assertIn('nit_rut', form.errors)

    def test_proveedor_form_calificacion_invalida(self):
        data = {
            'razon_social': 'Finca La Esperanza',
            'nit_rut': '900111222-3',
            'calificacion_estrellas': '6.5',
            'estado': 'Activo'
        }
        form = ProveedorForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn('calificacion_estrellas', form.errors)


class ProveedorDashboardCrudTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='admin_prov', password='password123', is_staff=True)
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=self.user).update(rol='admin')
        self.client.login(username='admin_prov', password='password123')

    def test_crear_proveedor_dashboard(self):
        response = self.client.post(reverse('dashboard_crear_proveedor'), {
            'razon_social': 'Finca Santa Inés',
            'nit_rut': '800555444-2',
            'contacto_nombre': 'Mariana Gómez',
            'telefono': '3157894561',
            'email': 'santaines@frutales.co',
            'calificacion_estrellas': '4.9',
            'estado': 'Activo'
        })
        self.assertRedirects(response, '/dashboard/#proveedores', fetch_redirect_response=False)
        self.assertTrue(Proveedor.objects.filter(nit_rut='800555444-2').exists())
        prov = Proveedor.objects.get(nit_rut='800555444-2')
        self.assertEqual(prov.razon_social, 'Finca Santa Inés')

    def test_editar_proveedor_dashboard(self):
        prov = Proveedor.objects.create(
            razon_social='Finca El Paraíso',
            nit_rut='900333222-1',
            telefono='3101112233',
            calificacion_estrellas=Decimal('4.5'),
            estado='Activo'
        )
        response = self.client.post(reverse('dashboard_editar_proveedor', args=[prov.id_proveedor]), {
            'razon_social': 'Finca El Paraíso Orgánico',
            'nit_rut': '900333222-1',
            'contacto_nombre': 'Pedro Vargas',
            'telefono': '3109998877',
            'email': 'pedro@elparaiso.co',
            'calificacion_estrellas': '5.0',
            'estado': 'Activo'
        })
        self.assertRedirects(response, '/dashboard/#proveedores', fetch_redirect_response=False)
        prov.refresh_from_db()
        self.assertEqual(prov.razon_social, 'Finca El Paraíso Orgánico')
        self.assertEqual(prov.calificacion_estrellas, Decimal('5.0'))
        self.assertEqual(prov.telefono, '3109998877')

    def test_eliminar_proveedor_dashboard(self):
        # Eliminar es una acción exclusiva de administradores
        self.user.perfil.rol = 'admin'
        self.user.perfil.save()
        prov = Proveedor.objects.create(
            razon_social='Distribuidora Andina',
            nit_rut='900777888-9',
            calificacion_estrellas=Decimal('3.8'),
            estado='Inactivo'
        )
        response = self.client.post(reverse('dashboard_eliminar_proveedor', args=[prov.id_proveedor]))
        self.assertRedirects(response, '/dashboard/#proveedores', fetch_redirect_response=False)
        self.assertFalse(Proveedor.objects.filter(id_proveedor=prov.id_proveedor).exists())


class FormatoPesosYSedesTests(TestCase):
    """Mensajes de WhatsApp con pesos colombianos y la orden de pedido con Santa Rosa."""

    def setUp(self):
        from decimal import Decimal
        from urllib.parse import unquote
        from principal.models import Categoria, PedidoProveedor, Producto
        self.unquote = unquote
        self.client.force_login(get_user_model().objects.create_superuser('jefe_pesos', password='x'))
        cat = Categoria.objects.create(nombre='Frutas')
        self.prov = Proveedor.objects.create(razon_social='Finca', nit_rut='1', telefono='3101234567')
        prod = Producto.objects.create(categoria=cat, nombre='Kiwi', costo_compra=Decimal('1000'),
                                       precio_venta_unitario=Decimal('2000'), medida_bulto=Decimal('10'))
        PedidoProveedor.objects.create(producto=prod, proveedor=self.prov, cant_tibasosa=Decimal('3'),
                                       cant_santa_rosa=Decimal('2.5'), costo_bulto=Decimal('1234567'))

    def test_numeros_en_formato_colombiano(self):
        from principal.servicios.numeros import cantidad_texto, pesos
        self.assertEqual(pesos('6172835.4'), '$6.172.835')
        self.assertEqual(pesos(-3200), '-$3.200')
        self.assertEqual((cantidad_texto('5.0'), cantidad_texto('2.50')), ('5', '2,5'))

    def test_orden_de_pedido_y_whatsapp(self):
        resp = self.client.get(reverse('dashboard_orden_pedido') + f'?proveedor={self.prov.pk}')
        texto = resp.content.decode()
        self.assertIn('L18/StaR', texto)
        self.assertIn('| 2.5', texto.replace('2,5', '2.5'))
        enlace = self.unquote(resp.context['whatsapp_url'])
        self.assertIn('5,5 bultos', enlace)
        self.assertIn('$6.790.119', enlace)  # 5,5 bultos × $1.234.567 = 6.790.118,5
        self.assertNotIn('6,790,11', enlace)
        panel = self.client.get(reverse('dashboard'))
        enlace_panel = self.unquote(panel.context['resumen_pagos_proveedores'][0]['whatsapp_orden_url'])
        self.assertIn('$6.790.119 COP', enlace_panel)


class Revision3PedidosTests(TestCase):
    """Revisión del 24 dic: pedidos recibidos bloqueados, recibir 0, abonos, precios y macro."""

    def setUp(self):
        from principal.models import Categoria, PedidoProveedor, PerfilUsuario, Producto
        self.PedidoProveedor = PedidoProveedor
        self.admin = get_user_model().objects.create_superuser('jefe_ped', password='x')
        self.bodeguero = get_user_model().objects.create_user('bod_ped', password='x', is_staff=True)
        PerfilUsuario.objects.filter(usuario=self.bodeguero).update(rol='bodeguero')
        self.prov = Proveedor.objects.create(razon_social='Finca', nit_rut='900-1')
        cat = Categoria.objects.create(nombre='Frutas')
        self.mango = Producto.objects.create(categoria=cat, nombre='Mango', costo_compra=Decimal('1000'),
                                             precio_venta_unitario=Decimal('3000'), medida_bulto=Decimal('20'))
        self.pera = Producto.objects.create(categoria=cat, nombre='Pera', costo_compra=Decimal('0'),
                                            precio_venta_unitario=Decimal('0'), medida_bulto=Decimal('10'),
                                            estado='Próximamente')
        self.Producto = Producto

    def _guardar(self, **extra):
        datos = {'id_producto': self.mango.pk, 'id_proveedor': self.prov.pk, 'cant_tibasosa': '2',
                 'costo_bulto': '40000', 'estado_pago': 'Pendiente'}
        datos.update(extra)
        return self.client.post(reverse('dashboard_guardar_pedido_proveedor'), datos)

    def test_pedido_recibido_solo_cambia_el_pago(self):
        self.client.force_login(self.admin)
        self._guardar()
        pedido = self.PedidoProveedor.objects.get()
        self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.pk]), {'cantidad_recibida': '2'})
        self.mango.refresh_from_db()
        stock = self.mango.stock_actual
        self._guardar(id_pedido=pedido.pk, id_producto=self.pera.pk)
        self._guardar(id_pedido=pedido.pk, cant_tibasosa='9', cantidad_recibida='9', monto_abonado='30000',
                      estado_pago='Abonado')
        pedido.refresh_from_db()
        self.assertEqual((pedido.producto_id, pedido.cantidad_recibida, pedido.cant_tibasosa),
                         (self.mango.pk, Decimal('2.0'), Decimal('2.0')))
        self.assertEqual((pedido.monto_abonado, pedido.estado_pago), (Decimal('30000.00'), 'Abonado'))
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, stock)

    def test_abono_mayor_que_el_total_se_rechaza(self):
        self.client.force_login(self.admin)
        self._guardar(monto_abonado='999999', estado_pago='Abonado')
        self.assertFalse(self.PedidoProveedor.objects.exists())

    def test_recibir_sin_bultos_no_marca_recibido(self):
        self.client.force_login(self.admin)
        self._guardar(cant_tibasosa='0')
        pedido = self.PedidoProveedor.objects.get()
        self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.pk]), {'cantidad_recibida': '0'})
        pedido.refresh_from_db()
        self.assertFalse(pedido.recibido_confirmado)
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.costo_compra, Decimal('1000.00'))

    def test_bodeguero_no_pone_precio_a_un_producto_sin_precio(self):
        self.client.force_login(self.bodeguero)
        self._guardar(id_producto=self.pera.pk, costo_bulto='30000', cantidad_recibida='1', confirmar_recepcion_stock='on')
        self.pera.refresh_from_db()
        self.assertEqual(self.pera.precio_venta_unitario, Decimal('0.00'))
        self.assertGreater(self.pera.costo_compra, 0)

    def test_macro_dos_veces_no_borra_mercado_anterior_y_avisa_deuda(self):
        self.client.force_login(self.admin)
        self._guardar()
        r = self.client.post(reverse('dashboard_macro_limpiar_pedidos'), follow=True)
        self.assertContains(r, 'sin pagar')
        pedido = self.PedidoProveedor.objects.get()
        self.assertEqual(pedido.pago_mercado_anterior, Decimal('80000.00'))
        r = self.client.post(reverse('dashboard_macro_limpiar_pedidos'), follow=True)
        self.assertContains(r, 'ya está limpia')
        pedido.refresh_from_db()
        self.assertEqual(pedido.pago_mercado_anterior, Decimal('80000.00'))


class Verificacion3PedidosTests(Revision3PedidosTests):
    """Verificación del 24 dic: vencimientos al recibir y abono de un pedido pagado."""

    def test_recibir_con_vencimiento_pasado_se_rechaza(self):
        self.client.force_login(self.admin)
        self._guardar()
        pedido = self.PedidoProveedor.objects.get()
        self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.pk]),
                         {'cantidad_recibida': '2', 'fecha_vencimiento': '2020-01-01'})
        pedido.refresh_from_db()
        self.assertFalse(pedido.recibido_confirmado)
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('0.000'))

    def test_pagado_deja_el_abono_igual_al_total(self):
        self.client.force_login(self.admin)
        self._guardar(monto_abonado='7000000', estado_pago='Pagado')
        pedido = self.PedidoProveedor.objects.get()
        self.assertEqual(pedido.monto_abonado, pedido.total_liquidacion)
