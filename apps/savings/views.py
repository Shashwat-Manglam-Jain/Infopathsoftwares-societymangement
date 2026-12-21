from datetime import datetime
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from apps.accounting.models import ChartOfAccounts, InterestMaster
from apps.accounts.permissions import (
    AuditorOrAboveMixin,
    auditor_or_above,
    cashier_required,
    day_open_required,
    has_branch_access,
    manager_required,
)
from apps.core.account_utils import amount_to_words as _amount_to_words
from apps.core.date_utils import get_transaction_date
from apps.core.forms import JointAccountHolderForm
from apps.core.models import JointAccountHolder
from apps.members.models import Member

from . import services
from .forms import SavingsAccountEditForm, SavingsAccountForm
from .models import AccountTransaction, SavingsAccount

_ACCOUNT_TYPE_MAP = {'savings': 'saving', 'current': 'current', 'security': 'security'}


def _apply_interest_rate(account):
    head = account.gl_head
    if not head:
        related = _ACCOUNT_TYPE_MAP.get(account.account_type, '')
        if related:
            head = ChartOfAccounts.objects.filter(related_table_name=related, is_active=True).first()
    if head:
        slab = InterestMaster.objects.filter(account_head=head, is_active=True).first()
        if slab:
            account.interest_rate = slab.interest_rate


