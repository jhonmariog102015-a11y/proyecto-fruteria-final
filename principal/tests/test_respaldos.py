"""Copias de seguridad cifradas (servicio, panel y comandos) y enlace de recuperación de contraseña."""

import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from principal.models import Categoria, DetalleVenta, PerfilUsuario, Producto, Venta
from principal.servicios import respaldos

CLAVE = 'clave-de-respaldo-segura'


class BaseRespaldoTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.carpeta = Path(self.tmp.name) / 'local'
        self.nube = Path(self.tmp.name) / 'nube'
        self.ajustes = override_settings(RESPALDO_CARPETA=str(self.carpeta), RESPALDO_CARPETA_NUBE=str(self.nube),
                                         RESPALDO_CLAVE=CLAVE, RESPALDO_CONSERVAR=2)
        self.ajustes.enable()
        User = get_user_model()
        self.admin = User.objects.create_superuser('admin_resp', 'admin.resp@fruteria.co', 'Admin#Respaldo2026')
        PerfilUsuario.objects.filter(usuario=self.admin).update(rol='admin')
        self.cajero = User.objects.create_user('cajero_resp', 'cajero.resp@fruteria.co', 'Cajero#Respaldo2026', is_staff=True)
        PerfilUsuario.objects.filter(usuario=self.cajero).update(rol='cajero')
        self.cat = Categoria.objects.create(nombre='Cítricos')
        self.naranja = Producto.objects.create(nombre='Naranja', categoria=self.cat, costo_compra=Decimal('800'),
                                               precio_venta_unitario=Decimal('1500'), stock_actual=Decimal('40'))
        self.venta = Venta.objects.create(id_usuario_cajero=self.cajero, subtotal=Decimal('3000'),
                                          total_neto=Decimal('3000'), estado_venta='Completada')
        DetalleVenta.objects.create(venta=self.venta, producto=self.naranja, nombre_producto='Naranja',
                                    cantidad=Decimal('2'), precio_unitario=Decimal('1500'), costo_unitario=Decimal('800'))

    def tearDown(self):
        self.ajustes.disable()
        self.tmp.cleanup()


class ServicioRespaldoTests(BaseRespaldoTests):
    def test_copia_va_cifrada_y_se_lee_con_la_clave(self):
        contenido = respaldos.crear_respaldo(CLAVE, 'prueba')
        self.assertTrue(contenido.startswith(respaldos.MAGIA))
        self.assertNotIn(b'Naranja', contenido)
        resumen = respaldos.resumen(respaldos.leer_respaldo(contenido, CLAVE))
        self.assertIn(('Productos', 1), resumen['conteos'])
        self.assertIn(('Ventas', 1), resumen['conteos'])

    def test_clave_corta_incorrecta_o_archivo_alterado_se_rechazan(self):
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.crear_respaldo('corta')
        contenido = respaldos.crear_respaldo(CLAVE)
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.leer_respaldo(contenido, 'otra-clave-distinta')
        alterado = bytearray(contenido)
        alterado[-3] ^= 1
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.leer_respaldo(bytes(alterado), CLAVE)
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.leer_respaldo(b'no es una copia', CLAVE)

    def test_restaurar_reemplaza_todo_y_conserva_los_numeros(self):
        paquete = respaldos.leer_respaldo(respaldos.crear_respaldo(CLAVE), CLAVE)
        id_venta = self.venta.pk
        # Cambios posteriores a la copia
        Producto.objects.create(nombre='Mango nuevo', categoria=self.cat, costo_compra=Decimal('1'),
                                precio_venta_unitario=Decimal('2'), stock_actual=Decimal('1'))
        DetalleVenta.objects.all().delete()
        Venta.objects.all().delete()
        self.naranja.precio_venta_unitario = Decimal('9999')
        self.naranja.save()

        respaldos.restaurar_respaldo(paquete)

        self.assertFalse(Producto.objects.filter(nombre='Mango nuevo').exists())
        self.assertEqual(Producto.objects.get(pk=self.naranja.pk).precio_venta_unitario, Decimal('1500.00'))
        venta = Venta.objects.get(pk=id_venta)
        self.assertEqual(venta.detalles.count(), 1)
        self.assertEqual(venta.id_usuario_cajero.username, 'cajero_resp')
        self.assertEqual(PerfilUsuario.objects.filter(usuario__username='cajero_resp').count(), 1)
        self.assertEqual(PerfilUsuario.objects.get(usuario__username='cajero_resp').rol, 'cajero')


