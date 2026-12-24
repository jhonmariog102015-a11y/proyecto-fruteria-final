"""Panel administrativo: acceso, CRUD rápido, exportación CSV y alertas."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.models import Categoria, Producto, Venta


class DashboardCrudTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='admin_test', password='password123', is_staff=True)
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=self.user).update(rol='admin')
        self.client.login(username='admin_test', password='password123')
        self.categoria = Categoria.objects.create(nombre="Cítricos", descripcion="Frutas ácidas")

    def test_dashboard_view_acceso(self):
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="seccion-inventario"')
        self.assertContains(response, 'id="pnTablaInventario"')

    def test_crear_producto_dashboard(self):
        response = self.client.post(reverse('dashboard_crear_producto'), {
            'nombre': 'Limón Tahití',
            'tipo_item': 'P',
            'categoria_id': self.categoria.id_categoria,
            'costo_compra': '1200',
            'precio_venta_unitario': '2400',
            'en_oferta': 'on',
            'precio_oferta': '2000',
            'stock_actual': '45',
            'stock_minimo': '10',
            'unidad_medida': 'kg',
            'estado': 'Disponible',
            'icono_emoji': '',
        })
        self.assertRedirects(response, '/dashboard/#inventario', fetch_redirect_response=False)
        prod = Producto.objects.get(nombre='Limón Tahití')
        self.assertEqual(prod.costo_compra, Decimal('1200'))
        self.assertEqual(prod.precio_venta_unitario, Decimal('2400'))
        self.assertTrue(prod.en_oferta)
        self.assertEqual(prod.precio_oferta, Decimal('2000'))
        self.assertEqual(prod.margen_ganancia, Decimal('800'))  # 2000 - 1200

    def test_editar_producto_dashboard(self):
        prod = Producto.objects.create(
            nombre='Mandarina',
            categoria=self.categoria,
            costo_compra=Decimal('1500'),
            precio_venta_unitario=Decimal('2500'),
            stock_actual=30
        )
        response = self.client.post(reverse('dashboard_editar_producto', args=[prod.id_producto]), {
            'nombre': 'Mandarina Criolla',
            'categoria_id': self.categoria.id_categoria,
            'costo_compra': '1600',
            'precio_venta_unitario': '2800',
            'stock_actual': '50',
            'stock_minimo': '5',
            'unidad_medida': 'kg',
            'estado': 'Disponible',
            'icono_emoji': '',
        })
        self.assertRedirects(response, '/dashboard/#inventario', fetch_redirect_response=False)
        prod.refresh_from_db()
        self.assertEqual(prod.nombre, 'Mandarina Criolla')
        self.assertEqual(prod.costo_compra, Decimal('1600'))
        self.assertEqual(prod.precio_venta_unitario, Decimal('2800'))

    def test_eliminar_producto_dashboard(self):
        # Eliminar es una acción exclusiva de administradores
        self.user.perfil.rol = 'admin'
        self.user.perfil.save()
        prod = Producto.objects.create(
            nombre='Toronja',
            categoria=self.categoria,
            costo_compra=Decimal('1000'),
            precio_venta_unitario=Decimal('2000'),
            stock_actual=20
        )
        response = self.client.post(reverse('dashboard_eliminar_producto', args=[prod.id_producto]))
        self.assertRedirects(response, '/dashboard/#inventario', fetch_redirect_response=False)
        self.assertFalse(Producto.objects.filter(id_producto=prod.id_producto).exists())

    def test_crear_categoria_dashboard(self):
        response = self.client.post(reverse('dashboard_crear_categoria'), {
            'nombre': 'Tubérculos',
            'descripcion': 'Papas y yucas'
        })
        self.assertRedirects(response, '/dashboard/#inventario', fetch_redirect_response=False)
        self.assertTrue(Categoria.objects.filter(nombre='Tubérculos').exists())


class ExportarInventarioCsvTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='admin_csv', password='password123', is_staff=True)
        self.client.login(username='admin_csv', password='password123')
        self.cat = Categoria.objects.create(nombre="Frutas Exóticas")
        self.prod = Producto.objects.create(
            nombre="Maracuyá Amarillo",
            categoria=self.cat,
            costo_compra=Decimal('2500.00'),
            precio_venta_unitario=Decimal('4500.00'),
            en_oferta=True,
            precio_oferta=Decimal('4000.00'),
            stock_actual=60,
            stock_minimo=15,
            unidad_medida='kg',
            estado='Disponible',
            origen='Boyacá'
        )

    def test_exportar_inventario_csv_respuesta(self):
        self.client.force_login(get_user_model().objects.create_superuser('jefe_csv', password='x'))
        response = self.client.get(reverse('dashboard_exportar_inventario_csv'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response['Content-Type'])
        self.assertIn('charset=utf-8', response['Content-Type'])
        self.assertIn('inventario_al_paso_', response['Content-Disposition'])
        # El BOM va una sola vez al inicio (no en cada fila)
        self.assertTrue(response.content.startswith('﻿'.encode('utf-8')))
        self.assertEqual(response.content.count('﻿'.encode('utf-8')), 1)

        content = response.content.decode('utf-8-sig')
        self.assertIn('ID Producto;Nombre del Producto;Categoría;', content)
        self.assertIn('Maracuyá Amarillo', content)
        self.assertIn('Boyacá', content)


class PanelDashboardTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(username='admin_v2', password='Clave#Admin2026', is_staff=True, is_superuser=True)
        cat = Categoria.objects.create(nombre='Cítricos')
        Producto.objects.create(nombre='Naranja', categoria=cat, costo_compra=Decimal('1000'),
                                precio_venta_unitario=Decimal('2000'), stock_actual=Decimal('5'))
        Venta.objects.create(id_usuario_cajero=self.admin, subtotal=Decimal('5000'), total_neto=Decimal('5000'))

    def test_panel_requiere_personal(self):
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/login', resp['Location'])

    def test_panel_renderiza_para_personal(self):
        self.client.login(username='admin_v2', password='Clave#Admin2026')
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'class="panel-admin"')
        self.assertContains(resp, 'id="seccion-usuarios"')
        self.assertContains(resp, 'id="data-panel"')
        self.assertContains(resp, 'Naranja')

    def test_panel_oculta_usuarios_a_no_admin(self):
        User = get_user_model()
        User.objects.create_user(username='caja_v2', password='Clave#Caja2026', is_staff=True)
        self.client.login(username='caja_v2', password='Clave#Caja2026')
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'id="seccion-usuarios"')

    def test_url_antigua_v2_redirige_al_panel(self):
        resp = self.client.get('/dashboard/v2/')
        self.assertRedirects(resp, '/dashboard/', fetch_redirect_response=False)

    def test_api_incluye_datos_panel(self):
        self.client.login(username='admin_v2', password='Clave#Admin2026')
        data = self.client.get(reverse('api_estado_tiempo_real')).json()
        self.assertEqual(len(data['serie_30_dias']), 30)
        self.assertIn('anterior', data['periodos_comparados']['mes'])
        self.assertEqual(data['periodos_comparados']['general']['ventas'], 1)


class RedisenoAlertasTests(TestCase):
    """Pruebas del panel sin emojis y de la lógica de alertas."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        self.cat = Categoria.objects.create(nombre='Cítricos', descripcion='Frutas cítricas')
        self.admin_user = User.objects.create_superuser('admin_test_ui', 'admin_ui@test.com', 'Admin12345*')

    def test_en_bajo_stock_y_metricas_ignoran_cero_sin_minimo(self):
        """Un producto con stock_actual=0 y stock_minimo=0 NO debe generar falso positivo de bajo stock."""
        from principal.servicios.metricas import _calcular_metricas_reales

        prod_sin_minimo = Producto.objects.create(
            nombre='Bolsa Basura 0/0',
            categoria=self.cat,
            costo_compra=Decimal('0.00'),
            precio_venta_unitario=Decimal('0.00'),
            stock_actual=Decimal('0.000'),
            stock_minimo=Decimal('0.000'),
        )
        prod_bajo_real = Producto.objects.create(
            nombre='Naranja Tangelo',
            categoria=self.cat,
            costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('3500.00'),
            stock_actual=Decimal('3.000'),
            stock_minimo=Decimal('5.000'),
        )
        prod_ok = Producto.objects.create(
            nombre='Limón Tahití',
            categoria=self.cat,
            costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('3500.00'),
            stock_actual=Decimal('10.000'),
            stock_minimo=Decimal('5.000'),
        )

        self.assertFalse(prod_sin_minimo.en_bajo_stock)
        self.assertTrue(prod_bajo_real.en_bajo_stock)
        self.assertFalse(prod_ok.en_bajo_stock)

        metricas = _calcular_metricas_reales(usar_cache=False)
        ids_alerta = [p.id_producto for p in metricas['productos_bajo_stock']]
        self.assertEqual(metricas['total_bajo_stock'], 1)
        self.assertEqual(ids_alerta, [prod_bajo_real.id_producto])
        # La bolsa sin precio no se vende: va en «Próximamente», no en agotados.
        self.assertEqual((metricas['total_agotados'], metricas['total_proximamente']), (0, 1))

    def test_producto_imagen_resuelta_prioriza_copia_local(self):
        """imagen_resuelta debe mapear fotos conocidas a static/img y usar default_fruta.jpg como respaldo."""
        prod_vacio = Producto.objects.create(
            nombre='Fruta Sin Foto',
            categoria=self.cat,
            costo_compra=Decimal('1000.00'),
            precio_venta_unitario=Decimal('2000.00'),
            imagen_url='',
        )
        prod_agraz = Producto.objects.create(
            nombre='Agraz Local',
            categoria=self.cat,
            costo_compra=Decimal('3000.00'),
            precio_venta_unitario=Decimal('5000.00'),
            imagen_url='https://images.unsplash.com/photo-1464965911861-746a04b4bca6?q=80&w=400',
        )
        self.assertTrue(prod_vacio.imagen_resuelta.endswith('/static/img/productos/default_fruta.jpg'))
        self.assertTrue(prod_agraz.imagen_resuelta.endswith('/static/img/productos/agraz.jpg'))

    def test_render_svg_sin_btn_close_y_sin_alerta_falsa_en_dashboard(self):
        """Verifica HTTP 200 con iconos .svg, sin X arriba y sin banner de alerta cuando stock_minimo=0."""
        Producto.objects.create(
            nombre='Empaque Insumo',
            categoria=self.cat,
            tipo_item='E',
            costo_compra=Decimal('0.00'),
            precio_venta_unitario=Decimal('0.00'),
            stock_actual=Decimal('0.000'),
            stock_minimo=Decimal('0.000'),
        )
        Producto.objects.create(
            nombre='Mandarina Fresca',
            categoria=self.cat,
            tipo_item='P',
            costo_compra=Decimal('2500.00'),
            precio_venta_unitario=Decimal('4000.00'),
            stock_actual=Decimal('12.000'),
            stock_minimo=Decimal('5.000'),
        )

        resp_cat = self.client.get(reverse('catalogo_frutas'))
        self.assertEqual(resp_cat.status_code, 200)
        self.assertContains(resp_cat, 'assets/icons/categorias/inicio.svg')
        self.assertContains(resp_cat, '/static/img/productos/default_fruta.jpg')

        self.client.force_login(self.admin_user)
        resp_dash = self.client.get(reverse('dashboard'))
        self.assertEqual(resp_dash.status_code, 200)
        self.assertContains(resp_dash, 'assets/icons/sidebar/resumen.svg')
        self.assertNotContains(resp_dash, 'id="btnSidebarClose"')
        self.assertNotContains(resp_dash, 'Alerta de Inventario:')


