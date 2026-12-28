"""Colour pairings and cut-out photos: the visual core of the storefront.

Every pair sits on a flat field chosen to contrast with the shoe. A cut-out is
a transparent copy of a catalogue photo, stored as
``static/assets/cutouts/<media file name>.webp``. Products added later without
either still work: they show their own photo on white.
"""

from functools import lru_cache

from django.contrib.staticfiles import finders
from django.templatetags.static import static

INK, PAPER = '#000000', '#ffffff'

# Product name -> (field, ink)
FIELDS = {
    'Birkenstock Bleu Ciel': ('#d9142c', PAPER),
    'Adidas Yeezy Slide Azure': ('#ffc21a', INK),
    'Adidas Yeezy Slide Resin': ('#6b1fc2', PAPER),
    'Birkenstock Noir': ('#ff8fc0', INK),
    'Adidas Yeezy Slide Salt': ('#00664d', PAPER),
    'Adidas Yeezy Slide Granite': ('#ff6a1a', INK),
    'Birkenstock Back White': ('#5cc8f2', INK),
    'Birkenstock Salt': ('#7a0f3c', PAPER),
    'Adidas Yeezy Slide Flax': ('#1f35d1', PAPER),
    'Adidas Yeezy Slide Onyx': ('#c6e03b', INK),
    'Adidas Yeezy Slide Slate Marine': ('#ffb38a', INK),
    # No photo yet: the field is the colour of the shoe itself.
    'Birkenstock Color': ('#ff4f7b', INK),
    'Birkenstock Kaki': ('#6d6b3c', PAPER),
    'Birkenstock Choco Clair': ('#9a5f3a', PAPER),
    'Birkenstock Chocolat': ('#4a2417', PAPER),
    'Birkenstock Gris Foncé': ('#4a4f57', PAPER),
}
DEFAULT_FIELD = ('#ffffff', INK)

# Model names repeated on every product of a family.
MODELS = ('Adidas Yeezy Slide', 'Birkenstock')


def split_name(name):
    """'Birkenstock Bleu Ciel' -> ('Birkenstock', 'Bleu Ciel')."""
    for model in MODELS:
        if name.startswith(model + ' '):
            return model, name[len(model) + 1:]
    return '', name


@lru_cache(maxsize=512)
def cutout_url(image_name):
    path = f"assets/cutouts/{image_name.rsplit('/', 1)[-1]}.webp"
    return static(path) if finders.find(path) else ''
