from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import DayEndLog, MonthEndLog, WorkingDay, YearEndLog


@transaction.atomic
def begin_working_day(branch, working_date, user):
    """Set the transaction date for a branch. Must be called before any transaction."""
    wd, created = WorkingDay.objects.get_or_create(
        branch=branch,
        defaults={
            'current_date': working_date,
            'is_day_open': True,
            'opened_by': user,
            'opened_at': timezone.now(),
        },
    )
    if not created:
        if wd.is_day_open:
            raise ValueError(
                f'Day is already open for {branch.branch_name} on {wd.current_date}. '
                f'Run Day End before opening a new day.'
            )
        wd.last_working_date = wd.current_date
        wd.current_date = working_date
        wd.is_day_open = True
        wd.day_end_completed = False
        wd.cashbook_posted = False
        wd.opened_by = user
        wd.opened_at = timezone.now()
        wd.save()
    return wd


def run_day_end(branch, user):
    """Execute day-end procedure for a branch.

    Steps:
    1. Accrue savings interest
    2. Accrue loan interest
    3. Mark overdue EMIs
    4. Mark NPA loans
    5. Auto-post cashbook (aggregate transactions → GL entries)
    6. Close the day
    """
    wd = WorkingDay.objects.get(branch=branch)
    if not wd.is_day_open:
        raise ValueError(f'No working day is open for {branch.branch_name}.')

    processing_date = wd.current_date

    from apps.agents.models import AgentCollection

    pending_collections = AgentCollection.objects.filter(
        branch=branch,
        collection_date=processing_date,
        status__in=['open', 'submitted'],
    ).count()
    if pending_collections:
        raise ValueError(
            f'{pending_collections} agent collection(s) still pending for {processing_date}. '
            f'Post or reject all collections before running Day End.'
        )

    from apps.accounting.models import JournalEntry

    pending_vouchers = JournalEntry.objects.filter(
        branch=branch,
        is_posted=False,
        is_rejected=False,
        is_reversed=False,
    ).count()
    if pending_vouchers:
        raise ValueError(
            f'{pending_vouchers} voucher(s) still pending approval. '
            f'Post or reject all pending vouchers before running Day End.'
        )

    existing = DayEndLog.objects.filter(branch=branch, processing_date=processing_date).first()
    if existing and existing.status == 'completed':
        raise ValueError(f'Day End already completed for {processing_date}.')

    if existing:
        existing.status = 'running'
        existing.error_log = ''
        existing.completed_at = None
        existing.run_by = user
        existing.save()
        log = existing
    else:
        log = DayEndLog.objects.create(
            branch=branch,
            processing_date=processing_date,
            status='running',
            run_by=user,
        )

    try:
        with transaction.atomic():
            wd = WorkingDay.objects.select_for_update().get(branch=branch)
            log.savings_interest_accrued_count = _accrue_savings_interest(branch, processing_date, user)
            log.loan_interest_accrued_count = _accrue_loan_interest(branch, processing_date, user)
            log.loans_marked_overdue_count = _mark_overdue_loans(branch, processing_date)
            log.loans_marked_npa_count = _mark_npa_loans(branch, processing_date)
            log.cashbook_entries_posted = _auto_cashbook_posting(branch, processing_date, user)

            period_result = _auto_period_end(branch, processing_date, user)

            fd_result = _process_fd_maturity(branch, processing_date, user)
            rd_result = _process_rd_maturity(branch, processing_date, user)
            period_result['fd_matured'] = fd_result['count']
            period_result['fd_matured_total'] = fd_result['total']
            period_result['rd_matured'] = rd_result['count']
            period_result['rd_matured_total'] = rd_result['total']

            log.status = 'completed'
            log.completed_at = timezone.now()
            log._period_result = period_result
            log.save()

            wd.day_end_completed = True
            wd.cashbook_posted = True
            wd.is_day_open = False
            wd.save()

        return log
    except Exception as e:
        log.status = 'failed'
        log.error_log = str(e)
        log.completed_at = timezone.now()
        log.save()
        raise


