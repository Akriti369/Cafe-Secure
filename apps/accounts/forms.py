"""Forms for staff authentication and MFA verification."""

from django import forms


class StaffLoginForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "username", "class": "form-input"}),
    )
    password = forms.CharField(
        max_length=128,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "class": "form-input"}),
    )


class MfaVerifyForm(forms.Form):
    code = forms.CharField(
        min_length=6,
        max_length=8,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "one-time-code",
                "inputmode": "numeric",
                "placeholder": "6-digit authenticator code",
                "class": "form-input",
            }
        ),
    )


class MfaReenrollForm(MfaVerifyForm):
    current_password = forms.CharField(
        max_length=128,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "placeholder": "Confirm your current password",
                "class": "form-input",
            }
        ),
    )
