# Quita el kardex (tabla movimientos_inventario).
#
# Antes de borrarlo se pasa a los modelos nuevos lo que la app todavía necesita:
#   - Las mermas van a la tabla «mermas» (informe de pérdidas, cierre del día, qué pedir).
#   - De qué lotes salió cada venta va a DetalleVenta.lotes_salida, para que al anular
#     una venta lo vendido regrese a esos mismos lotes.
# Las demás filas (entradas, ajustes, stock inicial) se pierden: antes de aplicar esta
# migración en el servidor, exporte la tabla si quiere guardarla (ver README).

from collections import defaultdict
from decimal import Decimal

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

MOTIVOS = [
    ('vencido', 'Se venció'),
    ('danado', 'Golpeado o dañado'),
    ('maduro', 'Se pasó de maduro'),
    ('perdida', 'Pérdida o robo'),
    ('consumo', 'Consumo interno o muestra'),
    ('otro', 'Otro motivo'),
]


def pasar_kardex(apps, schema_editor):
    Movimiento = apps.get_model('principal', 'MovimientoInventario')
    Merma = apps.get_model('principal', 'Merma')
    DetalleVenta = apps.get_model('principal', 'DetalleVenta')

    Merma.objects.bulk_create([
        Merma(
            producto_id=m.producto_id, lote_id=m.lote_id, fecha=m.fecha, motivo=m.motivo or 'otro',
            cantidad=abs(m.cantidad), costo_unitario=m.costo_unitario, usuario_id=m.usuario_id, nota=m.nota,
        )
        for m in Movimiento.objects.filter(tipo='merma').order_by('fecha', 'pk')
    ], batch_size=500)

    # Neto por (venta, producto, lote): negativo = lo que salió y aún no ha regresado.
    salidas = defaultdict(list)
    netos = (
        Movimiento.objects.filter(tipo__in=('venta', 'devolucion'), venta__isnull=False, lote__isnull=False)
        .values('venta_id', 'producto_id', 'lote_id').annotate(neto=models.Sum('cantidad'))
        .order_by('venta_id', 'producto_id', 'lote_id')
    )
    for fila in netos:
        if fila['neto'] < 0:
            salidas[(fila['venta_id'], fila['producto_id'])].append([fila['lote_id'], -fila['neto']])
    if not salidas:
        return

    ventas = {venta for venta, _ in salidas}
    for detalle in DetalleVenta.objects.filter(venta_id__in=ventas).order_by('pk'):
        pendientes = salidas.get((detalle.venta_id, detalle.producto_id))
        if not pendientes:
            continue
        falta, asignados = Decimal(detalle.cantidad), []
        for par in pendientes:
            if falta <= 0:
                break
            tomar = min(falta, par[1])
            if tomar > 0:
                asignados.append({'lote': par[0], 'cantidad': str(tomar.quantize(Decimal('0.001')))})
                par[1] -= tomar
                falta -= tomar
        if asignados:
            detalle.lotes_salida = asignados
            detalle.save(update_fields=['lotes_salida'])


def devolver_mermas(apps, schema_editor):
    """Al deshacer la migración, las mermas vuelven al kardex (sin saldo: ese dato ya no existe)."""
    Movimiento = apps.get_model('principal', 'MovimientoInventario')
    Merma = apps.get_model('principal', 'Merma')
    Movimiento.objects.bulk_create([
        Movimiento(
            producto_id=m.producto_id, lote_id=m.lote_id, fecha=m.fecha, tipo='merma', motivo=m.motivo,
            cantidad=-m.cantidad, saldo=Decimal('0'), costo_unitario=m.costo_unitario,
            usuario_id=m.usuario_id, nota=m.nota,
        )
        for m in Merma.objects.all()
    ], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ('principal', '0017_venta_ref_caja'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Merma',
            fields=[
                ('id_merma', models.BigAutoField(primary_key=True, serialize=False)),
                ('fecha', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Fecha')),
                ('motivo', models.CharField(choices=MOTIVOS, max_length=12, verbose_name='Motivo')),
                ('cantidad', models.DecimalField(decimal_places=3, max_digits=12, verbose_name='Cantidad perdida')),
                ('costo_unitario', models.DecimalField(decimal_places=2, default=Decimal('0.00'), max_digits=12,
                                                       verbose_name='Costo unitario')),
                ('nota', models.CharField(blank=True, default='', max_length=200, verbose_name='Nota')),
                ('lote', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                           related_name='mermas', to='principal.loteproducto', verbose_name='Lote')),
                ('producto', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='mermas',
                                               to='principal.producto', verbose_name='Producto')),
                ('usuario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                              related_name='mermas_registradas', to=settings.AUTH_USER_MODEL,
                                              verbose_name='Registrada por')),
            ],
            options={
                'verbose_name': 'Merma',
                'verbose_name_plural': 'Mermas',
                'db_table': 'mermas',
                'ordering': ['-fecha', '-id_merma'],
                'indexes': [
                    models.Index(fields=['fecha'], name='mermas_fecha_idx'),
                    models.Index(fields=['producto', 'fecha'], name='mermas_prod_fecha_idx'),
                ],
            },
        ),
        migrations.AddField(
            model_name='detalleventa',
            name='lotes_salida',
            field=models.JSONField(blank=True, default=list, verbose_name='Lotes de donde salió'),
        ),
        migrations.RunPython(pasar_kardex, devolver_mermas),
        migrations.DeleteModel(
            name='MovimientoInventario',
        ),
    ]
