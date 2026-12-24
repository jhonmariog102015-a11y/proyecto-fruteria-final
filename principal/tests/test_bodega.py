"""Bodega: lotes con vencimiento (FEFO), mermas, conteos y reabastecimiento."""

import json
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from principal.models import (
    Categoria, DetalleVenta, LoteProducto, Merma, PedidoProveedor, Producto, Proveedor, Venta,
)
from principal.servicios import inventario


def _producto(nombre='Banano', stock='0', vida=5, **extra):
    cat, _ = Categoria.objects.get_or_create(nombre='Frutas')
    datos = dict(categoria=cat, nombre=nombre, precio_venta_unitario=Decimal('3000'), costo_compra=Decimal('1500'),
                 stock_actual=Decimal(stock), vida_util_dias=vida, unidad_medida='kg')
    datos.update(extra)
    return Producto.objects.create(**datos)


def _bloqueado(producto):
    return Producto.objects.select_for_update().get(pk=producto.pk)


class ServicioInventarioTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('bodega', password='x', is_staff=True)
        self.prod = _producto()
        self.hoy = timezone.localdate()

    def _entrada(self, cantidad, vence_en=None, costo=None):
        with transaction.atomic():
            p = _bloqueado(self.prod)
            vence = self.hoy + timedelta(days=vence_en) if vence_en is not None else None
            inventario.registrar_entrada(p, cantidad, self.user, fecha_vencimiento=vence, costo_unitario=costo)
        self.prod.refresh_from_db()
        return LoteProducto.objects.filter(producto=self.prod).order_by('-pk').first()

    def test_entrada_crea_lote_con_vencimiento_sugerido(self):
        with transaction.atomic():
            creado = inventario.registrar_entrada(_bloqueado(self.prod), Decimal('10'), self.user)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('10.000'))
        lote = LoteProducto.objects.get(producto=self.prod)
        self.assertEqual(creado, lote)
        self.assertEqual(lote.fecha_vencimiento, self.hoy + timedelta(days=5))
        self.assertEqual((lote.cantidad_inicial, lote.cantidad_disponible), (Decimal('10.000'), Decimal('10.000')))
        self.assertEqual(lote.costo_unitario, Decimal('1500.00'))

    def test_producto_sin_vida_util_no_vence(self):
        self.prod.vida_util_dias = 0
        self.prod.save()
        lote = self._entrada(Decimal('4'))
        self.assertIsNone(lote.fecha_vencimiento)

    def test_salida_toma_primero_el_lote_que_vence_antes(self):
        tardio = self._entrada(Decimal('5'), vence_en=6)
        pronto = self._entrada(Decimal('3'), vence_en=1)
        with transaction.atomic():
            self.assertEqual(inventario.ajustar_por_conteo(_bloqueado(self.prod), Decimal('4'), self.user),
                             Decimal('-4.000'))
        pronto.refresh_from_db()
        tardio.refresh_from_db()
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('4.000'))
        self.assertEqual(pronto.cantidad_disponible, Decimal('0.000'))
        self.assertEqual(tardio.cantidad_disponible, Decimal('4.000'))

    def test_venta_mayor_que_los_lotes_queda_sin_lote(self):
        lote = self._entrada(Decimal('2'), vence_en=3)
        venta = Venta.objects.create(id_usuario_cajero=self.user, subtotal=Decimal('1'), total_neto=Decimal('1'),
                                     estado_venta='Completada')
        detalle = DetalleVenta.objects.create(venta=venta, producto=self.prod, cantidad=Decimal('5'),
                                              precio_unitario=Decimal('3000'))
        with transaction.atomic():
            inventario.descontar_detalle(detalle, _bloqueado(self.prod))
        self.prod.refresh_from_db()
        detalle.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('-3.000'))
        self.assertEqual(self.prod.estado, 'Agotado')
        # Solo se anota lo que salió de un lote; los 3 que faltaron salieron "sin lote".
        self.assertEqual(detalle.lotes_salida, [{'lote': lote.pk, 'cantidad': '2.000'}])

        with transaction.atomic():
            inventario.reintegrar_detalle(detalle, _bloqueado(self.prod))
        self.prod.refresh_from_db()
        lote.refresh_from_db()
        detalle.refresh_from_db()
        self.assertEqual((self.prod.stock_actual, self.prod.estado), (Decimal('2.000'), 'Disponible'))
        self.assertEqual(lote.cantidad_disponible, Decimal('2.000'))
        self.assertEqual(detalle.lotes_salida, [])

    def test_reintegrar_ignora_anotaciones_danadas_o_de_otro_producto(self):
        lote = self._entrada(Decimal('4'), vence_en=3)
        ajeno = _producto('Mango')
        with transaction.atomic():
            inventario.registrar_entrada(_bloqueado(ajeno), Decimal('4'), self.user)
        lote_ajeno = LoteProducto.objects.get(producto=ajeno)
        venta = Venta.objects.create(id_usuario_cajero=self.user, subtotal=Decimal('1'), total_neto=Decimal('1'),
                                     estado_venta='Completada')
        detalle = DetalleVenta.objects.create(
            venta=venta, producto=self.prod, cantidad=Decimal('1'), precio_unitario=Decimal('3000'),
            lotes_salida=[{'lote': 'x'}, {'cantidad': '1'}, {'lote': lote_ajeno.pk, 'cantidad': '1'}])
        with transaction.atomic():
            inventario.reintegrar_detalle(detalle, _bloqueado(self.prod))
        lote.refresh_from_db()
        lote_ajeno.refresh_from_db()
        self.prod.refresh_from_db()
        self.assertEqual((lote.cantidad_disponible, lote_ajeno.cantidad_disponible), (Decimal('4.000'), Decimal('4.000')))
        self.assertEqual(self.prod.stock_actual, Decimal('5.000'))

    def test_merma_valida_motivo_cantidad_y_lote(self):
        lote = self._entrada(Decimal('5'), vence_en=2)
        otro = _producto('Mango')
        with transaction.atomic():
            p = _bloqueado(self.prod)
            with self.assertRaises(inventario.ErrorInventario):
                inventario.registrar_merma(p, Decimal('1'), 'inventado', self.user)
            with self.assertRaises(inventario.ErrorInventario):
                inventario.registrar_merma(p, Decimal('0'), 'danado', self.user)
            with self.assertRaises(inventario.ErrorInventario):
                inventario.registrar_merma(p, Decimal('6'), 'danado', self.user)
            with self.assertRaises(inventario.ErrorInventario):
                inventario.registrar_merma(p, Decimal('6'), 'danado', self.user, lote=lote)
            with self.assertRaises(inventario.ErrorInventario):
                inventario.registrar_merma(_bloqueado(otro), Decimal('1'), 'danado', self.user, lote=lote)
            inventario.registrar_merma(p, Decimal('1.5'), 'danado', self.user, lote=lote, nota='Se cayó la caja')
        self.prod.refresh_from_db()
        lote.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('3.500'))
        self.assertEqual(lote.cantidad_disponible, Decimal('3.500'))
        merma = Merma.objects.get()
        self.assertEqual((merma.motivo, merma.cantidad, merma.valor, merma.lote, merma.usuario, merma.nota),
                         ('danado', Decimal('1.500'), Decimal('2250.00'), lote, self.user, 'Se cayó la caja'))

    def test_merma_que_pasa_de_un_lote_a_otro_queda_por_lote(self):
        pronto = self._entrada(Decimal('1'), vence_en=1, costo=Decimal('1000'))
        tardio = self._entrada(Decimal('5'), vence_en=4, costo=Decimal('2000'))
        with transaction.atomic():
            inventario.registrar_merma(_bloqueado(self.prod), Decimal('3'), 'maduro')
        self.assertEqual(
            list(Merma.objects.order_by('pk').values_list('lote_id', 'cantidad', 'costo_unitario', 'usuario')),
            [(pronto.pk, Decimal('1.000'), Decimal('1000.00'), None), (tardio.pk, Decimal('2.000'), Decimal('2000.00'), None)])

    def test_conteo_y_cambio_directo(self):
        self._entrada(Decimal('8'), vence_en=4)
        with transaction.atomic():
            p = _bloqueado(self.prod)
            self.assertEqual(inventario.ajustar_por_conteo(p, p.stock_actual, self.user), Decimal('0.000'))
            inventario.ajustar_por_conteo(p, Decimal('6'), self.user)
            with self.assertRaises(inventario.ErrorInventario):
                inventario.ajustar_por_conteo(p, Decimal('-1'), self.user)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('6.000'))
        self.assertEqual(LoteProducto.objects.get(producto=self.prod).cantidad_disponible, Decimal('6.000'))

        # Un formulario que ya guardó el stock: lo que sube queda sin lote, el stock no se toca.
        self.prod.stock_actual = Decimal('9')
        self.prod.save()
        self.assertEqual(inventario.registrar_cambio_directo(self.prod, Decimal('6'), self.user), Decimal('3.000'))
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('9.000'))
        self.assertEqual(LoteProducto.objects.get(producto=self.prod).cantidad_disponible, Decimal('6.000'))
        self.assertEqual(inventario.registrar_cambio_directo(self.prod, Decimal('9'), self.user), Decimal('0.000'))

        # Lo que baja sale del lote.
        self.prod.stock_actual = Decimal('4')
        self.prod.save()
        inventario.registrar_cambio_directo(self.prod, Decimal('9'), self.user)
        self.assertEqual(LoteProducto.objects.get(producto=self.prod).cantidad_disponible, Decimal('1.000'))

    def test_producto_nuevo_con_stock_abre_lote_inicial(self):
        p = _producto('Fresa', stock='7', vida=3)
        inventario.registrar_cambio_directo(p, Decimal('0'), self.user, creado=True)
        lote = LoteProducto.objects.get(producto=p)
        self.assertEqual((lote.cantidad_disponible, lote.fecha_vencimiento), (Decimal('7.000'), self.hoy + timedelta(days=3)))
        p.refresh_from_db()
        self.assertEqual(p.stock_actual, Decimal('7.000'))

    def test_niveles_de_vencimiento(self):
        self.assertIsNone(inventario.nivel_vencimiento(None, self.hoy))
        self.assertEqual(inventario.nivel_vencimiento(self.hoy - timedelta(days=1), self.hoy), 'vencido')
        self.assertEqual(inventario.nivel_vencimiento(self.hoy, self.hoy), 'rojo')
        self.assertEqual(inventario.nivel_vencimiento(self.hoy + timedelta(days=1), self.hoy), 'rojo')
        self.assertEqual(inventario.nivel_vencimiento(self.hoy + timedelta(days=3), self.hoy), 'amarillo')
        self.assertEqual(inventario.nivel_vencimiento(self.hoy + timedelta(days=4), self.hoy), 'ok')

    @override_settings(INVENTARIO_DIAS_ALERTA_ROJA=0, INVENTARIO_DIAS_ALERTA_AMARILLA=5)
    def test_umbrales_configurables_y_conteo_de_alertas(self):
        self._entrada(Decimal('1'), vence_en=-2)
        self._entrada(Decimal('1'), vence_en=0)
        self._entrada(Decimal('1'), vence_en=1)
        self._entrada(Decimal('1'), vence_en=5)
        self._entrada(Decimal('1'), vence_en=9)
        self.assertEqual(inventario.nivel_vencimiento(self.hoy + timedelta(days=1), self.hoy), 'amarillo')
        self.assertEqual(inventario.conteo_alertas_vencimiento(self.hoy), {'rojo': 2, 'amarillo': 2})


