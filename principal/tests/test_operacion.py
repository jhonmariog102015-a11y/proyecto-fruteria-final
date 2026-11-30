"""Herramientas de trabajo diario del rediseño de prueba (views/operacion.py)."""

import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from principal.models import Categoria, DetalleVenta, Producto, Venta
from principal.tema import COOKIE_TEMA


@override_settings(TEMA_PRUEBA_DISPONIBLE=True)
class OperacionBase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('admin_op', 'admin.op@fruteria.co', 'ClaveSegura-2026')
        self.cajero = User.objects.create_user('cajero_op', 'cajero.op@fruteria.co', 'ClaveSegura-2026', is_staff=True)
        self.client.force_login(self.cajero)
        self.client.cookies[COOKIE_TEMA] = '1'
        cat = Categoria.objects.create(nombre='Frutas OP')
        self.mango = Producto.objects.create(
            nombre='Mango OP', categoria=cat, costo_compra=Decimal('2000'), precio_venta_unitario=Decimal('3500'),
            stock_actual=Decimal('10'), unidad_medida='kg', estado='Disponible',
        )
        self.limon = Producto.objects.create(
            nombre='Limón OP', categoria=cat, costo_compra=Decimal('1000'), precio_venta_unitario=Decimal('2000'),
            precio_oferta=Decimal('1500'), stock_actual=Decimal('4'), unidad_medida='kg', estado='Disponible',
        )

    def post_json(self, nombre, datos, args=None):
        return self.client.post(reverse(nombre, args=args or []), data=json.dumps(datos), content_type='application/json')


class SoloTemaPruebaTests(OperacionBase):
    def test_sin_el_tema_de_prueba_las_herramientas_no_existen(self):
        del self.client.cookies[COOKIE_TEMA]
        self.assertEqual(self.client.get(reverse('op_hoy')).status_code, 404)
        self.assertEqual(self.post_json('op_caja_venta', {'items': []}).status_code, 404)
        self.assertEqual(self.client.get(reverse('op_cierre')).status_code, 404)

    @override_settings(TEMA_PRUEBA_DISPONIBLE=False)
    def test_si_el_tema_no_esta_disponible_la_cookie_no_basta(self):
        self.assertEqual(self.client.get(reverse('op_hoy')).status_code, 404)

    def test_visitante_es_enviado_al_login(self):
        self.client.logout()
        self.client.cookies[COOKIE_TEMA] = '1'
        respuesta = self.client.get(reverse('op_hoy'))
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn('/login/', respuesta['Location'])


class CajaRapidaTests(OperacionBase):
    def test_cobra_con_precio_de_la_base_de_datos_y_descuenta_stock(self):
        respuesta = self.post_json('op_caja_venta', {
            'items': [{'id': self.mango.pk, 'cantidad': '1.5', 'precio': '1'}],
            'medio_pago': 'Efectivo', 'recibido': '10000',
        })
        self.assertEqual(respuesta.status_code, 200, respuesta.content)
        datos = respuesta.json()
        self.assertEqual(datos['total'], 5250.0)
        self.assertEqual(datos['cambio'], 4750.0)
        venta = Venta.objects.get(pk=datos['id_venta'])
        self.assertEqual(venta.estado_venta, 'Completada')
        self.assertEqual(venta.id_usuario_cajero, self.cajero)
        self.assertEqual(DetalleVenta.objects.get(venta=venta).precio_unitario, Decimal('3500'))
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('8.5'))

    def test_aplica_descuento_y_avisa_si_se_vende_mas_de_lo_que_hay(self):
        respuesta = self.post_json('op_caja_venta', {
            'items': [{'id': self.limon.pk, 'cantidad': 5}], 'medio_pago': 'Nequi', 'descuento': '1000',
        })
        datos = respuesta.json()
        self.assertEqual(datos['total'], 9000.0)
        self.assertEqual(datos['cambio'], 0.0)
        self.assertTrue(datos['avisos'])
        self.limon.refresh_from_db()
        self.assertEqual(self.limon.estado, 'Agotado')

    def test_rechaza_datos_invalidos(self):
        casos = [
            {'items': []},
            {'items': [{'id': 999999, 'cantidad': 1}]},
            {'items': [{'id': self.mango.pk, 'cantidad': 0}]},
            {'items': [{'id': self.mango.pk, 'cantidad': 'NaN'}]},
            {'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Bitcoin'},
            {'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Efectivo', 'recibido': '100'},
        ]
        for datos in casos:
            with self.subTest(datos=datos):
                self.assertEqual(self.post_json('op_caja_venta', datos).status_code, 400)
        self.assertEqual(Venta.objects.count(), 0)
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('10'))

    def test_json_malformado(self):
        respuesta = self.client.post(reverse('op_caja_venta'), data='{no', content_type='application/json')
        self.assertEqual(respuesta.status_code, 400)


