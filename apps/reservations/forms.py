"""Reservation form with input validation and honeypot."""

from datetime import datetime

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

from apps.security.services import normalize_and_validate_contact

from .models import CafeTable


class ReservationForm(forms.Form):
    reservation_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    time_slot = forms.CharField(max_length=5)
    guest_count = forms.IntegerField(
        min_value=1,
        max_value=getattr(settings, "RESERVATION_MAX_PARTY_SIZE", 10),
        initial=2,
        widget=forms.NumberInput(attrs={"class": "form-input", "min": 1, "max": 10}),
    )
    seating_preference = forms.ChoiceField(
        choices=[("", "Any available seating")] + list(CafeTable.SeatingZone.choices),
        required=False,
        widget=forms.Select(attrs={"class": "form-input"}),
    )
    customer_name = forms.CharField(
        min_length=2,
        max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "Your name", "class": "form-input"}),
    )
    customer_contact = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "Phone number or email", "class": "form-input"}),
    )
    notes = forms.CharField(
        max_length=250,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Occasion or seating notes", "class": "form-input"}),
    )
    website = forms.CharField(max_length=100, required=False, widget=forms.HiddenInput())

    def clean_time_slot(self):
        raw = self.cleaned_data["time_slot"].strip()
        try:
            return datetime.strptime(raw, "%H:%M").time()
        except ValueError:
            raise forms.ValidationError("Invalid time slot format.")

    def clean_customer_contact(self):
        try:
            return normalize_and_validate_contact(self.cleaned_data["customer_contact"])
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages[0])

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Invalid submission.")
        return ""
