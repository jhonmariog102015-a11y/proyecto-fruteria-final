# ==============================================================================
# MODELO ENTIDAD-RELACIÓN DEL PROYECTO (principal/models.py)
# Define la estructura de base de datos relacional para "Al Paso Frutería"
# Basado en la guía de diseño de datos SENA ADSO (Ficha 3321349).
# ==============================================================================

from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING
from django.conf import settings
from django.db import models
from django.db.models.functions import Lower, Trim
from django.contrib.auth.models import User
from django.utils import timezone


def limpiar_telefono_whatsapp(raw_tel):
    """
    Sanea números telefónicos provenientes de formularios o de la Hoja DATOS del Excel
    (donde celdas vacías vienen como '0', '0.0' o None), retornando el número con prefijo
    '57' solo si tiene al menos 7 dígitos reales, o cadena vacía en caso contrario.
    """
    if raw_tel is None:
        return ""
    texto = str(raw_tel).strip()
    if texto in ("", "0", "0.0", "0,0", "None", "null"):
        return ""
    if texto.endswith(".0"):
        texto = texto[:-2]
    digitos = "".join(ch for ch in texto if ch.isdigit())
    if not digitos or set(digitos) == {"0"} or len(digitos) < 7:
        return ""
    if not digitos.startswith("57"):
        digitos = "57" + digitos
    return digitos


# ==============================================================================
# 1. ENTIDAD CATEGORIA
# Clasificación de los productos (Frutas, Cítricos, Tropicales, Hortalizas, etc.)
# ==============================================================================
class Categoria(models.Model):
    """
    Representa las categorías taxonómicas del inventario.
    Permite agrupar productos para filtrado rápido y reportes comerciales.
    """
    id_categoria = models.BigAutoField(primary_key=True)
    nombre = models.CharField(max_length=60, verbose_name="Nombre de Categoría")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")

    class Meta:
        verbose_name = "Categoría"
        verbose_name_plural = "Categorías"
        db_table = "categorias"  # Mapeo directo a la tabla SQL
        constraints = [
            # Sin categorías repetidas aunque cambien mayúsculas o espacios ("Cítricos" y "cítricos ").
            # Las tildes las revisa CategoriaForm (servicios.catalogo.clave_categoria).
            models.UniqueConstraint(Lower(Trim("nombre")), name="categoria_nombre_unico"),
        ]

    def __str__(self):
        return self.nombre


# ==============================================================================
# 2. ENTIDAD PROVEEDOR
# Fincas aliadas y distribuidores mayoristas de la región de Boyacá y el país.
# ==============================================================================
class Proveedor(models.Model):
    """
    Registra los datos fiscales y de contacto de los productores del campo.
    Incluye trazabilidad de calidad mediante calificación en estrellas.
    """
    id_proveedor = models.BigAutoField(primary_key=True)
    razon_social = models.CharField(max_length=150, verbose_name="Razón Social")
    nit_rut = models.CharField(max_length=30, unique=True, verbose_name="NIT / RUT")
    contacto_nombre = models.CharField(max_length=100, blank=True, null=True, verbose_name="Nombre de Contacto")
    telefono = models.CharField(max_length=20, blank=True, null=True, verbose_name="Teléfono")
    email = models.EmailField(max_length=100, blank=True, null=True, verbose_name="Correo Electrónico")
    calificacion_estrellas = models.DecimalField(
        max_digits=2, decimal_places=1, default=Decimal("5.0"), verbose_name="Calificación (Estrellas)"
    )
    estado = models.CharField(max_length=20, default="Activo", verbose_name="Estado")

    class Meta:
        verbose_name = "Proveedor"
        verbose_name_plural = "Proveedores"
        db_table = "proveedores"

    @property
    def telefono_whatsapp(self):
        """Retorna el teléfono limpio con prefijo 57 o cadena vacía si en el Excel venía '0.0'."""
        return limpiar_telefono_whatsapp(self.telefono)

    def __str__(self):
        return f"{self.razon_social} ({self.nit_rut})"


