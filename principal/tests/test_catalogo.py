"""Arreglos de datos del catálogo: línea de cada producto y categorías repetidas."""

import csv
import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from principal.forms import CategoriaForm, ProductoForm
from principal.models import Categoria, Producto
from principal.servicios.catalogo import clave_categoria


def _producto(nombre, categoria, tipo='P'):
    return Producto.objects.create(nombre=nombre, categoria=categoria, tipo_item=tipo, costo_compra=Decimal('100'),
                                   precio_venta_unitario=Decimal('200'))


class ClasificarProductosTests(TestCase):
    def setUp(self):
        self.granos = Categoria.objects.create(nombre='Granos y Abarrotes')
        self.empaques = Categoria.objects.create(nombre='Empaques e Insumos')
        self.citricos = Categoria.objects.create(nombre='Cítricos')
        self.rara = Categoria.objects.create(nombre='Varios')
        self.arroz = _producto('Arroz', self.granos)
        self.bolsa = _producto('BOLSA KILO', self.empaques)
        self.limon = _producto('Limón', self.citricos)
        self.vaso = _producto('VASO 7 OZ', self.rara)
        self.otro = _producto('Cosa rara', self.rara, tipo='O')
        self.tmp = tempfile.TemporaryDirectory()
        self.archivo = Path(self.tmp.name) / 'propuesta.csv'

    def tearDown(self):
        self.tmp.cleanup()

    def _correr(self, *args):
        salida = StringIO()
        call_command('clasificar_productos', '--archivo', str(self.archivo), *args, stdout=salida)
        return salida.getvalue()

    def test_revision_no_cambia_nada_y_deja_el_csv(self):
        salida = self._correr()
        self.assertIn('3 cambiarían de línea', salida)
        self.assertIn('Solo revisión', salida)
        self.assertIn('dejan de verse en la tienda', salida)
        self.assertEqual(set(Producto.objects.values_list('tipo_item', flat=True)), {'P', 'O'})
        with open(self.archivo, encoding='utf-8-sig') as f:
            filas = {f['Producto']: f for f in csv.DictReader(f, delimiter=';')}
        self.assertEqual((filas['Arroz']['Tipo propuesto'], filas['Arroz']['Cambia']), ('G', 'Sí'))
        self.assertEqual(filas['BOLSA KILO']['Tipo propuesto'], 'E')
        self.assertEqual((filas['Limón']['Tipo propuesto'], filas['Limón']['Cambia']), ('P', 'No'))
        self.assertEqual(filas['VASO 7 OZ']['Tipo propuesto'], 'E')  # por el nombre
        self.assertEqual(filas['Cosa rara']['Tipo propuesto'], 'O')  # sin regla: igual
        self.assertIn('no tiene regla', filas['Cosa rara']['Motivo'])

    def test_aplicar_guarda_los_tipos(self):
        self.assertIn('3 producto(s) actualizados', self._correr('--aplicar'))
        tipos = dict(Producto.objects.values_list('nombre', 'tipo_item'))
        self.assertEqual(tipos, {'Arroz': 'G', 'BOLSA KILO': 'E', 'Limón': 'P', 'VASO 7 OZ': 'E', 'Cosa rara': 'O'})
        self.bolsa.refresh_from_db()
        self.assertFalse(self.bolsa.visible_en_tienda)

    def test_producto_nuevo_obliga_a_elegir_la_linea(self):
        datos = {'nombre': 'Lenteja', 'categoria': self.granos.pk, 'precio_venta_unitario': '3000', 'stock_actual': '0'}
        self.assertIn('tipo_item', ProductoForm(datos).errors)
        self.assertNotIn('tipo_item', ProductoForm({**datos, 'tipo_item': 'G'}).errors)
        # Al editar se conserva la que tenía.
        editar = ProductoForm({**datos, 'nombre': 'Arroz'}, instance=self.arroz)
        self.assertNotIn('tipo_item', editar.errors)


