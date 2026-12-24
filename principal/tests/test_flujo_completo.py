"""
Pruebas de punta a punta con productos de prueba:
panel (crear/editar producto y venta) → tienda (catálogo, canasta, pedido) → gráficas y KPIs
(/api/estado-tiempo-real/), más una revisión de todas las páginas del admin de Django.
"""

import json
from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from principal.models import (
    Categoria, Cliente, DetalleVenta, HistorialMercadoProveedor, PedidoProveedor,
    PerfilUsuario, Producto, Proveedor, RegistroLogin, Venta,
)


class FlujoProductoVentaGraficasTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('admin_qa', 'admin.qa@fruteria.co', 'ClaveSegura-2026')
        self.client.force_login(self.admin)
        self.categoria = Categoria.objects.create(nombre='Tropicales QA')

    # ------------------------------------------------------------------ utilidades
    def _api_panel(self):
        respuesta = self.client.get(reverse('api_estado_tiempo_real'))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()

    def _crear_producto_en_panel(self, nombre='Mango QA', costo='2000', precio='3500', stock='20', **extra):
        datos = {
            'nombre': nombre, 'categoria_id': self.categoria.id_categoria, 'tipo_item': 'P',
            'costo_compra': costo, 'precio_venta_unitario': precio, 'stock_actual': stock,
            'stock_minimo': '2', 'unidad_medida': 'kg', 'estado': 'Disponible', 'icono_emoji': '',
        }
        datos.update(extra)
        respuesta = self.client.post(reverse('dashboard_crear_producto'), datos)
        self.assertRedirects(respuesta, '/dashboard/#inventario', fetch_redirect_response=False)
        return Producto.objects.get(nombre=nombre)

    def _pedido_cliente_anonimo(self, producto, cantidad):
        cliente = Client(enforce_csrf_checks=True)
        cliente.get(reverse('catalogo_frutas'))
        respuesta = cliente.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({'items': [{'id': producto.pk, 'cantidad': cantidad}], 'finalizar': True}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=cliente.cookies['csrftoken'].value,
        )
        self.assertEqual(respuesta.status_code, 201)
        return Venta.objects.get(pk=respuesta.json()['id_venta'])

    def _completar_venta_en_panel(self, venta, medio='Transferencia'):
        respuesta = self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), {
            'origen_venta': venta.origen_venta, 'medio_pago': medio, 'estado_venta': 'Completada',
            'subtotal': str(venta.subtotal), 'descuento': '0',
        })
        self.assertRedirects(respuesta, '/dashboard/#ventas', fetch_redirect_response=False)
        venta.refresh_from_db()
        return venta

    @staticmethod
    def _top(api, periodo, nombre):
        return next((p for p in api['top_productos'][periodo] if p['nombre'] == nombre), None)

    @staticmethod
    def _medio(api, periodo, medio):
        return next((m for m in api['medios_pago'][periodo] if m['medio'] == medio), None)

    # ------------------------------------------------------------------ flujo principal
    def test_producto_del_panel_se_vende_en_la_tienda_y_actualiza_graficas(self):
        mango = self._crear_producto_en_panel()

        # 1. La tienda lo muestra con su precio y la API pública lo publica disponible.
        catalogo = self.client.get(reverse('catalogo_frutas')).content.decode()
        self.assertIn('data-nombre="Mango QA"', catalogo)
        self.assertIn('$3.500', catalogo)
        publico = {p['nombre']: p for p in self.client.get(reverse('api_catalogo_tiempo_real')).json()['productos_resumen']}
        self.assertEqual(publico['Mango QA']['precio_efectivo'], 3500.0)
        self.assertFalse(publico['Mango QA']['agotado'])

        antes = self._api_panel()
        ingresos_hoy = antes['periodos_comparados']['dia']['ingresos']

        # 2. Un visitante pide 3 kg por WhatsApp: queda pendiente, sin sumar ingresos ni stock.
        venta = self._pedido_cliente_anonimo(mango, 3)
        self.assertEqual(venta.estado_venta, 'Pendiente')
        self.assertEqual(venta.total_neto, Decimal('10500.00'))
        pendiente = self._api_panel()
        self.assertNotEqual(pendiente['version'], antes['version'])
        self.assertEqual(pendiente['pendientes']['ventas_pendientes'], antes['pendientes']['ventas_pendientes'] + 1)
        self.assertEqual(pendiente['periodos_comparados']['dia']['ingresos'], ingresos_hoy)
        mango.refresh_from_db()
        self.assertEqual(mango.stock_actual, Decimal('20.000'))

        # 3. El cajero la completa en el panel: baja el stock y se actualizan KPIs y gráficas.
        self._completar_venta_en_panel(venta)
        mango.refresh_from_db()
        self.assertEqual(mango.stock_actual, Decimal('17.000'))

        despues = self._api_panel()
        self.assertNotEqual(despues['version'], pendiente['version'])
        dia = despues['periodos_comparados']['dia']
        self.assertEqual(dia['ingresos'], ingresos_hoy + 10500.0)
        self.assertEqual(despues['pendientes']['ventas_pendientes'], antes['pendientes']['ventas_pendientes'])
        # Gráfica "Ventas y ganancia — últimos 30 días": la barra de hoy sube 10.500
        self.assertEqual(despues['serie_30_dias'][-1]['ingresos'] - antes['serie_30_dias'][-1]['ingresos'], 10500.0)
        # Gráfica "Productos que más ganancia dejan": ganancia real = 10.500 - 3 × 2.000
        top = self._top(despues, 'dia', 'Mango QA')
        self.assertIsNotNone(top)
        self.assertEqual(top['ganancia'], 4500.0)
        self.assertEqual(top['cantidad'], 3.0)
        self.assertFalse(despues['top_productos_es_estimado'])
        # Gráfica "Cómo pagan": Transferencia suma la venta
        self.assertEqual(self._medio(despues, 'dia', 'Transferencia Bancaria')['ingresos'], 10500.0)
        # Inventario: el valor en bodega baja 3 × 2.000
        self.assertEqual(
            antes['resumen_kpis']['inversion_total'] - despues['resumen_kpis']['inversion_total'], 6000.0
        )

        # 4. Anularla devuelve el stock y la saca de las gráficas.
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), {
            'origen_venta': 'WhatsApp', 'medio_pago': 'Transferencia', 'estado_venta': 'Anulada',
            'subtotal': '10500', 'descuento': '0',
        })
        mango.refresh_from_db()
        self.assertEqual(mango.stock_actual, Decimal('20.000'))
        anulada = self._api_panel()
        self.assertEqual(anulada['periodos_comparados']['dia']['ingresos'], ingresos_hoy)
        self.assertIsNone(self._top(anulada, 'dia', 'Mango QA'))

    def test_venta_registrada_en_el_panel_con_productos(self):
        papaya = self._crear_producto_en_panel(nombre='Papaya QA', costo='1500', precio='2500', stock='10')
        antes = self._api_panel()
        respuesta = self.client.post(reverse('dashboard_crear_venta'), {
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Completada',
            'subtotal': '5000', 'descuento': '500',
            'items_json': json.dumps([{'id': papaya.pk, 'cantidad': 2, 'precio': 2500}]),
        })
        self.assertRedirects(respuesta, '/dashboard/#ventas', fetch_redirect_response=False)
        venta = Venta.objects.latest('id_venta')
        self.assertEqual(venta.total_neto, Decimal('4500.00'))
        papaya.refresh_from_db()
        self.assertEqual(papaya.stock_actual, Decimal('8.000'))

        api = self._api_panel()
        self.assertEqual(api['periodos_comparados']['dia']['ingresos'] - antes['periodos_comparados']['dia']['ingresos'], 4500.0)
        self.assertEqual(api['periodos_comparados']['dia']['ventas'] - antes['periodos_comparados']['dia']['ventas'], 1)
        self.assertEqual(self._medio(api, 'dia', 'Efectivo')['ingresos'], 4500.0)
        self.assertEqual(self._top(api, 'mes', 'Papaya QA')['ganancia'], 1500.0)  # 4.500 - 2 × 1.500

        # Recibo, CSV y tabla de ventas del panel muestran la venta
        self.assertContains(self.client.get(reverse('dashboard_recibo_venta', args=[venta.pk])), f'VTA-{venta.pk}')
        csv = self.client.get(reverse('dashboard_exportar_ventas_csv')).content.decode('utf-8')
        self.assertIn(str(venta.pk), csv)
        self.assertTrue(any(v['id_venta'] == venta.pk for v in api['ventas']))

        # Eliminar la venta devuelve el stock y la quita de la API
        self.client.post(reverse('dashboard_eliminar_venta', args=[venta.pk]))
        papaya.refresh_from_db()
        self.assertEqual(papaya.stock_actual, Decimal('10.000'))
        self.assertFalse(any(v['id_venta'] == venta.pk for v in self._api_panel()['ventas']))

    def test_cambios_de_precio_oferta_y_agotado_llegan_a_la_tienda(self):
        pina = self._crear_producto_en_panel(nombre='Piña QA', costo='3000', precio='5000', stock='2')
        editar = {
            'nombre': 'Piña QA', 'categoria_id': self.categoria.id_categoria, 'tipo_item': 'P',
            'costo_compra': '3000', 'precio_venta_unitario': '6000', 'stock_actual': '2',
            'stock_minimo': '2', 'unidad_medida': 'und', 'estado': 'Disponible', 'icono_emoji': '',
        }
        self.client.post(reverse('dashboard_editar_producto', args=[pina.pk]), editar)
        self.assertContains(self.client.get(reverse('catalogo_frutas')), '$6.000')

        # Oferta: aparece en el filtro de ofertas con su descuento real
        self.client.post(reverse('dashboard_editar_producto', args=[pina.pk]),
                         {**editar, 'en_oferta': 'on', 'precio_oferta': '4500'})
        html = self.client.get(reverse('catalogo_frutas')).content.decode()
        self.assertIn('-25%', html)
        self.assertIn('tropicales-qa ofertas', html)
        publico = {p['nombre']: p for p in self.client.get(reverse('api_catalogo_tiempo_real')).json()['productos_resumen']}
        self.assertTrue(publico['Piña QA']['en_oferta'])
        self.assertEqual(publico['Piña QA']['precio_efectivo'], 4500.0)

        # Se vende todo el stock: queda agotado en la tienda y ya no entra a un pedido
        venta = self._pedido_cliente_anonimo(pina, 2)
        self._completar_venta_en_panel(venta, medio='Efectivo')
        pina.refresh_from_db()
        self.assertEqual(pina.estado, 'Agotado')
        html = self.client.get(reverse('catalogo_frutas')).content.decode()
        self.assertIn('Piña QA agotado', html)
        self.assertTrue(
            {p['nombre']: p for p in self.client.get(reverse('api_catalogo_tiempo_real')).json()['productos_resumen']}['Piña QA']['agotado']
        )
        otro = Client()
        resp = otro.post(reverse('api_pedido_whatsapp'), data=json.dumps({'items': [{'id': pina.pk, 'cantidad': 1}]}),
                         content_type='application/json')
        self.assertEqual(resp.status_code, 400)  # sin productos válidos no se crea el pedido

        # El panel lo cuenta en "Agotados"
        self.assertGreaterEqual(self._api_panel()['resumen_kpis']['total_agotados'], 1)

    def test_eliminar_producto_y_categoria_desde_el_panel(self):
        guayaba = self._crear_producto_en_panel(nombre='Guayaba QA')
        venta = self._pedido_cliente_anonimo(guayaba, 1)

        # Con historial de ventas el producto no se borra (se conserva la contabilidad)
        self.client.post(reverse('dashboard_eliminar_producto', args=[guayaba.pk]))
        self.assertTrue(Producto.objects.filter(pk=guayaba.pk).exists())

        self.client.post(reverse('dashboard_eliminar_venta', args=[venta.pk]))
        self.client.post(reverse('dashboard_eliminar_producto', args=[guayaba.pk]))
        self.assertFalse(Producto.objects.filter(pk=guayaba.pk).exists())
        self.assertNotContains(self.client.get(reverse('catalogo_frutas')), 'data-nombre="Guayaba QA"')
        self.assertFalse(any(p['nombre'] == 'Guayaba QA' for p in self._api_panel()['productos_resumen']))

        self.client.post(reverse('dashboard_eliminar_categoria', args=[self.categoria.pk]))
        self.assertFalse(Categoria.objects.filter(pk=self.categoria.pk).exists())

    def test_secciones_y_exportaciones_del_panel_responden(self):
        self._crear_producto_en_panel(nombre='Lulo QA')
        panel = self.client.get(reverse('dashboard'))
        self.assertEqual(panel.status_code, 200)
        for seccion in ('seccion-resumen', 'seccion-inventario', 'seccion-ventas', 'seccion-proveedores', 'seccion-usuarios'):
            self.assertContains(panel, f'id="{seccion}"')
        self.assertContains(panel, 'Lulo QA')
        inventario_csv = self.client.get(reverse('dashboard_exportar_inventario_csv'))
        self.assertEqual(inventario_csv.status_code, 200)
        self.assertIn('Lulo QA', inventario_csv.content.decode('utf-8'))
        self.assertEqual(self.client.get(reverse('dashboard_orden_pedido')).status_code, 200)


