from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounting.models import ChartOfAccounts, JournalEntry
from apps.dayend.models import DayEndLog, FinancialYear, MonthEndLog, WorkingDay, YearEndLog
from apps.dayend.services import (
    _post_savings_interest,
    _process_fd_maturity,
    _process_rd_maturity,
    begin_working_day,
    rollback_day_end,
    run_day_end,
    run_month_end,
    run_year_end,
)
from apps.deposits.models import FixedDeposit, RDInstallment, RecurringDeposit
from apps.loans.models import EMISchedule, LoanAccount, LoanProduct
from apps.loans.services import approve_loan, disburse_loan
from apps.savings.models import AccountTransaction, SavingsAccount

from .base import BaseTestCase


class DayEndProcessingTests(BaseTestCase):
    """Tests for day-end batch processing."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self._setup_coa()
        self._setup_financial_year()

    def _setup_coa(self):
        ChartOfAccounts.objects.create(
            code='1001',
            name='Cash in Hand',
            account_group='asset',
            account_type='cash',
            is_system=True,
            branch=self.head_office,
        )
        ChartOfAccounts.objects.create(
            code='1003',
            name='Loans & Advances',
            account_group='asset',
            account_type='loans_given',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='2001',
            name='Savings Deposits',
            account_group='liability',
            account_type='deposits_taken',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='3001',
            name='Interest on Loans',
            account_group='income',
            account_type='interest_income',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='3003',
            name='Penal Interest',
            account_group='income',
            account_type='other',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='4001',
            name='Interest on Savings',
            account_group='expense',
            account_type='interest_expense',
            is_system=True,
        )

    def _setup_financial_year(self):
        self.fy = FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def test_day_end_creates_log(self):
        """Running day-end creates a DayEndLog entry."""
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)
        log = DayEndLog.objects.filter(
            branch=self.head_office,
            processing_date=date(2024, 6, 15),
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.status, 'completed')
        self.assertIsNotNone(log.completed_at)

    def test_day_end_accrues_savings_interest(self):
        """Day-end accrues interest on all active savings accounts in the branch."""
        account = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('100000.00'),
            interest_rate=Decimal('6.00'),
            created_by=self.cashier_user,
        )

        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)
        log = DayEndLog.objects.filter(
            branch=self.head_office,
            processing_date=date(2024, 6, 15),
        ).first()
        self.assertGreaterEqual(log.savings_interest_accrued_count, 1)

    def test_day_end_accrues_loan_interest(self):
        """Day-end accrues interest on all disbursed loans in the branch."""
        product = LoanProduct.objects.create(
            name='Personal Loan',
            interest_rate=Decimal('12.00'),
            max_amount=Decimal('500000.00'),
            max_tenure_months=60,
            interest_type='reducing_monthly',
            npa_days_threshold=90,
            requires_guarantor=False,
            is_active=True,
        )
        loan = LoanAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            loan_product=product,
            loan_no='LN-DE-001',
            applied_date=date(2024, 1, 1),
            applied_amount=Decimal('100000.00'),
            interest_rate=Decimal('12.00'),
            tenure_months=12,
            status='applied',
            created_by=self.cashier_user,
        )
        approve_loan(loan, Decimal('100000.00'), self.manager_user)
        disburse_loan(loan, self.head_office, self.cashier_user)
        JournalEntry.objects.filter(is_posted=False).update(is_posted=True)

        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)
        log = DayEndLog.objects.filter(
            branch=self.head_office,
            processing_date=date(2024, 6, 15),
        ).first()
        self.assertGreaterEqual(log.loan_interest_accrued_count, 1)

    def test_day_end_marks_overdue(self):
        """Day-end marks EMIs with due_date in the past as overdue."""
        product = LoanProduct.objects.create(
            name='Test Loan',
            interest_rate=Decimal('12.00'),
            max_amount=Decimal('500000.00'),
            max_tenure_months=60,
            interest_type='reducing_monthly',
            npa_days_threshold=90,
            requires_guarantor=False,
            is_active=True,
        )
        loan = LoanAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            loan_product=product,
            loan_no='LN-DE-002',
            applied_date=date(2024, 1, 1),
            applied_amount=Decimal('50000.00'),
            interest_rate=Decimal('12.00'),
            tenure_months=12,
            status='applied',
            created_by=self.cashier_user,
        )
        approve_loan(loan, Decimal('50000.00'), self.manager_user)
        disburse_loan(loan, self.head_office, self.cashier_user)
        JournalEntry.objects.filter(is_posted=False).update(is_posted=True)

        # Set first EMI due date to the past
        first_emi = EMISchedule.objects.filter(loan=loan, installment_no=1).first()
        first_emi.due_date = date.today() - timedelta(days=10)
        first_emi.save()

        begin_working_day(self.head_office, date.today(), self.admin_user)
        run_day_end(self.head_office, self.admin_user)

        first_emi.refresh_from_db()
        self.assertEqual(first_emi.status, 'overdue')

        log = DayEndLog.objects.filter(
            branch=self.head_office,
            processing_date=date.today(),
        ).first()
        self.assertGreaterEqual(log.loans_marked_overdue_count, 1)

    def test_day_end_marks_npa(self):
        """Day-end classifies loans with overdue EMIs > 90 days as NPA."""
        product = LoanProduct.objects.create(
            name='Test Loan',
            interest_rate=Decimal('12.00'),
            max_amount=Decimal('500000.00'),
            max_tenure_months=60,
            interest_type='reducing_monthly',
            npa_days_threshold=90,
            requires_guarantor=False,
            is_active=True,
        )
        loan = LoanAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            loan_product=product,
            loan_no='LN-DE-003',
            applied_date=date(2024, 1, 1),
            applied_amount=Decimal('50000.00'),
            interest_rate=Decimal('12.00'),
            tenure_months=12,
            status='disbursed',
            outstanding_principal=Decimal('50000.00'),
            overdue_days=95,
            overdue_amount=Decimal('5000.00'),
            created_by=self.cashier_user,
        )
        EMISchedule.objects.create(
            loan=loan,
            installment_no=1,
            due_date=date.today() - timedelta(days=100),
            principal_component=Decimal('4000.00'),
            interest_component=Decimal('500.00'),
            total_emi=Decimal('4500.00'),
            status='overdue',
            branch=self.head_office,
        )

        begin_working_day(self.head_office, date.today(), self.admin_user)
        run_day_end(self.head_office, self.admin_user)

        loan.refresh_from_db()
        self.assertEqual(loan.status, 'npa')

    def test_day_end_per_branch(self):
        """Day-end only processes accounts in the specified branch."""
        SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('50000.00'),
            interest_rate=Decimal('6.00'),
            created_by=self.cashier_user,
        )
        SavingsAccount.objects.create(
            member=self.member2,
            branch=self.branch_a,
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('50000.00'),
            interest_rate=Decimal('6.00'),
            created_by=self.branch_cashier,
        )

        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)

        # Only HO log should exist
        ho_log = DayEndLog.objects.filter(
            branch=self.head_office,
            processing_date=date(2024, 6, 15),
        ).first()
        br_log = DayEndLog.objects.filter(
            branch=self.branch_a,
            processing_date=date(2024, 6, 15),
        ).first()
        self.assertIsNotNone(ho_log)
        self.assertIsNone(br_log)

    def test_day_end_idempotent(self):
        """Running day-end twice for the same date raises ValueError."""
        SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('50000.00'),
            interest_rate=Decimal('6.00'),
            created_by=self.cashier_user,
        )

        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)

        # Re-open day then try run_day_end again — should raise because DayEndLog already completed
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        with self.assertRaises(ValueError):
            run_day_end(self.head_office, self.admin_user)

        logs = DayEndLog.objects.filter(
            branch=self.head_office,
            processing_date=date(2024, 6, 15),
            status='completed',
        )
        self.assertEqual(logs.count(), 1)


class FinancialYearTests(BaseTestCase):
    """Tests for financial year management."""

    def test_create_financial_year(self):
        """Financial year stores code, dates, and current status."""
        fy = FinancialYear.objects.create(
            fy_code='2025-26',
            start_date=date(2025, 4, 1),
            end_date=date(2026, 3, 31),
            is_current=True,
        )
        self.assertEqual(fy.fy_code, '2025-26')
        self.assertFalse(fy.is_closed)

    def test_financial_year_close(self):
        """Closing a financial year sets is_closed and records who closed it."""
        fy = FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )
        fy.is_closed = True
        fy.is_current = False
        fy.closed_by = self.admin_user
        fy.closed_at = timezone.make_aware(timezone.datetime(2025, 4, 5))
        fy.save()
        fy.refresh_from_db()
        self.assertTrue(fy.is_closed)
        self.assertFalse(fy.is_current)
        self.assertEqual(fy.closed_by, self.admin_user)


class WorkingDayTests(BaseTestCase):
    """Tests for WorkingDay model and begin_working_day service."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self._setup_coa()
        self._setup_financial_year()

    def _setup_coa(self):
        ChartOfAccounts.objects.create(
            code='1001',
            name='Cash',
            account_group='asset',
            account_type='cash',
            is_system=True,
            branch=self.head_office,
        )
        ChartOfAccounts.objects.create(
            code='2001',
            name='Savings',
            account_group='liability',
            account_type='deposits_taken',
            is_system=True,
        )

    def _setup_financial_year(self):
        self.fy = FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def test_begin_working_day_creates_record(self):
        wd = begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        self.assertEqual(wd.current_date, date(2024, 6, 15))
        self.assertTrue(wd.is_day_open)
        self.assertEqual(wd.opened_by, self.admin_user)

    def test_begin_day_already_open_raises(self):
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        with self.assertRaises(ValueError) as ctx:
            begin_working_day(self.head_office, date(2024, 6, 16), self.admin_user)
        self.assertIn('already open', str(ctx.exception).lower())

    def test_begin_day_after_close(self):
        wd = begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        wd.is_day_open = False
        wd.day_end_completed = True
        wd.save()
        wd2 = begin_working_day(self.head_office, date(2024, 6, 16), self.admin_user)
        self.assertEqual(wd2.current_date, date(2024, 6, 16))
        self.assertEqual(wd2.last_working_date, date(2024, 6, 15))
        self.assertTrue(wd2.is_day_open)