class VentasYLotesTests(TestCase):
    """Las ventas del panel descuentan de los lotes y al anularlas el stock vuelve a los mismos lotes."""

    def setUp(self):
        self.user = get_user_model().objects.create_user('caja', password='x', is_staff=True)
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=self.user).update(rol='admin')  # editar o anular ventas es de administrador
        self.client.login(username='caja', password='x')
        self.prod = _producto(stock='0')
        hoy = timezone.localdate()
        with transaction.atomic():
            p = _bloqueado(self.prod)
            inventario.registrar_entrada(p, Decimal('3'), self.user, fecha_vencimiento=hoy + timedelta(days=1))
            inventario.registrar_entrada(p, Decimal('10'), self.user, fecha_vencimiento=hoy + timedelta(days=5))
        self.pronto, self.tardio = LoteProducto.objects.order_by('fecha_vencimiento')

    def _venta(self, cantidad, estado='Completada'):
        self.client.post(reverse('dashboard_crear_venta'), {
            'items_json': json.dumps([{'id': self.prod.pk, 'cantidad': str(cantidad)}]),
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': estado,
            'subtotal': '0', 'descuento': '0',
        })
        return Venta.objects.order_by('-pk').first()

    def _disponibles(self):
        self.pronto.refresh_from_db()
        self.tardio.refresh_from_db()
        self.prod.refresh_from_db()
        return self.prod.stock_actual, self.pronto.cantidad_disponible, self.tardio.cantidad_disponible

    def test_vender_anular_y_volver_a_completar(self):
        venta = self._venta(5)
        self.assertEqual(self._disponibles(), (Decimal('8.000'), Decimal('0.000'), Decimal('8.000')))
        self.assertEqual(venta.detalles.get().lotes_salida,
                         [{'lote': self.pronto.pk, 'cantidad': '3.000'}, {'lote': self.tardio.pk, 'cantidad': '2.000'}])

        datos = {'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Anulada',
                 'subtotal': '0', 'descuento': '0'}
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), datos)
        self.assertEqual(self._disponibles(), (Decimal('13.000'), Decimal('3.000'), Decimal('10.000')))
        self.assertEqual(venta.detalles.get().lotes_salida, [])

        datos['estado_venta'] = 'Completada'
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), datos)
        self.assertEqual(self._disponibles(), (Decimal('8.000'), Decimal('0.000'), Decimal('8.000')))

    def test_editar_las_lineas_devuelve_y_vuelve_a_descontar(self):
        venta = self._venta(2)
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), {
            'items_json': json.dumps([{'id': self.prod.pk, 'cantidad': '4'}]),
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Completada',
            'subtotal': '0', 'descuento': '0',
        })
        self.assertEqual(self._disponibles(), (Decimal('9.000'), Decimal('0.000'), Decimal('9.000')))

    def test_eliminar_venta_devuelve_al_lote(self):
        admin = get_user_model().objects.create_superuser('jefe', password='x')
        venta = self._venta(1)
        self.client.force_login(admin)
        self.client.post(reverse('dashboard_eliminar_venta', args=[venta.pk]))
        self.assertEqual(self._disponibles(), (Decimal('13.000'), Decimal('3.000'), Decimal('10.000')))

    def test_anular_mandando_lineas_y_luego_eliminar_no_devuelve_dos_veces(self):
        """Hallazgo 2: editar a Anulada con items_json dejaba stock_descontado=1."""
        venta = self._venta(3)
        self.assertEqual(self._disponibles(), (Decimal('10.000'), Decimal('0.000'), Decimal('10.000')))
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), {
            'items_json': json.dumps([{'id': self.prod.pk, 'cantidad': '3'}]),
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Anulada',
            'subtotal': '0', 'descuento': '0',
        })
        venta.refresh_from_db()
        self.assertFalse(venta.stock_descontado)
        self.assertEqual(self._disponibles(), (Decimal('13.000'), Decimal('3.000'), Decimal('10.000')))
        self.client.force_login(get_user_model().objects.create_superuser('jefe_doble', password='x'))
        self.client.post(reverse('dashboard_eliminar_venta', args=[venta.pk]))
        self.assertFalse(Venta.objects.filter(pk=venta.pk).exists())
        self.assertEqual(self._disponibles(), (Decimal('13.000'), Decimal('3.000'), Decimal('10.000')))

    def test_venta_antigua_sin_lotes_anotados_se_devuelve_sin_lote(self):
        venta = Venta.objects.create(id_usuario_cajero=self.user, subtotal=Decimal('6000'), total_neto=Decimal('6000'),
                                     estado_venta='Completada', stock_descontado=True)
        DetalleVenta.objects.create(venta=venta, producto=self.prod, cantidad=Decimal('2'),
                                    precio_unitario=Decimal('3000'))
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), {
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Anulada',
            'subtotal': '0', 'descuento': '0',
        })
        self.assertEqual(self._disponibles(), (Decimal('15.000'), Decimal('3.000'), Decimal('10.000')))


class RecepcionPedidoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('bod', password='x', is_staff=True)
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=self.user).update(rol='bodeguero')
        self.client.login(username='bod', password='x')
        self.prov = Proveedor.objects.create(razon_social='Finca', nit_rut='900')
        self.prod = _producto(costo_bulto=Decimal('40000'), medida_bulto=Decimal('20'), merma_kg=Decimal('0'))

    def test_confirmar_recepcion_crea_lote_del_proveedor(self):
        pedido = PedidoProveedor.objects.create(producto=self.prod, proveedor=self.prov, cant_tibasosa=Decimal('2'),
                                                costo_bulto=Decimal('40000'))
        vence = timezone.localdate() + timedelta(days=2)
        self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.pk]),
                         {'cantidad_recibida': '2', 'fecha_vencimiento': vence.isoformat()})
        lote = LoteProducto.objects.get(producto=self.prod)
        self.assertEqual((lote.cantidad_inicial, lote.proveedor, lote.pedido, lote.fecha_vencimiento),
                         (Decimal('40.000'), self.prov, pedido, vence))
        self.assertEqual(lote.costo_unitario, Decimal('2000.00'))
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('40.000'))
        # Confirmar otra vez no suma de nuevo.
        self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.pk]), {'cantidad_recibida': '2'})
        self.assertEqual(LoteProducto.objects.filter(producto=self.prod).count(), 1)

    def test_guardar_pedido_con_recepcion_usa_vencimiento_sugerido(self):
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'producto_id': str(self.prod.pk), 'proveedor_id': str(self.prov.pk), 'cant_nobsa': '1',
            'costo_bulto': '40000', 'confirmar_recepcion_stock': 'on', 'cantidad_recibida': '1',
        })
        self.prod.refresh_from_db()
        lote = LoteProducto.objects.filter(producto=self.prod).first()
        self.assertEqual(self.prod.stock_actual, Decimal('20.000'))
        self.assertEqual(lote.fecha_vencimiento, timezone.localdate() + timedelta(days=5))
        self.assertEqual(lote.pedido.producto, self.prod)
        self.assertEqual(lote.proveedor, self.prov)


class FormulariosMuevenLotesTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('jefe', password='x', is_staff=True, is_superuser=True)
        self.client.login(username='jefe', password='x')
        self.prod = _producto(stock='0')
        with transaction.atomic():
            inventario.registrar_entrada(_bloqueado(self.prod), Decimal('5'), self.user)
        self.prod.refresh_from_db()

    def test_editar_producto_no_pisa_el_stock(self):
        """Hallazgo 8: el formulario traía el stock de cuando se abrió y borraba lo vendido."""
        from principal.forms import ProductoForm
        datos = {k: v for k, v in ProductoForm(instance=self.prod).initial.items() if v is not None}
        # Mientras el formulario está abierto, la caja vende 2.
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=Decimal('3'))
        datos.update({'stock_actual': '5', 'categoria': self.prod.categoria_id, 'vida_util_dias': '4',
                      'precio_venta_unitario': '3200'})
        for url in (reverse('dashboard_editar_producto', args=[self.prod.pk]),
                    reverse('principal:producto_editar', args=[self.prod.pk])):
            self.client.post(url, datos)
            self.prod.refresh_from_db()
            self.assertEqual(self.prod.stock_actual, Decimal('3.000'))
            self.assertEqual(self.prod.vida_util_dias, 4)
        self.assertEqual(LoteProducto.objects.get(producto=self.prod).cantidad_disponible, Decimal('5.000'))

    def test_admin_tecnico_no_cambia_el_stock_al_editar(self):
        from django.contrib.admin.sites import site
        from django.test import RequestFactory
        admin_producto = site._registry[Producto]
        request = RequestFactory().post('/admin/')
        request.user = self.user
        self.assertIn('stock_actual', admin_producto.get_readonly_fields(request, self.prod))
        self.assertNotIn('stock_actual', admin_producto.get_readonly_fields(request, None))
        self.assertNotIn('stock_actual', admin_producto.list_editable)
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=Decimal('4'))  # vendió 1
        self.prod.stock_actual = Decimal('1')
        admin_producto.save_model(request, self.prod, None, True)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('4.000'))
        # Las mermas en el admin son de solo lectura.
        self.assertFalse(site._registry[Merma].has_change_permission(request))
        self.assertFalse(site._registry[Merma].has_delete_permission(request))
        self.assertFalse(site._registry[Merma].has_add_permission(request))


class ReabastecimientoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('caja', password='x', is_staff=True)
        self.hoy = timezone.localdate()
        self.prod = _producto(stock='4', stock_minimo=Decimal('2'), costo_bulto=Decimal('30000'),
                              medida_bulto=Decimal('10'), merma_kg=Decimal('0'))
        self.quieto = _producto('Sin ventas', stock='1')

    def _vender(self, dias_atras, cantidad):
        tz = timezone.get_current_timezone()
        fecha = timezone.make_aware(datetime.combine(self.hoy - timedelta(days=dias_atras), time(12)), tz)
        venta = Venta.objects.create(id_usuario_cajero=self.user, subtotal=Decimal('1'), total_neto=Decimal('1'),
                                     estado_venta='Completada')
        Venta.objects.filter(pk=venta.pk).update(fecha_venta=fecha)
        DetalleVenta.objects.create(venta=venta, producto=self.prod, cantidad=Decimal(cantidad),
                                    precio_unitario=Decimal('3000'), costo_unitario=Decimal('1500'))

    def test_promedio_por_dia_de_la_semana_y_pedido_en_camino(self):
        for d in range(1, 15):
            dia = (self.hoy - timedelta(days=d))
            self._vender(d, '6' if dia.weekday() >= 5 else '2')
        r = inventario.sugerencias_reabastecimiento(dias=14, cobertura=7, hoy=self.hoy)
        self.assertEqual(r['dias_con_historia'], 14)
        fila = next(f for f in r['productos'] if f['producto_id'] == self.prod.pk)
        # Una semana = 5 días de 2 kg + 2 días de 6 kg = 22 kg. + mínimo 2 − stock 4 = 20 kg = 2 bultos de 10.
        self.assertAlmostEqual(fila['demanda_cobertura'], 22.0)
        self.assertAlmostEqual(fila['sugerido'], 20.0)
        self.assertEqual(fila['bultos'], 2)
        self.assertEqual(fila['costo_estimado'], 60000.0)
        self.assertEqual(fila['nivel'], 'pronto')
        self.assertNotIn(self.quieto.pk, [f['producto_id'] for f in r['productos']])

        prov = Proveedor.objects.create(razon_social='Finca', nit_rut='1')
        PedidoProveedor.objects.create(producto=self.prod, proveedor=prov, cant_fira=Decimal('1'))
        fila = next(f for f in inventario.sugerencias_reabastecimiento(14, 7, self.hoy)['productos']
                    if f['producto_id'] == self.prod.pk)
        self.assertAlmostEqual(fila['por_llegar'], 10.0)
        self.assertAlmostEqual(fila['sugerido'], 10.0)

    def test_lo_vencido_no_cuenta_como_stock_y_la_merma_suma_consumo(self):
        self._vender(1, '1')
        with transaction.atomic():
            p = _bloqueado(self.prod)
            inventario.ajustar_por_conteo(p, Decimal('0'))
            inventario.registrar_entrada(p, Decimal('3'), fecha_vencimiento=self.hoy - timedelta(days=1))
        Merma.objects.create(producto=self.prod, motivo='danado', cantidad=Decimal('1'),
                             fecha=timezone.now() - timedelta(days=1))
        fila = next(f for f in inventario.sugerencias_reabastecimiento(7, 2, self.hoy)['productos']
                    if f['producto_id'] == self.prod.pk)
        self.assertEqual(fila['stock_util'], 0.0)
        self.assertEqual(fila['vencido'], 3.0)
        self.assertEqual(fila['nivel'], 'urgente')
        self.assertAlmostEqual(fila['consumo_diario'], 2.0)

    def test_sin_bulto_configurado_se_pide_en_unidades(self):
        Producto.objects.filter(pk=self.prod.pk).update(costo_bulto=0, medida_bulto=1)
        self._vender(1, '10')
        fila = next(f for f in inventario.sugerencias_reabastecimiento(7, 2, self.hoy)['productos']
                    if f['producto_id'] == self.prod.pk)
        self.assertEqual(fila['bultos'], 0)
        self.assertEqual(fila['costo_estimado'], round(fila['sugerido'] * 1500, 2))

    def test_productos_por_unidad_se_piden_enteros(self):
        Producto.objects.filter(pk=self.prod.pk).update(unidad_medida='und', costo_bulto=0, medida_bulto=1)
        self._vender(1, '3')
        self._vender(2, '2')
        fila = next(f for f in inventario.sugerencias_reabastecimiento(7, 2, self.hoy)['productos']
                    if f['producto_id'] == self.prod.pk)
        self.assertEqual(fila['sugerido'], float(int(fila['sugerido'])))

    def test_texto_de_cantidades(self):
        self.assertEqual(inventario.texto_cantidad(Decimal('6.750')), '6,75')
        self.assertEqual(inventario.texto_cantidad(Decimal('10.000')), '10')
        self.assertEqual(inventario.texto_cantidad(Decimal('-68.500')), '-68,5')
        self.assertEqual(inventario.texto_cantidad(Decimal('100')), '100')

    def test_sin_historia(self):
        r = inventario.sugerencias_reabastecimiento(14, 3, self.hoy)
        self.assertEqual(r['dias_con_historia'], 0)
        # Solo aparece lo que está en o bajo el mínimo.
        self.assertEqual(r['productos'], [])
        self.prod.stock_actual = Decimal('1')
        self.prod.save()
        self.assertEqual(len(inventario.sugerencias_reabastecimiento(14, 3, self.hoy)['productos']), 1)


class BodegaApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('bod', password='x', is_staff=True)
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=self.user).update(rol='bodeguero')
        self.client.login(username='bod', password='x')
        self.prod = _producto(stock='0')

    def _post(self, nombre, datos, *args):
        resp = self.client.post(reverse(nombre, args=args), json.dumps(datos), content_type='application/json')
        return resp.status_code, resp.json()

    def test_requiere_personal(self):
        self.client.logout()
        for nombre in ('bodega_vencimientos', 'bodega_mermas', 'bodega_reabastecer'):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 302)
        self.assertEqual(self.client.get(reverse('bodega_lotes_producto', args=[self.prod.pk])).status_code, 302)
        self.assertEqual(self.client.get('/dashboard/bodega/kardex/exportar/').status_code, 404)
        self.assertEqual(self.client.post(reverse('bodega_merma'), '{}', content_type='application/json').status_code, 302)

    def test_entrada_merma_conteo_y_consultas(self):
        vence = (timezone.localdate() + timedelta(days=1)).isoformat()
        codigo, r = self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '12,5', 'fecha_vencimiento': vence,
                                                  'costo_unitario': '1800'})
        self.assertEqual((codigo, r['producto']['stock']), (200, 12.5))
        lote = LoteProducto.objects.get()
        self.assertEqual(lote.costo_unitario, Decimal('1800.00'))

        codigo, r = self._post('bodega_merma', {'producto': self.prod.pk, 'cantidad': '2.5', 'motivo': 'maduro',
                                                'lote': lote.pk})
        self.assertEqual((codigo, r['producto']['stock']), (200, 10.0))

        codigo, r = self._post('bodega_conteo', {'producto': self.prod.pk, 'cantidad': '9'})
        self.assertEqual((codigo, r['producto']['stock']), (200, 9.0))
        self.assertIn('-1', r['mensaje'])
        codigo, r = self._post('bodega_conteo', {'producto': self.prod.pk, 'cantidad': '9'})
        self.assertIn('coincide', r['mensaje'])

        v = self.client.get(reverse('bodega_vencimientos')).json()
        self.assertEqual(v['resumen']['rojo'], 1)
        self.assertEqual(v['lotes'][0]['disponible'], 9.0)
        self.assertEqual(v['lotes'][0]['valor'], 16200.0)

        m = self.client.get(reverse('bodega_mermas') + '?dias=7').json()
        self.assertEqual(m['dias'], 7)
        # 2,5 de merma (4.500) + 1 que faltó en el conteo (1.800), todo a costo del lote.
        self.assertEqual(m['valor_total'], 6300.0)
        self.assertEqual([x['texto'] for x in m['por_motivo']], ['Se pasó de maduro', 'Faltante en el conteo físico'])
        self.assertIsNone(m['porcentaje_sobre_vendido'])

        madura = next(x for x in m['recientes'] if x['motivo'] == 'maduro')
        self.assertEqual((madura['cantidad'], madura['lote']), (2.5, lote.codigo))
        self.assertEqual(m['por_producto'][0]['cantidad'], 3.5)

        k = self.client.get(reverse('bodega_lotes_producto', args=[self.prod.pk])).json()
        self.assertEqual([x['id'] for x in k['lotes']], [lote.pk])
        self.assertEqual((k['stock_en_lotes'], k['producto']['stock']), (9.0, 9.0))
        self.assertEqual(self.client.get(reverse('bodega_lotes_producto', args=[999])).status_code, 404)

        r = self.client.get(reverse('bodega_reabastecer') + '?dias=99&cobertura=500').json()
        self.assertEqual((r['dias'], r['cobertura']), (14, 14))

    def test_errores(self):
        self.assertEqual(self.client.post(reverse('bodega_merma'), 'no-json', content_type='application/json').status_code, 400)
        self.assertEqual(self._post('bodega_merma', {'producto': self.prod.pk, 'cantidad': 'x', 'motivo': 'danado'})[0], 400)
        self.assertEqual(self._post('bodega_merma', {'producto': 999, 'cantidad': '1', 'motivo': 'danado'})[0], 400)
        codigo, r = self._post('bodega_merma', {'producto': self.prod.pk, 'cantidad': '1', 'motivo': 'danado'})
        self.assertEqual(codigo, 400)
        self.assertIn('No hay tanto', r['error'])
        self.assertEqual(self._post('bodega_merma', {'producto': self.prod.pk, 'cantidad': '1', 'motivo': 'danado',
                                                     'lote': 77})[0], 400)
        self.assertEqual(self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '1',
                                                       'fecha_vencimiento': '31-31-2026'})[0], 400)
        self.assertEqual(self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '-1'})[0], 400)
        self.assertEqual(self._post('bodega_entrada', {'cantidad': '1'})[0], 400)
        self.assertEqual(self._post('bodega_conteo', {'producto': self.prod.pk, 'cantidad': '-2'})[0], 400)
        self.assertEqual(self._post('bodega_conteo', {'cantidad': '2'})[0], 400)
        self.assertEqual(self.client.post(reverse('bodega_conteo'), '[]', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.post(reverse('bodega_entrada'), '[]', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.get(reverse('bodega_merma')).status_code, 405)

    def test_dar_de_baja_y_cambiar_vencimiento(self):
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '4'})
        lote = LoteProducto.objects.get()
        codigo, r = self._post('bodega_lote_vencimiento', {'fecha_vencimiento': '2030-01-02'}, lote.pk)
        self.assertEqual((codigo, r['lote']['vence']), (200, '02/01/2030'))
        self.assertEqual(self._post('bodega_lote_vencimiento', {'fecha_vencimiento': 'mañana'}, lote.pk)[0], 400)
        codigo, r = self._post('bodega_lote_vencimiento', {'fecha_vencimiento': ''}, lote.pk)
        self.assertIn('sin fecha', r['mensaje'])

        codigo, r = self._post('bodega_lote_baja', {}, lote.pk)
        self.assertEqual((codigo, r['producto']['stock']), (200, 0.0))
        self.assertEqual(Merma.objects.get().motivo, 'vencido')
        self.assertEqual(self._post('bodega_lote_baja', {}, lote.pk)[0], 400)

    def test_baja_de_lote_cuando_el_sistema_ya_no_tiene_stock(self):
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '4'})
        lote = LoteProducto.objects.get()
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=0)
        codigo, r = self._post('bodega_lote_baja', {}, lote.pk)
        # Revisión del 24 dic: ya no se cierra sin dejar rastro, queda como merma del lote entero.
        self.assertIn('Se dio de baja', r['mensaje'])
        lote.refresh_from_db()
        self.assertEqual(lote.cantidad_disponible, 0)
        self.assertEqual(Merma.objects.get().cantidad, Decimal('4.000'))

    def test_alertas_de_lotes_llegan_al_panel_en_vivo(self):
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '4',
                                      'fecha_vencimiento': timezone.localdate().isoformat()})
        data = self.client.get(reverse('api_estado_tiempo_real')).json()
        self.assertEqual(data['pendientes']['lotes_rojo'], 1)
        self.assertEqual(data['pendientes']['lotes_amarillo'], 0)
        firma = data['pendientes']['firma_pedidos']
        prov = Proveedor.objects.create(razon_social='Otra finca', nit_rut='77')
        PedidoProveedor.objects.create(producto=self.prod, proveedor=prov, cant_fira=Decimal('1'))
        data = self.client.get(reverse('api_estado_tiempo_real')).json()
        self.assertNotEqual(data['pendientes']['firma_pedidos'], firma)