class FinanzasSoloAdminTests(TestCase):
    """A3: cajeros y bodegueros no reciben costos, ganancias, márgenes ni inversión."""

    def setUp(self):
        from principal.models import DetalleVenta, PerfilUsuario
        User = get_user_model()
        self.admin = User.objects.create_superuser('jefe_fin', password='x')
        self.personal = {}
        for rol in ('cajero', 'bodeguero'):
            usuario = User.objects.create_user(username=f'{rol}_fin', password='x', is_staff=True)
            PerfilUsuario.objects.update_or_create(usuario=usuario, defaults={'rol': rol})
            self.personal[rol] = User.objects.get(pk=usuario.pk)
        cat = Categoria.objects.create(nombre='Frutas')
        self.prod = Producto.objects.create(categoria=cat, nombre='Mango', costo_compra=Decimal('1234'),
                                            precio_venta_unitario=Decimal('3000'), stock_actual=Decimal('10'))
        venta = Venta.objects.create(id_usuario_cajero=self.admin, subtotal=Decimal('6000'),
                                     total_neto=Decimal('6000'), estado_venta='Completada')
        DetalleVenta.objects.create(venta=venta, producto=self.prod, cantidad=Decimal('2'),
                                    precio_unitario=Decimal('3000'), costo_unitario=Decimal('1234'))

    def _claves(self, datos, ruta=()):
        """Todas las claves del JSON, con su ruta (para buscar las financieras en cualquier nivel)."""
        if isinstance(datos, dict):
            for k, v in datos.items():
                yield k
                yield from self._claves(v)
        elif isinstance(datos, list):
            for v in datos:
                yield from self._claves(v)

    def test_api_sin_finanzas_para_el_personal(self):
        prohibidas = {'ganancia', 'costo', 'margen_pct', 'inversion_total', 'ganancia_potencial',
                      'valor_venta_potencial', 'margen_promedio', 'ganancias_periodos', 'costo_estimado',
                      'ganancia_estimada', 'inversion_stock', 'ganancia_stock', 'venta_stock'}
        for rol, usuario in self.personal.items():
            with self.subTest(rol=rol):
                self.client.force_login(usuario)
                data = self.client.get(reverse('api_estado_tiempo_real')).json()
                self.assertEqual(prohibidas & set(self._claves(data)), set())
                self.assertEqual(data['top_productos_catalogo'], [])
                self.assertTrue(all(lista == [] for lista in data['top_productos'].values()))
                # Lo operativo sí llega: ingresos, ventas, pendientes y productos con su precio.
                self.assertEqual(data['periodos_comparados']['general']['ingresos'], 6000.0)
                self.assertIn('pendientes', data)
                self.assertEqual(data['productos_resumen'][0]['precio_venta_unitario'], 3000.0)
                # Con la versión que recibió no se le reenvía nada.
                sin_cambios = self.client.get(reverse('api_estado_tiempo_real') + f"?version={data['version']}").json()
                self.assertTrue(sin_cambios['sin_cambios'])

    def test_admin_si_recibe_finanzas(self):
        self.client.force_login(self.admin)
        data = self.client.get(reverse('api_estado_tiempo_real')).json()
        self.assertEqual(data['periodos_comparados']['general']['ganancia'], 3532.0)
        self.assertIn('inversion_total', data['resumen_kpis'])
        self.assertIn('ganancia_estimada', data['ventas'][0])

    def test_panel_del_cajero_no_muestra_ni_embebe_finanzas(self):
        self.client.force_login(self.personal['cajero'])
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.status_code, 200)
        for texto in ('id="pnKpiGanancia"', 'id="pnKpiCosto"', 'id="pnChartTop"', 'id="pnStackInventario"',
                      'Invertido en bodega', 'data-kpi="ganancia"', 'inversion_stock', 'ganancia_estimada',
                      'dashboard/inventario/exportar-csv/'):
            self.assertNotContains(resp, texto)
        self.assertEqual(resp.context['datos_panel']['inventario'], {})
        # La versión embebida es la del cajero: su primera consulta en vivo no repite datos.
        version = resp.context['version_datos']
        data = self.client.get(reverse('api_estado_tiempo_real') + f'?version={version}').json()
        self.assertTrue(data.get('sin_cambios'))

    def test_panel_del_admin_si_muestra_finanzas(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('dashboard'))
        for texto in ('id="pnKpiGanancia"', 'id="pnChartTop"', 'Invertido en bodega', 'inversion_stock'):
            self.assertContains(resp, texto)

    def test_csv_de_inventario_solo_admin(self):
        self.client.force_login(self.personal['cajero'])
        resp = self.client.get(reverse('dashboard_exportar_inventario_csv'))
        self.assertEqual(resp.status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('dashboard_exportar_inventario_csv')).status_code, 200)


