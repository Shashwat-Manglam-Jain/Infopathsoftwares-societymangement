import csv
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import models, transaction
from django.db.models import Q, Sum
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

_RECEIPT_RELATED = ('saving', 'current', 'security', 'fixed', 'recurring', 'shares', 'share_capital', 'dividend')
_PAYMENT_RELATED = (
    'saving',
    'current',
    'security',
    'fixed',
    'recurring',
    'shares',
    'share_capital',
    'dividend',
    'client',
    'agent',
)


def _ensure_coa_exists():
    """Ensure all default Chart of Accounts heads exist for the current tenant."""
    import logging

    logger = logging.getLogger(__name__)
    try:
        from apps.accounting.initial_coa import DEFAULT_CHART_OF_ACCOUNTS, setup_chart_of_accounts
        from apps.branches.models import Branch

        existing_codes = set(ChartOfAccounts.objects.values_list('code', flat=True))
        expected_codes = {item['code'] for item in DEFAULT_CHART_OF_ACCOUNTS}
        if expected_codes <= existing_codes:
            return

        branches = list(Branch.objects.all())
        setup_chart_of_accounts(branches=branches or None)
        logger.info('COA heads for tenant: %d total', ChartOfAccounts.objects.count())
    except Exception:
        logger.exception('Failed to ensure COA heads')


_GROUP_ROOT_CODES = {
    'asset': 'S001',
    'liability': 'L001',
    'income': 'I001',
    'expense': 'E001',
    'equity': 'L001',
}


def _reparent_orphan_roots():
    """Move orphan heads under their group's root head (S001/L001/I001/E001)."""
    root_by_code = {
        h.code: h for h in ChartOfAccounts.objects.filter(code__in=_GROUP_ROOT_CODES.values(), is_active=True)
    }
    if not root_by_code:
        return
    orphans = ChartOfAccounts.objects.filter(
        parent__isnull=True,
        is_active=True,
    ).exclude(code__in=_GROUP_ROOT_CODES.values())
    to_update = []
    for head in orphans:
        target_code = _GROUP_ROOT_CODES.get(head.account_group)
        target = root_by_code.get(target_code) if target_code else None
        if target:
            head.parent = target
            to_update.append(head)
    if to_update:
        ChartOfAccounts.objects.bulk_update(to_update, ['parent'])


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


