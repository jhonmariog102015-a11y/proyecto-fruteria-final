"""
Métricas del panel calculadas en la base de datos, resumen de líneas de cada venta
y totales de venta recalculados en el servidor.
"""

import json
from datetime import datetime, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from principal.models import Categoria, DetalleVenta, Producto, Venta, recalcular_resumen_ventas
from principal.servicios import metricas, respaldos


def _a_las(fecha, hora=12):
    return timezone.make_aware(datetime.combine(fecha, datetime.min.time()) + timedelta(hours=hora))


class BaseVentas(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('admin_sql', 'sql@fruteria.co', 'Clave#Admin2026')
        cat = Categoria.objects.create(nombre='Frutas')
        self.mango = Producto.objects.create(
            categoria=cat, nombre='Mango', precio_venta_unitario=Decimal('4000'),
            costo_compra=Decimal('2500'), stock_actual=Decimal('100'),
        )
        self.lulo = Producto.objects.create(
            categoria=cat, nombre='Lulo', precio_venta_unitario=Decimal('6000'),
            costo_compra=Decimal('3000'), stock_actual=Decimal('100'),
        )
        self.hoy = timezone.localdate()

    def venta(self, lineas, fecha=None, descuento='0', estado='Completada', medio='Efectivo'):
        v = Venta.objects.create(
            id_usuario_cajero=self.admin, estado_venta=estado, medio_pago=medio,
            fecha_venta=fecha or timezone.now(),
        )
        bruto = Decimal('0')
        for prod, cant, precio, costo in lineas:
            sub = round(Decimal(cant) * Decimal(precio), 2)
            bruto += sub
            DetalleVenta.objects.create(
                venta=v, producto=prod, nombre_producto=prod.nombre if prod else 'Varios',
                cantidad=Decimal(cant), precio_unitario=Decimal(precio), costo_unitario=Decimal(costo), subtotal=sub,
            )
        v.subtotal, v.descuento = bruto, Decimal(descuento)
        v.total_neto = bruto - Decimal(descuento)
        v.save()
        return v


class ResumenLineasTests(BaseVentas):
    def test_las_senales_mantienen_el_resumen_de_la_venta(self):
        v = self.venta([(self.mango, '2', '4000', '2500'), (self.lulo, '1.5', '6000', '3000')])
        v.refresh_from_db()
        self.assertEqual(v.num_lineas, 2)
        self.assertEqual(v.subtotal_lineas, Decimal('17000.00'))
        self.assertEqual(v.costo_lineas, Decimal('9500.00'))
        v.detalles.filter(producto=self.lulo).delete()
        v.refresh_from_db()
        self.assertEqual((v.num_lineas, v.costo_lineas), (1, Decimal('5000.00')))

    def test_guardar_una_instancia_vieja_no_pisa_el_resumen(self):
        v = Venta.objects.create(id_usuario_cajero=self.admin, subtotal=0, total_neto=0)
        vieja = Venta.objects.get(pk=v.pk)
        DetalleVenta.objects.create(venta=v, producto=self.mango, cantidad=1, precio_unitario=4000, costo_unitario=2500, subtotal=4000)
        vieja.medio_pago = 'Nequi'
        vieja.save()
        v.refresh_from_db()
        self.assertEqual((v.num_lineas, v.costo_lineas, v.medio_pago), (1, Decimal('2500.00'), 'Nequi'))

    def test_recalcular_resumen_ventas_repara_datos_cargados_sin_senales(self):
        v = self.venta([(self.mango, '3', '4000', '2500')])
        Venta.objects.filter(pk=v.pk).update(num_lineas=0, costo_lineas=0, subtotal_lineas=0)
        recalcular_resumen_ventas()
        v.refresh_from_db()
        self.assertEqual((v.num_lineas, v.costo_lineas, v.subtotal_lineas), (1, Decimal('7500.00'), Decimal('12000.00')))

    def test_restaurar_copia_recalcula_el_resumen(self):
        self.venta([(self.mango, '2', '4000', '2500')])
        paquete = respaldos.leer_respaldo(respaldos.crear_respaldo('clave-de-prueba-123'), 'clave-de-prueba-123')
        for fila in paquete['datos']:  # Simula una copia hecha antes de existir el resumen.
            if fila['model'] == 'principal.venta':
                for campo in ('costo_lineas', 'subtotal_lineas', 'num_lineas'):
                    fila['fields'].pop(campo, None)
        respaldos.restaurar_respaldo(paquete)
        v = Venta.objects.get()
        self.assertEqual((v.num_lineas, v.costo_lineas), (1, Decimal('5000.00')))


class MetricasSqlTests(BaseVentas):
    def test_periodos_y_comparativos(self):
        self.venta([(self.mango, '1', '4000', '2500')], fecha=_a_las(self.hoy, 1))
        self.venta([(self.lulo, '2', '6000', '3000')], fecha=_a_las(self.hoy - timedelta(days=1)))
        hace_un_anio = self.hoy.replace(year=self.hoy.year - 1)
        self.venta([(self.mango, '1', '4000', '2500')], fecha=_a_las(hace_un_anio))
        self.venta([(self.mango, '5', '4000', '2500')], estado='Anulada')
        self.venta([(self.mango, '5', '4000', '2500')], estado='Pendiente')
        m = metricas._calcular_metricas_reales()
        dia = m['periodos_comparados']['dia']
        self.assertEqual((dia['ventas'], dia['ingresos'], dia['ganancia']), (1, 4000.0, 1500.0))
        self.assertEqual(dia['anterior']['ingresos'], 12000.0)
        general = m['periodos_comparados']['general']
        self.assertEqual((general['ventas'], general['ingresos'], general['costo']), (3, 20000.0, 11000.0))
        self.assertEqual(m['periodos_comparados']['anio']['anterior']['ventas'], 1 if hace_un_anio.year == self.hoy.year - 1 else 0)
        self.assertEqual(m['total_ventas_anuladas'], 1)
        self.assertEqual(m['pendientes']['ventas_pendientes'], 1)
        serie = {d['fecha']: d for d in m['serie_30_dias']}
        self.assertEqual(serie[self.hoy.isoformat()]['ingresos'], 4000.0)
        self.assertEqual(len(m['serie_30_dias']), 30)

    def test_descuento_se_reparte_en_el_top_de_productos(self):
        self.venta([(self.mango, '1', '4000', '2500'), (self.lulo, '1', '6000', '3000')], descuento='1000')
        m = metricas._calcular_metricas_reales()
        top = {t['nombre']: t for t in m['top_productos']['dia']}
        self.assertAlmostEqual(top['Mango']['ingresos'], 3600.0)
        self.assertAlmostEqual(top['Lulo']['ingresos'], 5400.0)
        suma_ganancia = sum(t['ganancia'] for t in top.values())
        self.assertAlmostEqual(suma_ganancia, m['periodos_comparados']['dia']['ganancia'])

    def test_venta_sin_detalle_usa_ganancia_estimada(self):
        Venta.objects.create(id_usuario_cajero=self.admin, subtotal=10000, total_neto=10000)
        m = metricas._calcular_metricas_reales()
        fila = m['ventas_json'][0]
        self.assertFalse(fila['es_ganancia_exacta'])
        self.assertAlmostEqual(fila['ganancia_estimada'], m['periodos_comparados']['general']['ganancia'])

    def test_medios_de_pago_normalizados(self):
        self.venta([(self.mango, '1', '4000', '2500')], medio=' Nequi ')
        self.venta([(self.mango, '1', '4000', '2500')], medio='Nequi')
        self.venta([(self.mango, '1', '4000', '2500')], medio='')
        medios = {x['medio']: x for x in metricas._calcular_metricas_reales()['medios_pago']['dia']}
        self.assertEqual(medios['Nequi']['ventas'], 2)
        self.assertEqual(medios['Efectivo']['ventas'], 1)

    def test_historial_del_panel_se_recorta_a_las_mas_recientes(self):
        for i in range(5):
            self.venta([(self.mango, '1', '4000', '2500')], fecha=timezone.now() - timedelta(minutes=i))
        with mock.patch.object(metricas, 'LIMITE_VENTAS_PANEL', 3):
            m = metricas._calcular_metricas_reales()
        self.assertEqual(len(m['ventas_json']), 3)
        self.assertEqual(m['periodos_comparados']['general']['ventas'], 5)

    def test_numero_de_consultas_no_crece_con_las_ventas(self):
        self.venta([(self.mango, '1', '4000', '2500')])
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as pocas:
            metricas._calcular_metricas_reales()
        for _ in range(40):
            self.venta([(self.mango, '1', '4000', '2500'), (self.lulo, '1', '6000', '3000')])
        with CaptureQueriesContext(connection) as muchas:
            metricas._calcular_metricas_reales()
        self.assertEqual(len(pocas), len(muchas))

    def test_api_reutiliza_el_payload_en_cache(self):
        self.client.force_login(self.admin)
        url = reverse('api_estado_tiempo_real')
        primera = self.client.get(url).json()
        self.assertIn('limite_ventas_panel', primera)
        segunda = self.client.get(url, {'version': primera['version']}).json()
        self.assertTrue(segunda['sin_cambios'])
        self.venta([(self.mango, '1', '4000', '2500')])  # la señal invalida la caché
        tercera = self.client.get(url, {'version': primera['version']}).json()
        self.assertNotIn('sin_cambios', tercera)


class TotalesVentaServidorTests(BaseVentas):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_subtotal_del_formulario_se_ignora_si_hay_productos(self):
        items = [{'id': self.mango.pk, 'cantidad': '2', 'precio': '1'}]  # precio manipulado
        self.client.post(reverse('dashboard_crear_venta'), {
            'subtotal': '5', 'descuento': '500', 'items_json': json.dumps(items), 'estado_venta': 'Completada',
        })
        v = Venta.objects.get()
        self.assertEqual(v.subtotal, Decimal('8000.00'))
        self.assertEqual(v.total_neto, Decimal('7500.00'))
        self.assertEqual(v.detalles.get().precio_unitario, Decimal('4000.00'))

    def test_venta_rapida_sin_productos_conserva_el_monto_digitado(self):
        self.client.post(reverse('dashboard_crear_venta'), {'subtotal': '12000', 'descuento': '2000'})
        v = Venta.objects.get()
        self.assertEqual((v.subtotal, v.total_neto, v.num_lineas), (Decimal('12000.00'), Decimal('10000.00'), 0))

    def test_editar_venta_con_productos_solo_cambia_descuento(self):
        v = self.venta([(self.mango, '2', '4000', '2500')])
        self.client.post(reverse('dashboard_editar_venta', args=[v.pk]), {
            'subtotal': '999999', 'descuento': '9000', 'estado_venta': 'Completada',
        })
        v.refresh_from_db()
        self.assertEqual((v.subtotal, v.descuento, v.total_neto), (Decimal('8000.00'), Decimal('8000.00'), Decimal('0.00')))
