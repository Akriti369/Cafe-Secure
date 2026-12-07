"""Guest checkout form with minimal data collection and honeypot."""

import re

from django import forms

from .models import Order

_PHONE_OR_EMAIL_RE = re.compile(r"^(\+?[0-9\-\s]{8,15}|[^@\s]+@[^@\s]+\.[^@\s]+)$")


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
    idempotency_key = forms.CharField(max_length=64, required=False, widget=forms.HiddenInput())
    # Honeypot field (must remain empty)
    website = forms.CharField(max_length=100, required=False, widget=forms.HiddenInput())

    def clean_customer_contact(self):
        val = self.cleaned_data["customer_contact"].strip()
        if not _PHONE_OR_EMAIL_RE.match(val):
            raise forms.ValidationError("Enter a valid phone number or email address.")
        return val

    def clean_website(self):
        val = self.cleaned_data.get("website", "")
        if val:
            raise forms.ValidationError("Invalid submission.")
        return val
