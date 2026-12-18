from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Sum
from django.shortcuts import redirect, render
from django.views import View

from apps.accounts.permissions import (
    AccountantRequiredMixin,
    AdminRequiredMixin,
    ManagerRequiredMixin,
    accountant_required,
    admin_required,
    day_open_required,
)

from .models import DayEndLog, FinancialYear, MonthEndLog, WorkingDay


@accountant_required
def dayend_index(request):
    branch = getattr(request, 'current_branch', None)
    if not branch:
        messages.error(request, 'Please select a branch first.')
        return redirect('dashboard:index')

    working_day = WorkingDay.objects.filter(branch=branch).first()
    logs = DayEndLog.objects.filter(branch=branch)[:30]
    month_logs = MonthEndLog.objects.filter(branch=branch)[:12]

    from apps.accounting.models import CashbookMaster

    opening_cash = None
    last_cb = CashbookMaster.objects.filter(branch=branch).order_by('-txn_date').first()
    if last_cb:
        opening_cash = last_cb.closing_balance

    if working_day and not working_day.is_day_open:
        next_working_date = working_day.current_date + timedelta(days=1)
    else:
        next_working_date = working_day.current_date if working_day else date.today()

    current_fy = FinancialYear.objects.filter(is_current=True).first()

    last_completed = (
        DayEndLog.objects.filter(
            branch=branch,
            status='completed',
        )
        .order_by('-processing_date')
        .first()
    )
    last_completed_date = last_completed.processing_date if last_completed else None

    wd_date = working_day.current_date if working_day else date.today()
    current_month = wd_date.replace(day=1)
    month_end_done = MonthEndLog.objects.filter(
        branch=branch,
        month=current_month,
        status='completed',
    ).exists()

    quarter_ends = [
        date(wd_date.year, 6, 30),
        date(wd_date.year, 9, 30),
        date(wd_date.year, 12, 31),
        date(wd_date.year + 1, 3, 31),
        date(wd_date.year, 3, 31),
    ]
    quarter_end_date = min((d for d in quarter_ends if d >= wd_date), default=quarter_ends[0])

    from apps.savings.models import SavingsAccount

    interest_qs = SavingsAccount.objects.filter(status='active', interest_rate__gt=0)
    if not request.user.can_access_all_branches:
        interest_qs = interest_qs.filter(branch=branch)
    interest_summary = (
        interest_qs.values('interest_posting_frequency')
        .annotate(
            count=Count('id'),
            total_accrued=Sum('accrued_interest'),
            total_balance=Sum('current_balance'),
        )
        .order_by('interest_posting_frequency')
    )
    interest_data = {}
    for row in interest_summary:
        freq = row['interest_posting_frequency']
        interest_data[freq] = {
            'count': row['count'] or 0,
            'accrued': row['total_accrued'] or Decimal('0'),
            'balance': row['total_balance'] or Decimal('0'),
        }
    total_active_accounts = sum(d['count'] for d in interest_data.values())
    total_accrued = sum(d['accrued'] for d in interest_data.values())

    branch_statuses = None
    if request.user.can_access_all_branches:
        from apps.branches.models import Branch

        branches = Branch.objects.filter(status='active').order_by('-is_head_office', 'branch_name')
        wd_map = {wd.branch_id: wd for wd in WorkingDay.objects.filter(branch__in=branches)}
        me_set = set(
            MonthEndLog.objects.filter(
                branch__in=branches,
                month=current_month,
                status='completed',
            ).values_list('branch_id', flat=True)
        )
        from django.db.models import Max

        last_dayends = dict(
            DayEndLog.objects.filter(
                branch__in=branches,
                status='completed',
            )
            .values_list('branch_id')
            .annotate(last_date=Max('processing_date'))
            .values_list('branch_id', 'last_date')
        )

        statuses = []
        for b in branches:
            wd = wd_map.get(b.pk)
            statuses.append(
                {
                    'branch': b,
                    'working_day': wd,
                    'is_day_open': wd.is_day_open if wd else False,
                    'day_end_completed': wd.day_end_completed if wd else False,
                    'current_date': wd.current_date if wd else None,
                    'last_dayend_date': last_dayends.get(b.pk),
                    'month_end_done': b.pk in me_set,
                }
            )
        branch_statuses = statuses

    return render(
        request,
        'dayend/day_end.html',
        {
            'working_day': working_day,
            'logs': logs,
            'month_logs': month_logs,
            'opening_cash': opening_cash,
            'today': wd_date,
            'next_working_date': next_working_date,
            'last_completed_date': last_completed_date,
            'month_end_done': month_end_done,
            'branch_statuses': branch_statuses,
            'current_fy': current_fy,
            'fy_start': current_fy.start_date if current_fy else None,
            'fy_end': current_fy.end_date if current_fy else None,
            'quarter_end_date': quarter_end_date,
            'interest_data': interest_data,
            'total_active_accounts': total_active_accounts,
            'total_accrued': total_accrued,
        },
    )


