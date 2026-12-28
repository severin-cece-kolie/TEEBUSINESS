import logging
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from accounts.ratelimit import rate_limit
from shop.models import Product, ProductSize
from . import stripe_service
from .shipping import shipping_for_zone, shipping_zones_for_display
from .models import Order, OrderItem, Payment

logger = logging.getLogger('cart')


def _restore_order_stock(order):
    """Re-credit the stock that was deducted when the order was created."""
    for item in order.items.all():
        if item.product_id:
            ProductSize.objects.filter(product_id=item.product_id, size=item.size).update(
                quantity=F('quantity') + item.quantity)


def _finalize_paid_order(order, payment=None, intent_id='', txn_id=''):
    """Mark an order paid + confirmed and send the confirmation email. Idempotent."""
    if order.is_paid:
        return False
    from accounts.email_utils import send_order_confirmation_email
    order.is_paid = True
    order.paid_at = timezone.now()
    if order.status == 'pending':
        order.status = 'confirmed'
    order.save(update_fields=['is_paid', 'paid_at', 'status', 'updated_at'])
    if payment is not None:
        payment.status = 'paid'
        if intent_id:
            payment.stripe_payment_intent = intent_id
        payment.transaction_id = txn_id or intent_id or payment.transaction_id
        payment.save()
    try:
        send_order_confirmation_email(order)
    except Exception:
        logger.exception('Confirmation email failed for %s', order.order_number)
    return True


def _cancel_unpaid_order(order, payment_status='cancelled'):
    """Release held stock + cancel a still-pending, unpaid order. Idempotent."""
    if order.is_paid or order.status != 'pending':
        return
    _restore_order_stock(order)
    order.status = 'cancelled'
    order.save(update_fields=['status', 'updated_at'])
    order.payments.filter(status='pending').update(status=payment_status)


def _checkout_totals(subtotal, zone=None):
    """Return (shipping, tax, total) as Decimals from a GNF subtotal + zone."""
    subtotal = Decimal(str(subtotal))
    if zone is None:
        zone = settings.SHIPPING_DEFAULT_ZONE
    shipping = Decimal('0') if subtotal <= 0 else shipping_for_zone(zone)
    tax = (subtotal * Decimal(str(settings.TAX_RATE_PERCENT)) / Decimal('100')).quantize(
        Decimal('1'), rounding=ROUND_HALF_UP)
    total = subtotal + shipping + tax
    return shipping, tax, total


def _currency_js(request):
    """Current-currency rate/symbol/decimals so the checkout JS can reformat live."""
    from shop.templatetags.currency_tags import CURRENCY_RATES, CURRENCY_FORMATS
    cur = request.session.get('currency', 'GNF')
    symbol, precision = CURRENCY_FORMATS.get(cur, CURRENCY_FORMATS['GNF'])
    return {
        'rate': float(CURRENCY_RATES.get(cur, 1)),
        'symbol': symbol,
        'symbol_after': cur != 'USD',
        'decimals': max(0, -precision.as_tuple().exponent),
    }


# ─────────────────────────────────────────────────────────────
# Session cart structure
#   request.session['cart'] = { "<product_id>:<size>": <quantity>, ... }
# Each product+size is its own line — sizes are never merged.
# ─────────────────────────────────────────────────────────────

def _make_key(product_id, size):
    return f"{product_id}:{size}"


def _split_key(key):
    pid, _, size = key.partition(':')
    return pid, size