# ==============================================================================
# 3. ENTIDAD PRODUCTO
# Catálogo de frutas, verduras, granos e insumos comercializados u operados.
# ==============================================================================
class Producto(models.Model):
    """
    Entidad nuclear del sistema de frutería.
    Almacena especificaciones técnicas del producto agrícola y los parámetros
    operativos de las 8 hojas del libro precios_(2).xlsm:
    - Proveedor aliado, Código y Línea Operativa (Hoja 1: DATOS)
    - Costo Bulto, Medida, Merma, % Utilidad y Comparador Precio Anterior (Hoja 2 y 5)
    - Redondeo Comercial configurable o Precio Manual (Hoja 8: Hoja3)
    """
    ESTADO_CHOICES = [
        ("Disponible", "Disponible"),
        ("Agotado", "Agotado"),
        ("En Maduracion", "En Maduración"),
        # Usado por la importación del Excel y el formulario para productos aún sin precio.
        ("Próximamente", "Próximamente"),
    ]

    TIPO_ITEM_CHOICES = [
        ("P", "Perecedero / Fruver [P]"),
        ("H", "Hortalizas y Hierbas [H]"),
        ("G", "Granos y Abarrotes [G]"),
        ("E", "Empaques e Insumos [E]"),
        ("O", "Otros Campesinos [O]"),
        ("OC", "Otros Complementarios [OC]"),
        ("OFS", "Ofertas / Especiales [OFS]"),
    ]

    MODO_REDONDEO_CHOICES = [
        ("cercano", "Múltiplo $50/$100 más cercano"),
        ("arriba", "Múltiplo $50/$100 hacia arriba"),
        ("manual", "Precio Fijo Manual (Columna K Hoja3)"),
    ]

    id_producto = models.BigAutoField(primary_key=True)

    # Clave Foránea: Relación Muchos a Uno (N:1) con Categoría
    # PROTECT: borrar una categoría nunca se lleva sus productos (ni sus ventas y lotes).
    categoria = models.ForeignKey(
        Categoria,
        on_delete=models.PROTECT,
        related_name="productos",
        verbose_name="Categoría"
    )

    # NOTA TÉCNICA PARA EL EQUIPO (GAES - INTEGRACIÓN EXCEL precios_(2).xlsm):
    # Conexión directa Producto -> Proveedor (Hoja 1: DATOS) y parámetros de liquidación
    # por bulto/paca, merma en kg, factor de utilidad y redondeo comercial (Hoja3).
    proveedor = models.ForeignKey(
        Proveedor,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="productos",
        verbose_name="Proveedor Aliado (Hoja DATOS)"
    )
    codigo = models.CharField(
        max_length=20, blank=True, default="", db_index=True, verbose_name="Código de Referencia (Hoja DATOS)"
    )
    tipo_item = models.CharField(
        max_length=5, choices=TIPO_ITEM_CHOICES, default="P", verbose_name="Línea Operativa (DATOS)"
    )

    nombre = models.CharField(max_length=100, verbose_name="Nombre del Producto")
    icono_emoji = models.CharField(max_length=10, default="", blank=True, verbose_name="Icono / Identificador")
    imagen_url = models.URLField(max_length=500, blank=True, null=True, verbose_name="URL de Imagen")
    origen = models.CharField(max_length=150, default="Cosecha: Hace 1 día • Finca El Campo", verbose_name="Origen / Cosecha")
    unidad_medida = models.CharField(max_length=20, default="kg", verbose_name="Unidad de Medida")

    # Parámetros Agroindustriales y de Calidad
    brix_minimo = models.DecimalField(
        max_digits=4, decimal_places=2, default=Decimal("0.00"), verbose_name="°Brix Mínimo (Dulzor)"
    )
    stock_actual = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal("0.000"), verbose_name="Stock Actual"
    )
    stock_minimo = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal("0.000"), verbose_name="Stock Mínimo"
    )
    vida_util_dias = models.PositiveSmallIntegerField(
        default=0, verbose_name="Días en buen estado",
        help_text="Días que dura el producto desde que llega. Con 0 sus lotes no vencen.",
    )

    # Parámetros de Liquidación por Bulto/Paca, Merma y Redondeo (Hojas 1, 2, 5 y 8)
    costo_bulto = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Costo Compra Bulto / Paca"
    )
    costo_bulto_anterior = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Costo Bulto Mercado Anterior"
    )
    medida_bulto = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("1.00"), verbose_name="Medida Bulto / Unidades por Paca"
    )
    merma_kg = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00"), verbose_name="Merma por Bulto (Kg / Und)"
    )
    factor_utilidad = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("1.40"), verbose_name="Factor % Utilidad (Ej: 1.40 = +40%)"
    )
    precio_venta_anterior = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Precio Venta Anterior ($ Base Ant.)"
    )
    redondeo_comercial = models.BooleanField(
        default=True, verbose_name="Redondeo Comercial Hoja3 (Múltiplos $50/$100)"
    )
    modo_redondeo = models.CharField(
        max_length=15, choices=MODO_REDONDEO_CHOICES, default="cercano", verbose_name="Modo de Redondeo Comercial"
    )

    # Estructura Financiera, Costos y Ofertas (Control de Margen de Ganancia)
    costo_compra = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Costo de Compra"
    )
    precio_venta_unitario = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Precio de Venta Unitario"
    )
    en_oferta = models.BooleanField(
        default=False, verbose_name="¿En Oferta / Promoción?"
    )
    precio_oferta = models.DecimalField(
        max_digits=12, decimal_places=2, blank=True, null=True, verbose_name="Precio de Oferta"
    )
    estado = models.CharField(
        max_length=20, choices=ESTADO_CHOICES, default="Disponible", verbose_name="Estado"
    )

    class Meta:
        verbose_name = "Producto"
        verbose_name_plural = "Productos"
        db_table = "productos"

    def save(self, *args, **kwargs):
        if self.codigo:
            self.codigo = self.codigo.strip().upper()
        if self.tipo_item:
            self.tipo_item = self.tipo_item.strip().upper()
        super().save(*args, **kwargs)

    @staticmethod
    def redondear_hoja3(valor, modo="cercano"):
        """
        Aplica el redondeo comercial configurable inspirado en la Hoja 8 (Hoja3) de precios_(2).xlsm:
        - Para valores >= $1.000 COP opera en múltiplos de $100.
        - Para valores < $1.000 COP opera en múltiplos de $50.
        - Soporta modo='cercano' (ROUND_HALF_UP) y modo='arriba' (ROUND_CEILING, ej. 2112.5 -> 2200).
        """
        val = Decimal(str(valor or 0))
        if val <= 0:
            return Decimal('0.00')
        paso = Decimal('100') if val >= Decimal('1000') else Decimal('50')
        regla = ROUND_CEILING if modo == "arriba" else ROUND_HALF_UP
        redondeado = (val / paso).quantize(Decimal('1'), rounding=regla) * paso
        return redondeado.quantize(Decimal('0.01'))

    # --------------------------------------------------------------------------
    # PROPIEDADES FINANCIERAS, DE COMPATIBILIDAD Y DEL MOTOR DE MERMA EXCEL
    # --------------------------------------------------------------------------
    @property
    def codigo_mostrar(self):
        """Retorna el código de la Hoja DATOS (ej. A16, GA01, E003) o genera uno automático."""
        if self.codigo and self.codigo.strip():
            return self.codigo.strip().upper()
        prefijo = (self.tipo_item or "P").strip().upper()
        return f"{prefijo}{int(self.id_producto or 0):02d}"

    @property
    def etiqueta_tipo_item(self):
        """Retorna la etiqueta corta según la clasificación real de la Hoja DATOS."""
        mapa = {
            "P": "Perecedero [P]",
            "H": "Hortalizas [H]",
            "G": "Granos [G]",
            "E": "Empaques [E]",
            "O": "Otros [O]",
            "OC": "Complementarios [OC]",
            "OFS": "Especiales [OFS]",
        }
        return mapa.get((self.tipo_item or "P").upper(), "Perecedero [P]")

    @property
    def unidades_utiles_bulto(self):
        """
        Calcula las unidades o kilos útiles vendibles por bulto/paca descontando la merma:
        Fórmula Excel Hoja 2 (AG5 - AH5): Medida Bulto - Merma Kg.
        En Granos [G] y Empaques [E], la merma es 0 y divide entre las unidades de la paca.
        """
        medida = Decimal(str(self.medida_bulto or 1))
        merma = Decimal('0.00') if self.tipo_item in ('G', 'E') else Decimal(str(self.merma_kg or 0))
        utiles = medida - merma
        return utiles if utiles > Decimal('0.01') else Decimal('1.00')

    @property
    def costo_unitario_real_bulto(self):
        """Calcula el costo real por unidad/kg descontando la merma del bulto."""
        bulto = Decimal(str(self.costo_bulto or 0))
        if bulto > 0:
            return round(bulto / self.unidades_utiles_bulto, 2)
        return Decimal(str(self.costo_compra or 0))

    @property
    def precio_venta_calculado_exacto(self):
        """
        Fórmula exacta de la Hoja 2 (Col AL: $ VENTA KL) y Hoja 5 (PEDIDO GRANOS):
        $ Venta = [ Costo Bulto / (Medida - Merma) ] * Factor Utilidad
        """
        factor = Decimal(str(self.factor_utilidad or '1.40'))
        if factor <= 0:
            factor = Decimal('1.40')
        costo_base = self.costo_unitario_real_bulto
        return round(costo_base * factor, 2)

    @property
    def precio_venta_sugerido_hoja3(self):
        """
        Retorna el precio sugerido aplicando el modo de redondeo configurado:
        - Si modo_redondeo == 'manual' y tiene precio_venta_unitario > 0, respeta el valor manual (Col K Hoja3).
        - Si redondeo_comercial está activo, aplica redondear_hoja3 según modo ('cercano' o 'arriba').
        """
        if getattr(self, 'modo_redondeo', 'cercano') == 'manual' and self.precio_venta_unitario and self.precio_venta_unitario > 0:
            return Decimal(str(self.precio_venta_unitario)).quantize(Decimal('0.01'))
        exacto = self.precio_venta_calculado_exacto
        if self.redondeo_comercial:
            modo = getattr(self, 'modo_redondeo', 'cercano') or 'cercano'
            if modo not in ('cercano', 'arriba'):
                modo = 'cercano'
            return self.redondear_hoja3(exacto, modo=modo)
        return exacto

    @property
    def porcentaje_utilidad_objetivo(self):
        """Convierte el factor multiplicador (ej. 1.40) en porcentaje (+40%)."""
        factor = Decimal(str(self.factor_utilidad or '1.40'))
        return round((factor - Decimal('1.00')) * 100, 0)

    @property
    def cambio_costo_compra(self):
        """Detecta si el costo del bulto/paca cambió respecto al mercado anterior (Cols AD / M)."""
        ant = Decimal(str(self.costo_bulto_anterior or 0))
        act = Decimal(str(self.costo_bulto or 0))
        return bool(ant > 0 and act > 0 and act != ant)

    @property
    def diferencia_costo_bulto(self):
        """Diferencia en pesos entre el costo del bulto actual y el anterior."""
        ant = Decimal(str(self.costo_bulto_anterior or 0))
        act = Decimal(str(self.costo_bulto or 0))
        if ant > 0 and act > 0:
            return act - ant
        return Decimal('0.00')

    @property
    def cambio_precio_venta(self):
        """
        Fórmula Excel Hoja 2 (Col AF: CAMBIO $ VENTA? = IF(AL5<>AJ5, "SI", "NO"))
        y Hoja 5 (Col U: CAMBIO $ VENTA?).
        """
        ant = Decimal(str(self.precio_venta_anterior or 0))
        act = Decimal(str(self.precio_venta_unitario or 0))
        return bool(ant > 0 and act > 0 and act != ant)

    @property
    def diferencia_precio_venta(self):
        """Diferencia en pesos entre el precio de venta vigente y el precio del mercado anterior."""
        ant = Decimal(str(self.precio_venta_anterior or 0))
        act = Decimal(str(self.precio_venta_unitario or 0))
        if ant > 0 and act > 0:
            return act - ant
        return Decimal('0.00')

    @classmethod
    def visibles_en_tienda(cls):
        """
        Queryset único de la vitrina pública. Oculta:
        - Insumos internos [E] (Bolsas, Vinipel, Bandejas).
        - Productos sin precio de venta (> 0) para que nunca se exhiba '$0' tras importar la hoja DATOS.
        - Filas comodín de la hoja DATOS con prefijo 'ZZ' (ej. 'ZZ Varios 1') y estado 'Próximamente'.
        """
        return (
            cls.objects.exclude(tipo_item="E")
            .filter(precio_venta_unitario__gt=0)
            .exclude(nombre__istartswith="ZZ ")
            .exclude(estado="Próximamente")
        )

    @property
    def visible_en_tienda(self):
        """
        Oculta los insumos internos de operación (Categoría E: Bolsas, Vinipel, Bandejas),
        productos sin precio, filas comodín 'ZZ ...' y 'Próximamente' en la vitrina pública
        (catalogo_frutas.html), manteniéndolos en #inventario y #proveedores.
        """
        if self.tipo_item == "E" or self.estado == "Próximamente":
            return False
        if (self.nombre or "").strip().upper().startswith("ZZ "):
            return False
        return bool(self.precio_venta_unitario and self.precio_venta_unitario > 0)

    @property
    def oferta_vigente(self):
        """
        True solo si la oferta está activa y de verdad rebaja el precio (0 < oferta < precio).
        Evita mostrar como 'oferta' un precio promocional que quedó por encima del precio
        regular (p. ej. cuando la importación del Excel actualiza el precio de venta).
        """
        return bool(
            self.en_oferta
            and self.precio_oferta
            and self.precio_oferta > 0
            and self.precio_oferta < (self.precio_venta_unitario or 0)
        )

    @property
    def precio_efectivo(self):
        """Retorna el precio de oferta si la oferta está vigente, o el precio regular."""
        if self.oferta_vigente:
            return self.precio_oferta
        return self.precio_venta_unitario

    @property
    def margen_ganancia(self):
        """Calcula el margen de ganancia en pesos: (Precio Efectivo - Costo de Compra)"""
        precio_actual = self.precio_efectivo
        return precio_actual - self.costo_compra

    @property
    def porcentaje_margen(self):
        """Calcula el porcentaje de rentabilidad bruta sobre el costo de adquisición"""
        if self.costo_compra and self.costo_compra > 0:
            margen = self.margen_ganancia
            return round((margen / self.costo_compra) * 100, 1)
        return 0.0

    @property
    def porcentaje_descuento(self):
        """Calcula el porcentaje de descuento promocional si está en oferta"""
        if self.oferta_vigente:
            ahorro = self.precio_venta_unitario - self.precio_oferta
            return round((ahorro / self.precio_venta_unitario) * 100)
        return 0

    @property
    def precio(self):
        """Retorna el precio efectivo para compatibilidad con plantillas del frontend"""
        return self.precio_efectivo

    @property
    def fecha_vencimiento_sugerida(self):
        """Fecha en que vencería un lote que llega hoy (None si el producto no vence)."""
        if not self.vida_util_dias:
            return None
        return timezone.localdate() + timedelta(days=min(int(self.vida_util_dias), 3650))

    @property
    def proximamente(self):
        """Producto que todavía no se vende: marcado «Próximamente» o sin precio de venta."""
        return self.estado == "Próximamente" or not (self.precio_venta_unitario and self.precio_venta_unitario > 0)

    @property
    def agotado(self):
        """Agotado de verdad: se vende (no es «Próximamente» ni está sin precio) y no queda stock."""
        return not self.proximamente and (self.stock_actual <= 0 or self.estado == "Agotado")

    @property
    def en_bajo_stock(self):
        """
        Stock mínimo configurado (> 0) y el stock está en o por debajo. Un agotado ya cuenta en
        «Agotados» y un «Próximamente» no se vende: ninguno de los dos cuenta como stock bajo.
        """
        return bool(self.stock_minimo > 0 and self.stock_actual <= self.stock_minimo
                    and not self.agotado and not self.proximamente)

    @property
    def imagen_resuelta(self):
        """
        Resuelve la ruta de imagen priorizando archivos locales en 'static/img/':
        - Si imagen_url coincide con fotos base descargadas en local, retorna la copia local
          para que siga funcionando aunque caiga Unsplash o internet externo.
        - Si el administrador configuró una URL externa personalizada, la conserva.
        - Si está vacía, asigna la imagen local de respaldo.
        """
        base_static = getattr(settings, "STATIC_URL", "/static/").rstrip("/")
        mapa_local = {
            "photo-1619566636858-adf3ef46400b": "img/categorias/citricos.jpg",
            "photo-1550258987-190a2d41a8ba": "img/categorias/tropicales.jpg",
            "photo-1586201375761-83865001e31c": "img/productos/frijol.jpg",
            "photo-1610832958506-aa56368176cf": "img/categorias/ver_todo.jpg",
            "photo-1488459716781-31db52582fe9": "img/secciones/finca_boyaca.jpg",
            "photo-1464965911861-746a04b4bca6": "img/productos/agraz.jpg",
            "photo-1498557850523-fd3d118b962e": "img/productos/arandano.jpg",
            "photo-1607623814075-e51df1bdc82f": "img/productos/mortadela.jpg",
            "photo-1611080626919-7cf5a9dbab5b": "img/productos/naranja.jpg",
            "photo-1590502593747-42a996133562": "img/productos/limon.jpg",
            "photo-1585059895524-72359e06133a": "img/productos/kiwi.jpg",
            "photo-1587049352846-4a222e784d38": "img/productos/sandia.jpg",
            "photo-1528825871115-3581a5387919": "img/productos/banano.jpg",
            "photo-1560806887-1e4cd0b6cbd6": "img/productos/manzana.jpg",
            "photo-1603833665858-e61d17a86224": "img/productos/platano.jpg",
            "photo-1618897996318-5a901fa6ca71": "img/productos/lulo.jpg",
            "photo-1595152772835-219674b2a8a6": "img/productos/durazno.jpg",
        }
        raw_url = (self.imagen_url or "").strip()
        if raw_url:
            for unsplash_id, rel_path in mapa_local.items():
                if unsplash_id in raw_url:
                    return f"{base_static}/{rel_path}"
            return raw_url
        return f"{base_static}/img/productos/default_fruta.jpg"

    def __str__(self):
        oferta_tag = f" [OFERTA: ${self.precio_oferta:,.0f}]".replace(',', '.') if self.en_oferta and self.precio_oferta else ""
        nombre_display = f"{self.icono_emoji} {self.nombre}".strip() if self.icono_emoji else self.nombre
        return (f"{nombre_display} - Venta: ${self.precio_venta_unitario:,.0f}".replace(',', '.')
                + oferta_tag + f" (Costo: ${self.costo_compra:,.0f})".replace(',', '.'))


