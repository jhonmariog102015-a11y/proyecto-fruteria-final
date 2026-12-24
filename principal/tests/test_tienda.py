"""Páginas públicas (portada, catálogo, canasta y cuenta del cliente) y páginas de error."""

import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from principal.models import Categoria, PerfilUsuario, Producto, Venta


class ErrorPagesViewsTestCase(TestCase):
    def test_error_404_preview(self):
        response = self.client.get('/404/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Error 404', status_code=404)
        self.assertContains(response, 'Esta fruta se cayó del canasto', status_code=404)

    def test_pagina_500_de_marca(self):
        from django.test import RequestFactory
        from principal.views import error_500_view
        response = error_500_view(RequestFactory().get('/'))
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'Error 500', status_code=500)
        self.assertContains(response, 'Interrupción en la cosecha', status_code=500)


    def test_no_hay_ruta_publica_que_responda_500(self):
        """/500/ mandaría un correo a DJANGO_ADMINS en cada visita."""
        self.assertEqual(self.client.get('/500/').status_code, 404)

class TiendaPublicaTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser('admin_tienda', 'admin@tienda.co', 'ClaveSegura-2026')
        self.citricos = Categoria.objects.create(nombre='Cítricos')
        self.citricos_dup = Categoria.objects.create(nombre='Citricos')  # la misma sin tilde: la base ya no admite 'Cítricos ' repetida
        self.vacia = Categoria.objects.create(nombre='Berries')
        self.naranja = self._producto('Naranja', self.citricos, '2000.00')
        self.limon = self._producto('Limón', self.citricos_dup, '1500.00')

    def _producto(self, nombre, categoria, precio, **extra):
        datos = {
            'nombre': nombre, 'categoria': categoria, 'costo_compra': Decimal('500.00'),
            'precio_venta_unitario': Decimal(precio), 'stock_actual': Decimal('40.000'),
        }
        datos.update(extra)
        return Producto.objects.create(**datos)

    def _pedido(self, cliente=None, **cuerpo):
        return (cliente or self.client).post(
            reverse('api_pedido_whatsapp'), data=json.dumps(cuerpo), content_type='application/json',
        )

    # --- CSRF -------------------------------------------------------------------
    def test_visitante_anonimo_puede_registrar_pedido_con_csrf(self):
        """La portada entrega la cookie CSRF: sin ella el pedido de un visitante daba 403."""
        cliente = Client(enforce_csrf_checks=True)
        respuesta = cliente.get(reverse('index'))
        self.assertIn('csrftoken', respuesta.cookies)
        token = cliente.cookies['csrftoken'].value
        resp = cliente.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({'items': [{'id': self.naranja.pk, 'cantidad': 2}]}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Venta.objects.get(pk=resp.json()['id_venta']).total_neto, Decimal('4000.00'))

    def test_catalogo_entrega_cookie_csrf(self):
        respuesta = Client(enforce_csrf_checks=True).get(reverse('catalogo_frutas'))
        self.assertIn('csrftoken', respuesta.cookies)

    # --- Pedidos independientes -------------------------------------------------
    def test_cliente_puede_hacer_multiples_pedidos_independientes(self):
        """Tras enviar por WhatsApp (finalizar) el siguiente pedido es NUEVO y no pisa el anterior."""
        r1 = self._pedido(items=[{'id': self.naranja.pk, 'cantidad': 3}])
        id1 = r1.json()['id_venta']
        fin = self._pedido(id_venta=id1, items=[{'id': self.naranja.pk, 'cantidad': 3}], finalizar=True)
        self.assertTrue(fin.json()['finalizado'])
        self.assertNotIn('active_venta_id', self.client.session)

        r2 = self._pedido(id_venta=None, items=[{'id': self.limon.pk, 'cantidad': 2}])
        self.assertEqual(r2.status_code, 201)
        id2 = r2.json()['id_venta']
        self.assertNotEqual(id1, id2)
        self.assertEqual(Venta.objects.get(pk=id1).total_neto, Decimal('6000.00'))
        self.assertEqual(Venta.objects.get(pk=id2).total_neto, Decimal('3000.00'))

        # Un pedido ya enviado no se puede modificar desde la canasta.
        self._pedido(id_venta=id1, items=[{'id': self.naranja.pk, 'cantidad': 50}])
        self.assertEqual(Venta.objects.get(pk=id1).total_neto, Decimal('6000.00'))

    def test_pedido_de_cliente_registrado_no_lo_deja_como_cajero(self):
        User = get_user_model()
        ana = User.objects.create_user('ana_cliente', 'ana@correo.co', 'ClaveSegura-2026')
        PerfilUsuario.objects.update_or_create(usuario=ana, defaults={'rol': 'cliente'})
        self.client.force_login(ana)
        resp = self._pedido(items=[{'id': self.naranja.pk, 'cantidad': 1}])
        venta = Venta.objects.get(pk=resp.json()['id_venta'])
        self.assertNotEqual(venta.id_usuario_cajero, ana)
        self.assertEqual(venta.id_usuario_cajero, self.admin)

    def test_productos_agotados_no_entran_al_pedido(self):
        agotado = self._producto('Mora', self.citricos, '3000.00', stock_actual=Decimal('0'))
        resp = self._pedido(items=[{'id': agotado.pk, 'cantidad': 1}, {'id': self.naranja.pk, 'cantidad': 1}])
        venta = Venta.objects.get(pk=resp.json()['id_venta'])
        self.assertEqual(venta.total_neto, Decimal('2000.00'))
        self.assertEqual([d.producto_id for d in venta.detalles.all()], [self.naranja.pk])

    def test_pedido_completado_en_el_panel_ya_no_figura_en_vivo(self):
        resp = self._pedido(items=[{'id': self.naranja.pk, 'cantidad': 1}])
        Venta.objects.filter(pk=resp.json()['id_venta']).update(estado_venta='Completada')
        datos = self.client.get(reverse('api_catalogo_tiempo_real')).json()
        self.assertFalse(datos['pedido_activo_existe'])

    # --- Ofertas y catálogo -----------------------------------------------------
    def test_oferta_mas_cara_que_el_precio_no_se_muestra_como_oferta(self):
        frijol = self._producto('Frijol', self.citricos, '8100.00', en_oferta=True, precio_oferta=Decimal('9700.00'))
        self.assertFalse(frijol.oferta_vigente)
        self.assertEqual(frijol.precio_efectivo, Decimal('8100.00'))
        self.assertEqual(frijol.porcentaje_descuento, 0)

        self.naranja.en_oferta = True
        self.naranja.precio_oferta = Decimal('1500.00')
        self.naranja.save()
        self.assertTrue(self.naranja.oferta_vigente)
        self.assertEqual(self.naranja.precio_efectivo, Decimal('1500.00'))

        html = self.client.get(reverse('catalogo_frutas')).content.decode()
        self.assertNotIn('$9.700', html)
        self.assertIn('$8.100', html)

    def test_catalogo_muestra_solo_categorias_con_productos_y_sin_duplicados(self):
        respuesta = self.client.get(reverse('catalogo_frutas'))
        categorias = respuesta.context['categorias']
        self.assertEqual([c['slug'] for c in categorias], ['citricos'])
        self.assertEqual(categorias[0]['total'], 2)
        html = respuesta.content.decode()
        self.assertEqual(html.count('data-filter="citricos"'), 1)
        self.assertNotIn('data-filter="berries"', html)
        self.assertIn('data-precio="2000.00"', html)

    # --- Cuenta del cliente y mensajes -----------------------------------------
    def test_visitante_solo_ve_el_acceso_del_personal(self):
        html = self.client.get(reverse('index')).content.decode()
        self.assertIn('Acceso del personal', html)
        self.assertIn(reverse('login'), html)
        self.assertNotIn(reverse('dashboard'), html)
        self.assertNotIn('Registrarse', html)

    def test_menu_de_personal_enlaza_al_panel(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('index')), reverse('dashboard'))

    def test_mensajes_del_servidor_se_muestran_en_la_tienda(self):
        """El aviso de acceso restringido o la bienvenida ya no se pierden en la portada."""
        User = get_user_model()
        ana = User.objects.create_user('ana_msg', 'ana.msg@correo.co', 'ClaveSegura-2026')
        PerfilUsuario.objects.update_or_create(usuario=ana, defaults={'rol': 'cliente'})
        self.client.force_login(ana)
        respuesta = self.client.get(reverse('dashboard'), follow=True)
        self.assertContains(respuesta, 'id="mensajesServidor"')
        self.assertContains(respuesta, 'Acceso restringido')


