"""Caja del panel oficial, ticket térmico, cierre del día (pantalla y Excel) y habladores (views/operacion.py)."""

import json
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from principal.models import Categoria, DetalleVenta, LoteProducto, Producto, Venta
from principal.servicios import inventario

REF = 'cj-0f1e2d3c4b5a69788796a5b4'


class CajaBase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('admin_caja', 'admin.caja@fruteria.co', 'ClaveSegura-2026')
        self.cajero = User.objects.create_user('cajero_caja', 'cajero.caja@fruteria.co', 'ClaveSegura-2026', is_staff=True)
        self.client.force_login(self.cajero)
        cat = Categoria.objects.create(nombre='Frutas caja')
        self.mango = Producto.objects.create(
            nombre='Mango caja', codigo='123', categoria=cat, costo_compra=Decimal('2000'),
            precio_venta_unitario=Decimal('3500'), stock_actual=Decimal('10'), unidad_medida='kg', estado='Disponible',
        )
        self.limon = Producto.objects.create(
            nombre='Limón caja', categoria=cat, costo_compra=Decimal('1000'), precio_venta_unitario=Decimal('2000'),
            precio_oferta=Decimal('1500'), stock_actual=Decimal('4'), unidad_medida='kg', estado='Disponible',
        )

    def cobrar(self, datos):
        return self.client.post(reverse('op_caja_venta'), data=json.dumps(datos), content_type='application/json')


