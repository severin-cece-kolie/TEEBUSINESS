from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from cart.models import Order
from shop.models import Category, Product, ProductSize

CHECKOUT = {
    'full_name': 'Aïssatou Diallo', 'phone': '620000000', 'email': 'a@example.com',
    'city': 'Conakry', 'district': 'Ratoma', 'address': 'Rue 1',
    'shipping_zone': 'guinea', 'payment_method': 'cod',
}


@override_settings(SECURE_SSL_REDIRECT=False, PRODUCT_NOTIFICATIONS_ENABLED=False,
                   EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ShopTests(TestCase):
    def setUp(self):
        cache.clear()
        category = Category.objects.create(name='Slides', slug='slides')
        self.product = Product.objects.create(
            name='Slide "L\'Azur"', price_gnf=Decimal('150000'), category=category)
        # Sizes 38-48 are created automatically with the product.
        ProductSize.objects.filter(product=self.product, size='41').update(quantity=3)
        ProductSize.objects.filter(product=self.product, size='42').update(quantity=2)

    def add(self, size, quantity=1):
        return self.client.post(
            reverse('add_to_cart', args=[self.product.pk]), {'size': size, 'quantity': quantity},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_public_pages_render(self):
        for name in ('home', 'catalog', 'about', 'contact', 'faq', 'terms', 'privacy', 'blog',
                     'cart', 'login', 'register', 'password_reset', 'resend_otp'):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(self.client.get(self.product_url()).status_code, 200)
        self.assertEqual(self.client.get('/nope/').status_code, 404)

    def product_url(self):
        return reverse('product_detail', args=[self.product.slug])

    def test_invalid_brand_filter_is_ignored(self):
        self.assertEqual(self.client.get(reverse('catalog'), {'brand': 'abc'}).status_code, 200)

    def test_sizes_stay_separate_and_are_capped_by_stock(self):
        self.add('41', 9)
        self.add('42', 1)
        self.assertEqual(self.client.session['cart'],
                         {f'{self.product.pk}:41': 3, f'{self.product.pk}:42': 1})

    def test_checkout_uses_server_totals_and_deducts_stock(self):
        self.add('41', 2)
        self.assertEqual(self.client.get(reverse('checkout')).status_code, 200)
        response = self.client.post(reverse('place_order'), {**CHECKOUT, 'total_gnf': '1'})
        order = Order.objects.get()
        self.assertRedirects(response, reverse('order_confirmation', args=[order.order_number]))
        self.assertEqual(order.total_gnf, Decimal('320000'))
        self.assertEqual(self.product.sizes.get(size='41').quantity, 1)
        self.assertEqual(self.client.session['cart'], {})
        self.assertEqual(self.client.get(reverse('order_invoice', args=[order.order_number])).status_code, 200)

    def test_checkout_rejects_bad_input_and_missing_stock(self):
        self.add('41', 2)
        self.client.post(reverse('place_order'), {**CHECKOUT, 'email': 'not@valid'})
        self.client.post(reverse('place_order'), {**CHECKOUT, 'full_name': 'x' * 300})
        self.product.sizes.filter(size='41').update(quantity=1)
        self.client.post(reverse('place_order'), CHECKOUT)
        self.assertFalse(Order.objects.exists())

    def test_stripe_session_of_another_order_cannot_pay_this_one(self):
        order = Order.objects.create(full_name='x', phone='1', email='a@example.com',
                                     city='c', address='a', payment_method='stripe')
        url = reverse('stripe_success')
        with mock.patch('cart.views.stripe_service.stripe_available', return_value=True), \
             mock.patch('cart.views.stripe_service.retrieve_session') as retrieve:
            retrieve.return_value = {'payment_status': 'paid', 'client_reference_id': 'TEE-OTHER'}
            self.client.get(url, {'order': order.order_number, 'session_id': 'cs_1'})
            order.refresh_from_db()
            self.assertFalse(order.is_paid)
            retrieve.return_value['client_reference_id'] = order.order_number
            self.client.get(url, {'order': order.order_number, 'session_id': 'cs_1'})
            order.refresh_from_db()
            self.assertTrue(order.is_paid)
