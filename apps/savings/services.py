from decimal import Decimal

from django.db import transaction

from apps.core.date_utils import get_transaction_date
from apps.savings.models import AccountTransaction, SavingsAccount


def deposit(
    account, amount, branch, user, payment_mode='cash', narration='', cheque_no=None, cheque_date=None, bank_name=None
):
    amount = Decimal(str(amount))
    if account.status != 'active':
        raise ValueError('Account is not active')
    if amount <= 0:
        raise ValueError('Amount must be positive')

    with transaction.atomic():
        account = SavingsAccount.objects.select_for_update().get(pk=account.pk)
        account.current_balance += amount
        account.save(update_fields=['current_balance', 'updated_at'])

        txn_date = get_transaction_date(branch)
        receipt_no = _generate_receipt_no(branch, 'deposit')
        txn = AccountTransaction.objects.create(
            account=account,
            branch=branch,
            txn_date=txn_date,
            value_date=txn_date,
            txn_type='deposit',
            amount=amount,
            running_balance=account.current_balance,
            narration=narration or 'Cash deposit',
            receipt_no=receipt_no,
            payment_mode=payment_mode,
            cheque_no=cheque_no or '',
            cheque_date=cheque_date,
            bank_name=bank_name or '',
            created_by=user,
        )

        _create_deposit_journal(account, amount, branch, user, txn)
        return txn


def reverse_transaction(txn, user):
    if txn.is_reversed:
        raise ValueError('Transaction is already reversed')

    with transaction.atomic():
        account = SavingsAccount.objects.select_for_update().get(pk=txn.account.pk)
        if txn.txn_type == 'deposit':
            if account.current_balance - txn.amount < 0:
                raise ValueError(
                    f'Cannot reverse: would result in negative balance '
                    f'(current: ₹{account.current_balance}, reversal: ₹{txn.amount})'
                )
            account.current_balance -= txn.amount
        elif txn.txn_type == 'withdrawal':
            account.current_balance += txn.amount
        elif txn.txn_type == 'interest_credit':
            if account.current_balance - txn.amount < 0:
                raise ValueError(
                    f'Cannot reverse: would result in negative balance '
                    f'(current: ₹{account.current_balance}, reversal: ₹{txn.amount})'
                )
            account.current_balance -= txn.amount
        account.save(update_fields=['current_balance', 'updated_at'])
        txn.account = account

        txn.is_reversed = True
        txn.save(update_fields=['is_reversed', 'updated_at'])

        reversal_date = get_transaction_date(txn.branch)
        reversal = AccountTransaction.objects.create(
            account=txn.account,
            branch=txn.branch,
            txn_date=reversal_date,
            value_date=reversal_date,
            txn_type='reversal',
            amount=txn.amount,
            running_balance=txn.account.current_balance,
            narration=f'Reversal of {txn.txn_type} {txn.voucher_no}'.strip(),
            payment_mode=txn.payment_mode,
            created_by=user,
            reversal_of=txn,
        )

        from apps.accounting.models import JournalEntry
        from apps.accounting.services import reverse_journal_entry

        original_journal = JournalEntry.objects.filter(
            reference_type='savings_txn',
            reference_id=txn.pk,
            is_reversed=False,
        ).first()
        if not original_journal and txn.txn_type == 'interest_credit':
            original_journal = JournalEntry.objects.filter(
                reference_type='interest_posting',
                reference_id=txn.pk,
                is_reversed=False,
            ).first()
        if original_journal:
            reverse_journal_entry(original_journal, user)

        return reversal


def _create_deposit_journal(account, amount, branch, user, txn):
    from apps.accounting.services import create_journal_entry
    from apps.core.gl_utils import get_account_gl_code

    savings_code = get_account_gl_code(account, 'saving', '2001')
    create_journal_entry(
        entry_date=txn.txn_date,
        voucher_type='receipt',
        branch=branch,
        narration=f'Deposit to {account.account_no}',
        lines=[
            {'account_code': _get_cash_code(branch), 'debit': amount, 'credit': Decimal('0')},
            {'account_code': savings_code, 'debit': Decimal('0'), 'credit': amount},
        ],
        user=user,
        reference_type='savings_txn',
        reference_id=txn.pk,
        is_posted=False,
    )


def _generate_receipt_no(branch, txn_type):
    prefix = 'RCT' if txn_type == 'deposit' else 'PMT'
    last = (
        AccountTransaction.objects.select_for_update()
        .filter(
            branch=branch,
            receipt_no__startswith=prefix,
        )
        .order_by('-id')
        .first()
    )
    if last and last.receipt_no:
        try:
            seq = int(last.receipt_no.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = 1
    else:
        seq = 1
    return f'{prefix}-{branch.branch_code}-{seq:06d}'


def _get_cash_code(branch):
    from apps.core.gl_utils import get_cash_code

    return get_cash_code(branch)
