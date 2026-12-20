from django.conf import settings
from django.db import models


class FDProduct(models.Model):
    name = models.CharField(max_length=100)
    min_amount = models.DecimalField(max_digits=15, decimal_places=2)
    max_amount = models.DecimalField(max_digits=15, decimal_places=2)
    min_tenure_days = models.IntegerField()
    max_tenure_days = models.IntegerField()
    interest_rates = models.JSONField(default=list, help_text='[{min_days, max_days, rate, senior_rate}]')
    compounding = models.CharField(
        max_length=20,
        choices=[
            ('quarterly', 'Quarterly'),
            ('half_yearly', 'Half Yearly'),
            ('yearly', 'Yearly'),
            ('cumulative', 'Cumulative'),
        ],
        default='quarterly',
    )
    premature_penalty_percent = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    def get_rate_for_tenure(self, tenure_days, is_senior=False):
        for slab in self.interest_rates:
            min_d = slab.get('min_days', 0)
            max_d = slab.get('max_days', 99999)
            if min_d <= tenure_days <= max_d:
                return slab.get('senior_rate' if is_senior else 'rate')
        return None


class RDProduct(models.Model):
    name = models.CharField(max_length=100)
    min_installment = models.DecimalField(max_digits=15, decimal_places=2, default=100)
    max_installment = models.DecimalField(max_digits=15, decimal_places=2, default=100000)
    min_tenure_months = models.IntegerField(default=12)
    max_tenure_months = models.IntegerField(default=60)
    interest_rates = models.JSONField(default=list, help_text='[{min_months, max_months, rate, senior_rate}]')
    default_penalty_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    max_defaults_allowed = models.IntegerField(default=3)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    def get_rate_for_tenure(self, tenure_months, is_senior=False):
        for slab in self.interest_rates:
            min_m = slab.get('min_months', 0)
            max_m = slab.get('max_months', 99999)
            if min_m <= tenure_months <= max_m:
                return slab.get('senior_rate' if is_senior else 'rate')
        return None


class FixedDeposit(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('matured', 'Matured'),
        ('prematurely_closed', 'Prematurely Closed'),
        ('renewed', 'Renewed'),
    ]
    member = models.ForeignKey('members.Member', on_delete=models.PROTECT, related_name='fixed_deposits')
    branch = models.ForeignKey('branches.Branch', on_delete=models.PROTECT)
    fd_product = models.ForeignKey(FDProduct, on_delete=models.SET_NULL, null=True, blank=True)
    gl_head = models.ForeignKey(
        'accounting.ChartOfAccounts',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='fixed_deposits',
    )
    fd_no = models.CharField(max_length=20, unique=True)
    ledger_number = models.PositiveBigIntegerField(null=True, blank=True)
    folio_number = models.CharField(max_length=10, blank=True)
    deposit_amount = models.DecimalField(max_digits=15, decimal_places=2)
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2)
    senior_citizen_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    start_date = models.DateField(db_index=True)
    maturity_date = models.DateField(db_index=True)
    tenure_days = models.IntegerField()
    maturity_amount = models.DecimalField(max_digits=15, decimal_places=2)
    accrued_interest = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    last_interest_calculated_date = models.DateField(null=True, blank=True)
    last_interest_posted_date = models.DateField(null=True, blank=True)
    is_auto_renew = models.BooleanField(default=False)
    compounding_type = models.CharField(max_length=20, default='quarterly')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active', db_index=True)
    premature_closure_date = models.DateField(null=True, blank=True)
    premature_amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    linked_savings_account = models.ForeignKey(
        'savings.SavingsAccount', on_delete=models.SET_NULL, null=True, blank=True
    )
    transfer_to_account = models.ForeignKey(
        'savings.SavingsAccount',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='fd_transfer_target',
        help_text='Savings account for maturity credit',
    )
    premature_penalty_percent = models.DecimalField(max_digits=5, decimal_places=2, default=1.0)
    tds_applicable = models.BooleanField(default=False)
    tds_deducted = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    certificate_no = models.CharField(max_length=50, blank=True)
    meeting_no = models.CharField(max_length=20, blank=True, help_text='Board Meeting Number')
    meeting_date = models.DateField(null=True, blank=True, help_text='Board Meeting Date')
    introducer = models.ForeignKey(
        'members.Member',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='introduced_fds',
        help_text='Existing member who introduced this account',
    )
    loan_against = models.BooleanField(
        default=False,
        help_text='Whether this deposit is pledged as collateral for a loan',
    )
    blocked_by_loan = models.ForeignKey(
        'loans.LoanAccount',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='blocked_fds',
    )
    sign = models.IntegerField(default=0, help_text='1=debit nature, -1=credit nature, 0=default')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-start_date']

    def __str__(self):
        return f'{self.fd_no} - {self.member.name} - {self.deposit_amount}'


