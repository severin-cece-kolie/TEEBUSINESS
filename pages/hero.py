"""Colour picker shown at the top of the home page.

Each entry pairs an existing product with a trimmed side view and a background
tint picked from the shoe itself. Entries whose product is missing or inactive
are skipped, so the hero never links to a dead page.
"""

from django.templatetags.static import static
from django.urls import reverse

from shop.models import Product
from shop.templatetags.currency_tags import convert_price

HERO_PAIRS = [
    ('Birkenstock Bleu Ciel', 'bleu-ciel', '#d2e1f1'),
    ('Adidas Yeezy Slide Azure', 'azure', '#cfe0fb'),
    ('Adidas Yeezy Slide Resin', 'resin', '#e5eac6'),
    ('Birkenstock Noir', 'noir', '#ecdcc6'),
    ('Adidas Yeezy Slide Salt', 'salt', '#d9e4de'),
    ('Birkenstock Back White', 'black-white', '#e4e4e2'),
    ('Adidas Yeezy Slide Granite', 'granite', '#d5d8db'),
    ('Birkenstock Salt', 'sauge', '#dfe8db'),
]


def hero_pairs(request):
    products = {
        product.name: product
        for product in Product.objects.filter(is_active=True, name__in=[p[0] for p in HERO_PAIRS])
    }
    return [
        {
            'name': name,
            'image': static(f'assets/hero/{image}.webp'),
            'tint': tint,
            'price': convert_price(products[name].discounted_price, request),
            'url': reverse('product_detail', args=[products[name].slug]),
        }
        for name, image, tint in HERO_PAIRS if name in products
    ]
