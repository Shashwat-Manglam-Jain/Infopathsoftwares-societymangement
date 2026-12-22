from datetime import date
from decimal import Decimal

from apps.core.account_utils import generate_account_number
from apps.loans.models import LoanAccount, LoanProduct
from apps.savings.models import SavingsAccount

from .base import BaseTestCase


class GenerateAccountNumberTests(BaseTestCase):
    """Tests for account number generation utility.

    Format: AccountCode(3) + Sequential(5) = 8 chars
    Account code '200' -> first = '20000001'
    """

    def test_first_account_number(self):
        result = generate_account_number(self.head_office, '200')
        self.assertEqual(result, '20000001')
        self.assertEqual(len(result), 8)

    def test_sequential_numbering(self):
        SavingsAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            account_no='20000001',
            account_type='savings',
            opening_date=date(2024, 1, 1),
            status='active',
        )
        result = generate_account_number(self.head_office, '200')
        self.assertEqual(result, '20000002')

    def test_different_account_codes(self):
        result_savings = generate_account_number(self.head_office, '200')
        result_loans = generate_account_number(self.head_office, '100')
        self.assertNotEqual(result_savings, result_loans)

    def test_account_number_length(self):
        result = generate_account_number(self.branch_a, '200')
        self.assertEqual(len(result), 8)

    def test_sequential_across_multiple_accounts(self):
        prefix = '200'
        for i in range(1, 4):
            SavingsAccount.objects.create(
                member=self.member1,
                branch=self.head_office,
                account_no=f'{prefix}{i:05d}',
                account_type='savings',
                opening_date=date(2024, 1, 1),
                status='active',
            )
        result = generate_account_number(self.head_office, '200')
        self.assertEqual(result, '20000004')

    def test_loan_accounts_included_in_sequence(self):
        product = LoanProduct.objects.create(
            name='Test',
            interest_rate=Decimal('12.00'),
            max_amount=Decimal('500000.00'),
            max_tenure_months=60,
            is_active=True,
        )
        LoanAccount.objects.create(
            member=self.member1,
            branch=self.head_office,
            loan_product=product,
            loan_no='10000001',
            applied_date=date(2024, 1, 1),
            applied_amount=Decimal('100000.00'),
            interest_rate=Decimal('12.00'),
            tenure_months=12,
            status='applied',
        )
        result = generate_account_number(self.head_office, '100')
        self.assertEqual(result, '10000002')
