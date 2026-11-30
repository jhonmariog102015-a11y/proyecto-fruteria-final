"""Bodega: kardex, lotes con vencimiento (FEFO), mermas, conteos y reabastecimiento."""

import json
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from principal.models import (
    Categoria, DetalleVenta, LoteProducto, MovimientoInventario as Mov, PedidoProveedor, Producto, Proveedor, Venta,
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

    def test_entrada_crea_lote_con_vencimiento_sugerido_y_kardex(self):
        with transaction.atomic():
            inventario.registrar_entrada(_bloqueado(self.prod), Decimal('10'), self.user)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('10.000'))
        lote = LoteProducto.objects.get(producto=self.prod)
        self.assertEqual(lote.fecha_vencimiento, self.hoy + timedelta(days=5))
        self.assertEqual(lote.cantidad_disponible, Decimal('10.000'))
        mov = Mov.objects.get(producto=self.prod)
        self.assertEqual((mov.tipo, mov.cantidad, mov.saldo, mov.lote_id, mov.usuario_id),
                         (Mov.ENTRADA, Decimal('10.000'), Decimal('10.000'), lote.pk, self.user.pk))

    def test_producto_sin_vida_util_no_vence(self):
        self.prod.vida_util_dias = 0
        self.prod.save()
        lote = self._entrada(Decimal('4'))
        self.assertIsNone(lote.fecha_vencimiento)

    def test_salida_toma_primero_el_lote_que_vence_antes(self):
        tardio = self._entrada(Decimal('5'), vence_en=6)
        pronto = self._entrada(Decimal('3'), vence_en=1)
        with transaction.atomic():
            movs = inventario.mover(_bloqueado(self.prod), Decimal('-4'), Mov.AJUSTE, usuario=self.user)
        pronto.refresh_from_db()
        tardio.refresh_from_db()
        self.assertEqual(pronto.cantidad_disponible, Decimal('0.000'))
        self.assertEqual(tardio.cantidad_disponible, Decimal('4.000'))
        self.assertEqual([(m.lote_id, m.cantidad, m.saldo) for m in movs],
                         [(pronto.pk, Decimal('-3.000'), Decimal('5.000')), (tardio.pk, Decimal('-1.000'), Decimal('4.000'))])

    def test_salida_mayor_que_los_lotes_queda_sin_lote(self):
        self._entrada(Decimal('2'), vence_en=3)
        with transaction.atomic():
            movs = inventario.mover(_bloqueado(self.prod), Decimal('-5'), Mov.VENTA)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('-3.000'))
        self.assertEqual(self.prod.estado, 'Agotado')
        self.assertEqual([m.lote_id is None for m in movs], [False, True])
        self.assertEqual(movs[-1].saldo, Decimal('-3.000'))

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
        merma = Mov.objects.get(tipo=Mov.MERMA)
        self.assertEqual((merma.motivo, merma.cantidad, merma.valor), ('danado', Decimal('-1.500'), Decimal('2250.00')))

    def test_conteo_y_cambio_directo(self):
        self._entrada(Decimal('8'), vence_en=4)
        with transaction.atomic():
            p = _bloqueado(self.prod)
            self.assertEqual(inventario.ajustar_por_conteo(p, p.stock_actual, self.user), [])
            inventario.ajustar_por_conteo(p, Decimal('6'), self.user)
            with self.assertRaises(inventario.ErrorInventario):
                inventario.ajustar_por_conteo(p, Decimal('-1'), self.user)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('6.000'))
        self.assertEqual(LoteProducto.objects.get(producto=self.prod).cantidad_disponible, Decimal('6.000'))

        # Un formulario que ya guardó el stock: solo se registra el kardex.
        self.prod.stock_actual = Decimal('9')
        self.prod.save()
        movs = inventario.registrar_cambio_directo(self.prod, Decimal('6'), self.user)
        self.assertEqual((movs[0].tipo, movs[0].cantidad, movs[0].saldo), (Mov.AJUSTE, Decimal('3.000'), Decimal('9.000')))
        self.assertEqual(inventario.registrar_cambio_directo(self.prod, Decimal('9'), self.user), [])

    def test_producto_nuevo_con_stock_abre_lote_inicial(self):
        p = _producto('Fresa', stock='7', vida=3)
        movs = inventario.registrar_cambio_directo(p, Decimal('0'), self.user, creado=True)
        self.assertEqual(movs[0].tipo, Mov.INICIAL)
        self.assertEqual(movs[0].lote.fecha_vencimiento, self.hoy + timedelta(days=3))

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


