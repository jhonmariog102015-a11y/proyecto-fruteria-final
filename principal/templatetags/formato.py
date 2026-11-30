# ==============================================================================
# FILTROS DE FORMATO - principal/templatetags/formato.py
# Formato de pesos colombianos idéntico a formatearCOP() de los scripts del panel,
# para que una cifra no cambie de aspecto cuando la actualiza el JavaScript.
# ==============================================================================

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django import template

register = template.Library()


def _a_decimal(valor):
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal('0')
    return numero if numero.is_finite() else Decimal('0')


@register.filter
def cop(valor):
    """12500.4 → '$12.500'; -3200 → '-$3.200' (sin decimales, punto de miles)."""
    entero = int(_a_decimal(valor).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    signo = '-' if entero < 0 else ''
    return f"{signo}${abs(entero):,}".replace(',', '.')


@register.filter
def cop_signo(valor):
    """Igual que cop pero con '+' explícito para valores positivos (ganancias, variaciones)."""
    texto = cop(valor)
    return texto if texto.startswith('-') or texto == '$0' else f"+{texto}"


@register.filter
def porcentaje(valor, decimales=1):
    """18.456 → '18,5 %'."""
    numero = _a_decimal(valor)
    return f"{numero:.{int(decimales)}f}".replace('.', ',') + ' %'
