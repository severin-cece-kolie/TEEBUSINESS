import json
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts.utils import generate_otp, get_client_ip
from communication.models import NewsletterSubscriber

User = get_user_model()
PASSWORD = 'Correct-Horse-42'


@override_settings(SECURE_SSL_REDIRECT=False)
class SecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser('boss', 'boss@example.com', PASSWORD)

    def post_json(self, name, payload):
        return self.client.post(reverse(name), json.dumps(payload), content_type='application/json')

    def test_community_signup_never_opens_a_session(self):
        for email in ('boss@example.com', 'new@example.com'):
            response = self.post_json('community_signup', {'email': email, 'full_name': 'X'})
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('_auth_user_id', self.client.session)
        self.assertFalse(User.objects.filter(email='new@example.com').exists())
        self.assertTrue(NewsletterSubscriber.objects.filter(email='new@example.com').exists())

    def test_community_signup_does_not_reveal_known_addresses(self):
        first = self.post_json('community_signup', {'email': 'a@example.com'})
        again = self.post_json('community_signup', {'email': 'a@example.com'})
        self.assertEqual(first.json(), again.json())

    def test_malformed_json_is_rejected_cleanly(self):
        for name in ('community_signup', 'newsletter_subscribe'):
            self.assertEqual(self.post_json(name, ['x']).status_code, 400)

    def test_otp_does_not_log_into_an_existing_active_account(self):
        otp = generate_otp(self.admin)
        response = self.client.post(reverse('verify_otp', args=[self.admin.pk]), {'otp_code': otp.code})
        self.assertRedirects(response, reverse('login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_otp_activates_a_fresh_registration(self):
        user = User.objects.create_user('n@example.com', 'n@example.com', PASSWORD, is_active=False)
        otp = generate_otp(user)
        response = self.client.post(reverse('verify_otp', args=[user.pk]), {'otp_code': otp.code})
        self.assertRedirects(response, reverse('dashboard'))

    def test_otp_guessing_is_capped_across_new_codes(self):
        url = reverse('verify_otp', args=[self.admin.pk])
        statuses = []
        for _ in range(11):
            generate_otp(self.admin)
            statuses.append(self.client.post(url, {'otp_code': 'abcdef'}).status_code)
        self.assertEqual(statuses[-1], 429)
        self.assertNotIn(429, statuses[:-1])

    def test_admin_login_is_throttled(self):
        url = reverse('admin:login')
        for _ in range(10):
            self.client.post(url, {'username': 'boss', 'password': 'nope'})
        response = self.client.post(url, {'username': 'boss', 'password': PASSWORD})
        self.assertEqual(response.status_code, 429)

    def test_admin_login_still_works(self):
        self.client.post(reverse('admin:login'), {'username': 'boss', 'password': PASSWORD})
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)

    def test_client_ip_ignores_spoofed_hops(self):
        request = RequestFactory().get(
            '/', HTTP_X_FORWARDED_FOR='1.1.1.1, 203.0.113.9', HTTP_CF_CONNECTING_IP='6.6.6.6')
        self.assertEqual(get_client_ip(request), '203.0.113.9')
        with override_settings(CLIENT_IP_HEADER='HTTP_CF_CONNECTING_IP'):
            self.assertEqual(get_client_ip(request), '6.6.6.6')
        request = RequestFactory().get('/', HTTP_X_FORWARDED_FOR='<script>')
        self.assertEqual(get_client_ip(request), '127.0.0.1')

    def test_csp_has_no_third_party_script_host(self):
        csp = self.client.get(reverse('home'))['Content-Security-Policy']
        self.assertIn("script-src 'self' 'unsafe-inline' 'unsafe-eval';", csp)
        self.assertNotIn('jsdelivr', csp)

    def test_password_reset_sends_link(self):
        with override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            self.client.post(reverse('password_reset'), {'email': 'boss@example.com'})
        self.assertEqual(len(mail.outbox), 1)