class AdminDjangoTests(TestCase):
    """Todas las páginas del admin de Django (lista, búsqueda, agregar y editar) cargan sin errores."""

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('super_qa', 'super.qa@fruteria.co', 'ClaveSegura-2026')
        self.client.force_login(self.admin)
        cat = Categoria.objects.create(nombre='Cítricos QA')
        prov = Proveedor.objects.create(razon_social='Finca QA', telefono='3001112233')
        prod = Producto.objects.create(
            nombre='Naranja QA', categoria=cat, proveedor=prov, costo_compra=Decimal('800'),
            precio_venta_unitario=Decimal('1500'), stock_actual=Decimal('30'),
        )
        venta = Venta.objects.create(
            id_usuario_cajero=self.admin, subtotal=Decimal('3000'), descuento=Decimal('0'),
            total_neto=Decimal('3000'), estado_venta='Completada',
        )
        DetalleVenta.objects.create(venta=venta, producto=prod, nombre_producto=prod.nombre,
                                    cantidad=Decimal('2'), precio_unitario=Decimal('1500'),
                                    costo_unitario=Decimal('800'))
        PedidoProveedor.objects.create(producto=prod, proveedor=prov)
        HistorialMercadoProveedor.objects.create(proveedor=prov, producto=prod)
        Cliente.objects.create()
        RegistroLogin.objects.create(usuario=self.admin, identificador=self.admin.username, estado=RegistroLogin.ESTADOS_LOGIN[0][0])
        PerfilUsuario.objects.get_or_create(usuario=self.admin)

    def test_todas_las_paginas_del_admin_cargan(self):
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)
        for modelo, modelo_admin in admin.site._registry.items():
            meta = modelo._meta
            nombre = f'admin:{meta.app_label}_{meta.model_name}'
            with self.subTest(modelo=meta.model_name):
                self.assertEqual(self.client.get(reverse(f'{nombre}_changelist')).status_code, 200)
                self.assertEqual(self.client.get(reverse(f'{nombre}_changelist'), {'q': 'QA'}).status_code, 200)
                if modelo_admin.has_add_permission(self._peticion()):
                    self.assertEqual(self.client.get(reverse(f'{nombre}_add')).status_code, 200)
                objeto = modelo.objects.first()
                if objeto is not None:
                    self.assertEqual(self.client.get(reverse(f'{nombre}_change', args=[objeto.pk])).status_code, 200)

    def _peticion(self):
        from django.test import RequestFactory
        peticion = RequestFactory().get('/admin/')
        peticion.user = self.admin
        return peticion