class PedidosTiendaTests(OperacionBase):
    def _pedido_web(self):
        venta = Venta.objects.create(id_usuario_cajero=self.admin, origen_venta='WhatsApp', estado_venta='Pendiente',
                                     subtotal=Decimal('7000'), total_neto=Decimal('7000'))
        DetalleVenta.objects.create(venta=venta, producto=self.mango, cantidad=Decimal('2'),
                                    precio_unitario=Decimal('3500'), costo_unitario=Decimal('2000'))
        return venta

    def test_hoy_lista_los_pedidos_de_la_tienda(self):
        venta = self._pedido_web()
        datos = self.client.get(reverse('op_hoy')).json()
        self.assertEqual([p['id_venta'] for p in datos['pedidos_tienda']], [venta.pk])
        self.assertEqual(datos['pedidos_tienda'][0]['lineas'][0]['nombre'], 'Mango OP')
        self.assertEqual(len(datos['por_hora']['hoy']), 24)
        self.assertFalse(datos['es_admin'])

    def test_confirmar_descuenta_y_anular_devuelve_el_stock(self):
        venta = self._pedido_web()
        respuesta = self.post_json('op_venta_estado', {'estado': 'Completada'}, args=[venta.pk])
        self.assertEqual(respuesta.json()['venta']['estado'], 'Completada')
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('8'))
        venta.refresh_from_db()
        self.assertEqual(venta.id_usuario_cajero, self.cajero)

        self.post_json('op_venta_estado', {'estado': 'Anulada'}, args=[venta.pk])
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('10'))

    def test_estado_invalido_y_detalle(self):
        venta = self._pedido_web()
        self.assertEqual(self.post_json('op_venta_estado', {'estado': 'Regalada'}, args=[venta.pk]).status_code, 400)
        detalle = self.client.get(reverse('op_venta_detalle', args=[venta.pk])).json()
        self.assertEqual(detalle['venta']['codigo'], f'VTA-{venta.pk}')
        self.assertEqual(self.client.get(reverse('op_venta_detalle', args=[999999])).status_code, 404)


class InventarioRapidoTests(OperacionBase):
    def test_sumar_restar_y_fijar_stock_ajustan_el_estado(self):
        url = 'op_producto_stock'
        self.post_json(url, {'modo': 'restar', 'cantidad': '20'}, args=[self.mango.pk])
        self.mango.refresh_from_db()
        self.assertEqual((self.mango.stock_actual, self.mango.estado), (Decimal('0'), 'Agotado'))

        self.post_json(url, {'modo': 'sumar', 'cantidad': '2,5'}, args=[self.mango.pk])
        self.mango.refresh_from_db()
        self.assertEqual((self.mango.stock_actual, self.mango.estado), (Decimal('2.5'), 'Disponible'))

        respuesta = self.post_json(url, {'modo': 'fijar', 'cantidad': '7'}, args=[self.mango.pk])
        self.assertEqual(respuesta.json()['producto']['stock_actual'], 7.0)

    def test_stock_invalido(self):
        for datos in ({'modo': 'sumar', 'cantidad': '-1'}, {'modo': 'sumar', 'cantidad': '0'},
                      {'modo': 'borrar', 'cantidad': '1'}, {'modo': 'fijar', 'cantidad': 'abc'}):
            with self.subTest(datos=datos):
                self.assertEqual(self.post_json('op_producto_stock', datos, args=[self.mango.pk]).status_code, 400)

    def test_oferta_solo_con_precio_de_oferta_valido(self):
        self.assertEqual(self.post_json('op_producto_rapido', {'accion': 'oferta_on'}, args=[self.mango.pk]).status_code, 400)
        respuesta = self.post_json('op_producto_rapido', {'accion': 'oferta_on'}, args=[self.limon.pk])
        self.assertTrue(respuesta.json()['producto']['oferta_vigente'])
        self.assertEqual(respuesta.json()['producto']['precio_efectivo'], 1500.0)
        self.post_json('op_producto_rapido', {'accion': 'oferta_off'}, args=[self.limon.pk])
        self.limon.refresh_from_db()
        self.assertFalse(self.limon.en_oferta)

    def test_agotado_y_disponible(self):
        self.post_json('op_producto_rapido', {'accion': 'agotado'}, args=[self.mango.pk])
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.estado, 'Agotado')
        self.post_json('op_producto_rapido', {'accion': 'disponible'}, args=[self.mango.pk])
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.estado, 'Disponible')
        self.mango.stock_actual = 0
        self.mango.save()
        self.assertEqual(self.post_json('op_producto_rapido', {'accion': 'disponible'}, args=[self.mango.pk]).status_code, 400)


class ImpresionTests(OperacionBase):
    def test_habladores_de_los_productos_elegidos(self):
        respuesta = self.client.get(reverse('op_habladores') + f'?ids={self.mango.pk},{self.limon.pk},x')
        self.assertContains(respuesta, 'Mango OP')
        self.assertContains(respuesta, 'Limón OP')
        self.assertContains(respuesta, '$3.500')

    def test_habladores_de_precios_que_cambiaron(self):
        self.mango.precio_venta_anterior = Decimal('3000')
        self.mango.save()
        respuesta = self.client.get(reverse('op_habladores') + '?cambio=1')
        self.assertContains(respuesta, 'Mango OP')
        self.assertNotContains(respuesta, 'Limón OP')

    def test_cierre_del_dia_suma_solo_las_completadas(self):
        self.post_json('op_caja_venta', {'items': [{'id': self.mango.pk, 'cantidad': 2}], 'medio_pago': 'Nequi'})
        self.post_json('op_caja_venta', {'items': [{'id': self.limon.pk, 'cantidad': 1}], 'medio_pago': 'Efectivo'})
        Venta.objects.create(id_usuario_cajero=self.admin, origen_venta='WhatsApp', estado_venta='Anulada', subtotal=Decimal('99000'),
                             total_neto=Decimal('99000'))
        respuesta = self.client.get(reverse('op_cierre'))
        self.assertEqual(respuesta.context['total'], Decimal('9000'))
        self.assertEqual(respuesta.context['num_ventas'], 2)
        self.assertEqual(respuesta.context['ganancia'], Decimal('4000'))
        self.assertEqual(len(respuesta.context['anuladas']), 1)
        self.assertContains(respuesta, 'Nequi')
        self.assertContains(respuesta, '$9.000')
        self.assertEqual(self.client.get(reverse('op_cierre') + '?fecha=no-es-fecha').status_code, 200)