class BeginDayView(AccountantRequiredMixin, View):
    def post(self, request):
        branch = getattr(request, 'current_branch', None)
        if not branch:
            messages.error(request, 'Please select a branch.')
            return redirect('dayend:index')

        date_str = request.POST.get('working_date', '')
        if date_str:
            try:
                working_date = date.fromisoformat(date_str)
            except ValueError:
                messages.error(request, 'Invalid date format.')
                return redirect('dayend:index')
        else:
            working_day = WorkingDay.objects.filter(branch=branch).first()
            if working_day and not working_day.is_day_open:
                working_date = working_day.current_date + timedelta(days=1)
            else:
                working_date = date.today()

        from apps.dayend.models import FinancialYear

        fy = FinancialYear.objects.filter(is_current=True).first()
        if not fy:
            if working_date.month >= 4:
                fy_start = date(working_date.year, 4, 1)
            else:
                fy_start = date(working_date.year - 1, 4, 1)
            fy_end = date(fy_start.year + 1, 3, 31)
            fy = FinancialYear.objects.create(
                fy_code=f'{fy_start.year}-{str(fy_end.year)[-2:]}',
                start_date=fy_start,
                end_date=fy_end,
                is_current=True,
            )

        if not (fy.start_date <= working_date <= fy.end_date):
            messages.error(
                request,
                f'Date {working_date} is outside the current financial year ({fy.start_date} to {fy.end_date}).',
            )
            return redirect('dayend:index')

        from .services import begin_working_day

        try:
            wd = begin_working_day(branch, working_date, request.user)
            from apps.audit.services import log_action

            log_action(
                user=request.user,
                branch=branch,
                action='create',
                table_name='WorkingDay',
                record_id=wd.pk,
                new_values={'current_date': str(wd.current_date), 'is_day_open': True},
                ip_address=request.META.get('REMOTE_ADDR'),
            )
            messages.success(request, f'Working day opened: {wd.current_date}')
        except ValueError as e:
            messages.error(request, str(e))

        return redirect('dayend:index')


class RunDayEndView(AccountantRequiredMixin, View):
    def post(self, request):
        branch = getattr(request, 'current_branch', None)
        if not branch:
            messages.error(request, 'Please select a branch.')
            return redirect('dayend:index')

        from django.db import IntegrityError

        from .services import run_day_end

        try:
            log = run_day_end(branch, request.user)
            from apps.audit.services import log_action

            log_action(
                user=request.user,
                branch=branch,
                action='approve',
                table_name='DayEndLog',
                record_id=log.pk,
                new_values={
                    'processing_date': str(log.processing_date),
                    'savings_interest': log.savings_interest_accrued_count,
                    'loan_interest': log.loan_interest_accrued_count,
                    'cashbook_entries': log.cashbook_entries_posted,
                },
                ip_address=request.META.get('REMOTE_ADDR'),
            )
            msg = (
                f'Day End completed for {log.processing_date}.\n'
                f'• Savings interest accrued: {log.savings_interest_accrued_count} accounts\n'
                f'• Loan interest accrued: {log.loan_interest_accrued_count} loans\n'
                f'• Overdue EMIs marked: {log.loans_marked_overdue_count}\n'
                f'• NPA loans marked: {log.loans_marked_npa_count}\n'
                f'• Cashbook entries: {log.cashbook_entries_posted}'
            )
            period = getattr(log, '_period_result', None)
            if period:
                if period.get('month_end'):
                    msg += '\n• Month End: auto-completed'
                if period.get('monthly_interest_count'):
                    msg += (
                        f'\n• Monthly interest posted: {period["monthly_interest_count"]} accounts, '
                        f'₹{period["monthly_interest"]:,.2f}'
                    )
                if period.get('quarter_end') or period.get('quarterly_interest_count'):
                    msg += (
                        f'\n• Quarterly interest posted: {period["quarterly_interest_count"]} accounts, '
                        f'₹{period["quarterly_interest"]:,.2f}'
                    )
                if period.get('yearly_interest_count'):
                    msg += (
                        f'\n• Yearly interest posted: {period["yearly_interest_count"]} accounts, '
                        f'₹{period["yearly_interest"]:,.2f}'
                    )
                if period.get('fd_matured'):
                    msg += (
                        f'\n• FD matured: {period["fd_matured"]} deposits, '
                        f'₹{period["fd_matured_total"]:,.2f} credited to savings'
                    )
                if period.get('rd_matured'):
                    msg += (
                        f'\n• RD matured: {period["rd_matured"]} deposits, '
                        f'₹{period["rd_matured_total"]:,.2f} credited to savings'
                    )
                if period.get('year_end'):
                    msg += '\n• Year End: P&L transferred, opening balances updated'
            messages.success(request, msg)
        except (ValueError, IntegrityError) as e:
            messages.error(request, str(e))

        return redirect('dayend:index')


