from decimal import Decimal

from django import forms

from apps.accounting.models import ChartOfAccounts, InterestMaster

tw = 'w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-primary-500 focus:ring-primary-500'


class ChartOfAccountsForm(forms.ModelForm):
    interest_rate = forms.DecimalField(
        max_digits=5,
        decimal_places=2,
        required=False,
        min_value=0,
        max_value=100,
        widget=forms.NumberInput(attrs={'class': tw, 'step': '0.01', 'min': '0', 'max': '100'}),
        help_text='Saves to Interest Master',
    )

    class Meta:
        model = ChartOfAccounts
        fields = [
            'name',
            'head_name_regional',
            'account_group',
            'parent',
            'related_table_name',
            'opening_balance',
            'allow_transactions',
            'interest_given',
            'overdue_affected',
            'interest_affected',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': tw}),
            'head_name_regional': forms.TextInput(attrs={'class': tw}),
            'account_group': forms.Select(attrs={'class': tw}),
            'parent': forms.Select(attrs={'class': 'searchable ' + tw}),
            'related_table_name': forms.Select(attrs={'class': tw}),
            'opening_balance': forms.NumberInput(attrs={'class': tw, 'step': '0.01'}),
            'allow_transactions': forms.CheckboxInput(
                attrs={'class': 'rounded border-gray-300 text-primary-600 focus:ring-primary-500'}
            ),
            'interest_given': forms.CheckboxInput(
                attrs={'class': 'rounded border-gray-300 text-primary-600 focus:ring-primary-500'}
            ),
            'overdue_affected': forms.CheckboxInput(
                attrs={'class': 'rounded border-gray-300 text-primary-600 focus:ring-primary-500'}
            ),
            'interest_affected': forms.CheckboxInput(
                attrs={'class': 'rounded border-gray-300 text-primary-600 focus:ring-primary-500'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['parent'].queryset = ChartOfAccounts.objects.filter(is_active=True).order_by(
            'display_order', 'code'
        )
        self.fields['parent'].required = False
        self.fields['account_group'].required = False
        if self.instance and self.instance.pk:
            slab = InterestMaster.objects.filter(
                account_head=self.instance,
                is_active=True,
            ).first()
            if slab:
                self.fields['interest_rate'].initial = slab.interest_rate

    def clean(self):
        cleaned = super().clean()
        parent = cleaned.get('parent')
        group = cleaned.get('account_group')
        if parent:
            cleaned['account_group'] = parent.account_group
        elif not group:
            self.add_error('account_group', 'Select an account group or a parent head.')
        return cleaned

    def save_interest_rate(self, head):
        rate = self.cleaned_data.get('interest_rate')
        if rate is None:
            return
        slab = InterestMaster.objects.filter(account_head=head, is_active=True).first()
        if slab:
            slab.interest_rate = rate
            slab.save(update_fields=['interest_rate'])
        elif rate > 0:
            InterestMaster.objects.create(
                account_head=head,
                interest_rate=rate,
                min_period=1,
                max_period=999,
                period_unit='months',
            )


class VoucherForm(forms.Form):
    ENTRY_SIDES = [('credit', 'Credit (जमा)'), ('debit', 'Debit (नावे)')]
    PAYMENT_MODES = [('cash', 'Cash'), ('transfer', 'Transfer')]
    entry_side = forms.ChoiceField(
        choices=ENTRY_SIDES,
        widget=forms.Select(attrs={'class': tw}),
        label='Select Type',
    )
    payment_mode = forms.ChoiceField(
        choices=PAYMENT_MODES,
        widget=forms.Select(attrs={'class': tw}),
        label='Select Mode',
    )
    PERSONAL_TYPES = ('saving', 'current', 'fixed', 'recurring', 'loan', 'shares', 'client', 'agent', 'security')
    cashbook_head = forms.ModelChoiceField(
        queryset=ChartOfAccounts.objects.filter(
            allow_transactions=True,
            is_active=True,
        )
        .exclude(
            account_type='cash',
        )
        .exclude(
            related_table_name__in=PERSONAL_TYPES,
        ),
        widget=forms.Select(attrs={'class': 'searchable ' + tw}),
        label='Cashbook Head',
    )
    amount = forms.DecimalField(
        max_digits=15,
        decimal_places=2,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={'class': tw, 'step': '0.01'}),
    )
    cheque_no = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={'class': tw, 'placeholder': 'Cheque number'}),
        label='Cheque No',
    )
    cheque_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'class': tw, 'type': 'date'}),
        label='Cheque Date',
    )
    narration = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': tw, 'rows': 2}),
    )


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
