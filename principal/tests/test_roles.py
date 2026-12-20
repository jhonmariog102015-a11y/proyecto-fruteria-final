"""
Hallazgo 3: qué puede hacer cada rol del personal.

| Acción                                              | Administrador | Bodeguero | Cajero |
|-----------------------------------------------------|---------------|-----------|--------|
| Cobrar en caja y crear ventas (descuento ≤ 10 %)    | sí (sin tope) | sí        | sí     |
| Editar, anular o eliminar ventas                    | sí            | no        | no     |
| Crear o editar productos y categorías (precio/costo)| sí            | no        | no     |
| Bodega: ver y mover (entradas, mermas, conteos, lotes) | sí         | sí        | no     |
| Pedidos a proveedor, recibir mercancía, proveedores | sí            | sí        | no     |
| Ver panel, inventario, ventas y cierre del día      | sí            | sí        | sí     |

Cifras de dinero (permisos.nivel_finanzas): el administrador ve todo; el bodeguero, los costos de
compra pero no ganancias ni márgenes; el cajero, solo precios de venta y lo vendido.
"""

import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from principal.models import Categoria, PedidoProveedor, PerfilUsuario, Producto, Proveedor, Venta


class PermisosPorRolTests(TestCase):
    def setUp(self):
        self.usuarios = {}
        for rol in ('admin', 'bodeguero', 'cajero'):
            u = get_user_model().objects.create_user(f'{rol}_rol', password='x', is_staff=True)
            PerfilUsuario.objects.update_or_create(usuario=u, defaults={'rol': rol})
            self.usuarios[rol] = get_user_model().objects.get(pk=u.pk)
        self.cat = Categoria.objects.create(nombre='Frutas')
        self.prod = Producto.objects.create(categoria=self.cat, nombre='Pera', costo_compra=Decimal('1000'),
                                            precio_venta_unitario=Decimal('2000'), stock_actual=Decimal('10'))
        self.venta = Venta.objects.create(id_usuario_cajero=self.usuarios['admin'], subtotal=Decimal('2000'),
                                          total_neto=Decimal('2000'), estado_venta='Completada')

    def _como(self, rol):
        self.client.force_login(self.usuarios[rol])

    def _json(self, nombre, datos, *args):
        return self.client.post(reverse(nombre, args=args), json.dumps(datos), content_type='application/json')

    def test_solo_admin_edita_o_anula_ventas(self):
        for rol in ('cajero', 'bodeguero'):
            self._como(rol)
            self.client.post(reverse('dashboard_editar_venta', args=[self.venta.pk]), {
                'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Anulada',
                'subtotal': '2000', 'descuento': '2000'})
            self.venta.refresh_from_db()
            self.assertEqual((self.venta.estado_venta, self.venta.total_neto), ('Completada', Decimal('2000.00')))
        self._como('admin')
        self.client.post(reverse('dashboard_editar_venta', args=[self.venta.pk]), {
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Anulada',
            'subtotal': '2000', 'descuento': '0'})
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.estado_venta, 'Anulada')

    def test_cajero_crea_ventas_con_descuento_limitado(self):
        self._como('cajero')
        datos = {'items_json': json.dumps([{'id': self.prod.pk, 'cantidad': '1'}]), 'origen_venta': 'Tienda Física',
                 'medio_pago': 'Efectivo', 'estado_venta': 'Completada', 'subtotal': '0'}
        self.client.post(reverse('dashboard_crear_venta'), {**datos, 'descuento': '500'})
        self.assertEqual(Venta.objects.count(), 1)  # 25 %: rechazada
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('10.000'))
        self.client.post(reverse('dashboard_crear_venta'), {**datos, 'descuento': '200'})
        self.assertEqual(Venta.objects.count(), 2)

    def test_solo_admin_cambia_productos_y_categorias(self):
        for rol in ('cajero', 'bodeguero'):
            self._como(rol)
            self.client.post(reverse('dashboard_editar_producto', args=[self.prod.pk]), {
                'nombre': 'Pera', 'categoria_id': self.cat.pk, 'costo_compra': '1', 'precio_venta_unitario': '1',
                'stock_actual': '10', 'stock_minimo': '0', 'unidad_medida': 'kg', 'estado': 'Disponible'})
            self.client.post(reverse('principal:producto_editar', args=[self.prod.pk]), {'precio_venta_unitario': '1'})
            self.client.post(reverse('dashboard_crear_producto'), {'nombre': 'Nuevo', 'categoria_id': self.cat.pk})
            self.client.post(reverse('principal:producto_crear'), {'nombre': 'Nuevo2'})
            self.client.post(reverse('dashboard_crear_categoria'), {'nombre': 'Otra'})
            self.client.post(reverse('principal:categoria_crear'), {'nombre': 'Otra2'})
            self.client.post(reverse('principal:categoria_editar', args=[self.cat.pk]), {'nombre': 'Cambio'})
        self.prod.refresh_from_db()
        self.cat.refresh_from_db()
        self.assertEqual((self.prod.precio_venta_unitario, self.prod.costo_compra), (Decimal('2000.00'), Decimal('1000.00')))
        self.assertEqual(Producto.objects.count(), 1)
        self.assertEqual(list(Categoria.objects.values_list('nombre', flat=True)), ['Frutas'])

    def test_bodega_es_de_admin_y_bodeguero(self):
        self._como('cajero')
        r = self._json('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '5'})
        self.assertEqual(r.status_code, 403)
        self.assertIn('bodega', r.json()['error'])
        for nombre in ('bodega_merma', 'bodega_conteo'):
            self.assertEqual(self._json(nombre, {'producto': self.prod.pk, 'cantidad': '1', 'motivo': 'danado'}).status_code, 403)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('10.000'))
        # Tampoco la consulta (lleva costos y valor de los lotes).
        self.assertEqual(self.client.get(reverse('bodega_vencimientos'), HTTP_ACCEPT='application/json').status_code, 403)
        self._como('bodeguero')
        self.assertEqual(self._json('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '5'}).status_code, 200)

    PROVEEDOR = {'razon_social': 'Finca nueva', 'nit_rut': '800555444-2', 'contacto_nombre': 'Mariana',
                 'telefono': '3157894561', 'email': 'finca@frutales.co', 'calificacion_estrellas': '4.9', 'estado': 'Activo'}

    def test_proveedores_y_pedidos_son_de_admin_y_bodeguero(self):
        self._como('cajero')
        self.client.post(reverse('dashboard_crear_proveedor'), self.PROVEEDOR)
        self.assertFalse(Proveedor.objects.filter(razon_social='Finca nueva').exists())
        self._como('bodeguero')
        self.client.post(reverse('dashboard_crear_proveedor'), self.PROVEEDOR)
        self.assertTrue(Proveedor.objects.filter(razon_social='Finca nueva').exists())


class CierreDeParcialesTests(PermisosPorRolTests):
    """Lo que la segunda revisión encontró a medias en los hallazgos 1, 3, 4 y 7."""

    def _pedido(self, **extra):
        datos = {'producto_id': str(self.prod.pk), 'proveedor_id': str(self.prov.pk), 'cant_nobsa': '1',
                 'costo_bulto': '30000'}
        datos.update(extra)
        return self.client.post(reverse('dashboard_guardar_pedido_proveedor'), datos)

    def setUp(self):
        super().setUp()
        self.prov = Proveedor.objects.create(razon_social='Finca', nit_rut='77')

    def test_1_copias_de_seguridad_solo_superusuario(self):
        self._como('admin')
        r = self.client.post(reverse('dashboard_respaldo_descargar'), {'clave': 'clave-de-respaldo-segura'})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn('attachment', r.get('Content-Disposition', ''))
        self.assertEqual(self.client.post(reverse('dashboard_respaldo_restaurar'), {}).status_code, 302)
        self.assertNotContains(self.client.get(reverse('dashboard')), 'id="seccion-respaldos"')

    def test_3_bodeguero_no_cambia_el_precio_de_venta_por_pedido(self):
        self._como('bodeguero')
        self.assertNotContains(self.client.get(reverse('dashboard')), 'name="actualizar_precio_venta"')
        self._pedido(actualizar_precio_venta='on', confirmar_recepcion_stock='on', costo_bulto='90000')
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.precio_venta_unitario, Decimal('2000.00'))

    def test_4_cajero_no_ve_pagos_ni_datos_del_pedido(self):
        self._como('admin')
        self._pedido(costo_bulto='1234567', monto_abonado='500')
        self._como('cajero')
        panel = self.client.get(reverse('dashboard'))
        for texto in ('A pagar este mercado', 'data-costo-bulto', 'data-monto-abonado', 'abrirModalEditarPedidoProveedor(this)'):
            self.assertNotContains(panel, texto)

    def test_7_pedido_con_valores_absurdos_se_rechaza_y_el_panel_sigue(self):
        self._como('bodeguero')
        for campo in ('costo_bulto', 'monto_abonado', 'pago_mercado_anterior', 'cant_nobsa', 'cantidad_recibida'):
            self._pedido(**{campo: '1e15'})
        self.assertFalse(PedidoProveedor.objects.exists())
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('api_estado_tiempo_real')).status_code, 200)

    def test_7_venta_con_cantidad_absurda_y_fecha_numerica(self):
        self._como('cajero')
        r = self.client.post(reverse('dashboard_crear_venta'), {
            'items_json': json.dumps([{'id': self.prod.pk, 'cantidad': '1e15'}]), 'origen_venta': 'Tienda Física',
            'medio_pago': 'Efectivo', 'estado_venta': 'Completada', 'subtotal': '0', 'descuento': '0'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Venta.objects.count(), 1)
        self._como('bodeguero')
        r = self._json('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '1', 'fecha_vencimiento': 12345})
        self.assertEqual(r.status_code, 400)


class EntradasRarasTests(PermisosPorRolTests):
    """Revisión 2: dígitos Unicode, números enormes, JSON que no es objeto y fórmulas en CSV/Excel."""

    def test_digitos_unicode_y_ids_enormes_no_dan_500(self):
        r = self.client.post(reverse('api_pedido_whatsapp'), json.dumps({'items': [{'id': '²', 'cantidad': 1}]}),
                             content_type='application/json')
        self.assertLess(r.status_code, 500)
        self._como('admin')
        for url in ('/dashboard/op/habladores/?ids=²,' + '9' * 30, '/dashboard/proveedor/orden-pedido/?proveedor=' + '9' * 5000):
            self.assertLess(self.client.get(url).status_code, 500, url[:60])
        for nombre in ('bodega_merma', 'bodega_entrada', 'bodega_conteo'):
            self.assertEqual(self._json(nombre, {'producto': '²', 'cantidad': '1', 'motivo': 'danado'}).status_code, 400)
        r = self.client.post(reverse('dashboard_crear_venta'), {'id_cliente': '9' * 5000, 'origen_venta': 'Tienda Física',
                                                                'medio_pago': 'Efectivo', 'estado_venta': 'Completada',
                                                                'subtotal': '1000', 'descuento': '0'})
        self.assertEqual(r.status_code, 302)

    def test_cantidad_minuscula_y_json_que_no_es_objeto(self):
        from principal.models import LoteProducto
        self._como('admin')
        self.assertEqual(self._json('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '0.0001'}).status_code, 400)
        self.assertEqual(self._json('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '2'}).status_code, 200)
        lote = LoteProducto.objects.get()
        antes = lote.fecha_vencimiento
        r = self.client.post(reverse('bodega_lote_vencimiento', args=[lote.pk]), '[1, 2]', content_type='application/json')
        self.assertEqual(r.status_code, 400)
        lote.refresh_from_db()
        self.assertEqual(lote.fecha_vencimiento, antes)
        self.assertEqual(self._json('bodega_merma', {'producto': self.prod.pk, 'cantidad': '1', 'motivo': 'conteo'}).status_code, 400)

    def test_csv_y_excel_sin_formulas(self):
        from io import BytesIO
        from openpyxl import load_workbook
        Producto.objects.filter(pk=self.prod.pk).update(nombre='=HYPERLINK("http://x","clic")')
        self.venta.detalles.create(producto=self.prod, nombre_producto='=1+1', cantidad=Decimal('1'),
                                   precio_unitario=Decimal('2000'), costo_unitario=Decimal('1000'))
        self._como('admin')
        csv = self.client.get(reverse('dashboard_exportar_inventario_csv')).content.decode('utf-8-sig')
        self.assertIn("'=HYPERLINK", csv)
        self.assertNotIn(';=HYPERLINK', csv)
        libro = load_workbook(BytesIO(self.client.get(reverse('op_cierre_excel')).content))
        celdas = [c.value for fila in libro['Productos'].iter_rows() for c in fila]
        self.assertIn("'=1+1", celdas)
        self.assertNotIn('=1+1', celdas)
