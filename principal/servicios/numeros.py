# ==============================================================================
# CONVERSIÓN NUMÉRICA SEGURA - principal/servicios/numeros.py
# ==============================================================================

import re
from decimal import Decimal, InvalidOperation

# Topes de dinero que caben en los DecimalField de 12 dígitos con 2 decimales y siguen siendo
# razonables para una frutería: por encima, el valor es un error de digitación o un ataque.
MAX_PESOS = Decimal('99999999')        # 99 millones: costo unitario, recibido en caja, venta por monto
MAX_CANTIDAD = Decimal('9999')         # kilos, unidades o bultos en una sola línea o sede


def pesos(valor):
    """Dinero en formato colombiano para mensajes de texto: 6172835.4 → '$6.172.835'."""
    from decimal import ROUND_HALF_UP
    entero = int(decimal_finito(valor).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return f"{'-' if entero < 0 else ''}${abs(entero):,}".replace(',', '.')


def cantidad_texto(valor):
    """Cantidad para mensajes: 5.0 → '5', 2.50 → '2,5' (sin ceros de más, coma decimal)."""
    texto = f"{decimal_finito(valor).normalize():f}"
    if '.' in texto:
        texto = texto.rstrip('0').rstrip('.')
    return texto.replace('.', ',')


def es_id(valor):
    """
    True si el valor es un número de registro válido (solo dígitos ASCII, a lo sumo 18).
    str.isdigit() acepta también '²' o '٣', y int() de esos o de un número enorme da error 500.
    """
    texto = str(valor if valor is not None else '')
    return 0 < len(texto) <= 18 and texto.isascii() and texto.isdigit()


_NUMERO = re.compile(r'^[+-]?\d+(?:[.,]\d+)?%?$')  # «-100,0%» es un número, no una fórmula


def celda_segura(valor):
    """
    Texto para CSV o Excel que no se pueda ejecutar como fórmula: si empieza con = + - @ (y no es
    un número), se antepone un apóstrofo. Así un producto llamado «=HYPERLINK(...)» queda como texto.
    """
    if isinstance(valor, str) and valor[:1] in ('=', '+', '-', '@', '\t', '\r') and not _NUMERO.match(valor):
        return "'" + valor
    return valor


# Ventas viejas guardaron «Transferencia» y «Tarjeta»; la caja usa los nombres largos. Al
# agrupar se unen, para que «Cómo pagan los clientes» y el cierre no muestren dos barras.
ALIAS_MEDIOS_PAGO = {'transferencia': 'Transferencia Bancaria', 'tarjeta': 'Tarjeta Débito/Crédito'}


def nombre_medio_pago(medio):
    medio = str(medio or '').strip() or 'Efectivo'
    return ALIAS_MEDIOS_PAGO.get(medio.lower(), medio)


def numero_csv(valor, decimales=2):
    """
    Número para CSV que Excel en español (Colombia) lee como número: coma decimal y sin separador
    de miles. Con punto, «119.000» (119 kg) se leía como 119000 y «6000.00» quedaba como texto.
    """
    from decimal import ROUND_HALF_UP
    cuanto = Decimal(1).scaleb(-decimales)
    return f"{decimal_finito(valor).quantize(cuanto, rounding=ROUND_HALF_UP):f}".replace('.', ',')


def fila_segura(valores):
    return [celda_segura(v) for v in valores]


def decimal_finito(valor, defecto=Decimal('0.00')):
    """
    Convierte un valor de formulario/JSON a Decimal rechazando vacíos, texto inválido,
    NaN e Infinity (que de otro modo provocan InvalidOperation / error 500 al
    compararse o guardarse en un DecimalField).
    """
    if valor is None:
        return defecto
    texto = str(valor).strip()
    if not texto:
        return defecto
    try:
        numero = Decimal(texto)
    except (InvalidOperation, ValueError, TypeError):
        return defecto
    return numero if numero.is_finite() else defecto
