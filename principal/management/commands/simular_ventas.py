# ==============================================================================
# principal/management/commands/simular_ventas.py
# Llena la base con datos realistas para que el panel, las gráficas y los reportes
# se vean vivos: catálogo de frutas (kilo, libra, unidad, bandeja), proveedores,
# clientes frecuentes y N días de ventas con picos los fines de semana. También deja
# la bodega con lotes (algunos por vencer o vencidos) y mermas del último mes.
#
#   python manage.py simular_ventas                 # 90 días, sobre los datos actuales
#   python manage.py simular_ventas --dias 30 --semilla 7
#   python manage.py simular_ventas --reemplazar    # borra TODAS las ventas antes
#
# Solo funciona con DJANGO_DEBUG=True (no se ensucia una tienda real por error).
# ==============================================================================

import random
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from principal.models import (
    Categoria, Cliente, DetalleVenta, LoteProducto, MovimientoInventario, PerfilUsuario, Producto, Proveedor, Venta,
    recalcular_resumen_ventas,
)
from principal.servicios.metricas import invalidar_cache_metricas

# nombre, categoría, unidad, costo por unidad de venta, factor utilidad, popularidad (peso)
CATALOGO = [
    ('Banano Criollo', 'Frutas Tropicales', 'kg', 2200, '1.45', 10),
    ('Plátano Hartón', 'Frutas Tropicales', 'und', 650, '1.50', 8),
    ('Mango Tommy', 'Frutas Tropicales', 'kg', 3600, '1.40', 7),
    ('Piña Golden', 'Frutas Tropicales', 'und', 5200, '1.45', 5),
    ('Papaya Maradol', 'Frutas Tropicales', 'kg', 2600, '1.45', 5),
    ('Guayaba Pera', 'Frutas Tropicales', 'lb', 1500, '1.50', 4),
    ('Maracuyá', 'Frutas Tropicales', 'lb', 2100, '1.45', 5),
    ('Lulo', 'Frutas Tropicales', 'lb', 2600, '1.45', 5),
    ('Mora de Castilla', 'Frutas Tropicales', 'lb', 2800, '1.40', 6),
    ('Tomate de Árbol', 'Frutas Tropicales', 'lb', 1900, '1.45', 6),
    ('Naranja Valencia', 'Cítricos', 'kg', 1500, '1.50', 8),
    ('Mandarina Arrayana', 'Cítricos', 'kg', 2700, '1.45', 6),
    ('Limón Tahití', 'Cítricos', 'kg', 2400, '1.50', 7),
    ('Fresa', 'Frutas Finas', 'bandeja', 4500, '1.40', 6),
    ('Arándano', 'Frutas Finas', 'bandeja', 5600, '1.35', 3),
    ('Uchuva', 'Frutas Finas', 'bandeja', 2700, '1.45', 3),
    ('Uva Roja Importada', 'Frutas Finas', 'lb', 6800, '1.35', 3),
    ('Manzana Roja Importada', 'Frutas Finas', 'und', 1700, '1.40', 5),
    ('Pera Importada', 'Frutas Finas', 'und', 1900, '1.40', 3),
    ('Aguacate Hass', 'Frutas Tropicales', 'und', 1700, '1.45', 7),
    ('Sandía', 'Frutas Tropicales', 'kg', 1600, '1.45', 3),
    ('Tomate Chonto', 'Verduras y Hortalizas', 'kg', 2300, '1.45', 8),
    ('Cebolla Cabezona', 'Verduras y Hortalizas', 'kg', 2100, '1.45', 7),
    ('Papa Pastusa', 'Verduras y Hortalizas', 'kg', 1500, '1.40', 8),
    ('Zanahoria', 'Verduras y Hortalizas', 'kg', 1300, '1.50', 5),
    ('Cilantro', 'Verduras y Hortalizas', 'und', 600, '1.60', 4),
]

# Días en buen estado por categoría, con excepciones por producto.
VIDA_UTIL_CATEGORIA = {'Frutas Tropicales': 6, 'Cítricos': 10, 'Frutas Finas': 4, 'Verduras y Hortalizas': 7}
VIDA_UTIL_PRODUCTO = {'Fresa': 3, 'Mora de Castilla': 3, 'Cilantro': 3, 'Banano Criollo': 5,
                      'Papa Pastusa': 20, 'Cebolla Cabezona': 15, 'Zanahoria': 12, 'Sandía': 8}
