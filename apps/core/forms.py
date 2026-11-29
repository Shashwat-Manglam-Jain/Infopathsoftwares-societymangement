from django import forms

from .models import JointAccountHolder

_tw = 'w-full rounded-lg border-gray-300 shadow-sm focus:border-primary-500 focus:ring-primary-500 text-sm'


class JointAccountHolderForm(forms.ModelForm):
    class Meta:
        model = JointAccountHolder
        fields = ['name', 'address', 'city', 'phone', 'pincode']
        widgets = {
            'name': forms.TextInput(attrs={'class': _tw, 'placeholder': 'Full name'}),
            'address': forms.Textarea(attrs={'class': _tw, 'rows': 2, 'placeholder': 'Address'}),
            'city': forms.TextInput(attrs={'class': _tw, 'placeholder': 'City'}),
            'phone': forms.TextInput(attrs={'class': _tw, 'placeholder': 'Phone number'}),
            'pincode': forms.TextInput(attrs={'class': _tw, 'placeholder': 'Pincode'}),
        }


