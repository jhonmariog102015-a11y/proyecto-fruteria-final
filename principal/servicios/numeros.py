# ==============================================================================
# CONVERSIÓN NUMÉRICA SEGURA - principal/servicios/numeros.py
# ==============================================================================

from decimal import Decimal, InvalidOperation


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