class RollbackDayEndView(ManagerRequiredMixin, View):
    def post(self, request):
        branch = getattr(request, 'current_branch', None)
        if not branch:
            messages.error(request, 'Please select a branch.')
            return redirect('dayend:index')

        last_completed = (
            DayEndLog.objects.filter(
                branch=branch,
                status='completed',
            )
            .order_by('-processing_date')
            .first()
        )
        if not last_completed:
            messages.error(request, 'No completed day end to rollback.')
            return redirect('dayend:index')
        processing_date = last_completed.processing_date

        from .services import rollback_day_end

        try:
            rollback_day_end(branch, processing_date, request.user)
            messages.success(
                request,
                f'Day End rolled back for {processing_date}.\n'
                f'• Daily interest accrual reversed (savings + loans)\n'
                f'• Daily accrual journal entries reversed\n'
                f'• Day is now open — you can make changes and re-run Day End.\n'
                f'Note: Monthly/Quarterly/Yearly interest posting is NOT reversed.',
            )
        except ValueError as e:
            messages.error(request, str(e))

        return redirect('dayend:index')


class RunMonthEndView(ManagerRequiredMixin, View):
    def post(self, request):
        branch = getattr(request, 'current_branch', None)
        if not branch:
            messages.error(request, 'Please select a branch.')
            return redirect('dayend:index')

        month_date = date.today().replace(day=1)

        from .services import run_month_end

        try:
            log = run_month_end(branch, month_date, request.user)
            messages.success(
                request,
                f'Month End completed for {month_date.strftime("%b %Y")}. '
                f'Loans: {log.loan_interest_calculated_count}, '
                f'Demand: {log.demand_generated_count}, '
                f'RD Due: {log.rd_installments_due_count}',
            )
        except ValueError as e:
            messages.error(request, str(e))

        return redirect('dayend:index')


class RunYearEndView(AdminRequiredMixin, View):
    def post(self, request):
        branch = getattr(request, 'current_branch', None)
        if not branch:
            messages.error(request, 'Please select a branch.')
            return redirect('dayend:index')

        fy = FinancialYear.objects.filter(is_current=True).first()
        if not fy:
            messages.error(request, 'No current financial year found.')
            return redirect('dayend:index')

        from .services import run_year_end

        try:
            log = run_year_end(branch, fy, request.user)
            profit_loss = 'Profit' if log.profit_or_loss >= 0 else 'Loss'
            messages.success(
                request,
                f'Year End completed for {fy.fy_code}. '
                f'{profit_loss}: ₹{abs(log.profit_or_loss):,.2f}. '
                f'P&L zeroed: {log.pl_accounts_zeroed}',
            )
        except ValueError as e:
            messages.error(request, str(e))

        return redirect('dayend:index')


class RunQuarterEndView(ManagerRequiredMixin, View):
    def post(self, request):
        branch = getattr(request, 'current_branch', None)
        if not branch:
            messages.error(request, 'Please select a branch.')
            return redirect('dayend:index')

        wd = WorkingDay.objects.filter(branch=branch).first()
        quarter_date = wd.current_date if wd else date.today()

        from .services import run_quarter_end

        try:
            result = run_quarter_end(branch, quarter_date, request.user)
            messages.success(
                request,
                f'Quarter End completed. '
                f'Interest posted to {result["accounts_count"]} savings accounts. '
                f'Total: ₹{result["total_interest"]:,.2f}',
            )
        except ValueError as e:
            messages.error(request, str(e))

        return redirect('dayend:index')