# ==============================================================================
# 3B. ENTIDAD PEDIDO A PROVEEDOR Y LIQUIDACIÓN DE MERCADO
# Integra las Hojas 2, 3, 4, 6 y 7 del libro precios_(2).xlsm:
# - PEDIDO - PAGOS - PRECIOS + Macro Sub FILTRAR()
# - Orden pedido (Envío WhatsApp / Impresión sin filas en 0)
# - Formato Pedidos (Chequeo Pedido vs Recibido: Ped | Recb -> Suma al Stock)
# - Hoja4 y RESUMEN PAGOS (Tabla dinámica y comparativo entre fechas de mercado)
# ==============================================================================
class PedidoProveedor(models.Model):
    ESTADO_PAGO_CHOICES = [
        ("Pendiente", "Pendiente"),
        ("Abonado", "Abonado"),
        ("Pagado", "Pagado"),
    ]

    id_pedido = models.BigAutoField(primary_key=True)
    fecha_mercado = models.DateField(default=timezone.now, db_index=True, verbose_name="Fecha de Mercado")
    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT,
        related_name="pedidos_mercado",
        verbose_name="Producto / Insumo"
    )
    proveedor = models.ForeignKey(
        Proveedor,
        on_delete=models.PROTECT,
        related_name="pedidos_mercado",
        verbose_name="Proveedor Aliado"
    )

    # Cantidades pedidas por Sede (Columnas H..M de PEDIDO - PAGOS - PRECIOS y Col L Santa Rosa en PEDIDO GRANOS)
    cant_tibasosa = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="Tibasosa")
    cant_nobsa = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="Nobsa")
    cant_fira = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="Fira")
    cant_aquitania = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="Aquitania")
    cant_la14 = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="La 14")
    cant_la18 = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="La 18")
    cant_santa_rosa = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="Santa Rosa")

    # Chequeo de Recepción en Bodega (Hoja 4: Formato Pedidos -> Ped vs Recb)
    cantidad_recibida = models.DecimalField(
        max_digits=8, decimal_places=1, default=Decimal("0.0"), verbose_name="Bultos/Pacas Recibidos (Recb)"
    )
    recibido_confirmado = models.BooleanField(
        default=False, verbose_name="¿Mercancía Recibida y Sumada al Stock?"
    )

    # Liquidación de Pagos y Comparativo (Columnas P, S..Y, Hoja4 y RESUMEN PAGOS)
    costo_bulto = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Precio Compra Bulto / Paca"
    )
    pago_mercado_anterior = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Pago Mercado Anterior (Hoja4)"
    )
    monto_abonado = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Monto Abonado"
    )
    estado_pago = models.CharField(
        max_length=20, choices=ESTADO_PAGO_CHOICES, default="Pendiente", db_index=True, verbose_name="Estado de Pago"
    )

    class Meta:
        verbose_name = "Pedido a Proveedor (Mercado)"
        verbose_name_plural = "Pedidos a Proveedores (Mercado)"
        db_table = "pedidos_proveedores"
        ordering = ["proveedor__razon_social", "producto__nombre"]
        indexes = [
            models.Index(fields=["fecha_mercado", "estado_pago"]),
        ]

    @property
    def cantidad_pedida(self):
        """Suma total de bultos/pacas pedidos entre todas las sedes (Columna Ped)."""
        return (
            Decimal(str(self.cant_tibasosa or 0))
            + Decimal(str(self.cant_nobsa or 0))
            + Decimal(str(self.cant_fira or 0))
            + Decimal(str(self.cant_aquitania or 0))
            + Decimal(str(self.cant_la14 or 0))
            + Decimal(str(self.cant_la18 or 0))
            + Decimal(str(self.cant_santa_rosa or 0))
        )

    @property
    def requerido(self):
        """Fórmula Excel Hoja 2 (Col Q): =IF(SUM(H5:M5)=0, "NO", "SI")."""
        return "SI" if self.cantidad_pedida > 0 else "NO"

    @property
    def bultos_efectivos_liquidacion(self):
        """Si ya se registró recepción (Recb > 0 o confirmado), cobra sobre lo recibido; si no, sobre lo pedido."""
        recb = Decimal(str(self.cantidad_recibida or 0))
        if self.recibido_confirmado or recb > 0:
            return recb
        return self.cantidad_pedida

    @property
    def total_liquidacion(self):
        """Fórmula Excel Hoja 2 (Col Y: TOTAL = Bultos * Precio Compra Bulto)."""
        return round(self.bultos_efectivos_liquidacion * Decimal(str(self.costo_bulto or 0)), 2)

    @property
    def saldo_pendiente(self):
        """Retorna el saldo por pagar al proveedor descontando abonos realizados."""
        if self.estado_pago == "Pagado":
            return Decimal("0.00")
        abono = Decimal(str(self.monto_abonado or 0))
        return max(Decimal("0.00"), round(self.total_liquidacion - abono, 2))

    @property
    def unidades_utiles_recibidas(self):
        """Kilos o unidades netas que ingresan al Stock de #inventario: Recb * (Medida - Merma)."""
        bultos = self.bultos_efectivos_liquidacion
        return round(bultos * self.producto.unidades_utiles_bulto, 2)

    @property
    def faltante_bultos(self):
        """Bultos faltantes en el chequeo Ped vs Recb."""
        diff = self.cantidad_pedida - Decimal(str(self.cantidad_recibida or 0))
        return diff if diff > 0 else Decimal('0.0')

    def __str__(self):
        return f"Pedido {self.producto.codigo_mostrar} ({self.producto.nombre}) - {self.proveedor.razon_social}: Ped {self.cantidad_pedida} / Recb {self.cantidad_recibida}"