def _build_cart(request):
    """
    Return (groups, total_gnf, total_qty).

    groups: list of dicts grouped by product, each:
        {'product', 'lines': [{'key','size','qty','available','status',
                                'unit_price','subtotal'}], 'product_subtotal'}
    """
    cart = request.session.get('cart', {})
    grouped = {}
    total_gnf = 0.0
    total_qty = 0

    for key, qty in cart.items():
        pid, size = _split_key(key)
        product = Product.objects.filter(id=pid, is_active=True).prefetch_related('images').first()
        if product is None:
            continue
        size_obj = ProductSize.objects.filter(product_id=pid, size=size).first()
        available = size_obj.quantity if size_obj else 0
        status = size_obj.stock_status if size_obj else 'out_of_stock'

        try:
            quantity = max(1, int(qty))
        except (TypeError, ValueError):
            continue

        unit_price = float(product.discounted_price)
        subtotal = unit_price * quantity
        total_gnf += subtotal
        total_qty += quantity

        group = grouped.setdefault(product.id, {
            'product': product, 'lines': [], 'product_subtotal': 0.0,
        })
        group['lines'].append({
            'key': key,
            'size': size,
            'qty': quantity,
            'available': available,
            'status': status,
            'over_stock': quantity > available,
            'unit_price': unit_price,
            'subtotal': subtotal,
        })
        group['product_subtotal'] += subtotal

    # Stable ordering: product name, then size.
    groups = sorted(grouped.values(), key=lambda g: g['product'].name)
    for g in groups:
        g['lines'].sort(key=lambda l: l['size'])
    return groups, total_gnf, total_qty


def cart(request):
    groups, total_gnf, total_qty = _build_cart(request)
    return render(request, 'cart/cart.html', {
        'groups': groups, 'total_gnf': total_gnf, 'total_qty': total_qty,
        'shipping_zones': shipping_zones_for_display(),
    })


def add_to_cart(request, product_id):
    """Add one or more sizes of a product in a single submission."""
    product = get_object_or_404(Product, id=product_id, is_active=True)
    if request.method != 'POST':
        return redirect('product_detail', slug=product.slug)

    cart = request.session.get('cart', {})
    sizes = {s.size: s for s in product.sizes.all()}

    # Build the requested {size: qty} map. Two input styles are supported:
    #   - single size:  POST 'size' + 'quantity'   (product page pills)
    #   - bulk:          POST 'qty_<size>' per size (multi-size form)
    requested = {}
    if request.POST.get('size'):
        try:
            requested[request.POST['size']] = int(request.POST.get('quantity', 1))
        except (TypeError, ValueError):
            requested[request.POST['size']] = 1
    else:
        for size in sizes:
            try:
                requested[size] = int(request.POST.get(f'qty_{size}', '0'))
            except (TypeError, ValueError):
                requested[size] = 0

    added = 0
    capped = False
    for size, want in requested.items():
        size_obj = sizes.get(size)
        if size_obj is None or want <= 0:
            continue
        if size_obj.quantity <= 0:
            continue  # out of stock — skip silently

        key = _make_key(product.id, size)
        current = int(cart.get(key, 0))
        new_qty = current + want
        if new_qty > size_obj.quantity:
            new_qty = size_obj.quantity
            capped = True
        cart[key] = new_qty
        added += (new_qty - current)

    request.session['cart'] = cart
    request.session.modified = True

    cart_count = sum(int(v) for v in cart.values())

    if added > 0:
        msg = f'{added} article{"s" if added != 1 else ""} ajouté{"s" if added != 1 else ""} au panier.'
        if capped:
            msg += ' Certaines quantités ont été limitées par le stock disponible.'
        ok = True
    else:
        msg = 'Veuillez choisir au moins une taille en stock.'
        ok = False

    # AJAX (Fetch) → JSON for the toast + bell counter. No Django banner message
    # is created on this path, so the green banner no longer appears for adds.
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': ok, 'added': added, 'capped': capped,
                             'message': msg, 'cart_count': cart_count})

    # No-JS fallback: preserve the original Django-messages + redirect behaviour.
    (messages.success if ok else messages.error)(request, msg)
    return redirect('cart')


