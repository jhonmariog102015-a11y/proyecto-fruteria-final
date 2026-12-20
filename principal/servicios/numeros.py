# ==============================================================================
# CONVERSIÓN NUMÉRICA SEGURA - principal/servicios/numeros.py
# ==============================================================================

from decimal import Decimal, InvalidOperation

# Topes de dinero que caben en los DecimalField de 12 dígitos con 2 decimales y siguen siendo
# razonables para una frutería: por encima, el valor es un error de digitación o un ataque.
MAX_PESOS = Decimal('99999999')        # 99 millones: costo unitario, recibido en caja, venta por monto
MAX_CANTIDAD = Decimal('9999')         # kilos, unidades o bultos en una sola línea o sede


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