class HistorialMercadoProveedor(models.Model):
    """
    Conserva el historial permanente de cada corte de mercado (Hoja4 / PEDIDO histórico)
    cuando se ejecuta la Macro de Nuevo Mercado, evitando perder fechas anteriores.
    """
    id_historial = models.BigAutoField(primary_key=True)
    pedido_origen = models.ForeignKey(
        PedidoProveedor,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="historial_mercados",
        verbose_name="Pedido Origen"
    )
    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT,
        related_name="historial_mercados",
        verbose_name="Producto"
    )
    proveedor = models.ForeignKey(
        Proveedor,
        on_delete=models.PROTECT,
        related_name="historial_mercados",
        verbose_name="Proveedor"
    )
    fecha_mercado = models.DateField(default=timezone.now, db_index=True, verbose_name="Fecha de Mercado Cerrado")
    fecha_cierre = models.DateTimeField(auto_now_add=True, verbose_name="Fecha y Hora de Cierre")
    cant_tibasosa = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"))
    cant_nobsa = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"))
    cant_fira = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"))
    cant_aquitania = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"))
    cant_la14 = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"))
    cant_la18 = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"))
    cant_santa_rosa = models.DecimalField(max_digits=8, decimal_places=1, default=Decimal("0.0"))
    bultos_pedidos = models.DecimalField(max_digits=10, decimal_places=1, default=Decimal("0.0"))
    bultos_recibidos = models.DecimalField(max_digits=10, decimal_places=1, default=Decimal("0.0"))
    costo_bulto = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_liquidacion = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    monto_abonado = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    estado_pago = models.CharField(max_length=20, default="Pendiente")

    class Meta:
        verbose_name = "Historial de Mercado (Proveedor)"
        verbose_name_plural = "Historiales de Mercado (Proveedores)"
        db_table = "historial_mercados_proveedores"
        ordering = ["-fecha_mercado", "-id_historial"]

    def __str__(self):
        return (f"Mercado {self.fecha_mercado} - {self.proveedor.razon_social} ({self.producto.nombre}): "
                f"${self.total_liquidacion:,.0f}".replace(',', '.'))