class CostosPorRolTests(TestCase):
    """Hallazgo 4: el cajero no recibe costos ni márgenes; el bodeguero, costos pero no márgenes."""

    def setUp(self):
        from principal.models import PerfilUsuario, PedidoProveedor, Proveedor
        User = get_user_model()
        self.usuarios = {}
        for rol in ('cajero', 'bodeguero'):
            u = User.objects.create_user(f'{rol}_cost', password='x', is_staff=True)
            PerfilUsuario.objects.update_or_create(usuario=u, defaults={'rol': rol})
            self.usuarios[rol] = User.objects.get(pk=u.pk)
        cat = Categoria.objects.create(nombre='Frutas')
        self.prod = Producto.objects.create(categoria=cat, nombre='Mango', costo_compra=Decimal('1234'),
                                            costo_bulto=Decimal('24680'), medida_bulto=Decimal('20'),
                                            precio_venta_unitario=Decimal('3000'), stock_actual=Decimal('10'))
        prov = Proveedor.objects.create(razon_social='Finca', nit_rut='9')
        PedidoProveedor.objects.create(producto=self.prod, proveedor=prov, cant_fira=Decimal('2'),
                                       costo_bulto=Decimal('24680'))

    def _producto_api(self, rol):
        self.client.force_login(self.usuarios[rol])
        return self.client.get(reverse('api_estado_tiempo_real')).json()['productos_resumen'][0]

    def test_api_por_rol(self):
        caja = self._producto_api('cajero')
        for clave in ('costo_compra', 'costo_bulto', 'margen_unitario', 'porcentaje_margen', 'factor_utilidad'):
            self.assertNotIn(clave, caja)
        self.assertEqual(caja['precio_venta_unitario'], 3000.0)
        bodega = self._producto_api('bodeguero')
        self.assertEqual(bodega['costo_compra'], 1234.0)
        for clave in ('margen_unitario', 'porcentaje_margen', 'factor_utilidad'):
            self.assertNotIn(clave, bodega)

    def test_pantallas_del_cajero_sin_costos(self):
        self.client.force_login(self.usuarios['cajero'])
        panel = self.client.get(reverse('dashboard'))
        for texto in ('data-orden="costo"', 'data-orden="margen"', 'id="seccion-bodega"', 'data-tab="pagos"',
                      '"costo_compra":', 'Costo bulto'):
            self.assertNotContains(panel, texto)
        orden = self.client.get(reverse('dashboard_orden_pedido'))
        self.assertNotContains(orden, 'Precio Compra')
        self.assertNotContains(orden, '$49.360')
        cierre = self.client.get(reverse('op_cierre'))
        self.assertNotContains(cierre, '<span>Ganancia</span>')
        self.assertEqual(self.client.get(reverse('bodega_mermas'), HTTP_ACCEPT='application/json').status_code, 403)

    def test_bodeguero_ve_costos_de_compra(self):
        self.client.force_login(self.usuarios['bodeguero'])
        panel = self.client.get(reverse('dashboard'))
        self.assertContains(panel, 'data-orden="costo"')
        self.assertNotContains(panel, 'data-orden="margen"')
        orden = self.client.get(reverse('dashboard_orden_pedido'))
        self.assertContains(orden, '$49.360')
        self.assertNotContains(self.client.get(reverse('op_cierre')), '<span>Ganancia</span>')

    def test_cierre_en_excel_sin_ganancia_para_el_cajero(self):
        from io import BytesIO
        from openpyxl import load_workbook
        self.client.force_login(self.usuarios['cajero'])
        libro = load_workbook(BytesIO(self.client.get(reverse('op_cierre_excel')).content))
        conceptos = [fila[0].value for fila in libro['Resumen'].iter_rows()]
        self.assertNotIn('Ganancia', conceptos)
        self.assertNotIn('Mermas del día (a costo)', conceptos)
        self.assertEqual([c.value for c in libro['Productos'][1]], ['Producto', 'Cantidad', 'Unidad', 'Vendido'])


