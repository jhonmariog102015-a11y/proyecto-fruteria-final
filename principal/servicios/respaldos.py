# ==============================================================================
# COPIAS DE SEGURIDAD CIFRADAS - principal/servicios/respaldos.py
# ------------------------------------------------------------------------------
# Formato del archivo .respaldo:
#   ALPASO-R1 (9 bytes) | sal (16) | nonce (12) | datos cifrados con AES-256-GCM
# La llave de 256 bits se deriva de la clave de respaldo con scrypt (no se guarda en
# ningún lado). Dentro va un JSON comprimido con gzip con los datos en el formato de
# serialización de Django (el mismo de dumpdata/loaddata), así que sirve aunque más
# adelante se cambie SQLite por otra base de datos.
# AES-GCM además detecta cualquier alteración del archivo: si alguien lo modifica,
# no se puede descifrar.
# ==============================================================================

import gzip
import json
import os
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core import serializers
from django.core.management.color import no_style
from django.db import connection, transaction
from django.utils import timezone

from ..models import (
    Categoria, Cliente, DetalleVenta, HistorialMercadoProveedor, LoteProducto, Merma,
    PedidoProveedor, PerfilUsuario, Producto, Proveedor, RegistroLogin, Venta, recalcular_resumen_ventas,
)
from .metricas import invalidar_cache_metricas

MAGIA = b'ALPASO-R1'
FORMATO = 'alpaso-respaldo'
VERSION = 1
LONGITUD_MINIMA_CLAVE = 12
EXTENSION = '.respaldo'
TAMANO_MAXIMO_ARCHIVO = 50 * 1024 * 1024  # 50 MB

# Orden en que se guardan y se cargan los datos (primero lo que otros referencian).
MODELOS_RESPALDO = [
    Group, User, PerfilUsuario, RegistroLogin, Cliente, Categoria, Proveedor, Producto,
    PedidoProveedor, HistorialMercadoProveedor, Venta, DetalleVenta, LoteProducto, Merma,
]

# Nombres legibles para el resumen que ve el administrador antes de restaurar.
NOMBRES_RESUMEN = {
    'auth.user': 'Usuarios',
    'principal.producto': 'Productos',
    'principal.categoria': 'Categorías',
    'principal.proveedor': 'Proveedores',
    'principal.venta': 'Ventas',
    'principal.detalleventa': 'Líneas de venta',
    'principal.pedidoproveedor': 'Pedidos a proveedores',
    'principal.historialmercadoproveedor': 'Historial de mercados',
    'principal.cliente': 'Clientes',
    'principal.registrologin': 'Registros de acceso',
    'principal.loteproducto': 'Lotes de bodega',
    'principal.merma': 'Mermas',
}


class ErrorRespaldo(Exception):
    """Error con un mensaje apto para mostrar al usuario."""


# ------------------------------------------------------------------------------
# Cifrado
# ------------------------------------------------------------------------------
def _derivar_llave(clave, sal):
    # scrypt con n=2^15: unos 32 MB de memoria y una fracción de segundo por intento,
    # lo que hace muy costoso probar claves por fuerza bruta.
    return Scrypt(salt=sal, length=32, n=2 ** 15, r=8, p=1).derive(clave.encode('utf-8'))


def validar_clave(clave):
    if not clave or len(clave) < LONGITUD_MINIMA_CLAVE:
        raise ErrorRespaldo(f'La clave de respaldo debe tener al menos {LONGITUD_MINIMA_CLAVE} caracteres.')


def cifrar(datos, clave):
    validar_clave(clave)
    sal = os.urandom(16)
    nonce = os.urandom(12)
    cifrado = AESGCM(_derivar_llave(clave, sal)).encrypt(nonce, datos, MAGIA)
    return MAGIA + sal + nonce + cifrado


def descifrar(contenido, clave):
    if not contenido.startswith(MAGIA):
        raise ErrorRespaldo('El archivo no es una copia de seguridad de Al Paso Frutería.')
    inicio = len(MAGIA)
    sal, nonce = contenido[inicio:inicio + 16], contenido[inicio + 16:inicio + 28]
    try:
        return AESGCM(_derivar_llave(clave or '', sal)).decrypt(nonce, contenido[inicio + 28:], MAGIA)
    except InvalidTag:
        raise ErrorRespaldo('La clave no es correcta o el archivo está dañado o fue modificado.')


# ------------------------------------------------------------------------------
# Crear y leer copias
# ------------------------------------------------------------------------------
def _objetos_a_respaldar():
    for modelo in MODELOS_RESPALDO:
        yield from modelo.objects.all().order_by('pk')


