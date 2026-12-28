import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Order(models.Model):
    """A persisted customer order, created at checkout."""

    STATUS_CHOICES = [
        ('pending', _('Pending')),
        ('confirmed', _('Confirmed')),
        ('processing', _('Processing')),
        ('shipped', _('Shipped')),
        ('delivered', _('Delivered')),
        ('cancelled', _('Cancelled')),
    ]
    PAYMENT_CHOICES = [
        ('mobile_money', 'Mobile Money'),
        ('card', _('Credit/Debit Card')),
        ('cod', _('Cash on Delivery')),
        ('stripe', 'Stripe (carte bancaire)'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order_number = models.CharField(max_length=20, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='orders',
    )

    # Customer information
    full_name = models.CharField(max_length=255)
    phone = models.CharField(max_length=30)
    email = models.EmailField()

    # Shipping address
    city = models.CharField(max_length=120)
    district = models.CharField(max_length=120, blank=True)
    address = models.TextField()
    shipping_zone = models.CharField(max_length=20, default='conakry', blank=True)

    payment_method = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default='cod')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')

    # Payment status (set True once a Stripe payment succeeds; COD stays False).
    is_paid = models.BooleanField(default=False)
    paid_at = models.DateTimeField(null=True, blank=True)

    # Money (GNF)
    subtotal_gnf = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shipping_gnf = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_gnf = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_gnf = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['created_at']),
            models.Index(fields=['order_number']),
        ]

    def __str__(self):
        return f"{self.order_number} — {self.full_name}"

    def save(self, *args, **kwargs):
        if not self.order_number:
            self.order_number = f"TEE-{uuid.uuid4().hex[:12].upper()}"
        super().save(*args, **kwargs)

    @property
    def total_items(self):
        return sum(i.quantity for i in self.items.all())

    @property
    def shipping_zone_label(self):
        from django.conf import settings
        zone = settings.SHIPPING_ZONES.get(self.shipping_zone or '')
        return zone['label'] if zone else (self.shipping_zone or '—')

    @property
    def status_color(self):
        return {
            'pending': '#d97706', 'confirmed': '#2563eb', 'processing': '#7c3aed',
            'shipped': '#0891b2', 'delivered': '#16a34a', 'cancelled': '#dc2626',
        }.get(self.status, '#6b7280')


class OrderItem(models.Model):
    """A single product+size line within an order (snapshot at purchase time)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(
        'shop.Product', on_delete=models.SET_NULL, null=True, blank=True, related_name='order_items',
    )
    product_name = models.CharField(max_length=255)
    size = models.CharField(max_length=10)
    quantity = models.PositiveIntegerField(default=1)
    unit_price_gnf = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    subtotal_gnf = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        ordering = ['product_name', 'size']

    def __str__(self):
        return f"{self.product_name} (size {self.size}) × {self.quantity}"

    def save(self, *args, **kwargs):
        self.subtotal_gnf = (self.unit_price_gnf or Decimal('0')) * self.quantity
        super().save(*args, **kwargs)


class Payment(models.Model):
    """A payment attempt/transaction for an order (Stripe Checkout)."""

    STATUS_CHOICES = [
        ('pending', 'En attente'),
        ('paid', 'Payé'),
        ('failed', 'Échoué'),
        ('cancelled', 'Annulé'),
        ('refunded', 'Remboursé'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='payments')
    provider = models.CharField(max_length=20, default='stripe')
    stripe_session_id = models.CharField(max_length=255, blank=True, db_index=True)
    stripe_payment_intent = models.CharField(max_length=255, blank=True, db_index=True)
    transaction_id = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=10, default='gnf')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['created_at']),
        ]

    def __str__(self):
        return f"{self.provider} {self.get_status_display()} — {self.order.order_number}"

    @property
    def status_color(self):
        return {
            'pending': '#d97706', 'paid': '#16a34a', 'failed': '#dc2626',
            'cancelled': '#6b7280', 'refunded': '#7c3aed',
        }.get(self.status, '#6b7280')