class OfertaVigenteTests(TestCase):
    """Hallazgo 9: una oferta que no rebaja el precio no se muestra como oferta en el panel ni en el CSV."""

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('jefe_oferta', password='x'))
        cat = Categoria.objects.create(nombre='Granos')
        self.frijol = Producto.objects.create(categoria=cat, nombre='Frijol', costo_compra=Decimal('5000'),
                                              precio_venta_unitario=Decimal('8100'), en_oferta=True,
                                              precio_oferta=Decimal('9700'), stock_actual=Decimal('5'))
        self.lenteja = Producto.objects.create(categoria=cat, nombre='Lenteja', costo_compra=Decimal('3000'),
                                               precio_venta_unitario=Decimal('6000'), en_oferta=True,
                                               precio_oferta=Decimal('5000'), stock_actual=Decimal('5'))

    def test_api_y_csv(self):
        productos = {p['nombre']: p for p in self.client.get(reverse('api_estado_tiempo_real')).json()['productos_resumen']}
        self.assertFalse(productos['Frijol']['oferta_vigente'])
        self.assertTrue(productos['Frijol']['en_oferta'])  # sigue marcada en el formulario
        self.assertTrue(productos['Lenteja']['oferta_vigente'])
        contenido = self.client.get(reverse('dashboard_exportar_inventario_csv')).content.decode('utf-8-sig')
        filas = {f.split(';')[1]: f.split(';') for f in contenido.splitlines()[1:]}
        encabezado = contenido.splitlines()[0].split(';')
        col = encabezado.index('En Oferta')
        self.assertEqual((filas['Frijol'][col], filas['Lenteja'][col]), ('No', 'Sí'))


