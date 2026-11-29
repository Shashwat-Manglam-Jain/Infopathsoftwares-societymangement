from django import forms

from .models import DescriptionMaster, JointAccountHolder, SetupMaster, StandardSetup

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


class StandardSetupForm(forms.ModelForm):
    class Meta:
        model = StandardSetup
        fields = [
            'share_rate',
            'penal_interest_code',
            'cash_balance_code',
            'penal_interest_rate',
            'penal_charge_after_days',
            'penal_on_balance',
            'depreciation_fund_code',
            'depreciation_account_code',
            'profit_provision_code',
            'nominal_member_code',
            'nominal_member_fees',
            'max_guarantees_per_person',
            'taran_loan_code',
            'slip_printing_message',
        ]
        widgets = {
            'share_rate': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'penal_interest_code': forms.TextInput(attrs={'class': _tw}),
            'cash_balance_code': forms.TextInput(attrs={'class': _tw}),
            'penal_interest_rate': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'penal_charge_after_days': forms.NumberInput(attrs={'class': _tw}),
            'penal_on_balance': forms.CheckboxInput(
                attrs={'class': 'rounded border-gray-300 text-primary-600 focus:ring-primary-500'}
            ),
            'depreciation_fund_code': forms.TextInput(attrs={'class': _tw}),
            'depreciation_account_code': forms.TextInput(attrs={'class': _tw}),
            'profit_provision_code': forms.TextInput(attrs={'class': _tw}),
            'nominal_member_code': forms.TextInput(attrs={'class': _tw}),
            'nominal_member_fees': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'max_guarantees_per_person': forms.NumberInput(attrs={'class': _tw}),
            'taran_loan_code': forms.TextInput(attrs={'class': _tw}),
            'slip_printing_message': forms.TextInput(attrs={'class': _tw}),
        }


class SetupMasterForm(forms.ModelForm):
    class Meta:
        model = SetupMaster
        fields = [
            'shares_code',
            'shares_amount',
            'admin_fee_code',
            'admin_fee_amount',
            'misc_code',
            'misc_amount',
            'building_fund_code',
            'building_fund_amount',
            'social_welfare_code',
            'social_welfare_amount',
            'computer_fund_code',
            'computer_fund_amount',
        ]
        widgets = {
            'shares_code': forms.TextInput(attrs={'class': _tw}),
            'shares_amount': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'admin_fee_code': forms.TextInput(attrs={'class': _tw}),
            'admin_fee_amount': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'misc_code': forms.TextInput(attrs={'class': _tw}),
            'misc_amount': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'building_fund_code': forms.TextInput(attrs={'class': _tw}),
            'building_fund_amount': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'social_welfare_code': forms.TextInput(attrs={'class': _tw}),
            'social_welfare_amount': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
            'computer_fund_code': forms.TextInput(attrs={'class': _tw}),
            'computer_fund_amount': forms.NumberInput(attrs={'class': _tw, 'step': '0.01'}),
        }


class DescriptionMasterForm(forms.ModelForm):
    class Meta:
        model = DescriptionMaster
        fields = [
            'account_head_code',
            'account_head_name',
            'transaction_description',
        ]
        widgets = {
            'account_head_code': forms.TextInput(attrs={'class': _tw}),
            'account_head_name': forms.TextInput(attrs={'class': _tw}),
            'transaction_description': forms.TextInput(attrs={'class': _tw}),
        }