class BorradoProtegidoTests(TestCase):
    """M1: borrar una categoría o un producto con lotes no se lleva el historial en cascada."""

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('jefe_m1', password='x')
        self.client.force_login(self.admin)
        self.prod = _producto(stock='0')
        with transaction.atomic():
            inventario.registrar_entrada(_bloqueado(self.prod), Decimal('3'), self.admin)

    def test_categoria_con_productos_no_se_borra(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.prod.categoria.delete()
        self.assertTrue(Producto.objects.filter(pk=self.prod.pk).exists())

    def test_lotes_no_se_borran_en_cascada(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            Producto.objects.filter(pk=self.prod.pk).delete()
        self.assertEqual(LoteProducto.objects.filter(producto=self.prod).count(), 1)

    def test_producto_con_mermas_no_se_borra_y_conserva_sus_lotes(self):
        with transaction.atomic():
            inventario.registrar_merma(_bloqueado(self.prod), Decimal('1'), 'danado', self.admin)
        for url in (reverse('dashboard_eliminar_producto', args=[self.prod.pk]),
                    reverse('principal:producto_eliminar', args=[self.prod.pk])):
            resp = self.client.post(url, follow=True)
            self.assertContains(resp, 'lotes o mermas')
            self.assertTrue(Producto.objects.filter(pk=self.prod.pk).exists())
            self.assertEqual(LoteProducto.objects.filter(producto=self.prod).count(), 1)

    def test_producto_solo_con_lotes_se_borra_con_ellos(self):
        self.client.post(reverse('dashboard_eliminar_producto', args=[self.prod.pk]))
        self.assertFalse(Producto.objects.filter(pk=self.prod.pk).exists())
        self.assertFalse(LoteProducto.objects.exists())

    def test_producto_solo_con_lotes_se_borra_desde_gestion(self):
        self.client.post(reverse('principal:producto_eliminar', args=[self.prod.pk]))
        self.assertFalse(Producto.objects.filter(pk=self.prod.pk).exists())


class ValidacionEntradasTests(TestCase):
    """Hallazgo 7: valores absurdos o de otro tipo dan error de validación, nunca 500."""

    def setUp(self):
        from principal.models import PerfilUsuario
        self.user = get_user_model().objects.create_user('bod_val', password='x', is_staff=True)
        PerfilUsuario.objects.filter(usuario=self.user).update(rol='admin')
        self.client.force_login(self.user)
        self.prod = _producto(stock='0')

    def _post(self, nombre, datos, *args):
        return self.client.post(reverse(nombre, args=args), json.dumps(datos), content_type='application/json')

    def test_costo_gigante_se_rechaza_y_bodega_sigue_funcionando(self):
        for costo in ('1e15', '1e30', '100000000'):
            r = self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '1', 'costo_unitario': costo})
            self.assertEqual(r.status_code, 400, costo)
        self.assertFalse(LoteProducto.objects.exists())
        self.assertEqual(self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '1',
                                                       'costo_unitario': '99999999'}).status_code, 200)
        self.assertEqual(self.client.get(reverse('bodega_vencimientos')).status_code, 200)
        self.assertEqual(self.client.get(reverse('bodega_lotes_producto', args=[self.prod.pk])).status_code, 200)

    def test_motivo_que_no_es_texto(self):
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '3'})
        lote = LoteProducto.objects.get()
        for motivo in (['danado'], {'a': 1}, 5, None):
            r = self._post('bodega_merma', {'producto': self.prod.pk, 'cantidad': '1', 'motivo': motivo})
            self.assertEqual(r.status_code, 400, motivo)
        r = self._post('bodega_lote_baja', {'motivo': ['vencido']}, lote.pk)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Merma.objects.exists())

    def test_venta_por_monto_gigante(self):
        r = self.client.post(reverse('dashboard_crear_venta'), {
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Completada',
            'subtotal': '1e30', 'descuento': '0'})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Venta.objects.exists())