class VentasYKardexTests(TestCase):
    """Las ventas del panel descuentan de los lotes y al anularlas el stock vuelve a los mismos lotes."""

    def setUp(self):
        self.user = get_user_model().objects.create_user('caja', password='x', is_staff=True)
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
        salidas = Mov.objects.filter(venta=venta, tipo=Mov.VENTA)
        self.assertEqual(salidas.count(), 2)
        self.assertEqual(salidas.first().usuario, self.user)

        datos = {'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Anulada',
                 'subtotal': '0', 'descuento': '0'}
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), datos)
        self.assertEqual(self._disponibles(), (Decimal('13.000'), Decimal('3.000'), Decimal('10.000')))
        self.assertEqual(Mov.objects.filter(venta=venta, tipo=Mov.DEVOLUCION).count(), 2)

        datos['estado_venta'] = 'Completada'
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), datos)
        self.assertEqual(self._disponibles(), (Decimal('8.000'), Decimal('0.000'), Decimal('8.000')))

        # El saldo del último movimiento siempre coincide con el stock.
        self.assertEqual(Mov.objects.filter(producto=self.prod).order_by('-fecha', '-pk').first().saldo,
                         self.prod.stock_actual)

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

    def test_venta_antigua_sin_kardex_se_devuelve_sin_lote(self):
        venta = Venta.objects.create(id_usuario_cajero=self.user, subtotal=Decimal('6000'), total_neto=Decimal('6000'),
                                     estado_venta='Completada', stock_descontado=True)
        DetalleVenta.objects.create(venta=venta, producto=self.prod, cantidad=Decimal('2'),
                                    precio_unitario=Decimal('3000'))
        self.client.post(reverse('dashboard_editar_venta', args=[venta.pk]), {
            'origen_venta': 'Tienda Física', 'medio_pago': 'Efectivo', 'estado_venta': 'Anulada',
            'subtotal': '0', 'descuento': '0',
        })
        self.assertEqual(self._disponibles(), (Decimal('15.000'), Decimal('3.000'), Decimal('10.000')))
        self.assertIsNone(Mov.objects.get(venta=venta).lote)


class RecepcionPedidoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('bod', password='x', is_staff=True)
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
        mov = Mov.objects.get(producto=self.prod)
        self.assertEqual((mov.tipo, mov.pedido), (Mov.ENTRADA, pedido))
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


class FormulariosDejanKardexTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('jefe', password='x', is_staff=True, is_superuser=True)
        self.client.login(username='jefe', password='x')
        self.prod = _producto(stock='5')

    def test_editar_stock_en_el_panel(self):
        from principal.forms import ProductoForm
        datos = {k: v for k, v in ProductoForm(instance=self.prod).initial.items() if v is not None}
        datos.update({'stock_actual': '2', 'categoria': self.prod.categoria_id, 'vida_util_dias': '4'})
        self.client.post(reverse('dashboard_editar_producto', args=[self.prod.pk]), datos)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock_actual, Decimal('2.000'))
        mov = Mov.objects.get(producto=self.prod)
        self.assertEqual((mov.tipo, mov.cantidad, mov.saldo), (Mov.AJUSTE, Decimal('-3.000'), Decimal('2.000')))

    def test_admin_tecnico_registra_el_cambio(self):
        from django.contrib.admin.sites import site
        from django.test import RequestFactory
        admin_producto = site._registry[Producto]
        request = RequestFactory().post('/admin/')
        request.user = self.user
        self.prod.stock_actual = Decimal('11')
        admin_producto.save_model(request, self.prod, None, True)
        self.assertEqual(Mov.objects.get(producto=self.prod).cantidad, Decimal('6.000'))
        # El kardex del admin es de solo lectura.
        self.assertFalse(site._registry[Mov].has_change_permission(request))
        self.assertFalse(site._registry[Mov].has_delete_permission(request))
        self.assertFalse(site._registry[Mov].has_add_permission(request))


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
            inventario.mover(p, Decimal('-4'), Mov.AJUSTE)
            inventario.registrar_entrada(p, Decimal('3'), fecha_vencimiento=self.hoy - timedelta(days=1))
        Mov.objects.create(producto=self.prod, tipo=Mov.MERMA, motivo='danado', cantidad=Decimal('-1'),
                           saldo=Decimal('2'), fecha=timezone.now() - timedelta(days=1))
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
        self.client.login(username='bod', password='x')
        self.prod = _producto(stock='0')

    def _post(self, nombre, datos, *args):
        resp = self.client.post(reverse(nombre, args=args), json.dumps(datos), content_type='application/json')
        return resp.status_code, resp.json()

    def test_requiere_personal(self):
        self.client.logout()
        for nombre in ('bodega_vencimientos', 'bodega_mermas', 'bodega_reabastecer'):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 302)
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
        self.assertEqual(m['valor_total'], 4500.0)
        self.assertEqual(m['por_motivo'][0]['texto'], 'Se pasó de maduro')
        self.assertIsNone(m['porcentaje_sobre_vendido'])

        k = self.client.get(reverse('bodega_kardex', args=[self.prod.pk])).json()
        self.assertEqual(k['total'], 3)
        self.assertEqual([x['tipo'] for x in k['movimientos']], [Mov.AJUSTE, Mov.MERMA, Mov.ENTRADA])
        self.assertEqual(k['stock_en_lotes'], 9.0)
        k = self.client.get(reverse('bodega_kardex', args=[self.prod.pk]) + '?tipo=merma').json()
        self.assertEqual(k['total'], 1)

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
        self.assertEqual(Mov.objects.get(tipo=Mov.MERMA).motivo, 'vencido')
        self.assertEqual(self._post('bodega_lote_baja', {}, lote.pk)[0], 400)

    def test_baja_de_lote_cuando_el_sistema_ya_no_tiene_stock(self):
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '4'})
        lote = LoteProducto.objects.get()
        Producto.objects.filter(pk=self.prod.pk).update(stock_actual=0)
        codigo, r = self._post('bodega_lote_baja', {}, lote.pk)
        self.assertIn('cerrado', r['mensaje'])
        lote.refresh_from_db()
        self.assertEqual(lote.cantidad_disponible, 0)

    def test_exportar_kardex_csv(self):
        self._post('bodega_entrada', {'producto': self.prod.pk, 'cantidad': '4'})
        resp = self.client.get(reverse('bodega_kardex_csv') + f'?producto={self.prod.pk}')
        self.assertEqual(resp.status_code, 200)
        texto = resp.content.decode('utf-8-sig')
        self.assertIn('Entrada de mercancía', texto)
        self.assertIn('4,000', texto)
        hoy = timezone.localdate()
        resp = self.client.get(reverse('bodega_kardex_csv') + f'?desde={hoy}&hasta={hoy - timedelta(days=3)}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.client.get(reverse('bodega_kardex_csv') + '?desde=ayer').status_code, 400)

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


class MigracionKardexTests(TestCase):
    def test_abrir_kardex_registra_saldo_inicial(self):
        from importlib import import_module
        from django.apps import apps
        modulo = import_module('principal.migrations.0016_bodega_lotes_kardex')
        p = _producto('Granadilla', stock='7', vida=0, tipo_item='P')
        modulo.abrir_kardex(apps, None)
        mov = Mov.objects.get(producto=p)
        self.assertEqual((mov.tipo, mov.saldo), (Mov.INICIAL, Decimal('7.000')))
        p.refresh_from_db()
        self.assertEqual(p.vida_util_dias, 5)