# ==============================================================================
# 4. ENTIDAD CLIENTE
# Gestión de compradores con diferenciación minorista / mayorista.
# ==============================================================================
class Cliente(models.Model):
    """
    Modela los perfiles de compradores de la frutería.
    Permite asignar cupos de crédito comercial y acumulación de puntos de fidelización.
    """
    TIPO_CHOICES = [
        ("DETAL", "Al Detal"),
        ("MAYORISTA", "Mayorista"),
    ]

    id_cliente = models.BigAutoField(primary_key=True)
    tipo_cliente = models.CharField(max_length=10, choices=TIPO_CHOICES, default="DETAL", verbose_name="Tipo de Cliente")
    cupo_credito = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Cupo de Crédito")
    puntos_fidelidad = models.IntegerField(default=0, verbose_name="Puntos de Fidelidad")

    class Meta:
        verbose_name = "Cliente"
        verbose_name_plural = "Clientes"
        db_table = "clientes"

    def __str__(self):
        return f"Cliente #{self.id_cliente} ({self.tipo_cliente})"


class RegistroLogin(models.Model):
    ESTADOS_LOGIN = [
        ('exitoso', 'Exitoso'),
        ('fallido', 'Credenciales Incorrectas'),
        ('inactivo', 'Usuario Inactivo / Pendiente'),
    ]

    usuario = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='historial_logins')
    identificador = models.CharField(max_length=150, verbose_name="Usuario / Email ingresado")
    telefono = models.CharField(max_length=20, blank=True, null=True, verbose_name="Teléfono")
    rol = models.CharField(max_length=30, blank=True, null=True, verbose_name="Rol en el sistema")
    estado = models.CharField(max_length=20, choices=ESTADOS_LOGIN, verbose_name="Estado del Acceso")
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name="Fecha y Hora de Acceso")
    ip_origen = models.GenericIPAddressField(null=True, blank=True, verbose_name="Dirección IP")

    class Meta:
        verbose_name = "Registro de Login"
        verbose_name_plural = "Registros de Login"
        ordering = ['-fecha_creacion']
        db_table = "registros_login"

    def __str__(self):
        return f"{self.identificador} - {self.get_estado_display()} ({self.fecha_creacion.strftime('%d/%m/%Y %H:%M')})"


