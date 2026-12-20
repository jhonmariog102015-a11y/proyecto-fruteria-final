"""Proveedores: formulario y CRUD desde el panel."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from principal.forms import ProveedorForm
from principal.models import Proveedor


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
        from principal.models import PerfilUsuario; PerfilUsuario.objects.filter(usuario=self.user).update(rol='admin')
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
        self.assertRedirects(response, '/dashboard/#proveedores', fetch_redirect_response=False)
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
        self.assertRedirects(response, '/dashboard/#proveedores', fetch_redirect_response=False)
        prov.refresh_from_db()
        self.assertEqual(prov.razon_social, 'Finca El Paraíso Orgánico')
        self.assertEqual(prov.calificacion_estrellas, Decimal('5.0'))
        self.assertEqual(prov.telefono, '3109998877')

    def test_eliminar_proveedor_dashboard(self):
        # Eliminar es una acción exclusiva de administradores
        self.user.perfil.rol = 'admin'
        self.user.perfil.save()
        prov = Proveedor.objects.create(
            razon_social='Distribuidora Andina',
            nit_rut='900777888-9',
            calificacion_estrellas=Decimal('3.8'),
            estado='Inactivo'
        )
        response = self.client.post(reverse('dashboard_eliminar_proveedor', args=[prov.id_proveedor]))
        self.assertRedirects(response, '/dashboard/#proveedores', fetch_redirect_response=False)
        self.assertFalse(Proveedor.objects.filter(id_proveedor=prov.id_proveedor).exists())