class AgotadosSinProximamenteTests(TestCase):
    """Los productos «Próximamente» o sin precio no se cuentan como agotados."""

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('jefe_agot', password='x'))
        cat = Categoria.objects.create(nombre='Frutas')
        base = dict(categoria=cat, costo_compra=Decimal('1000'), stock_actual=Decimal('0'))
        Producto.objects.create(nombre='Agotado de verdad', precio_venta_unitario=Decimal('2000'), **base)
        Producto.objects.create(nombre='Por llegar', precio_venta_unitario=Decimal('0'), estado='Próximamente', **base)
        Producto.objects.create(nombre='Sin precio', precio_venta_unitario=Decimal('0'), **base)

    def test_conteos_y_api(self):
        from principal.servicios.metricas import _calcular_metricas_reales
        m = _calcular_metricas_reales()
        self.assertEqual((m['total_agotados'], m['total_proximamente']), (1, 2))
        productos = {p['nombre']: p for p in self.client.get(reverse('api_estado_tiempo_real')).json()['productos_resumen']}
        self.assertTrue(productos['Agotado de verdad']['agotado'])
        self.assertEqual((productos['Por llegar']['agotado'], productos['Por llegar']['proximamente']), (False, True))
        self.assertContains(self.client.get(reverse('dashboard')), 'data-filtro="proximamente"')