class RecurringDeposit(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('matured', 'Matured'),
        ('defaulted', 'Defaulted'),
        ('closed', 'Closed'),
    ]
    member = models.ForeignKey('members.Member', on_delete=models.PROTECT, related_name='recurring_deposits')
    branch = models.ForeignKey('branches.Branch', on_delete=models.PROTECT)
    rd_product = models.ForeignKey(RDProduct, on_delete=models.PROTECT, null=True, blank=True)
    gl_head = models.ForeignKey(
        'accounting.ChartOfAccounts',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='recurring_deposits',
    )
    rd_no = models.CharField(max_length=20, unique=True)
    ledger_number = models.PositiveBigIntegerField(null=True, blank=True)
    folio_number = models.CharField(max_length=10, blank=True)
    monthly_installment = models.DecimalField(max_digits=15, decimal_places=2)
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2)
    start_date = models.DateField(db_index=True)
    maturity_date = models.DateField(db_index=True)
    tenure_months = models.IntegerField()
    maturity_amount = models.DecimalField(max_digits=15, decimal_places=2)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='active', db_index=True)
    default_count = models.IntegerField(default=0)
    max_defaults_allowed = models.IntegerField(default=3)
    linked_savings_account = models.ForeignKey(
        'savings.SavingsAccount', on_delete=models.SET_NULL, null=True, blank=True
    )
    meeting_no = models.CharField(max_length=20, blank=True, help_text='Board Meeting Number')
    meeting_date = models.DateField(null=True, blank=True, help_text='Board Meeting Date')
    introducer = models.ForeignKey(
        'members.Member',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='introduced_rds',
        help_text='Existing member who introduced this account',
    )
    locking_period_months = models.IntegerField(default=0, help_text='Lock-in period in months (0=no lock)')
    INTEREST_POSTING_FREQUENCY_CHOICES = [
        ('semi_annual', 'Semi-Annual (6 months)'),
    ]
    interest_posting_frequency = models.CharField(
        max_length=15,
        choices=INTEREST_POSTING_FREQUENCY_CHOICES,
        default='semi_annual',
    )
    loan_against = models.BooleanField(
        default=False,
        help_text='Whether this deposit is pledged as collateral for a loan',
    )
    blocked_by_loan = models.ForeignKey(
        'loans.LoanAccount',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='blocked_rds',
    )
    sign = models.IntegerField(default=0, help_text='1=debit nature, -1=credit nature, 0=default')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-start_date']

    def __str__(self):
        return f'{self.rd_no} - {self.member.name} - {self.monthly_installment}/mo'


class RDInstallment(models.Model):
    rd = models.ForeignKey(RecurringDeposit, on_delete=models.CASCADE, related_name='installments')
    installment_no = models.IntegerField()
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    paid_date = models.DateField(null=True, blank=True)
    penalty = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    status = models.CharField(
        max_length=10,
        choices=[
            ('pending', 'Pending'),
            ('paid', 'Paid'),
            ('overdue', 'Overdue'),
            ('defaulted', 'Defaulted'),
        ],
        default='pending',
        db_index=True,
    )
    branch = models.ForeignKey('branches.Branch', on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        ordering = ['due_date']
        unique_together = ['rd', 'installment_no']
        indexes = [
            models.Index(fields=['due_date', 'status'], name='rd_inst_due_status_idx'),
        ]

    def __str__(self):
        return f'{self.rd.rd_no} - Inst #{self.installment_no}'