# (motivo de merma, peso)
MOTIVOS_MERMA = [('maduro', 40), ('danado', 30), ('vencido', 20), ('consumo', 7), ('perdida', 3)]

PROVEEDORES = [
    ('Finca La Esperanza (Tibasosa)', '900111222-1', 'Rosa Pérez', '3101234567'),
    ('Frutas del Valle de Tenza', '900333444-2', 'Luis Moreno', '3112345678'),
    ('Comercializadora Abastos Duitama', '900555666-3', 'Carlos Rojas', '3123456789'),
    ('Agrocampo Sogamoso', '900777888-4', 'Martha Silva', '3134567890'),
]

# (medio de pago, peso)
MEDIOS = [('Efectivo', 55), ('Nequi', 20), ('Daviplata', 8), ('Tarjeta Débito/Crédito', 12), ('Transferencia Bancaria', 5)]
# Hora del día (local) y peso: picos en la mañana y al final de la tarde.
HORAS = [(7, 3), (8, 6), (9, 9), (10, 10), (11, 8), (12, 6), (13, 4), (14, 4), (15, 5), (16, 7), (17, 9), (18, 8), (19, 4)]
# Ventas promedio por día de la semana (lunes=0 … domingo=6).
VENTAS_POR_DIA = {0: 16, 1: 15, 2: 16, 3: 17, 4: 21, 5: 30, 6: 26}
CANTIDADES = {
    'kg': [Decimal(x) for x in ('0.5', '0.75', '1', '1', '1.5', '2', '3')],
    'lb': [Decimal(x) for x in ('1', '1', '2', '2', '3')],
    'und': [Decimal(x) for x in ('1', '2', '3', '4', '6')],
    'bandeja': [Decimal(x) for x in ('1', '1', '2')],
}


def _redondear_peso(valor, paso=50):
    return (Decimal(valor) / paso).quantize(Decimal('1'), rounding=ROUND_HALF_UP) * paso


