# Copiar como operaciones/templatetags/moneda.py
from django import template

register = template.Library()


@register.filter(name="clp")
def clp(valor):
    """CLP sin decimales, separador de miles con puntos."""
    try:
        return "$" + f"{int(valor):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "$0"