class PerfilUsuario(models.Model):
    # NOTA TÉCNICA (INTEGRACIÓN EQUIPO):
    # Se integra el rol 'bodeguero' creado por Gutiérrez en conjunto con 'admin', 'cajero' y 'cliente'
    # para garantizar compatibilidad total con la administración, logística y catálogo de clientes.
    ROLES = [
        ('admin', 'Super Admin'),
        ('bodeguero', 'Bodeguero'),
        ('cajero', 'Cajero'),
        ('cliente', 'Cliente'),
    ]
    ESTADOS = [
        ('activo', 'Activo'),
        ('inactivo', 'Inactivo'),
    ]

    usuario = models.OneToOneField(User, on_delete=models.CASCADE, related_name='perfil', verbose_name="Usuario")
    telefono = models.CharField(max_length=20, blank=True, null=True, verbose_name="Teléfono")
    rol = models.CharField(max_length=30, choices=ROLES, default='cliente', verbose_name="Rol en el sistema")
    estado = models.CharField(max_length=20, choices=ESTADOS, default='activo', verbose_name="Estado de la cuenta")
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Creación")

    class Meta:
        verbose_name = "Perfil de Usuario"
        verbose_name_plural = "Perfiles de Usuario"
        ordering = ['-fecha_creacion']
        db_table = "perfiles_usuario"

    @property
    def nombre_rol(self):
        """Retorna la etiqueta legible del rol (Super Admin, Administrador, Bodeguero, Cajero, Cliente)"""
        if self.usuario.is_superuser:
            return 'Super Admin'
        elif self.rol == 'admin':
            return 'Administrador'
        elif self.rol == 'bodeguero':
            return 'Bodeguero'
        elif self.rol == 'cajero':
            return 'Cajero'
        elif self.rol == 'cliente':
            return 'Cliente'
        return self.get_rol_display()

    def __str__(self):
        return f"{self.usuario.username} ({self.nombre_rol}) - {self.get_estado_display()}"