class Command(BaseCommand):
    help = 'Crea catálogo, proveedores, clientes y un historial realista de ventas para probar el panel.'

    def add_arguments(self, parser):
        parser.add_argument('--dias', type=int, default=90, help='Días de historial a simular (por defecto 90).')
        parser.add_argument('--semilla', type=int, default=None, help='Semilla aleatoria para repetir exactamente los mismos datos.')
        parser.add_argument('--reemplazar', action='store_true', help='Borra TODAS las ventas existentes antes de simular.')
        parser.add_argument('--sin-catalogo', action='store_true', help='No agrega productos ni proveedores; usa solo los existentes.')

    def handle(self, *args, **opciones):
        if not settings.DEBUG:
            raise CommandError('simular_ventas solo funciona con DJANGO_DEBUG=True: crea ventas de prueba.')
        dias = opciones['dias']
        if not 1 <= dias <= 730:
            raise CommandError('--dias debe estar entre 1 y 730.')
        semilla = opciones['semilla']
        # Generadores separados: los datos de las ventas no cambian si ya existían los clientes.
        azar = random.Random(semilla)
        azar_clientes = random.Random(None if semilla is None else semilla + 1)
        azar_bodega = random.Random(None if semilla is None else semilla + 2)

        with transaction.atomic():
            if opciones['reemplazar']:
                borradas = Venta.objects.count()
                Venta.objects.all().delete()
                self.stdout.write(self.style.WARNING(f'Se borraron {borradas} ventas anteriores.'))
            if not opciones['sin_catalogo']:
                creados = self._asegurar_catalogo()
                self.stdout.write(f'Catálogo: {creados} productos nuevos.')
            clientes = self._asegurar_clientes(azar_clientes)
            cajeros = self._cajeros()
            productos = list(Producto.visibles_en_tienda().order_by('pk'))
            if not productos:
                raise CommandError('No hay productos con precio. Ejecute primero: python manage.py poblar_bd')
            ventas = self._simular(azar, dias, productos, clientes, cajeros)
            lotes, mermas = self._simular_bodega(azar_bodega, productos)
        invalidar_cache_metricas()
        completadas = sum(1 for v in ventas if v.estado_venta == 'Completada')
        self.stdout.write(self.style.SUCCESS(
            f'Listo: {len(ventas)} ventas en {dias} días ({completadas} completadas), '
            f'{len(clientes)} clientes frecuentes, {len(productos)} productos en venta, '
            f'{lotes} lotes en bodega y {mermas} mermas.'
        ))

    # ------------------------------------------------------------------
    def _asegurar_catalogo(self):
        proveedores = []
        for razon, nit, contacto, tel in PROVEEDORES:
            prov, _ = Proveedor.objects.get_or_create(
                nit_rut=nit, defaults={'razon_social': razon, 'contacto_nombre': contacto, 'telefono': tel},
            )
            proveedores.append(prov)
        creados = 0
        for i, (nombre, cat_nombre, unidad, costo, factor, _peso) in enumerate(CATALOGO):
            if Producto.objects.filter(nombre__iexact=nombre).exists():
                continue
            categoria, _ = Categoria.objects.get_or_create(nombre=cat_nombre)
            costo = Decimal(costo)
            precio = Producto.redondear_hoja3(costo * Decimal(factor))
            Producto.objects.create(
                categoria=categoria, proveedor=proveedores[i % len(proveedores)], nombre=nombre,
                unidad_medida=unidad, costo_compra=costo, factor_utilidad=Decimal(factor),
                precio_venta_unitario=precio, stock_actual=Decimal('60'), stock_minimo=Decimal('10'),
                codigo=f'SIM{i + 1:02d}', estado='Disponible',
                vida_util_dias=VIDA_UTIL_PRODUCTO.get(nombre, VIDA_UTIL_CATEGORIA.get(cat_nombre, 5)),
            )
            creados += 1
        return creados

    def _simular_bodega(self, azar, productos):
        """
        Reparte el stock de cada producto en dos lotes (uno que llegó hace días y otro reciente)
        y registra algunas mermas del último mes. No cambia el stock: solo lo organiza en lotes.
        Los productos que ya tienen lotes no se tocan.
        """
        hoy = timezone.localdate()
        ahora = timezone.now()
        con_lotes = set(LoteProducto.objects.values_list('producto_id', flat=True).distinct())
        motivos, pesos = zip(*MOTIVOS_MERMA)
        lotes, movimientos = [], []
        for p in productos:
            if p.pk in con_lotes or p.stock_actual <= 0:
                continue
            vida = int(p.vida_util_dias or 0) or VIDA_UTIL_PRODUCTO.get(p.nombre, 5)
            if not p.vida_util_dias:
                Producto.objects.filter(pk=p.pk).update(vida_util_dias=vida)
            stock = Decimal(p.stock_actual)
            entero = p.unidad_medida in ('und', 'bandeja')
            paso = Decimal('1') if entero else Decimal('0.001')
            viejo = (stock * Decimal(azar.choice(('0.15', '0.25', '0.35')))).quantize(paso)
            edad_vieja = azar.randint(max(1, vida - 3), vida + 1)  # algunos ya vencieron o vencen hoy
            edad_nueva = azar.randint(0, 1)
            for edad, disponible in ((edad_vieja, viejo), (edad_nueva, stock - viejo)):
                if disponible <= 0:
                    continue
                lotes.append(LoteProducto(
                    producto=p, proveedor=p.proveedor, fecha_ingreso=ahora - timedelta(days=edad),
                    fecha_vencimiento=hoy - timedelta(days=edad) + timedelta(days=vida),
                    cantidad_inicial=(disponible * Decimal('1.6')).quantize(paso, rounding=ROUND_HALF_UP),
                    cantidad_disponible=disponible, costo_unitario=p.costo_compra, nota='Datos simulados',
                ))
            cantidades = CANTIDADES.get(p.unidad_medida, CANTIDADES['kg'])
            for _ in range(azar.randint(0, 4)):
                cantidad = azar.choice(cantidades)
                movimientos.append(MovimientoInventario(
                    producto=p, tipo=MovimientoInventario.MERMA, motivo=azar.choices(motivos, weights=pesos)[0],
                    cantidad=-cantidad, saldo=stock, costo_unitario=p.costo_compra,
                    fecha=ahora - timedelta(days=azar.randint(1, 29), hours=azar.randint(0, 9)),
                    nota='Datos simulados',
                ))
        LoteProducto.objects.bulk_create(lotes, batch_size=500)
        MovimientoInventario.objects.bulk_create(movimientos, batch_size=500)
        return len(lotes), len(movimientos)

    def _asegurar_clientes(self, azar, cantidad=30):
        faltan = cantidad - Cliente.objects.count()
        for _ in range(max(0, faltan)):
            mayorista = azar.random() < 0.2
            Cliente.objects.create(
                tipo_cliente='MAYORISTA' if mayorista else 'DETAL',
                cupo_credito=Decimal(azar.choice([200000, 500000, 1000000])) if mayorista else Decimal('0'),
                puntos_fidelidad=azar.randint(0, 400),
            )
        return list(Cliente.objects.order_by('pk').values_list('pk', flat=True))

    def _cajeros(self):
        ids = PerfilUsuario.objects.filter(rol__in=('cajero', 'admin'), usuario__is_active=True).values_list('usuario_id', flat=True)
        User = get_user_model()
        cajeros = list(User.objects.filter(pk__in=ids).order_by('pk')) or list(User.objects.filter(is_superuser=True).order_by('pk'))
        if not cajeros:
            raise CommandError('No hay usuarios cajero o administrador. Ejecute primero: python manage.py poblar_bd')
        return cajeros

    def _peso_producto(self, producto):
        for nombre, _c, _u, _costo, _f, peso in CATALOGO:
            if nombre.lower() == producto.nombre.lower():
                return peso
        return 4

    def _simular(self, azar, dias, productos, clientes, cajeros):
        hoy = timezone.localdate()
        ahora = timezone.localtime()
        pesos = [self._peso_producto(p) for p in productos]
        medios, pesos_medios = zip(*MEDIOS)
        horas, pesos_horas = zip(*HORAS)

        ventas, lineas_por_venta = [], []
        for n in range(dias - 1, -1, -1):
            fecha = hoy - timedelta(days=n)
            tendencia = 1 + (dias - n) / dias * 0.15  # el negocio crece ~15 % en el período
            esperado = VENTAS_POR_DIA[fecha.weekday()] * tendencia
            cantidad_ventas = max(0, int(azar.gauss(esperado, esperado * 0.15)))
            for _ in range(cantidad_ventas):
                hora = azar.choices(horas, pesos_horas)[0]
                momento = timezone.make_aware(datetime.combine(fecha, time(hora, azar.randint(0, 59), azar.randint(0, 59))))
                if momento > ahora:
                    continue
                elegidos = []
                for prod in azar.choices(productos, pesos, k=azar.choices([1, 2, 3, 4, 5, 6], [20, 28, 22, 15, 10, 5])[0]):
                    if prod not in elegidos:
                        elegidos.append(prod)
                lineas = []
                for prod in elegidos:
                    cant = azar.choice(CANTIDADES.get((prod.unidad_medida or 'und').lower(), CANTIDADES['und']))
                    precio = prod.precio_efectivo
                    costo = prod.costo_unitario_real_bulto if prod.costo_bulto > 0 else prod.costo_compra
                    lineas.append((prod, cant, precio, costo, round(cant * precio, 2)))
                subtotal = sum((l[4] for l in lineas), Decimal('0.00'))
                descuento = _redondear_peso(subtotal * Decimal('0.05'), 100) if azar.random() < 0.06 else Decimal('0.00')
                whatsapp = azar.random() < 0.2
                if n == 0 and whatsapp and azar.random() < 0.3:
                    estado = 'Pendiente'
                else:
                    estado = 'Anulada' if azar.random() < 0.025 else 'Completada'
                ventas.append(Venta(
                    id_usuario_cajero=azar.choice(cajeros),
                    id_cliente=azar.choice(clientes) if clientes and azar.random() < 0.3 else None,
                    origen_venta='WhatsApp' if whatsapp else 'Tienda Física',
                    fecha_venta=momento,
                    subtotal=subtotal,
                    descuento=descuento,
                    total_neto=subtotal - descuento,
                    medio_pago='Transferencia Bancaria' if whatsapp else azar.choices(medios, pesos_medios)[0],
                    estado_venta=estado,
                    # Historial: el stock ya salió en su momento (anular lo devuelve).
                    stock_descontado=(estado == 'Completada'),
                ))
                lineas_por_venta.append(lineas)

        Venta.objects.bulk_create(ventas, batch_size=500)
        detalles = [
            DetalleVenta(
                venta=venta, producto=prod, nombre_producto=prod.nombre, cantidad=cant,
                precio_unitario=precio, costo_unitario=costo, subtotal=sub,
            )
            for venta, lineas in zip(ventas, lineas_por_venta)
            for prod, cant, precio, costo, sub in lineas
        ]
        DetalleVenta.objects.bulk_create(detalles, batch_size=500)
        # bulk_create no dispara señales: se calcula el resumen de líneas de estas ventas.
        if ventas:
            pks = [v.pk for v in ventas]
            recalcular_resumen_ventas(Venta.objects.filter(pk__gte=min(pks), pk__lte=max(pks)))
        return ventas