@transaction.atomic
def rollback_day_end(branch, processing_date, user):
    """Roll back day-end: reverse interest accrual, journal entries, and reopen the day."""
    log = DayEndLog.objects.filter(branch=branch, processing_date=processing_date, status='completed').first()
    if not log:
        raise ValueError(f'No completed Day End found for {processing_date}.')

    from apps.accounting.models import JournalEntry

    has_period_end = JournalEntry.objects.filter(
        branch=branch,
        entry_date=processing_date,
        reference_type__in=['interest_posting', 'fd_maturity', 'rd_maturity'],
        is_posted=True,
        is_reversed=False,
    ).exists()
    if has_period_end:
        raise ValueError(
            f'Cannot rollback {processing_date} — interest posting or FD/RD maturity '
            f'was processed on this date. Period-end operations are permanent.'
        )

    _reverse_interest_accrual(branch, processing_date, user)

    log.status = 'rolled_back'
    log.save()

    wd = WorkingDay.objects.get(branch=branch)
    wd.current_date = processing_date
    wd.is_day_open = True
    wd.day_end_completed = False
    wd.cashbook_posted = False
    wd.save()

    return log


def _reverse_interest_accrual(branch, processing_date, user):
    """Undo daily interest accrual for a rolled-back day-end.

    Only reverses daily accrual (reference_type='interest_accrual').
    Period-end interest posting (monthly/quarterly/yearly) is NOT reversed.
    """
    import calendar
    from datetime import timedelta

    from apps.accounting.models import JournalEntry
    from apps.accounting.services import reverse_journal_entry
    from apps.loans.models import LoanAccount
    from apps.savings.models import SavingsAccount

    accrual_entries = JournalEntry.objects.filter(
        branch=branch,
        entry_date=processing_date,
        reference_type='interest_accrual',
        is_posted=True,
        is_reversed=False,
    )
    for entry in accrual_entries:
        reverse_journal_entry(entry, user)

    days_in_year = Decimal('366' if calendar.isleap(processing_date.year) else '365')
    prev_date = processing_date - timedelta(days=1)

    for account in SavingsAccount.objects.select_for_update().filter(
        branch=branch, status='active', last_interest_calculated_date=processing_date
    ):
        daily_rate = account.interest_rate / (Decimal('100') * days_in_year)
        daily_interest = (account.current_balance * daily_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        account.accrued_interest = max((account.accrued_interest or Decimal('0')) - daily_interest, Decimal('0'))
        account.last_interest_calculated_date = prev_date
        account.save(update_fields=['accrued_interest', 'last_interest_calculated_date'])

    for loan in LoanAccount.objects.select_for_update().filter(
        branch=branch, status__in=['disbursed', 'npa'], last_interest_calculated_date=processing_date
    ):
        daily_rate = loan.interest_rate / days_in_year / Decimal('100')
        daily_interest = (loan.outstanding_principal * daily_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        loan.outstanding_interest = max(loan.outstanding_interest - daily_interest, Decimal('0'))
        loan.last_interest_calculated_date = prev_date
        loan.save(update_fields=['outstanding_interest', 'last_interest_calculated_date'])


def run_month_end(branch, month_date, user):
    """Monthly processing: calculate loan interest demand, RD installment dues.

    month_date: first day of the month being processed
    """
    from apps.loans.models import EMISchedule, LoanAccount

    if MonthEndLog.objects.filter(branch=branch, month=month_date, status='completed').exists():
        raise ValueError(f'Month End already completed for {month_date.strftime("%b %Y")}.')

    log = MonthEndLog.objects.create(
        branch=branch,
        month=month_date,
        status='running',
        run_by=user,
    )

    try:
        with transaction.atomic():
            demand_count = 0

            loans = LoanAccount.objects.filter(branch=branch, status__in=['disbursed', 'npa'])

            for loan in loans:
                due_emis = EMISchedule.objects.filter(
                    loan=loan,
                    due_date__month=month_date.month,
                    due_date__year=month_date.year,
                    status='pending',
                )
                demand_count += due_emis.count()

            from apps.deposits.models import RDInstallment

            rd_count = RDInstallment.objects.filter(
                rd__branch=branch,
                rd__status='active',
                due_date__month=month_date.month,
                due_date__year=month_date.year,
                status='pending',
            ).count()

            log.loan_interest_calculated_count = loans.count()
            log.demand_generated_count = demand_count
            log.rd_installments_due_count = rd_count
            log.status = 'completed'
            log.completed_at = timezone.now()
            log.save()

        return log
    except Exception as e:
        log.status = 'failed'
        log.error_log = str(e)
        log.completed_at = timezone.now()
        log.save()
        raise


def run_year_end(branch, financial_year, user):
    """Year-end procedure: zero out P&L accounts, update opening balances.

    Steps:
    1. Calculate net profit/loss from income and expense accounts
    2. Transfer P&L to reserves (or opening balance)
    3. Zero out all income and expense account balances
    4. Set new financial year opening balances
    """
    from apps.accounting.models import ChartOfAccounts, JournalLine

    if YearEndLog.objects.filter(financial_year=financial_year, branch=branch, status='completed').exists():
        raise ValueError(f'Year End already completed for {financial_year.fy_code}.')

    log = YearEndLog.objects.create(
        financial_year=financial_year,
        branch=branch,
        status='running',
        run_by=user,
    )

    try:
        with transaction.atomic():
            total_income = Decimal('0')
            total_expense = Decimal('0')
            pl_count = 0
            ob_count = 0

            income_accounts = ChartOfAccounts.objects.filter(account_group='income')
            expense_accounts = ChartOfAccounts.objects.filter(account_group='expense')

            fy_filter = {
                'journal_entry__entry_date__gte': financial_year.start_date,
                'journal_entry__entry_date__lte': financial_year.end_date,
                'journal_entry__is_reversed': False,
                'journal_entry__is_posted': True,
                'journal_entry__branch': branch,
            }
            for account in income_accounts:
                agg = JournalLine.objects.filter(gl_account=account, **fy_filter).aggregate(
                    dr=Sum('debit_amount'),
                    cr=Sum('credit_amount'),
                )
                balance = (agg['cr'] or Decimal('0')) - (agg['dr'] or Decimal('0'))
                total_income += balance

            for account in expense_accounts:
                agg = JournalLine.objects.filter(gl_account=account, **fy_filter).aggregate(
                    dr=Sum('debit_amount'),
                    cr=Sum('credit_amount'),
                )
                balance = (agg['dr'] or Decimal('0')) - (agg['cr'] or Decimal('0'))
                total_expense += balance

            profit_or_loss = total_income - total_expense

            reserves_account = ChartOfAccounts.objects.filter(
                related_table_name='general',
                name__icontains='reserve',
                account_group__in=['liability', 'equity'],
            ).first()
            if not reserves_account:
                reserves_account = ChartOfAccounts.objects.filter(
                    account_group__in=['liability', 'equity'],
                    allow_transactions=True,
                    related_table_name='general',
                ).first()

            if reserves_account and profit_or_loss != Decimal('0'):
                from apps.accounting.services import create_journal_entry

                closing_lines = []
                for account in income_accounts:
                    bal = JournalLine.objects.filter(gl_account=account, **fy_filter).aggregate(
                        dr=Sum('debit_amount'),
                        cr=Sum('credit_amount'),
                    )
                    net = (bal['cr'] or Decimal('0')) - (bal['dr'] or Decimal('0'))
                    if net > 0:
                        closing_lines.append({'account_code': account.code, 'debit': net, 'credit': Decimal('0')})
                    elif net < 0:
                        closing_lines.append({'account_code': account.code, 'debit': Decimal('0'), 'credit': abs(net)})
                for account in expense_accounts:
                    bal = JournalLine.objects.filter(gl_account=account, **fy_filter).aggregate(
                        dr=Sum('debit_amount'),
                        cr=Sum('credit_amount'),
                    )
                    net = (bal['dr'] or Decimal('0')) - (bal['cr'] or Decimal('0'))
                    if net > 0:
                        closing_lines.append({'account_code': account.code, 'debit': Decimal('0'), 'credit': net})
                    elif net < 0:
                        closing_lines.append({'account_code': account.code, 'debit': abs(net), 'credit': Decimal('0')})

                if profit_or_loss > 0:
                    closing_lines.append(
                        {'account_code': reserves_account.code, 'debit': Decimal('0'), 'credit': profit_or_loss}
                    )
                else:
                    closing_lines.append(
                        {'account_code': reserves_account.code, 'debit': abs(profit_or_loss), 'credit': Decimal('0')}
                    )

                if closing_lines:
                    create_journal_entry(
                        entry_date=financial_year.end_date,
                        voucher_type='journal',
                        branch=branch,
                        narration=f'Year-end P&L transfer for {financial_year.fy_code}',
                        lines=closing_lines,
                        user=user,
                        reference_type='year_end',
                        is_posted=True,
                    )

            for account in list(income_accounts) + list(expense_accounts):
                if account.current_balance != Decimal('0'):
                    account.current_balance = Decimal('0')
                    account.save(update_fields=['current_balance'])
                    pl_count += 1

            bs_accounts = ChartOfAccounts.objects.select_for_update().filter(
                account_group__in=['asset', 'liability', 'equity'],
            )
            for account in bs_accounts:
                account.opening_balance = account.current_balance
                account.debit_balance = Decimal('0')
                account.credit_balance = Decimal('0')
                account.save(update_fields=['opening_balance', 'debit_balance', 'credit_balance'])
                ob_count += 1

            log.pl_accounts_zeroed = pl_count
            log.opening_balances_updated = ob_count
            log.profit_or_loss = profit_or_loss
            log.status = 'completed'
            log.completed_at = timezone.now()
            log.save()

            financial_year.is_closed = True
            financial_year.closed_by = user
            financial_year.closed_at = timezone.now()
            financial_year.save()

        return log
    except Exception as e:
        log.status = 'failed'
        log.error_log = str(e)
        log.completed_at = timezone.now()
        log.save()
        raise


def _accrue_savings_interest(branch, processing_date, user):
    import calendar

    from apps.accounting.services import create_journal_entry
    from apps.savings.models import SavingsAccount

    count = 0
    total_interest = Decimal('0')
    days_in_year = Decimal('366' if calendar.isleap(processing_date.year) else '365')
    accounts = (
        SavingsAccount.objects.select_for_update()
        .filter(
            branch=branch,
            status='active',
            interest_rate__gt=0,
            current_balance__gt=0,
        )
        .exclude(last_interest_calculated_date=processing_date)
    )
    for account in accounts:
        daily_rate = account.interest_rate / (Decimal('100') * days_in_year)
        daily_interest = (account.current_balance * daily_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        account.accrued_interest = (account.accrued_interest or Decimal('0')) + daily_interest
        account.last_interest_calculated_date = processing_date
        account.save(update_fields=['accrued_interest', 'last_interest_calculated_date'])
        total_interest += daily_interest
        count += 1

    if total_interest > 0:
        from apps.accounting.models import ChartOfAccounts

        if (
            ChartOfAccounts.objects.filter(code='E001', is_active=True).exists()
            and ChartOfAccounts.objects.filter(code='L008', is_active=True).exists()
        ):
            create_journal_entry(
                entry_date=processing_date,
                voucher_type='journal',
                branch=branch,
                narration=f'Daily savings interest accrual — {count} accounts, {processing_date}',
                lines=[
                    {'account_code': 'E001', 'debit': total_interest, 'credit': Decimal('0')},
                    {'account_code': 'L008', 'debit': Decimal('0'), 'credit': total_interest},
                ],
                user=user,
                reference_type='interest_accrual',
                is_posted=True,
            )
    return count


def _accrue_loan_interest(branch, processing_date, user):
    import calendar

    from apps.accounting.services import create_journal_entry
    from apps.loans.models import LoanAccount

    count = 0
    total_interest = Decimal('0')
    days_in_year = Decimal('366' if calendar.isleap(processing_date.year) else '365')
    loans = (
        LoanAccount.objects.select_for_update()
        .filter(
            branch=branch,
            status__in=['disbursed', 'npa'],
            outstanding_principal__gt=0,
        )
        .exclude(last_interest_calculated_date=processing_date)
    )
    for loan in loans:
        daily_rate = loan.interest_rate / days_in_year / Decimal('100')
        daily_interest = (loan.outstanding_principal * daily_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        loan.outstanding_interest += daily_interest
        loan.last_interest_calculated_date = processing_date
        loan.save(update_fields=['outstanding_interest', 'last_interest_calculated_date'])
        total_interest += daily_interest
        count += 1

    if total_interest > 0:
        from apps.accounting.models import ChartOfAccounts

        if (
            ChartOfAccounts.objects.filter(code='S005', is_active=True).exists()
            and ChartOfAccounts.objects.filter(code='I001', is_active=True).exists()
        ):
            create_journal_entry(
                entry_date=processing_date,
                voucher_type='journal',
                branch=branch,
                narration=f'Daily loan interest accrual — {count} loans, {processing_date}',
                lines=[
                    {'account_code': 'S005', 'debit': total_interest, 'credit': Decimal('0')},
                    {'account_code': 'I001', 'debit': Decimal('0'), 'credit': total_interest},
                ],
                user=user,
                reference_type='interest_accrual',
                is_posted=True,
            )
    return count


def _auto_period_end(branch, processing_date, user):
    """Auto-trigger month-end, quarter-end, and year-end on appropriate dates.

    Interest posting is frequency-aware:
    - Month-end: posts interest for accounts with interest_posting_frequency='monthly'
    - Quarter-end: posts interest for accounts with interest_posting_frequency='quarterly'
    - Year-end: posts interest for accounts with interest_posting_frequency='yearly'

    Returns a dict of what was auto-triggered for the UI summary dialog.
    """
    import calendar
    import logging

    logger = logging.getLogger(__name__)
    result = {
        'month_end': False,
        'quarter_end': False,
        'year_end': False,
        'monthly_interest': Decimal('0'),
        'monthly_interest_count': 0,
        'quarterly_interest': Decimal('0'),
        'quarterly_interest_count': 0,
        'yearly_interest': Decimal('0'),
        'yearly_interest_count': 0,
    }

    last_day = calendar.monthrange(processing_date.year, processing_date.month)[1]
    is_month_end = processing_date.day == last_day

    quarter_end_months = {6, 9, 12, 3}
    is_quarter_end = is_month_end and processing_date.month in quarter_end_months

    if is_month_end:
        month_date = processing_date.replace(day=1)
        if not MonthEndLog.objects.filter(branch=branch, month=month_date, status='completed').exists():
            try:
                run_month_end(branch, month_date, user)
                result['month_end'] = True
                logger.info('Auto month-end completed for %s on %s', branch.branch_name, month_date)
            except ValueError:
                pass

        try:
            mr = _post_savings_interest(branch, processing_date, 'monthly', user)
            if mr['accounts_count']:
                result['monthly_interest'] = mr['total_interest']
                result['monthly_interest_count'] = mr['accounts_count']
                logger.info('Monthly interest posted for %s on %s', branch.branch_name, processing_date)
        except ValueError:
            pass

    if is_quarter_end:
        try:
            qr = _post_savings_interest(branch, processing_date, 'quarterly', user)
            if qr['accounts_count']:
                result['quarter_end'] = True
                result['quarterly_interest'] = qr['total_interest']
                result['quarterly_interest_count'] = qr['accounts_count']
                logger.info('Quarterly interest posted for %s on %s', branch.branch_name, processing_date)
        except ValueError:
            pass

    from .models import FinancialYear

    fy = FinancialYear.objects.filter(is_current=True, is_closed=False).first()
    if fy and processing_date == fy.end_date:
        try:
            yr = _post_savings_interest(branch, processing_date, 'yearly', user)
            if yr['accounts_count']:
                result['yearly_interest'] = yr['total_interest']
                result['yearly_interest_count'] = yr['accounts_count']
                logger.info('Yearly interest posted for %s on %s', branch.branch_name, processing_date)
        except ValueError:
            pass

        if not YearEndLog.objects.filter(financial_year=fy, branch=branch, status='completed').exists():
            try:
                run_year_end(branch, fy, user)
                result['year_end'] = True
                logger.info('Auto year-end completed for %s FY %s', branch.branch_name, fy.fy_code)
            except ValueError:
                pass

    return result


def _mark_overdue_loans(branch, processing_date):
    from apps.loans.models import EMISchedule

    past_due = EMISchedule.objects.filter(
        loan__branch=branch,
        loan__status__in=['disbursed', 'npa'],
        due_date__lt=processing_date,
        status__in=['pending', 'partially_paid'],
    )
    count = past_due.update(status='overdue')
    return count


def _classify_npa_category(days_overdue):
    """RBI NPA classification based on days overdue past threshold."""
    if days_overdue < 365:
        return 'sub_standard', Decimal('10')
    if days_overdue < 730:
        return 'doubtful_1', Decimal('20')
    if days_overdue < 1095:
        return 'doubtful_2', Decimal('30')
    return 'doubtful_3', Decimal('100')


def _mark_npa_loans(branch, processing_date):
    from apps.loans.models import LoanAccount

    count = 0
    loans = LoanAccount.objects.filter(
        branch=branch,
        status__in=['disbursed', 'npa'],
    ).select_related('loan_product')
    for loan in loans:
        threshold = loan.loan_product.npa_days_threshold
        overdue_emis = loan.emi_schedule.filter(status__in=['overdue', 'partially_paid'], due_date__lt=processing_date)
        if overdue_emis.exists():
            oldest = overdue_emis.order_by('due_date').first()
            days_overdue = (processing_date - oldest.due_date).days
            loan.overdue_days = days_overdue
            overdue_agg = overdue_emis.aggregate(
                total=Sum('total_emi', default=Decimal('0')),
                paid=Sum('paid_amount', default=Decimal('0')),
            )
            loan.overdue_amount = overdue_agg['total'] - overdue_agg['paid']
            update_fields = ['overdue_days', 'overdue_amount', 'status']
            if days_overdue >= threshold and loan.status != 'npa':
                loan.status = 'npa'
                loan.npa_date = processing_date
                update_fields.extend(['npa_date'])
                count += 1
            if loan.status == 'npa':
                category, provision_pct = _classify_npa_category(days_overdue)
                loan.npa_category = category
                loan.npa_provision_percent = provision_pct
                loan.npa_provision_amount = (loan.outstanding_principal * provision_pct / Decimal('100')).quantize(
                    Decimal('0.01'), rounding=ROUND_HALF_UP
                )
                update_fields.extend(
                    [
                        'npa_category',
                        'npa_provision_percent',
                        'npa_provision_amount',
                    ]
                )
            loan.save(update_fields=list(set(update_fields)))
    return count


def _auto_cashbook_posting(branch, processing_date, user):
    """Aggregate day's journal entries into CashbookMaster.

    Individual transactions already create journal entries at transaction
    time. This step aggregates them into a daily cashbook summary with
    opening/closing balances per branch.
    """
    from apps.accounting.models import CashbookMaster, JournalEntry, JournalLine

    entries = JournalEntry.objects.filter(
        branch=branch,
        entry_date=processing_date,
        is_posted=True,
        is_reversed=False,
    )
    entries_count = entries.count()

    agg = JournalLine.objects.filter(
        journal_entry__in=entries,
    ).aggregate(
        receipt_total=Sum(
            'debit_amount',
            filter=Q(journal_entry__voucher_type='receipt'),
            default=Decimal('0'),
        ),
        payment_total=Sum(
            'credit_amount',
            filter=Q(journal_entry__voucher_type='payment'),
            default=Decimal('0'),
        ),
        receipt_cash=Sum(
            'debit_amount',
            filter=Q(journal_entry__voucher_type='receipt', journal_entry__payment_mode='cash'),
            default=Decimal('0'),
        ),
        receipt_transfer=Sum(
            'debit_amount',
            filter=Q(journal_entry__voucher_type='receipt', journal_entry__payment_mode='transfer'),
            default=Decimal('0'),
        ),
        payment_cash=Sum(
            'credit_amount',
            filter=Q(journal_entry__voucher_type='payment', journal_entry__payment_mode='cash'),
            default=Decimal('0'),
        ),
        payment_transfer=Sum(
            'credit_amount',
            filter=Q(journal_entry__voucher_type='payment', journal_entry__payment_mode='transfer'),
            default=Decimal('0'),
        ),
    )
    receipt_total = agg['receipt_total'] or Decimal('0')
    payment_total = agg['payment_total'] or Decimal('0')

    previous_cb = (
        CashbookMaster.objects.filter(
            branch=branch,
            txn_date__lt=processing_date,
            is_closed=True,
        )
        .order_by('-txn_date')
        .first()
    )
    opening = previous_cb.closing_balance if previous_cb else Decimal('0')

    _cb, _created = CashbookMaster.objects.update_or_create(
        branch=branch,
        txn_date=processing_date,
        defaults={
            'opening_balance': opening,
            'total_receipts': receipt_total,
            'total_payments': payment_total,
            'receipt_cash': agg['receipt_cash'] or Decimal('0'),
            'receipt_transfer': agg['receipt_transfer'] or Decimal('0'),
            'payment_cash': agg['payment_cash'] or Decimal('0'),
            'payment_transfer': agg['payment_transfer'] or Decimal('0'),
            'closing_balance': opening + receipt_total - payment_total,
            'is_closed': True,
            'closed_by': user,
        },
    )

    return entries_count


def _post_savings_interest(branch, posting_date, frequency, user):
    """Credit accrued interest to savings accounts matching the given posting frequency.

    frequency: 'monthly', 'quarterly', or 'yearly'
    Debits Interest Payable (2008), Credits Savings Deposits (2001).
    Creates AccountTransaction per account so interest appears in history.
    """
    from apps.accounting.models import ChartOfAccounts
    from apps.accounting.services import create_journal_entry
    from apps.savings.models import AccountTransaction, SavingsAccount

    if not ChartOfAccounts.objects.filter(code='L008', is_active=True).exists():
        raise ValueError('GL head 2008 (Interest Payable on Deposits) not found.')
    if not ChartOfAccounts.objects.filter(code='L001', is_active=True).exists():
        raise ValueError('GL head 2001 (Savings Deposits) not found.')

    accounts = SavingsAccount.objects.select_for_update().filter(
        branch=branch,
        status='active',
        accrued_interest__gt=0,
        interest_posting_frequency=frequency,
    )
    total_posted = Decimal('0')
    count = 0
    posted_accounts = []
    for account in accounts:
        interest = account.accrued_interest
        account.current_balance += interest
        account.accrued_interest = Decimal('0')
        account.last_interest_posted_date = posting_date
        account.save(update_fields=['current_balance', 'accrued_interest', 'last_interest_posted_date'])
        posted_accounts.append((account, interest))
        total_posted += interest
        count += 1

    voucher_no = ''
    if total_posted > 0:
        label = frequency.title()
        je = create_journal_entry(
            entry_date=posting_date,
            voucher_type='journal',
            branch=branch,
            narration=f'{label} interest posting — {count} savings accounts, total ₹{total_posted}',
            lines=[
                {'account_code': 'L008', 'debit': total_posted, 'credit': Decimal('0')},
                {'account_code': 'L001', 'debit': Decimal('0'), 'credit': total_posted},
            ],
            user=user,
            reference_type='interest_posting',
            is_posted=True,
        )
        voucher_no = je.voucher_no

    for account, interest in posted_accounts:
        AccountTransaction.objects.create(
            account=account,
            txn_type='interest_credit',
            amount=interest,
            running_balance=account.current_balance,
            branch=branch,
            narration=f'{frequency.title()} interest posting — {posting_date}',
            voucher_no=voucher_no,
            txn_date=posting_date,
            value_date=posting_date,
            created_by=user,
        )

    return {'accounts_count': count, 'total_interest': total_posted}


def run_quarter_end(branch, quarter_end_date, user):
    """Manual quarter-end: post interest for quarterly-frequency accounts."""
    return _post_savings_interest(branch, quarter_end_date, 'quarterly', user)


def _process_fd_maturity(branch, processing_date, user):
    """Auto-process matured FDs: credit maturity amount to linked savings account."""
    from apps.accounting.services import create_journal_entry
    from apps.deposits.models import FixedDeposit
    from apps.savings.models import AccountTransaction, SavingsAccount

    matured_fds = FixedDeposit.objects.filter(
        branch=branch,
        status='active',
        maturity_date__lte=processing_date,
    ).select_related('linked_savings_account', 'transfer_to_account', 'gl_head', 'member')

    count = 0
    total_maturity = Decimal('0')

    for fd in matured_fds:
        target_account = fd.transfer_to_account or fd.linked_savings_account
        if not target_account or not fd.gl_head:
            continue

        interest_earned = fd.maturity_amount - fd.deposit_amount

        lines = [
            {'account_code': fd.gl_head.code, 'debit': fd.deposit_amount, 'credit': Decimal('0')},
        ]
        if interest_earned > 0:
            lines.append({'account_code': 'E001', 'debit': interest_earned, 'credit': Decimal('0')})
        lines.append({'account_code': 'L001', 'debit': Decimal('0'), 'credit': fd.maturity_amount})

        je = create_journal_entry(
            entry_date=processing_date,
            voucher_type='journal',
            branch=branch,
            narration=f'FD maturity {fd.fd_no} — {fd.member.name}, ₹{fd.maturity_amount}',
            lines=lines,
            user=user,
            reference_type='fd_maturity',
            is_posted=True,
        )

        savings = SavingsAccount.objects.select_for_update().get(pk=target_account.pk)
        savings.current_balance += fd.maturity_amount
        savings.save(update_fields=['current_balance'])

        AccountTransaction.objects.create(
            account=savings,
            txn_type='deposit',
            amount=fd.maturity_amount,
            running_balance=savings.current_balance,
            branch=branch,
            narration=f'FD maturity credit {fd.fd_no}',
            voucher_no=je.voucher_no,
            txn_date=processing_date,
            value_date=processing_date,
            created_by=user,
        )

        fd.status = 'matured'
        fd.accrued_interest = interest_earned
        fd.save(update_fields=['status', 'accrued_interest'])

        total_maturity += fd.maturity_amount
        count += 1

    return {'count': count, 'total': total_maturity}


def _process_rd_maturity(branch, processing_date, user):
    """Auto-process matured RDs: credit maturity amount to linked savings account."""
    from apps.accounting.services import create_journal_entry
    from apps.deposits.models import RecurringDeposit
    from apps.savings.models import AccountTransaction, SavingsAccount

    matured_rds = RecurringDeposit.objects.filter(
        branch=branch,
        status='active',
        maturity_date__lte=processing_date,
    ).select_related('linked_savings_account', 'gl_head', 'member')

    count = 0
    total_maturity = Decimal('0')

    for rd in matured_rds:
        if not rd.linked_savings_account or not rd.gl_head:
            continue

        total_paid = rd.installments.filter(status='paid').aggregate(
            total=Sum('paid_amount', default=Decimal('0')),
        )['total']
        interest_earned = max(rd.maturity_amount - total_paid, Decimal('0'))

        lines = [
            {'account_code': rd.gl_head.code, 'debit': total_paid, 'credit': Decimal('0')},
        ]
        if interest_earned > 0:
            lines.append({'account_code': 'E001', 'debit': interest_earned, 'credit': Decimal('0')})
        lines.append({'account_code': 'L001', 'debit': Decimal('0'), 'credit': rd.maturity_amount})

        je = create_journal_entry(
            entry_date=processing_date,
            voucher_type='journal',
            branch=branch,
            narration=f'RD maturity {rd.rd_no} — {rd.member.name}, ₹{rd.maturity_amount}',
            lines=lines,
            user=user,
            reference_type='rd_maturity',
            is_posted=True,
        )

        savings = SavingsAccount.objects.select_for_update().get(pk=rd.linked_savings_account.pk)
        savings.current_balance += rd.maturity_amount
        savings.save(update_fields=['current_balance'])

        AccountTransaction.objects.create(
            account=savings,
            txn_type='deposit',
            amount=rd.maturity_amount,
            running_balance=savings.current_balance,
            branch=branch,
            narration=f'RD maturity credit {rd.rd_no}',
            voucher_no=je.voucher_no,
            txn_date=processing_date,
            value_date=processing_date,
            created_by=user,
        )

        rd.status = 'matured'
        rd.save(update_fields=['status'])

        total_maturity += rd.maturity_amount
        count += 1

    return {'count': count, 'total': total_maturity}