# ==============================================================================
# 5. ENTIDAD VENTA Y DETALLE DE VENTA POR PRODUCTO
# Gestión de transacciones comerciales, cálculo exacto de costo/ganancia y stock
# ==============================================================================
class Venta(models.Model):
    id_venta = models.AutoField(primary_key=True)
    id_cliente = models.IntegerField(null=True, blank=True, verbose_name="ID Cliente")
    id_usuario_cajero = models.ForeignKey(
        User,
        # PROTECT: borrar un usuario no debe borrar su historial de ventas (se desactiva en su lugar).
        on_delete=models.PROTECT,
        db_column='id_usuario_cajero',
        related_name='ventas',
        verbose_name="Cajero / Vendedor"
    )
    origen_venta = models.CharField(max_length=40, default="Tienda Física", verbose_name="Origen de Venta")
    fecha_venta = models.DateTimeField(default=timezone.now, db_index=True, verbose_name="Fecha y Hora")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Subtotal")
    descuento = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), blank=True, null=True, verbose_name="Descuento")
    total_neto = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Total Neto")
    medio_pago = models.CharField(max_length=30, default="Efectivo", verbose_name="Medio de Pago")
    estado_venta = models.CharField(max_length=30, default="Completada", blank=True, null=True, verbose_name="Estado")
    stock_descontado = models.BooleanField(default=False, verbose_name="¿Stock Descontado?")
    # Referencia que genera la caja (caja.js) para cada cobro: si la misma venta llega dos
    # veces (reintento sin conexión, doble clic), el servidor la reconoce y no la repite.
    ref_caja = models.CharField(
        max_length=40, null=True, blank=True, unique=True, editable=False,
        verbose_name="Referencia de la caja",
    )
    # Dinero que entregó el cliente en efectivo (para imprimir «Recibido» y «Cambio» en el ticket).
    efectivo_recibido = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, verbose_name="Efectivo recibido",
    )

    # Resumen de las líneas (DetalleVenta), guardado en la venta para que el panel sume
    # ingresos, costos y ganancias con una sola consulta en lugar de recorrer cada línea.
    # Se mantienen solos con las señales de DetalleVenta (ver recalcular_resumen_lineas).
    costo_lineas = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00"), editable=False,
        verbose_name="Costo real de los productos",
    )
    subtotal_lineas = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00"), editable=False,
        verbose_name="Suma de las líneas",
    )
    num_lineas = models.PositiveIntegerField(default=0, editable=False, verbose_name="Nº de productos")

    class Meta:
        verbose_name = "Venta"
        verbose_name_plural = "Ventas"
        db_table = "ventas"
        ordering = ['-fecha_venta']
        indexes = [
            models.Index(fields=["estado_venta", "fecha_venta"], name="ventas_estado_fecha_idx"),
        ]

    CAMPOS_RESUMEN_LINEAS = ('costo_lineas', 'subtotal_lineas', 'num_lineas')

    def save(self, *args, **kwargs):
        # Al editar una venta ya guardada no se tocan los campos de resumen: los mantienen las
        # señales de DetalleVenta, y una instancia cargada antes de cambiar las líneas los
        # pisaría con valores viejos.
        if not self._state.adding and kwargs.get('update_fields') is None and not kwargs.get('force_insert'):
            kwargs['update_fields'] = [
                f.name for f in self._meta.concrete_fields
                if not f.primary_key and f.name not in self.CAMPOS_RESUMEN_LINEAS
            ]
        super().save(*args, **kwargs)

    def recalcular_resumen_lineas(self, guardar=True):
        """Recalcula costo_lineas, subtotal_lineas y num_lineas desde sus DetalleVenta."""
        detalles = list(self.detalles.all())
        self.costo_lineas = sum((d.costo_total for d in detalles), Decimal("0.00"))
        self.subtotal_lineas = sum((Decimal(str(d.subtotal or 0)) for d in detalles), Decimal("0.00"))
        self.num_lineas = len(detalles)
        if guardar:
            Venta.objects.filter(pk=self.pk).update(
                costo_lineas=self.costo_lineas,
                subtotal_lineas=self.subtotal_lineas,
                num_lineas=self.num_lineas,
            )

    @property
    def cliente(self):
        """Retorna la instancia de Cliente asociada a id_cliente si existe."""
        if not self.id_cliente:
            return None
        return Cliente.objects.filter(pk=self.id_cliente).first()

    def __str__(self):
        return f"Venta #{self.id_venta} - Total: ${self.total_neto}"


class DetalleVenta(models.Model):
    """
    Línea de detalle por producto vendido en una Venta.
    Permite calcular la ganancia y el costo real de cada transacción y descontar stock.
    """
    id_detalle = models.BigAutoField(primary_key=True)
    venta = models.ForeignKey(
        Venta,
        on_delete=models.CASCADE,
        related_name="detalles",
        verbose_name="Venta"
    )
    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="detalles_venta",
        verbose_name="Producto"
    )
    nombre_producto = models.CharField(max_length=120, default="", verbose_name="Nombre Producto")
    cantidad = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal("1.000"), verbose_name="Cantidad")
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Precio Unitario")
    costo_unitario = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Costo Unitario Real")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Subtotal Línea")
    # De qué lotes salió lo vendido: [{"lote": 12, "cantidad": "1.500"}, ...]. Al anular la venta,
    # lo vendido regresa a esos mismos lotes. Lo escribe servicios/inventario.py.
    lotes_salida = models.JSONField(default=list, blank=True, verbose_name="Lotes de donde salió")

    class Meta:
        verbose_name = "Detalle de Venta"
        verbose_name_plural = "Detalles de Venta"
        db_table = "detalles_venta"

    @property
    def costo_total(self):
        return round(Decimal(str(self.cantidad or 0)) * Decimal(str(self.costo_unitario or 0)), 2)

    @property
    def ganancia_neta(self):
        return round(Decimal(str(self.subtotal or 0)) - self.costo_total, 2)

    def save(self, *args, **kwargs):
        if self.producto and not self.nombre_producto:
            self.nombre_producto = self.producto.nombre
        if not self.subtotal or self.subtotal <= 0:
            self.subtotal = round(Decimal(str(self.cantidad or 0)) * Decimal(str(self.precio_unitario or 0)), 2)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Detalle Venta #{self.venta_id}: {self.nombre_producto} x {self.cantidad}"


# ==============================================================================
# 6. BODEGA: LOTES Y MERMAS
# Cada entrada de mercancía crea un lote con su fecha de vencimiento; las salidas
# (venta, merma, conteo a la baja) se toman del lote que vence primero. Se escriben
# solo desde servicios/inventario.py.
# ==============================================================================
class LoteProducto(models.Model):
    id_lote = models.BigAutoField(primary_key=True)
    producto = models.ForeignKey(
        Producto, on_delete=models.PROTECT, related_name="lotes", verbose_name="Producto"
    )
    proveedor = models.ForeignKey(
        Proveedor, on_delete=models.SET_NULL, null=True, blank=True, related_name="lotes", verbose_name="Proveedor"
    )
    pedido = models.ForeignKey(
        "PedidoProveedor", on_delete=models.SET_NULL, null=True, blank=True, related_name="lotes",
        verbose_name="Pedido de origen",
    )
    fecha_ingreso = models.DateTimeField(default=timezone.now, verbose_name="Fecha de ingreso")
    fecha_vencimiento = models.DateField(null=True, blank=True, verbose_name="Vence")
    cantidad_inicial = models.DecimalField(max_digits=12, decimal_places=3, verbose_name="Cantidad que ingresó")
    cantidad_disponible = models.DecimalField(max_digits=12, decimal_places=3, verbose_name="Cantidad disponible")
    costo_unitario = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Costo unitario"
    )
    nota = models.CharField(max_length=200, blank=True, default="", verbose_name="Nota")

    class Meta:
        verbose_name = "Lote de producto"
        verbose_name_plural = "Lotes de productos"
        db_table = "lotes_productos"
        ordering = ["fecha_vencimiento", "fecha_ingreso", "id_lote"]
        indexes = [
            models.Index(fields=["producto", "cantidad_disponible"], name="lotes_prod_disp_idx"),
            models.Index(fields=["fecha_vencimiento"], name="lotes_vence_idx"),
        ]

    @property
    def codigo(self):
        return f"L-{self.id_lote}"

    def __str__(self):
        vence = self.fecha_vencimiento.strftime("%d/%m/%Y") if self.fecha_vencimiento else "sin fecha"
        return f"{self.codigo} {self.producto.nombre}: {self.cantidad_disponible} (vence {vence})"


