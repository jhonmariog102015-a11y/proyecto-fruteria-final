"""Usuarios del personal, roles y permisos."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.models import PerfilUsuario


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
            'password': 'Bodega#Segura2026',
            'confirm_password': 'Bodega#Segura2026',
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
        # La sección de usuarios no se muestra a quien no es administrador
        self.assertNotContains(response, 'id="seccion-usuarios"')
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


class SuperusuarioSoloLoGestionaOtroTests(TestCase):
    """Hallazgo 1: el rol admin no da superusuario ni deja tocar cuentas de superusuario."""

    def setUp(self):
        User = get_user_model()
        self.super = User.objects.create_superuser('jefe_super', 'jefe@fruteria.co', 'Clave#Super2026')
        self.admin = User.objects.create_user('admin_panel', 'admin@fruteria.co', 'Clave#Admin2026', is_staff=True)
        PerfilUsuario.objects.update_or_create(usuario=self.admin, defaults={'rol': 'admin'})
        self.cajero = User.objects.create_user('cajero_x', 'cajero@fruteria.co', 'Clave#Cajero2026', is_staff=True)
        PerfilUsuario.objects.update_or_create(usuario=self.cajero, defaults={'rol': 'cajero'})
        self.client.force_login(self.admin)

    def _editar(self, usuario, **extra):
        datos = {'username': usuario.username, 'email': usuario.email, 'rol': 'admin', 'estado': 'activo'}
        datos.update(extra)
        return self.client.post(reverse('dashboard_editar_usuario', args=[usuario.pk]), datos)

    def test_crear_admin_no_crea_superusuario(self):
        self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'nuevo_admin', 'email': 'nuevo@fruteria.co', 'rol': 'admin',
            'password': 'Clave#Nuevo2026', 'confirm_password': 'Clave#Nuevo2026',
        })
        nuevo = get_user_model().objects.get(username='nuevo_admin')
        self.assertFalse(nuevo.is_superuser)
        self.assertEqual(nuevo.perfil.rol, 'admin')
        self.assertEqual(nuevo.perfil.nombre_rol, 'Administrador')
        # Igual con un superusuario creando: el superusuario se da en /admin/.
        self.client.force_login(self.super)
        self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'otro_admin', 'email': 'otro@fruteria.co', 'rol': 'admin',
            'password': 'Clave#Otro2026', 'confirm_password': 'Clave#Otro2026',
        })
        self.assertFalse(get_user_model().objects.get(username='otro_admin').is_superuser)

    def test_admin_no_se_asciende_a_si_mismo(self):
        self._editar(self.admin, rol='admin')
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_superuser)
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_admin_no_toca_cuentas_de_superusuario(self):
        clave_antes = self.super.password
        self._editar(self.super, rol='cajero', estado='inactivo', nueva_password='Otra#Clave2026')
        self.client.post(reverse('dashboard_eliminar_usuario', args=[self.super.pk]))
        self.client.post(reverse('dashboard_enlace_recuperacion', args=[self.super.pk]))
        self.super.refresh_from_db()
        self.assertTrue(self.super.is_superuser)
        self.assertTrue(self.super.is_active)
        self.assertEqual(self.super.password, clave_antes)
        self.assertNotIn('enlace_recuperacion', self.client.session)
        panel = self.client.get(reverse('dashboard'))
        self.assertContains(panel, 'Solo superusuario')

    def test_admin_si_gestiona_al_resto_del_personal(self):
        self._editar(self.cajero, rol='bodeguero')
        self.cajero.refresh_from_db()
        self.assertEqual(self.cajero.perfil.rol, 'bodeguero')
        self.client.post(reverse('dashboard_enlace_recuperacion', args=[self.cajero.pk]))
        self.assertIn('enlace_recuperacion', self.client.session)

    def test_superusuario_gestiona_a_otro_superusuario_y_puede_bajarle_el_rol(self):
        otro = get_user_model().objects.create_superuser('otro_super', 'otro.super@fruteria.co', 'Clave#Otro2026')
        self.client.force_login(self.super)
        self._editar(otro, rol='cajero')
        otro.refresh_from_db()
        self.assertFalse(otro.is_superuser)
        self.assertEqual(otro.perfil.rol, 'cajero')


class Revision3UsuariosTests(TestCase):
    """Revisión del 24 dic: validación de datos, duplicados sin importar mayúsculas, inactivos."""

    def setUp(self):
        User = get_user_model()
        self.jefe = User.objects.create_superuser('jefe_usr', password='x', email='jefe@fruteria.com')
        self.client.force_login(self.jefe)
        self.User = User

    def _crear(self, **extra):
        datos = {'username': 'nuevo', 'email': 'nuevo@fruteria.com', 'telefono': '3001112233', 'rol': 'cajero',
                 'password': 'Clave-Segura-2026', 'confirm_password': 'Clave-Segura-2026'}
        datos.update(extra)
        return self.client.post(reverse('dashboard_crear_usuario'), datos)

    def test_datos_invalidos_no_se_guardan(self):
        for extra in ({'email': 'no-es-correo'}, {'username': '<img src=x onerror=alert(1)>'},
                      {'username': 'u' * 151}, {'telefono': '9' * 21}, {'email': 'JEFE@fruteria.com'},
                      {'username': 'JEFE_USR'}):
            self._crear(**extra)
            self.assertFalse(self.User.objects.exclude(pk=self.jefe.pk).exists(), extra)
        self._crear()
        self.assertTrue(self.User.objects.filter(username='nuevo').exists())

    def test_usuario_viejo_con_espacio_se_puede_editar(self):
        viejo = self.User.objects.create_user('Jhon Prueba', password='x', email='viejo@fruteria.com', is_staff=True)
        r = self.client.post(reverse('dashboard_editar_usuario', args=[viejo.pk]), {
            'username': 'Jhon Prueba', 'email': 'viejo@fruteria.com', 'telefono': '3000000000', 'rol': 'cajero',
            'estado': 'activo'}, follow=True)
        self.assertContains(r, 'actualizados')

    def test_perfil_inactivo_no_inicia_sesion_y_se_puede_reactivar(self):
        empleado = self.User.objects.create_user('empleado', password='Clave-Segura-2026', email='e@fruteria.com',
                                                 is_staff=True)
        PerfilUsuario.objects.filter(usuario=empleado).update(rol='cajero', estado='inactivo')
        self.client.logout()
        self.assertFalse(self.client.login(username='empleado', password='Clave-Segura-2026'))
        self.client.force_login(self.jefe)
        r = self.client.get(reverse('dashboard'))
        self.assertIn(empleado.perfil, list(r.context['perfiles_inactivos']))
        self.assertContains(r, 'Editar o reactivar')
        self.client.post(reverse('dashboard_editar_usuario', args=[empleado.pk]), {
            'username': 'empleado', 'email': 'e@fruteria.com', 'rol': 'cajero', 'estado': 'activo'})
        self.client.logout()
        self.assertTrue(self.client.login(username='empleado', password='Clave-Segura-2026'))

    def test_usuario_con_mermas_se_desactiva_en_vez_de_borrarse(self):
        from decimal import Decimal
        from principal.models import Categoria, Merma, Producto
        bodeguero = self.User.objects.create_user('bod_usr', password='x', email='b@fruteria.com', is_staff=True)
        prod = Producto.objects.create(categoria=Categoria.objects.create(nombre='Frutas'), nombre='Kiwi',
                                       costo_compra=Decimal('1'), precio_venta_unitario=Decimal('2'))
        Merma.objects.create(producto=prod, cantidad=Decimal('1'), motivo='danado', usuario=bodeguero)
        self.client.post(reverse('dashboard_eliminar_usuario', args=[bodeguero.pk]))
        bodeguero.refresh_from_db()
        self.assertFalse(bodeguero.is_active)
        self.assertEqual(Merma.objects.get().usuario, bodeguero)


class Revision3UsuariosViejosTests(TestCase):
    """Verificación del 24 dic: cuentas viejas con correo repetido se editan sin cambiar el correo."""

    def setUp(self):
        User = get_user_model()
        self.jefe = User.objects.create_superuser('jefe_v3', password='x', email='jefe3@fruteria.com')
        self.client.force_login(self.jefe)
        self.uno = User.objects.create_user('uno', password='x', email='mismo@correo.com', is_staff=True)
        self.dos = User.objects.create_user('dos', password='x', email='mismo@correo.com', is_staff=True)

    def test_editar_sin_cambiar_correo_repetido(self):
        r = self.client.post(reverse('dashboard_editar_usuario', args=[self.uno.pk]), {
            'username': 'uno', 'email': 'mismo@correo.com', 'telefono': '3001234567', 'rol': 'cajero',
            'estado': 'activo'}, follow=True)
        self.assertContains(r, 'actualizados')
        self.assertEqual(self.uno.perfil.__class__.objects.get(usuario=self.uno).telefono, '3001234567')

    def test_mayusculas_con_tilde_y_enie(self):
        get_user_model().objects.create_user('Ñoño', password='x', email='n@fruteria.com')
        self.client.post(reverse('dashboard_crear_usuario'), {
            'username': 'ÑOÑO', 'email': 'otro@fruteria.com', 'rol': 'cajero',
            'password': 'Clave-Segura-2026', 'confirm_password': 'Clave-Segura-2026'})
        self.assertFalse(get_user_model().objects.filter(username='ÑOÑO').exists())
