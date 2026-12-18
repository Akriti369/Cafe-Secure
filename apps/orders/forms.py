"""Guest checkout form with minimal data collection and honeypot."""

from django import forms
from django.core.exceptions import ValidationError

from apps.security.services import normalize_and_validate_contact

from .coupons import CouponError, resolve_coupon
from .models import Order


class CheckoutForm(forms.Form):
    customer_name = forms.CharField(
        max_length=100,
        min_length=2,
        widget=forms.TextInput(attrs={"placeholder": "Your full name", "class": "form-input"}),
    )
    customer_contact = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "Phone number or email", "class": "form-input"}),
    )
    order_type = forms.ChoiceField(
        choices=Order.OrderType.choices,
        widget=forms.RadioSelect(),
    )
    payment_method = forms.ChoiceField(
        choices=Order.PaymentMethod.choices,
        widget=forms.RadioSelect(),
    )
    special_instructions = forms.CharField(
        max_length=250,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Optional notes (e.g. extra hot)", "class": "form-input"}),
    )
    coupon_code = forms.CharField(
        max_length=24,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Optional promo code",
                "class": "form-input",
                "autocomplete": "off",
                "autocapitalize": "characters",
            }
        ),
    )
    idempotency_key = forms.CharField(max_length=64, required=False, widget=forms.HiddenInput())
    # Honeypot field (must remain empty)
    website = forms.CharField(max_length=100, required=False, widget=forms.HiddenInput())

    def clean_customer_contact(self):
        try:
            return normalize_and_validate_contact(self.cleaned_data["customer_contact"])
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages[0])

    def clean_coupon_code(self):
        raw = (self.cleaned_data.get("coupon_code") or "").strip().upper()
        if not raw:
            return ""
        try:
            canonical_code, _ = resolve_coupon(raw)
            return canonical_code
        except CouponError as exc:
            raise forms.ValidationError(str(exc))

    def clean_website(self):
        val = self.cleaned_data.get("website", "")
        if val:
            raise forms.ValidationError("Invalid submission.")
        return val
