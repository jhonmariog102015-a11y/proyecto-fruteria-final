"""CRUD de /gestion/ (productos y categorías) y su seguridad."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.models import Categoria, Producto


class CrudProductoFbvTests(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_user(
            username="gestor", password="Clave-segura-123", is_staff=True
        )
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=usuario).update(rol='admin')  # crear y editar productos es de administrador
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
                "tipo_item": "P",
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
        self.client.force_login(get_user_model().objects.create_superuser("jefe", password="Clave-segura-123"))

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
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=usuario).update(rol='admin')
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
        self.client.force_login(get_user_model().objects.create_superuser("jefe", password="Clave-segura-123"))

        respuesta_get = self.client.get(url)
        self.assertEqual(respuesta_get.status_code, 200)
        self.assertTrue(Categoria.objects.filter(pk=self.categoria.pk).exists())

        respuesta_post = self.client.post(url)
        self.assertRedirects(respuesta_post, reverse("principal:categoria_listar"))
        self.assertFalse(Categoria.objects.filter(pk=self.categoria.pk).exists())


class SoloAdminEliminaTests(TestCase):
    """Cajeros y bodegueros pueden ver y editar en /gestion/, pero solo un administrador borra."""

    def setUp(self):
        from principal.models import PerfilUsuario
        self.categoria = Categoria.objects.create(nombre="Granos")
        self.producto = Producto.objects.create(
            categoria=Categoria.objects.create(nombre="Frutas"), nombre="Pera",
            precio_venta_unitario=Decimal("2000"), costo_compra=Decimal("1000"),
        )
        self.usuarios = {}
        for rol in ("cajero", "bodeguero", "admin"):
            usuario = get_user_model().objects.create_user(username=rol, password="Clave-segura-123", is_staff=True)
            PerfilUsuario.objects.update_or_create(usuario=usuario, defaults={"rol": rol})
            self.usuarios[rol] = get_user_model().objects.get(pk=usuario.pk)

    def test_cajero_y_bodeguero_no_eliminan(self):
        for rol in ("cajero", "bodeguero"):
            with self.subTest(rol=rol):
                self.client.force_login(self.usuarios[rol])
                for url in (reverse("principal:producto_eliminar", args=[self.producto.pk]),
                            reverse("principal:categoria_eliminar", args=[self.categoria.pk])):
                    for metodo in (self.client.get, self.client.post):
                        respuesta = metodo(url)
                        self.assertRedirects(respuesta, "/dashboard/", fetch_redirect_response=False)
                self.assertTrue(Producto.objects.filter(pk=self.producto.pk).exists())
                self.assertTrue(Categoria.objects.filter(pk=self.categoria.pk).exists())
                # Ver la lista sí puede.
                self.assertEqual(self.client.get(reverse("principal:producto_listar")).status_code, 200)

    def test_rol_admin_elimina(self):
        self.client.force_login(self.usuarios["admin"])
        self.client.post(reverse("principal:producto_eliminar", args=[self.producto.pk]))
        self.client.post(reverse("principal:categoria_eliminar", args=[self.categoria.pk]))
        self.assertFalse(Producto.objects.filter(pk=self.producto.pk).exists())
        self.assertFalse(Categoria.objects.filter(pk=self.categoria.pk).exists())

    def test_anonimo_va_al_login(self):
        respuesta = self.client.post(reverse("principal:categoria_eliminar", args=[self.categoria.pk]))
        self.assertIn("/accounts/login/", respuesta.url)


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
