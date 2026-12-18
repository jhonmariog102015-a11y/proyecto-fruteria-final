"""Migración 0018: quita el kardex sin perder las mermas ni de qué lote salió cada venta."""

from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

ANTES = [('principal', '0017_venta_ref_caja')]
DESPUES = [('principal', '0018_quitar_kardex')]


class MigracionQuitarKardexTests(TransactionTestCase):
    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def _migrar(self, destino):
        executor = MigrationExecutor(connection)
        executor.migrate(destino)
        return executor.loader.project_state(destino).apps

    def test_pasa_mermas_y_lotes_de_venta(self):
        apps = self._migrar(ANTES)
        Categoria = apps.get_model('principal', 'Categoria')
        Producto = apps.get_model('principal', 'Producto')
        Lote = apps.get_model('principal', 'LoteProducto')
        Venta = apps.get_model('principal', 'Venta')
        Detalle = apps.get_model('principal', 'DetalleVenta')
        Mov = apps.get_model('principal', 'MovimientoInventario')
        User = apps.get_model('auth', 'User')

        cajero = User.objects.create(username='caja')
        cat = Categoria.objects.create(nombre='Frutas')
        prod = Producto.objects.create(categoria=cat, nombre='Mango', precio_venta_unitario=Decimal('3000'),
                                       costo_compra=Decimal('1500'), stock_actual=Decimal('5'))
        pronto = Lote.objects.create(producto=prod, cantidad_inicial=Decimal('3'), cantidad_disponible=Decimal('0'))
        tardio = Lote.objects.create(producto=prod, cantidad_inicial=Decimal('9'), cantidad_disponible=Decimal('5'))
        venta = Venta.objects.create(id_usuario_cajero=cajero, subtotal=Decimal('1'), total_neto=Decimal('1'), estado_venta='Completada',
                                     stock_descontado=True)
        # Dos líneas del mismo producto: 4 y 2 kg. Salieron 3 del lote pronto y 3 del tardío.
        linea1 = Detalle.objects.create(venta=venta, producto=prod, cantidad=Decimal('4'))
        linea2 = Detalle.objects.create(venta=venta, producto=prod, cantidad=Decimal('2'))
        anulada = Venta.objects.create(id_usuario_cajero=cajero, subtotal=Decimal('1'), total_neto=Decimal('1'), estado_venta='Anulada')
        linea_anulada = Detalle.objects.create(venta=anulada, producto=prod, cantidad=Decimal('1'))
        ahora = timezone.now()
        comunes = dict(producto=prod, fecha=ahora, saldo=Decimal('0'), costo_unitario=Decimal('1500'))
        Mov.objects.create(tipo='venta', venta=venta, lote=pronto, cantidad=Decimal('-3'), **comunes)
        Mov.objects.create(tipo='venta', venta=venta, lote=tardio, cantidad=Decimal('-3'), **comunes)
        Mov.objects.create(tipo='venta', venta=anulada, lote=tardio, cantidad=Decimal('-1'), **comunes)
        Mov.objects.create(tipo='devolucion', venta=anulada, lote=tardio, cantidad=Decimal('1'), **comunes)
        Mov.objects.create(tipo='merma', motivo='maduro', lote=tardio, cantidad=Decimal('-0.5'), nota='Blando',
                           **comunes)
        Mov.objects.create(tipo='merma', motivo='', cantidad=Decimal('-1'), **comunes)
        Mov.objects.create(tipo='entrada', lote=tardio, cantidad=Decimal('9'), **comunes)

        apps = self._migrar(DESPUES)
        Merma = apps.get_model('principal', 'Merma')
        Detalle = apps.get_model('principal', 'DetalleVenta')
        self.assertEqual(
            list(Merma.objects.order_by('cantidad').values_list('cantidad', 'motivo', 'lote_id', 'nota')),
            [(Decimal('0.500'), 'maduro', tardio.pk, 'Blando'), (Decimal('1.000'), 'otro', None, '')])
        self.assertEqual(Detalle.objects.get(pk=linea1.pk).lotes_salida,
                         [{'lote': pronto.pk, 'cantidad': '3.000'}, {'lote': tardio.pk, 'cantidad': '1.000'}])
        self.assertEqual(Detalle.objects.get(pk=linea2.pk).lotes_salida, [{'lote': tardio.pk, 'cantidad': '2.000'}])
        self.assertEqual(Detalle.objects.get(pk=linea_anulada.pk).lotes_salida, [])
        self.assertNotIn('movimientos_inventario', connection.introspection.table_names())

    def test_deshacer_devuelve_las_mermas_al_kardex(self):
        apps = self._migrar(DESPUES)
        Categoria = apps.get_model('principal', 'Categoria')
        Producto = apps.get_model('principal', 'Producto')
        Merma = apps.get_model('principal', 'Merma')
        cat = Categoria.objects.create(nombre='Frutas')
        prod = Producto.objects.create(categoria=cat, nombre='Pera', precio_venta_unitario=Decimal('3000'),
                                       costo_compra=Decimal('1500'))
        Merma.objects.create(producto=prod, motivo='danado', cantidad=Decimal('2'), costo_unitario=Decimal('1500'))

        apps = self._migrar(ANTES)
        Mov = apps.get_model('principal', 'MovimientoInventario')
        mov = Mov.objects.get()
        self.assertEqual((mov.tipo, mov.motivo, mov.cantidad), ('merma', 'danado', Decimal('-2.000')))