class CobrarTests(CajaBase):
    def test_cobra_con_precio_de_la_base_de_datos_y_baja_stock(self):
        respuesta = self.cobrar({
            'ref_caja': REF, 'items': [{'id': self.mango.pk, 'cantidad': '1.5', 'precio': '1'}],
            'medio_pago': 'Efectivo', 'recibido': '10000',
        })
        self.assertEqual(respuesta.status_code, 200, respuesta.content)
        datos = respuesta.json()
        self.assertEqual(datos['total'], 5250.0)
        self.assertEqual(datos['cambio'], 4750.0)
        self.assertNotIn('repetida', datos)
        self.assertEqual(datos['recibo_url'], reverse('dashboard_recibo_venta', args=[datos['id_venta']]))
        venta = Venta.objects.get(pk=datos['id_venta'])
        self.assertEqual((venta.estado_venta, venta.origen_venta, venta.ref_caja), ('Completada', 'Tienda Física', REF))
        self.assertEqual(venta.id_usuario_cajero, self.cajero)
        self.assertEqual(venta.efectivo_recibido, Decimal('10000'))
        self.assertTrue(venta.stock_descontado)
        self.assertEqual(DetalleVenta.objects.get(venta=venta).precio_unitario, Decimal('3500'))
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('8.5'))
        # Sin lotes en bodega la venta sale "sin lote": no hay nada que anotar en la línea.
        self.assertEqual(DetalleVenta.objects.get(venta=venta).lotes_salida, [])
        self.assertFalse(LoteProducto.objects.exists())

    def test_misma_referencia_dos_veces_es_una_sola_venta(self):
        datos = {'ref_caja': REF, 'items': [{'id': self.mango.pk, 'cantidad': 2}], 'medio_pago': 'Nequi'}
        primera = self.cobrar(datos).json()
        segunda = self.cobrar(datos)
        self.assertEqual(segunda.status_code, 200)
        segunda = segunda.json()
        self.assertTrue(segunda['repetida'])
        self.assertEqual(segunda['id_venta'], primera['id_venta'])
        self.assertEqual(segunda['total'], primera['total'])
        self.assertEqual(set(segunda) - {'repetida'}, set(primera))
        self.assertEqual(Venta.objects.count(), 1)
        self.assertEqual(DetalleVenta.objects.count(), 1)
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('8'))

    def test_reintento_llega_aunque_el_producto_ya_no_exista(self):
        """La venta ya quedó: el reintento sin conexión no se rechaza por cambios posteriores."""
        primera = self.cobrar({'ref_caja': REF, 'items': [{'id': self.limon.pk, 'cantidad': 1}]}).json()
        repetida = self.cobrar({'ref_caja': REF, 'items': [{'id': 999999, 'cantidad': 1}]}).json()
        self.assertTrue(repetida['repetida'])
        self.assertEqual(repetida['id_venta'], primera['id_venta'])

    def test_venta_sin_conexion_conserva_la_hora_del_cobro(self):
        hace_una_hora = timezone.now() - timedelta(hours=1)
        datos = self.cobrar({
            'ref_caja': REF, 'items': [{'id': self.mango.pk, 'cantidad': 1}], 'cobrada_en': hace_una_hora.isoformat(),
        }).json()
        venta = Venta.objects.get(pk=datos['id_venta'])
        self.assertLess(abs((venta.fecha_venta - hace_una_hora).total_seconds()), 1)

    def test_hora_de_cobro_no_creible_usa_la_del_servidor(self):
        for valor in ((timezone.now() + timedelta(days=1)).isoformat(), '2001-01-01T10:00:00', 'ayer'):
            with self.subTest(valor=valor):
                Venta.objects.all().delete()
                antes = timezone.now()
                datos = self.cobrar({
                    'ref_caja': REF, 'items': [{'id': self.mango.pk, 'cantidad': 1}], 'cobrada_en': valor,
                }).json()
                self.assertGreaterEqual(Venta.objects.get(pk=datos['id_venta']).fecha_venta, antes)

    def test_aplica_descuento_y_avisa_si_se_vende_mas_de_lo_que_hay(self):
        datos = self.cobrar({'items': [{'id': self.limon.pk, 'cantidad': 5}], 'medio_pago': 'Nequi', 'descuento': '1000'}).json()
        self.assertEqual(datos['total'], 9000.0)
        self.assertEqual(datos['cambio'], 0.0)
        self.assertTrue(datos['avisos'])
        self.assertIsNone(Venta.objects.get(pk=datos['id_venta']).ref_caja)
        self.limon.refresh_from_db()
        self.assertEqual(self.limon.estado, 'Agotado')

    def test_rechaza_datos_invalidos(self):
        casos = [
            {'items': []},
            {'items': 'no es lista'},
            {'items': [{'id': 999999, 'cantidad': 1}]},
            {'items': [{'id': self.mango.pk, 'cantidad': 0}]},
            {'items': [{'id': self.mango.pk, 'cantidad': -2}]},
            {'items': [{'id': self.mango.pk, 'cantidad': 'NaN'}]},
            {'items': [{'id': self.mango.pk, 'cantidad': 100000}]},
            {'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Bitcoin'},
            {'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Efectivo', 'recibido': '100'},
            {'items': [{'id': self.mango.pk, 'cantidad': 1}], 'ref_caja': 'corta'},
            {'items': [{'id': self.mango.pk, 'cantidad': 1}], 'ref_caja': 'con espacios y ; raros!!'},
            {'items': [{'id': self.mango.pk, 'cantidad': 1}] * 81},
        ]
        for datos in casos:
            with self.subTest(datos=str(datos)[:80]):
                respuesta = self.cobrar(datos)
                self.assertEqual(respuesta.status_code, 400)
                self.assertFalse(respuesta.json()['ok'])
                self.assertTrue(respuesta.json()['error'])
        self.assertEqual(Venta.objects.count(), 0)
        self.mango.refresh_from_db()
        self.assertEqual(self.mango.stock_actual, Decimal('10'))

    def test_producto_sin_precio(self):
        self.mango.precio_venta_unitario = Decimal('0')
        self.mango.save()
        respuesta = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 1}]})
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('no tiene precio', respuesta.json()['error'])

    def test_json_malformado_y_metodo(self):
        self.assertEqual(self.client.post(reverse('op_caja_venta'), data='{no', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.post(reverse('op_caja_venta'), data='[1]', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.get(reverse('op_caja_venta')).status_code, 405)

    def test_visitante_es_enviado_al_login(self):
        self.client.logout()
        for nombre in ('op_caja_venta', 'op_cierre', 'op_cierre_excel', 'op_habladores'):
            with self.subTest(nombre=nombre):
                respuesta = self.client.post(reverse(nombre)) if nombre == 'op_caja_venta' else self.client.get(reverse(nombre))
                self.assertEqual(respuesta.status_code, 302)
                self.assertIn('/login/', respuesta['Location'])
        self.assertEqual(Venta.objects.count(), 0)


class PanelCajaTests(CajaBase):
    def test_el_panel_oficial_trae_la_caja(self):
        respuesta = self.client.get(reverse('dashboard'))
        self.assertContains(respuesta, 'id="seccion-caja"')
        self.assertContains(respuesta, 'data-section="caja"')
        self.assertContains(respuesta, 'js/panel/caja.js')
        self.assertContains(respuesta, 'js/panel/caja_codigos.js')
        self.assertContains(respuesta, 'css/panel/caja.css')
        self.assertContains(respuesta, 'id="data-caja"')
        self.assertContains(respuesta, 'value="Tarjeta Débito/Crédito"')
        self.assertContains(respuesta, reverse('op_cierre'))
        config = respuesta.context['caja_config']
        self.assertEqual(config['url_cobrar'], reverse('op_caja_venta'))
        self.assertEqual(config['balanza_modo'], 'peso')
        self.assertEqual(config['ancho_ticket'], 80)
        self.assertEqual(config['usuario'], 'cajero_caja')

    @override_settings(CAJA_BALANZA_MODO='precio', CAJA_ANCHO_TICKET=58)
    def test_configuracion_de_balanza_y_ticket(self):
        config = self.client.get(reverse('dashboard')).context['caja_config']
        self.assertEqual((config['balanza_modo'], config['ancho_ticket']), ('precio', 58))

    def test_botones_rapidos_son_los_mas_vendidos(self):
        self.cobrar({'items': [{'id': self.limon.pk, 'cantidad': 3}, {'id': self.mango.pk, 'cantidad': 1}]})
        config = self.client.get(reverse('dashboard')).context['caja_config']
        self.assertEqual(config['rapidos'][:2], [self.limon.pk, self.mango.pk])

    def test_los_datos_de_productos_traen_codigo_y_precio_efectivo(self):
        productos = self.client.get(reverse('dashboard')).context['productos_resumen']
        mango = next(p for p in productos if p['id'] == self.mango.pk)
        self.assertEqual(mango['codigo'], '123')
        self.assertEqual(mango['precio_efectivo'], 3500.0)

    def test_parametro_tema_prueba_ya_no_cambia_nada(self):
        oficial = self.client.get(reverse('dashboard'))
        con_tema = self.client.get(reverse('dashboard') + '?tema=prueba')
        self.assertEqual([t.name for t in con_tema.templates][:1], ['principal/panel/dashboard.html'])
        self.assertNotIn('tema_prueba', con_tema.cookies)
        self.assertContains(con_tema, 'class="pn-shell"')
        self.assertNotContains(con_tema, 'data-tema="prueba"')
        self.assertNotContains(con_tema, 'static/prueba/')
        self.assertEqual(len(con_tema.content) > 0, len(oficial.content) > 0)
        tienda = self.client.get(reverse('index') + '?tema=prueba')
        self.assertEqual(tienda.status_code, 200)
        self.assertNotContains(tienda, 'data-tema="prueba"')


class ReciboTests(CajaBase):
    def setUp(self):
        super().setUp()
        datos = self.cobrar({
            'items': [{'id': self.mango.pk, 'cantidad': '1.25'}, {'id': self.limon.pk, 'cantidad': 2}],
            'medio_pago': 'Efectivo', 'recibido': '20000', 'descuento': '375',
        }).json()
        self.venta = Venta.objects.get(pk=datos['id_venta'])
        self.url = reverse('dashboard_recibo_venta', args=[self.venta.pk])

    def test_ticket_de_80_mm_por_defecto(self):
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.context['ancho'], 80)
        self.assertContains(respuesta, 'css/panel/recibo_80.css')
        self.assertContains(respuesta, 'ticket-80')
        self.assertContains(respuesta, f'#VTA-{self.venta.pk}')
        self.assertContains(respuesta, 'cajero_caja')
        self.assertContains(respuesta, 'Mango caja')
        self.assertContains(respuesta, '1,25 kg x $3.500')
        self.assertContains(respuesta, '$4.375')      # subtotal de la línea del mango
        self.assertContains(respuesta, '-$375')       # descuento
        self.assertContains(respuesta, '2 kg x $2.000')
        self.assertContains(respuesta, '$8.000')      # total 4.375 + 4.000 − 375
        self.assertContains(respuesta, 'Recibido')
        self.assertContains(respuesta, '$20.000')
        self.assertContains(respuesta, '$12.000')     # cambio
        self.assertNotContains(respuesta, 'data-imprimir="1"')

    def test_ticket_de_58_mm(self):
        respuesta = self.client.get(self.url + '?ancho=58&imprimir=1')
        self.assertEqual(respuesta.context['ancho'], 58)
        self.assertContains(respuesta, 'css/panel/recibo_58.css')
        self.assertNotContains(respuesta, 'css/panel/recibo_80.css')
        self.assertContains(respuesta, 'data-imprimir="1"')

    def test_ancho_invalido_usa_el_de_la_configuracion(self):
        self.assertEqual(self.client.get(self.url + '?ancho=120').context['ancho'], 80)
        with self.settings(CAJA_ANCHO_TICKET=58):
            self.assertEqual(self.client.get(self.url + '?ancho=abc').context['ancho'], 58)

    def test_pago_que_no_es_efectivo_no_muestra_cambio(self):
        datos = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Nequi', 'recibido': '50000'}).json()
        respuesta = self.client.get(reverse('dashboard_recibo_venta', args=[datos['id_venta']]))
        self.assertNotContains(respuesta, 'Recibido')
        self.assertContains(respuesta, 'Nequi')


# El descuento de 500 sobre un limón pasa del 10 % que puede dar un cajero (ver DescuentoTopeTests).
@override_settings(DESCUENTO_MAXIMO_PERSONAL_PCT=50)
class CierreTests(CajaBase):
    def setUp(self):
        super().setUp()
        # El cierre completo (con costo y ganancia) es del administrador; ver test_panel.CostosPorRolTests.
        from principal.models import PerfilUsuario
        PerfilUsuario.objects.filter(usuario=self.cajero).update(rol='admin')
        self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 2}], 'medio_pago': 'Nequi'})
        self.cobrar({'items': [{'id': self.limon.pk, 'cantidad': 1}], 'medio_pago': 'Efectivo', 'descuento': '500'})
        Venta.objects.create(id_usuario_cajero=self.admin, origen_venta='WhatsApp', estado_venta='Anulada',
                             subtotal=Decimal('99000'), total_neto=Decimal('99000'))
        Venta.objects.create(id_usuario_cajero=self.admin, origen_venta='WhatsApp', estado_venta='Pendiente',
                             subtotal=Decimal('5000'), total_neto=Decimal('5000'))
        inventario.registrar_merma(self.mango, Decimal('0.5'), 'vencido', self.cajero, nota='Se pasó')

    def test_cierre_del_dia_suma_solo_las_completadas(self):
        respuesta = self.client.get(reverse('op_cierre'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, 'principal/operacion/cierre.html')
        ctx = respuesta.context
        self.assertEqual(ctx['total'], Decimal('8500'))
        self.assertEqual(ctx['bruto'], Decimal('9000'))
        self.assertEqual(ctx['descuentos'], Decimal('500'))
        self.assertEqual(ctx['num_ventas'], 2)
        self.assertEqual(ctx['ganancia'], Decimal('3500'))
        self.assertEqual(ctx['efectivo_esperado'], Decimal('1500'))
        self.assertEqual(len(ctx['anuladas']), 1)
        self.assertEqual(len(ctx['pendientes']), 1)
        self.assertEqual(len(ctx['mermas']), 1)
        self.assertEqual(ctx['valor_mermas'], Decimal('1000.00'))
        self.assertContains(respuesta, 'Nequi')
        self.assertContains(respuesta, '$8.500')
        self.assertContains(respuesta, 'Descargar Excel')
        self.assertContains(respuesta, 'Guardar como PDF')
        self.assertContains(respuesta, reverse('op_cierre_excel') + '?fecha=')
        self.assertContains(respuesta, 'css/panel/impresion.css')

    def test_fecha_invalida_y_dia_sin_ventas(self):
        self.assertEqual(self.client.get(reverse('op_cierre') + '?fecha=no-es-fecha').status_code, 200)
        respuesta = self.client.get(reverse('op_cierre') + '?fecha=2020-01-15')
        self.assertEqual(respuesta.context['num_ventas'], 0)
        self.assertContains(respuesta, 'Sin ventas completadas.')
        self.assertIsNotNone(respuesta.context['manana'])

    def test_cierre_en_excel(self):
        hoy = timezone.localdate().isoformat()
        respuesta = self.client.get(reverse('op_cierre_excel') + f'?fecha={hoy}')
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertIn(f'cierre_{hoy}.xlsx', respuesta['Content-Disposition'])
        libro = load_workbook(BytesIO(respuesta.content))
        self.assertEqual(libro.sheetnames, ['Resumen', 'Ventas', 'Productos', 'Anuladas', 'Mermas'])

        resumen = {fila[0]: fila[1] for fila in libro['Resumen'].iter_rows(min_row=2, values_only=True) if fila[0]}
        self.assertEqual(resumen['Número de ventas'], 2)
        self.assertEqual(resumen['Total bruto'], 9000)
        self.assertEqual(resumen['Descuentos'], 500)
        self.assertEqual(resumen['Total neto'], 8500)
        self.assertEqual(resumen['Efectivo esperado en caja'], 1500)
        self.assertEqual(resumen['Nequi (1 venta)'], 7000)
        self.assertEqual(libro['Resumen']['B4'].number_format, '"$"#,##0')

        ventas = list(libro['Ventas'].iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(ventas), 2)
        self.assertEqual(sum(v[7] for v in ventas), 8500)
        self.assertEqual(libro['Ventas'].freeze_panes, 'A2')
        self.assertTrue(libro['Ventas']['A1'].font.bold)

        productos = {f[0]: f for f in libro['Productos'].iter_rows(min_row=2, values_only=True)}
        self.assertEqual(productos['Mango caja'][1], 2)
        self.assertEqual(productos['Mango caja'][3], 7000)
        self.assertEqual(productos['Mango caja'][4], 4000)
        self.assertEqual(productos['Mango caja'][5], 3000)

        anuladas = list(libro['Anuladas'].iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(anuladas), 1)
        self.assertEqual(anuladas[0][5], 99000)

        mermas = list(libro['Mermas'].iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(mermas), 1)
        self.assertEqual(mermas[0][1], 'Mango caja')
        self.assertEqual(mermas[0][2], 0.5)
        self.assertEqual(mermas[0][5], 1000)

    def test_excel_de_un_dia_vacio(self):
        libro = load_workbook(BytesIO(self.client.get(reverse('op_cierre_excel') + '?fecha=2020-01-15').content))
        self.assertEqual(libro['Ventas'].max_row, 1)
        resumen = {f[0]: f[1] for f in libro['Resumen'].iter_rows(min_row=2, values_only=True) if f[0]}
        self.assertEqual(resumen['Fecha'], '15/01/2020')
        self.assertEqual(resumen['Número de ventas'], 0)


class HabladoresTests(CajaBase):
    def test_habladores_de_los_productos_elegidos(self):
        respuesta = self.client.get(reverse('op_habladores') + f'?ids={self.mango.pk},{self.limon.pk},x')
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Mango caja')
        self.assertContains(respuesta, 'Limón caja')
        self.assertContains(respuesta, '$3.500')
        self.assertContains(respuesta, 'css/panel/impresion.css')

    def test_habladores_de_precios_que_cambiaron(self):
        self.mango.precio_venta_anterior = Decimal('3000')
        self.mango.save()
        respuesta = self.client.get(reverse('op_habladores') + '?cambio=1')
        self.assertContains(respuesta, 'Mango caja')
        self.assertNotContains(respuesta, 'Limón caja')

    def test_sin_productos(self):
        self.assertContains(self.client.get(reverse('op_habladores')), 'No hay productos para imprimir')


class DescuentoTopeTests(CajaBase):
    """Hallazgo 3: el cajero da como máximo el 10 % de descuento; el administrador, lo que quiera."""

    def test_cajero_no_pasa_del_diez_por_ciento(self):
        # Mango a 3.500: 2 kg = 7.000; el 10 % son 700.
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 2}], 'medio_pago': 'Nequi', 'descuento': '701'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('descuento máximo', r.json()['error'])
        self.assertFalse(Venta.objects.exists())
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 2}], 'medio_pago': 'Nequi', 'descuento': '700'})
        self.assertEqual(r.status_code, 200, r.content)

    def test_administrador_sin_tope(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('jefe_desc', password='x'))
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 2}], 'medio_pago': 'Nequi', 'descuento': '3500'})
        self.assertEqual(r.status_code, 200, r.content)


