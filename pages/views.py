from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.db.models import Count, Min
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext

from cart.shipping import shipping_zones_for_display
from shop.models import Category, Product
from shop.pagination import paginate
from accounts.ratelimit import rate_limit
from accounts.email_utils import send_contact_form_email
from .forms import ContactForm
from .hero import hero_pairs


def whatsapp_redirect(request):
    """Server-side redirect to WhatsApp.

    The frontend only ever links to this internal route, so the real wa.me URL
    and the business number stay out of the page source. The destination host is
    always wa.me (with our own number), so the user-supplied ``text``/``product``
    only controls the prefilled message — there is no open-redirect surface.

    Optional query params:
        text     -- prefilled message (overrides the default)
        product  -- product name; builds an "interested in ..." message
        share    -- if truthy, use the no-recipient share intent (wa.me/?text=)
    """
    text = request.GET.get('text', '').strip()
    product = request.GET.get('product', '').strip()
    if not text:
        if product:
            text = f"Hello, I'm interested in the {product}."
        else:
            text = settings.WHATSAPP_MESSAGE

    if request.GET.get('share'):
        target = f"https://wa.me/?text={quote(text)}"
    else:
        target = f"https://wa.me/{settings.WHATSAPP_NUMBER}?text={quote(text)}"
    return HttpResponseRedirect(target)

def home(request):
    products = Product.objects.active_listing()
    # Only products actually flagged as popular: no invented best sellers.
    best_sellers = products.filter(is_popular=True)[:4]
    categories = (Category.objects
                  .filter(products__is_active=True)
                  .annotate(product_count=Count('products'), min_price=Min('products__price_gnf'))
                  .order_by('-product_count'))[:2]
    for category in categories:
        category.cover = products.filter(
            category=category, images__order=0, images__image__iendswith='.png').first()

    # Full catalogue on Home too — paginated, same products as Shop.
    all_page, all_page_range = paginate(request, products)

    return render(request, 'pages/home.html', {
        'hero_pairs': hero_pairs(request),
        'categories': categories,
        'best_sellers': best_sellers,
        'shipping_zones': shipping_zones_for_display(),
        'all_products': all_page,
        'page_range': all_page_range,
    })

def about(request):
    return render(request, 'pages/about.html')


@rate_limit('contact', max_attempts=5, window_minutes=60)
def contact(request):
    if request.method == 'POST':
        form = ContactForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            send_contact_form_email(
                full_name=cd['full_name'],
                email=cd['email'],
                phone=cd.get('phone', ''),
                subject=cd['subject'],
                message=cd['message'],
                request=request,
            )
            # No Django auto-message. A clean, controlled confirmation is shown
            # on the page via ?sent=1 (handled in the template).
            return redirect(f"{reverse('contact')}?sent=1")
    else:
        form = ContactForm()

    from django.conf import settings
    digits = ''.join(ch for ch in settings.BUSINESS_PHONE if ch.isdigit())
    return render(request, 'pages/contact.html', {
        'form': form,
        'business_phone': settings.BUSINESS_PHONE,
        'business_email': settings.BUSINESS_EMAIL,
        'whatsapp_number': digits,
        'sent': request.GET.get('sent') == '1',
    })
def faq(request):
    faqs = [
        {'q': gettext('How long does shipping take?'),
         'a': gettext('Orders within Conakry are typically delivered within 1–2 business days. '
              'Deliveries elsewhere in Guinea take 2–5 business days. You’ll receive tracking details once your order ships.')},
        {'q': gettext('What payment methods do you accept?'),
         'a': gettext('We accept Orange Money, MTN Mobile Money, cash on delivery (where available) and bank transfer. '
              'All payment details are handled securely.')},
        {'q': gettext('What is your return & refund policy?'),
         'a': gettext('You can return unworn items in their original packaging within 7 days of delivery. '
              'Once we receive and inspect the item, your refund or exchange is processed promptly.')},
        {'q': gettext('Are your products authentic?'),
         'a': gettext('Yes — 100%. Every pair we sell is genuine and carefully sourced. We never sell replicas.')},
        {'q': gettext('How do I track my order?'),
         'a': gettext('After your order ships, we send you a tracking reference by email or WhatsApp. '
              'You can also reach our team any time for an update.')},
        {'q': gettext('How do I choose the right size?'),
         'a': gettext('Each product page lists available sizes (EU 38–48). If you’re between sizes or unsure, '
              'message us and we’ll help you find the best fit.')},
    ]
    return render(request, 'pages/faq.html', {'faqs': faqs})
def terms(request):   return render(request, 'pages/terms.html')
def privacy(request):
    from django.conf import settings
    return render(request, 'pages/privacy.html', {'BUSINESS_EMAIL': settings.BUSINESS_EMAIL})
def blog(request):    return render(request, 'pages/blog.html')