class CostoSoloAlRecibirTests(TestCase):
    """Hallazgo 10: el costo del producto y las ganancias pasadas no cambian por anotar un pedido."""

    def setUp(self):
        self.user = get_user_model().objects.create_superuser('jefe_costo', password='x')
        self.client.force_login(self.user)
        self.prov = Proveedor.objects.create(razon_social='Finca', nit_rut='77')
        self.prod = _producto(costo_bulto=Decimal('40000'), medida_bulto=Decimal('20'), merma_kg=Decimal('0'),
                              costo_compra=Decimal('2000'), stock='10')

    def test_anotar_no_cambia_el_costo_y_recibir_si(self):
        venta = Venta.objects.create(id_usuario_cajero=self.user, subtotal=Decimal('3000'),
                                     total_neto=Decimal('3000'), estado_venta='Completada')
        DetalleVenta.objects.create(venta=venta, producto=self.prod, cantidad=Decimal('1'),
                                    precio_unitario=Decimal('3000'), costo_unitario=Decimal('2000'))
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'producto_id': str(self.prod.pk), 'proveedor_id': str(self.prov.pk), 'cant_nobsa': '1',
            'costo_bulto': '1000000'})
        self.prod.refresh_from_db()
        self.assertEqual((self.prod.costo_compra, self.prod.costo_bulto), (Decimal('2000.00'), Decimal('40000.00')))
        pedido = PedidoProveedor.objects.get()
        self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.pk]), {'cantidad_recibida': '1'})
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.costo_compra, Decimal('50000.00'))
        # La venta ya hecha conserva el costo de cuando se vendió.
        from principal.servicios.metricas import _calcular_metricas_reales
        self.assertEqual(_calcular_metricas_reales()['periodos_comparados']['general']['ganancia'], 1000.0)
        # Confirmar otra vez no vuelve a mover el costo.
        Producto.objects.filter(pk=self.prod.pk).update(costo_bulto=Decimal('60000'))
        self.client.post(reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.pk]), {'cantidad_recibida': '1'})
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.costo_bulto, Decimal('60000.00'))


class ConteoDejaMermaTests(TestCase):
    """Hallazgo 12: el conteo físico deja rastro: el faltante es merma y el sobrante, un lote."""

    def setUp(self):
        self.user = get_user_model().objects.create_superuser('jefe_conteo', password='x')
        self.prod = _producto(stock='0')
        with transaction.atomic():
            inventario.registrar_entrada(_bloqueado(self.prod), Decimal('10'), self.user, costo_unitario=Decimal('1000'))

    def test_faltante_queda_como_merma(self):
        with transaction.atomic():
            inventario.ajustar_por_conteo(_bloqueado(self.prod), Decimal('7'), self.user, nota='Conteo del lunes')
        merma = Merma.objects.get()
        self.assertEqual((merma.motivo, merma.cantidad, merma.valor, merma.usuario, merma.nota),
                         ('conteo', Decimal('3.000'), Decimal('3000.00'), self.user, 'Conteo del lunes'))
        self.assertEqual(inventario.resumen_mermas(7)['valor_total'], 3000.0)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('7.000'))

    def test_sobrante_entra_como_lote(self):
        with transaction.atomic():
            inventario.ajustar_por_conteo(_bloqueado(self.prod), Decimal('12'), self.user)
        self.assertFalse(Merma.objects.exists())
        self.prod.refresh_from_db()
        lotes = sum(l.cantidad_disponible for l in LoteProducto.objects.filter(producto=self.prod))
        self.assertEqual((self.prod.stock_actual, lotes), (Decimal('12.000'), Decimal('12.000')))
        self.assertIn('sobrante', LoteProducto.objects.order_by('-pk').first().nota)

    def test_stock_negativo_no_inventa_merma(self):
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=Decimal('-2'))
        with transaction.atomic():
            inventario.ajustar_por_conteo(_bloqueado(self.prod), Decimal('0'), self.user)
        self.assertFalse(Merma.objects.exists())


class StockSinDesbordeTests(TestCase):
    """Revisión 2: el stock no puede pasar de lo que cabe en la base (el panel fallaba al leerlo)."""

    def setUp(self):
        self.user = get_user_model().objects.create_superuser('jefe_tope', password='x')
        self.client.force_login(self.user)
        self.prod = _producto(stock='0')

    def test_entradas_que_desbordan_se_rechazan(self):
        r = None
        for _ in range(11):
            r = self.client.post(reverse('bodega_entrada'), json.dumps({'producto': self.prod.pk, 'cantidad': '999999'}),
                                 content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.prod.refresh_from_db()
        self.assertLessEqual(self.prod.stock_actual, inventario.MAX_STOCK)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_pedido_recibido_que_desborda_no_suma(self):
        Producto.objects.filter(pk=self.prod.pk).update(medida_bulto=Decimal('9999'), merma_kg=0, costo_bulto=Decimal('1000'))
        prov = Proveedor.objects.create(razon_social='Finca', nit_rut='5')
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'producto_id': str(self.prod.pk), 'proveedor_id': str(prov.pk), 'cant_nobsa': '9999',
            'confirmar_recepcion_stock': 'on', 'cantidad_recibida': '9999'})
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('0.000'))
        self.assertFalse(PedidoProveedor.objects.exists())

    def test_medida_de_bulto_absurda_no_se_acepta(self):
        from principal.forms import ProductoForm
        datos = {k: v for k, v in ProductoForm(instance=self.prod).initial.items() if v is not None}
        datos.update({'categoria': self.prod.categoria_id, 'medida_bulto': '99999999'})
        self.assertIn('medida_bulto', ProductoForm(datos, instance=self.prod).errors)

    def test_conteo_sobre_stock_negativo_deja_lotes_iguales_al_stock(self):
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=Decimal('-6'))
        with transaction.atomic():
            inventario.ajustar_por_conteo(_bloqueado(self.prod), Decimal('3'), self.user)
        self.prod.refresh_from_db()
        lotes = sum(l.cantidad_disponible for l in LoteProducto.objects.filter(producto=self.prod))
        self.assertEqual((self.prod.stock_actual, lotes), (Decimal('3.000'), Decimal('3.000')))


