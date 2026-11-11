from decimal import Decimal
from django.test import TestCase
from principal.models import Categoria, Producto, PerfilUsuario, Venta
from django.contrib.auth import authenticate


class ProductoMargenOfertaTestCase(TestCase):
    def setUp(self):
        self.categoria = Categoria.objects.create(
            nombre="Frutas Frescas",
            descripcion="Frutas de temporada"
        )
        self.producto_normal = Producto.objects.create(
            nombre="Manzana Roja",
            categoria=self.categoria,
            costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('3500.00'),
            en_oferta=False,
            stock_actual=50
        )
        self.producto_oferta = Producto.objects.create(
            nombre="Naranja Valencia",
            categoria=self.categoria,
            costo_compra=Decimal('1000.00'),
            precio_venta_unitario=Decimal('2000.00'),
            en_oferta=True,
            precio_oferta=Decimal('1500.00'),
            stock_actual=80
        )

    def test_precio_efectivo_sin_oferta(self):
        self.assertEqual(self.producto_normal.precio_efectivo, Decimal('3500.00'))
        self.assertEqual(self.producto_normal.precio, Decimal('3500.00'))

    def test_precio_efectivo_con_oferta(self):
        self.assertEqual(self.producto_oferta.precio_efectivo, Decimal('1500.00'))
        self.assertEqual(self.producto_oferta.precio, Decimal('1500.00'))

    def test_margen_ganancia_sin_oferta(self):
        # 3500 - 2000 = 1500
        self.assertEqual(self.producto_normal.margen_ganancia, Decimal('1500.00'))
        # Rentabilidad sobre costo: (1500 / 2000) * 100 = 75.0%
        self.assertEqual(self.producto_normal.porcentaje_margen, Decimal('75.0'))

    def test_margen_ganancia_con_oferta(self):
        # Con oferta activa: 1500 - 1000 = 500
        self.assertEqual(self.producto_oferta.margen_ganancia, Decimal('500.00'))
        # Rentabilidad sobre costo: (500 / 1000) * 100 = 50.0%
        self.assertEqual(self.producto_oferta.porcentaje_margen, Decimal('50.0'))

    def test_porcentaje_descuento(self):
        # (2000 - 1500) / 2000 * 100 = 25%
        self.assertAlmostEqual(self.producto_oferta.porcentaje_descuento, 25.0, places=1)
        self.assertEqual(self.producto_normal.porcentaje_descuento, 0.0)


from django.contrib.auth import get_user_model
from django.urls import reverse

class DashboardCrudTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='admin_test', password='password123', is_staff=True)
        self.client.login(username='admin_test', password='password123')
        self.categoria = Categoria.objects.create(nombre="Cítricos", descripcion="Frutas ácidas")

    def test_dashboard_view_acceso(self):
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Catálogo e Inventario en Tiempo Real")

    def test_crear_producto_dashboard(self):
        response = self.client.post(reverse('dashboard_crear_producto'), {
            'nombre': 'Limón Tahití',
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
        self.assertRedirects(response, reverse('dashboard'))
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
        self.assertRedirects(response, reverse('dashboard'))
        prod.refresh_from_db()
        self.assertEqual(prod.nombre, 'Mandarina Criolla')
        self.assertEqual(prod.costo_compra, Decimal('1600'))
        self.assertEqual(prod.precio_venta_unitario, Decimal('2800'))

    def test_eliminar_producto_dashboard(self):
        prod = Producto.objects.create(
            nombre='Toronja',
            categoria=self.categoria,
            costo_compra=Decimal('1000'),
            precio_venta_unitario=Decimal('2000'),
            stock_actual=20
        )
        response = self.client.post(reverse('dashboard_eliminar_producto', args=[prod.id_producto]))
        self.assertRedirects(response, reverse('dashboard'))
        self.assertFalse(Producto.objects.filter(id_producto=prod.id_producto).exists())

    def test_crear_categoria_dashboard(self):
        response = self.client.post(reverse('dashboard_crear_categoria'), {
            'nombre': 'Tubérculos',
            'descripcion': 'Papas y yucas'
        })
        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(Categoria.objects.filter(nombre='Tubérculos').exists())


from principal.models import Proveedor
from principal.forms import ProveedorForm


class ProveedorFormTestCase(TestCase):
    def test_proveedor_form_valido(self):
        data = {
            'razon_social': 'Finca Villa Diana',
            'nit_rut': '900456789-1',
            'contacto_nombre': 'Carlos Mendoza',
            'telefono': '3124567890',
            'email': 'carlos@villadiana.co',
            'calificacion_estrellas': '4.8',
            'estado': 'Activo'
        }
        form = ProveedorForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_proveedor_form_requiere_razon_y_nit(self):
        form = ProveedorForm(data={'calificacion_estrellas': '5.0'})
        self.assertFalse(form.is_valid())
        self.assertIn('razon_social', form.errors)
        self.assertIn('nit_rut', form.errors)

    def test_proveedor_form_calificacion_invalida(self):
        data = {
            'razon_social': 'Finca La Esperanza',
            'nit_rut': '900111222-3',
            'calificacion_estrellas': '6.5',
            'estado': 'Activo'
        }
        form = ProveedorForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn('calificacion_estrellas', form.errors)


class ProveedorDashboardCrudTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='admin_prov', password='password123', is_staff=True)
        self.client.login(username='admin_prov', password='password123')

    def test_crear_proveedor_dashboard(self):
        response = self.client.post(reverse('dashboard_crear_proveedor'), {
            'razon_social': 'Finca Santa Inés',
            'nit_rut': '800555444-2',
            'contacto_nombre': 'Mariana Gómez',
            'telefono': '3157894561',
            'email': 'santaines@frutales.co',
            'calificacion_estrellas': '4.9',
            'estado': 'Activo'
        })
        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(Proveedor.objects.filter(nit_rut='800555444-2').exists())
        prov = Proveedor.objects.get(nit_rut='800555444-2')
        self.assertEqual(prov.razon_social, 'Finca Santa Inés')

    def test_editar_proveedor_dashboard(self):
        prov = Proveedor.objects.create(
            razon_social='Finca El Paraíso',
            nit_rut='900333222-1',
            telefono='3101112233',
            calificacion_estrellas=Decimal('4.5'),
            estado='Activo'
        )
        response = self.client.post(reverse('dashboard_editar_proveedor', args=[prov.id_proveedor]), {
            'razon_social': 'Finca El Paraíso Orgánico',
            'nit_rut': '900333222-1',
            'contacto_nombre': 'Pedro Vargas',
            'telefono': '3109998877',
            'email': 'pedro@elparaiso.co',
            'calificacion_estrellas': '5.0',
            'estado': 'Activo'
        })
        self.assertRedirects(response, reverse('dashboard'))
        prov.refresh_from_db()
        self.assertEqual(prov.razon_social, 'Finca El Paraíso Orgánico')
        self.assertEqual(prov.calificacion_estrellas, Decimal('5.0'))
        self.assertEqual(prov.telefono, '3109998877')

    def test_eliminar_proveedor_dashboard(self):
        prov = Proveedor.objects.create(
            razon_social='Distribuidora Andina',
            nit_rut='900777888-9',
            calificacion_estrellas=Decimal('3.8'),
            estado='Inactivo'
        )
        response = self.client.post(reverse('dashboard_eliminar_proveedor', args=[prov.id_proveedor]))
        self.assertRedirects(response, reverse('dashboard'))
        self.assertFalse(Proveedor.objects.filter(id_proveedor=prov.id_proveedor).exists())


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
        response = self.client.get(reverse('dashboard_exportar_inventario_csv'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response['Content-Type'])
        self.assertIn('charset=utf-8-sig', response['Content-Type'])
        self.assertIn('inventario_el_paso_', response['Content-Disposition'])

        content = response.content.decode('utf-8-sig')
        self.assertIn('ID Producto;Nombre del Producto;Categoría;', content)
        self.assertIn('Maracuyá Amarillo', content)
        self.assertIn('Boyacá', content)


class ErrorPagesViewsTestCase(TestCase):
    def test_error_404_preview(self):
        response = self.client.get('/404/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Error 404', status_code=404)
        self.assertContains(response, 'Esta fruta se cayó del canasto', status_code=404)

    def test_error_500_preview(self):
        response = self.client.get('/500/')
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, 'Error 500', status_code=500)
        self.assertContains(response, 'Interrupción en la cosecha', status_code=500)


class RegistroViewTestCase(TestCase):
    def test_registro_view_get(self):
        response = self.client.get('/registro/')
        self.assertEqual(response.status_code, 200)

    def test_registro_view_post_exitoso(self):
        response = self.client.post('/registro/', {
            'username': 'nuevo_cliente',
            'email': 'nuevo@example.com',
            'telefono': '3109998877',
            'password': 'PasswordSeguro123!',
            'confirm_password': 'PasswordSeguro123!',
            'terms': 'on'
        })
        self.assertRedirects(response, reverse('index'))
        User = get_user_model()
        self.assertTrue(User.objects.filter(username='nuevo_cliente').exists())
        nuevo = User.objects.get(username='nuevo_cliente')
        self.assertTrue(hasattr(nuevo, 'perfil'))
        self.assertEqual(nuevo.perfil.rol, 'cliente')
        self.assertFalse(nuevo.is_staff)
        self.assertFalse(nuevo.is_superuser)

    def test_registro_view_previene_escalamiento_privilegios(self):
        # Un atacante intenta forzar rol admin por POST
        response = self.client.post('/registro/', {
            'username': 'hacker_user',
            'email': 'hacker@example.com',
            'telefono': '3000000000',
            'rol': 'admin',
            'password': 'PasswordSeguro123!',
            'confirm_password': 'PasswordSeguro123!',
            'terms': 'on'
        })
        self.assertRedirects(response, reverse('index'))
        User = get_user_model()
        user = User.objects.get(username='hacker_user')
        # Debe ser forzado a cliente normal sin permisos de staff ni superuser
        self.assertEqual(user.perfil.rol, 'cliente')
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_registro_view_post_password_mismatch(self):
        response = self.client.post('/registro/', {
            'username': 'mismatch_user',
            'email': 'mismatch@example.com',
            'password': 'PasswordSeguro123!',
            'confirm_password': 'DifferentPassword123!',
            'terms': 'on'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Las contraseñas ingresadas no coinciden')
        # Verifica persistencia del dato
        self.assertContains(response, 'value="mismatch_user"')

    def test_registro_view_post_terminos_obligatorios(self):
        response = self.client.post('/registro/', {
            'username': 'noterms_user',
            'email': 'noterms@example.com',
            'password': 'PasswordSeguro123!',
            'confirm_password': 'PasswordSeguro123!'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Debes aceptar los términos de servicio')

    def test_registro_view_post_email_invalido(self):
        response = self.client.post('/registro/', {
            'username': 'bademail_user',
            'email': 'correo_no_valido',
            'password': 'PasswordSeguro123!',
            'confirm_password': 'PasswordSeguro123!',
            'terms': 'on'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'formato válido')

    def test_creacion_usuario_crea_perfil_automaticamente(self):
        User = get_user_model()
        u = User.objects.create_user(username='auto_perfil_user', email='auto@fruteria.com', password='Password123!')
        self.assertTrue(hasattr(u, 'perfil'))
        self.assertEqual(u.perfil.rol, 'cliente')
        self.assertEqual(u.perfil.estado, 'activo')

    def test_autenticacion_por_email_y_username(self):
        User = get_user_model()
        User.objects.create_user(username='test_auth_user', email='test_auth@fruteria.com', password='PasswordSeguro123!')
        
        # Probar autenticación por nombre de usuario
        auth_by_user = authenticate(username='test_auth_user', password='PasswordSeguro123!')
        self.assertIsNotNone(auth_by_user)
        self.assertEqual(auth_by_user.username, 'test_auth_user')

        # Probar autenticación por correo electrónico
        auth_by_email = authenticate(username='test_auth@fruteria.com', password='PasswordSeguro123!')
        self.assertIsNotNone(auth_by_email)
        self.assertEqual(auth_by_email.username, 'test_auth_user')


# ==============================================================================
# PRUEBAS GUIA 4: FORMULARIOS, OPERACIONES CRUD Y SEGURIDAD (JUAN CARLOS)
# ==============================================================================

from .forms import CategoriaForm, ProductoForm


class FormulariosCrudTests(TestCase):
    def test_categoria_rechaza_nombre_vacio(self):
        formulario = CategoriaForm(data={"nombre": "   ", "descripcion": ""})
        self.assertFalse(formulario.is_valid())
        self.assertIn("nombre", formulario.errors)

    def test_producto_rechaza_precio_negativo(self):
        categoria = Categoria.objects.create(nombre="Frutas")
        formulario = ProductoForm(
            data={
                "categoria": categoria.pk,
                "nombre": "Manzana",
                "icono_emoji": "",
                "imagen_url": "",
                "origen": "Finca local",
                "unidad_medida": "kg",
                "brix_minimo": "0",
                "stock_actual": "1",
                "stock_minimo": "0",
                "precio_venta_unitario": "-1",
                "estado": "Disponible",
            }
        )
        self.assertFalse(formulario.is_valid())
        self.assertIn("precio_venta_unitario", formulario.errors)


class CrudProductoFbvTests(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_user(
            username="gestor", password="Clave-segura-123", is_staff=True
        )
        self.client.force_login(usuario)
        self.categoria = Categoria.objects.create(nombre="Frutas")
        self.producto = Producto.objects.create(
            categoria=self.categoria,
            nombre="Manzana",
            precio_venta_unitario=Decimal("2500.00"),
        )

    def test_listado_y_edicion_producto(self):
        respuesta_lista = self.client.get(reverse("principal:producto_listar"))
        respuesta_edicion = self.client.get(
            reverse("principal:producto_editar", args=[self.producto.pk])
        )

        self.assertEqual(respuesta_lista.status_code, 200)
        self.assertContains(respuesta_lista, "Manzana")
        self.assertEqual(respuesta_edicion.status_code, 200)

    def test_creacion_producto(self):
        respuesta = self.client.post(
            reverse("principal:producto_crear"),
            {
                "categoria": self.categoria.pk,
                "nombre": "Pera",
                "icono_emoji": "",
                "imagen_url": "",
                "origen": "Finca local",
                "unidad_medida": "kg",
                "brix_minimo": "0",
                "stock_actual": "1",
                "stock_minimo": "0",
                "precio_venta_unitario": "3000",
                "estado": "Disponible",
            },
        )

        self.assertRedirects(respuesta, reverse("principal:producto_listar"))
        self.assertTrue(Producto.objects.filter(nombre="Pera").exists())

    def test_actualizacion_producto(self):
        respuesta = self.client.post(
            reverse("principal:producto_editar", args=[self.producto.pk]),
            {
                "categoria": self.categoria.pk,
                "nombre": "Manzana roja",
                "icono_emoji": "",
                "imagen_url": "",
                "origen": "Finca local",
                "unidad_medida": "kg",
                "brix_minimo": "0",
                "stock_actual": "1",
                "stock_minimo": "0",
                "precio_venta_unitario": "2500",
                "estado": "Disponible",
            },
        )

        self.assertRedirects(respuesta, reverse("principal:producto_listar"))
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.nombre, "Manzana roja")

    def test_get_eliminar_solo_confirma_y_post_elimina(self):
        url = reverse("principal:producto_eliminar", args=[self.producto.pk])

        respuesta_get = self.client.get(url)
        self.assertEqual(respuesta_get.status_code, 200)
        self.assertTrue(Producto.objects.filter(pk=self.producto.pk).exists())

        respuesta_post = self.client.post(url)
        self.assertRedirects(respuesta_post, reverse("principal:producto_listar"))
        self.assertFalse(Producto.objects.filter(pk=self.producto.pk).exists())


class CrudCategoriaCbvTests(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_user(
            username="gestor_cat", password="Clave-segura-123", is_staff=True
        )
        self.client.force_login(usuario)
        self.categoria = Categoria.objects.create(nombre="Tropicales")

    def test_vista_lista_y_formulario_categoria(self):
        respuesta_lista = self.client.get(reverse("principal:categoria_listar"))
        respuesta_formulario = self.client.get(reverse("principal:categoria_crear"))

        self.assertEqual(respuesta_lista.status_code, 200)
        self.assertContains(respuesta_lista, "Tropicales")
        self.assertEqual(respuesta_formulario.status_code, 200)
        self.assertContains(respuesta_formulario, "Crear categoria")

    def test_creacion_y_actualizacion_categoria(self):
        respuesta_creacion = self.client.post(
            reverse("principal:categoria_crear"),
            {"nombre": "Citricos", "descripcion": "Frutas citricas"},
        )
        self.assertRedirects(
            respuesta_creacion, reverse("principal:categoria_listar")
        )
        categoria = Categoria.objects.get(nombre="Citricos")

        respuesta_edicion = self.client.post(
            reverse("principal:categoria_editar", args=[categoria.pk]),
            {"nombre": "Citricos frescos", "descripcion": "Seleccion citrica"},
        )
        self.assertRedirects(respuesta_edicion, reverse("principal:categoria_listar"))
        categoria.refresh_from_db()
        self.assertEqual(categoria.nombre, "Citricos frescos")

    def test_eliminacion_categoria_requiere_post(self):
        url = reverse("principal:categoria_eliminar", args=[self.categoria.pk])

        respuesta_get = self.client.get(url)
        self.assertEqual(respuesta_get.status_code, 200)
        self.assertTrue(Categoria.objects.filter(pk=self.categoria.pk).exists())

        respuesta_post = self.client.post(url)
        self.assertRedirects(respuesta_post, reverse("principal:categoria_listar"))
        self.assertFalse(Categoria.objects.filter(pk=self.categoria.pk).exists())


class SeguridadCrudTests(TestCase):
    def test_listados_requieren_autenticacion(self):
        rutas = [
            reverse("principal:producto_listar"),
            reverse("principal:categoria_listar"),
        ]

        for ruta in rutas:
            with self.subTest(ruta=ruta):
                respuesta = self.client.get(ruta)
                self.assertEqual(respuesta.status_code, 302)
                self.assertIn("/accounts/login/", respuesta.url)

    def test_logout_no_acepta_get(self):
        respuesta = self.client.get(reverse("logout"))
        self.assertEqual(respuesta.status_code, 405)

    def test_logout_por_post_cierra_sesion(self):
        usuario = get_user_model().objects.create_user(
            username="salida", password="Clave-segura-123"
        )
        self.client.force_login(usuario)

        respuesta = self.client.post(reverse("logout"))
        self.assertRedirects(respuesta, reverse("index"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_cliente_publico_bloqueado_en_dashboard_y_crud(self):
        cliente = get_user_model().objects.create_user(
            username="comprador_publico", password="Clave-segura-123", is_staff=False
        )
        self.client.force_login(cliente)
        for ruta in [reverse("dashboard"), reverse("principal:producto_listar"), reverse("dashboard_exportar_ventas_csv")]:
            res = self.client.get(ruta)
            self.assertRedirects(res, reverse("index"))


class UsuariosRolesDashboardTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        # 1. Super Admin
        self.superadmin = User.objects.create_superuser(username='super_boss', password='password123', email='super@fruteria.com')
        # 2. Bodeguero
        self.bodeguero = User.objects.create_user(username='carlos_bodega', password='password123', email='bodega@fruteria.com', is_staff=True)
        PerfilUsuario.objects.update_or_create(usuario=self.bodeguero, defaults={'rol': 'bodeguero', 'estado': 'activo', 'telefono': '3111111111'})
        # 3. Cajero
        self.cajero = User.objects.create_user(username='ana_caja', password='password123', email='caja@fruteria.com', is_staff=True)
        PerfilUsuario.objects.update_or_create(usuario=self.cajero, defaults={'rol': 'cajero', 'estado': 'activo', 'telefono': '3222222222'})
        # 4. Usuario Inactivo (no debe aparecer en activos)
        self.inactivo = User.objects.create_user(username='inactivo_user', password='password123', email='inactivo@fruteria.com', is_active=False)
        PerfilUsuario.objects.update_or_create(usuario=self.inactivo, defaults={'rol': 'cajero', 'estado': 'inactivo'})

        self.client.login(username='super_boss', password='password123')

    def test_dashboard_muestra_registros_activos_ordenados_por_roles(self):
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)

        # Verificar contexto de roles y registros activos
        perfiles = list(response.context['perfiles_usuarios'])
        # Debe haber exactamente 3 perfiles activos (super_boss, carlos_bodega, ana_caja)
        self.assertEqual(len(perfiles), 3)

        # Jerarquia estricta requerida: 1. Super Admin, 2. Bodeguero, 3. Cajero
        self.assertEqual(perfiles[0].usuario.username, 'super_boss')
        self.assertTrue(perfiles[0].usuario.is_superuser or perfiles[0].rol == 'admin')

        self.assertEqual(perfiles[1].usuario.username, 'carlos_bodega')
        self.assertEqual(perfiles[1].rol, 'bodeguero')

        self.assertEqual(perfiles[2].usuario.username, 'ana_caja')
        self.assertEqual(perfiles[2].rol, 'cajero')

        # Verificar metricas
        self.assertEqual(response.context['total_activos'], 3)
        self.assertEqual(response.context['total_superadmins'], 1)
        self.assertEqual(response.context['total_bodegueros'], 1)
        self.assertEqual(response.context['total_cajeros'], 1)

        # Verificar que el usuario inactivo NO aparece
        nombres = [p.usuario.username for p in perfiles]
        self.assertNotIn('inactivo_user', nombres)

    def test_crear_usuario_dashboard_exitoso(self):
        User = get_user_model()
        response = self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'pedro_bodeguero',
            'first_name': 'Pedro',
            'last_name': 'Ramirez',
            'email': 'pedro@fruteria.com',
            'telefono': '3009998877',
            'rol': 'bodeguero',
            'password': 'password123',
            'confirm_password': 'password123',
        })
        self.assertRedirects(response, '/dashboard/#usuarios')
        user = User.objects.get(username='pedro_bodeguero')
        self.assertEqual(user.first_name, 'Pedro')
        self.assertEqual(user.email, 'pedro@fruteria.com')
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.perfil.rol, 'bodeguero')
        self.assertEqual(user.perfil.telefono, '3009998877')
        self.assertEqual(user.perfil.estado, 'activo')

    def test_crear_usuario_dashboard_validaciones_duplicado_y_contrasena(self):
        User = get_user_model()
        # Contrasenas no coinciden
        response = self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'nuevo_user',
            'email': 'nuevo@fruteria.com',
            'rol': 'cajero',
            'password': 'pass1',
            'confirm_password': 'pass2',
        })
        self.assertFalse(User.objects.filter(username='nuevo_user').exists())

        # Username duplicado
        response = self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'ana_caja',
            'email': 'diferente@fruteria.com',
            'rol': 'cajero',
            'password': 'password123',
            'confirm_password': 'password123',
        })
        self.assertEqual(User.objects.filter(username='ana_caja').count(), 1)

    def test_editar_usuario_dashboard_exitoso(self):
        response = self.client.post(reverse('dashboard_editar_usuario', args=[self.cajero.pk]), {
            'username': 'ana_cajera_senior',
            'first_name': 'Ana',
            'last_name': 'Lopez',
            'email': 'ana_senior@fruteria.com',
            'telefono': '3555555555',
            'rol': 'cajero',
            'estado': 'activo',
            'nueva_password': '',
        })
        self.assertRedirects(response, '/dashboard/#usuarios')
        self.cajero.refresh_from_db()
        self.assertEqual(self.cajero.username, 'ana_cajera_senior')
        self.assertEqual(self.cajero.email, 'ana_senior@fruteria.com')
        self.assertEqual(self.cajero.first_name, 'Ana')
        self.assertEqual(self.cajero.perfil.telefono, '3555555555')

    def test_editar_usuario_dashboard_seguridad_cuenta_propia(self):
        # Intentar desactivarse a si mismo
        response = self.client.post(reverse('dashboard_editar_usuario', args=[self.superadmin.pk]), {
            'username': 'super_boss',
            'email': 'super@fruteria.com',
            'rol': 'admin',
            'estado': 'inactivo',
        })
        self.superadmin.refresh_from_db()
        self.assertTrue(self.superadmin.is_active)
        self.assertEqual(self.superadmin.perfil.estado, 'activo')

    def test_eliminar_usuario_dashboard_exitoso_post(self):
        User = get_user_model()
        cajero_id = self.cajero.pk
        response = self.client.post(reverse('dashboard_eliminar_usuario', args=[cajero_id]))
        self.assertRedirects(response, '/dashboard/#usuarios')
        self.assertFalse(User.objects.filter(pk=cajero_id).exists())

    def test_eliminar_usuario_dashboard_previene_auto_eliminacion(self):
        User = get_user_model()
        super_id = self.superadmin.pk
        response = self.client.post(reverse('dashboard_eliminar_usuario', args=[super_id]))
        self.assertRedirects(response, '/dashboard/#usuarios')
        self.assertTrue(User.objects.filter(pk=super_id).exists())

    def test_no_administrador_no_puede_crear_usuario(self):
        User = get_user_model()
        # Iniciar sesion como Cajero (no administrador)
        self.client.login(username='ana_caja', password='password123')
        response = self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'intento_cajero',
            'email': 'hacker@fruteria.com',
            'rol': 'admin',
            'password': 'password123',
            'confirm_password': 'password123',
        })
        self.assertRedirects(response, '/dashboard/#usuarios')
        self.assertFalse(User.objects.filter(username='intento_cajero').exists())

    def test_no_administrador_no_puede_editar_usuario(self):
        # Iniciar sesion como Bodeguero (no administrador)
        self.client.login(username='carlos_bodega', password='password123')
        response = self.client.post(reverse('dashboard_editar_usuario', args=[self.cajero.pk]), {
            'username': 'ana_modificada_ilegal',
            'email': 'ilegal@fruteria.com',
            'rol': 'admin',
            'estado': 'activo',
        })
        self.assertRedirects(response, '/dashboard/#usuarios')
        self.cajero.refresh_from_db()
        self.assertEqual(self.cajero.username, 'ana_caja')
        self.assertNotEqual(self.cajero.username, 'ana_modificada_ilegal')

    def test_no_administrador_no_puede_eliminar_usuario(self):
        User = get_user_model()
        # Iniciar sesion como Cajero (no administrador)
        self.client.login(username='ana_caja', password='password123')
        response = self.client.post(reverse('dashboard_eliminar_usuario', args=[self.bodeguero.pk]))
        self.assertRedirects(response, '/dashboard/#usuarios')
        self.assertTrue(User.objects.filter(pk=self.bodeguero.pk).exists())

    def test_no_administrador_ve_interfaz_solo_lectura(self):
        self.client.login(username='ana_caja', password='password123')
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['es_admin'])
        self.assertContains(response, 'Modo de solo lectura')
        self.assertContains(response, 'Solo Administrador')
        self.assertNotContains(response, 'onclick="abrirModalNuevoUsuario()"')

    def test_boton_iniciar_sesion_visible_para_anonimos(self):
        """Verifica que el boton Iniciar Sesion sea visible y destacado para usuarios anonimos."""
        self.client.logout()
        response = self.client.get(reverse('index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'btn-nav-login')
        self.assertContains(response, 'Iniciar Sesión')
        self.assertNotContains(response, 'btn-nav-admin')

    def test_boton_panel_admin_visible_para_autenticados(self):
        """Verifica que para usuarios autenticados se muestre el boton directo Panel Admin."""
        self.client.login(username='super_boss', password='password123')
        response = self.client.get(reverse('index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'btn-nav-admin')
        self.assertContains(response, 'Panel Admin')
        self.assertNotContains(response, 'btn-nav-login')

    def test_django_admin_solo_accesible_para_superadmin(self):
        """Verifica que /admin/ rechace staff no-superadmin y permita acceso a superadmin."""
        # 1. Staff normal sin superusuario
        self.client.login(username='carlos_bodega', password='password123')
        # Asegurar is_staff=True pero is_superuser=False
        self.bodeguero.is_staff = True
        self.bodeguero.is_superuser = False
        self.bodeguero.save()
        res_staff = self.client.get('/admin/')
        # Debe redirigir al login del admin porque no tiene permiso
        self.assertEqual(res_staff.status_code, 302)

        # 2. Superusuario
        self.client.login(username='super_boss', password='password123')
        res_super = self.client.get('/admin/')
        self.assertEqual(res_super.status_code, 200)

    def test_dashboard_oculta_django_admin_para_no_superadmin(self):
        """Verifica que el dashboard oculte enlaces a Django Admin si el usuario no es superadmin."""
        self.client.login(username='ana_caja', password='password123')
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Django Admin ↗')
        self.assertNotContains(response, 'href="/admin/principal/producto/"')
        self.assertNotContains(response, 'href="/admin/principal/proveedor/"')


class VentasTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username='cajero_test',
            email='cajero@fruteria.com',
            password='password123',
            is_staff=True
        )
        self.venta = Venta.objects.create(
            id_usuario_cajero=self.user,
            origen_venta='Tienda Física',
            subtotal=Decimal('15000.00'),
            descuento=Decimal('1000.00'),
            total_neto=Decimal('14000.00'),
            medio_pago='Efectivo',
            estado_venta='Completada'
        )

    def test_modelo_venta_str(self):
        self.assertIn(str(self.venta.id_venta), str(self.venta))
        self.assertIn('14000.00', str(self.venta))

    def test_dashboard_resumen_muestra_filtro_ganancias_y_tablas_reales(self):
        """Verifica que el Resumen muestre el filtro de ganancias (Día/Mes/Año) y elimine el módulo secundario."""
        self.client.login(username='cajero_test', password='password123')
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'panelFiltroGanancias')
        self.assertContains(response, 'tablaGananciasVentasBody')
        self.assertContains(response, 'tablaRentabilidadProductosBody')
        self.assertContains(response, 'globalSearchDropdown')
        self.assertNotContains(response, 'Ver Módulo Completo')

    def test_api_estado_tiempo_real_devuelve_metricas_y_ganancias_reales(self):
        """Verifica el endpoint de tiempo real con ganancias por Día, Mes, Año y General (requiere personal autenticado)."""
        self.client.login(username='cajero_test', password='password123')
        response = self.client.get(reverse('api_estado_tiempo_real'))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['ok'])
        self.assertIn('ganancias_periodos', data)
        for periodo in ('dia', 'mes', 'anio', 'general', 'catalogo'):
            self.assertIn(periodo, data['ganancias_periodos'])
            self.assertIn('ganancia', data['ganancias_periodos'][periodo])
        self.assertGreaterEqual(data['ganancias_periodos']['dia']['ingresos'], 14000.0)
        self.assertGreaterEqual(len(data['ventas']), 1)

    def test_api_estado_tiempo_real_protegida_y_catalogo_publico_seguro(self):
        """Verifica que usuarios anónimos o clientes no puedan leer costos/ganancias en /api/estado-tiempo-real/, pero sí /api/catalogo-tiempo-real/."""
        self.client.logout()
        resp_privada_anon = self.client.get(reverse('api_estado_tiempo_real'))
        self.assertEqual(resp_privada_anon.status_code, 302)

        resp_publica = self.client.get(reverse('api_catalogo_tiempo_real'))
        self.assertEqual(resp_publica.status_code, 200)
        data_pub = resp_publica.json()
        self.assertTrue(data_pub['ok'])
        self.assertIn('productos_resumen', data_pub)
        self.assertNotIn('ganancias_periodos', data_pub)
        self.assertNotIn('ventas', data_pub)
        for item in data_pub['productos_resumen']:
            self.assertNotIn('costo_compra', item)
            self.assertNotIn('ganancia_stock', item)

    def test_api_pedido_whatsapp_actualiza_y_elimina_en_tiempo_real(self):
        """Verifica que si el cliente modifica su pedido en el carrito, la venta se actualice en tiempo real."""
        import json
        # 1. Crear pedido inicial
        resp_crear = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'total': 15000,
                'items': [{'id': '1', 'nombre': 'Piña Golden', 'precio': 7500, 'cantidad': 2}],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_crear.status_code, 201)
        id_venta = resp_crear.json()['id_venta']

        # 2. Modificar cantidades del pedido existente en tiempo real
        resp_mod = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'id_venta': id_venta,
                'total': 30000,
                'items': [{'id': '1', 'nombre': 'Piña Golden', 'precio': 7500, 'cantidad': 4}],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_mod.status_code, 200)
        self.assertTrue(resp_mod.json()['updated'])
        venta_db = Venta.objects.get(pk=id_venta)
        self.assertEqual(venta_db.total_neto, Decimal('30000.00'))

        # 3. Vaciar carrito elimina el pedido pendiente en tiempo real
        resp_del = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'id_venta': id_venta,
                'total': 0,
                'items': [],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_del.status_code, 200)
        self.assertTrue(resp_del.json()['eliminada'])
        self.assertFalse(Venta.objects.filter(pk=id_venta).exists())

    def test_dashboard_muestra_ventas(self):
        self.client.login(username='cajero_test', password='password123')
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Gestión de Ventas')
        self.assertContains(response, 'seccion-ventas')
        self.assertContains(response, 'modalNuevaVenta')
        self.assertContains(response, 'modalEditarVenta')
        self.assertContains(response, 'modalEliminarVenta')
        self.assertContains(response, 'abrirModalNuevaVenta')

    def test_crear_venta_dashboard(self):
        self.client.login(username='cajero_test', password='password123')
        response = self.client.post(reverse('dashboard_crear_venta'), {
            'origen_venta': 'Tienda Virtual',
            'subtotal': '35000',
            'descuento': '5000',
            'total_neto': '30000',
            'medio_pago': 'Transferencia Bancaria',
            'estado_venta': 'Completada'
        })
        self.assertRedirects(response, '/dashboard/#ventas')
        self.assertTrue(Venta.objects.filter(origen_venta='Tienda Virtual', total_neto=Decimal('30000.00')).exists())

    def test_editar_venta_dashboard(self):
        self.client.login(username='cajero_test', password='password123')
        response = self.client.post(reverse('dashboard_editar_venta', args=[self.venta.pk]), {
            'origen_venta': 'Venta Mayorista',
            'subtotal': '50000',
            'descuento': '10000',
            'total_neto': '40000',
            'medio_pago': 'Nequi',
            'estado_venta': 'Completada'
        })
        self.assertRedirects(response, '/dashboard/#ventas')
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.origen_venta, 'Venta Mayorista')
        self.assertEqual(self.venta.total_neto, Decimal('40000.00'))

    def test_eliminar_venta_dashboard(self):
        self.client.login(username='cajero_test', password='password123')
        response = self.client.post(reverse('dashboard_eliminar_venta', args=[self.venta.pk]))
        self.assertRedirects(response, '/dashboard/#ventas')
        self.assertFalse(Venta.objects.filter(pk=self.venta.pk).exists())

    def test_login_redireccion_inteligente_por_rol(self):
        """Verifica que el login redirija clientes a la tienda ('/') y personal al '/dashboard/'."""
        User = get_user_model()
        cliente = User.objects.create_user(username='cliente_tienda', password='password123', is_staff=False)
        cliente.perfil.rol = 'cliente'
        cliente.perfil.save()

        resp_cliente = self.client.post(reverse('login_direct'), {
            'username': 'cliente_tienda',
            'password': 'password123',
        })
        self.assertRedirects(resp_cliente, reverse('index'))
        self.client.logout()

        resp_cajero = self.client.post(reverse('login_direct'), {
            'username': 'cajero_test',
            'password': 'password123',
        })
        self.assertRedirects(resp_cajero, reverse('dashboard'))

    def test_api_pedido_whatsapp_registra_venta_pendiente(self):
        """Verifica que el endpoint de WhatsApp cree automáticamente una Venta Pendiente."""
        import json
        resp = self.client.post(
            reverse('api_pedido_whatsapp'),
            data=json.dumps({
                'total': 24500,
                'items': [{'id': '1', 'nombre': 'Mango Tommy', 'precio': 12250, 'cantidad': 2}],
            }),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertTrue(data['ok'])
        venta_creada = Venta.objects.get(pk=data['id_venta'])
        self.assertEqual(venta_creada.origen_venta, 'WhatsApp')
        self.assertEqual(venta_creada.estado_venta, 'Pendiente')
        self.assertEqual(venta_creada.total_neto, Decimal('24500.00'))

    def test_exportar_ventas_csv_y_recibo_venta(self):
        """Verifica la exportación de ventas a CSV y el comprobante imprimible."""
        self.client.login(username='cajero_test', password='password123')
        resp_csv = self.client.get(reverse('dashboard_exportar_ventas_csv'))
        self.assertEqual(resp_csv.status_code, 200)
        self.assertIn('text/csv', resp_csv['Content-Type'])
        contenido_csv = resp_csv.content.decode('utf-8-sig')
        self.assertIn(f'#VTA-{self.venta.id_venta}', contenido_csv)

        resp_recibo = self.client.get(reverse('dashboard_recibo_venta', args=[self.venta.id_venta]))
        self.assertEqual(resp_recibo.status_code, 200)
        self.assertContains(resp_recibo, f'#VTA-{self.venta.id_venta}')
        self.assertContains(resp_recibo, 'Imprimir / Guardar PDF')

    def test_catalogo_frutas_muestra_estado_agotado(self):
        """Verifica que los productos sin stock o en estado Agotado deshabiliten el botón de compra."""
        cat = Categoria.objects.create(nombre='Tropicales Test')
        Producto.objects.create(
            nombre='Maracuyá Sin Stock',
            categoria=cat,
            costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('3800.00'),
            stock_actual=Decimal('0.000'),
            stock_minimo=Decimal('5.000'),
            estado='Agotado',
        )
        resp = self.client.get(reverse('catalogo_frutas'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'badge-agotado')
        self.assertContains(resp, 'add-btn-disabled')


class ExcelMacroWebIntegrationTestCase(TestCase):
    """
    Pruebas integrales de las 8 hojas del libro 'precios_(2).xlsm' implementadas en la web:
    1. DATOS (código, proveedor, línea P/G/E y filtro de insumos internos).
    2. PEDIDO - PAGOS - PRECIOS + Macro Sub FILTRAR() + Respaldo PRECIO BASE.
    3. Orden pedido (vista imprimible y WhatsApp).
    4. Formato Pedidos (Ped vs Recb con suma automática de stock en #inventario).
    5. PEDIDO GRANOS (línea G sin merma).
    6. Hoja4 (comparativo entre mercados anterior y actual).
    7. RESUMEN PAGOS (consolidación por proveedor).
    8. Hoja3 (redondeo comercial a múltiplos de $100 COP).
    """

    def setUp(self):
        from django.contrib.auth import get_user_model
        from principal.models import Proveedor, PedidoProveedor
        User = get_user_model()
        self.admin = User.objects.create_user(
            username='admin_excel',
            password='password123',
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username='admin_excel', password='password123')
        self.cat = Categoria.objects.create(nombre='Cítricos')
        self.prov = Proveedor.objects.create(
            razon_social='Raúl (Finca Cítricos)',
            nit_rut='900111222-3',
            telefono='3112345678',
            estado='Activo',
        )
        self.PedidoProveedor = PedidoProveedor

    def test_formula_merma_y_redondeo_comercial_hoja3(self):
        """Verifica que el costo unitario descuente la merma y redondee el precio al múltiplo de $100."""
        prod = Producto.objects.create(
            codigo='105',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Naranja Tangelo',
            categoria=self.cat,
            costo_bulto=Decimal('85000.00'),
            medida_bulto=Decimal('25.00'),
            merma_kg=Decimal('2.00'),
            factor_utilidad=Decimal('1.35'),
            redondeo_comercial=True,
            costo_compra=Decimal('3695.65'),
            precio_venta_unitario=Decimal('5000.00'),
            stock_actual=Decimal('20.000'),
        )
        # 25 - 2 = 23 unidades útiles
        self.assertEqual(prod.unidades_utiles_bulto, Decimal('23.00'))
        # 85000 / 23 = 3695.65 -> * 1.35 = 4989.13 -> redondeado a múltiplo de $100 = 5000
        self.assertEqual(prod.precio_venta_sugerido_hoja3, Decimal('5000.00'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('3241')), Decimal('3200'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('3250')), Decimal('3300'))

    def test_insumos_empaques_tipo_e_ocultos_en_tienda_publica(self):
        """Verifica que los ítems categoría E (Bolsas/Empaques de Hoja DATOS) no se exhiban al cliente."""
        prod_fruver = Producto.objects.create(
            codigo='101',
            tipo_item='P',
            nombre='Limón Tahití Visible',
            categoria=self.cat,
            costo_compra=Decimal('2000.00'),
            precio_venta_unitario=Decimal('3200.00'),
            stock_actual=Decimal('30.000'),
        )
        prod_bolsa = Producto.objects.create(
            codigo='901',
            tipo_item='E',
            nombre='Bolsa T-25 Interna',
            categoria=self.cat,
            costo_compra=Decimal('8000.00'),
            precio_venta_unitario=Decimal('9000.00'),
            stock_actual=Decimal('10.000'),
        )
        self.assertTrue(prod_fruver.visible_en_tienda)
        self.assertFalse(prod_bolsa.visible_en_tienda)

        resp_catalogo = self.client.get(reverse('catalogo_frutas'))
        self.assertContains(resp_catalogo, 'Limón Tahití Visible')
        self.assertNotContains(resp_catalogo, 'Bolsa T-25 Interna')

    def test_respaldo_precio_base_cuando_costo_bulto_es_cero(self):
        """Verifica que si costo_bulto se envía en 0, se conserve el costo_bulto base anterior."""
        prod = Producto.objects.create(
            codigo='102',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Mandarina Arrayana',
            categoria=self.cat,
            costo_bulto=Decimal('75000.00'),
            medida_bulto=Decimal('22.00'),
            merma_kg=Decimal('2.00'),
            factor_utilidad=Decimal('1.35'),
            costo_compra=Decimal('3750.00'),
            precio_venta_unitario=Decimal('5100.00'),
            stock_actual=Decimal('40.000'),
        )
        resp = self.client.post(reverse('dashboard_editar_producto', args=[prod.id_producto]), {
            'nombre': 'Mandarina Arrayana',
            'categoria_id': self.cat.id_categoria,
            'proveedor_id': self.prov.id_proveedor,
            'codigo': '102',
            'tipo_item': 'P',
            'costo_bulto': '0',  # No se compró hoy: debe conservar $75,000
            'medida_bulto': '22',
            'merma_kg': '2',
            'factor_utilidad': '1.35',
            'costo_compra': '3750',
            'precio_venta_unitario': '5100',
            'stock_actual': '40',
            'stock_minimo': '5',
            'unidad_medida': 'kg',
            'estado': 'Disponible',
        })
        self.assertRedirects(resp, reverse('dashboard'))
        prod.refresh_from_db()
        self.assertEqual(prod.costo_bulto, Decimal('75000.00'))

    def test_pedido_sedes_recepcion_ped_vs_recb_y_macro_limpiar(self):
        """Verifica el registro por sedes, chequeo Ped vs Recb sumando stock y Macro de limpieza."""
        prod = Producto.objects.create(
            codigo='103',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Piña Gold',
            categoria=self.cat,
            costo_bulto=Decimal('70000.00'),
            medida_bulto=Decimal('20.00'),
            merma_kg=Decimal('2.00'),  # 18 unidades útiles por bulto
            factor_utilidad=Decimal('1.35'),
            costo_compra=Decimal('3888.89'),
            precio_venta_unitario=Decimal('5300.00'),
            stock_actual=Decimal('10.000'),
        )
        # 1. Crear pedido por sedes (Tib=2, Nob=1, La14=1 -> Total Ped = 4 bultos)
        resp_crear = self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_producto': prod.id_producto,
            'id_proveedor': self.prov.id_proveedor,
            'cant_tibasosa': '2',
            'cant_nobsa': '1',
            'cant_fira': '0',
            'cant_aquitania': '0',
            'cant_la14': '1',
            'cant_la18': '0',
            'cantidad_recibida': '0',
            'costo_bulto': '72000',
            'pago_mercado_anterior': '210000',
            'estado_pago': 'Pendiente',
        })
        self.assertRedirects(resp_crear, '/dashboard/#proveedores')
        pedido = self.PedidoProveedor.objects.get(producto=prod)
        self.assertEqual(pedido.cantidad_pedida, Decimal('4.00'))
        self.assertEqual(pedido.requerido, 'SI')
        self.assertEqual(pedido.total_liquidacion, Decimal('288000.00'))

        # 2. Confirmar recepción física (Recb = 4 bultos -> +72 unidades útiles al stock)
        resp_recb = self.client.post(
            reverse('dashboard_confirmar_recepcion_pedido', args=[pedido.id_pedido]),
            {'cantidad_recibida': '4'}
        )
        self.assertRedirects(resp_recb, '/dashboard/#proveedores')
        pedido.refresh_from_db()
        prod.refresh_from_db()
        self.assertTrue(pedido.recibido_confirmado)
        # Stock inicial 10 + (4 bultos * 18 útiles) = 82
        self.assertEqual(prod.stock_actual, Decimal('82.000'))

        # 3. Ver Orden de Pedido (Hoja 3)
        resp_orden = self.client.get(reverse('dashboard_orden_pedido'))
        self.assertEqual(resp_orden.status_code, 200)
        self.assertContains(resp_orden, 'Piña Gold')

        # 4. Ejecutar Macro Limpiar Planilla (Nuevo Mercado)
        resp_limpiar = self.client.post(reverse('dashboard_macro_limpiar_pedidos'))
        self.assertRedirects(resp_limpiar, '/dashboard/#proveedores')
        pedido.refresh_from_db()
        self.assertEqual(pedido.cantidad_pedida, Decimal('0.00'))
        self.assertEqual(pedido.requerido, 'NO')
        self.assertEqual(pedido.pago_mercado_anterior, Decimal('288000.00'))

        # Verificar que el ciclo cerrado quedó archivado en HistorialMercadoProveedor
        from principal.models import HistorialMercadoProveedor
        hist = HistorialMercadoProveedor.objects.filter(producto=prod, proveedor=self.prov).first()
        self.assertIsNotNone(hist)
        self.assertEqual(hist.bultos_pedidos, Decimal('4.0'))
        self.assertEqual(hist.bultos_recibidos, Decimal('4.0'))
        self.assertEqual(hist.total_liquidacion, Decimal('288000.00'))

    def test_confirmacion_explicita_precio_venta_en_pedido_proveedor(self):
        """Verifica que cambiar costo_bulto en pedido no altere el precio público sin confirmación explícita."""
        prod = Producto.objects.create(
            codigo='110',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Aguacate Papelillo',
            categoria=self.cat,
            costo_bulto=Decimal('100000.00'),
            medida_bulto=Decimal('22.00'),
            merma_kg=Decimal('2.00'),  # 20 útiles -> costo 5000
            factor_utilidad=Decimal('1.40'),
            costo_compra=Decimal('5000.00'),
            precio_venta_unitario=Decimal('7000.00'),
            stock_actual=Decimal('15.000'),
        )
        # 1. Guardar pedido con nuevo costo_bulto=120000 SIN marcar actualizar_precio_venta
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_producto': prod.id_producto,
            'id_proveedor': self.prov.id_proveedor,
            'cant_tibasosa': '2',
            'cant_santa_rosa': '1',
            'costo_bulto': '120000',
            'monto_abonado': '100000',
            'estado_pago': 'Abonado',
        })
        prod.refresh_from_db()
        # El costo se actualiza (120000 / 20 = 6000), pero el precio de venta se mantiene en 7000
        self.assertEqual(prod.costo_bulto, Decimal('120000.00'))
        self.assertEqual(prod.costo_compra, Decimal('6000.00'))
        self.assertEqual(prod.precio_venta_unitario, Decimal('7000.00'))

        ped = self.PedidoProveedor.objects.get(producto=prod)
        self.assertEqual(ped.cantidad_pedida, Decimal('3.0'))
        self.assertEqual(ped.saldo_pendiente, Decimal('260000.00'))

        # 2. Guardar pedido marcando explícitamente actualizar_precio_venta='on'
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_pedido': ped.id_pedido,
            'id_producto': prod.id_producto,
            'id_proveedor': self.prov.id_proveedor,
            'cant_tibasosa': '2',
            'cant_santa_rosa': '1',
            'costo_bulto': '120000',
            'estado_pago': 'Abonado',
            'actualizar_precio_venta': 'on',
        })
        prod.refresh_from_db()
        # 6000 * 1.40 = 8400
        self.assertEqual(prod.precio_venta_unitario, Decimal('8400.00'))

    def test_detalle_venta_descuenta_y_reintegra_stock_con_ganancia_real(self):
        """Verifica que DetalleVenta calcule la ganancia real por ítem y descuente/reintegre stock atómicamente."""
        import json
        from principal.models import DetalleVenta
        prod = Producto.objects.create(
            codigo='120',
            tipo_item='P',
            proveedor=self.prov,
            nombre='Fresa Extra',
            categoria=self.cat,
            costo_compra=Decimal('4000.00'),
            precio_venta_unitario=Decimal('6500.00'),
            stock_actual=Decimal('20.000'),
        )
        # Crear venta Completada con 3 kg de Fresa Extra
        resp = self.client.post(reverse('dashboard_crear_venta'), {
            'origen_venta': 'Tienda Física',
            'subtotal': '19500',
            'descuento': '0',
            'total_neto': '19500',
            'medio_pago': 'Efectivo',
            'estado_venta': 'Completada',
            'items_json': json.dumps([
                {'id': prod.id_producto, 'nombre': 'Fresa Extra', 'precio': 6500, 'cantidad': 3}
            ]),
        })
        self.assertRedirects(resp, '/dashboard/#ventas')
        prod.refresh_from_db()
        self.assertEqual(prod.stock_actual, Decimal('17.000'))

        venta = Venta.objects.latest('id_venta')
        self.assertTrue(venta.stock_descontado)
        det = DetalleVenta.objects.get(venta=venta)
        self.assertEqual(det.costo_unitario, Decimal('4000.00'))
        self.assertEqual(det.precio_unitario, Decimal('6500.00'))
        self.assertEqual(det.ganancia_neta, Decimal('7500.00'))

        # Si la venta se cambia a Anulada, el stock se reintegra automáticamente
        self.client.post(reverse('dashboard_editar_venta', args=[venta.id_venta]), {
            'origen_venta': 'Tienda Física',
            'subtotal': '19500',
            'descuento': '0',
            'total_neto': '19500',
            'medio_pago': 'Efectivo',
            'estado_venta': 'Anulada',
        })
        prod.refresh_from_db()
        self.assertEqual(prod.stock_actual, Decimal('20.000'))

    def test_protect_impide_eliminar_proveedor_o_producto_con_historial(self):
        """Verifica que on_delete=PROTECT impida borrar productos o proveedores con pedidos financieros."""
        prod = Producto.objects.create(
            codigo='130',
            tipo_item='G',
            proveedor=self.prov,
            nombre='Arroz Roa Paca',
            categoria=self.cat,
            costo_compra=Decimal('3200.00'),
            precio_venta_unitario=Decimal('4200.00'),
            stock_actual=Decimal('50.000'),
        )
        self.PedidoProveedor.objects.create(
            producto=prod,
            proveedor=self.prov,
            cant_tibasosa=Decimal('5.0'),
            costo_bulto=Decimal('80000.00'),
        )
        resp_del_prov = self.client.post(reverse('dashboard_eliminar_proveedor', args=[self.prov.id_proveedor]))
        self.assertEqual(resp_del_prov.status_code, 302)
        self.assertTrue(self.prov.__class__.objects.filter(pk=self.prov.id_proveedor).exists())

        resp_del_prod = self.client.post(reverse('dashboard_eliminar_producto', args=[prod.id_producto]))
        self.assertEqual(resp_del_prod.status_code, 302)
        self.assertTrue(Producto.objects.filter(pk=prod.id_producto).exists())

    def test_modos_redondeo_hoja3_y_limpieza_telefono_whatsapp(self):
        """Verifica modos de redondeo (cercano, arriba, manual) y sanitización de teléfonos '0.0'."""
        from principal.models import limpiar_telefono_whatsapp
        self.assertEqual(limpiar_telefono_whatsapp('0.0'), '')
        self.assertEqual(limpiar_telefono_whatsapp('0'), '')
        self.assertEqual(limpiar_telefono_whatsapp('3112345678.0'), '573112345678')

        # 2112.5 -> cercano = 2100, arriba = 2200
        self.assertEqual(Producto.redondear_hoja3(Decimal('2112.5'), modo='cercano'), Decimal('2100'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('2112.5'), modo='arriba'), Decimal('2200'))
        # Menor a 1000 redondea a múltiplo de 50
        self.assertEqual(Producto.redondear_hoja3(Decimal('730'), modo='cercano'), Decimal('750'))
        self.assertEqual(Producto.redondear_hoja3(Decimal('710'), modo='arriba'), Decimal('750'))

    def _crear_excel_con_layout_real(self):
        """Genera un libro con la MISMA estructura de columnas que precios_(2).xlsm real."""
        import datetime
        import tempfile
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'DATOS'
        ws.append([])
        ws.append([None, 'CODIGO', 'CATEGORIA', 'PRODUCTO', 'MEDIDA', 'MERMA', '% UTILIDAD', 'PROVEEDOR', 'CELULAR'])
        ws.append([None, 'za13', 'P', 'Agua Hazz Pj', 22, 2, 1.4, 'ELIZA', 3107858686.0])
        ws.append([None, 'E003', 'E', 'BANDEJA I PEQUEÑA', 1.0, None, None, 'ZZ BOLSAS D', 0.0])
        ws.append([None, 'GA03', 'G', 'Arroz 3000 gr', 5, None, None, None, None])
        ws.append([None, 'OTR1', None, 'ZZ Varios 1', None, None, None, None, None])
        ws.append([None, 'Y03', 'O', 'Yogurt', 1.0, None, None, None, None])
        ws.append([None, 'Y04', 'O', 'Yogurt', 1.0, None, None, None, None])  # mismo nombre, otro código

        ped = wb.create_sheet('PEDIDO - PAGOS - PRECIOS')
        for _ in range(3):
            ped.append([])
        ped.append([None, 'FECHA DE PEDIDO'] + [None] * 4 + ['PRODUCTO'])
        fila_vacia = [None] * 16

        def fila(fecha, codigo, precio):
            f = list(fila_vacia)
            f[1], f[5], f[15] = fecha, codigo, precio
            return f
        ped.append(fila(datetime.datetime(2025, 2, 9), 'za13', 80000))
        ped.append(fila(datetime.datetime(2025, 2, 16), 'za13', '  44,000 '))   # texto sucio: $44.000
        ped.append(fila('9-Feb', 'za13', 1))                                   # fecha texto: se ignora

        gr = wb.create_sheet('PEDIDO GRANOS')
        for _ in range(3):
            gr.append([])
        g = [None] * 17
        g[5], g[15], g[16] = 'GA03', 11520, 1.22
        gr.append(g)

        tmp = tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False)
        tmp.close()
        wb.save(tmp.name)
        return tmp.name

    def test_comando_importar_excel_con_estructura_real_sin_inventar_datos(self):
        """Verifica el importador con el layout real de DATOS/PEDIDO: sin stock, proveedor ni precios inventados."""
        import os
        from django.core.management import call_command

        ruta = self._crear_excel_con_layout_real()
        try:
            call_command('importar_excel', archivo=ruta, dry_run=True)
            self.assertFalse(Producto.objects.filter(codigo='ZA13').exists())  # dry-run no guarda

            call_command('importar_excel', archivo=ruta)

            agua = Producto.objects.get(codigo='ZA13')
            self.assertEqual(agua.nombre, 'Agua Hazz Pj')
            self.assertEqual(agua.tipo_item, 'P')
            self.assertEqual(agua.medida_bulto, Decimal('22.00'))
            self.assertEqual(agua.merma_kg, Decimal('2.00'))
            # Último mercado con fecha real = 44.000 (texto '  44,000 '); 44000 / (22-2) = 2200 -> x1.4 = 3080 -> 3100
            self.assertEqual(agua.costo_bulto, Decimal('44000.00'))
            self.assertEqual(agua.costo_bulto_anterior, Decimal('80000.00'))
            self.assertEqual(agua.costo_compra, Decimal('2200.00'))
            self.assertEqual(agua.precio_venta_unitario, Decimal('3100.00'))
            self.assertEqual(agua.stock_actual, Decimal('0.000'))
            self.assertEqual(agua.proveedor.razon_social, 'ELIZA')
            self.assertEqual(agua.proveedor.telefono, '3107858686')

            bandeja = Producto.objects.get(codigo='E003')
            self.assertEqual(bandeja.tipo_item, 'E')
            self.assertEqual(bandeja.proveedor.telefono, '')            # 0.0 -> vacío
            self.assertEqual(bandeja.proveedor.telefono_whatsapp, '')

            arroz = Producto.objects.get(codigo='GA03')
            self.assertEqual(arroz.factor_utilidad, Decimal('1.22'))     # factor tomado de PEDIDO GRANOS
            self.assertEqual(arroz.costo_compra, Decimal('11520.00'))
            self.assertIsNone(arroz.proveedor)                           # no se inventa 'Central de Abastos'

            # Mismo nombre, códigos distintos: no se fusionan
            self.assertEqual(Producto.objects.filter(nombre='Yogurt').count(), 2)

            # Productos sin costo digitado: precio 0, 'Próximamente' y ocultos de la tienda pública
            varios = Producto.objects.get(codigo='OTR1')
            self.assertEqual(varios.precio_venta_unitario, Decimal('0.00'))
            self.assertEqual(varios.estado, 'Próximamente')
            visibles = set(Producto.visibles_en_tienda().values_list('codigo', flat=True))
            self.assertIn('ZA13', visibles)
            self.assertNotIn('OTR1', visibles)
            self.assertNotIn('E003', visibles)
            self.assertNotIn('Y03', visibles)

            # Reimportar no duplica ni toca stock ni precios existentes
            agua.stock_actual = Decimal('7.000')
            agua.save()
            call_command('importar_excel', archivo=ruta)
            self.assertEqual(Producto.objects.filter(codigo='ZA13').count(), 1)
            agua.refresh_from_db()
            self.assertEqual(agua.stock_actual, Decimal('7.000'))
        finally:
            if os.path.exists(ruta):
                os.remove(ruta)

    def test_pedido_no_sobrescribe_proveedor_habitual_del_producto(self):
        """En el Excel real ~22% de los pedidos van a un proveedor distinto al de DATOS: no se debe pisar el habitual."""
        from principal.models import Proveedor
        otro = Proveedor.objects.create(razon_social='Otro Proveedor', nit_rut='900-OTRO', estado='Activo')
        prod = Producto.objects.create(
            codigo='140', tipo_item='P', proveedor=self.prov, nombre='Mora', categoria=self.cat,
            costo_compra=Decimal('3000.00'), precio_venta_unitario=Decimal('4500.00'),
        )
        self.client.post(reverse('dashboard_guardar_pedido_proveedor'), {
            'id_producto': prod.id_producto, 'id_proveedor': otro.id_proveedor, 'cant_tibasosa': '1', 'costo_bulto': '0',
        })
        prod.refresh_from_db()
        self.assertEqual(prod.proveedor_id, self.prov.id_proveedor)
        self.assertTrue(self.PedidoProveedor.objects.filter(producto=prod, proveedor=otro).exists())

    def test_catalogo_publico_oculta_productos_sin_precio_y_comodines_zz(self):
        """La vitrina no debe mostrar $0, 'ZZ Varios' ni 'Próximamente' tras importar la hoja DATOS."""
        Producto.objects.create(nombre='ZZ Varios 9', categoria=self.cat, costo_compra=Decimal('1.00'),
                                precio_venta_unitario=Decimal('2000.00'), stock_actual=Decimal('5.000'))
        Producto.objects.create(nombre='Sin Precio Aun', categoria=self.cat, costo_compra=Decimal('0.00'),
                                precio_venta_unitario=Decimal('0.00'), stock_actual=Decimal('5.000'))
        Producto.objects.create(nombre='Fruta Con Precio', categoria=self.cat, costo_compra=Decimal('1000.00'),
                                precio_venta_unitario=Decimal('2000.00'), stock_actual=Decimal('5.000'))
        resp = self.client.get(reverse('catalogo_frutas'))
        self.assertContains(resp, 'Fruta Con Precio')
        self.assertNotContains(resp, 'ZZ Varios 9')
        self.assertNotContains(resp, 'Sin Precio Aun')
        nombres_api = [x['nombre'] for x in self.client.get(reverse('api_catalogo_tiempo_real')).json()['productos_resumen']]
        self.assertIn('Fruta Con Precio', nombres_api)
        self.assertNotIn('ZZ Varios 9', nombres_api)
        self.assertNotIn('Sin Precio Aun', nombres_api)