class ContactoTiendaTests(TestCase):
    """Hallazgo 5: el WhatsApp y el teléfono salen del .env; sin configurar no se muestra nada."""

    @override_settings(TIENDA_WHATSAPP='', TIENDA_TELEFONO='')
    def test_sin_configurar_no_hay_numero_ni_boton(self):
        for url in ('/', '/catalogo/', '/404/'):
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertNotContains(resp, 'wa.me', status_code=resp.status_code)
                self.assertNotContains(resp, '573001234567', status_code=resp.status_code)
                self.assertNotContains(resp, 'id="btnSendWhatsapp"', status_code=resp.status_code)
        self.assertContains(self.client.get('/'), 'id="pedidosNoDisponibles"')

    @override_settings(TIENDA_WHATSAPP='573109998877', TIENDA_TELEFONO='310 999 8877')
    def test_configurado_usa_el_numero_del_env(self):
        resp = self.client.get('/')
        self.assertContains(resp, 'https://wa.me/573109998877')
        self.assertContains(resp, 'data-whatsapp="573109998877"')
        self.assertContains(resp, 'href="tel:3109998877"')
        self.assertContains(resp, 'id="btnSendWhatsapp"')
        self.assertContains(self.client.get('/404/'), 'https://wa.me/573109998877', status_code=404)

    def test_check_deploy_avisa_si_falta(self):
        from principal.checks import revisar_contacto_tienda
        with override_settings(TIENDA_WHATSAPP=''):
            self.assertEqual([a.id for a in revisar_contacto_tienda(None)], ['principal.W001'])
        with override_settings(TIENDA_WHATSAPP='573109998877'):
            self.assertEqual(revisar_contacto_tienda(None), [])


