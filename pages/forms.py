from django import forms
from django.utils.translation import gettext_lazy as _

_INPUT = "field"


class ContactForm(forms.Form):
    full_name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={'class': _INPUT, 'placeholder': _('Your name')}),
        error_messages={'required': _('Please enter your name.')},
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={'class': _INPUT, 'placeholder': _('you@example.com')}),
        error_messages={
            'required': _('Please enter your email address.'),
            'invalid': _('Please enter a valid email address.'),
        },
    )
    phone = forms.CharField(
        required=False,
        max_length=30,
        widget=forms.TextInput(attrs={'class': _INPUT, 'placeholder': _('Phone (optional)')}),
    )
    subject = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'class': _INPUT, 'placeholder': _('How can we help?')}),
        error_messages={'required': _('Please add a subject.')},
    )
    message = forms.CharField(
        widget=forms.Textarea(attrs={'class': _INPUT, 'rows': 5, 'placeholder': _('Your message')}),
        error_messages={'required': _('Please write your message.')},
    )

    def clean_message(self):
        message = self.cleaned_data.get('message', '').strip()
        if len(message) < 10:
            raise forms.ValidationError(_('Please provide a little more detail (at least 10 characters).'))
        return message
