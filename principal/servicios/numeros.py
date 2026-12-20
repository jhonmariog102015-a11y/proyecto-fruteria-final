# ==============================================================================
# CONVERSIÓN NUMÉRICA SEGURA - principal/servicios/numeros.py
# ==============================================================================

import re
from decimal import Decimal, InvalidOperation

# Topes de dinero que caben en los DecimalField de 12 dígitos con 2 decimales y siguen siendo
# razonables para una frutería: por encima, el valor es un error de digitación o un ataque.
MAX_PESOS = Decimal('99999999')        # 99 millones: costo unitario, recibido en caja, venta por monto
MAX_CANTIDAD = Decimal('9999')         # kilos, unidades o bultos en una sola línea o sede


def es_id(valor):
    """
    True si el valor es un número de registro válido (solo dígitos ASCII, a lo sumo 18).
    str.isdigit() acepta también '²' o '٣', y int() de esos o de un número enorme da error 500.
    """
    texto = str(valor if valor is not None else '')
    return 0 < len(texto) <= 18 and texto.isascii() and texto.isdigit()


_NUMERO = re.compile(r'^[+-]?\d+(?:[.,]\d+)?$')


def celda_segura(valor):
    """
    Texto para CSV o Excel que no se pueda ejecutar como fórmula: si empieza con = + - @ (y no es
    un número), se antepone un apóstrofo. Así un producto llamado «=HYPERLINK(...)» queda como texto.
    """
    if isinstance(valor, str) and valor[:1] in ('=', '+', '-', '@', '\t', '\r') and not _NUMERO.match(valor):
        return "'" + valor
    return valor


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
