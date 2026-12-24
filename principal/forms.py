# ==============================================================================
# FORMULARIOS ROBUSTOS DEL SISTEMA (principal/forms.py)
# Valida reglas de negocio, tipos de datos y persistencia con Django ModelForm.
# ==============================================================================

import re
from decimal import Decimal
from typing import ClassVar
from django import forms
from django.contrib.auth.forms import AuthenticationForm
from .models import Producto, Categoria, Proveedor
from .permisos import es_personal_operativo

MAX_VIDA_UTIL_DIAS = 3650


class ProductoForm(forms.ModelForm):
    """
    Formulario para creación y edición de productos agrícolas, granos e insumos.
    Aplica validaciones financieras de margen, coherencia de precios y liquidación
    automática por bulto/paca con merma y redondeo comercial (Hojas: DATOS, PRECIOS, GRANOS y Hoja3).
    """
    class Meta:
        model = Producto
        fields = [
            'categoria',
            'proveedor',
            'codigo',
            'tipo_item',
            'nombre',
            'costo_bulto',
            'costo_bulto_anterior',
            'medida_bulto',
            'merma_kg',
            'factor_utilidad',
            'precio_venta_anterior',
            'redondeo_comercial',
            'modo_redondeo',
            'costo_compra',
            'precio_venta_unitario',
            'en_oferta',
            'precio_oferta',
            'stock_actual',
            'stock_minimo',
            'vida_util_dias',
            'unidad_medida',
            'brix_minimo',
            'origen',
            'icono_emoji',
            'imagen_url',
            'estado'
        ]
        labels: ClassVar[dict[str, str]] = {
            'categoria': 'Categoría',
            'proveedor': 'Proveedor aliado (Hoja DATOS)',
            'codigo': 'Código (Hoja DATOS)',
            'tipo_item': 'Línea Operativa (P/G/E/O)',
            'nombre': 'Nombre del producto',
            'costo_bulto': 'Costo del Bulto / Paca',
            'costo_bulto_anterior': 'Costo Bulto Anterior',
            'medida_bulto': 'Medida Bulto / Unidades por Paca',
            'merma_kg': 'Merma en Kg',
            'factor_utilidad': 'Factor % Utilidad (ej. 1.40)',
            'precio_venta_anterior': 'Precio Venta Anterior',
            'redondeo_comercial': 'Redondeo Comercial Hoja3 ($50/$100)',
            'modo_redondeo': 'Modo de Redondeo (Cercano / Arriba / Manual)',
            'costo_compra': 'Costo de compra',
            'precio_venta_unitario': 'Precio de venta unitario',
            'en_oferta': '¿En oferta / promoción?',
            'precio_oferta': 'Precio de oferta',
            'stock_actual': 'Stock actual',
            'stock_minimo': 'Stock mínimo',
            'vida_util_dias': 'Días en buen estado (0 = no vence)',
            'unidad_medida': 'Unidad de medida',
            'brix_minimo': 'Grados Brix mínimos',
            'origen': 'Origen y cosecha',
            'icono_emoji': 'Icono / Identificador',
            'imagen_url': 'URL de imagen',
            'estado': 'Estado',
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'proveedor': forms.Select(attrs={'class': 'form-select'}),
            'codigo': forms.TextInput(attrs={'class': 'form-control'}),
            'tipo_item': forms.Select(attrs={'class': 'form-select'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'costo_bulto': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'costo_bulto_anterior': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'medida_bulto': forms.NumberInput(attrs={'class': 'form-control', 'min': '0.01', 'step': '0.01'}),
            'merma_kg': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'factor_utilidad': forms.NumberInput(attrs={'class': 'form-control', 'min': '1.01', 'step': '0.01'}),
            'precio_venta_anterior': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'redondeo_comercial': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'modo_redondeo': forms.Select(attrs={'class': 'form-select'}),
            'costo_compra': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'precio_venta_unitario': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'en_oferta': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'precio_oferta': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'stock_actual': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.001'}),
            'stock_minimo': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.001'}),
            'vida_util_dias': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'max': '3650', 'step': '1'}),
            'unidad_medida': forms.TextInput(attrs={'class': 'form-control'}),
            'brix_minimo': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'origen': forms.TextInput(attrs={'class': 'form-control'}),
            'icono_emoji': forms.TextInput(attrs={'class': 'form-control'}),
            'imagen_url': forms.URLInput(attrs={'class': 'form-control'}),
            'estado': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        data = None
        if len(args) > 0 and args[0] is not None:
            data = args[0].copy()
            args = list(args)
        elif 'data' in kwargs and kwargs['data'] is not None:
            data = kwargs['data'].copy()

        inst = kwargs.get('instance')

        if data is not None:
            if 'categoria_id' in data and not data.get('categoria'):
                data['categoria'] = data.get('categoria_id')
            if 'proveedor_id' in data and not data.get('proveedor'):
                data['proveedor'] = data.get('proveedor_id')

            campos_num = [
                'costo_compra', 'precio_venta_unitario', 'precio_oferta',
                'stock_actual', 'stock_minimo', 'costo_bulto', 'costo_bulto_anterior',
                'medida_bulto', 'merma_kg', 'factor_utilidad', 'precio_venta_anterior'
            ]
            for campo in campos_num:
                if campo in data and isinstance(data[campo], str):
                    val = data[campo].strip().replace(',', '.')
                    if campo == 'precio_oferta' and (val == '' or not data.get('en_oferta')):
                        data[campo] = None
                    else:
                        data[campo] = val

            if not data.get('imagen_url'):
                data['imagen_url'] = getattr(inst, 'imagen_url', '') or ''
            if not data.get('origen'):
                data['origen'] = getattr(inst, 'origen', '') or 'Cosecha: Hace 1 día • Finca El Campo'
            if 'icono_emoji' not in data:
                data['icono_emoji'] = getattr(inst, 'icono_emoji', '') or ''
            if not data.get('estado'):
                data['estado'] = getattr(inst, 'estado', '') or 'Disponible'
            if not data.get('unidad_medida'):
                data['unidad_medida'] = getattr(inst, 'unidad_medida', '') or 'kg'
            # Al editar se conserva la línea que tenía; al crear hay que elegirla (no se asume «P»).
            if not data.get('tipo_item') and inst is not None and inst.pk:
                data['tipo_item'] = inst.tipo_item
            if not data.get('modo_redondeo'):
                data['modo_redondeo'] = getattr(inst, 'modo_redondeo', '') or 'cercano'
            if 'codigo' not in data or data.get('codigo') is None:
                data['codigo'] = getattr(inst, 'codigo', '') or ''
            if 'costo_compra' not in data or data.get('costo_compra') in [None, '']:
                data['costo_compra'] = str(getattr(inst, 'costo_compra', '0.00') if getattr(inst, 'costo_compra', None) is not None else '0.00')
            if 'costo_bulto' not in data or data.get('costo_bulto') in [None, '']:
                data['costo_bulto'] = str(getattr(inst, 'costo_bulto', '0.00') if getattr(inst, 'costo_bulto', None) is not None else '0.00')
            if 'costo_bulto_anterior' not in data or data.get('costo_bulto_anterior') in [None, '']:
                data['costo_bulto_anterior'] = str(getattr(inst, 'costo_bulto_anterior', '0.00') if getattr(inst, 'costo_bulto_anterior', None) is not None else '0.00')
            if 'medida_bulto' not in data or data.get('medida_bulto') in [None, '']:
                data['medida_bulto'] = str(getattr(inst, 'medida_bulto', '1.00') if getattr(inst, 'medida_bulto', None) is not None else '1.00')
            if 'merma_kg' not in data or data.get('merma_kg') in [None, '']:
                data['merma_kg'] = str(getattr(inst, 'merma_kg', '0.00') if getattr(inst, 'merma_kg', None) is not None else '0.00')
            if 'factor_utilidad' not in data or data.get('factor_utilidad') in [None, '']:
                data['factor_utilidad'] = str(getattr(inst, 'factor_utilidad', '1.40') if getattr(inst, 'factor_utilidad', None) is not None else '1.40')
            if 'precio_venta_anterior' not in data or data.get('precio_venta_anterior') in [None, '']:
                data['precio_venta_anterior'] = str(getattr(inst, 'precio_venta_anterior', '0.00') if getattr(inst, 'precio_venta_anterior', None) is not None else '0.00')
            if 'brix_minimo' not in data or data.get('brix_minimo') in [None, '']:
                data['brix_minimo'] = str(getattr(inst, 'brix_minimo', '0.00') if getattr(inst, 'brix_minimo', None) is not None else '0.00')
            if 'vida_util_dias' not in data or data.get('vida_util_dias') in [None, '']:
                data['vida_util_dias'] = str(getattr(inst, 'vida_util_dias', 0) or 0)
            if 'stock_minimo' not in data or data.get('stock_minimo') in [None, '']:
                data['stock_minimo'] = str(getattr(inst, 'stock_minimo', '0.000') if getattr(inst, 'stock_minimo', None) is not None else '0.000')

            if len(args) > 0:
                args[0] = data
                args = tuple(args)
            else:
                kwargs['data'] = data

        super().__init__(*args, **kwargs)
        opcionales = [
            'proveedor', 'codigo', 'costo_bulto', 'costo_bulto_anterior',
            'medida_bulto', 'merma_kg', 'factor_utilidad', 'precio_venta_anterior',
            'redondeo_comercial', 'modo_redondeo', 'costo_compra', 'brix_minimo', 'origen',
            'icono_emoji', 'imagen_url', 'en_oferta', 'precio_oferta',
            'stock_minimo', 'vida_util_dias', 'unidad_medida', 'estado'
        ]
        for campo_opcional in opcionales:
            if campo_opcional in self.fields:
                self.fields[campo_opcional].required = False
        # Al editar, el stock no se toma del formulario: traería el valor de cuando se abrió y
        # borraría las ventas hechas mientras tanto. Solo cambia con ventas, entradas, mermas y
        # el conteo físico de Bodega. Al crear sí se pide el stock inicial.
        if inst is not None and inst.pk:
            self.fields.pop('stock_actual', None)
        elif 'tipo_item' in self.fields:
            # Producto nuevo: la línea se elige siempre (antes quedaban todos en «P» sin querer).
            campo = self.fields['tipo_item']
            campo.required = True
            campo.choices = [('', 'Elija la línea del producto…')] + [c for c in campo.choices if c[0]]
            campo.initial = ''
            self.initial['tipo_item'] = ''

    def clean_nombre(self):
        nombre = self.cleaned_data.get('nombre', '').strip()
        if not nombre:
            raise forms.ValidationError("El nombre del producto no puede estar vacío.")
        return nombre

    def clean_unidad_medida(self):
        unidad_medida = self.cleaned_data.get('unidad_medida', '').strip()
        if not unidad_medida:
            return 'kg'
        if re.search(r'[<>"\'&]', unidad_medida):
            raise forms.ValidationError("La unidad solo puede tener letras y números (kg, und, lb…).")
        return unidad_medida

    def clean_vida_util_dias(self):
        # El tope de 365 era solo del navegador: con 99999999999 la bodega daba error 500.
        dias = self.cleaned_data.get('vida_util_dias') or 0
        if dias < 0 or dias > MAX_VIDA_UTIL_DIAS:
            raise forms.ValidationError(f"Los días en buen estado van de 0 a {MAX_VIDA_UTIL_DIAS}.")
        return dias

    def clean_origen(self):
        origen = self.cleaned_data.get('origen', '').strip()
        if not origen:
            return 'Cosecha: Hace 1 día • Finca El Campo'
        return origen

    def clean_brix_minimo(self):
        brix = self.cleaned_data.get('brix_minimo')
        if brix is None:
            return Decimal('0.00')
        if brix < 0:
            raise forms.ValidationError("Los grados Brix no pueden ser negativos.")
        return brix

    def clean_medida_bulto(self):
        """Kilos o unidades útiles de un bulto: más de 9.999 es un error de digitación y desborda el stock."""
        medida = self.cleaned_data.get('medida_bulto')
        if medida is not None and medida > Decimal('9999'):
            raise forms.ValidationError("La medida del bulto no puede pasar de 9.999.")
        return medida

    def clean_stock_actual(self):
        stock = self.cleaned_data.get('stock_actual')
        if stock is not None and stock < 0:
            raise forms.ValidationError("El stock actual no puede ser negativo.")
        return stock

    def clean_stock_minimo(self):
        stock_min = self.cleaned_data.get('stock_minimo')
        if stock_min is None:
            return Decimal('0.000')
        if stock_min < 0:
            raise forms.ValidationError("El stock mínimo no puede ser negativo.")
        return stock_min

    def clean_costo_compra(self):
        costo = self.cleaned_data.get('costo_compra')
        if costo is None:
            return Decimal('0.00')
        if costo < 0:
            raise forms.ValidationError("El costo de compra no puede ser negativo.")
        return costo

    def clean_precio_venta_unitario(self):
        precio = self.cleaned_data.get('precio_venta_unitario')
        if precio is not None and precio < 0:
            raise forms.ValidationError("El precio de venta no puede ser negativo.")
        return precio

    # Campos del cálculo por bulto que nunca pueden ser negativos (el min del HTML
    # no protege contra peticiones manipuladas).
    CAMPOS_NO_NEGATIVOS: ClassVar[tuple[str, ...]] = (
        'costo_bulto', 'costo_bulto_anterior', 'medida_bulto', 'merma_kg',
        'factor_utilidad', 'precio_venta_anterior',
    )

    def clean(self):
        cleaned_data = super().clean()
        for campo in self.CAMPOS_NO_NEGATIVOS:
            valor = cleaned_data.get(campo)
            if valor is not None and valor < 0:
                self.add_error(campo, f"El campo '{self.fields[campo].label or campo}' no puede ser negativo.")
        costo = cleaned_data.get('costo_compra') or Decimal('0.00')
        precio = cleaned_data.get('precio_venta_unitario')
        # Precio 0 solo para lo que aún no se vende («Próximamente»): así se puede editar el nombre o
        # el mínimo de esos productos sin inventarles un precio.
        if precio is not None and precio == 0 and cleaned_data.get('estado') != 'Próximamente':
            self.add_error('precio_venta_unitario',
                           "El precio de venta debe ser mayor a cero (o deje el producto «Próximamente»).")
        en_oferta = cleaned_data.get('en_oferta')
        precio_oferta = cleaned_data.get('precio_oferta')

        # Regla 1: El precio regular debe cubrir el costo para evitar pérdida comercial
        if costo and precio and costo >= precio:
            self.add_error('precio_venta_unitario', "El precio de venta debe ser superior al costo de compra.")

        # Regla 2: Coherencia en ofertas
        if en_oferta:
            if not precio_oferta or precio_oferta <= 0:
                self.add_error('precio_oferta', "Debe especificar un precio promocional válido si la oferta está activa.")
            elif precio and precio_oferta >= precio:
                self.add_error('precio_oferta', "El precio de oferta debe ser menor al precio de venta regular.")
            elif costo and precio_oferta < costo:
                self.add_error('precio_oferta', "El precio de oferta no puede ser inferior al costo de compra (margen negativo).")
        else:
            cleaned_data['precio_oferta'] = None

        return cleaned_data


class CategoriaForm(forms.ModelForm):
    """
    Formulario para la gestión de categorías del catálogo.
    """
    class Meta:
        model = Categoria
        fields = ['nombre', 'descripcion']
        labels: ClassVar[dict[str, str]] = {
            'nombre': 'Nombre de la categoría',
            'descripcion': 'Descripción',
        }
        widgets: ClassVar[dict[str, forms.Widget]] = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def clean_nombre(self):
        from .servicios.catalogo import clave_categoria
        nombre = ' '.join(self.cleaned_data.get('nombre', '').split())
        if not nombre:
            raise forms.ValidationError("El nombre de la categoría es obligatorio.")
        clave = clave_categoria(nombre)
        otras = Categoria.objects.exclude(pk=self.instance.pk) if self.instance.pk else Categoria.objects.all()
        if any(clave_categoria(c) == clave for c in otras.values_list('nombre', flat=True)):
            raise forms.ValidationError(f"Ya existe una categoría llamada «{nombre}».")
        return nombre

    def clean_descripcion(self):
        descripcion = self.cleaned_data.get('descripcion')
        if descripcion and not descripcion.strip():
            return ""
        return descripcion.strip() if descripcion else descripcion


class ProveedorForm(forms.ModelForm):
    """
    Formulario para el registro y actualización de productores agrícolas y proveedores aliados.
    """
    class Meta:
        model = Proveedor
        fields = [
            'razon_social',
            'nit_rut',
            'contacto_nombre',
            'telefono',
            'email',
            'calificacion_estrellas',
            'estado'
        ]

    def clean_razon_social(self):
        razon = self.cleaned_data.get('razon_social', '').strip()
        if not razon:
            raise forms.ValidationError("La razón social o nombre de la finca es obligatorio.")
        return razon

    def clean_nit_rut(self):
        nit = self.cleaned_data.get('nit_rut', '').strip()
        if not nit:
            raise forms.ValidationError("El NIT o RUT de identificación es obligatorio.")
        return nit

    def clean_calificacion_estrellas(self):
        calif = self.cleaned_data.get('calificacion_estrellas')
        if calif is not None:
            if calif < 1.0 or calif > 5.0:
                raise forms.ValidationError("La calificación debe estar entre 1.0 y 5.0 estrellas.")
        return calif

    def clean_telefono(self):
        tel = (self.cleaned_data.get('telefono') or '').strip()
        if tel.lower() in ('', '0', '0.0', '0,0', 'none', 'nan', 'null'):
            return ''
        if tel.endswith('.0'):
            tel = tel[:-2]
        return tel


class FormularioAccesoPersonal(AuthenticationForm):
    """
    Inicio de sesión exclusivo del personal (administración, bodega y caja).
    La tienda no tiene cuentas de clientes: los pedidos se hacen por WhatsApp sin registrarse.
    """
    error_messages = {
        **AuthenticationForm.error_messages,
        'invalid_login': 'Usuario, correo o contraseña incorrectos. Por favor, verifica tus datos.',
        'sin_acceso': 'Esta cuenta no tiene acceso. El ingreso es solo para el personal de la tienda.',
    }

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not es_personal_operativo(user):
            raise forms.ValidationError(self.error_messages['sin_acceso'], code='sin_acceso')