@auditor_or_above
def savings_list(request):
    account_type = request.GET.get('type', '')
    accounts = SavingsAccount.objects.select_related('member', 'branch', 'gl_head')
    if account_type in ('savings', 'current', 'security'):
        accounts = accounts.filter(account_type=account_type)
    q = request.GET.get('q', '').strip()
    if q:
        accounts = accounts.filter(
            Q(account_no__icontains=q) | Q(member__name__icontains=q) | Q(member__member_no__icontains=q)
        )
    status_filter = request.GET.get('status', 'active')
    if status_filter:
        accounts = accounts.filter(status=status_filter)
    if not request.user.can_access_all_branches:
        accounts = accounts.filter(branch=request.current_branch)
    type_labels = {'savings': 'Savings Accounts', 'current': 'Current Accounts', 'security': 'Security Deposits'}
    paginator = Paginator(accounts, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(
        request,
        'savings/list.html',
        {
            'accounts': page_obj,
            'account_type': account_type,
            'status_filter': status_filter,
            'page_title': type_labels.get(account_type, 'All Accounts'),
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
        },
    )


@cashier_required
def savings_create(request):
    branch = request.current_branch if not request.user.can_access_all_branches else None
    if request.method == 'POST':
        form = SavingsAccountForm(request.POST, current_branch=branch)
        if form.is_valid():
            account = form.save(commit=False)
            account.created_by = request.user
            if not account.branch_id and request.current_branch:
                account.branch = request.current_branch
            _apply_interest_rate(account)
            account.save()
            messages.success(request, f'Savings account {account.account_no} created successfully.')
            return redirect('savings:detail', pk=account.pk)
    else:
        from apps.core.date_utils import get_transaction_date

        initial = {'opening_date': get_transaction_date(request.current_branch).isoformat()}
        account_type = request.GET.get('type', '')
        if account_type:
            related = _ACCOUNT_TYPE_MAP.get(account_type, account_type)
            head = ChartOfAccounts.objects.filter(
                related_table_name=related, allow_transactions=True, is_active=True
            ).first()
            if head:
                initial['gl_head'] = head.pk
        form = SavingsAccountForm(initial=initial, current_branch=branch)

    account_type = request.GET.get('type', '')
    if account_type:
        related = _ACCOUNT_TYPE_MAP.get(account_type, account_type)
        from .forms import _get_leaf_heads

        form.fields['gl_head'].queryset = _get_leaf_heads((related,))

    if branch:
        form.fields['member'].queryset = Member.objects.filter(
            branch=request.current_branch,
            status='active',
        )

    type_labels = {'savings': 'Savings Account', 'current': 'Current Account', 'security': 'Security Deposit'}
    create_title = type_labels.get(account_type, 'Account')
    return render(request, 'savings/create.html', {'form': form, 'create_title': create_title})


@manager_required
def savings_edit(request, pk):
    account = get_object_or_404(SavingsAccount, pk=pk)
    if not request.user.can_access_all_branches and account.branch != request.current_branch:
        messages.error(request, 'You do not have access to this account.')
        return redirect('savings:list')
    if account.status == 'closed':
        messages.error(request, 'Cannot edit a closed account.')
        return redirect('savings:detail', pk=pk)

    if request.method == 'POST':
        form = SavingsAccountEditForm(request.POST, instance=account)
        if form.is_valid():
            acct = form.save(commit=False)
            _apply_interest_rate(acct)
            if acct.status == 'closed' and not acct.closing_date:
                acct.closing_date = get_transaction_date(request.current_branch)
            acct.save()
            messages.success(request, f'Account {account.account_no} updated successfully.')
            return redirect('savings:detail', pk=pk)
    else:
        form = SavingsAccountEditForm(instance=account)

    return render(request, 'savings/edit.html', {'form': form, 'account': account})


@auditor_or_above
def savings_detail(request, pk):
    account = get_object_or_404(
        SavingsAccount.objects.select_related('member', 'branch', 'created_by', 'gl_head'),
        pk=pk,
    )
    if not request.user.can_access_all_branches and account.branch != request.current_branch:
        messages.error(request, 'You do not have access to this account.')
        return redirect('savings:list')

    from apps.accounting.models import JournalLine

    pending_vouchers = (
        JournalLine.objects.filter(
            account_number=account.account_no,
            journal_entry__is_posted=False,
            journal_entry__is_rejected=False,
            journal_entry__is_reversed=False,
        )
        .select_related('journal_entry', 'journal_entry__created_by')
        .order_by('-journal_entry__entry_date', '-journal_entry__created_at')[:20]
    )

    transactions = account.transactions.select_related('reversal_of', 'created_by').order_by(
        '-txn_date', '-created_at'
    )[:20]

    context = {
        'account': account,
        'transactions': transactions,
        'pending_vouchers': pending_vouchers,
    }
    if account.status == 'active':
        from apps.dayend.models import WorkingDay

        branch = getattr(request, 'current_branch', None)
        wd = WorkingDay.objects.filter(branch=branch).order_by('-current_date').first() if branch else None
        context['is_day_open'] = bool(wd and wd.is_day_open)
        if wd:
            context['working_date'] = wd.current_date
    return render(request, 'savings/detail.html', context)


@auditor_or_above
def savings_statement(request, pk):
    account = get_object_or_404(
        SavingsAccount.objects.select_related('member', 'branch', 'gl_head'),
        pk=pk,
    )
    if not request.user.can_access_all_branches and account.branch != request.current_branch:
        messages.error(request, 'You do not have access to this account.')
        return redirect('savings:list')

    transactions = []
    from_date = request.GET.get('from_date')
    to_date = request.GET.get('to_date')

    if from_date and to_date:
        try:
            fd = datetime.strptime(from_date, '%Y-%m-%d').date()
            td = datetime.strptime(to_date, '%Y-%m-%d').date()
            transactions = list(
                account.transactions.select_related('reversal_of')
                .filter(
                    txn_date__gte=fd,
                    txn_date__lte=td,
                    is_reversed=False,
                )
                .order_by('txn_date', 'created_at')
            )
        except ValueError:
            messages.error(request, 'Invalid date format.')

    return render(
        request,
        'savings/statement.html',
        {
            'account': account,
            'transactions': transactions,
            'from_date': from_date or '',
            'to_date': to_date or '',
        },
    )


class DepositReceiptView(AuditorOrAboveMixin, View):
    def get(self, request, txn_id):
        txn = get_object_or_404(
            AccountTransaction.objects.select_related(
                'account__member__branch',
                'branch',
                'created_by',
            ),
            id=txn_id,
        )
        if not has_branch_access(request, txn.branch):
            messages.error(request, 'You do not have access to this receipt.')
            return redirect('savings:list')
        template = 'receipts/deposit_receipt.html'
        if txn.txn_type == 'withdrawal':
            template = 'receipts/withdrawal_receipt.html'
        return render(
            request,
            template,
            {
                'txn': txn,
                'amount_words': _amount_to_words(txn.amount),
            },
        )


class PassbookPrintView(AuditorOrAboveMixin, View):
    def get(self, request, account_id):
        account = get_object_or_404(
            SavingsAccount.objects.select_related('member', 'branch'),
            id=account_id,
        )
        if not has_branch_access(request, account.branch):
            messages.error(request, 'You do not have access to this account.')
            return redirect('savings:list')
        transactions = account.transactions.select_related('reversal_of').order_by('txn_date', 'created_at')

        from_date = request.GET.get('from')
        to_date = request.GET.get('to')
        if from_date:
            try:
                from_date = datetime.strptime(from_date, '%Y-%m-%d').date()
                transactions = transactions.filter(txn_date__gte=from_date)
            except ValueError:
                from_date = None
        if to_date:
            try:
                to_date = datetime.strptime(to_date, '%Y-%m-%d').date()
                transactions = transactions.filter(txn_date__lte=to_date)
            except ValueError:
                to_date = None

        txn_list = list(transactions)
        rows_per_page = 20
        pages = [txn_list[i : i + rows_per_page] for i in range(0, len(txn_list), rows_per_page)] or [[]]

        return render(
            request,
            'receipts/passbook_print.html',
            {
                'account': account,
                'transactions': txn_list,
                'pages': pages,
                'from_date': from_date,
                'to_date': to_date,
            },
        )


@login_required
def member_savings_api(request):
    member_id = request.GET.get('member_id', '')
    if not member_id:
        return JsonResponse({'accounts': []})
    accounts = (
        SavingsAccount.objects.filter(
            member_id=member_id,
            status='active',
        )
        .select_related('gl_head')
        .order_by('account_no')
    )
    return JsonResponse(
        {
            'accounts': [
                {
                    'id': a.pk,
                    'account_no': a.account_no,
                    'type': a.get_account_type_display(),
                    'balance': str(a.current_balance),
                }
                for a in accounts
            ]
        }
    )


@login_required
def account_type_rate_api(request):
    head_id_param = request.GET.get('head_id', '')
    account_type = request.GET.get('type', '')

    rate = 0
    head_id = None
    head_name = ''

    head = None
    if head_id_param:
        head = ChartOfAccounts.objects.filter(pk=head_id_param, is_active=True).first()
    elif account_type:
        type_map = {'savings': 'saving', 'current': 'current', 'security': 'security'}
        related = type_map.get(account_type, '')
        if related:
            head = ChartOfAccounts.objects.filter(related_table_name=related, is_active=True).first()

    if head:
        head_id = head.pk
        head_name = str(head)
        slab = InterestMaster.objects.filter(account_head=head, is_active=True).first()
        if slab:
            rate = float(slab.interest_rate)

    return JsonResponse({'rate': rate, 'account_type': account_type, 'head_id': head_id, 'head_name': head_name})


@manager_required
@day_open_required
def savings_reverse_txn(request, pk, txn_id):
    account = get_object_or_404(SavingsAccount, pk=pk)
    if not has_branch_access(request, account.branch):
        messages.error(request, 'You do not have access to this account.')
        return redirect('savings:list')
    txn = get_object_or_404(AccountTransaction, pk=txn_id, account=account)

    from apps.accounts.permissions import is_date_locked

    branch = getattr(request, 'current_branch', None) or txn.branch
    if is_date_locked(branch, txn.txn_date):
        messages.error(request, 'Day-end has been completed for this date. Transaction cannot be reversed.')
        return redirect('savings:detail', pk=pk)

    if request.method == 'POST':
        try:
            services.reverse_transaction(txn, request.user)
            messages.success(request, f'Transaction {txn.voucher_no or txn_id} reversed successfully.')
        except ValueError as e:
            messages.error(request, str(e))
        return redirect('savings:detail', pk=pk)

    return render(request, 'savings/reverse_txn.html', {'account': account, 'txn': txn})


@auditor_or_above
def joint_holders(request, pk):
    account = get_object_or_404(
        SavingsAccount.objects.select_related('member', 'branch'),
        pk=pk,
    )
    if not request.user.can_access_all_branches and account.branch != request.current_branch:
        messages.error(request, 'You do not have access to this account.')
        return redirect('savings:list')

    holders = JointAccountHolder.objects.filter(account_type='savings', account_id=pk)

    if request.method == 'POST':
        form = JointAccountHolderForm(request.POST)
        if form.is_valid():
            holder = form.save(commit=False)
            holder.account_type = 'savings'
            holder.account_id = pk
            holder.sr_no = holders.count() + 1
            holder.save()
            messages.success(request, f'Joint holder {holder.name} added successfully.')
            return redirect('savings:joint_holders', pk=pk)
    else:
        form = JointAccountHolderForm()

    return render(
        request,
        'savings/joint_holders.html',
        {'account': account, 'holders': holders, 'form': form},
    )


@manager_required
def joint_holder_delete(request, holder_pk):
    holder = get_object_or_404(JointAccountHolder, pk=holder_pk, account_type='savings')
    account_id = holder.account_id
    if request.method == 'POST':
        name = holder.name
        holder.delete()
        remaining = JointAccountHolder.objects.filter(account_type='savings', account_id=account_id).order_by('sr_no')
        for idx, h in enumerate(remaining, start=1):
            if h.sr_no != idx:
                h.sr_no = idx
                h.save(update_fields=['sr_no'])
        messages.success(request, f'Joint holder {name} deleted successfully.')
    return redirect('savings:joint_holders', pk=account_id)


_GENERAL_ACCT_RELATED_TYPES = (
    'saving',
    'current',
    'security',
    'fixed',
    'recurring',
    'shares',
    'share_capital',
)


def _get_general_heads():
    return (
        ChartOfAccounts.objects.filter(
            related_table_name__in=_GENERAL_ACCT_RELATED_TYPES,
            account_group__in=['liability', 'equity'],
            allow_transactions=True,
            is_active=True,
        )
        .exclude(name__icontains='interest payable')
        .exclude(name__icontains='provision')
        .order_by('display_order', 'name')
    )


@auditor_or_above
def general_account_list(request):
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.shares.models import ShareHolding

    q = request.GET.get('q', '').strip()
    acct_type = request.GET.get('type', '')
    status_filter = request.GET.get('status', 'active')

    rows = []

    savings_qs = SavingsAccount.objects.select_related('member', 'branch', 'gl_head')
    fd_qs = FixedDeposit.objects.select_related('member', 'branch', 'gl_head')
    rd_qs = RecurringDeposit.objects.select_related('member', 'branch', 'gl_head')
    sh_qs = ShareHolding.objects.select_related('member', 'branch')

    if not request.user.can_access_all_branches:
        savings_qs = savings_qs.filter(branch=request.current_branch)
        fd_qs = fd_qs.filter(branch=request.current_branch)
        rd_qs = rd_qs.filter(branch=request.current_branch)
        sh_qs = sh_qs.filter(branch=request.current_branch)

    if q:
        name_q = Q(member__name__icontains=q) | Q(member__member_no__icontains=q)
        savings_qs = savings_qs.filter(name_q | Q(account_no__icontains=q))
        fd_qs = fd_qs.filter(name_q | Q(fd_no__icontains=q))
        rd_qs = rd_qs.filter(name_q | Q(rd_no__icontains=q))
        sh_qs = sh_qs.filter(name_q)

    if status_filter:
        savings_qs = savings_qs.filter(status=status_filter)
        fd_qs = fd_qs.filter(status=status_filter)
        rd_qs = rd_qs.filter(status=status_filter)
        sh_qs = sh_qs.filter(status=status_filter)

    show_savings = acct_type in ('', 'savings', 'current', 'security')
    show_fd = acct_type in ('', 'fd')
    show_rd = acct_type in ('', 'rd')
    show_shares = acct_type in ('', 'shares')

    if show_savings:
        if acct_type in ('savings', 'current', 'security'):
            savings_qs = savings_qs.filter(account_type=acct_type)
        for a in savings_qs:
            rows.append(
                {
                    'account_no': a.account_no,
                    'member_name': a.member.name,
                    'member_pk': a.member.pk,
                    'head_name': a.gl_head.name if a.gl_head else a.get_account_type_display(),
                    'category': a.get_account_type_display(),
                    'balance': a.current_balance,
                    'date': a.opening_date,
                    'status': a.status,
                    'detail_url': f'/savings/{a.pk}/',
                    'edit_url': f'/savings/{a.pk}/edit/',
                }
            )

    if show_fd:
        for f in fd_qs:
            rows.append(
                {
                    'account_no': f.fd_no,
                    'member_name': f.member.name,
                    'member_pk': f.member.pk,
                    'head_name': f.gl_head.name if f.gl_head else 'Fixed Deposit',
                    'category': 'Fixed Deposit',
                    'balance': f.deposit_amount,
                    'date': f.start_date,
                    'status': f.status,
                    'detail_url': f'/deposits/fd/{f.pk}/',
                    'edit_url': '',
                }
            )

    if show_rd:
        for r in rd_qs:
            rows.append(
                {
                    'account_no': r.rd_no,
                    'member_name': r.member.name,
                    'member_pk': r.member.pk,
                    'head_name': r.gl_head.name if r.gl_head else 'Recurring Deposit',
                    'category': 'Recurring Deposit',
                    'balance': r.monthly_installment,
                    'date': r.start_date,
                    'status': r.status,
                    'detail_url': f'/deposits/rd/{r.pk}/',
                    'edit_url': '',
                }
            )

    if show_shares:
        for s in sh_qs:
            rows.append(
                {
                    'account_no': s.certificate_no or f'SH-{s.pk}',
                    'member_name': s.member.name,
                    'member_pk': s.member.pk,
                    'head_name': 'Share Capital',
                    'category': 'Shares',
                    'balance': s.total_amount,
                    'date': s.purchase_date,
                    'status': s.status,
                    'detail_url': f'/shares/{s.pk}/',
                    'edit_url': '',
                }
            )

    rows.sort(key=lambda x: x['account_no'])

    paginator = Paginator(rows, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'savings/general_account_list.html',
        {
            'rows': page_obj,
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
            'q': q,
            'acct_type': acct_type,
            'status_filter': status_filter,
        },
    )


@cashier_required
@day_open_required
def general_account_open(request):
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch first.')
        return redirect('savings:general_account_list')

    branch = request.current_branch
    heads = _get_general_heads()
    txn_date = get_transaction_date(branch)

    members_qs = Member.objects.filter(status='active').order_by('name')
    if not request.user.can_access_all_branches:
        members_qs = members_qs.filter(branch=branch)

    if request.method == 'POST':
        head_id = request.POST.get('gl_head')
        member_id = request.POST.get('member')
        ownership_type = request.POST.get('ownership_type', 'personal')

        head = ChartOfAccounts.objects.filter(pk=head_id, is_active=True).first()
        member = Member.objects.filter(pk=member_id, status='active').first()

        if not head or not member:
            messages.error(request, 'Please select a valid customer and account head.')
            return render(
                request,
                'savings/general_account_open.html',
                {
                    'heads': heads,
                    'members': members_qs,
                    'txn_date': txn_date,
                },
            )

        related = head.related_table_name
        try:
            if related in ('fixed',):
                redirect_url = _create_fd_from_general(request, member, head, branch)
            elif related in ('recurring',):
                redirect_url = _create_rd_from_general(request, member, head, branch)
            elif related in ('shares', 'share_capital'):
                redirect_url = _create_share_from_general(request, member, head, branch)
            else:
                redirect_url = _create_savings_from_general(
                    request,
                    member,
                    head,
                    branch,
                    ownership_type,
                )
            return redirect(redirect_url)
        except ValueError as e:
            messages.error(request, str(e))

    return render(
        request,
        'savings/general_account_open.html',
        {
            'heads': heads,
            'members': members_qs,
            'txn_date': txn_date,
        },
    )


def _create_savings_from_general(request, member, head, branch, ownership_type):
    dup = SavingsAccount.objects.filter(member=member, gl_head=head, status='active')
    if dup.exists():
        raise ValueError(f'Customer already has an active {head.name}.')
    sig = int(request.POST.get('signature_required') or 1)
    account = SavingsAccount(
        member=member,
        branch=branch,
        gl_head=head,
        ownership_type=ownership_type,
        signature_required=max(1, sig),
        opening_date=get_transaction_date(branch),
        created_by=request.user,
    )
    _apply_interest_rate(account)
    account.save()
    if ownership_type == 'personal' and request.FILES.get('signature'):
        member.signature = request.FILES['signature']
        member.save(update_fields=['signature'])
    if ownership_type == 'joint':
        _save_joint_holders(request, 'savings', account.pk)
    if ownership_type == 'society':
        _save_society_signatures(request, 'savings', account.pk)
    messages.success(request, f'Account {account.account_no} created for {member.name}.')
    return f'/savings/{account.pk}/'


def _save_joint_holders(request, account_type, account_id):
    idx = 0
    while True:
        name = request.POST.get(f'joint_name_{idx}', '').strip()
        if not name:
            break
        holder = JointAccountHolder(
            account_type=account_type,
            account_id=account_id,
            name=name,
            phone=request.POST.get(f'joint_phone_{idx}', '').strip(),
            address=request.POST.get(f'joint_address_{idx}', '').strip(),
            sr_no=idx + 2,
        )
        sig_file = request.FILES.get(f'joint_signature_{idx}')
        if sig_file:
            holder.signature = sig_file
        holder.save()
        idx += 1


def _save_society_signatures(request, account_type, account_id):
    for idx in range(3):
        sig_file = request.FILES.get(f'society_signature_{idx}')
        if sig_file:
            holder = JointAccountHolder(
                account_type=account_type,
                account_id=account_id,
                name=f'Society Signatory {idx + 1}',
                sr_no=idx + 1,
            )
            holder.signature = sig_file
            holder.save()


def _create_share_from_general(request, member, _head, branch):
    from apps.shares.models import ShareConfig, ShareHolding

    meeting_no = request.POST.get('meeting_no', '').strip()
    meeting_date = request.POST.get('meeting_date', '').strip()
    share_count = int(request.POST.get('share_count') or 1)

    if not meeting_no or not meeting_date:
        raise ValueError('Meeting Number and Meeting Date are required for share accounts.')
    if share_count < 1:
        raise ValueError('Share count must be at least 1.')

    config = ShareConfig.objects.filter(is_active=True).first()
    face_value = config.face_value_per_share if config else Decimal('10')
    total = face_value * share_count

    existing = ShareHolding.objects.filter(member=member, status='active')
    if existing.exists():
        raise ValueError('Customer already has active shares.')

    holding = ShareHolding(
        member=member,
        branch=branch,
        share_count=share_count,
        face_value_per_share=face_value,
        total_amount=total,
        purchase_date=get_transaction_date(branch),
        meeting_no=meeting_no,
        meeting_date=meeting_date,
        created_by=request.user,
    )
    holding.save()
    messages.success(request, f'Share holding created for {member.name} — {share_count} shares.')
    return '/shares/'


def _create_fd_from_general(request, member, _head, branch):
    from apps.deposits.services import create_fd

    amount = Decimal(request.POST.get('deposit_amount') or '0')
    if amount <= 0:
        raise ValueError('Deposit amount is required for Fixed Deposit.')

    period_type = request.POST.get('period_type', 'day')
    period_value = int(request.POST.get('period_value') or '0')
    if period_value <= 0:
        raise ValueError('Period is required for Fixed Deposit.')

    tenure_days = period_value if period_type == 'day' else period_value * 30
    certificate_no = request.POST.get('certificate_no', '')
    transfer_account_id = request.POST.get('transfer_to_account', '')

    linked = None
    if transfer_account_id:
        linked = SavingsAccount.objects.filter(
            pk=transfer_account_id,
            member=member,
            status='active',
        ).first()

    fd = create_fd(
        member=member,
        amount=amount,
        tenure_days=tenure_days,
        branch=branch,
        user=request.user,
        certificate_no=certificate_no or None,
    )
    if linked:
        fd.transfer_to_account = linked
        fd.save(update_fields=['transfer_to_account'])
    messages.success(request, f'Fixed Deposit {fd.fd_no} created for {member.name}.')
    return f'/deposits/fd/{fd.pk}/'


def _create_rd_from_general(request, member, _head, branch):
    from apps.deposits.services import create_rd

    installment = Decimal(request.POST.get('deposit_amount') or '0')
    if installment <= 0:
        raise ValueError('Monthly installment amount is required for Recurring Deposit.')

    period_type = request.POST.get('period_type', 'month')
    period_value = int(request.POST.get('period_value') or '0')
    if period_value <= 0:
        raise ValueError('Period (months) is required for Recurring Deposit.')

    tenure_months = period_value if period_type == 'month' else max(1, period_value // 30)
    interest_rate = Decimal(request.POST.get('interest_rate') or '0')

    rd = create_rd(
        member=member,
        monthly_installment=installment,
        tenure_months=tenure_months,
        interest_rate=interest_rate,
        branch=branch,
        user=request.user,
    )
    messages.success(request, f'Recurring Deposit {rd.rd_no} created for {member.name}.')
    return f'/deposits/rd/{rd.pk}/'


@login_required
def general_account_heads_api(request):
    heads = _get_general_heads()
    result = []
    for h in heads:
        slabs = list(
            InterestMaster.objects.filter(account_head=h, is_active=True)
            .order_by('min_period')
            .values('min_period', 'max_period', 'period_unit', 'interest_rate')
        )
        first_rate = float(slabs[0]['interest_rate']) if slabs else 0
        result.append(
            {
                'id': h.pk,
                'name': h.name,
                'code': h.code,
                'related': 'shares' if h.related_table_name == 'share_capital' else h.related_table_name,
                'rate': first_rate,
                'slabs': [
                    {
                        'min': s['min_period'],
                        'max': s['max_period'],
                        'unit': s['period_unit'],
                        'rate': float(s['interest_rate']),
                    }
                    for s in slabs
                ],
                'account_code': h.account_code or '',
            }
        )
    return JsonResponse({'heads': result})


@login_required
def member_search_api(request):
    q = request.GET.get('q', '').strip()
    if len(q) < 2:
        return JsonResponse({'results': []})
    members = Member.objects.filter(
        Q(name__icontains=q) | Q(member_no__icontains=q),
        status='active',
    ).order_by('name')[:20]
    branch = getattr(request, 'current_branch', None)
    if branch and not request.user.can_access_all_branches:
        members = members.filter(branch=branch)
    return JsonResponse(
        {
            'results': [
                {
                    'id': m.pk,
                    'member_no': m.member_no,
                    'name': m.name,
                    'phone': m.phone,
                }
                for m in members
            ]
        }
    )


@login_required
def member_savings_for_transfer_api(request):
    member_id = request.GET.get('member_id', '')
    if not member_id:
        return JsonResponse({'accounts': []})
    accounts = (
        SavingsAccount.objects.filter(
            member_id=member_id,
            status='active',
        )
        .select_related('gl_head')
        .order_by('account_no')
    )
    return JsonResponse(
        {'accounts': [{'id': a.pk, 'account_no': a.account_no, 'type': a.get_account_type_display()} for a in accounts]}
    )