class Revision3BodegaTests(TestCase):
    """Revisión del 24 dic: entrada con stock negativo, vencidos en ventas, baja completa y entradas raras."""

    def setUp(self):
        self.user = get_user_model().objects.create_superuser('jefe_r3b', password='x')
        self.client.force_login(self.user)
        self.prod = _producto(stock='0', unidad_medida='und')
        self.hoy = timezone.localdate()

    def _post(self, nombre, datos, *args):
        return self.client.post(reverse(nombre, args=args), json.dumps(datos), content_type='application/json')

    def _lotes(self):
        return sum(l.cantidad_disponible for l in LoteProducto.objects.filter(producto=self.prod))

    def test_entrada_con_stock_negativo_deja_lotes_iguales_al_stock(self):
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=Decimal('-3'))
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '4'})
        self.prod.refresh_from_db()
        self.assertEqual((self.prod.stock_actual, self._lotes()), (Decimal('1.000'), Decimal('1.000')))
        self._post('bodega_conteo', {'producto': self.prod.pk, 'cantidad': '4'})
        self.prod.refresh_from_db()
        self.assertEqual((self.prod.stock_actual, self._lotes()), (Decimal('4.000'), Decimal('4.000')))

    def test_las_ventas_no_sacan_de_lo_vencido_si_hay_fresco(self):
        with transaction.atomic():
            inventario.registrar_entrada(_bloqueado(self.prod), Decimal('5'), fecha_vencimiento=self.hoy - timedelta(days=1))
            inventario.registrar_entrada(_bloqueado(self.prod), Decimal('5'), fecha_vencimiento=self.hoy + timedelta(days=4))
        vencido, fresco = LoteProducto.objects.order_by('fecha_vencimiento')
        venta = Venta.objects.create(id_usuario_cajero=self.user, subtotal=Decimal('1'), total_neto=Decimal('1'),
                                     estado_venta='Completada')
        detalle = DetalleVenta.objects.create(venta=venta, producto=self.prod, cantidad=Decimal('2'),
                                              precio_unitario=Decimal('3000'))
        with transaction.atomic():
            inventario.descontar_detalle(detalle, _bloqueado(self.prod))
        self.assertEqual(detalle.lotes_salida, [{'lote': fresco.pk, 'cantidad': '2.000'}])
        vencido.refresh_from_db()
        self.assertEqual(vencido.cantidad_disponible, Decimal('5.000'))

    def test_dar_de_baja_saca_todo_el_lote_como_merma(self):
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '4'})
        lote = LoteProducto.objects.get()
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=Decimal('1'))
        self.assertEqual(self._post('bodega_lote_baja', {'motivo': 'xyz'}, lote.pk).status_code, 400)
        r = self._post('bodega_lote_baja', {}, lote.pk)
        self.assertEqual(r.status_code, 200)
        lote.refresh_from_db()
        self.assertEqual(lote.cantidad_disponible, Decimal('0.000'))
        self.assertEqual(Merma.objects.get().cantidad, Decimal('4.000'))
        self.assertEqual(self._post('bodega_lote_baja', {}, 99999).status_code, 404)
        self.assertEqual(self._post('bodega_lote_vencimiento', {'fecha_vencimiento': '2027-01-01'}, 99999).json()['ok'], False)

    def test_numeros_con_punto_de_miles_y_fechas_absurdas(self):
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=Decimal('1500'))
        r = self._post('bodega_conteo', {'producto': self.prod.pk, 'cantidad': '1.500'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('sin punto de miles', r.json()['error'])
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('1500.000'))
        self.assertFalse(Merma.objects.exists())
        self.assertEqual(self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '1', 'costo_unitario': '-5'}).status_code, 400)
        self.assertEqual(self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '1', 'costo_unitario': 'abc'}).status_code, 400)
        self.assertEqual(self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '1', 'fecha_vencimiento': '9999-12-31'}).status_code, 400)
        self.assertEqual(self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '2,0'}).status_code, 200)


class Revision3EntradaTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('jefe_ent', password='x'))
        self.prod = _producto(stock='0', unidad_medida='und')

    def _entrada(self, **extra):
        datos = {'producto': self.prod.pk, 'cantidad': '2'}
        datos.update(extra)
        return self.client.post(reverse('bodega_entrada'), json.dumps(datos), content_type='application/json')

    def test_unidades_enteras_y_vencimiento_futuro(self):
        self.assertEqual(self._entrada(cantidad='1,5').status_code, 400)
        ayer = (timezone.localdate() - timedelta(days=1)).isoformat()
        self.assertEqual(self._entrada(fecha_vencimiento=ayer).status_code, 400)
        self.assertEqual(self._entrada().status_code, 200)
        self.assertEqual(LoteProducto.objects.count(), 1)


class Verificacion3UnidadesTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('jefe_und', password='x'))
        self.prod = _producto(stock='4', unidad_medida='bandeja')

    def _post(self, nombre, datos):
        return self.client.post(reverse(nombre), json.dumps(datos), content_type='application/json')

    def test_bandejas_en_numeros_enteros_en_entrada_conteo_y_merma(self):
        for nombre, datos in (('bodega_entrada', {'cantidad': '1,5'}), ('bodega_conteo', {'cantidad': '2.5'}),
                              ('bodega_merma', {'cantidad': '0,5', 'motivo': 'danado'})):
            r = self._post(nombre, {'producto': self.prod.pk, **datos})
            self.assertEqual(r.status_code, 400, nombre)
        self.assertEqual(self._post('bodega_conteo', {'producto': self.prod.pk, 'cantidad': '3'}).status_code, 200)