class Merma(models.Model):
    """Mercancía que se pierde (se venció, se dañó, se pasó de madura…). Resta stock del lote."""
    MOTIVO_CHOICES = [
        ("vencido", "Se venció"),
        ("danado", "Golpeado o dañado"),
        ("maduro", "Se pasó de maduro"),
        ("perdida", "Pérdida o robo"),
        ("consumo", "Consumo interno o muestra"),
        ("conteo", "Faltante en el conteo físico"),
        ("otro", "Otro motivo"),
    ]

    id_merma = models.BigAutoField(primary_key=True)
    producto = models.ForeignKey(
        Producto, on_delete=models.PROTECT, related_name="mermas", verbose_name="Producto"
    )
    lote = models.ForeignKey(
        LoteProducto, on_delete=models.SET_NULL, null=True, blank=True, related_name="mermas",
        verbose_name="Lote",
    )
    fecha = models.DateTimeField(default=timezone.now, verbose_name="Fecha")
    motivo = models.CharField(max_length=12, choices=MOTIVO_CHOICES, verbose_name="Motivo")
    cantidad = models.DecimalField(max_digits=12, decimal_places=3, verbose_name="Cantidad perdida")
    costo_unitario = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), verbose_name="Costo unitario"
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="mermas_registradas", verbose_name="Registrada por",
    )
    nota = models.CharField(max_length=200, blank=True, default="", verbose_name="Nota")

    class Meta:
        verbose_name = "Merma"
        verbose_name_plural = "Mermas"
        db_table = "mermas"
        ordering = ["-fecha", "-id_merma"]
        indexes = [
            models.Index(fields=["fecha"], name="mermas_fecha_idx"),
            models.Index(fields=["producto", "fecha"], name="mermas_prod_fecha_idx"),
        ]

    @property
    def valor(self):
        """Lo que se perdió, a costo."""
        return round(self.cantidad * self.costo_unitario, 2)

    def __str__(self):
        return f"Merma {self.producto.nombre}: {self.cantidad} ({self.get_motivo_display()})"


# ==============================================================================
# SEÑALES DE INTEGRIDAD Y AUDITORÍA AUTOMÁTICA
# NOTA PARA EL EQUIPO:
# Se implementan señales automáticas de Django para:
# 1. Garantizar que ningún usuario quede sin PerfilUsuario (post_save).
# 2. Poblar RegistroLogin automáticamente ante inicios de sesión exitosos o fallidos para auditoría.
# ==============================================================================
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth.signals import user_logged_in, user_login_failed


@receiver(post_save, sender=User)
def garantizar_perfil_usuario(sender, instance, created, **kwargs):
    """
    Garantiza que todo usuario en el sistema disponga de un PerfilUsuario vinculado.
    Asigna rol 'admin' a superusuarios, 'cajero' a staff y 'cliente' a usuarios estándar.
    """
    if kwargs.get('raw', False):
        return

    if created:
        rol_default = 'admin' if instance.is_superuser else ('cajero' if instance.is_staff else 'cliente')
        PerfilUsuario.objects.get_or_create(
            usuario=instance,
            defaults={
                'rol': rol_default,
                'estado': 'activo',
            }
        )


from django.db.models.signals import post_delete


@receiver(post_save, sender='principal.DetalleVenta')
@receiver(post_delete, sender='principal.DetalleVenta')
def actualizar_resumen_venta(sender, instance, **kwargs):
    """Mantiene al día el resumen de líneas de la venta cuando se crea, edita o borra una línea."""
    if kwargs.get('raw', False):
        return  # Restauraciones de copias: se recalcula todo al final (recalcular_resumen_ventas).
    venta = Venta.objects.filter(pk=instance.venta_id).first()
    if venta:
        venta.recalcular_resumen_lineas()


def recalcular_resumen_ventas(ventas=None, lote=500):
    """Recalcula el resumen de líneas de muchas ventas (migración, restauración, datos de prueba)."""
    ventas = (ventas if ventas is not None else Venta.objects.all()).order_by('pk').prefetch_related('detalles')
    pendientes = []
    for venta in ventas.iterator(chunk_size=lote):
        venta.recalcular_resumen_lineas(guardar=False)
        pendientes.append(venta)
        if len(pendientes) >= lote:
            Venta.objects.bulk_update(pendientes, ['costo_lineas', 'subtotal_lineas', 'num_lineas'])
            pendientes = []
    if pendientes:
        Venta.objects.bulk_update(pendientes, ['costo_lineas', 'subtotal_lineas', 'num_lineas'])


@receiver(user_logged_in)
def registrar_acceso_exitoso(sender, request, user, **kwargs):
    """Registra automáticamente en RegistroLogin los accesos exitosos para auditoría."""
    try:
        ip = request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR', '127.0.0.1')) if request else '127.0.0.1'
        if ip and ',' in ip:
            ip = ip.split(',')[0].strip()
        perfil = getattr(user, 'perfil', None)
        RegistroLogin.objects.create(
            usuario=user,
            identificador=user.username,
            telefono=perfil.telefono if perfil else None,
            rol=perfil.rol if perfil else ('admin' if user.is_staff else 'cliente'),
            estado='exitoso',
            ip_origen=ip[:45] if ip else '127.0.0.1'
        )
    except Exception:
        pass


@receiver(user_login_failed)
def registrar_acceso_fallido(sender, credentials, request, **kwargs):
    """Registra automáticamente en RegistroLogin los intentos fallidos de autenticación."""
    try:
        identificador = credentials.get('username', 'desconocido') if credentials else 'desconocido'
        ip = request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR', '127.0.0.1')) if request else '127.0.0.1'
        if ip and ',' in ip:
            ip = ip.split(',')[0].strip()
        RegistroLogin.objects.create(
            usuario=None,
            identificador=identificador,
            estado='fallido',
            ip_origen=ip[:45] if ip else '127.0.0.1'
        )
    except Exception:
        pass