def crear_respaldo(clave, creado_por=''):
    """Devuelve los bytes cifrados de una copia completa de los datos de la tienda."""
    validar_clave(clave)
    datos = json.loads(serializers.serialize('json', _objetos_a_respaldar(), use_natural_foreign_keys=True))
    conteos = {}
    for fila in datos:
        conteos[fila['model']] = conteos.get(fila['model'], 0) + 1
    paquete = {
        'formato': FORMATO,
        'version': VERSION,
        'creado': timezone.now().isoformat(),
        'creado_por': creado_por,
        'conteos': conteos,
        'datos': datos,
    }
    comprimido = gzip.compress(json.dumps(paquete, ensure_ascii=False).encode('utf-8'))
    return cifrar(comprimido, clave)


def leer_respaldo(contenido, clave):
    """Descifra y valida una copia. Retorna el paquete (dict) sin aplicarlo."""
    if len(contenido) > TAMANO_MAXIMO_ARCHIVO:
        raise ErrorRespaldo('El archivo es demasiado grande para ser una copia de esta tienda.')
    texto = descifrar(contenido, clave)
    try:
        paquete = json.loads(gzip.decompress(texto).decode('utf-8'))
    except (OSError, ValueError):
        raise ErrorRespaldo('El contenido de la copia está dañado.')
    if not isinstance(paquete, dict) or paquete.get('formato') != FORMATO or not isinstance(paquete.get('datos'), list):
        raise ErrorRespaldo('El archivo no tiene el formato de copia de seguridad esperado.')
    if paquete.get('version') != VERSION:
        raise ErrorRespaldo(f"Versión de copia no compatible ({paquete.get('version')}).")
    return paquete


def resumen(paquete):
    """Datos legibles para confirmar antes de restaurar."""
    try:
        creado = timezone.localtime(datetime.fromisoformat(paquete.get('creado')))
    except (TypeError, ValueError):
        creado = None
    conteos = paquete.get('conteos', {})
    return {
        'creado': creado,
        'creado_por': paquete.get('creado_por') or '—',
        'conteos': [(NOMBRES_RESUMEN[k], conteos.get(k, 0)) for k in NOMBRES_RESUMEN],
    }


def _decimal(valor):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal('0')


def convertir_kardex_antiguo(datos):
    """
    Las copias hechas antes de quitar el kardex traen filas 'principal.movimientoinventario'.
    Se convierten al formato actual: las mermas pasan a 'principal.merma' y las salidas por
    venta se anotan en cada línea de venta (lotes_salida), para que anular esas ventas
    devuelva lo vendido a sus lotes. El resto de movimientos se descarta.
    """
    if not any(isinstance(f, dict) and f.get('model') == 'principal.movimientoinventario' for f in datos):
        return datos

    resultado = []
    netos = defaultdict(Decimal)  # (venta, producto, lote) -> cantidad neta (negativa = salió)
    for fila in datos:
        if not isinstance(fila, dict) or fila.get('model') != 'principal.movimientoinventario':
            resultado.append(fila)
            continue
        campos = fila.get('fields') or {}
        if campos.get('tipo') == 'merma':
            resultado.append({'model': 'principal.merma', 'pk': fila.get('pk'), 'fields': {
                'producto': campos.get('producto'),
                'lote': campos.get('lote'),
                'fecha': campos.get('fecha'),
                'motivo': campos.get('motivo') or 'otro',
                'cantidad': str(abs(_decimal(campos.get('cantidad')))),
                'costo_unitario': campos.get('costo_unitario') or '0.00',
                'usuario': campos.get('usuario'),
                'nota': campos.get('nota') or '',
            }})
        elif campos.get('tipo') in ('venta', 'devolucion') and campos.get('venta') and campos.get('lote'):
            netos[(campos['venta'], campos.get('producto'), campos['lote'])] += _decimal(campos.get('cantidad'))

    salidas = defaultdict(list)  # (venta, producto) -> [[lote, cantidad que salió], ...]
    for (venta, producto, lote), neto in sorted(netos.items(), key=lambda x: str(x[0])):
        if neto < 0:
            salidas[(venta, producto)].append([lote, -neto])
    detalles = sorted((f for f in resultado if isinstance(f, dict) and f.get('model') == 'principal.detalleventa'),
                      key=lambda f: f.get('pk') or 0)
    for detalle in detalles:
        campos = detalle.setdefault('fields', {})
        pendientes = salidas.get((campos.get('venta'), campos.get('producto')))
        if not pendientes:
            continue
        falta, asignados = _decimal(campos.get('cantidad')), []
        for par in pendientes:
            if falta <= 0:
                break
            tomar = min(falta, par[1])
            if tomar > 0:
                asignados.append({'lote': par[0], 'cantidad': str(tomar.quantize(Decimal('0.001')))})
                par[1] -= tomar
                falta -= tomar
        campos['lotes_salida'] = asignados
    return resultado