class DayEndServicesTests(BaseTestCase):
    """Tests for run_day_end, rollback_day_end services."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self._setup_coa()
        FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def _setup_coa(self):
        ChartOfAccounts.objects.create(
            code='1001',
            name='Cash',
            account_group='asset',
            account_type='cash',
            is_system=True,
            branch=self.head_office,
        )
        ChartOfAccounts.objects.create(
            code='2001',
            name='Savings',
            account_group='liability',
            account_type='deposits_taken',
            is_system=True,
            related_table_name='saving',
        )
        ChartOfAccounts.objects.create(
            code='1003',
            name='Loans',
            account_group='asset',
            account_type='loans_given',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='3001',
            name='Interest on Loans',
            account_group='income',
            account_type='interest_income',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='3003',
            name='Penal Interest',
            account_group='income',
            account_type='other',
            is_system=True,
        )

    def test_run_day_end_requires_open_day(self):
        with self.assertRaises(WorkingDay.DoesNotExist):
            run_day_end(self.head_office, self.admin_user)

    def test_run_day_end_closes_day(self):
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        log = run_day_end(self.head_office, self.admin_user)
        self.assertEqual(log.status, 'completed')
        self.assertEqual(log.processing_date, date(2024, 6, 15))
        wd = WorkingDay.objects.get(branch=self.head_office)
        self.assertFalse(wd.is_day_open)
        self.assertTrue(wd.day_end_completed)

    def test_run_day_end_not_open_raises(self):
        wd = begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        wd.is_day_open = False
        wd.save()
        with self.assertRaises(ValueError) as ctx:
            run_day_end(self.head_office, self.admin_user)
        self.assertIn('no working day', str(ctx.exception).lower())

    def test_run_day_end_already_completed_raises(self):
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        with self.assertRaises(ValueError) as ctx:
            run_day_end(self.head_office, self.admin_user)
        self.assertIn('already completed', str(ctx.exception).lower())

    def test_rollback_day_end(self):
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)
        log = rollback_day_end(self.head_office, date(2024, 6, 15), self.admin_user)
        self.assertEqual(log.status, 'rolled_back')
        wd = WorkingDay.objects.get(branch=self.head_office)
        self.assertTrue(wd.is_day_open)
        self.assertFalse(wd.day_end_completed)

    def test_rollback_no_completed_day_raises(self):
        with self.assertRaises(ValueError) as ctx:
            rollback_day_end(self.head_office, date(2024, 6, 15), self.admin_user)
        self.assertIn('no completed', str(ctx.exception).lower())

    def test_run_day_end_with_savings(self):
        SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA0001',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('100000.00'),
            interest_rate=Decimal('6.00'),
        )
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        log = run_day_end(self.head_office, self.admin_user)
        self.assertGreaterEqual(log.savings_interest_accrued_count, 1)

    def test_run_day_end_with_loans(self):
        product = LoanProduct.objects.create(
            name='Test Loan',
            interest_rate=Decimal('12.00'),
            max_amount=Decimal('500000.00'),
            max_tenure_months=60,
            interest_type='reducing_monthly',
            npa_days_threshold=90,
            is_active=True,
        )
        loan = LoanAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            loan_product=product,
            loan_no='LN-SVC-001',
            applied_date=date(2024, 1, 1),
            applied_amount=Decimal('100000.00'),
            interest_rate=Decimal('12.00'),
            tenure_months=12,
            status='disbursed',
            outstanding_principal=Decimal('100000.00'),
        )
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        log = run_day_end(self.head_office, self.admin_user)
        self.assertGreaterEqual(log.loan_interest_accrued_count, 1)


class MonthEndServicesTests(BaseTestCase):
    """Tests for run_month_end service."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        ChartOfAccounts.objects.create(
            code='1001',
            name='Cash',
            account_group='asset',
            account_type='cash',
            is_system=True,
            branch=self.head_office,
        )
        ChartOfAccounts.objects.create(
            code='1003',
            name='Loans',
            account_group='asset',
            account_type='loans_given',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='3001',
            name='Interest on Loans',
            account_group='income',
            account_type='interest_income',
            is_system=True,
        )
        ChartOfAccounts.objects.create(
            code='3003',
            name='Penal Interest',
            account_group='income',
            account_type='other',
            is_system=True,
        )

    def test_run_month_end(self):
        log = run_month_end(self.head_office, date(2024, 6, 1), self.admin_user)
        self.assertEqual(log.status, 'completed')
        self.assertEqual(log.month, date(2024, 6, 1))

    def test_run_month_end_duplicate_raises(self):
        run_month_end(self.head_office, date(2024, 6, 1), self.admin_user)
        with self.assertRaises(ValueError) as ctx:
            run_month_end(self.head_office, date(2024, 6, 1), self.admin_user)
        self.assertIn('already completed', str(ctx.exception).lower())

    def test_run_month_end_with_loan_interest(self):
        product = LoanProduct.objects.create(
            name='Test',
            interest_rate=Decimal('12.00'),
            max_amount=Decimal('500000.00'),
            max_tenure_months=60,
            interest_type='reducing_monthly',
            npa_days_threshold=90,
            is_active=True,
        )
        loan = LoanAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            loan_product=product,
            loan_no='LN-ME-001',
            applied_date=date(2024, 1, 1),
            applied_amount=Decimal('100000.00'),
            interest_rate=Decimal('12.00'),
            tenure_months=12,
            status='disbursed',
            outstanding_principal=Decimal('100000.00'),
        )
        log = run_month_end(self.head_office, date(2024, 6, 1), self.admin_user)
        self.assertGreaterEqual(log.loan_interest_calculated_count, 1)