class Revision3PedidoPublicoTests(TestCase):
    """Revisión del 24 dic: el pedido público no pide más de lo que hay, ni fracciones raras."""

    def setUp(self):
        get_user_model().objects.create_superuser('jefe_tienda', password='x')
        cat = Categoria.objects.create(nombre='Frutas')
        self.mango = Producto.objects.create(categoria=cat, nombre='Mango', costo_compra=Decimal('1000'),
                                             precio_venta_unitario=Decimal('3000'), stock_actual=Decimal('2.5'),
                                             unidad_medida='kg')
        self.pina = Producto.objects.create(categoria=cat, nombre='Piña', costo_compra=Decimal('1000'),
                                            precio_venta_unitario=Decimal('5000'), stock_actual=Decimal('3'),
                                            unidad_medida='und')

    def _pedir(self, items):
        r = self.client.post(reverse('api_pedido_whatsapp'), data=json.dumps({'items': items}),
                             content_type='application/json')
        return r.json()

    def test_cantidades_ajustadas_a_existencias_y_unidades(self):
        self._pedir([{'id': self.mango.pk, 'cantidad': '400'}, {'id': self.pina.pk, 'cantidad': '1.6'},
                     {'id': self.pina.pk, 'cantidad': '1'}])
        venta = Venta.objects.get()
        lineas = {d.producto_id: d.cantidad for d in venta.detalles.all()}
        self.assertEqual(lineas, {self.mango.pk: Decimal('2.500'), self.pina.pk: Decimal('3.000')})
        self.assertEqual(venta.total_neto, Decimal('22500.00'))

    def test_cantidad_minuscula_no_crea_pedido(self):
        self._pedir([{'id': self.mango.pk, 'cantidad': '0.0001'}])
        self.assertFalse(Venta.objects.filter(estado_venta='Pendiente').exclude(total_neto=0).exists())
        self.assertFalse(Venta.objects.filter(detalles__isnull=False).exists())
