from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def num(value):
    """59.00 -> 59, 23.80 -> 23.8, 3.5 -> 3.5, None -> ''."""
    if value is None or value == "":
        return ""
    d = Decimal(str(value)).normalize()
    return f"{d:f}"


@register.filter
def ms(moment):
    """A datetime as the milliseconds JavaScript counts in, None -> ''."""
    return "" if moment is None else int(moment.timestamp() * 1000)


@register.filter
def setfmt(s):
    """'23.8kg × 9', 'BW × 10', '45kg × ?'."""
    weight = "BW" if s.weight_kg is None else f"{num(s.weight_kg)}kg"
    reps = "?" if s.reps is None else num(s.reps)
    return f"{weight} × {reps}"


@register.filter
def setshort(s):
    weight = "BW" if s.weight_kg is None else num(s.weight_kg)
    reps = "?" if s.reps is None else num(s.reps)
    return f"{weight}×{reps}"