class YearEndServicesTests(BaseTestCase):
    """Tests for run_year_end service."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self.income_account = ChartOfAccounts.objects.create(
            code='3101',
            name='Interest Income',
            account_group='income',
            account_type='interest_income',
            is_system=True,
            current_balance=Decimal('50000.00'),
        )
        self.expense_account = ChartOfAccounts.objects.create(
            code='4001',
            name='Interest Expense',
            account_group='expense',
            account_type='interest_expense',
            is_system=True,
            current_balance=Decimal('20000.00'),
        )
        ChartOfAccounts.objects.create(
            code='1001',
            name='Cash',
            account_group='asset',
            account_type='cash',
            is_system=True,
            current_balance=Decimal('100000.00'),
        )
        self.fy = FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def test_run_year_end(self):
        log = run_year_end(self.head_office, self.fy, self.admin_user)
        self.assertEqual(log.status, 'completed')
        self.fy.refresh_from_db()
        self.assertTrue(self.fy.is_closed)
        self.assertEqual(self.fy.closed_by, self.admin_user)

    def test_run_year_end_zeroes_pl_accounts(self):
        run_year_end(self.head_office, self.fy, self.admin_user)
        self.income_account.refresh_from_db()
        self.expense_account.refresh_from_db()
        self.assertEqual(self.income_account.current_balance, Decimal('0.00'))
        self.assertEqual(self.expense_account.current_balance, Decimal('0.00'))

    def test_run_year_end_duplicate_raises(self):
        run_year_end(self.head_office, self.fy, self.admin_user)
        with self.assertRaises(ValueError) as ctx:
            run_year_end(self.head_office, self.fy, self.admin_user)
        self.assertIn('already completed', str(ctx.exception).lower())


class MonthEndLogModelTests(BaseTestCase):
    """Tests for MonthEndLog model."""

    def test_create_month_end_log(self):
        log = MonthEndLog.objects.create(
            branch=self.head_office,
            month=date(2024, 6, 1),
            status='completed',
            loan_interest_calculated_count=5,
            demand_generated_count=3,
            rd_installments_due_count=2,
            run_by=self.admin_user,
        )
        self.assertEqual(str(log), f'{self.head_office.branch_name} - Jun 2024 - completed')

    def test_month_end_log_unique_per_branch_month(self):
        from django.db import IntegrityError

        MonthEndLog.objects.create(
            branch=self.head_office,
            month=date(2024, 6, 1),
            status='completed',
        )
        with self.assertRaises(IntegrityError):
            MonthEndLog.objects.create(
                branch=self.head_office,
                month=date(2024, 6, 1),
                status='running',
            )


class YearEndLogModelTests(BaseTestCase):
    """Tests for YearEndLog model."""

    def test_create_year_end_log(self):
        fy = FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )
        log = YearEndLog.objects.create(
            financial_year=fy,
            branch=self.head_office,
            status='completed',
            pl_accounts_zeroed=10,
            opening_balances_updated=20,
            profit_or_loss=Decimal('30000.00'),
            run_by=self.admin_user,
        )
        self.assertEqual(log.profit_or_loss, Decimal('30000.00'))
        self.assertEqual(log.status, 'completed')


class InterestPostingFrequencyTests(BaseTestCase):
    """Tests for frequency-aware interest posting."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self._setup_coa()
        FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def _setup_coa(self):
        for code, name, group, related in [
            ('1001', 'Cash', 'asset', 'general'),
            ('2001', 'Savings Deposits', 'liability', 'saving'),
            ('2008', 'Interest Payable', 'liability', 'interest_payable'),
            ('4001', 'Interest on Savings', 'expense', 'interest_paid'),
            ('1005', 'Interest Accrued on Loans', 'asset', 'interest_receivable'),
            ('3001', 'Interest on Loans', 'income', 'interest_received'),
        ]:
            ChartOfAccounts.objects.create(
                code=code,
                name=name,
                account_group=group,
                related_table_name=related,
                is_system=True,
            )

    def test_post_interest_filters_by_frequency(self):
        """_post_savings_interest only posts accounts matching the given frequency."""
        monthly_acct = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-M001',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('100000'),
            interest_rate=Decimal('6'),
            accrued_interest=Decimal('500'),
            interest_posting_frequency='monthly',
        )
        quarterly_acct = SavingsAccount.objects.create(
            member=self.member3,
            branch=self.head_office,
            account_no='SA-Q001',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('100000'),
            interest_rate=Decimal('6'),
            accrued_interest=Decimal('1500'),
            interest_posting_frequency='quarterly',
        )
        result = _post_savings_interest(self.head_office, date(2024, 6, 30), 'monthly', self.admin_user)
        self.assertEqual(result['accounts_count'], 1)
        self.assertEqual(result['total_interest'], Decimal('500'))

        monthly_acct.refresh_from_db()
        quarterly_acct.refresh_from_db()
        self.assertEqual(monthly_acct.accrued_interest, Decimal('0'))
        self.assertGreater(monthly_acct.current_balance, Decimal('100000'))
        self.assertEqual(quarterly_acct.accrued_interest, Decimal('1500'))

    def test_post_interest_creates_account_transaction(self):
        """Interest posting creates AccountTransaction visible in history."""
        SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-T001',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('50000'),
            interest_rate=Decimal('6'),
            accrued_interest=Decimal('250'),
            interest_posting_frequency='quarterly',
        )
        _post_savings_interest(self.head_office, date(2024, 6, 30), 'quarterly', self.admin_user)
        txn = AccountTransaction.objects.filter(txn_type='interest_credit').first()
        self.assertIsNotNone(txn)
        self.assertEqual(txn.amount, Decimal('250'))

    def test_no_double_interest_posting(self):
        """Account with yearly frequency is NOT posted at month-end or quarter-end."""
        SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-Y001',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('100000'),
            interest_rate=Decimal('6'),
            accrued_interest=Decimal('3000'),
            interest_posting_frequency='yearly',
        )
        mr = _post_savings_interest(self.head_office, date(2024, 6, 30), 'monthly', self.admin_user)
        qr = _post_savings_interest(self.head_office, date(2024, 6, 30), 'quarterly', self.admin_user)
        self.assertEqual(mr['accounts_count'], 0)
        self.assertEqual(qr['accounts_count'], 0)