class RecibidoGiganteTests(CajaBase):
    def test_recibido_absurdo_da_400(self):
        for recibido in ('1e13', '1e40', '100000000'):
            r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Efectivo',
                             'recibido': recibido})
            self.assertEqual(r.status_code, 400, recibido)
        self.assertFalse(Venta.objects.exists())


class Revision3CajaTests(CajaBase):
    """Revisión del 24 dic: precios de ventas sin conexión, fechas imposibles, totales y topes."""

    def _hace(self, minutos):
        from datetime import timedelta
        from django.utils import timezone
        return (timezone.now() - timedelta(minutes=minutos)).isoformat()

    def test_venta_sin_conexion_respeta_el_precio_que_el_producto_tuvo(self):
        Producto.objects.filter(pk=self.mango.pk).update(precio_venta_anterior=Decimal('3500'),
                                                         precio_venta_unitario=Decimal('3800'))
        r = self.cobrar({'ref_caja': 'offline-precio-1', 'items': [{'id': self.mango.pk, 'cantidad': 1, 'precio': 3500}],
                         'medio_pago': 'Efectivo', 'recibido': '3500', 'cobrada_en': self._hace(10)})
        self.assertEqual(r.status_code, 200, r.content)
        venta = Venta.objects.get(ref_caja='offline-precio-1')
        self.assertEqual((venta.total_neto, venta.detalles.get().precio_unitario), (Decimal('3500.00'), Decimal('3500.00')))

    def test_precio_inventado_se_ignora(self):
        r = self.cobrar({'ref_caja': 'offline-precio-2', 'items': [{'id': self.mango.pk, 'cantidad': 1, 'precio': 1}],
                         'medio_pago': 'Nequi'})
        self.assertEqual(r.json()['total'], 3500.0)
        # Sin ref_caja tampoco se usa el precio enviado.
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 1, 'precio': 3500}], 'medio_pago': 'Nequi'})
        self.assertEqual(r.json()['total'], 3500.0)

    def test_fecha_de_cobro_imposible_no_da_500(self):
        for fecha in ('2026-02-30T10:00:00', '2026-13-45T99:00:00'):
            r = self.cobrar({'ref_caja': f'fecha-rara-{fecha[5:7]}', 'items': [{'id': self.mango.pk, 'cantidad': 1}],
                             'medio_pago': 'Nequi', 'cobrada_en': fecha})
            self.assertEqual(r.status_code, 200, fecha)

    def test_cantidad_que_se_redondea_a_cero_y_total_cero(self):
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': '0.0004'}], 'medio_pago': 'Nequi'})
        self.assertEqual(r.status_code, 400)
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('jefe_total', password='x'))
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Nequi', 'descuento': '3500'})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Venta.objects.exists())

    def test_tope_de_descuento_redondeado_hacia_abajo(self):
        # 3 × 3.500 = 10.500; el 10 % son 1.050 exactos. Con 1,5 kg (5.250) el tope es 525.
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': '1.5'}], 'medio_pago': 'Nequi', 'descuento': '526'})
        self.assertIn('$525', r.json()['error'])
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': '1.5'}], 'medio_pago': 'Nequi', 'descuento': '525'})
        self.assertEqual(r.status_code, 200)


