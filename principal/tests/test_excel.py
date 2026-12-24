"""Integración con el libro de Excel de precios y pedidos."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.models import Categoria, DetalleVenta, PedidoProveedor, Producto, Proveedor, Venta


class ExcelMacroWebIntegrationTestCase(TestCase):
    """
    Pruebas integrales de las 8 hojas del libro 'precios_(2).xlsm' implementadas en la web:
    1. DATOS (código, proveedor, línea P/G/E y filtro de insumos internos).
    2. PEDIDO - PAGOS - PRECIOS + Macro Sub FILTRAR() + Respaldo PRECIO BASE.
    3. Orden pedido (vista imprimible y WhatsApp).
    4. Formato Pedidos (Ped vs Recb con suma automática de stock en #inventario).
    5. PEDIDO GRANOS (línea G sin merma).
    6. Hoja4 (comparativo entre mercados anterior y actual).
    7. RESUMEN PAGOS (consolidación por proveedor).
    8. Hoja3 (redondeo comercial a múltiplos de $100 COP).
    """

    def setUp(self):
        from django.contrib.auth import get_user_model
        from principal.models import Proveedor, PedidoProveedor
        User = get_user_model()
        self.admin = User.objects.create_user(
            username='admin_excel',
            password='password123',
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username='admin_excel', password='password123')
        self.cat = Categoria.objects.create(nombre='Cítricos')
        self.prov = Proveedor.objects.create(
            razon_social='Raúl (Finca Cítricos)',
            nit_rut='900111222-3',
            telefono='3112345678',
            estado='Activo',
        )
        self.PedidoProveedor = PedidoProveedor

    def test_formula_merma_y_redondeo_comercial_hoja3(self):
        """Verifica que el costo unitario descuente la merma y redondee el precio al múltiplo de $100."""
        prod = Producto.objects.create(
            codigo='105',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Naranja Tangelo',
            categoria=self.cat,
            costo_bulto=Decimal('85000.00'),
            medida_bulto=Decimal('25.00'),
            merma_kg=Decimal('2.00'),
            factor_utilidad=Decimal('1.35'),
            redondeo_comercial=True,
            costo_compra=Decimal('3695.65'),
            precio_venta_unitario=Decimal('5000.00'),
            stock_actual=Decimal('20.000'),
        )
        # 25 - 2 = 23 unidades útiles
        self.assertEqual(prod.unidades_utiles_bulto, Decimal('23.00'))
        # 85000 / 23 = 3695.65 -> * 1.35 = 4989.13 -> redondeado a múltiplo de $100 = 5000
        self.assertEqual(prod.precio_venta_sugerido_hoja3, Decimal('5000.00'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('3241')), Decimal('3200'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('3250')), Decimal('3300'))

    def test_insumos_empaques_tipo_e_ocultos_en_tienda_publica(self):
        """Verifica que los ítems categoría E (Bolsas/Empaques de Hoja DATOS) no se exhiban al cliente."""
        prod_fruver = Producto.objects.create(
            codigo='101',
            tipo_item='P',
            nombre='Limón Tahití Visible',
            categoria=self.cat,
            costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('3200.00'),
            stock_actual=Decimal('30.000'),
        )
        prod_bolsa = Producto.objects.create(
            codigo='901',
            tipo_item='E',
            nombre='Bolsa T-25 Interna',
            categoria=self.cat,
            costo_compra=Decimal('8000.00'),
            precio_venta_unitario=Decimal('9000.00'),
            stock_actual=Decimal('10.000'),
        )
        self.assertTrue(prod_fruver.visible_en_tienda)
        self.assertFalse(prod_bolsa.visible_en_tienda)

        resp_catalogo = self.client.get(reverse('catalogo_frutas'))
        self.assertContains(resp_catalogo, 'Limón Tahití Visible')
        self.assertNotContains(resp_catalogo, 'Bolsa T-25 Interna')

    def test_respaldo_precio_base_cuando_costo_bulto_es_cero(self):
        """Verifica que si costo_bulto se envía en 0, se conserve el costo_bulto base anterior."""
        prod = Producto.objects.create(
            codigo='102',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Mandarina Arrayana',
            categoria=self.cat,
            costo_bulto=Decimal('75000.00'),
            medida_bulto=Decimal('22.00'),
            merma_kg=Decimal('2.00'),
            factor_utilidad=Decimal('1.35'),
            costo_compra=Decimal('3750.00'),
            precio_venta_unitario=Decimal('5100.00'),
            stock_actual=Decimal('40.000'),
        )
        resp = self.client.post(reverse('dashboard_editar_producto', args=[prod.id_producto]), {
            'nombre': 'Mandarina Arrayana',
            'categoria_id': self.cat.id_categoria,
            'proveedor_id': self.prov.id_proveedor,
            'codigo': '102',
            'tipo_item': 'P',
            'costo_bulto': '0',  # No se compró hoy: debe conservar $75,000
            'medida_bulto': '22',
            'merma_kg': '2',
            'factor_utilidad': '1.35',
            'costo_compra': '3750',
            'precio_venta_unitario': '5100',
            'stock_actual': '40',
            'stock_minimo': '5',
            'unidad_medida': 'kg',
            'estado': 'Disponible',
        })
        self.assertRedirects(resp, '/dashboard/#inventario', fetch_redirect_response=False)
        prod.refresh_from_db()
        self.assertEqual(prod.costo_bulto, Decimal('75000.00'))

    def test_pedido_sedes_recepcion_ped_vs_recb_y_macro_limpiar(self):
        """Verifica el registro por sedes, chequeo Ped vs Recb sumando stock y Macro de limpieza."""
        prod = Producto.objects.create(
            codigo='103',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Piña Gold',
            categoria=self.cat,
            costo_bulto=Decimal('70000.00'),
            medida_bulto=Decimal('20.00'),
            merma_kg=Decimal('2.00'),  # 18 unidades útiles por bulto
            factor_utilidad=Decimal('1.35'),
            costo_compra=Decimal('3888.89'),
            precio_venta_unitario=Decimal('5300.00'),
            stock_actual=Decimal('10.000'),
        )
        # 1. Crear pedido por sedes (Tib=2, Nob=1, La14=1 -> Total Ped = 4 bultos)
        resp_crear = self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_producto': prod.id_producto,
            'id_proveedor': self.prov.id_proveedor,
            'cant_tibasosa': '2',
            'cant_nobsa': '1',
            'cant_fira': '0',
            'cant_aquitania': '0',
            'cant_la14': '1',
            'cant_la18': '0',
            'cantidad_recibida': '0',
            'costo_bulto': '72000',
            'pago_mercado_anterior': '210000',
            'estado_pago': 'Pendiente',
        })
        self.assertRedirects(resp_crear, '/dashboard/#proveedores')
        pedido = self.PedidoProveedor.objects.get(producto=prod)
        self.assertEqual(pedido.cantidad_pedida, Decimal('4.00'))
        self.assertEqual(pedido.requerido, 'SI')
        self.assertEqual(pedido.total_liquidacion, Decimal('288000.00'))

        # 2. Confirmar recepción física (Recb = 4 bultos -> +72 unidades útiles al stock)
        resp_recb = self.client.post(
            reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.id_pedido]),
            {'cantidad_recibida': '4'}
        )
        self.assertRedirects(resp_recb, '/dashboard/#proveedores')
        pedido.refresh_from_db()
        prod.refresh_from_db()
        self.assertTrue(pedido.recibido_confirmado)
        # Stock inicial 10 + (4 bultos * 18 útiles) = 82
        self.assertEqual(prod.stock_actual, Decimal('82.000'))

        # 3. Ver Orden de Pedido (Hoja 3)
        resp_orden = self.client.get(reverse('dashboard_orden_pedido'))
        self.assertEqual(resp_orden.status_code, 200)
        self.assertContains(resp_orden, 'Piña Gold')

        # 4. Ejecutar Macro Limpiar Planilla (Nuevo Mercado)
        resp_limpiar = self.client.post(reverse('dashboard_macro_limpiar_pedidos'))
        self.assertRedirects(resp_limpiar, '/dashboard/#proveedores')
        pedido.refresh_from_db()
        self.assertEqual(pedido.cantidad_pedida, Decimal('0.00'))
        self.assertEqual(pedido.requerido, 'NO')
        self.assertEqual(pedido.pago_mercado_anterior, Decimal('288000.00'))

        # Verificar que el ciclo cerrado quedó archivado en HistorialMercadoProveedor
        from principal.models import HistorialMercadoProveedor
        hist = HistorialMercadoProveedor.objects.filter(producto=prod, proveedor=self.prov).first()
        self.assertIsNotNone(hist)
        self.assertEqual(hist.bultos_pedidos, Decimal('4.0'))
        self.assertEqual(hist.bultos_recibidos, Decimal('4.0'))
        self.assertEqual(hist.total_liquidacion, Decimal('288000.00'))

    def test_confirmacion_explicita_precio_venta_en_pedido_proveedor(self):
        """Verifica que cambiar costo_bulto en pedido no altere el precio público sin confirmación explícita."""
        prod = Producto.objects.create(
            codigo='110',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Aguacate Papelillo',
            categoria=self.cat,
            costo_bulto=Decimal('100000.00'),
            medida_bulto=Decimal('22.00'),
            merma_kg=Decimal('2.00'),  # 20 útiles -> costo 5000
            factor_utilidad=Decimal('1.40'),
            costo_compra=Decimal('5000.00'),
            precio_venta_unitario=Decimal('7000.00'),
            stock_actual=Decimal('15.000'),
        )
        # 1. Guardar pedido con nuevo costo_bulto=120000 SIN marcar actualizar_precio_venta
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_producto': prod.id_producto,
            'id_proveedor': self.prov.id_proveedor,
            'cant_tibasosa': '2',
            'cant_santa_rosa': '1',
            'costo_bulto': '120000',
            'monto_abonado': '100000',
            'estado_pago': 'Abonado',
        })
        prod.refresh_from_db()
        # Hallazgo 10: anotar el pedido no cambia el costo del producto: la mercancía aún no llega.
        self.assertEqual(prod.costo_bulto, Decimal('100000.00'))
        self.assertEqual(prod.costo_compra, Decimal('5000.00'))
        self.assertEqual(prod.precio_venta_unitario, Decimal('7000.00'))

        ped = self.PedidoProveedor.objects.get(producto=prod)
        self.assertEqual(ped.cantidad_pedida, Decimal('3.0'))
        self.assertEqual(ped.saldo_pendiente, Decimal('260000.00'))

        # 2. Guardar pedido marcando explícitamente actualizar_precio_venta='on'
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_pedido': ped.id_pedido,
            'id_producto': prod.id_producto,
            'id_proveedor': self.prov.id_proveedor,
            'cant_tibasosa': '2',
            'cant_santa_rosa': '1',
            'costo_bulto': '120000',
            'estado_pago': 'Abonado',
            'actualizar_precio_venta': 'on',
            'confirmar_recepcion_stock': 'on',
        })
        prod.refresh_from_db()
        # Al recibirlo sí: costo 120000 / 20 útiles = 6000, y el precio confirmado 6000 * 1.40 = 8400
        self.assertEqual(prod.costo_compra, Decimal('6000.00'))
        self.assertEqual(prod.costo_bulto_anterior, Decimal('100000.00'))
        self.assertEqual(prod.precio_venta_unitario, Decimal('8400.00'))

    def test_detalle_venta_descuenta_y_reintegra_stock_con_ganancia_real(self):
        """Verifica que DetalleVenta calcule la ganancia real por ítem y descuente/reintegre stock atómicamente."""
        import json
        from principal.models import DetalleVenta
        prod = Producto.objects.create(
            codigo='120',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Fresa Extra',
            categoria=self.cat,
            costo_compra=Decimal('4000.00'),
            precio_venta_unitario=Decimal('6500.00'),
            stock_actual=Decimal('20.000'),
        )
        # Crear venta Completada con 3 kg de Fresa Extra
        resp = self.client.post(reverse('dashboard_crear_venta'), {
            'origen_venta': 'Tienda Física',
            'subtotal': '19500',
            'descuento': '0',
            'total_neto': '19500',
            'medio_pago': 'Efectivo',
            'estado_venta': 'Completada',
            'items_json': json.dumps([
                {'id': prod.id_producto, 'nombre': 'Fresa Extra', 'precio': 6500, 'cantidad': 3}
            ]),
        })
        self.assertRedirects(resp, '/dashboard/#ventas')
        prod.refresh_from_db()
        self.assertEqual(prod.stock_actual, Decimal('17.000'))

        venta = Venta.objects.latest('id_venta')
        self.assertTrue(venta.stock_descontado)
        det = DetalleVenta.objects.get(venta=venta)
        self.assertEqual(det.costo_unitario, Decimal('4000.00'))
        self.assertEqual(det.precio_unitario, Decimal('6500.00'))
        self.assertEqual(det.ganancia_neta, Decimal('7500.00'))

        # Si la venta se cambia a Anulada, el stock se reintegra automáticamente
        self.client.post(reverse('dashboard_editar_venta', args=[venta.id_venta]), {
            'origen_venta': 'Tienda Física',
            'subtotal': '19500',
            'descuento': '0',
            'total_neto': '19500',
            'medio_pago': 'Efectivo',
            'estado_venta': 'Anulada',
        })
        prod.refresh_from_db()
        self.assertEqual(prod.stock_actual, Decimal('20.000'))

    def test_protect_impide_eliminar_proveedor_o_producto_con_historial(self):
        """Verifica que on_delete=PROTECT impida borrar productos o proveedores con pedidos financieros."""
        prod = Producto.objects.create(
            codigo='130',
            tipo_item='G',
            proveedor=self.prov,
            nombre='Arroz Roa Paca',
            categoria=self.cat,
            costo_compra=Decimal('3200.00'),
            precio_venta_unitario=Decimal('4200.00'),
            stock_actual=Decimal('50.000'),
        )
        self.PedidoProveedor.objects.create(
            producto=prod,
            proveedor=self.prov,
            cant_tibasosa=Decimal('5.0'),
            costo_bulto=Decimal('80000.00'),
        )
        resp_del_prov = self.client.post(reverse('dashboard_eliminar_proveedor', args=[self.prov.id_proveedor]))
        self.assertEqual(resp_del_prov.status_code, 302)
        self.assertTrue(self.prov.__class__.objects.filter(pk=self.prov.id_proveedor).exists())

        resp_del_prod = self.client.post(reverse('dashboard_eliminar_producto', args=[prod.id_producto]))
        self.assertEqual(resp_del_prod.status_code, 302)
        self.assertTrue(Producto.objects.filter(pk=prod.id_producto).exists())

    def test_modos_redondeo_hoja3_y_limpieza_telefono_whatsapp(self):
        """Verifica modos de redondeo (cercano, arriba, manual) y sanitización de teléfonos '0.0'."""
        from principal.models import limpiar_telefono_whatsapp
        self.assertEqual(limpiar_telefono_whatsapp('0.0'), '')
        self.assertEqual(limpiar_telefono_whatsapp('0'), '')
        self.assertEqual(limpiar_telefono_whatsapp('3112345678.0'), '573112345678')

        # 2112.5 -> cercano = 2100, arriba = 2200
        self.assertEqual(Producto.redondear_hoja3(Decimal('2112.5'), modo='cercano'), Decimal('2100'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('2112.5'), modo='arriba'), Decimal('2200'))
        # Menor a 1000 redondea a múltiplo de 50
        self.assertEqual(Producto.redondear_hoja3(Decimal('730'), modo='cercano'), Decimal('750'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('710'), modo='arriba'), Decimal('750'))

    def _crear_excel_con_layout_real(self):
        """Genera un libro con la MISMA estructura de columnas que precios_(2).xlsm real."""
        import datetime
        import tempfile
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'DATOS'
        ws.append([])
        ws.append([None, 'CODIGO', 'CATEGORIA', 'PRODUCTO', 'MEDIDA', 'MERMA', '% UTILIDAD', 'PROVEEDOR', 'CELULAR'])
        ws.append([None, 'za13', 'P', 'Agua Hazz Pj', 22, 2, 1.4, 'ELIZA', 3107858686.0])
        ws.append([None, 'E003', 'E', 'BANDEJA I PEQUEÑA', 1.0, None, None, 'ZZ BOLSAS D', 0.0])
        ws.append([None, 'GA03', 'G', 'Arroz 3000 gr', 5, None, None, None, None])
        ws.append([None, 'OTR1', None, 'ZZ Varios 1', None, None, None, None, None])
        ws.append([None, 'Y03', 'O', 'Yogurt', 1.0, None, None, None, None])
        ws.append([None, 'Y04', 'O', 'Yogurt', 1.0, None, None, None, None])  # mismo nombre, otro código

        ped = wb.create_sheet('PEDIDO - PAGOS - PRECIOS')
        for _ in range(3):
            ped.append([])
        ped.append([None, 'FECHA DE PEDIDO'] + [None] * 4 + ['PRODUCTO'])
        fila_vacia = [None] * 16

        def fila(fecha, codigo, precio):
            f = list(fila_vacia)
            f[1], f[5], f[15] = fecha, codigo, precio
            return f
        ped.append(fila(datetime.datetime(2025, 2, 9), 'za13', 80000))
        ped.append(fila(datetime.datetime(2025, 2, 16), 'za13', '  44,000 '))   # texto sucio: $44.000
        ped.append(fila('9-Feb', 'za13', 1))                                   # fecha texto: se ignora

        gr = wb.create_sheet('PEDIDO GRANOS')
        for _ in range(3):
            gr.append([])
        g = [None] * 17
        g[5], g[15], g[16] = 'GA03', 11520, 1.22
        gr.append(g)

        tmp = tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False)
        tmp.close()
        wb.save(tmp.name)
        return tmp.name

    def test_comando_importar_excel_con_estructura_real_sin_inventar_datos(self):
        """Verifica el importador con el layout real de DATOS/PEDIDO: sin stock, proveedor ni precios inventados."""
        import os
        from django.core.management import call_command

        ruta = self._crear_excel_con_layout_real()
        try:
            call_command('importar_excel', archivo=ruta, dry_run=True)
            self.assertFalse(Producto.objects.filter(codigo='ZA13').exists())  # dry-run no guarda

            call_command('importar_excel', archivo=ruta)

            agua = Producto.objects.get(codigo='ZA13')
            self.assertEqual(agua.nombre, 'Agua Hazz Pj')
            self.assertEqual(agua.tipo_item, 'P')
            self.assertEqual(agua.medida_bulto, Decimal('22.00'))
            self.assertEqual(agua.merma_kg, Decimal('2.00'))
            # Último mercado con fecha real = 44.000 (texto '  44,000 '); 44000 / (22-2) = 2200 -> x1.4 = 3080 -> 3100
            self.assertEqual(agua.costo_bulto, Decimal('44000.00'))
            self.assertEqual(agua.costo_bulto_anterior, Decimal('80000.00'))
            self.assertEqual(agua.costo_compra, Decimal('2200.00'))
            self.assertEqual(agua.precio_venta_unitario, Decimal('3100.00'))
            self.assertEqual(agua.stock_actual, Decimal('0.000'))
            self.assertEqual(agua.proveedor.razon_social, 'ELIZA')
            self.assertEqual(agua.proveedor.telefono, '3107858686')

            bandeja = Producto.objects.get(codigo='E003')
            self.assertEqual(bandeja.tipo_item, 'E')
            self.assertEqual(bandeja.proveedor.telefono, '')            # 0.0 -> vacío
            self.assertEqual(bandeja.proveedor.telefono_whatsapp, '')

            arroz = Producto.objects.get(codigo='GA03')
            self.assertEqual(arroz.factor_utilidad, Decimal('1.22'))     # factor tomado de PEDIDO GRANOS
            self.assertEqual(arroz.costo_compra, Decimal('11520.00'))
            self.assertIsNone(arroz.proveedor)                           # no se inventa 'Central de Abastos'

            # Mismo nombre, códigos distintos: no se fusionan
            self.assertEqual(Producto.objects.filter(nombre='Yogurt').count(), 2)

            # Productos sin costo digitado: precio 0, 'Próximamente' y ocultos de la tienda pública
            varios = Producto.objects.get(codigo='OTR1')
            self.assertEqual(varios.precio_venta_unitario, Decimal('0.00'))
            self.assertEqual(varios.estado, 'Próximamente')
            visibles = set(Producto.visibles_en_tienda().values_list('codigo', flat=True))
            self.assertIn('ZA13', visibles)
            self.assertNotIn('OTR1', visibles)
            self.assertNotIn('E003', visibles)
            self.assertNotIn('Y03', visibles)

            # Reimportar no duplica ni toca stock ni precios existentes
            agua.stock_actual = Decimal('7.000')
            agua.save()
            call_command('importar_excel', archivo=ruta)
            self.assertEqual(Producto.objects.filter(codigo='ZA13').count(), 1)
            agua.refresh_from_db()
            self.assertEqual(agua.stock_actual, Decimal('7.000'))
        finally:
            if os.path.exists(ruta):
                os.remove(ruta)

    def test_productos_sin_codigo_se_reconocen_por_nombre(self):
        """Revisión del 24 dic: los productos creados a mano no tienen código y reimportar los duplicaba."""
        import os
        from django.core.management import call_command
        cat = Categoria.objects.create(nombre='Mía')
        manual = Producto.objects.create(nombre='agua  hazz pj', categoria=cat, costo_compra=Decimal('1'),
                                         precio_venta_unitario=Decimal('2'), stock_actual=Decimal('5'))
        ruta = self._crear_excel_con_layout_real()
        try:
            call_command('importar_excel', archivo=ruta)
            manual.refresh_from_db()
            self.assertEqual(manual.nombre, 'agua  hazz pj')  # reconocido por nombre: conserva el suyo
            call_command('importar_excel', archivo=ruta)
        finally:
            os.remove(ruta)
        manual.refresh_from_db()
        self.assertEqual((manual.codigo, manual.stock_actual), ('ZA13', Decimal('5.000')))
        self.assertEqual(Producto.objects.filter(nombre__iexact='Agua Hazz Pj').count(), 1)

    def test_pedido_no_sobrescribe_proveedor_habitual_del_producto(self):
        """En el Excel real ~22% de los pedidos van a un proveedor distinto al de DATOS: no se debe pisar el habitual."""
        from principal.models import Proveedor
        otro = Proveedor.objects.create(razon_social='Otro Proveedor', nit_rut='900-OTRO', estado='Activo')
        prod = Producto.objects.create(
            codigo='140', tipo_item='P', proveedor=self.prov, nombre='Mora', categoria=self.cat,
            costo_compra=Decimal('3000.00'), precio_venta_unitario=Decimal('4500.00'),
        )
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_producto': prod.id_producto, 'id_proveedor': otro.id_proveedor, 'cant_tibasosa': '1', 'costo_bulto': '0',
        })
        prod.refresh_from_db()
        self.assertEqual(prod.proveedor_id, self.prov.id_proveedor)
        self.assertTrue(self.PedidoProveedor.objects.filter(producto=prod, proveedor=otro).exists())

    def test_catalogo_publico_oculta_productos_sin_precio_y_comodines_zz(self):
        """La vitrina no debe mostrar $0, 'ZZ Varios' ni 'Próximamente' tras importar la hoja DATOS."""
        Producto.objects.create(nombre='ZZ Varios 9', categoria=self.cat, costo_compra=Decimal('1.00'),
                                precio_venta_unitario=Decimal('2000.00'), stock_actual=Decimal('5.000'))
        Producto.objects.create(nombre='Sin Precio Aun', categoria=self.cat, costo_compra=Decimal('0.00'),
                                precio_venta_unitario=Decimal('0.00'), stock_actual=Decimal('5.000'))
        Producto.objects.create(nombre='Fruta Con Precio', categoria=self.cat, costo_compra=Decimal('1000.00'),
                                precio_venta_unitario=Decimal('2000.00'), stock_actual=Decimal('5.000'))
        resp = self.client.get(reverse('catalogo_frutas'))
        self.assertContains(resp, 'Fruta Con Precio')
        self.assertNotContains(resp, 'ZZ Varios 9')
        self.assertNotContains(resp, 'Sin Precio Aun')
        nombres_api = [x['nombre'] for x in self.client.get(reverse('api_catalogo_tiempo_real')).json()['productos_resumen']]
        self.assertIn('Fruta Con Precio', nombres_api)
        self.assertNotIn('ZZ Varios 9', nombres_api)
        self.assertNotIn('Sin Precio Aun', nombres_api)