def validar_paquete(paquete):
    """
    Lee los registros de la copia sin tocar la base y revisa que solo traiga datos de la tienda.
    Devuelve los objetos listos para restaurar_respaldo. Se llama ANTES de guardar la copia previa:
    así un archivo rechazado no deja copias «antes_de_restaurar» de más.
    """
    datos = convertir_kardex_antiguo(paquete['datos'])
    try:
        objetos = list(serializers.deserialize('json', json.dumps(datos), handle_forward_references=True))
    except serializers.base.DeserializationError as exc:
        raise ErrorRespaldo('La copia tiene registros dañados o de otra versión de la tienda.') from exc
    modelos_permitidos = set(MODELOS_RESPALDO)
    if any(type(o.object) not in modelos_permitidos for o in objetos):
        raise ErrorRespaldo('La copia contiene datos que no pertenecen a la tienda.')
    return objetos


@transaction.atomic  # todo o nada: si un registro falla, no se borra ni cambia ningún dato
def restaurar_respaldo(paquete, objetos=None):
    """
    Reemplaza TODOS los datos de la tienda por los de la copia, en una sola transacción:
    si algo falla no se cambia nada. Conserva los mismos números (ventas #VTA-, productos).
    """
    if objetos is None:
        objetos = validar_paquete(paquete)

    # Se borra en orden inverso para respetar las relaciones protegidas (PROTECT).
    for modelo in reversed(MODELOS_RESPALDO):
        modelo.objects.all().delete()

    pendientes = []
    for obj in objetos:
        obj.save()  # save(raw=True): las señales no crean perfiles duplicados
        if obj.deferred_fields:
            pendientes.append(obj)
    for obj in pendientes:
        obj.save_deferred_fields()

    # En bases como PostgreSQL hay que reajustar los contadores de ID (en SQLite no hace nada).
    sql = connection.ops.sequence_reset_sql(no_style(), MODELOS_RESPALDO)
    if sql:
        with connection.cursor() as cursor:
            for sentencia in sql:
                cursor.execute(sentencia)

    # Copias anteriores a 0015 no traen el resumen de líneas de cada venta: se recalcula.
    recalcular_resumen_ventas()
    invalidar_cache_metricas()
    return resumen(paquete)


# ------------------------------------------------------------------------------
# Archivos en disco (copias automáticas y copia previa a restaurar)
# ------------------------------------------------------------------------------
def carpeta_local():
    return Path(settings.RESPALDO_CARPETA)


def carpetas_destino():
    carpetas = [carpeta_local()]
    if settings.RESPALDO_CARPETA_NUBE:
        carpetas.append(Path(settings.RESPALDO_CARPETA_NUBE))
    return carpetas


def nombre_archivo(prefijo='alpaso'):
    return f"{prefijo}_{timezone.localtime().strftime('%Y-%m-%d_%H%M%S')}{EXTENSION}"


def guardar_en_carpetas(contenido, nombre, carpetas=None):
    """Escribe la copia en cada carpeta destino. Retorna las rutas escritas."""
    rutas = []
    for carpeta in carpetas or carpetas_destino():
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / nombre
        ruta.write_bytes(contenido)
        rutas.append(ruta)
    return rutas


def limpiar_antiguas(carpeta, conservar):
    """
    Deja solo las 'conservar' copias automáticas más recientes de la carpeta (como mínimo 1:
    con 0 se borraba también la copia recién hecha) y las 5 copias «antes de restaurar» más nuevas.
    """
    conservar = max(1, int(conservar or 1))
    borradas = 0
    for patron, cuantas in ((f'alpaso_*{EXTENSION}', conservar), (f'antes_de_restaurar_*{EXTENSION}', 5)):
        copias = sorted(carpeta.glob(patron), key=lambda r: r.stat().st_mtime, reverse=True)
        for viejo in copias[cuantas:]:
            viejo.unlink()
            borradas += 1
    return borradas


def listar_copias():
    """Copias guardadas en la carpeta local, de la más reciente a la más antigua."""
    carpeta = carpeta_local()
    if not carpeta.exists():
        return []
    copias = sorted(carpeta.glob(f'*{EXTENSION}'), key=lambda r: r.stat().st_mtime, reverse=True)
    return [{
        'nombre': r.name,
        'tamano_kb': max(1, round(r.stat().st_size / 1024)),
        'fecha': timezone.localtime(datetime.fromtimestamp(r.stat().st_mtime, tz=timezone.get_current_timezone())),
    } for r in copias]


def ruta_copia_segura(nombre):
    """Ruta dentro de la carpeta local; rechaza nombres con rutas ('..', '/') o de otro tipo."""
    if not nombre or Path(nombre).name != nombre or not nombre.endswith(EXTENSION):
        raise ErrorRespaldo('Nombre de copia no válido.')
    ruta = carpeta_local() / nombre
    if not ruta.is_file():
        raise ErrorRespaldo('La copia solicitada no existe.')
    return ruta
