"""Comando simular_ventas: datos realistas para probar el panel."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import F
from django.test import TestCase, override_settings
from django.utils import timezone

from principal.models import Cliente, Producto, Venta
from principal.servicios.metricas import _calcular_metricas_reales


@override_settings(DEBUG=True)
class SimularVentasTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_superuser('admin_sim', 'sim@fruteria.co', 'Clave#Admin2026')

    def _simular(self, *args):
        salida = StringIO()
        call_command('simular_ventas', *args, stdout=salida)
        return salida.getvalue()

    def test_crea_catalogo_clientes_y_ventas_coherentes(self):
        salida = self._simular('--dias', '14', '--semilla', '3')
        self.assertIn('Listo:', salida)
        self.assertGreaterEqual(Producto.objects.count(), 20)
        self.assertGreaterEqual(set(Producto.objects.values_list('unidad_medida', flat=True)), {'kg', 'lb', 'und', 'bandeja'})
        self.assertEqual(Cliente.objects.count(), 30)
        self.assertGreater(Venta.objects.count(), 100)
        self.assertFalse(Venta.objects.filter(fecha_venta__gt=timezone.now()).exists())
        # Cada venta tiene productos y su subtotal cuadra con sus líneas.
        self.assertFalse(Venta.objects.filter(num_lineas=0).exists())
        self.assertFalse(Venta.objects.exclude(subtotal=F('subtotal_lineas')).exists())
        self.assertFalse(Venta.objects.exclude(total_neto=F('subtotal') - F('descuento')).exists())
        m = _calcular_metricas_reales()
        self.assertGreater(m['periodos_comparados']['general']['ganancia'], 0)
        # La bodega queda con lotes en distintos colores y mermas, sin cambiar el stock.
        from principal.models import LoteProducto, MovimientoInventario
        from principal.servicios.inventario import nivel_vencimiento
        self.assertIn('lotes en bodega', salida)
        niveles = {nivel_vencimiento(l.fecha_vencimiento) for l in LoteProducto.objects.all()}
        self.assertGreaterEqual(len(niveles), 2)
        for p in Producto.objects.filter(lotes__isnull=False).distinct():
            self.assertEqual(sum(l.cantidad_disponible for l in p.lotes.all()), p.stock_actual)
        self.assertTrue(MovimientoInventario.objects.filter(tipo='merma').exists())
        # Volver a simular no duplica los lotes.
        antes = LoteProducto.objects.count()
        self._simular('--dias', '2', '--semilla', '4')
        self.assertEqual(LoteProducto.objects.count(), antes)

    def test_fines_de_semana_venden_mas(self):
        self._simular('--dias', '56', '--semilla', '5')
        por_dia = {}
        for v in Venta.objects.all():
            dia = timezone.localtime(v.fecha_venta).weekday()
            por_dia[dia] = por_dia.get(dia, 0) + 1
        self.assertGreater(por_dia.get(5, 0), por_dia.get(1, 0))

    def test_misma_semilla_mismos_datos(self):
        self._simular('--dias', '5', '--semilla', '9')
        primero = list(Venta.objects.order_by('pk').values_list('total_neto', flat=True))
        self._simular('--dias', '5', '--semilla', '9', '--reemplazar')
        segundo = list(Venta.objects.order_by('pk').values_list('total_neto', flat=True))
        self.assertEqual(primero, segundo)

    def test_sin_catalogo_y_sin_productos_falla_con_mensaje(self):
        with self.assertRaisesMessage(CommandError, 'poblar_bd'):
            self._simular('--sin-catalogo')

    def test_valida_rango_de_dias(self):
        with self.assertRaises(CommandError):
            self._simular('--dias', '0')

    @override_settings(DEBUG=False)
    def test_no_corre_en_produccion(self):
        with self.assertRaisesMessage(CommandError, 'DJANGO_DEBUG=True'):
            self._simular()
        self.assertEqual(Venta.objects.count(), 0)


class PoblarBdTests(TestCase):
    def test_carga_datos_iniciales_y_ventas_de_demostracion(self):
        salida = StringIO()
        call_command('poblar_bd', stdout=salida)
        self.assertIn('BASE DE DATOS SINCRONIZADA', salida.getvalue())
        self.assertGreater(Producto.objects.count(), 0)
        self.assertGreater(Venta.objects.count(), 0)
