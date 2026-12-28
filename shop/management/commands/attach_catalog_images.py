"""
Attach the product photos already stored in media/products/ to the seeded
catalogue. Idempotent: a product that already has at least one photo is skipped
and no file is ever created, renamed or deleted.

Usage:
    python manage.py attach_catalog_images [--dry-run]
"""

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from shop.models import Product, ProductImage

# First file of each list is the main photo.
PHOTOS = {
    'Adidas Yeezy Slide Azure': ['2_gy4Ax40.png', '4_OHCWrMa.png', '3_UvsyFQu.png', '1_IUSTyTk.png'],
    'Adidas Yeezy Slide Flax': ['1_uIS29sj.jpeg', '3_1VWMsir.jpeg', '2_YbnyOoB.jpeg'],
    'Adidas Yeezy Slide Granite': ['1_wADUTjg.png', '4_9FFSOL5.png', '3_KnaXKsV.png', '2_rQg86cz.png'],
    'Adidas Yeezy Slide Onyx': ['3.jpeg', '2.jpeg', '1.jpeg'],
    'Adidas Yeezy Slide Resin': ['1_r9fBUCt.png', '2_Q49hfRD.png', '4_Qhk2bsi.png', '3_LQuy1RG.png'],
    'Adidas Yeezy Slide Salt': ['1_J6aa05K.png', '4_rWBQsGq.png', '3_SVMBBz3.png', '2_zoUgy2K.png'],
    'Adidas Yeezy Slide Slate Marine': ['bleu3.jpeg', 'bleu2.jpeg', 'bleu1.jpeg'],
    'Birkenstock Back White': ['1_8GbtKs3.png', '2_K4GcR8w.png', '4_60IF3EU.png'],
    'Birkenstock Bleu Ciel': ['1_V00z5x4.png', '5_7mKeNTS.png', '2_33s7FTT.png', '3_AY7CyfH.png', '4_UPsoZjP.png'],
    'Birkenstock Noir': ['1_7NHYxxz.png', '4_ikmYAY7.png', '2_1VFYvgx.png', '3_zaiabM3.png'],
    'Birkenstock Salt': ['4_0T6Y1xq.png', '3_Gk38a2I.png', '2_f0xF0QO.png'],
}


class Command(BaseCommand):
    help = 'Attach existing media/products photos to seeded products that have none.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        folder = settings.MEDIA_ROOT / 'products'
        attached = 0
        for name, files in PHOTOS.items():
            product = Product.objects.filter(name=name).first()
            if product is None or product.images.exists():
                continue
            present = [f for f in files if (folder / f).is_file()]
            for order, filename in enumerate(present):
                if not options['dry_run']:
                    ProductImage.objects.create(
                        product=product, image=f'products/{filename}',
                        is_primary=(order == 0), order=order,
                    )
                attached += 1
            self.stdout.write(f'  + {name}: {len(present)} photo(s)')
        verb = 'would be attached' if options['dry_run'] else 'attached'
        self.stdout.write(self.style.SUCCESS(f'{attached} photo(s) {verb}.'))