class PanelRespaldoTests(BaseRespaldoTests):
    def test_seccion_dentro_del_panel_solo_para_administradores(self):
        self.client.force_login(self.cajero)
        panel_cajero = self.client.get(reverse('dashboard'))
        self.assertNotContains(panel_cajero, 'id="seccion-respaldos"')
        self.assertNotIn('respaldo', panel_cajero.context)
        self.client.force_login(self.admin)
        panel = self.client.get(reverse('dashboard'))
        self.assertContains(panel, 'id="seccion-respaldos"')
        self.assertContains(panel, 'Descargar copia cifrada')
        self.assertContains(panel, 'data-section="respaldos"')
        # La dirección antigua lleva a la sección del panel
        self.assertRedirects(self.client.get(reverse('dashboard_respaldos')), '/dashboard/#respaldos',
                             fetch_redirect_response=False)

    def test_descargar_copia_cifrada(self):
        self.client.force_login(self.admin)
        respuesta = self.client.post(reverse('dashboard_respaldo_descargar'),
                                     {'clave': CLAVE, 'clave_confirmacion': CLAVE})
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('attachment', respuesta['Content-Disposition'])
        self.assertTrue(respuesta.content.startswith(respaldos.MAGIA))
        # Claves distintas: no descarga nada
        respuesta = self.client.post(reverse('dashboard_respaldo_descargar'),
                                     {'clave': CLAVE, 'clave_confirmacion': CLAVE + 'x'})
        self.assertRedirects(respuesta, '/dashboard/#respaldos', fetch_redirect_response=False)
        # Por GET no se permite
        self.assertEqual(self.client.get(reverse('dashboard_respaldo_descargar')).status_code, 405)

    def test_guardar_en_servidor_y_nube_conservando_las_ultimas(self):
        self.client.force_login(self.admin)
        for _ in range(3):
            self.client.post(reverse('dashboard_respaldo_servidor'))
        self.assertLessEqual(len(list(self.carpeta.glob('*.respaldo'))), 2)
        self.assertGreaterEqual(len(list(self.nube.glob('*.respaldo'))), 1)
        copia = respaldos.listar_copias()[0]['nombre']
        descarga = self.client.get(reverse('dashboard_respaldo_archivo', args=[copia]))
        self.assertEqual(descarga.status_code, 200)
        self.assertTrue(b''.join(descarga.streaming_content).startswith(respaldos.MAGIA))
        descarga.close()
        # No se puede pedir un archivo fuera de la carpeta de respaldos
        self.assertEqual(self.client.get(reverse('dashboard_respaldo_archivo', args=['..settings.respaldo'])).status_code, 302)

    def _subir(self, clave=CLAVE):
        contenido = respaldos.crear_respaldo(CLAVE, 'admin_resp')
        return self.client.post(reverse('dashboard_respaldo_revisar'), {
            'archivo': SimpleUploadedFile('copia.respaldo', contenido), 'clave': clave,
        })

    def test_restaurar_desde_el_panel_en_dos_pasos(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self._subir(), '/dashboard/#respaldos', fetch_redirect_response=False)
        pagina = self.client.get(reverse('dashboard'))
        self.assertContains(pagina, 'Confirmar restauración')
        Producto.objects.create(nombre='Producto posterior', categoria=self.cat, costo_compra=Decimal('1'),
                                precio_venta_unitario=Decimal('2'), stock_actual=Decimal('1'))

        # Contraseña equivocada o sin escribir RESTAURAR: no cambia nada
        self.client.post(reverse('dashboard_respaldo_restaurar'),
                         {'clave': CLAVE, 'contrasena': 'equivocada', 'confirmacion': 'RESTAURAR'})
        self.client.post(reverse('dashboard_respaldo_restaurar'),
                         {'clave': CLAVE, 'contrasena': 'Admin#Respaldo2026', 'confirmacion': 'restaurar'})
        self.assertTrue(Producto.objects.filter(nombre='Producto posterior').exists())

        respuesta = self.client.post(reverse('dashboard_respaldo_restaurar'),
                                     {'clave': CLAVE, 'contrasena': 'Admin#Respaldo2026', 'confirmacion': 'RESTAURAR'})
        self.assertRedirects(respuesta, f"{reverse('login')}?next={reverse('dashboard')}",
                             fetch_redirect_response=False)
        self.assertFalse(Producto.objects.filter(nombre='Producto posterior').exists())
        # Se guardó la copia previa y se cerró la sesión
        self.assertEqual(len(list(self.carpeta.glob('antes_de_restaurar_*.respaldo'))), 1)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_clave_incorrecta_al_revisar_no_deja_nada_pendiente(self):
        self.client.force_login(self.admin)
        self._subir(clave='clave-que-no-es')
        self.assertNotIn('respaldo_pendiente', self.client.session)
        self.assertNotContains(self.client.get(reverse('dashboard')), 'Confirmar restauración')


