"""Delivery prices, shared by checkout and the storefront pages."""

from decimal import Decimal

from django.conf import settings


def shipping_for_zone(zone):
    """Fixed shipping price (GNF, Decimal) for a delivery zone."""
    z = settings.SHIPPING_ZONES.get(zone) or settings.SHIPPING_ZONES[settings.SHIPPING_DEFAULT_ZONE]
    if 'gnf' in z:
        return Decimal(str(z['gnf']))
    return Decimal(str(int(z['usd']) * settings.USD_TO_GNF))


def shipping_zones_for_display():
    """List of zones with their GNF price (and USD label for international)."""
    out = []
    for key, z in settings.SHIPPING_ZONES.items():
        out.append({
            'key': key, 'label': z['label'],
            'gnf': int(shipping_for_zone(key)), 'usd': z.get('usd'),
        })
    return out