class CsvParaExcelColombiaTests(TestCase):
    """Los números del CSV van con coma decimal y sin miles: Excel en español los suma bien."""

    def test_numeros_con_coma_decimal(self):
        from principal.servicios.numeros import numero_csv
        self.assertEqual((numero_csv('119'), numero_csv('119', 3), numero_csv('6000.005')), ('119,00', '119,000', '6000,01'))
        self.client.force_login(get_user_model().objects.create_superuser('jefe_csv2', password='x'))
        cat = Categoria.objects.create(nombre='Frutas')
        Producto.objects.create(categoria=cat, nombre='Arroz', costo_compra=Decimal('2500'),
                                precio_venta_unitario=Decimal('6000'), stock_actual=Decimal('119'))
        Venta.objects.create(id_usuario_cajero=get_user_model().objects.get(username='jefe_csv2'), subtotal=Decimal('12500.50'),
                             total_neto=Decimal('12500.50'), estado_venta='Completada')
        inventario = self.client.get(reverse('dashboard_exportar_inventario_csv')).content.decode('utf-8-sig')
        self.assertIn(';119,000;', inventario)
        self.assertIn(';6000,00;', inventario)
        self.assertNotIn('119.000', inventario)
        ventas = self.client.get(reverse('dashboard_exportar_ventas_csv')).content.decode('utf-8-sig')
        self.assertIn(';12500,50;', ventas)