class CategoriasRepetidasTests(TestCase):
    def test_clave_ignora_mayusculas_tildes_y_espacios(self):
        self.assertEqual(clave_categoria('  Cítricos '), clave_categoria('CITRICOS'))

    def test_la_base_no_admite_repetidas(self):
        Categoria.objects.create(nombre='Frutas')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Categoria.objects.create(nombre=' frutas ')

    def test_formulario_avisa_aunque_cambie_la_tilde(self):
        Categoria.objects.create(nombre='Cítricos')
        self.assertIn('nombre', CategoriaForm({'nombre': 'citricos'}).errors)
        cat = Categoria.objects.get()
        self.assertTrue(CategoriaForm({'nombre': 'Cítricos', 'descripcion': 'x'}, instance=cat).is_valid())

    def test_comando_une_las_que_solo_cambian_en_tildes(self):
        conservar = Categoria.objects.create(nombre='Exóticas')
        otra = Categoria.objects.create(nombre='Exoticas')
        _producto('Pitahaya', conservar)
        _producto('Granadilla', conservar)
        _producto('Uchuva', otra)
        salida = StringIO()
        call_command('unir_categorias', stdout=salida)
        self.assertIn('Solo revisión', salida.getvalue())
        self.assertEqual(Categoria.objects.count(), 2)
        call_command('unir_categorias', '--aplicar', stdout=StringIO())
        self.assertEqual(list(Categoria.objects.values_list('pk', flat=True)), [conservar.pk])
        self.assertEqual(Producto.objects.filter(categoria=conservar).count(), 3)
        salida = StringIO()
        call_command('unir_categorias', stdout=salida)
        self.assertIn('No hay categorías repetidas', salida.getvalue())


class MigracionCategoriasTests(TransactionTestCase):
    ANTES = [('principal', '0020_motivo_merma_conteo')]
    DESPUES = [('principal', '0021_categorias_sin_repetir')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_une_las_repetidas_antes_de_la_restriccion(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.ANTES)
        apps = executor.loader.project_state(self.ANTES).apps
        Cat = apps.get_model('principal', 'Categoria')
        Prod = apps.get_model('principal', 'Producto')
        vieja = Cat.objects.create(nombre='Cítricos')
        nueva = Cat.objects.create(nombre='Cítricos')
        sola = Cat.objects.create(nombre='Frutas')
        Prod.objects.create(nombre='Limón', categoria=nueva, costo_compra=1, precio_venta_unitario=2)
        Prod.objects.create(nombre='Naranja', categoria=nueva, costo_compra=1, precio_venta_unitario=2)
        Prod.objects.create(nombre='Toronja', categoria=vieja, costo_compra=1, precio_venta_unitario=2)

        executor = MigrationExecutor(connection)
        executor.migrate(self.DESPUES)
        apps = executor.loader.project_state(self.DESPUES).apps
        Cat = apps.get_model('principal', 'Categoria')
        Prod = apps.get_model('principal', 'Producto')
        self.assertEqual(sorted(Cat.objects.values_list('pk', flat=True)), sorted([nueva.pk, sola.pk]))
        self.assertEqual(Prod.objects.filter(categoria_id=nueva.pk).count(), 3)


class Revision3ComandosTests(TestCase):
    """Revisión del 24 dic: /admin/ valida categorías repetidas y diagrama_er --revisar pide archivo."""

    def test_admin_no_crea_categoria_repetida(self):
        from principal.admin import CategoriaAdminForm
        Categoria.objects.create(nombre='Frutas')
        form = CategoriaAdminForm(data={'nombre': '  frutas ', 'descripcion': ''})
        self.assertFalse(form.is_valid())

    def test_diagrama_revisar_sin_archivo(self):
        from django.core.management import CommandError, call_command
        with self.assertRaises(CommandError):
            call_command('diagrama_er', revisar=True)