class Revision3CierreTests(CajaBase):
    def test_fechas_fuera_de_rango_no_dan_500(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('jefe_fechas', password='x'))
        for fecha in ('9999-12-31', '0001-01-01', '1999-05-05'):
            self.assertEqual(self.client.get(reverse('op_cierre') + f'?fecha={fecha}').status_code, 200, fecha)
            self.assertEqual(self.client.get(reverse('op_cierre_excel') + f'?fecha={fecha}').status_code, 200, fecha)


class Revision3CierreExcelTests(CajaBase):
    """Revisión del 24 dic: el Excel del cierre no muestra la columna de costo al cajero y trae «Por cajero»."""

    def _libro(self):
        import openpyxl
        from io import BytesIO
        return openpyxl.load_workbook(BytesIO(self.client.get(reverse('op_cierre_excel')).content))

    def test_columnas_segun_rol_y_por_cajero(self):
        self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': 1}], 'medio_pago': 'Efectivo', 'recibido': '3500'})
        libro = self._libro()
        encabezados = [c.value for c in libro['Mermas'][1]]
        self.assertNotIn('Valor a costo', encabezados)
        resumen = [c.value for c in libro['Resumen']['A']]
        self.assertIn('Por cajero', resumen)
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('jefe_xls', password='x'))
        self.assertIn('Valor a costo', [c.value for c in self._libro()['Mermas'][1]])

    def test_habladores_sin_productos_sin_precio(self):
        sin_precio = Producto.objects.create(nombre='Bandeja', categoria=self.mango.categoria, costo_compra=Decimal('0'),
                                             precio_venta_unitario=Decimal('0'), estado='Próximamente')
        r = self.client.get(reverse('op_habladores') + f'?ids={self.mango.pk},{sin_precio.pk}')
        self.assertEqual([p.pk for p in r.context['productos']], [self.mango.pk])