@admin_required
def interest_posting_status(request):
    """Show interest posting status and allow manual posting / bulk frequency change."""
    branch = request.current_branch
    working_day = WorkingDay.objects.filter(branch=branch).first()
    wd_date = working_day.current_date if working_day else date.today()

    from apps.savings.models import SavingsAccount

    base_qs = SavingsAccount.objects.filter(status='active', interest_rate__gt=0)
    if not request.user.can_access_all_branches:
        base_qs = base_qs.filter(branch=branch)

    frequencies = ['monthly', 'quarterly', 'yearly']
    freq_data = []
    for freq in frequencies:
        accounts = base_qs.filter(interest_posting_frequency=freq)
        total = accounts.count()
        with_accrued = accounts.filter(accrued_interest__gt=0)
        accrued_count = with_accrued.count()
        accrued_total = with_accrued.aggregate(total=Sum('accrued_interest'))['total'] or Decimal('0')
        balance_total = accounts.aggregate(total=Sum('current_balance'))['total'] or Decimal('0')
        avg_rate = accounts.aggregate(avg=Sum('interest_rate'))['avg'] or Decimal('0')
        if total > 0:
            avg_rate = avg_rate / total

        last_posted = (
            accounts.filter(last_interest_posted_date__isnull=False)
            .order_by('-last_interest_posted_date')
            .values_list('last_interest_posted_date', flat=True)
            .first()
        )

        freq_data.append(
            {
                'frequency': freq,
                'label': freq.title(),
                'total_accounts': total,
                'accrued_count': accrued_count,
                'accrued_total': accrued_total,
                'balance_total': balance_total,
                'avg_rate': avg_rate,
                'last_posted': last_posted,
            }
        )

    all_accounts_count = base_qs.count()
    total_balance = sum(fd['balance_total'] for fd in freq_data)
    total_accrued = sum(fd['accrued_total'] for fd in freq_data)

    return render(
        request,
        'dayend/interest_posting.html',
        {
            'freq_data': freq_data,
            'working_date': wd_date,
            'all_accounts_count': all_accounts_count,
            'total_balance': total_balance,
            'total_accrued': total_accrued,
        },
    )


@admin_required
def bulk_update_frequency(request):
    """Bulk update interest posting frequency for all savings accounts."""
    if request.method != 'POST':
        return redirect('dayend:interest_posting')

    branch = request.current_branch
    new_frequency = request.POST.get('frequency', '')
    if new_frequency not in ('monthly', 'quarterly', 'yearly'):
        messages.error(request, 'Invalid frequency.')
        return redirect('dayend:interest_posting')

    from apps.savings.models import SavingsAccount

    qs = SavingsAccount.objects.filter(status='active', interest_rate__gt=0)
    if not request.user.can_access_all_branches:
        qs = qs.filter(branch=branch)
    count = qs.update(interest_posting_frequency=new_frequency)

    messages.success(request, f'Updated {count} accounts to {new_frequency} interest posting.')
    return redirect('dayend:interest_posting')


