import csv
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import models, transaction
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.permissions import (
    accountant_required,
    admin_required,
    auditor_or_above,
    cashier_required,
    day_open_required,
    has_branch_access,
    manager_required,
)
from apps.core.date_utils import fy_start_fallback, get_transaction_date

from .forms import ChartOfAccountsForm, InterestMasterForm, VoucherForm
from .models import ChartOfAccounts, InterestMaster, JournalEntry

CUSTOMER_ACCOUNT_TYPES = ('saving', 'current', 'recurring', 'fixed', 'security', 'loan', 'advance', 'agent', 'client')


def _ensure_coa_exists():
    """Create default Chart of Accounts if none exist for the current tenant."""
    if ChartOfAccounts.objects.exists():
        return

    import logging

    logger = logging.getLogger(__name__)
    try:
        from apps.accounting.initial_coa import setup_chart_of_accounts
        from apps.branches.models import Branch

        branches = list(Branch.objects.all())
        setup_chart_of_accounts(branches=branches or None)
        logger.info('Auto-created %d COA heads for tenant', ChartOfAccounts.objects.count())
    except Exception:
        logger.exception('Failed to auto-create COA heads')


@auditor_or_above
def voucher_list(request):
    _ensure_coa_exists()
    from django.core.paginator import Paginator

    from apps.core.date_utils import get_fy_dates, get_transaction_date

    entries = (
        JournalEntry.objects.select_related('branch', 'created_by', 'approved_by')
        .prefetch_related(
            'lines__gl_account',
        )
        .annotate(
            amount=Sum('lines__debit_amount'),
        )
    )
    if not request.user.can_access_all_branches:
        entries = entries.filter(branch=request.current_branch)

    q = request.GET.get('q', '').strip()
    if q:
        entries = entries.filter(models.Q(voucher_no__icontains=q) | models.Q(narration__icontains=q))

    txn_date = get_transaction_date(request.current_branch)
    fy_start, fy_end = get_fy_dates()

    from_date = request.GET.get('from_date', '')
    to_date = request.GET.get('to_date', '')
    if from_date:
        entries = entries.filter(entry_date__gte=from_date)
    if to_date:
        entries = entries.filter(entry_date__lte=to_date)

    voucher_type = request.GET.get('type', '')
    if voucher_type in ('receipt', 'payment', 'journal', 'contra'):
        entries = entries.filter(voucher_type=voucher_type)

    status_filter = request.GET.get('status', '')
    if status_filter == 'pending':
        entries = entries.filter(is_posted=False, is_reversed=False, is_rejected=False)
    elif status_filter == 'posted':
        entries = entries.filter(is_posted=True, is_reversed=False)
    elif status_filter == 'reversed':
        entries = entries.filter(is_reversed=True)
    elif status_filter == 'rejected':
        entries = entries.filter(is_rejected=True)

    entries = entries.order_by('-entry_date', '-created_at')

    pending_count = JournalEntry.objects.filter(
        is_posted=False,
        is_reversed=False,
        is_rejected=False,
    )
    if not request.user.can_access_all_branches:
        pending_count = pending_count.filter(branch=request.current_branch)
    pending_count = pending_count.count()

    paginator = Paginator(entries, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    from apps.dayend.models import WorkingDay

    branch = getattr(request, 'current_branch', None)
    wd = WorkingDay.objects.filter(branch=branch).order_by('-current_date').first() if branch else None
    is_day_open = bool(wd and wd.is_day_open)

    return render(
        request,
        'accounting/vouchers.html',
        {
            'entries': page_obj,
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
            'q': q,
            'from_date': from_date,
            'to_date': to_date,
            'voucher_type': voucher_type,
            'status_filter': status_filter,
            'pending_count': pending_count,
            'is_day_open': is_day_open,
            'working_date': wd.current_date if wd else txn_date,
            'fy_start': (fy_start or fy_start_fallback(txn_date)).isoformat(),
            'fy_end': (fy_end or txn_date).isoformat(),
        },
    )


@cashier_required
def voucher_detail(request, pk):
    entry = get_object_or_404(
        JournalEntry.objects.select_related('branch', 'created_by', 'approved_by').prefetch_related(
            'lines__gl_account'
        ),
        pk=pk,
    )
    if not request.user.can_access_all_branches and not has_branch_access(request, entry.branch):
        messages.error(request, 'You do not have access to this voucher.')
        return redirect('accounting:vouchers')
    lines = entry.lines.all()
    debit_total = sum(ln.debit_amount or 0 for ln in lines)
    credit_total = sum(ln.credit_amount or 0 for ln in lines)

    from apps.dayend.models import WorkingDay

    branch = getattr(request, 'current_branch', None)
    wd = WorkingDay.objects.filter(branch=branch).order_by('-current_date').first() if branch else None
    is_day_open = bool(wd and wd.is_day_open)

    return render(
        request,
        'accounting/voucher_detail.html',
        {
            'entry': entry,
            'debit_total': debit_total,
            'credit_total': credit_total,
            'is_day_open': is_day_open,
            'working_date': wd.current_date if wd else None,
        },
    )


@accountant_required
def voucher_post(request, pk):
    entry = get_object_or_404(JournalEntry.objects.prefetch_related('lines__gl_account'), pk=pk)
    if not has_branch_access(request, entry.branch):
        messages.error(request, 'You do not have access to this voucher.')
        return redirect('accounting:vouchers')
    if request.method == 'POST':
        from apps.accounting.services import post_journal_entry

        try:
            with transaction.atomic():
                post_journal_entry(entry, request.user)
                _post_side_effects(entry, request.user)
            messages.success(request, f'Voucher {entry.voucher_no} posted successfully.')
        except ValueError as e:
            messages.error(request, str(e))
    return redirect('accounting:vouchers')


@manager_required
def voucher_reject(request, pk):
    entry = get_object_or_404(JournalEntry, pk=pk)
    if not has_branch_access(request, entry.branch):
        messages.error(request, 'You do not have access to this voucher.')
        return redirect('accounting:vouchers')
    if request.method == 'POST':
        from apps.accounting.services import reject_journal_entry

        try:
            reject_journal_entry(entry, request.user)
            messages.success(request, f'Voucher {entry.voucher_no} rejected.')
        except ValueError as e:
            messages.error(request, str(e))
    return redirect('accounting:vouchers')


@accountant_required
def voucher_batch_post(request):
    if request.method == 'POST':
        from apps.accounting.services import post_journal_entry

        qs = JournalEntry.objects.filter(
            is_posted=False,
            is_reversed=False,
            is_rejected=False,
        ).prefetch_related('lines__gl_account')
        if not request.user.can_access_all_branches:
            qs = qs.filter(branch=request.current_branch)
        count = 0
        for entry in qs:
            with transaction.atomic():
                post_journal_entry(entry, request.user)
                _post_side_effects(entry, request.user)
            count += 1
        messages.success(request, f'{count} voucher(s) posted successfully.')
    return redirect('accounting:vouchers')


RECEIPT_TABLES = ('saving', 'recurring', 'fixed', 'shares')
PAYMENT_TABLES = ('saving', 'recurring', 'fixed', 'shares', 'client', 'agent')
LOAN_TABLES = ('loan',)
LOAN_RECEIPT_TABLES = ('loan',)


@cashier_required
@day_open_required
def receipt_transaction(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating transactions.')
        return redirect('accounting:vouchers')
    heads = (
        ChartOfAccounts.objects.filter(
            allow_transactions=True,
            is_active=True,
            related_table_name__in=RECEIPT_TABLES,
        )
        .exclude(account_code='')
        .exclude(name__icontains='directors')
        .order_by('code')
    )
    if request.method == 'POST':
        return _process_transaction(request, 'receipt', heads)
    txn_date = get_transaction_date(request.current_branch)
    return render(
        request,
        'accounting/transaction.html',
        {
            'heads': heads,
            'txn_type': 'receipt',
            'title': 'Receipt Transaction',
            'txn_date': txn_date.isoformat(),
        },
    )


@cashier_required
@day_open_required
def payment_transaction(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating transactions.')
        return redirect('accounting:vouchers')
    heads = (
        ChartOfAccounts.objects.filter(
            allow_transactions=True,
            is_active=True,
            related_table_name__in=PAYMENT_TABLES,
        )
        .exclude(account_code='')
        .order_by('code')
    )
    if request.method == 'POST':
        return _process_transaction(request, 'payment', heads)
    txn_date = get_transaction_date(request.current_branch)
    return render(
        request,
        'accounting/transaction.html',
        {
            'heads': heads,
            'txn_type': 'payment',
            'title': 'Payment Transaction',
            'txn_date': txn_date.isoformat(),
        },
    )


@cashier_required
@day_open_required
def loan_receipt_transaction(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating transactions.')
        return redirect('accounting:vouchers')
    heads = (
        ChartOfAccounts.objects.filter(
            allow_transactions=True,
            is_active=True,
            related_table_name__in=LOAN_RECEIPT_TABLES,
        )
        .exclude(account_code='')
        .order_by('code')
    )
    if request.method == 'POST':
        return _process_transaction(request, 'receipt', heads, show_interest=True)
    txn_date = get_transaction_date(request.current_branch)
    return render(
        request,
        'accounting/transaction.html',
        {
            'heads': heads,
            'txn_type': 'receipt',
            'title': 'Loan Receipt Transaction',
            'txn_date': txn_date.isoformat(),
            'show_interest': True,
        },
    )


@cashier_required
@day_open_required
def loan_payment_transaction(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating transactions.')
        return redirect('accounting:vouchers')
    heads = (
        ChartOfAccounts.objects.filter(
            allow_transactions=True,
            is_active=True,
            related_table_name__in=LOAN_TABLES,
        )
        .exclude(account_code='')
        .order_by('code')
    )
    if request.method == 'POST':
        return _process_transaction(request, 'payment', heads)
    txn_date = get_transaction_date(request.current_branch)
    return render(
        request,
        'accounting/transaction.html',
        {
            'heads': heads,
            'txn_type': 'payment',
            'title': 'Loan Payment Transaction',
            'txn_date': txn_date.isoformat(),
        },
    )


def _update_personal_account(head, account_number, amount, txn_type, entry_date, branch, user, journal_entry):
    """Update personal account balance when a receipt/payment targets a customer-linked GL head."""
    rt = head.related_table_name

    if rt in ('saving', 'current', 'security'):
        from apps.savings.models import AccountTransaction, SavingsAccount

        try:
            account = SavingsAccount.objects.select_for_update().get(account_no=account_number)
        except SavingsAccount.DoesNotExist:
            return

        if txn_type == 'receipt':
            account.current_balance += amount
            at_type = 'deposit'
        else:
            if account.current_balance - amount < account.minimum_balance:
                raise ValueError(
                    f'Insufficient balance in {account.account_no}. '
                    f'Available: {account.current_balance}, Minimum: {account.minimum_balance}'
                )
            account.current_balance -= amount
            at_type = 'withdrawal'
        account.save(update_fields=['current_balance', 'updated_at'])

        AccountTransaction.objects.create(
            account=account,
            txn_type=at_type,
            amount=amount,
            running_balance=account.current_balance,
            branch=branch,
            narration=f'{txn_type.title()} voucher {journal_entry.voucher_no}',
            voucher_no=journal_entry.voucher_no,
            txn_date=entry_date,
            value_date=entry_date,
            created_by=user,
        )

    elif rt in ('loan', 'advance'):
        from apps.loans.models import LoanAccount, LoanRepayment

        try:
            loan = LoanAccount.objects.select_for_update().get(loan_no=account_number)
        except LoanAccount.DoesNotExist:
            return

        if txn_type == 'receipt':
            loan.outstanding_principal = max(loan.outstanding_principal - amount, Decimal('0'))
            loan.save(update_fields=['outstanding_principal', 'updated_at'])
            LoanRepayment.objects.create(
                loan=loan,
                branch=branch,
                payment_date=entry_date,
                amount=amount,
                principal_adjusted=amount,
                interest_adjusted=Decimal('0'),
                receipt_no=journal_entry.voucher_no,
                created_by=user,
            )
        else:
            loan.outstanding_principal += amount
            loan.save(update_fields=['outstanding_principal', 'updated_at'])


def _reverse_personal_accounts(entry, reversal, user):
    """Reverse personal account balances when a receipt/payment voucher is cancelled."""
    from apps.savings.models import AccountTransaction, SavingsAccount

    savings_txns = AccountTransaction.objects.filter(
        voucher_no=entry.voucher_no,
        is_reversed=False,
    ).select_related('account')
    for stxn in savings_txns:
        account = SavingsAccount.objects.select_for_update().get(pk=stxn.account_id)
        if stxn.txn_type == 'deposit':
            account.current_balance -= stxn.amount
        elif stxn.txn_type == 'withdrawal':
            account.current_balance += stxn.amount
        account.save(update_fields=['current_balance', 'updated_at'])

        stxn.is_reversed = True
        stxn.save(update_fields=['is_reversed'])

        AccountTransaction.objects.create(
            account=account,
            txn_type='reversal',
            amount=stxn.amount,
            running_balance=account.current_balance,
            branch=entry.branch,
            narration=f'Reversal of voucher {entry.voucher_no}',
            voucher_no=reversal.voucher_no,
            txn_date=entry.entry_date,
            value_date=entry.entry_date,
            created_by=user,
            reversal_of=stxn,
        )

    from apps.loans.models import LoanAccount, LoanRepayment

    loan_repayments = LoanRepayment.objects.filter(
        receipt_no=entry.voucher_no,
    ).select_related('loan')
    for lr in loan_repayments:
        loan = LoanAccount.objects.select_for_update().get(pk=lr.loan_id)
        loan.outstanding_principal += lr.principal_adjusted
        loan.save(update_fields=['outstanding_principal', 'updated_at'])


def _post_side_effects(entry, user):
    """Update personal accounts and cashbook when a receipt/payment voucher is posted."""
    for line in entry.lines.select_related('gl_account'):
        if line.account_number and line.gl_account.related_table_name in CUSTOMER_ACCOUNT_TYPES:
            _update_personal_account(
                head=line.gl_account,
                account_number=line.account_number,
                amount=max(line.debit_amount, line.credit_amount),
                txn_type=entry.voucher_type,
                entry_date=entry.entry_date,
                branch=entry.branch,
                user=user,
                journal_entry=entry,
            )
    if entry.voucher_type in ('receipt', 'payment'):
        from apps.accounting.services import update_cashbook

        total = entry.total_amount
        if entry.voucher_type == 'receipt':
            update_cashbook(entry.branch, entry.entry_date, receipt_amount=total, payment_mode=entry.payment_mode)
        else:
            update_cashbook(entry.branch, entry.entry_date, payment_amount=total, payment_mode=entry.payment_mode)


def _process_transaction(request, txn_type, heads, show_interest=False):
    from apps.accounting.services import create_journal_entry
    from apps.accounts.permissions import is_date_locked

    entry_date_str = request.POST.get('entry_date', '')
    narration = request.POST.get('narration', '')
    raw_mode = request.POST.get('payment_mode', 'cash')
    payment_mode = raw_mode if raw_mode in ('cash', 'transfer', 'cheque', 'upi') else 'cash'
    cheque_no = request.POST.get('cheque_no', '').strip()
    cheque_date_str = request.POST.get('cheque_date', '').strip()
    bank_name = request.POST.get('bank_name', '').strip()
    try:
        total_forms = int(request.POST.get('lines-TOTAL_FORMS', 0))
    except (ValueError, TypeError):
        total_forms = 0

    try:
        entry_date = date.fromisoformat(entry_date_str)
    except (ValueError, TypeError):
        from apps.core.date_utils import get_transaction_date

        entry_date = get_transaction_date(request.current_branch)

    if is_date_locked(request.current_branch, entry_date):
        messages.error(request, 'Day-end has been completed for this date. No transactions allowed.')
        title = 'Receipt Transaction' if txn_type == 'receipt' else 'Payment Transaction'
        return render(
            request,
            'accounting/transaction.html',
            {'heads': heads, 'txn_type': txn_type, 'title': title},
        )

    gl_ids = set()
    for i in range(total_forms):
        gl_id = request.POST.get(f'lines-{i}-gl_account')
        if gl_id:
            try:
                gl_ids.add(int(gl_id))
            except ValueError:
                pass
    heads_map = ChartOfAccounts.objects.in_bulk(gl_ids)

    lines = []
    total_amount = Decimal('0')
    for i in range(total_forms):
        gl_id = request.POST.get(f'lines-{i}-gl_account')
        amount_str = request.POST.get(f'lines-{i}-amount', '0')
        desc = request.POST.get(f'lines-{i}-description', '')
        account_number = request.POST.get(f'lines-{i}-account_number', '').strip()
        if not gl_id or not amount_str:
            continue
        try:
            head = heads_map[int(gl_id)]
            amount = Decimal(amount_str)
        except (KeyError, InvalidOperation, ValueError):
            continue
        if amount <= 0:
            continue

        if head.related_table_name in CUSTOMER_ACCOUNT_TYPES and not account_number:
            messages.error(
                request,
                f'Account number is required for "{head.name}". Select the member account.',
            )
            title = 'Receipt Transaction' if txn_type == 'receipt' else 'Payment Transaction'
            return render(
                request,
                'accounting/transaction.html',
                {'heads': heads, 'txn_type': txn_type, 'title': title, 'txn_date': entry_date.isoformat()},
            )

        acct_no = account_number if account_number and head.related_table_name in CUSTOMER_ACCOUNT_TYPES else ''
        if txn_type == 'receipt':
            lines.append(
                {
                    'account_code': head.code,
                    'debit': Decimal('0'),
                    'credit': amount,
                    'narration': desc,
                    'account_number': acct_no,
                }
            )
        else:
            lines.append(
                {
                    'account_code': head.code,
                    'debit': amount,
                    'credit': Decimal('0'),
                    'narration': desc,
                    'account_number': acct_no,
                }
            )
        total_amount += amount

        if show_interest:
            interest_str = request.POST.get(f'lines-{i}-interest', '0')
            try:
                interest_amt = Decimal(interest_str)
            except InvalidOperation:
                interest_amt = Decimal('0')
            if interest_amt > 0:
                interest_head = ChartOfAccounts.objects.filter(
                    related_table_name='interest_received', is_active=True
                ).first()
                if interest_head:
                    lines.append(
                        {
                            'account_code': interest_head.code,
                            'debit': Decimal('0'),
                            'credit': interest_amt,
                            'narration': f'Interest on {head.name}',
                        }
                    )
                    total_amount += interest_amt

    if not lines:
        messages.error(request, 'No valid line items.')
        title = 'Receipt Transaction' if txn_type == 'receipt' else 'Payment Transaction'
        return render(
            request,
            'accounting/transaction.html',
            {
                'heads': heads,
                'txn_type': txn_type,
                'title': title,
            },
        )

    from apps.core.gl_utils import get_cash_code

    cash_code = get_cash_code(request.current_branch)
    cash_head = ChartOfAccounts.objects.filter(code=cash_code).first()
    if not cash_head:
        messages.error(request, 'Cash account head not found. Create it in Chart of Accounts first.')
        title = 'Receipt Transaction' if txn_type == 'receipt' else 'Payment Transaction'
        return render(
            request,
            'accounting/transaction.html',
            {
                'heads': heads,
                'txn_type': txn_type,
                'title': title,
            },
        )

    if txn_type == 'receipt':
        lines.append({'account_code': cash_head.code, 'debit': total_amount, 'credit': Decimal('0')})
    else:
        lines.append({'account_code': cash_head.code, 'debit': Decimal('0'), 'credit': total_amount})

    if txn_type == 'payment' and request.current_branch:
        from apps.accounting.models import CashbookMaster

        today_cb = CashbookMaster.objects.filter(
            txn_date=entry_date,
            branch=request.current_branch,
        ).first()
        if today_cb and today_cb.closing_balance < total_amount:
            messages.warning(
                request,
                f'Warning: Payment of ₹{total_amount} exceeds available cash balance (₹{today_cb.closing_balance}).',
            )

    cheque_date_val = None
    if cheque_date_str:
        try:
            cheque_date_val = date.fromisoformat(cheque_date_str)
        except (ValueError, TypeError):
            cheque_date_val = None

    if cheque_no and payment_mode in ('cheque', 'transfer'):
        cheque_info = f' [Cheque: {cheque_no}'
        if bank_name:
            cheque_info += f', Bank: {bank_name}'
        if cheque_date_str:
            cheque_info += f', Dt: {cheque_date_str}'
        cheque_info += ']'
        narration = (narration + cheque_info) if narration else cheque_info.strip()

    try:
        branch = request.current_branch
        with transaction.atomic():
            entry = create_journal_entry(
                entry_date=entry_date,
                voucher_type=txn_type,
                branch=branch,
                narration=narration,
                lines=lines,
                user=request.user,
                payment_mode=payment_mode,
            )
            if cheque_no and payment_mode in ('cheque', 'transfer'):
                entry.cheque_no = cheque_no
                entry.cheque_date = cheque_date_val
                entry.bank_name = bank_name
                entry.save(update_fields=['cheque_no', 'cheque_date', 'bank_name'])
        messages.success(request, f'{txn_type.title()} {entry.voucher_no} created. Pending approval.')
        return redirect('accounting:vouchers')
    except ValueError as e:
        messages.error(request, str(e))
        title = 'Receipt Transaction' if txn_type == 'receipt' else 'Payment Transaction'
        return render(
            request,
            'accounting/transaction.html',
            {
                'heads': heads,
                'txn_type': txn_type,
                'title': title,
            },
        )


@accountant_required
def cashbook_entry(request):
    heads = ChartOfAccounts.objects.filter(allow_transactions=True, is_active=True).order_by('name')

    from apps.core.date_utils import get_transaction_date

    cb_date = request.GET.get('date')
    if cb_date:
        try:
            cb_date = date.fromisoformat(cb_date)
        except ValueError:
            cb_date = get_transaction_date(request.current_branch)
    else:
        cb_date = get_transaction_date(request.current_branch)

    today_entries = (
        JournalEntry.objects.filter(
            entry_date=cb_date,
            voucher_type__in=['receipt', 'payment'],
            is_posted=True,
            is_reversed=False,
        )
        .prefetch_related('lines__gl_account')
        .select_related('created_by')
    )
    if not request.user.can_access_all_branches:
        today_entries = today_entries.filter(branch=request.current_branch)
    today_entries = today_entries.order_by('voucher_type', '-created_at')

    from .models import CashbookMaster

    receipts = today_entries.filter(voucher_type='receipt')
    payments = today_entries.filter(voucher_type='payment')

    receipt_cash = receipts.filter(payment_mode='cash').aggregate(
        total=Sum('lines__credit_amount'),
    )['total'] or Decimal('0')
    receipt_transfer = receipts.filter(payment_mode='transfer').aggregate(
        total=Sum('lines__credit_amount'),
    )['total'] or Decimal('0')
    receipt_total = receipt_cash + receipt_transfer

    payment_cash = payments.filter(payment_mode='cash').aggregate(
        total=Sum('lines__debit_amount'),
    )['total'] or Decimal('0')
    payment_transfer = payments.filter(payment_mode='transfer').aggregate(
        total=Sum('lines__debit_amount'),
    )['total'] or Decimal('0')
    payment_total = payment_cash + payment_transfer

    branch_filter = {}
    if not request.user.can_access_all_branches and request.current_branch:
        branch_filter['branch'] = request.current_branch
    prev_cb = (
        CashbookMaster.objects.filter(
            txn_date__lt=cb_date,
            **branch_filter,
        )
        .order_by('-txn_date')
        .first()
    )
    if prev_cb:
        opening_cash = prev_cb.closing_balance
    else:
        branch = getattr(request, 'current_branch', None)
        opening_cash = _cashbook_opening_balance(cb_date, branch)
    closing_cash = opening_cash + receipt_cash - payment_cash

    from apps.core.date_utils import get_fy_dates

    fy_start, fy_end = get_fy_dates()
    txn_date = get_transaction_date(request.current_branch)

    context = {
        'heads': heads,
        'today_entries': today_entries,
        'total_receipts': receipt_total,
        'total_payments': payment_total,
        'receipt_cash': receipt_cash,
        'receipt_transfer': receipt_transfer,
        'payment_cash': payment_cash,
        'payment_transfer': payment_transfer,
        'opening_cash': opening_cash,
        'closing_cash': closing_cash,
        'cash_in_hand': receipt_total - payment_total,
        'cb_date': cb_date,
        'today': txn_date,
        'fy_start': (fy_start or fy_start_fallback(txn_date)).isoformat(),
        'fy_end': (fy_end or txn_date).isoformat(),
    }

    if request.GET.get('format') == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="cashbook_{cb_date}.csv"'
        writer = csv.writer(response)
        writer.writerow(['Voucher No', 'Type', 'Date', 'Narration', 'Mode', 'Amount'])
        for entry in today_entries:
            total = sum(line.debit_amount for line in entry.lines.all())
            writer.writerow(
                [
                    entry.voucher_no,
                    entry.get_voucher_type_display(),
                    entry.entry_date,
                    entry.narration,
                    entry.get_payment_mode_display(),
                    total,
                ]
            )
        writer.writerow([])
        writer.writerow(['Summary', 'Cash', 'Transfer', 'Total'])
        writer.writerow(['Receipts', receipt_cash, receipt_transfer, receipt_total])
        writer.writerow(['Payments', payment_cash, payment_transfer, payment_total])
        writer.writerow(['Opening Cash', opening_cash])
        writer.writerow(['Closing Cash', closing_cash])
        return response

    return render(request, 'accounting/cashbook.html', context)


_HEAD_TREE_GROUP_ORDER = {'expense': 0, 'income': 1, 'liability': 2, 'asset': 3}
_HEAD_TREE_GROUP_LABELS = {
    'expense': 'EXPENDITURE',
    'income': 'INCOME',
    'liability': 'LIABILITIES',
    'asset': 'ASSETS',
}


def _build_head_tree(heads):
    import json

    categories = {}
    for h in heads:
        grp = h.account_group
        parent_name = h.parent.name if h.parent else grp.upper()
        if grp not in categories:
            categories[grp] = {}
        if parent_name not in categories[grp]:
            categories[grp][parent_name] = []
        categories[grp][parent_name].append(
            {
                'code': h.code,
                'name': h.name,
                'pk': str(h.pk),
                'group': grp,
            }
        )
    tree = []
    for grp in sorted(categories, key=lambda g: _HEAD_TREE_GROUP_ORDER.get(g, 99)):
        subs = []
        for parent_name, children in sorted(categories[grp].items()):
            subs.append({'name': parent_name, 'heads': children})
        tree.append(
            {
                'group': grp,
                'label': _HEAD_TREE_GROUP_LABELS.get(grp, grp.upper()),
                'subcategories': subs,
            }
        )
    return json.dumps(tree)


@accountant_required
@day_open_required
def voucher_create(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating vouchers.')
        return redirect('accounting:vouchers')
    if request.method == 'POST':
        form = VoucherForm(request.POST)
        if form.is_valid():
            from apps.accounting.services import create_journal_entry
            from apps.core.gl_utils import get_cash_code

            amount = form.cleaned_data['amount']
            head = form.cleaned_data['cashbook_head']
            entry_side = form.cleaned_data['entry_side']
            narration = form.cleaned_data['narration'] or ''
            cheque_no = form.cleaned_data.get('cheque_no', '')
            cheque_date_val = form.cleaned_data.get('cheque_date')

            if cheque_no:
                cheque_info = f' [Cheque: {cheque_no}'
                if cheque_date_val:
                    cheque_info += f', Dt: {cheque_date_val.isoformat()}'
                cheque_info += ']'
                narration = (narration + cheque_info) if narration else cheque_info.strip()

            branch = request.current_branch
            cash_code = get_cash_code(branch)
            if entry_side == 'debit':
                voucher_type = 'payment'
                lines = [
                    {'account_code': head.code, 'debit': amount, 'credit': Decimal('0')},
                    {'account_code': cash_code, 'debit': Decimal('0'), 'credit': amount},
                ]
            else:
                voucher_type = 'receipt'
                lines = [
                    {'account_code': head.code, 'debit': Decimal('0'), 'credit': amount},
                    {'account_code': cash_code, 'debit': amount, 'credit': Decimal('0')},
                ]

            try:
                with transaction.atomic():
                    entry = create_journal_entry(
                        entry_date=get_transaction_date(branch),
                        voucher_type=voucher_type,
                        branch=branch,
                        narration=narration,
                        lines=lines,
                        user=request.user,
                        payment_mode=form.cleaned_data['payment_mode'],
                    )
                    if cheque_no:
                        entry.cheque_no = cheque_no
                        entry.cheque_date = cheque_date_val
                        entry.save(update_fields=['cheque_no', 'cheque_date'])
                messages.success(request, f'Voucher {entry.voucher_no} created. Pending approval.')
                return redirect('accounting:vouchers')
            except ValueError as e:
                messages.error(request, str(e))
    else:
        form = VoucherForm()
    txn_date = get_transaction_date(request.current_branch)
    heads = (
        ChartOfAccounts.objects.filter(allow_transactions=True, is_active=True)
        .select_related('parent')
        .order_by('code')
    )
    tree = _build_head_tree(heads)
    return render(
        request,
        'accounting/voucher_create.html',
        {'form': form, 'txn_date': txn_date, 'heads': heads, 'head_tree': tree},
    )


@auditor_or_above
def chart_of_accounts_list(request):
    _ensure_coa_exists()
    heads = ChartOfAccounts.objects.filter(is_active=True).order_by('display_order', 'code')
    heads_by_id = {h.id: h for h in heads}
    children_map = {}
    roots = []
    for head in heads:
        if head.parent_id and head.parent_id in heads_by_id:
            children_map.setdefault(head.parent_id, []).append(head)
        else:
            roots.append(head)

    def build_tree(node_list, depth=0, ancestors=None):
        if ancestors is None:
            ancestors = []
        result = []
        for node in node_list:
            has_children = node.id in children_map
            result.append(
                {
                    'head': node,
                    'depth': depth,
                    'has_children': has_children,
                    'ancestors': list(ancestors),
                }
            )
            if has_children:
                result.extend(build_tree(children_map[node.id], depth + 1, ancestors + [node.id]))
        return result

    groups = {}
    for head in roots:
        group = head.get_account_group_display()
        groups.setdefault(group, [])
        groups[group].extend(build_tree([head]))
    return render(request, 'accounting/heads_list.html', {'groups': groups, 'total': heads.count()})


def _next_head_code(group):
    """Return the next available head code for the given account_group."""
    prefix_map = {'asset': '1', 'liability': '2', 'income': '3', 'expense': '4'}
    prefix = prefix_map.get(group, '9')
    last = (
        ChartOfAccounts.objects.filter(code__startswith=prefix, code__regex=r'^\d+$')
        .order_by('-code')
        .values_list('code', flat=True)
        .first()
    )
    if last:
        return str(int(last) + 1)
    return prefix + '0' * (4 - len(prefix))


@admin_required
def next_head_code_ajax(request):
    group = request.GET.get('group', '')
    if group not in dict(ChartOfAccounts.ACCOUNT_GROUP_CHOICES):
        return JsonResponse({'code': ''})
    return JsonResponse({'code': _next_head_code(group)})


@admin_required
def parent_head_info_ajax(request):
    pk = request.GET.get('pk', '')
    if not pk:
        return JsonResponse({'group': ''})
    head = ChartOfAccounts.objects.filter(pk=pk, is_active=True).first()
    if not head:
        return JsonResponse({'group': ''})
    return JsonResponse({'group': head.account_group})


def _next_account_code():
    """Return the next available 3-digit account_code."""
    last = (
        ChartOfAccounts.objects.filter(account_code__regex=r'^\d{3}$')
        .order_by('-account_code')
        .values_list('account_code', flat=True)
        .first()
    )
    if last:
        return str(int(last) + 1).zfill(3)
    return '100'


GROUP_RELATED_TABLE_MAP = {
    'asset': 'general',
    'liability': 'general',
    'income': 'interest_received',
    'expense': 'interest_paid',
}

GROUP_REPORT_MAP = {
    'asset': 'balance_sheet',
    'liability': 'balance_sheet',
    'income': 'profit_loss',
    'expense': 'profit_loss',
}


@admin_required
def chart_of_accounts_create(request):
    if request.method == 'POST':
        form = ChartOfAccountsForm(request.POST)
        if form.is_valid():
            head = form.save(commit=False)
            if head.parent_id:
                head.account_group = head.parent.account_group
            head.code = _next_head_code(head.account_group)
            head.account_code = _next_account_code()
            if head.parent_id and head.parent.related_table_name not in ('group', 'general', ''):
                head.related_table_name = head.parent.related_table_name
            else:
                head.related_table_name = GROUP_RELATED_TABLE_MAP.get(head.account_group, 'general')
            head.report_position = GROUP_REPORT_MAP.get(head.account_group, 'balance_sheet')
            head.allow_transactions = True
            head.save()
            messages.success(request, f'Account head "{head.name}" created with code {head.code}.')
            return redirect('accounting:heads')
    else:
        form = ChartOfAccountsForm()
    return render(request, 'accounting/heads_form.html', {'form': form, 'title': 'Create Account Head'})


@admin_required
def chart_of_accounts_edit(request, pk):
    head = get_object_or_404(ChartOfAccounts, pk=pk)
    if request.method == 'POST':
        form = ChartOfAccountsForm(request.POST, instance=head)
        if form.is_valid():
            form.save()
            messages.success(request, 'Account head updated.')
            return redirect('accounting:heads')
    else:
        form = ChartOfAccountsForm(instance=head)
    return render(request, 'accounting/heads_form.html', {'form': form, 'title': f'Edit: {head.name}', 'head': head})


@auditor_or_above
def general_ledger(request):
    from apps.core.date_utils import get_fy_dates, get_transaction_date

    account_code = request.GET.get('account')
    txn_date = get_transaction_date(request.current_branch)
    fy_start, fy_end = get_fy_dates()
    from_date = request.GET.get('from_date') or (fy_start or fy_start_fallback(txn_date)).isoformat()
    to_date = request.GET.get('to_date') or txn_date.isoformat()
    heads = ChartOfAccounts.objects.filter(
        allow_transactions=True,
        is_active=True,
    ).order_by('code')

    mode = request.GET.get('mode', 'detail')
    context = {
        'heads': heads,
        'selected_account': account_code,
        'from_date': from_date,
        'to_date': to_date,
        'mode': mode,
        'fy_start': (fy_start or fy_start_fallback(txn_date)).isoformat(),
        'fy_end': (fy_end or txn_date).isoformat(),
    }
    if account_code and from_date and to_date:
        from apps.accounting.services import get_ledger, get_ledger_short

        branch = None if request.user.can_access_all_branches else request.current_branch
        try:
            if mode == 'short':
                result = get_ledger_short(account_code, from_date, to_date, branch=branch)
            else:
                result = get_ledger(account_code, from_date, to_date, branch=branch)
            context['result'] = result

            if request.GET.get('format') == 'csv' and result:
                response = HttpResponse(content_type='text/csv')
                suffix = '_short' if mode == 'short' else ''
                response['Content-Disposition'] = (
                    f'attachment; filename="ledger_{account_code}{suffix}_{from_date}_to_{to_date}.csv"'
                )
                writer = csv.writer(response)
                if mode == 'short':
                    writer.writerow(['Month', 'Debit', 'Credit', 'Balance'])
                    for txn in result.get('entries', []):
                        writer.writerow([txn['month'].strftime('%b %Y'), txn['debit'], txn['credit'], txn['balance']])
                else:
                    writer.writerow(['Date', 'Voucher', 'Narration', 'Debit', 'Credit', 'Balance'])
                    for txn in result.get('entries', []):
                        writer.writerow(
                            [
                                txn['date'],
                                txn['voucher_no'],
                                txn['narration'],
                                txn['debit'],
                                txn['credit'],
                                txn['balance'],
                            ]
                        )
                return response

        except ChartOfAccounts.DoesNotExist:
            messages.error(request, 'Account head not found.')

    return render(request, 'accounting/general_ledger.html', context)


@auditor_or_above
def day_book(request):
    from apps.core.date_utils import get_transaction_date

    book_date = request.GET.get('date')
    if book_date:
        try:
            book_date = date.fromisoformat(book_date)
        except ValueError:
            book_date = get_transaction_date(request.current_branch)
    else:
        book_date = get_transaction_date(request.current_branch)

    entries = (
        JournalEntry.objects.filter(
            entry_date=book_date,
            is_posted=True,
            is_reversed=False,
        )
        .prefetch_related('lines__gl_account')
        .select_related('branch', 'created_by')
    )
    if not request.user.can_access_all_branches:
        entries = entries.filter(branch=request.current_branch)
    entries = entries.order_by('voucher_type', 'created_at')

    side = request.GET.get('side', 'all')

    if side == 'credit':
        entries = [e for e in entries if e.voucher_type == 'receipt']
    elif side == 'debit':
        entries = [e for e in entries if e.voucher_type == 'payment']

    total_debit = sum(line.debit_amount for entry in entries for line in entry.lines.all())
    total_credit = sum(line.credit_amount for entry in entries for line in entry.lines.all())

    from collections import defaultdict

    head_counts = defaultdict(
        lambda: {'name': '', 'code': '', 'count': 0, 'debit': Decimal('0'), 'credit': Decimal('0')}
    )
    for entry in entries:
        for line in entry.lines.all():
            key = line.gl_account.code
            head_counts[key]['name'] = line.gl_account.name
            head_counts[key]['code'] = line.gl_account.code
            head_counts[key]['debit'] += line.debit_amount
            head_counts[key]['credit'] += line.credit_amount
            head_counts[key]['count'] += 1
    head_summary = sorted(head_counts.values(), key=lambda x: x['code'])

    if request.GET.get('format') == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="day_book_{book_date}.csv"'
        writer = csv.writer(response)
        writer.writerow(['Voucher No', 'Type', 'Narration', 'Account', 'Debit', 'Credit', 'Created By'])
        for entry in entries:
            for line in entry.lines.all():
                writer.writerow(
                    [
                        entry.voucher_no,
                        entry.get_voucher_type_display(),
                        entry.narration,
                        line.gl_account.name,
                        line.debit_amount,
                        line.credit_amount,
                        entry.created_by.get_full_name() if entry.created_by else '',
                    ]
                )
        return response

    from apps.core.date_utils import get_fy_dates

    fy_start, fy_end = get_fy_dates()
    txn_date = get_transaction_date(request.current_branch)

    return render(
        request,
        'accounting/day_book.html',
        {
            'book_date': book_date,
            'entries': entries,
            'today': txn_date,
            'side': side,
            'total_debit': total_debit,
            'total_credit': total_credit,
            'head_summary': head_summary,
            'fy_start': (fy_start or fy_start_fallback(txn_date)).isoformat(),
            'fy_end': (fy_end or txn_date).isoformat(),
        },
    )


@auditor_or_above
def interest_master_list(request):
    slabs = InterestMaster.objects.select_related('account_head').order_by('account_head__code', 'min_period')
    grouped = {}
    for slab in slabs:
        key = slab.account_head_id
        if key not in grouped:
            grouped[key] = {'head': slab.account_head, 'slabs': []}
        grouped[key]['slabs'].append(slab)
    return render(request, 'accounting/interest_master_list.html', {'groups': grouped.values(), 'total': slabs.count()})


@admin_required
def interest_master_create(request):
    next_url = request.POST.get('next') or request.GET.get('next', '')
    if request.method == 'POST':
        form = InterestMasterForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Interest slab created.')
            if next_url and next_url.startswith('/'):
                return redirect(next_url)
            return redirect('accounting:interest_master')
    else:
        initial = {}
        head_id = request.GET.get('head')
        if head_id:
            initial['account_head'] = head_id
        form = InterestMasterForm(initial=initial)
    return render(
        request,
        'accounting/interest_master_form.html',
        {
            'form': form,
            'title': 'Create Interest Slab',
            'next_url': next_url,
        },
    )


def _cashbook_opening_balance(before_date, branch):
    """Cash position before a given date from GL opening balance + JE movements."""
    from apps.core.gl_utils import get_cash_code

    cash_code = get_cash_code(branch)
    cash_head = ChartOfAccounts.objects.filter(code=cash_code).first()
    base = cash_head.opening_balance if cash_head else Decimal('0')

    pre_jes = JournalEntry.objects.filter(
        entry_date__lt=before_date,
        voucher_type__in=['receipt', 'payment'],
        is_posted=True,
        is_reversed=False,
    )
    if branch:
        pre_jes = pre_jes.filter(branch=branch)
    pre = pre_jes.values('voucher_type').annotate(total=Sum('lines__debit_amount'))
    for row in pre:
        if row['voucher_type'] == 'receipt':
            base += row['total'] or Decimal('0')
        else:
            base -= row['total'] or Decimal('0')
    return base


def _cashbook_from_journal_entries(from_date, to_date, branch):
    """Build daily cashbook from JournalEntries (covers imported + manual data)."""
    from collections import defaultdict
    from types import SimpleNamespace

    from apps.branches.models import Branch

    je_qs = JournalEntry.objects.filter(
        entry_date__gte=from_date,
        entry_date__lte=to_date,
        voucher_type__in=['receipt', 'payment'],
        is_posted=True,
        is_reversed=False,
    )
    if branch:
        je_qs = je_qs.filter(branch=branch)

    daily = (
        je_qs.values('entry_date', 'branch_id', 'voucher_type')
        .annotate(total=Sum('lines__debit_amount'))
        .order_by('entry_date', 'branch_id')
    )

    day_data = defaultdict(lambda: defaultdict(lambda: {'receipts': Decimal('0'), 'payments': Decimal('0')}))
    branch_ids = set()
    for row in daily:
        d, bid = row['entry_date'], row['branch_id']
        branch_ids.add(bid)
        if row['voucher_type'] == 'receipt':
            day_data[d][bid]['receipts'] += row['total'] or Decimal('0')
        else:
            day_data[d][bid]['payments'] += row['total'] or Decimal('0')

    if not day_data:
        return [], Decimal('0'), Decimal('0')

    branches_map = {b.id: b for b in Branch.objects.filter(id__in=branch_ids)}

    running = {}
    for bid in branch_ids:
        b_obj = branches_map.get(bid)
        running[bid] = _cashbook_opening_balance(from_date, b_obj if branch else None)

    entries = []
    for d in sorted(day_data.keys()):
        for bid in sorted(day_data[d].keys()):
            r = day_data[d][bid]['receipts']
            p = day_data[d][bid]['payments']
            opening = running.get(bid, Decimal('0'))
            closing = opening + r - p
            running[bid] = closing
            entries.append(
                SimpleNamespace(
                    txn_date=d,
                    branch=branches_map.get(bid),
                    opening_balance=opening,
                    total_receipts=r,
                    total_payments=p,
                    closing_balance=closing,
                    is_closed=True,
                )
            )

    total_r = sum(e.total_receipts for e in entries)
    total_p = sum(e.total_payments for e in entries)
    return entries, total_r, total_p


@auditor_or_above
def cashbook_report(request):
    from apps.core.date_utils import get_fy_dates, get_transaction_date

    txn_date = get_transaction_date(request.current_branch)
    fy_start, fy_end = get_fy_dates()
    default_from = (fy_start or txn_date.replace(day=1)).isoformat()
    default_to = txn_date.isoformat()

    from_date = request.GET.get('from_date', default_from)
    to_date = request.GET.get('to_date', default_to)
    branch = None if request.user.can_access_all_branches else request.current_branch

    context = {
        'from_date': from_date,
        'to_date': to_date,
        'fy_start': (fy_start or txn_date.replace(day=1)).isoformat(),
        'fy_end': (fy_end or txn_date).isoformat(),
    }
    if from_date and to_date:
        entries, total_r, total_p = _cashbook_from_journal_entries(from_date, to_date, branch)
        context['entries'] = entries
        context['total_receipts'] = total_r
        context['total_payments'] = total_p

        if request.GET.get('format') == 'csv':
            response = HttpResponse(content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="cashbook_summary_{from_date}_to_{to_date}.csv"'
            writer = csv.writer(response)
            writer.writerow(['Date', 'Opening Balance', 'Receipts', 'Payments', 'Closing Balance'])
            for e in entries:
                writer.writerow([e.txn_date, e.opening_balance, e.total_receipts, e.total_payments, e.closing_balance])
            return response

    return render(request, 'accounting/cashbook_report.html', context)


@admin_required
def opening_balance_update(request):
    heads = ChartOfAccounts.objects.filter(
        allow_transactions=True,
        is_active=True,
    ).order_by('account_group', 'display_order', 'code')

    total_debit = sum(h.opening_balance for h in heads if h.opening_balance and h.account_group in ('asset', 'expense'))
    total_credit = sum(
        h.opening_balance for h in heads if h.opening_balance and h.account_group in ('liability', 'income')
    )
    heads_with_balance = sum(1 for h in heads if h.opening_balance)

    if request.method == 'POST':
        head_id = request.POST.get('head_id')
        new_balance = request.POST.get('opening_balance', '').strip()

        if not head_id:
            messages.error(request, 'Please select an account head.')
            return redirect('accounting:opening_balance')
        if not new_balance:
            messages.error(request, 'Please enter an opening balance amount.')
            return redirect('accounting:opening_balance')
        try:
            amount = Decimal(new_balance)
        except InvalidOperation:
            messages.error(request, 'Invalid amount. Enter a valid number.')
            return redirect('accounting:opening_balance')
        if amount < 0:
            messages.error(request, 'Opening balance cannot be negative.')
            return redirect('accounting:opening_balance')

        try:
            head = ChartOfAccounts.objects.get(pk=head_id)
        except ChartOfAccounts.DoesNotExist:
            messages.error(request, 'Selected account head not found.')
            return redirect('accounting:opening_balance')

        old_balance = head.opening_balance
        head.opening_balance = amount
        head.save(update_fields=['opening_balance'])

        from apps.audit.services import log_action

        log_action(
            user=request.user,
            branch=getattr(request, 'current_branch', None),
            action='update',
            table_name='ChartOfAccounts',
            record_id=head.pk,
            old_values={'opening_balance': str(old_balance)},
            new_values={'opening_balance': str(amount)},
            ip_address=request.META.get('REMOTE_ADDR'),
        )
        messages.success(
            request,
            f'Opening balance for {head.code} — {head.name} updated: ₹{old_balance} → ₹{amount}',
        )
        return redirect('accounting:opening_balance')

    return render(
        request,
        'accounting/opening_balance.html',
        {
            'heads': heads,
            'total_debit': total_debit,
            'total_credit': total_credit,
            'ob_difference': abs(total_debit - total_credit),
            'ob_balanced': total_debit == total_credit,
            'heads_with_balance': heads_with_balance,
        },
    )


@admin_required
def interest_master_edit(request, pk):
    slab = get_object_or_404(InterestMaster, pk=pk)
    if request.method == 'POST':
        form = InterestMasterForm(request.POST, instance=slab)
        if form.is_valid():
            form.save()
            messages.success(request, 'Interest slab updated.')
            return redirect('accounting:interest_master')
    else:
        form = InterestMasterForm(instance=slab)
    return render(request, 'accounting/interest_master_form.html', {'form': form, 'title': f'Edit: {slab}'})


@accountant_required
@day_open_required
def voucher_edit(request, pk):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before editing vouchers.')
        return redirect('accounting:vouchers')
    entry = get_object_or_404(
        JournalEntry.objects.prefetch_related('lines__gl_account'),
        pk=pk,
    )
    if not has_branch_access(request, entry.branch):
        messages.error(request, 'You do not have access to this voucher.')
        return redirect('accounting:vouchers')
    if entry.is_reversed:
        messages.error(request, 'Cannot edit a reversed voucher.')
        return redirect('accounting:vouchers')
    if entry.is_posted:
        messages.error(request, 'Cannot edit a posted voucher. Cancel it first, then re-create.')
        return redirect('accounting:vouchers')
    if entry.is_rejected:
        messages.error(request, 'Cannot edit a rejected voucher.')
        return redirect('accounting:vouchers')
    if entry.entry_date != get_transaction_date(request.current_branch):
        messages.error(request, 'Can only edit vouchers from the current working day.')
        return redirect('accounting:vouchers')

    from apps.accounts.permissions import is_date_locked

    if is_date_locked(request.current_branch, entry.entry_date):
        messages.error(request, 'Day-end has been completed. This voucher cannot be modified.')
        return redirect('accounting:vouchers')

    lines = entry.lines.all()
    debit_line = lines.filter(debit_amount__gt=0).first()
    credit_line = lines.filter(credit_amount__gt=0).first()
    if not debit_line or not credit_line:
        messages.error(request, 'This voucher has complex line structure and cannot be edited from here.')
        return redirect('accounting:vouchers')

    if request.method == 'POST':
        form = VoucherForm(request.POST)
        if form.is_valid():
            from apps.accounting.services import create_journal_entry, reject_journal_entry

            try:
                with transaction.atomic():
                    reject_journal_entry(entry, request.user)
                    new_amount = form.cleaned_data['amount']
                    new_type = form.cleaned_data['voucher_type']
                    new_entry = create_journal_entry(
                        entry_date=get_transaction_date(request.current_branch),
                        voucher_type=new_type,
                        branch=request.current_branch,
                        narration=form.cleaned_data['narration'],
                        lines=[
                            {
                                'account_code': form.cleaned_data['debit_account'].code,
                                'debit': new_amount,
                                'credit': Decimal('0'),
                            },
                            {
                                'account_code': form.cleaned_data['credit_account'].code,
                                'debit': Decimal('0'),
                                'credit': new_amount,
                            },
                        ],
                        user=request.user,
                        reference_type='modification',
                        reference_id=entry.pk,
                    )
                messages.success(request, f'Voucher modified. Old: {entry.voucher_no} → New: {new_entry.voucher_no}')
                return redirect('accounting:vouchers')
            except ValueError as e:
                messages.error(request, str(e))
    else:
        amount = debit_line.debit_amount
        form = VoucherForm(
            initial={
                'voucher_type': entry.voucher_type,
                'narration': entry.narration,
                'debit_account': debit_line.gl_account,
                'credit_account': credit_line.gl_account,
                'amount': amount,
            }
        )

    return render(
        request,
        'accounting/voucher_create.html',
        {
            'form': form,
            'title': f'Modify Voucher: {entry.voucher_no}',
            'is_edit': True,
        },
    )


@manager_required
@day_open_required
def voucher_cancel(request, pk):
    entry = get_object_or_404(
        JournalEntry.objects.prefetch_related('lines__gl_account'),
        pk=pk,
    )
    if not has_branch_access(request, entry.branch):
        messages.error(request, 'You do not have access to this voucher.')
        return redirect('accounting:vouchers')

    from apps.accounts.permissions import is_date_locked

    branch = getattr(request, 'current_branch', None) or entry.branch
    if is_date_locked(branch, entry.entry_date):
        messages.error(request, 'Day-end has been completed. This voucher cannot be cancelled.')
        return redirect('accounting:vouchers')

    if request.method == 'POST':
        if entry.is_reversed:
            messages.error(request, 'This voucher is already reversed/cancelled.')
            return redirect('accounting:vouchers')
        if not entry.is_posted:
            messages.error(request, 'This voucher is not posted and cannot be cancelled.')
            return redirect('accounting:vouchers')

        from apps.accounting.services import reverse_journal_entry, update_cashbook

        try:
            with transaction.atomic():
                cancel_amount = sum(line.debit_amount for line in entry.lines.all())
                reversal = reverse_journal_entry(entry, request.user)
                if entry.voucher_type in ('receipt', 'payment') and cancel_amount > 0:
                    if entry.voucher_type == 'receipt':
                        update_cashbook(
                            branch, entry.entry_date, payment_amount=cancel_amount, payment_mode=entry.payment_mode
                        )
                    else:
                        update_cashbook(
                            branch, entry.entry_date, receipt_amount=cancel_amount, payment_mode=entry.payment_mode
                        )
                _reverse_personal_accounts(entry, reversal, request.user)
            messages.success(request, f'Voucher {entry.voucher_no} cancelled. Reversal: {reversal.voucher_no}')
        except ValueError as e:
            messages.error(request, str(e))

        return redirect('accounting:vouchers')

    lines = entry.lines.all()
    return render(
        request,
        'accounting/voucher_cancel.html',
        {
            'entry': entry,
            'lines': lines,
        },
    )


@cashier_required
def account_search(request):
    """AJAX endpoint: search customer accounts by GL head type and query string."""
    q = request.GET.get('q', '').strip()
    head_id = request.GET.get('head_id', '')

    try:
        head = ChartOfAccounts.objects.get(id=int(head_id))
    except (ChartOfAccounts.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'results': []})

    results = []
    rt = head.related_table_name
    q_filter = models.Q()
    if q:
        q_filter = (
            models.Q(account_no__icontains=q)
            | models.Q(member__name__icontains=q)
            | models.Q(member__member_no__icontains=q)
        )

    if rt in ('saving', 'current', 'security'):
        from apps.savings.models import SavingsAccount

        type_map = {'saving': 'savings', 'current': 'current', 'security': 'security'}
        qs = (
            SavingsAccount.objects.filter(status='active', account_type=type_map.get(rt, 'savings'))
            .filter(q_filter)
            .select_related('member')[:20]
        )
        results = [{'number': a.account_no, 'name': a.member.name, 'balance': str(a.current_balance)} for a in qs]

    elif rt in ('loan', 'advance'):
        from apps.loans.models import LoanAccount

        if q:
            q_filter = (
                models.Q(loan_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        qs = LoanAccount.objects.filter(status__in=['disbursed', 'npa']).filter(q_filter).select_related('member')[:20]
        results = [{'number': a.loan_no, 'name': a.member.name, 'balance': str(a.outstanding_principal)} for a in qs]

    elif rt in ('agent', 'client'):
        from apps.agents.models import PigmmyAccount

        if q:
            q_filter = (
                models.Q(account_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        qs = PigmmyAccount.objects.filter(status='active').filter(q_filter).select_related('member')[:20]
        results = [{'number': a.account_no, 'name': a.member.name, 'balance': str(a.current_balance)} for a in qs]

    elif rt == 'fixed':
        from apps.deposits.models import FixedDeposit

        if q:
            q_filter = (
                models.Q(fd_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        qs = FixedDeposit.objects.filter(status='active').filter(q_filter).select_related('member')[:20]
        results = [{'number': a.fd_no, 'name': a.member.name, 'balance': str(a.deposit_amount)} for a in qs]

    elif rt == 'recurring':
        from apps.deposits.models import RecurringDeposit

        if q:
            q_filter = (
                models.Q(rd_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        qs = RecurringDeposit.objects.filter(status='active').filter(q_filter).select_related('member')[:20]
        results = [{'number': a.rd_no, 'name': a.member.name, 'balance': str(a.monthly_installment)} for a in qs]

    elif rt == 'shares':
        from apps.shares.models import ShareHolding

        if q:
            q_filter = models.Q(member__name__icontains=q) | models.Q(member__member_no__icontains=q)
        qs = ShareHolding.objects.filter(status='active').filter(q_filter).select_related('member')[:20]
        results = [
            {'number': f'SH-{a.member.member_no}', 'name': a.member.name, 'balance': str(a.total_amount)} for a in qs
        ]

    return JsonResponse({'results': results})


# ---------------------------------------------------------------------------
# Unified Account Master
# ---------------------------------------------------------------------------


@cashier_required
def account_master(request):
    """Unified view of ALL accounts — SB, FD, RD, Loan, Shares, Pigmmy, Agent."""
    from django.core.paginator import Paginator

    from apps.agents.models import Agent, PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.loans.models import LoanAccount
    from apps.savings.models import SavingsAccount
    from apps.shares.models import ShareHolding

    q = request.GET.get('q', '').strip()
    type_filter = request.GET.get('type', '')
    status_filter = request.GET.get('status', '')

    type_labels = {
        'SB': 'Savings',
        'FD': 'Fixed Deposit',
        'RD': 'Recurring Deposit',
        'Loan': 'Loan',
        'Shares': 'Shares',
        'Pigmmy': 'Pigmmy',
        'Agent': 'Agent',
    }

    def _status_class(status):
        m = {
            'active': ('Running', 'bg-green-100 text-green-700'),
            'running': ('Running', 'bg-green-100 text-green-700'),
            'closed': ('Closed', 'bg-gray-100 text-gray-600'),
            'matured': ('Matured', 'bg-gray-100 text-gray-600'),
            'frozen': ('Frozen', 'bg-blue-100 text-blue-700'),
            'dormant': ('Dormant', 'bg-yellow-100 text-yellow-700'),
            'disbursed': ('Running', 'bg-green-100 text-green-700'),
            'npa': ('NPA', 'bg-red-100 text-red-700'),
            'surrendered': ('Closed', 'bg-gray-100 text-gray-600'),
            'inactive': ('Closed', 'bg-gray-100 text-gray-600'),
            'terminated': ('Closed', 'bg-gray-100 text-gray-600'),
        }
        label, css = m.get(status, (status.title(), 'bg-gray-100 text-gray-600'))
        return label, css

    def _normalise_status(status):
        running = {'active', 'running', 'disbursed'}
        closed_set = {'closed', 'matured', 'surrendered', 'inactive', 'terminated'}
        frozen_set = {'frozen', 'dormant'}
        npa_set = {'npa'}
        if status in running:
            return 'running'
        if status in closed_set:
            return 'closed'
        if status in frozen_set:
            return 'frozen'
        if status in npa_set:
            return 'npa'
        return status

    rows = []

    def _add(acct_no, member_name, member_no, member_pk, acct_type, balance, status, opened, detail_url, gl_code=''):
        norm = _normalise_status(status)
        if status_filter and status_filter != norm:
            return
        if type_filter and type_filter != acct_type:
            return
        if q:
            haystack = f'{acct_no} {member_name} {member_no} {gl_code}'.lower()
            if q.lower() not in haystack:
                return
        label, css = _status_class(status)
        rows.append(
            {
                'account_no': acct_no,
                'member_name': member_name,
                'member_no': member_no,
                'member_pk': member_pk,
                'type': acct_type,
                'type_label': type_labels.get(acct_type, acct_type),
                'gl_code': gl_code,
                'balance': balance,
                'status': status,
                'status_label': label,
                'status_css': css,
                'norm_status': norm,
                'opened': opened,
                'detail_url': detail_url,
            }
        )

    from django.urls import reverse

    if not type_filter or type_filter == 'SB':
        for a in SavingsAccount.objects.select_related('member', 'gl_head').all():
            _add(
                a.account_no,
                a.member.name,
                a.member.member_no,
                a.member.pk,
                'SB',
                a.current_balance,
                a.status,
                a.opening_date,
                reverse('savings:detail', args=[a.pk]),
                gl_code=a.gl_head.code if a.gl_head else '',
            )

    if not type_filter or type_filter == 'FD':
        for a in FixedDeposit.objects.select_related('member', 'gl_head').all():
            _add(
                a.fd_no,
                a.member.name,
                a.member.member_no,
                a.member.pk,
                'FD',
                a.deposit_amount,
                a.status,
                a.start_date,
                reverse('deposits:fd_detail', args=[a.pk]),
                gl_code=a.gl_head.code if a.gl_head else '',
            )

    if not type_filter or type_filter == 'RD':
        for a in RecurringDeposit.objects.select_related('member', 'gl_head').all():
            _add(
                a.rd_no,
                a.member.name,
                a.member.member_no,
                a.member.pk,
                'RD',
                a.monthly_installment,
                a.status,
                a.start_date,
                reverse('deposits:rd_detail', args=[a.pk]),
                gl_code=a.gl_head.code if a.gl_head else '',
            )

    if not type_filter or type_filter == 'Loan':
        for a in LoanAccount.objects.select_related('member', 'gl_head').all():
            _add(
                a.loan_no,
                a.member.name,
                a.member.member_no,
                a.member.pk,
                'Loan',
                a.outstanding_principal,
                a.status,
                a.disbursed_date or a.applied_date,
                reverse('loans:detail', args=[a.pk]),
                gl_code=a.gl_head.code if a.gl_head else '',
            )

    shares_head = ChartOfAccounts.objects.filter(related_table_name='shares').first()
    if not type_filter or type_filter == 'Shares':
        for a in ShareHolding.objects.select_related('member').all():
            _add(
                f'SH-{a.member.member_no}',
                a.member.name,
                a.member.member_no,
                a.member.pk,
                'Shares',
                a.total_amount,
                a.status,
                a.purchase_date,
                reverse('shares:list'),
                gl_code=shares_head.code if shares_head else '',
            )

    pigmmy_head = ChartOfAccounts.objects.filter(related_table_name='client').first()
    if not type_filter or type_filter == 'Pigmmy':
        for a in PigmmyAccount.objects.select_related('member').all():
            _add(
                a.account_no,
                a.member.name,
                a.member.member_no,
                a.member.pk,
                'Pigmmy',
                a.current_balance,
                a.status,
                a.opening_date,
                reverse('agents:pigmmy_detail', args=[a.pk]),
                gl_code=pigmmy_head.code if pigmmy_head else '',
            )

    agent_head = ChartOfAccounts.objects.filter(related_table_name='agent').first()
    if not type_filter or type_filter == 'Agent':
        for a in Agent.objects.select_related('member').all():
            _add(
                a.agent_code,
                a.member.name,
                a.member.member_no,
                a.member.pk,
                'Agent',
                a.security_deposit_amount,
                a.status,
                a.joining_date,
                reverse('agents:detail', args=[a.pk]),
                gl_code=agent_head.code if agent_head else '',
            )

    rows.sort(key=lambda r: r['account_no'])
    paginator = Paginator(rows, 50)
    page = paginator.get_page(request.GET.get('page'))

    type_counts = {}
    for t in type_labels:
        type_counts[t] = sum(1 for r in rows if r['type'] == t) if type_filter == '' else 0
    if not type_filter:
        for r in rows:
            type_counts[r['type']] = type_counts.get(r['type'], 0)

    status_counts = {}
    for r in rows:
        s = r['norm_status']
        status_counts[s] = status_counts.get(s, 0) + 1

    return render(
        request,
        'accounting/account_master.html',
        {
            'title': 'Account Master',
            'accounts': page,
            'paginator': paginator,
            'q': q,
            'type_filter': type_filter,
            'status_filter': status_filter,
            'type_labels': type_labels,
            'total_count': len(rows),
        },
    )