class Verificacion3CajaTests(Revision3CajaTests):
    """Verificación del 24 dic: números enormes, ofertas vencidas y precio anterior dentro del tope."""

    def test_cantidad_o_precio_enormes_dan_400(self):
        for valor in ('1e25', '1e30'):
            r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': valor}], 'medio_pago': 'Nequi'})
            self.assertEqual(r.status_code, 400, valor)
        r = self.cobrar({'ref_caja': 'enorme-1', 'cobrada_en': self._hace(5),
                         'items': [{'id': self.mango.pk, 'cantidad': 1, 'precio': '1e26'}], 'medio_pago': 'Nequi'})
        self.assertEqual(r.json()['total'], 3500.0)

    def test_oferta_que_no_esta_vigente_no_se_acepta(self):
        Producto.objects.filter(pk=self.mango.pk).update(en_oferta=False, precio_oferta=Decimal('1000'))
        r = self.cobrar({'ref_caja': 'oferta-vieja', 'cobrada_en': self._hace(5),
                         'items': [{'id': self.mango.pk, 'cantidad': 1, 'precio': 1000}], 'medio_pago': 'Nequi'})
        self.assertEqual(r.json()['total'], 3500.0)

    def test_precio_anterior_cuenta_dentro_del_tope_y_exige_venta_sin_conexion(self):
        Producto.objects.filter(pk=self.mango.pk).update(precio_venta_anterior=Decimal('2000'),
                                                         precio_venta_unitario=Decimal('3500'))
        r = self.cobrar({'ref_caja': 'anterior-1', 'cobrada_en': self._hace(5),
                         'items': [{'id': self.mango.pk, 'cantidad': 1, 'precio': 2000}], 'medio_pago': 'Nequi'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('precio anterior', r.json()['error'])
        # Sin hora de cobro pasada no es una venta sin conexión: se cobra el precio actual.
        r = self.cobrar({'ref_caja': 'anterior-2', 'items': [{'id': self.mango.pk, 'cantidad': 1, 'precio': 2000}],
                         'medio_pago': 'Nequi'})
        self.assertEqual(r.json()['total'], 3500.0)

    def test_cambio_en_pesos_enteros(self):
        r = self.cobrar({'items': [{'id': self.mango.pk, 'cantidad': '1.267'}], 'medio_pago': 'Efectivo',
                         'recibido': '4435'})
        self.assertEqual(r.json()['cambio'], 0.0)