def update_cart(request):
    """Update the quantity of a single product+size line."""
    if request.method != 'POST':
        return redirect('cart')

    key = request.POST.get('key', '')
    cart = request.session.get('cart', {})
    if key not in cart:
        return redirect('cart')

    try:
        qty = int(request.POST.get('qty', 1))
    except (TypeError, ValueError):
        qty = 1

    if qty <= 0:
        cart.pop(key, None)
        messages.success(request, 'Article retiré du panier.')
    else:
        pid, size = _split_key(key)
        size_obj = ProductSize.objects.filter(product_id=pid, size=size).first()
        available = size_obj.quantity if size_obj else 0
        if available <= 0:
            cart.pop(key, None)
            messages.error(request, 'Cette taille est en rupture de stock et a été retirée.')
        else:
            if qty > available:
                qty = available
                messages.success(request, f'Il ne reste que {available} unité(s) de cette taille — quantité ajustée.')
            cart[key] = qty

    request.session['cart'] = cart
    request.session.modified = True
    return redirect('cart')


def remove_from_cart(request):
    """Remove a single product+size line."""
    if request.method != 'POST':
        return redirect('cart')
    key = request.POST.get('key', '')
    cart = request.session.get('cart', {})
    if key in cart:
        del cart[key]
        request.session['cart'] = cart
        request.session.modified = True
        messages.success(request, 'Article retiré du panier.')
    return redirect('cart')


def checkout(request):
    groups, total_gnf, total_qty = _build_cart(request)
    if not groups:
        messages.error(request, 'Votre panier est vide.')
        return redirect('cart')

    default_zone = settings.SHIPPING_DEFAULT_ZONE
    shipping, tax, total = _checkout_totals(total_gnf, default_zone)
    user = request.user if request.user.is_authenticated else None
    prefill = {
        'full_name': (user.get_full_name() if user else '') or (user.first_name if user else ''),
        'phone': getattr(user, 'phone_number', '') or '' if user else '',
        'email': user.email if user else '',
        'city': getattr(user, 'city', '') if user else '',
        'address': getattr(user, 'address', '') if user else '',
    }
    stripe_on = stripe_service.stripe_available()
    payment_choices = [(v, l) for v, l in Order.PAYMENT_CHOICES if v != 'stripe' or stripe_on]
    return render(request, 'cart/checkout.html', {
        'groups': groups, 'subtotal_gnf': total_gnf, 'total_qty': total_qty,
        'shipping_gnf': shipping, 'tax_gnf': tax, 'total_gnf': total,
        'tax_rate': settings.TAX_RATE_PERCENT, 'prefill': prefill,
        'payment_choices': payment_choices,
        'stripe_enabled': stripe_on,
        'shipping_zones': shipping_zones_for_display(),
        'default_zone': default_zone,
        'currency_js': _currency_js(request),
    })