class ComandosRespaldoTests(BaseRespaldoTests):
    def test_comando_crea_verifica_y_restaura(self):
        call_command('copia_seguridad', stdout=StringIO())
        copias = list(self.carpeta.glob('alpaso_*.respaldo'))
        self.assertEqual(len(copias), 1)
        self.assertEqual(len(list(self.nube.glob('alpaso_*.respaldo'))), 1)
        call_command('copia_seguridad', verificar=str(copias[0]), stdout=StringIO())

        Producto.objects.filter(pk=self.naranja.pk).update(nombre='Cambiado')
        call_command('restaurar_copia', str(copias[0]), clave=CLAVE, si=True,
                     stdout=StringIO())
        self.assertEqual(Producto.objects.get(pk=self.naranja.pk).nombre, 'Naranja')


class EnlaceRecuperacionTests(BaseRespaldoTests):
    def test_admin_genera_enlace_de_un_solo_uso(self):
        self.client.force_login(self.admin)
        respuesta = self.client.post(reverse('dashboard_enlace_recuperacion', args=[self.cajero.pk]))
        self.assertRedirects(respuesta, '/dashboard/#usuarios', fetch_redirect_response=False)
        panel = self.client.get(reverse('dashboard'))
        enlace = panel.context['enlace_recuperacion']['enlace']
        self.assertIn('/accounts/reset/', enlace)
        self.assertContains(panel, 'Enlace de recuperación para')
        # Se muestra una sola vez
        self.assertNotContains(self.client.get(reverse('dashboard')), 'Enlace de recuperación para')

        visitante = self.client_class()
        paso = visitante.get(enlace.replace('http://testserver', ''), follow=True)
        self.assertContains(paso, 'name="new_password1"')
        visitante.post(paso.redirect_chain[-1][0], {'new_password1': 'Nueva#Clave2026', 'new_password2': 'Nueva#Clave2026'})
        self.cajero.refresh_from_db()
        self.assertTrue(self.cajero.check_password('Nueva#Clave2026'))
        # Ya usado: deja de servir
        otra = self.client_class().get(enlace.replace('http://testserver', ''), follow=True)
        self.assertNotContains(otra, 'name="new_password1"')

    def test_cajero_no_puede_generar_enlaces(self):
        self.client.force_login(self.cajero)
        respuesta = self.client.post(reverse('dashboard_enlace_recuperacion', args=[self.admin.pk]))
        self.assertNotEqual(respuesta.status_code, 200)

    def test_pagina_de_recuperacion_carga(self):
        self.assertEqual(self.client.get(reverse('password_reset')).status_code, 200)