class Revision3PanelTests(TestCase):
    """Revisión del 24 dic: stock bajo sin agotados, medios de pago unidos, cambios de precio en vivo."""

    def setUp(self):
        self.jefe = get_user_model().objects.create_superuser('jefe_r3p', password='x')
        self.client.force_login(self.jefe)
        self.cat = Categoria.objects.create(nombre='Frutas')

    def test_agotados_y_proximamente_no_son_stock_bajo(self):
        agotado = Producto.objects.create(categoria=self.cat, nombre='A', costo_compra=Decimal('1'),
                                          precio_venta_unitario=Decimal('2'), stock_actual=Decimal('0'),
                                          stock_minimo=Decimal('5'))
        proximo = Producto.objects.create(categoria=self.cat, nombre='B', costo_compra=Decimal('0'),
                                          precio_venta_unitario=Decimal('0'), stock_actual=Decimal('0'),
                                          stock_minimo=Decimal('5'), estado='Próximamente')
        bajo = Producto.objects.create(categoria=self.cat, nombre='C', costo_compra=Decimal('1'),
                                       precio_venta_unitario=Decimal('2'), stock_actual=Decimal('3'),
                                       stock_minimo=Decimal('5'))
        self.assertEqual((agotado.en_bajo_stock, proximo.en_bajo_stock, bajo.en_bajo_stock), (False, False, True))

    def test_medios_viejos_y_nuevos_se_unen(self):
        from principal.servicios.numeros import nombre_medio_pago
        self.assertEqual(nombre_medio_pago('Transferencia'), 'Transferencia Bancaria')
        self.assertEqual(nombre_medio_pago(' tarjeta '), 'Tarjeta Débito/Crédito')
        self.assertEqual(nombre_medio_pago(''), 'Efectivo')
        for medio in ('Transferencia', 'Transferencia Bancaria'):
            Venta.objects.create(id_usuario_cajero=self.jefe, subtotal=Decimal('1000'), total_neto=Decimal('1000'),
                                 estado_venta='Completada', medio_pago=medio)
        datos = self.client.get(reverse('api_estado_tiempo_real')).json()
        medios = [m['medio'] for m in datos['medios_pago']['general']]
        self.assertEqual(medios.count('Transferencia Bancaria'), 1)
        self.assertNotIn('Transferencia', medios)
        self.assertIn('total_cambio_precio', datos['resumen_kpis'])

    def test_vida_util_con_tope(self):
        from principal.forms import ProductoForm
        form = ProductoForm(data={'nombre': 'X', 'categoria': self.cat.pk, 'costo_compra': '1',
                                  'precio_venta_unitario': '2', 'vida_util_dias': '99999', 'unidad_medida': 'kg',
                                  'estado': 'Disponible'})
        self.assertFalse(form.is_valid())
        self.assertIn('vida_util_dias', form.errors)
        form = ProductoForm(data={'nombre': 'X', 'categoria': self.cat.pk, 'costo_compra': '1',
                                  'precio_venta_unitario': '2', 'vida_util_dias': '5', 'unidad_medida': '<svg/onload=x>',
                                  'estado': 'Disponible'})
        self.assertIn('unidad_medida', form.errors)


class PorcentajeEnCsvTests(TestCase):
    def test_porcentaje_negativo_no_se_toma_como_formula(self):
        from principal.servicios.numeros import celda_segura
        self.assertEqual(celda_segura('-100,0%'), '-100,0%')
        self.assertEqual(celda_segura('-SUMA(A1)'), "'-SUMA(A1)")