@cashier_required
@day_open_required
def receipt_transaction(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating transactions.')
        return redirect('accounting:vouchers')
    heads = ChartOfAccounts.objects.filter(
        allow_transactions=True,
        is_active=True,
        related_table_name__in=_RECEIPT_RELATED,
    ).order_by('code')
    if request.method == 'POST':
        return _process_transaction(request, 'receipt', heads, show_interest=True, title='Receipt Transaction')
    txn_date = get_transaction_date(request.current_branch)
    return render(
        request,
        'accounting/transaction.html',
        {
            'heads': heads,
            'txn_type': 'receipt',
            'title': 'Receipt Transaction',
            'txn_date': txn_date.isoformat(),
            'show_interest': True,
        },
    )


@cashier_required
@day_open_required
def payment_transaction(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating transactions.')
        return redirect('accounting:vouchers')
    heads = ChartOfAccounts.objects.filter(
        allow_transactions=True,
        is_active=True,
        related_table_name__in=_PAYMENT_RELATED,
    ).order_by('code')
    if request.method == 'POST':
        return _process_transaction(request, 'payment', heads, show_interest=True, title='Payment Transaction')
    txn_date = get_transaction_date(request.current_branch)
    return render(
        request,
        'accounting/transaction.html',
        {
            'heads': heads,
            'txn_type': 'payment',
            'title': 'Payment Transaction',
            'txn_date': txn_date.isoformat(),
            'show_interest': True,
        },
    )


@cashier_required
@day_open_required
def loan_receipt_transaction(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before creating transactions.')
        return redirect('accounting:vouchers')
    heads = ChartOfAccounts.objects.filter(
        allow_transactions=True,
        is_active=True,
        related_table_name='loan',
    ).order_by('code')
    if request.method == 'POST':
        return _process_transaction(request, 'receipt', heads, show_interest=True, title='Loan Receipt Transaction')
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
    heads = ChartOfAccounts.objects.filter(
        allow_transactions=True,
        is_active=True,
        related_table_name='loan',
    ).order_by('code')
    if request.method == 'POST':
        return _process_transaction(request, 'payment', heads, show_interest=True, title='Loan Payment Transaction')
    txn_date = get_transaction_date(request.current_branch)
    return render(
        request,
        'accounting/transaction.html',
        {
            'heads': heads,
            'txn_type': 'payment',
            'title': 'Loan Payment Transaction',
            'txn_date': txn_date.isoformat(),
            'show_interest': True,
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
            interest_adjusted = Decimal('0')
            interest_lines = journal_entry.lines.filter(
                gl_account__related_table_name='interest_received',
            )
            for il in interest_lines:
                interest_adjusted += max(il.debit_amount or Decimal('0'), il.credit_amount or Decimal('0'))

            loan.outstanding_principal = max(loan.outstanding_principal - amount, Decimal('0'))
            if interest_adjusted > 0:
                loan.outstanding_interest = max(loan.outstanding_interest - interest_adjusted, Decimal('0'))
            loan.save(update_fields=['outstanding_principal', 'outstanding_interest', 'updated_at'])
            LoanRepayment.objects.create(
                loan=loan,
                branch=branch,
                payment_date=entry_date,
                amount=amount + interest_adjusted,
                principal_adjusted=amount,
                interest_adjusted=interest_adjusted,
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
        if lr.interest_adjusted:
            loan.outstanding_interest += lr.interest_adjusted
        loan.save(update_fields=['outstanding_principal', 'outstanding_interest', 'updated_at'])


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


def _process_transaction(request, txn_type, heads, show_interest=False, title=None):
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

    if title is None:
        title = 'Receipt Transaction' if txn_type == 'receipt' else 'Payment Transaction'
    err_ctx = {
        'heads': heads,
        'txn_type': txn_type,
        'title': title,
        'show_interest': show_interest,
        'txn_date': entry_date.isoformat(),
    }

    if is_date_locked(request.current_branch, entry_date):
        messages.error(request, 'Day-end has been completed for this date. No transactions allowed.')
        return render(request, 'accounting/transaction.html', err_ctx)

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
            return render(request, 'accounting/transaction.html', err_ctx)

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
        return render(request, 'accounting/transaction.html', err_ctx)

    from apps.core.gl_utils import get_cash_code

    cash_code = get_cash_code(request.current_branch)
    cash_head = ChartOfAccounts.objects.filter(code=cash_code).first()
    if not cash_head:
        messages.error(request, 'Cash account head not found. Create it in Chart of Accounts first.')
        return render(request, 'accounting/transaction.html', err_ctx)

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
        return render(request, 'accounting/transaction.html', err_ctx)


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

    agg = today_entries.aggregate(
        receipt_cash=Sum('lines__credit_amount', filter=Q(voucher_type='receipt', payment_mode='cash')),
        receipt_transfer=Sum('lines__credit_amount', filter=Q(voucher_type='receipt', payment_mode='transfer')),
        payment_cash=Sum('lines__debit_amount', filter=Q(voucher_type='payment', payment_mode='cash')),
        payment_transfer=Sum('lines__debit_amount', filter=Q(voucher_type='payment', payment_mode='transfer')),
    )
    receipt_cash = agg['receipt_cash'] or Decimal('0')
    receipt_transfer = agg['receipt_transfer'] or Decimal('0')
    receipt_total = receipt_cash + receipt_transfer
    payment_cash = agg['payment_cash'] or Decimal('0')
    payment_transfer = agg['payment_transfer'] or Decimal('0')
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
    _reparent_orphan_roots()
    heads = ChartOfAccounts.objects.filter(is_active=True).order_by('display_order', 'code')
    heads_by_id = {h.id: h for h in heads}
    children_map = {}
    roots = []
    for head in heads:
        if head.parent_id and head.parent_id in heads_by_id:
            children_map.setdefault(head.parent_id, []).append(head)
        else:
            roots.append(head)

    def build_tree(node_list, depth=0, ancestors=None, guides=None):
        if ancestors is None:
            ancestors = []
        if guides is None:
            guides = []
        result = []
        for i, node in enumerate(node_list):
            is_last = i == len(node_list) - 1
            has_children = node.id in children_map
            result.append(
                {
                    'head': node,
                    'depth': depth,
                    'indent': depth * 16,
                    'has_children': has_children,
                    'is_last': is_last,
                    'guides': list(guides),
                    'ancestors': list(ancestors),
                }
            )
            if has_children:
                result.extend(
                    build_tree(
                        children_map[node.id],
                        depth + 1,
                        ancestors + [node.id],
                        guides + [not is_last],
                    )
                )
        return result

    tree = build_tree(roots)
    return render(request, 'accounting/heads_list.html', {'tree': tree, 'total': heads.count()})


def _next_head_code(group):
    """Return the next available head code for the given account_group."""
    prefix_map = {'asset': 'S', 'liability': 'L', 'income': 'I', 'expense': 'E'}
    prefix = prefix_map.get(group, 'S')
    last = (
        ChartOfAccounts.objects.filter(code__startswith=prefix, code__regex=r'^[SLIE]\d{3}$')
        .order_by('-code')
        .values_list('code', flat=True)
        .first()
    )
    if last:
        num = int(last[1:]) + 1
        return f'{prefix}{num:03d}'
    return f'{prefix}001'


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


@cashier_required
def head_balance_ajax(request):
    pk = request.GET.get('pk', '')
    if not pk:
        return JsonResponse({'balance': '0.00'})
    head = ChartOfAccounts.objects.filter(pk=pk, is_active=True).first()
    if not head:
        return JsonResponse({'balance': '0.00'})
    return JsonResponse({'balance': str(head.current_balance), 'name': head.name, 'code': head.code})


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
            head.account_group = form.cleaned_data['account_group']
            head.code = _next_head_code(head.account_group)
            if not head.related_table_name or head.related_table_name == 'general':
                if head.parent_id and head.parent.related_table_name not in ('group', 'general', ''):
                    head.related_table_name = head.parent.related_table_name
                else:
                    head.related_table_name = GROUP_RELATED_TABLE_MAP.get(head.account_group, 'general')
            personal_related_types = (
                'saving',
                'current',
                'fixed',
                'recurring',
                'security',
                'loan',
                'shares',
                'client',
                'agent',
            )
            if head.related_table_name in personal_related_types:
                head.account_code = _next_account_code()
            head.report_position = GROUP_REPORT_MAP.get(head.account_group, 'balance_sheet')
            if head.parent_id:
                sibling_max = (
                    ChartOfAccounts.objects.filter(parent=head.parent).aggregate(m=models.Max('display_order'))['m']
                    or head.parent.display_order
                )
                head.display_order = sibling_max + 1
            else:
                head.display_order = (
                    ChartOfAccounts.objects.filter(account_group=head.account_group).aggregate(
                        m=models.Max('display_order')
                    )['m']
                    or 0
                ) + 1
            head.save()
            form.save_interest_rate(head)
            messages.success(request, f'Account head "{head.name}" created with code {head.code}.')
            return redirect('accounting:heads')
    else:
        initial = {'allow_transactions': True}
        parent_pk = request.GET.get('parent')
        if parent_pk:
            parent_head = ChartOfAccounts.objects.filter(pk=parent_pk, is_active=True).first()
            if parent_head:
                initial['parent'] = parent_head
                initial['account_group'] = parent_head.account_group
        form = ChartOfAccountsForm(initial=initial)
    return render(request, 'accounting/heads_form.html', {'form': form, 'title': 'Create Account Head'})


@admin_required
def chart_of_accounts_edit(request, pk):
    head = get_object_or_404(ChartOfAccounts, pk=pk)
    if request.method == 'POST':
        form = ChartOfAccountsForm(request.POST, instance=head)
        if form.is_valid():
            head = form.save()
            form.save_interest_rate(head)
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
        from apps.accounting.services import get_ledger, get_ledger_short, get_ledger_summary

        branch = None if request.user.can_access_all_branches else request.current_branch
        try:
            if mode == 'short':
                result = get_ledger_short(account_code, from_date, to_date, branch=branch)
            elif mode == 'summary':
                result = get_ledger_summary(account_code, from_date, to_date, branch=branch)
            else:
                result = get_ledger(account_code, from_date, to_date, branch=branch)
            context['result'] = result

            if request.GET.get('format') == 'csv' and result:
                response = HttpResponse(content_type='text/csv')
                suffix = f'_{mode}' if mode != 'detail' else ''
                response['Content-Disposition'] = (
                    f'attachment; filename="ledger_{account_code}{suffix}_{from_date}_to_{to_date}.csv"'
                )
                writer = csv.writer(response)
                if mode == 'short':
                    writer.writerow(['Month', 'Debit', 'Credit', 'Balance'])
                    for txn in result.get('entries', []):
                        writer.writerow([txn['month'].strftime('%b %Y'), txn['debit'], txn['credit'], txn['balance']])
                elif mode == 'summary':
                    writer.writerow(['Date', 'Debit', 'Credit', 'Balance'])
                    for txn in result.get('entries', []):
                        writer.writerow([txn['date'], txn['debit'], txn['credit'], txn['balance']])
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
    if request.method == 'POST' and request.POST.get('multi_slab'):
        form = InterestMasterForm(request.POST)
        slab_count = int(request.POST.get('slab_count', '1'))
        account_head = request.POST.get('account_head')
        period_unit = request.POST.get('period_unit')
        if not account_head or not period_unit:
            form.add_error(None, 'Account head and period unit are required.')
        else:
            slab_forms = []
            all_valid = True
            for i in range(slab_count):
                prefix = f'slab-{i}-'
                data = {
                    'account_head': account_head,
                    'period_unit': period_unit,
                    'min_period': request.POST.get(f'{prefix}min_period', ''),
                    'max_period': request.POST.get(f'{prefix}max_period', ''),
                    'interest_rate': request.POST.get(f'{prefix}interest_rate', ''),
                    'penal_rate': request.POST.get(f'{prefix}penal_rate', '') or '0',
                    'senior_citizen_extra': request.POST.get(f'{prefix}senior_citizen_extra', '') or '0',
                    'widow_extra': request.POST.get(f'{prefix}widow_extra', '') or '0',
                    'ex_military_extra': request.POST.get(f'{prefix}ex_military_extra', '') or '0',
                    'disabled_extra': request.POST.get(f'{prefix}disabled_extra', '') or '0',
                    'employee_extra': request.POST.get(f'{prefix}employee_extra', '') or '0',
                    'director_extra': request.POST.get(f'{prefix}director_extra', '') or '0',
                    'is_active': f'{prefix}is_active' in request.POST,
                }
                sf = InterestMasterForm(data)
                slab_forms.append(sf)
                if not sf.is_valid():
                    all_valid = False
                    for field, errs in sf.errors.items():
                        for e in errs:
                            form.add_error(None, f'Row {i + 1} — {field}: {e}')
            if all_valid:
                created = 0
                for sf in slab_forms:
                    sf.save()
                    created += 1
                messages.success(request, f'{created} interest slab(s) created.')
                if next_url and next_url.startswith('/'):
                    return redirect(next_url)
                return redirect('accounting:interest_master')
    elif request.method == 'POST':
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
            'title': 'Create Interest Slabs',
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
    return render(
        request,
        'accounting/interest_master_form.html',
        {'form': form, 'title': f'Edit: {slab}', 'edit_mode': True},
    )


@admin_required
def interest_master_edit_group(request, head_id):
    import json

    head = get_object_or_404(ChartOfAccounts, pk=head_id)
    slabs_qs = InterestMaster.objects.filter(account_head=head).order_by('min_period')
    if not slabs_qs.exists():
        messages.warning(request, 'No slabs found for this head.')
        return redirect('accounting:interest_master')

    if request.method == 'POST' and request.POST.get('multi_slab'):
        form = InterestMasterForm(request.POST)
        slab_count = int(request.POST.get('slab_count', '0'))
        period_unit = request.POST.get('period_unit')
        if not period_unit:
            form.add_error(None, 'Period unit is required.')
        else:
            slab_forms = []
            all_valid = True
            for i in range(slab_count):
                prefix = f'slab-{i}-'
                data = {
                    'account_head': head_id,
                    'period_unit': period_unit,
                    'min_period': request.POST.get(f'{prefix}min_period', ''),
                    'max_period': request.POST.get(f'{prefix}max_period', ''),
                    'interest_rate': request.POST.get(f'{prefix}interest_rate', ''),
                    'penal_rate': request.POST.get(f'{prefix}penal_rate', '') or '0',
                    'senior_citizen_extra': request.POST.get(f'{prefix}senior_citizen_extra', '') or '0',
                    'widow_extra': request.POST.get(f'{prefix}widow_extra', '') or '0',
                    'ex_military_extra': request.POST.get(f'{prefix}ex_military_extra', '') or '0',
                    'disabled_extra': request.POST.get(f'{prefix}disabled_extra', '') or '0',
                    'employee_extra': request.POST.get(f'{prefix}employee_extra', '') or '0',
                    'director_extra': request.POST.get(f'{prefix}director_extra', '') or '0',
                    'is_active': f'{prefix}is_active' in request.POST,
                }
                slab_pk = request.POST.get(f'{prefix}pk', '')
                existing_pks = set(slabs_qs.values_list('pk', flat=True))
                instance = None
                if slab_pk and slab_pk.isdigit() and int(slab_pk) in existing_pks:
                    instance = InterestMaster.objects.get(pk=int(slab_pk))
                sf = InterestMasterForm(data, instance=instance)
                slab_forms.append((sf, slab_pk))
                if not sf.is_valid():
                    all_valid = False
                    for field, errs in sf.errors.items():
                        for e in errs:
                            form.add_error(None, f'Row {i + 1} — {field}: {e}')
            if all_valid:
                existing_pks = set(slabs_qs.values_list('pk', flat=True))
                kept_pks = set()
                for sf, slab_pk in slab_forms:
                    sf.save()
                    if slab_pk and slab_pk.isdigit() and int(slab_pk) in existing_pks:
                        kept_pks.add(int(slab_pk))
                InterestMaster.objects.filter(pk__in=existing_pks - kept_pks).delete()
                messages.success(request, f'Interest slabs for {head.name} updated.')
                return redirect('accounting:interest_master')
    else:
        form = InterestMasterForm(initial={'account_head': head_id, 'period_unit': slabs_qs.first().period_unit})

    existing_slabs = json.dumps(
        [
            {
                'pk': s.pk,
                'min_period': s.min_period,
                'max_period': s.max_period,
                'interest_rate': str(s.interest_rate),
                'penal_rate': str(s.penal_rate),
                'senior_citizen_extra': str(s.senior_citizen_extra),
                'widow_extra': str(s.widow_extra),
                'ex_military_extra': str(s.ex_military_extra),
                'disabled_extra': str(s.disabled_extra),
                'employee_extra': str(s.employee_extra),
                'director_extra': str(s.director_extra),
                'is_active': s.is_active,
                'expanded': False,
            }
            for s in slabs_qs
        ]
    )
    return render(
        request,
        'accounting/interest_master_form.html',
        {
            'form': form,
            'title': f'Edit Slabs: {head.code} — {head.name}',
            'edit_group': True,
            'head': head,
            'existing_slabs_json': existing_slabs,
        },
    )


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
    limit = 50

    try:
        head = ChartOfAccounts.objects.get(id=int(head_id))
    except (ChartOfAccounts.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'results': [], 'total': 0})

    results = []
    total = 0
    rt = head.related_table_name

    if rt in ('saving', 'current', 'security'):
        from apps.savings.models import SavingsAccount

        type_map = {'saving': 'savings', 'current': 'current', 'security': 'security'}
        qs = SavingsAccount.objects.filter(status='active', account_type=type_map.get(rt, 'savings')).select_related(
            'member'
        )
        if q:
            qs = qs.filter(
                models.Q(account_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        total = qs.count()
        results = [
            {
                'number': a.account_no,
                'name': a.member.name,
                'balance': str(a.current_balance),
                'accrued_interest': str(a.accrued_interest or 0),
            }
            for a in qs.order_by('account_no')[:limit]
        ]

    elif rt in ('loan', 'advance'):
        from apps.loans.models import LoanAccount

        qs = LoanAccount.objects.filter(status__in=['disbursed', 'npa']).select_related('member')
        if q:
            qs = qs.filter(
                models.Q(loan_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        total = qs.count()
        results = [
            {
                'number': a.loan_no,
                'name': a.member.name,
                'balance': str(a.outstanding_principal),
                'outstanding_interest': str(a.outstanding_interest or 0),
            }
            for a in qs.order_by('loan_no')[:limit]
        ]

    elif rt in ('agent', 'client'):
        from apps.agents.models import PigmmyAccount

        qs = PigmmyAccount.objects.filter(status='active').select_related('member')
        if q:
            qs = qs.filter(
                models.Q(account_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        total = qs.count()
        results = [
            {'number': a.account_no, 'name': a.member.name, 'balance': str(a.current_balance)}
            for a in qs.order_by('account_no')[:limit]
        ]

    elif rt == 'fixed':
        from apps.deposits.models import FixedDeposit

        qs = FixedDeposit.objects.filter(status='active').select_related('member')
        if q:
            qs = qs.filter(
                models.Q(fd_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        total = qs.count()
        results = [
            {'number': a.fd_no, 'name': a.member.name, 'balance': str(a.deposit_amount)}
            for a in qs.order_by('fd_no')[:limit]
        ]

    elif rt == 'recurring':
        from apps.deposits.models import RecurringDeposit

        qs = RecurringDeposit.objects.filter(status='active').select_related('member')
        if q:
            qs = qs.filter(
                models.Q(rd_no__icontains=q)
                | models.Q(member__name__icontains=q)
                | models.Q(member__member_no__icontains=q)
            )
        total = qs.count()
        results = [
            {'number': a.rd_no, 'name': a.member.name, 'balance': str(a.monthly_installment)}
            for a in qs.order_by('rd_no')[:limit]
        ]

    elif rt == 'shares':
        from apps.shares.models import ShareHolding

        qs = ShareHolding.objects.filter(status='active').select_related('member')
        if q:
            qs = qs.filter(models.Q(member__name__icontains=q) | models.Q(member__member_no__icontains=q))
        total = qs.count()
        results = [
            {'number': f'SH-{a.member.member_no}', 'name': a.member.name, 'balance': str(a.total_amount)}
            for a in qs.order_by('member__member_no')[:limit]
        ]

    return JsonResponse({'results': results, 'total': total})


@cashier_required
def account_history(request):
    """AJAX endpoint: return recent transactions for a customer account."""
    account_no = request.GET.get('account_no', '').strip()
    head_id = request.GET.get('head_id', '')
    if not account_no or not head_id:
        return JsonResponse({'history': []})

    try:
        head = ChartOfAccounts.objects.get(id=int(head_id))
    except (ChartOfAccounts.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'history': []})

    raw_rows = []
    rt = head.related_table_name
    total_interest = Decimal('0')

    if rt in ('saving', 'current', 'security'):
        from apps.savings.models import AccountTransaction, SavingsAccount

        acct = SavingsAccount.objects.filter(account_no=account_no).first()
        if acct:
            txns = AccountTransaction.objects.filter(account=acct, is_reversed=False).order_by(
                '-txn_date', '-created_at'
            )[:50]
            for t in txns:
                dr = t.amount if t.txn_type in ('withdrawal', 'charge') else Decimal('0')
                cr = t.amount if t.txn_type in ('deposit', 'interest_credit', 'transfer') else Decimal('0')
                if t.txn_type == 'interest_credit':
                    total_interest += t.amount
                raw_rows.append(
                    {
                        'date_obj': t.txn_date,
                        'dr': dr,
                        'cr': cr,
                        'narration': t.narration or t.get_txn_type_display(),
                        'is_interest': t.txn_type == 'interest_credit',
                    }
                )

    elif rt in ('loan', 'advance'):
        from apps.loans.models import LoanAccount, LoanRepayment

        loan = LoanAccount.objects.filter(loan_no=account_no).first()
        if loan:
            total_interest = loan.outstanding_interest or Decimal('0')
            reps = LoanRepayment.objects.filter(loan=loan).order_by('-payment_date')[:50]
            for r in reps:
                interest_amt = r.interest_adjusted or Decimal('0')
                narr = f'EMI #{r.installment_no}' if hasattr(r, 'installment_no') and r.installment_no else 'Repayment'
                if interest_amt:
                    narr += f' (Int: ₹{interest_amt})'
                raw_rows.append(
                    {
                        'date_obj': r.payment_date,
                        'dr': Decimal('0'),
                        'cr': r.amount,
                        'narration': narr,
                        'is_interest': bool(interest_amt),
                    }
                )

    elif rt == 'fixed':
        from apps.deposits.models import FixedDeposit

        fd = FixedDeposit.objects.filter(fd_no=account_no).first()
        if fd:
            maturity = fd.maturity_amount if hasattr(fd, 'maturity_amount') and fd.maturity_amount else None
            if maturity and maturity > fd.deposit_amount:
                total_interest = maturity - fd.deposit_amount
            narr = f'FD Opening — Rate: {fd.interest_rate}%'
            if maturity:
                narr += f', Maturity: ₹{maturity}'
            raw_rows.append(
                {
                    'date_obj': fd.start_date,
                    'dr': Decimal('0'),
                    'cr': fd.deposit_amount,
                    'narration': narr,
                    'is_interest': False,
                }
            )

    elif rt == 'recurring':
        from apps.deposits.models import RDInstallment, RecurringDeposit

        rd = RecurringDeposit.objects.filter(rd_no=account_no).first()
        if rd:
            installments = RDInstallment.objects.filter(rd=rd, status='paid').order_by('-due_date')[:50]
            for inst in installments:
                raw_rows.append(
                    {
                        'date_obj': inst.paid_date or inst.due_date,
                        'dr': Decimal('0'),
                        'cr': inst.amount,
                        'narration': f'Installment #{inst.installment_no}'
                        if hasattr(inst, 'installment_no') and inst.installment_no
                        else 'Paid',
                        'is_interest': False,
                    }
                )

    if not raw_rows:
        from apps.accounting.models import JournalLine

        base_qs = (
            JournalLine.objects.filter(
                gl_account=head,
                journal_entry__is_reversed=False,
                journal_entry__is_rejected=False,
            )
            .exclude(
                journal_entry__reference_type='interest_accrual',
            )
            .select_related('journal_entry')
        )

        recent = base_qs.filter(account_number=account_no).order_by(
            '-journal_entry__entry_date', '-journal_entry__created_at'
        )[:50]
        if not recent.exists():
            recent = base_qs.order_by('-journal_entry__entry_date', '-journal_entry__created_at')[:50]
        for line in recent:
            je = line.journal_entry
            narr = (line.narration or je.narration or '').strip()
            is_int = 'interest' in narr.lower() or 'intt' in narr.lower()
            if is_int:
                total_interest += line.credit_amount or line.debit_amount or Decimal('0')
            raw_rows.append(
                {
                    'date_obj': je.entry_date,
                    'dr': line.debit_amount or Decimal('0'),
                    'cr': line.credit_amount or Decimal('0'),
                    'narration': narr,
                    'is_interest': is_int,
                }
            )

    from collections import OrderedDict

    date_map = OrderedDict()
    for r in raw_rows:
        d = r['date_obj']
        key = d.isoformat() if d else '0000-01-01'
        if key not in date_map:
            date_map[key] = {
                'date': d.strftime('%d-%b-%Y') if d else '',
                'dr': Decimal('0'),
                'cr': Decimal('0'),
                'interest': Decimal('0'),
                'vouchers': 0,
                'remarks': [],
            }
        entry = date_map[key]
        entry['dr'] += r['dr']
        entry['cr'] += r['cr']
        entry['vouchers'] += 1
        if r['is_interest']:
            entry['interest'] += r['cr'] or r['dr']
        narr = r.get('narration', '')
        if narr and narr not in entry['remarks']:
            entry['remarks'].append(narr)

    history = []
    running = Decimal('0')
    for _key, e in reversed(list(date_map.items())):
        net = e['cr'] - e['dr']
        running += net
        history.append(
            {
                'date': e['date'],
                'vouchers': e['vouchers'],
                'debit': str(e['dr']) if e['dr'] else '',
                'credit': str(e['cr']) if e['cr'] else '',
                'net': str(net),
                'balance': str(running),
                'interest': str(e['interest']) if e['interest'] else '',
                'remarks': '; '.join(e['remarks'][:3]),
            }
        )
    history.reverse()

    return JsonResponse({'history': history, 'total_interest': str(total_interest)})
