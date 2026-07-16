"""
Thin wrapper around the Stripe SDK.

Everything imports `stripe` lazily so the project never crashes if the library
isn't installed or the keys aren't set — `stripe_available()` gates the feature.
"""

import logging

from django.conf import settings
from django.urls import reverse

logger = logging.getLogger('cart')

# Stripe zero-decimal currencies (amounts are integers, NOT cents).
ZERO_DECIMAL = {
    'bif', 'clp', 'djf', 'gnf', 'jpy', 'kmf', 'krw', 'mga', 'pyg',
    'rwf', 'ugx', 'vnd', 'vuv', 'xaf', 'xof', 'xpf',
}


def stripe_available():
    """True only when keys are configured AND the SDK is importable."""
    if not getattr(settings, 'STRIPE_ENABLED', False):
        return False
    try:
        import stripe  # noqa: F401
        return True
    except Exception:
        return False


def _get_stripe():
    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


def to_stripe_amount(amount_gnf, currency):
    """Convert an order total (GNF Decimal) into Stripe's smallest unit."""
    currency = (currency or 'gnf').lower()
    if currency == 'gnf':
        return int(round(float(amount_gnf)))  # zero-decimal
    if currency in ZERO_DECIMAL:
        return int(round(float(amount_gnf)))
    # Non-GNF (e.g. usd): convert from GNF then express in cents.
    usd = float(amount_gnf) / float(getattr(settings, 'USD_TO_GNF', 9100) or 9100)
    return int(round(usd * 100))


def create_checkout_session(request, order, payment):
    """
    Create a Stripe Checkout Session for an order. Returns the session object.
    A single line item equal to the order total guarantees the amount charged
    matches order.total_gnf exactly (shipping/tax already included).
    """
    stripe = _get_stripe()
    currency = getattr(settings, 'STRIPE_CURRENCY', 'gnf').lower()
    amount = to_stripe_amount(order.total_gnf, currency)

    success_url = (
        request.build_absolute_uri(reverse('stripe_success'))
        + f'?order={order.order_number}&session_id={{CHECKOUT_SESSION_ID}}'
    )
    cancel_url = (
        request.build_absolute_uri(reverse('stripe_cancel'))
        + f'?order={order.order_number}'
    )

    session = stripe.checkout.Session.create(
        mode='payment',
        payment_method_types=['card'],
        line_items=[{
            'quantity': 1,
            'price_data': {
                'currency': currency,
                'unit_amount': amount,
                'product_data': {
                    'name': f'{settings.BUSINESS_NAME} — Commande {order.order_number}',
                    'description': f'{order.total_items} article(s)',
                },
            },
        }],
        customer_email=order.email or None,
        client_reference_id=order.order_number,
        metadata={'order_number': order.order_number, 'payment_id': str(payment.id)},
        success_url=success_url,
        cancel_url=cancel_url,
    )
    return session


def construct_webhook_event(payload, sig_header):
    """Verify a webhook signature and return the Stripe Event (raises on failure)."""
    stripe = _get_stripe()
    return stripe.Webhook.construct_event(
        payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
    )


def retrieve_session(session_id):
    stripe = _get_stripe()
    return stripe.checkout.Session.retrieve(session_id)