@rate_limit('place_order', max_attempts=20, window_minutes=60)
@transaction.atomic
def place_order(request):
    """Validate input + stock, create the Order, deduct stock, clear the cart."""
    if request.method != 'POST':
        return redirect('checkout')

    cart = request.session.get('cart', {})
    if not cart:
        messages.error(request, 'Votre panier est vide.')
        return redirect('cart')

    # --- Customer / shipping fields ---
    fields = {k: request.POST.get(k, '').strip() for k in
              ('full_name', 'phone', 'email', 'city', 'district', 'address', 'payment_method')}
    required = ['full_name', 'phone', 'email', 'city', 'address']
    missing = [f for f in required if not fields[f]]
    try:
        validate_email(fields['email'])
        email_ok = True
    except ValidationError:
        email_ok = False
    too_long = any(
        len(fields[name]) > (Order._meta.get_field(name).max_length or 1000)
        for name in ('full_name', 'phone', 'email', 'city', 'district', 'address')
    )
    if missing or not email_ok or too_long:
        messages.error(request, 'Veuillez remplir tous les champs obligatoires avec un email valide.')
        return redirect('checkout')
    allowed_payments = {
        value for value, _label in Order.PAYMENT_CHOICES
        if value != 'stripe' or stripe_service.stripe_available()
    }
    if fields['payment_method'] not in allowed_payments:
        fields['payment_method'] = 'cod'

    # --- Delivery zone (authoritative shipping price is computed server-side) ---
    zone = request.POST.get('shipping_zone', '').strip()
    if zone not in settings.SHIPPING_ZONES:
        zone = settings.SHIPPING_DEFAULT_ZONE

    # --- Validate stock (lock rows) and build line snapshots ---
    line_rows = []
    subtotal = Decimal('0')
    for key, qty in cart.items():
        pid, size = _split_key(key)
        try:
            quantity = max(1, int(qty))
        except (TypeError, ValueError):
            continue

        size_obj = (
            ProductSize.objects.select_for_update()
            .select_related('product')
            .filter(product_id=pid, size=size, product__is_active=True)
            .first()
        )
        if size_obj is None:
            messages.error(request, "Un produit de votre panier n'est plus disponible. Veuillez vérifier votre panier.")
            return redirect('cart')
        if quantity > size_obj.quantity:
            messages.error(request, f'Il ne reste que {size_obj.quantity} unité(s) de {size_obj.product.name} (taille {size}). Veuillez ajuster votre panier.')
            return redirect('cart')

        unit_price = Decimal(str(size_obj.product.discounted_price)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        line_rows.append({
            'product': size_obj.product, 'name': size_obj.product.name,
            'size': size, 'qty': quantity, 'unit_price': unit_price,
            'subtotal': unit_price * quantity,
        })
        subtotal += unit_price * quantity

    shipping, tax, total = _checkout_totals(subtotal, zone)

    # --- Create the order ---
    order = Order.objects.create(
        user=request.user if request.user.is_authenticated else None,
        full_name=fields['full_name'], phone=fields['phone'], email=fields['email'],
        city=fields['city'], district=fields['district'], address=fields['address'],
        shipping_zone=zone,
        payment_method=fields['payment_method'], status='pending',
        subtotal_gnf=subtotal, shipping_gnf=shipping, tax_gnf=tax, total_gnf=total,
    )
    for row in line_rows:
        OrderItem.objects.create(
            order=order, product=row['product'], product_name=row['name'],
            size=row['size'], quantity=row['qty'], unit_price_gnf=row['unit_price'],
        )
        ProductSize.objects.filter(product=row['product'], size=row['size']).update(
            quantity=F('quantity') - row['qty'])

    # --- Payment routing ---
    if order.payment_method == 'stripe' and stripe_service.stripe_available():
        payment = Payment.objects.create(
            order=order, provider='stripe', amount=order.total_gnf,
            currency=getattr(settings, 'STRIPE_CURRENCY', 'gnf'), status='pending',
        )
        try:
            session = stripe_service.create_checkout_session(request, order, payment)
        except Exception as exc:
            logger.exception('Stripe session creation failed for %s', order.order_number)
            _restore_order_stock(order)
            order.status = 'cancelled'
            order.save(update_fields=['status', 'updated_at'])
            payment.status = 'failed'
            payment.error_message = str(exc)[:500]
            payment.save(update_fields=['status', 'error_message', 'updated_at'])
            messages.error(request, "Le paiement n'a pas pu être initialisé. Réessayez ou choisissez un autre mode de paiement.")
            return redirect('checkout')
        payment.stripe_session_id = session.id
        payment.save(update_fields=['stripe_session_id', 'updated_at'])
        # Keep the cart until payment succeeds so the visitor can retry on cancel.
        return redirect(session.url)

    # --- Non-Stripe (COD / mobile money / card): the order is final now ---
    request.session['cart'] = {}
    request.session.modified = True
    try:
        from accounts.email_utils import send_order_confirmation_email
        send_order_confirmation_email(order, request)
    except Exception:
        logger.exception('Order confirmation email failed for %s', order.order_number)
    return redirect('order_confirmation', order_number=order.order_number)


def order_confirmation(request, order_number):
    order = get_object_or_404(Order.objects.prefetch_related('items'), order_number=order_number)
    return render(request, 'cart/order_complete.html', {'order': order})


def order_invoice(request, order_number):
    order = get_object_or_404(Order.objects.prefetch_related('items'), order_number=order_number)
    return render(request, 'cart/invoice.html', {'order': order})


# ─────────────────────────────────────────────────────────────
# Stripe Checkout — return URLs + webhook
# ─────────────────────────────────────────────────────────────

def stripe_success(request):
    """Return URL after a successful Stripe payment. Confirms server-side
    (idempotent with the webhook), clears the cart, shows the confirmation."""
    order = Order.objects.filter(order_number=request.GET.get('order', '')).first()
    if order is None:
        messages.error(request, 'Commande introuvable.')
        return redirect('cart')

    session_id = request.GET.get('session_id', '')
    if not order.is_paid and session_id and stripe_service.stripe_available():
        try:
            session = stripe_service.retrieve_session(session_id)
            # The session must belong to THIS order: otherwise the id of one
            # paid (cheap) session could be replayed to mark another order paid.
            belongs = session.get('client_reference_id') == order.order_number
            if belongs and session.get('payment_status') == 'paid':
                payment = order.payments.filter(stripe_session_id=session_id).first() \
                    or order.payments.first()
                intent = session.get('payment_intent') or ''
                with transaction.atomic():
                    _finalize_paid_order(order, payment, intent_id=intent, txn_id=intent)
        except Exception:
            logger.exception('Stripe success confirmation failed for %s', order.order_number)

    request.session['cart'] = {}
    request.session.modified = True
    return redirect('order_confirmation', order_number=order.order_number)


def stripe_cancel(request):
    """Return URL when the customer cancels on Stripe. Releases held stock."""
    order = Order.objects.filter(order_number=request.GET.get('order', '')).first()
    if order is not None:
        with transaction.atomic():
            _cancel_unpaid_order(order, payment_status='cancelled')
    messages.info(request, 'Paiement annulé. Votre panier est conservé, vous pouvez réessayer.')
    return redirect('cart')


def _order_from_stripe_obj(obj):
    meta = obj.get('metadata') or {}
    number = meta.get('order_number') or obj.get('client_reference_id')
    if number:
        return Order.objects.filter(order_number=number).first()
    oid = obj.get('id') or ''
    pay = (Payment.objects.filter(stripe_session_id=oid).first()
           or Payment.objects.filter(stripe_payment_intent=oid).first())
    return pay.order if pay else None


@csrf_exempt
def stripe_webhook(request):
    """Verified Stripe webhook endpoint. Idempotent; always 200 once accepted."""
    if request.method != 'POST':
        return HttpResponse(status=405)
    sig = request.META.get('HTTP_STRIPE_SIGNATURE', '')
    try:
        event = stripe_service.construct_webhook_event(request.body, sig)
    except Exception as exc:
        logger.warning('Stripe webhook signature verification failed: %s', exc)
        return HttpResponse(status=400)

    etype = event['type']
    obj = event['data']['object']
    try:
        order = _order_from_stripe_obj(obj)
        if order is None:
            return HttpResponse(status=200)

        if etype in ('checkout.session.completed', 'payment_intent.succeeded'):
            paid = obj.get('payment_status') in ('paid', None)  # intents have no payment_status
            if paid:
                payment = (order.payments.filter(stripe_session_id=obj.get('id')).first()
                           or order.payments.first())
                intent = obj.get('payment_intent') or (obj.get('id') if etype.startswith('payment_intent') else '')
                with transaction.atomic():
                    _finalize_paid_order(order, payment, intent_id=intent or '', txn_id=intent or '')
        elif etype in ('payment_intent.payment_failed', 'checkout.session.expired'):
            with transaction.atomic():
                _cancel_unpaid_order(order, payment_status='failed')
    except Exception:
        logger.exception('Stripe webhook handler error for event %s', etype)
        # Ack anyway so Stripe doesn't hammer us; the failure is logged.
    return HttpResponse(status=200)
