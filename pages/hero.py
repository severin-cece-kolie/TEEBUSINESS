"""Colour bands at the top of the home page: one pair per band.

Bands whose product is missing or inactive are skipped, so the hero never links
to a dead page. The order alternates hot and cold fields.
"""

from shop.models import Product
from shop.showcase import cutout_url

# Product name -> photo used in the band (always a side view).
HERO_PAIRS = {
    'Birkenstock Bleu Ciel': '1_V00z5x4.png',
    'Adidas Yeezy Slide Azure': '2_gy4Ax40.png',
    'Adidas Yeezy Slide Resin': '1_r9fBUCt.png',
    'Birkenstock Noir': '1_7NHYxxz.png',
    'Adidas Yeezy Slide Salt': '1_J6aa05K.png',
    'Adidas Yeezy Slide Granite': '1_wADUTjg.png',
    'Birkenstock Back White': '1_8GbtKs3.png',
}


def hero_pairs():
    products = {p.name: p for p in Product.objects.filter(is_active=True, name__in=HERO_PAIRS)}
    return [
        {'product': products[name], 'image': cutout_url(photo)}
        for name, photo in HERO_PAIRS.items() if name in products
    ]