class RollbackDailyOnlyTests(BaseTestCase):
    """Tests that rollback only reverses daily accrual, not period-end posting."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self._setup_coa()
        FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def _setup_coa(self):
        for code, name, group, related in [
            ('1001', 'Cash', 'asset', 'general'),
            ('2001', 'Savings Deposits', 'liability', 'saving'),
            ('2008', 'Interest Payable', 'liability', 'interest_payable'),
            ('4001', 'Interest on Savings', 'expense', 'interest_paid'),
            ('1005', 'Interest Accrued on Loans', 'asset', 'interest_receivable'),
            ('3001', 'Interest on Loans', 'income', 'interest_received'),
            ('3003', 'Penal Interest', 'income', 'general'),
        ]:
            ChartOfAccounts.objects.create(
                code=code,
                name=name,
                account_group=group,
                related_table_name=related,
                is_system=True,
            )

    def test_rollback_does_not_reverse_interest_posting(self):
        """Rollback reverses daily accrual JEs but keeps period-end interest_posting JEs."""
        SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-RB01',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('100000'),
            interest_rate=Decimal('6'),
            accrued_interest=Decimal('500'),
            interest_posting_frequency='monthly',
        )
        begin_working_day(self.head_office, date(2024, 6, 30), self.admin_user)
        run_day_end(self.head_office, self.admin_user)

        posting_entries = JournalEntry.objects.filter(
            branch=self.head_office,
            reference_type='interest_posting',
            is_reversed=False,
        )
        posting_count_before = posting_entries.count()

        rollback_day_end(self.head_office, date(2024, 6, 30), self.admin_user)

        accrual_reversed = JournalEntry.objects.filter(
            branch=self.head_office,
            entry_date=date(2024, 6, 30),
            reference_type='interest_accrual',
            is_reversed=True,
        ).count()
        posting_still_active = JournalEntry.objects.filter(
            branch=self.head_office,
            reference_type='interest_posting',
            is_reversed=False,
        ).count()
        self.assertEqual(posting_still_active, posting_count_before)

    def test_rollback_reverses_daily_accrual(self):
        """Rollback subtracts daily accrued interest from savings accounts."""
        acct = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-RB02',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('100000'),
            interest_rate=Decimal('6'),
        )
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        run_day_end(self.head_office, self.admin_user)

        acct.refresh_from_db()
        accrued_after_dayend = acct.accrued_interest

        rollback_day_end(self.head_office, date(2024, 6, 15), self.admin_user)

        acct.refresh_from_db()
        self.assertLess(acct.accrued_interest, accrued_after_dayend)


class FDMaturityTests(BaseTestCase):
    """Tests for automatic FD maturity processing."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self._setup_coa()
        FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def _setup_coa(self):
        self.fd_gl = ChartOfAccounts.objects.create(
            code='2003',
            name='Fixed Deposits',
            account_group='liability',
            related_table_name='fixed',
            is_system=True,
        )
        for code, name, group, related in [
            ('1001', 'Cash', 'asset', 'general'),
            ('2001', 'Savings Deposits', 'liability', 'saving'),
            ('4001', 'Interest on Savings', 'expense', 'interest_paid'),
            ('2008', 'Interest Payable', 'liability', 'interest_payable'),
            ('1005', 'Interest Accrued on Loans', 'asset', 'interest_receivable'),
            ('3001', 'Interest on Loans', 'income', 'interest_received'),
            ('3003', 'Penal Interest', 'income', 'general'),
        ]:
            ChartOfAccounts.objects.create(
                code=code,
                name=name,
                account_group=group,
                related_table_name=related,
                is_system=True,
            )

    def test_fd_maturity_credits_savings(self):
        """FD maturity credits maturity_amount to linked savings account."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-FD01',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('10000'),
            interest_rate=Decimal('4'),
        )
        fd = FixedDeposit.objects.create(
            member=self.member1,
            branch=self.head_office,
            fd_no='FD-001',
            deposit_amount=Decimal('50000'),
            interest_rate=Decimal('7'),
            start_date=date(2023, 6, 15),
            maturity_date=date(2024, 6, 15),
            tenure_days=366,
            maturity_amount=Decimal('53500'),
            gl_head=self.fd_gl,
            linked_savings_account=savings,
            status='active',
            created_by=self.admin_user,
        )
        result = _process_fd_maturity(self.head_office, date(2024, 6, 15), self.admin_user)
        self.assertEqual(result['count'], 1)
        self.assertEqual(result['total'], Decimal('53500'))

        savings.refresh_from_db()
        self.assertEqual(savings.current_balance, Decimal('63500'))

        fd.refresh_from_db()
        self.assertEqual(fd.status, 'matured')
        self.assertEqual(fd.accrued_interest, Decimal('3500'))

    def test_fd_maturity_creates_journal_entry(self):
        """FD maturity creates a balanced journal entry with reference_type='fd_maturity'."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-FD02',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('5000'),
            interest_rate=Decimal('4'),
        )
        FixedDeposit.objects.create(
            member=self.member1,
            branch=self.head_office,
            fd_no='FD-002',
            deposit_amount=Decimal('100000'),
            interest_rate=Decimal('8'),
            start_date=date(2023, 6, 1),
            maturity_date=date(2024, 6, 1),
            tenure_days=366,
            maturity_amount=Decimal('108000'),
            gl_head=self.fd_gl,
            linked_savings_account=savings,
            status='active',
            created_by=self.admin_user,
        )
        _process_fd_maturity(self.head_office, date(2024, 6, 1), self.admin_user)
        je = JournalEntry.objects.filter(reference_type='fd_maturity').first()
        self.assertIsNotNone(je)
        self.assertTrue(je.is_posted)

    def test_fd_not_matured_before_date(self):
        """FD with maturity_date in the future is not processed."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-FD03',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('10000'),
            interest_rate=Decimal('4'),
        )
        FixedDeposit.objects.create(
            member=self.member1,
            branch=self.head_office,
            fd_no='FD-003',
            deposit_amount=Decimal('50000'),
            interest_rate=Decimal('7'),
            start_date=date(2024, 1, 1),
            maturity_date=date(2025, 1, 1),
            tenure_days=366,
            maturity_amount=Decimal('53500'),
            gl_head=self.fd_gl,
            linked_savings_account=savings,
            status='active',
            created_by=self.admin_user,
        )
        result = _process_fd_maturity(self.head_office, date(2024, 6, 15), self.admin_user)
        self.assertEqual(result['count'], 0)

    def test_fd_maturity_creates_account_transaction(self):
        """FD maturity creates AccountTransaction for savings history."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-FD04',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('10000'),
            interest_rate=Decimal('4'),
        )
        FixedDeposit.objects.create(
            member=self.member1,
            branch=self.head_office,
            fd_no='FD-004',
            deposit_amount=Decimal('50000'),
            interest_rate=Decimal('7'),
            start_date=date(2023, 6, 15),
            maturity_date=date(2024, 6, 15),
            tenure_days=366,
            maturity_amount=Decimal('53500'),
            gl_head=self.fd_gl,
            linked_savings_account=savings,
            status='active',
            created_by=self.admin_user,
        )
        _process_fd_maturity(self.head_office, date(2024, 6, 15), self.admin_user)
        txn = AccountTransaction.objects.filter(
            account=savings,
            narration__icontains='FD maturity',
        ).first()
        self.assertIsNotNone(txn)
        self.assertEqual(txn.amount, Decimal('53500'))
        self.assertEqual(txn.txn_type, 'deposit')

    def test_fd_maturity_in_day_end(self):
        """FD maturity runs as part of day-end procedure."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-FD05',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('10000'),
            interest_rate=Decimal('4'),
        )
        FixedDeposit.objects.create(
            member=self.member1,
            branch=self.head_office,
            fd_no='FD-005',
            deposit_amount=Decimal('25000'),
            interest_rate=Decimal('7'),
            start_date=date(2023, 6, 15),
            maturity_date=date(2024, 6, 15),
            tenure_days=366,
            maturity_amount=Decimal('26750'),
            gl_head=self.fd_gl,
            linked_savings_account=savings,
            status='active',
            created_by=self.admin_user,
        )
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        log = run_day_end(self.head_office, self.admin_user)
        period = getattr(log, '_period_result', {})
        self.assertEqual(period.get('fd_matured'), 1)

        fd = FixedDeposit.objects.get(fd_no='FD-005')
        self.assertEqual(fd.status, 'matured')


class RDMaturityTests(BaseTestCase):
    """Tests for automatic RD maturity processing."""

    def setUp(self):
        super().setUp()
        WorkingDay.objects.all().delete()
        self._setup_coa()
        FinancialYear.objects.create(
            fy_code='2024-25',
            start_date=date(2024, 4, 1),
            end_date=date(2025, 3, 31),
            is_current=True,
        )

    def _setup_coa(self):
        self.rd_gl = ChartOfAccounts.objects.create(
            code='2004',
            name='Recurring Deposits',
            account_group='liability',
            related_table_name='recurring',
            is_system=True,
        )
        for code, name, group, related in [
            ('1001', 'Cash', 'asset', 'general'),
            ('2001', 'Savings Deposits', 'liability', 'saving'),
            ('4001', 'Interest on Savings', 'expense', 'interest_paid'),
            ('2008', 'Interest Payable', 'liability', 'interest_payable'),
            ('1005', 'Interest Accrued on Loans', 'asset', 'interest_receivable'),
            ('3001', 'Interest on Loans', 'income', 'interest_received'),
            ('3003', 'Penal Interest', 'income', 'general'),
        ]:
            ChartOfAccounts.objects.create(
                code=code,
                name=name,
                account_group=group,
                related_table_name=related,
                is_system=True,
            )

    def _create_rd_with_installments(self, rd_no, savings, total_paid, num_installments=12):
        rd = RecurringDeposit.objects.create(
            member=self.member1,
            branch=self.head_office,
            rd_no=rd_no,
            monthly_installment=Decimal('1000'),
            interest_rate=Decimal('7'),
            start_date=date(2023, 6, 1),
            maturity_date=date(2024, 6, 1),
            tenure_months=12,
            maturity_amount=Decimal('12840'),
            gl_head=self.rd_gl,
            linked_savings_account=savings,
            status='active',
            created_by=self.admin_user,
        )
        per_inst = total_paid / num_installments
        for i in range(1, num_installments + 1):
            RDInstallment.objects.create(
                rd=rd,
                installment_no=i,
                due_date=date(2023, 6, 1) + timedelta(days=30 * (i - 1)),
                amount=Decimal('1000'),
                paid_amount=per_inst,
                status='paid',
                branch=self.head_office,
            )
        return rd

    def test_rd_maturity_credits_savings(self):
        """RD maturity credits maturity_amount to linked savings account."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-RD01',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('5000'),
            interest_rate=Decimal('4'),
        )
        rd = self._create_rd_with_installments('RD-001', savings, Decimal('12000'))
        result = _process_rd_maturity(self.head_office, date(2024, 6, 1), self.admin_user)
        self.assertEqual(result['count'], 1)
        self.assertEqual(result['total'], Decimal('12840'))

        savings.refresh_from_db()
        self.assertEqual(savings.current_balance, Decimal('17840'))

        rd.refresh_from_db()
        self.assertEqual(rd.status, 'matured')

    def test_rd_maturity_creates_journal_entry(self):
        """RD maturity creates journal entry with reference_type='rd_maturity'."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-RD02',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('5000'),
            interest_rate=Decimal('4'),
        )
        self._create_rd_with_installments('RD-002', savings, Decimal('12000'))
        _process_rd_maturity(self.head_office, date(2024, 6, 1), self.admin_user)
        je = JournalEntry.objects.filter(reference_type='rd_maturity').first()
        self.assertIsNotNone(je)
        self.assertTrue(je.is_posted)

    def test_rd_not_matured_before_date(self):
        """RD with maturity_date in the future is not processed."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-RD03',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('5000'),
            interest_rate=Decimal('4'),
        )
        self._create_rd_with_installments('RD-003', savings, Decimal('12000'))
        rd = RecurringDeposit.objects.get(rd_no='RD-003')
        rd.maturity_date = date(2025, 6, 1)
        rd.save(update_fields=['maturity_date'])

        result = _process_rd_maturity(self.head_office, date(2024, 6, 15), self.admin_user)
        self.assertEqual(result['count'], 0)

    def test_rd_maturity_in_day_end(self):
        """RD maturity runs as part of day-end procedure."""
        savings = SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='SA-RD04',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
            current_balance=Decimal('5000'),
            interest_rate=Decimal('4'),
        )
        self._create_rd_with_installments('RD-004', savings, Decimal('12000'))
        begin_working_day(self.head_office, date(2024, 6, 15), self.admin_user)
        log = run_day_end(self.head_office, self.admin_user)
        period = getattr(log, '_period_result', {})
        self.assertEqual(period.get('rd_matured'), 1)

        rd = RecurringDeposit.objects.get(rd_no='RD-004')
        self.assertEqual(rd.status, 'matured')
