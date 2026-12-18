from django import forms

from apps.accounting.models import ChartOfAccounts
from apps.savings.models import SavingsAccount

_tw = 'w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-primary-500 focus:ring-primary-500'
_tw_s = 'searchable ' + _tw


def _get_leaf_heads(related_types):
    """Return children of heads with matching related_table_name.
    Falls back to the parent heads themselves if no children exist.
    Only liability/equity heads are valid for savings/deposit accounts."""
    parents = ChartOfAccounts.objects.filter(
        related_table_name__in=related_types,
        account_group__in=['liability', 'equity'],
        is_active=True,
    )
    children = ChartOfAccounts.objects.filter(
        parent__in=parents,
        account_group__in=['liability', 'equity'],
        allow_transactions=True,
        is_active=True,
    )
    if children.exists():
        return children.order_by('display_order', 'name')
    return parents.filter(allow_transactions=True).order_by('display_order', 'name')


class SavingsAccountForm(forms.ModelForm):
    class Meta:
        model = SavingsAccount
        fields = [
            'member',
            'branch',
            'gl_head',
            'ownership_type',
            'interest_rate',
            'minimum_balance',
            'interest_posting_frequency',
            'opening_date',
            'introducer',
        ]
        widgets = {
            'member': forms.Select(attrs={'class': _tw_s}),
            'branch': forms.Select(attrs={'class': _tw}),
            'gl_head': forms.Select(attrs={'class': _tw}),
            'ownership_type': forms.Select(attrs={'class': _tw}),
            'interest_rate': forms.NumberInput(
                attrs={
                    'class': _tw + ' bg-gray-50 cursor-not-allowed',
                    'step': '0.01',
                    'min': '0',
                    'max': '100',
                    'readonly': True,
                    'tabindex': '-1',
                }
            ),
            'minimum_balance': forms.NumberInput(attrs={'class': _tw, 'step': '0.01', 'min': '0'}),
            'interest_posting_frequency': forms.Select(attrs={'class': _tw}),
            'opening_date': forms.DateInput(attrs={'class': _tw, 'type': 'date'}),
            'introducer': forms.Select(attrs={'class': _tw_s}),
        }
        labels = {
            'gl_head': 'Account Type',
        }

    def __init__(self, *args, **kwargs):
        self.current_branch = kwargs.pop('current_branch', None)
        super().__init__(*args, **kwargs)
        self.fields['gl_head'].queryset = _get_leaf_heads(SavingsAccount.GL_RELATED_TYPES)
        self.fields['gl_head'].required = True
        self.fields['gl_head'].empty_label = '-- Select Account Type --'
        self.fields['opening_date'].required = True
        self.fields['introducer'].required = False
        self.fields['branch'].empty_label = None
        if self.current_branch:
            self.fields['branch'].initial = self.current_branch
            self.fields['branch'].widget = forms.HiddenInput()
            self.initial['branch'] = self.current_branch.pk

    def clean(self):
        cleaned_data = super().clean()
        member = cleaned_data.get('member')
        gl_head = cleaned_data.get('gl_head')
        if member and gl_head:
            qs = SavingsAccount.objects.filter(
                member=member,
                gl_head=gl_head,
                status='active',
            )
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError(
                    f'Customer already has an active {gl_head.name}. Only one per customer is allowed.'
                )
        return cleaned_data


class SavingsAccountEditForm(forms.ModelForm):
    class Meta:
        model = SavingsAccount
        fields = ['status', 'interest_rate', 'minimum_balance', 'interest_posting_frequency']
        widgets = {
            'status': forms.Select(attrs={'class': _tw}),
            'interest_rate': forms.NumberInput(
                attrs={
                    'class': _tw + ' bg-gray-50 cursor-not-allowed',
                    'step': '0.01',
                    'min': '0',
                    'max': '100',
                    'readonly': True,
                    'tabindex': '-1',
                }
            ),
            'minimum_balance': forms.NumberInput(attrs={'class': _tw, 'step': '0.01', 'min': '0'}),
            'interest_posting_frequency': forms.Select(attrs={'class': _tw}),
        }

    def clean_status(self):
        status = self.cleaned_data['status']
        if status == 'closed' and self.instance.current_balance != 0:
            raise forms.ValidationError(
                'Account cannot be closed while balance is non-zero. '
                f'Current balance: ₹{self.instance.current_balance:,.2f}'
            )
        return status