@admin_required
@day_open_required
def reupdate_account_balance(request):
    branch = request.current_branch
    working_day = WorkingDay.objects.filter(branch=branch).first()
    from_date = working_day.current_date if working_day else date.today()

    results = None
    if request.method == 'POST':
        account_type = request.POST.get('account_type', 'savings')

        results = []
        if account_type == 'savings':
            from apps.savings.models import AccountTransaction, SavingsAccount

            accounts = SavingsAccount.objects.select_for_update().filter(status='active').select_related('member')
            if not request.user.can_access_all_branches:
                accounts = accounts.filter(branch=request.current_branch)
            with transaction.atomic():
                for acct in accounts:
                    txns = AccountTransaction.objects.filter(
                        account=acct,
                        txn_date__gte=from_date,
                    ).order_by('txn_date', 'pk')
                    if not txns.exists():
                        continue
                    prev_txn = (
                        AccountTransaction.objects.filter(
                            account=acct,
                            txn_date__lt=from_date,
                        )
                        .order_by('-txn_date', '-pk')
                        .first()
                    )
                    running = prev_txn.running_balance if prev_txn else Decimal('0')
                    for t in txns:
                        if t.txn_type in ('deposit', 'interest_credit', 'dividend', 'transfer_in'):
                            running += t.amount
                        else:
                            running -= t.amount
                        if t.running_balance != running:
                            t.running_balance = running
                            t.save(update_fields=['running_balance'])
                    old_balance = acct.current_balance
                    if acct.current_balance != running:
                        acct.current_balance = running
                        acct.save(update_fields=['current_balance'])
                        results.append(
                            {
                                'account': acct.account_no,
                                'member': acct.member.name if hasattr(acct, 'member') else '',
                                'old': old_balance,
                                'new': running,
                                'difference': running - old_balance,
                            }
                        )
        elif account_type == 'loan':
            from apps.loans.models import LoanAccount, LoanRepayment

            loans = LoanAccount.objects.filter(status__in=['disbursed', 'npa'])
            if not request.user.can_access_all_branches:
                loans = loans.filter(branch=request.current_branch)
            with transaction.atomic():
                for loan in loans:
                    disbursed = loan.disbursed_amount or loan.approved_amount or Decimal('0')
                    repaid_principal = LoanRepayment.objects.filter(
                        loan=loan,
                        payment_date__gte=from_date,
                    ).aggregate(total=Sum('principal_adjusted', default=Decimal('0')))['total']
                    repaid_before = LoanRepayment.objects.filter(
                        loan=loan,
                        payment_date__lt=from_date,
                    ).aggregate(total=Sum('principal_adjusted', default=Decimal('0')))['total']
                    expected = disbursed - repaid_before - repaid_principal
                    si_total = Decimal('0')
                    if hasattr(loan, 'standing_instructions'):
                        si_total = loan.standing_instructions.aggregate(
                            total=Sum('amount', default=Decimal('0')),
                        )['total']
                    expected += si_total
                    old_balance = loan.outstanding_principal
                    if loan.outstanding_principal != expected:
                        loan.outstanding_principal = expected
                        loan.save(update_fields=['outstanding_principal'])
                        results.append(
                            {
                                'account': loan.loan_no,
                                'member': loan.member.name,
                                'old': old_balance,
                                'new': expected,
                                'difference': expected - old_balance,
                            }
                        )

        messages.success(request, f'{len(results)} accounts corrected.')

    return render(request, 'dayend/reupdate_balance.html', {'results': results, 'working_date': from_date})


@admin_required
@day_open_required
def reupdate_gl_balance(request):
    from apps.accounting.models import ChartOfAccounts, JournalLine

    branch = request.current_branch
    working_day = WorkingDay.objects.filter(branch=branch).first()
    working_date = working_day.current_date if working_day else date.today()

    results = None
    if request.method == 'POST':
        results = []
        heads = ChartOfAccounts.objects.filter(is_active=True, allow_transactions=True)
        gl_map = {}
        for row in (
            JournalLine.objects.filter(
                journal_entry__is_reversed=False,
                journal_entry__is_posted=True,
            )
            .values('gl_account_id')
            .annotate(
                total_debit=Sum('debit_amount', default=Decimal('0')),
                total_credit=Sum('credit_amount', default=Decimal('0')),
            )
        ):
            gl_map[row['gl_account_id']] = (row['total_debit'], row['total_credit'])
        with transaction.atomic():
            for head in heads:
                total_dr, total_cr = gl_map.get(head.pk, (Decimal('0'), Decimal('0')))
                if head.account_group in ('asset', 'expense'):
                    expected = head.opening_balance + total_dr - total_cr
                else:
                    expected = head.opening_balance + total_cr - total_dr
                old_balance = head.current_balance
                changed = (
                    head.current_balance != expected
                    or head.debit_balance != total_dr
                    or head.credit_balance != total_cr
                )
                if changed:
                    head.current_balance = expected
                    head.debit_balance = total_dr
                    head.credit_balance = total_cr
                    head.save(update_fields=['current_balance', 'debit_balance', 'credit_balance'])
                    results.append(
                        {
                            'code': head.code,
                            'name': head.name,
                            'old': old_balance,
                            'new': expected,
                            'difference': expected - old_balance,
                        }
                    )

        messages.success(request, f'{len(results)} GL heads corrected.')

    return render(request, 'dayend/reupdate_gl_balance.html', {'results': results, 'working_date': working_date})
