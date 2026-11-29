from decimal import Decimal

from django import forms

from apps.accounting.models import ChartOfAccounts, InterestMaster

tw = 'w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-primary-500 focus:ring-primary-500'


class ChartOfAccountsForm(forms.ModelForm):
    class Meta:
        model = ChartOfAccounts
        fields = [
            'name',
            'head_name_regional',
            'account_group',
            'parent',
            'opening_balance',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': tw}),
            'head_name_regional': forms.TextInput(attrs={'class': tw}),
            'account_group': forms.Select(attrs={'class': tw}),
            'parent': forms.Select(attrs={'class': 'searchable ' + tw}),
            'opening_balance': forms.NumberInput(attrs={'class': tw, 'step': '0.01'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['parent'].queryset = ChartOfAccounts.objects.filter(is_active=True)
        self.fields['parent'].required = False


class VoucherForm(forms.Form):
    VOUCHER_TYPES = [('journal', 'Journal'), ('contra', 'Contra')]
    PAYMENT_MODES = [('cash', 'Cash'), ('transfer', 'Transfer')]
    voucher_type = forms.ChoiceField(
        choices=VOUCHER_TYPES,
        widget=forms.Select(attrs={'class': tw}),
    )
    payment_mode = forms.ChoiceField(
        choices=PAYMENT_MODES,
        widget=forms.Select(attrs={'class': tw}),
    )
    narration = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': tw, 'rows': 2}),
    )
    debit_account = forms.ModelChoiceField(
        queryset=ChartOfAccounts.objects.filter(allow_transactions=True, is_active=True),
        widget=forms.Select(attrs={'class': 'searchable ' + tw}),
        label='Debit (DR) Head',
    )
    credit_account = forms.ModelChoiceField(
        queryset=ChartOfAccounts.objects.filter(allow_transactions=True, is_active=True),
        widget=forms.Select(attrs={'class': 'searchable ' + tw}),
        label='Credit (CR) Head',
    )
    amount = forms.DecimalField(
        max_digits=15,
        decimal_places=2,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={'class': tw, 'step': '0.01'}),
    )

    def clean(self):
        cleaned_data = super().clean()
        dr = cleaned_data.get('debit_account')
        cr = cleaned_data.get('credit_account')
        if dr and cr and dr == cr:
            raise forms.ValidationError('Debit and Credit heads cannot be the same.')
        vtype = cleaned_data.get('voucher_type')
        if vtype == 'contra' and dr and cr:
            cash_bank = ('cash', 'bank')
            if dr.account_type not in cash_bank or cr.account_type not in cash_bank:
                raise forms.ValidationError('Contra voucher requires both heads to be Cash or Bank type.')
        if vtype == 'journal' and dr and cr:
            if dr.account_group == cr.account_group:
                if dr.account_group in ('expense', 'income'):
                    raise forms.ValidationError(
                        f'Journal between two {dr.get_account_group_display()} heads is not allowed. '
                        'Use heads from different groups (e.g., Asset ↔ Expense).'
                    )
                if dr.account_type and cr.account_type and dr.account_type == cr.account_type:
                    raise forms.ValidationError(
                        f'Both "{dr.name}" and "{cr.name}" are {dr.get_account_group_display()} heads. '
                        'Journal requires heads from different groups (e.g., Asset ↔ Expense, Asset ↔ Liability).'
                    )
        return cleaned_data


class InterestMasterForm(forms.ModelForm):
    class Meta:
        model = InterestMaster
        fields = [
            'account_head',
            'min_period',
            'max_period',
            'period_unit',
            'interest_rate',
            'penal_rate',
            'senior_citizen_extra',
            'widow_extra',
            'ex_military_extra',
            'disabled_extra',
            'employee_extra',
            'director_extra',
            'is_active',
        ]
        widgets = {
            'account_head': forms.Select(attrs={'class': 'searchable ' + tw}),
            'min_period': forms.NumberInput(attrs={'class': tw, 'min': '0', 'max': '9999'}),
            'max_period': forms.NumberInput(attrs={'class': tw, 'min': '0', 'max': '9999'}),
            'period_unit': forms.Select(attrs={'class': tw}),
            'interest_rate': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '100'}),
            'penal_rate': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '100'}),
            'senior_citizen_extra': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '50'}),
            'widow_extra': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '50'}),
            'ex_military_extra': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '50'}),
            'disabled_extra': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '50'}),
            'employee_extra': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '50'}),
            'director_extra': forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '50'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['account_head'].queryset = ChartOfAccounts.objects.filter(is_active=True)

    def clean(self):
        cleaned_data = super().clean()
        min_p = cleaned_data.get('min_period')
        max_p = cleaned_data.get('max_period')
        if min_p is not None and max_p is not None and min_p > max_p:
            raise forms.ValidationError('Min period cannot exceed max period.')
        return cleaned_data
