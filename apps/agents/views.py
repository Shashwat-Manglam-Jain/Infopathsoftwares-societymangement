import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounting.models import ChartOfAccounts, InterestMaster
from apps.accounts.permissions import (
    auditor_or_above,
    cashier_required,
    day_open_required,
    has_branch_access,
    manager_required,
)
from apps.core.date_utils import get_transaction_date
from apps.savings.models import SavingsAccount

from .forms import AgentForm, CollectionForm, PigmmyAccountForm, PigmmyEditForm
from .models import Agent, AgentCollection, PigmmyAccount, PigmmyTransaction


@auditor_or_above
def agent_list(request):
    agents = Agent.objects.filter(status='active').select_related('member', 'branch')
    if not request.user.can_access_all_branches:
        agents = agents.filter(branch=request.current_branch)
    paginator = Paginator(agents, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(
        request,
        'agents/agent_list.html',
        {
            'agents': page_obj,
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
        },
    )


@manager_required
def agent_create(request):
    branch = request.current_branch
    if branch is None:
        messages.warning(request, 'Please select a specific branch before creating an agent.')
        return redirect('agents:pigmmy_list')
    if request.method == 'POST':
        form = AgentForm(request.POST, request.FILES, branch=branch)
        if form.is_valid():
            agent = form.save(commit=False)
            agent.created_by = request.user
            member = agent.member
            branch_filter = {'branch': branch} if branch else {}
            savings = SavingsAccount.objects.filter(
                member=member,
                status='active',
                account_type='savings',
                **branch_filter,
            ).first()
            security = SavingsAccount.objects.filter(
                member=member,
                status='active',
                account_type='security',
                **branch_filter,
            ).first()
            if not savings:
                messages.error(request, 'Selected member does not have an active savings account.')
                return render(request, 'agents/create.html', {'form': form})
            agent.savings_account = savings
            agent.security_deposit_account = security
            max_code = Agent.objects.aggregate(m=Max('agent_code'))['m']
            if max_code:
                try:
                    seq = int(''.join(filter(str.isdigit, max_code))) + 1
                except ValueError:
                    seq = Agent.objects.count() + 1
            else:
                seq = 1
            agent.agent_code = f'AG{seq:04d}'
            agent.save()
            messages.success(request, f'Agent {agent.agent_code} created successfully.')
            return redirect('agents:detail', pk=agent.pk)
    else:
        form = AgentForm(branch=branch, initial={'joining_date': get_transaction_date(branch).isoformat()})
    return render(request, 'agents/create.html', {'form': form})


@auditor_or_above
def agent_detail(request, pk):
    agent = get_object_or_404(Agent.objects.select_related('member', 'branch', 'savings_account'), pk=pk)
    if not has_branch_access(request, agent.branch):
        messages.error(request, 'You do not have access to this agent.')
        return redirect('agents:pigmmy_list')
    client_accounts = PigmmyAccount.objects.filter(agent=agent).select_related('member')
    recent_collections = AgentCollection.objects.filter(agent=agent).order_by('-collection_date')[:20]
    type_counts = dict(
        client_accounts.values_list('deposit_type').annotate(c=Count('id')).values_list('deposit_type', 'c')
    )
    return render(
        request,
        'agents/detail.html',
        {
            'agent': agent,
            'client_accounts': client_accounts,
            'recent_collections': recent_collections,
            'daily_count': type_counts.get('daily', 0),
            'weekly_count': type_counts.get('weekly', 0),
            'monthly_count': type_counts.get('monthly', 0),
        },
    )


@auditor_or_above
def pigmmy_account_list(request):
    tab = request.GET.get('tab', 'accounts')
    branch_filter = {}
    if not request.user.can_access_all_branches:
        branch_filter = {'branch': request.current_branch}

    agents_qs = Agent.objects.filter(status='active', **branch_filter).select_related('member', 'branch')

    if tab == 'agents':
        paginator = Paginator(agents_qs, 25)
        page_obj = paginator.get_page(request.GET.get('page'))
    else:
        accounts = PigmmyAccount.objects.filter(status='active', **branch_filter).select_related(
            'member',
            'agent__member',
            'branch',
        )
        agent_id = request.GET.get('agent')
        if agent_id:
            accounts = accounts.filter(agent_id=agent_id)
        paginator = Paginator(accounts, 25)
        page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'agents/pigmmy_list.html',
        {
            'tab': tab,
            'accounts': page_obj if tab != 'agents' else [],
            'agents': agents_qs if tab != 'agents' else [],
            'agent_list': page_obj if tab == 'agents' else [],
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
        },
    )


@cashier_required
@day_open_required
def pigmmy_create(request):
    branch = request.current_branch
    if branch is None:
        messages.warning(request, 'Please select a specific branch before creating a pigmmy account.')
        return redirect('agents:pigmmy_list')

    daily_head = ChartOfAccounts.objects.filter(related_table_name='client', is_active=True).first()
    monthly_head = ChartOfAccounts.objects.filter(related_table_name='recurring', is_active=True).first()

    def _slabs_for_head(head):
        if not head:
            return []
        return list(
            InterestMaster.objects.filter(
                account_head=head,
                is_active=True,
                period_unit='months',
            )
            .order_by('min_period')
            .values('min_period', 'max_period', 'interest_rate')
        )

    def _slabs_to_json(slabs):
        return json.dumps(
            [
                {
                    'min_months': s['min_period'],
                    'max_months': s['max_period'],
                    'rate': float(s['interest_rate']),
                }
                for s in slabs
            ]
        )

    daily_slabs_json = _slabs_to_json(_slabs_for_head(daily_head))
    monthly_slabs_json = _slabs_to_json(_slabs_for_head(monthly_head))

    if request.method == 'POST':
        form = PigmmyAccountForm(request.POST, branch=branch)
        if form.is_valid():
            from apps.agents.services import create_pigmmy_account

            interest_rate = form.cleaned_data['interest_rate']
            months = form.cleaned_data['deposit_period_months']
            dep_type = form.cleaned_data['deposit_type']
            head = monthly_head if dep_type == 'monthly' else daily_head
            if head:
                slab = InterestMaster.objects.filter(
                    account_head=head,
                    is_active=True,
                    period_unit='months',
                    min_period__lte=months,
                    max_period__gte=months,
                ).first()
                if slab:
                    interest_rate = slab.interest_rate

            try:
                account = create_pigmmy_account(
                    member=form.cleaned_data['member'],
                    agent=form.cleaned_data['agent'],
                    branch=branch,
                    installment_amount=form.cleaned_data['installment_amount'],
                    deposit_period_months=months,
                    interest_rate=interest_rate,
                    deposit_type=form.cleaned_data['deposit_type'],
                    created_by=request.user,
                    linked_savings=SavingsAccount.objects.filter(
                        member=form.cleaned_data['member'],
                        status='active',
                        account_type='savings',
                    ).first(),
                )
                messages.success(request, f'Pigmmy account {account.account_no} created.')
                return redirect('agents:pigmmy_detail', pk=account.pk)
            except ValueError as e:
                messages.error(request, str(e))
    else:
        initial = {}
        agent_id = request.GET.get('agent')
        if agent_id:
            try:
                initial['agent'] = int(agent_id)
            except (ValueError, TypeError):
                pass
        form = PigmmyAccountForm(branch=branch, initial=initial)
    selected_agent = None
    if request.GET.get('agent'):
        try:
            selected_agent = Agent.objects.select_related('member').get(pk=int(request.GET['agent']))
        except (Agent.DoesNotExist, ValueError, TypeError):
            pass
    return render(
        request,
        'agents/pigmmy_create.html',
        {
            'form': form,
            'selected_agent': selected_agent,
            'daily_slabs_json': daily_slabs_json,
            'monthly_slabs_json': monthly_slabs_json,
            'pigmmy_head_id': daily_head.pk if daily_head else (monthly_head.pk if monthly_head else ''),
        },
    )


@auditor_or_above
def pigmmy_detail(request, pk):
    account = get_object_or_404(
        PigmmyAccount.objects.select_related('member', 'agent__member', 'branch'),
        pk=pk,
    )
    if not has_branch_access(request, account.branch):
        messages.error(request, 'You do not have access to this account.')
        return redirect('agents:pigmmy_list')
    transactions = PigmmyTransaction.objects.filter(account=account).order_by('-txn_date', '-created_at')[:50]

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
    return render(
        request,
        'agents/pigmmy_detail.html',
        {
            'account': account,
            'transactions': transactions,
            'pending_vouchers': pending_vouchers,
        },
    )


@manager_required
def pigmmy_edit(request, pk):
    account = get_object_or_404(PigmmyAccount, pk=pk)
    if not has_branch_access(request, account.branch):
        messages.error(request, 'You do not have access to this account.')
        return redirect('agents:pigmmy_list')
    if request.method == 'POST':
        form = PigmmyEditForm(request.POST, instance=account)
        if form.is_valid():
            form.save()
            messages.success(request, f'Pigmmy account {account.account_no} updated.')
            return redirect('agents:pigmmy_detail', pk=account.pk)
    else:
        form = PigmmyEditForm(instance=account)
    return render(request, 'agents/pigmmy_edit.html', {'form': form, 'account': account})


@manager_required
def pigmmy_close(request, pk):
    account = get_object_or_404(PigmmyAccount, pk=pk)
    if not has_branch_access(request, account.branch):
        messages.error(request, 'You do not have access to this account.')
        return redirect('agents:pigmmy_list')
    if account.status != 'active':
        messages.warning(request, 'Account is already closed.')
        return redirect('agents:pigmmy_detail', pk=account.pk)
    if account.current_balance != 0:
        messages.error(
            request,
            f'Cannot close account with non-zero balance (₹{account.current_balance:,.2f}). Withdraw the balance first.',
        )
        return redirect('agents:pigmmy_detail', pk=account.pk)
    if request.method == 'POST':
        account.status = 'closed'
        account.save(update_fields=['status'])
        messages.success(request, f'Pigmmy account {account.account_no} closed.')
        return redirect('agents:pigmmy_detail', pk=account.pk)
    return render(request, 'agents/pigmmy_close_confirm.html', {'account': account})


@auditor_or_above
def collection_list(request):
    branch = request.current_branch
    collections = AgentCollection.objects.select_related('agent__member', 'branch')
    if not request.user.can_access_all_branches:
        collections = collections.filter(branch=branch)
    agent_id = request.GET.get('agent')
    if agent_id:
        collections = collections.filter(agent_id=agent_id)
    status = request.GET.get('status')
    if status:
        collections = collections.filter(status=status)
    working_date = get_transaction_date(branch)
    default_from = working_date.replace(day=1).isoformat()
    default_to = working_date.isoformat()
    date_from = request.GET.get('date_from') or default_from
    date_to = request.GET.get('date_to') or default_to
    collections = collections.filter(
        collection_date__gte=date_from,
        collection_date__lte=date_to,
    )
    deposit_type = request.GET.get('type')
    if deposit_type:
        from django.db.models import Exists, OuterRef

        collections = collections.filter(
            Exists(
                PigmmyTransaction.objects.filter(
                    collected_by=OuterRef('agent'),
                    txn_date=OuterRef('collection_date'),
                    is_reversed=False,
                    account__deposit_type=deposit_type,
                )
            )
        )
    collections = collections.order_by('-collection_date')
    agents = Agent.objects.filter(status='active').select_related('member')
    if not request.user.can_access_all_branches:
        agents = agents.filter(branch=request.current_branch)
    paginator = Paginator(collections, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    for col in page_obj:
        col.client_transactions = (
            PigmmyTransaction.objects.filter(
                collected_by=col.agent,
                txn_date=col.collection_date,
                is_reversed=False,
            )
            .select_related('account__member')
            .order_by('account__account_no')
        )
    return render(
        request,
        'agents/collection_list.html',
        {
            'collections': page_obj,
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
            'agents': agents,
            'status_choices': AgentCollection.STATUS_CHOICES,
            'date_from': date_from,
            'date_to': date_to,
        },
    )


@cashier_required
@day_open_required
def collection_create(request):
    from apps.dayend.models import WorkingDay

    branch = request.current_branch
    if branch is None:
        messages.warning(request, 'Please select a specific branch before recording a collection.')
        return redirect('agents:collection_list')
    if request.method == 'POST':
        form = CollectionForm(request.POST, branch=branch)
        if form.is_valid():
            agent = form.cleaned_data['agent']
            collection_date = form.cleaned_data['collection_date']
            agent_collection_amount = form.cleaned_data.get('agent_collection_amount')
            client_accounts = PigmmyAccount.objects.filter(agent=agent, status='active')

            client_payments = []
            for acct in client_accounts:
                amt = request.POST.get(f'amount_{acct.id}', '0')
                try:
                    amt = Decimal(amt)
                except (ValueError, InvalidOperation):
                    amt = Decimal('0')
                if amt > 0:
                    client_payments.append({'account_id': acct.id, 'amount': amt})

            if client_payments:
                from apps.agents.services import record_agent_collection

                try:
                    record_agent_collection(
                        agent=agent,
                        collection_date=collection_date,
                        client_payments=client_payments,
                        branch=branch,
                        created_by=request.user,
                        agent_collection_amount=agent_collection_amount,
                    )
                    messages.success(request, f'Collection recorded for {agent.agent_code} on {collection_date}.')
                    return redirect('agents:collection_list')
                except ValueError as e:
                    messages.error(request, str(e))
            else:
                messages.warning(request, 'No amounts entered.')
    else:
        initial = {}
        agent_id = request.GET.get('agent')
        if agent_id:
            try:
                initial['agent'] = int(agent_id)
            except (ValueError, TypeError):
                pass
        working_day = WorkingDay.objects.filter(branch=branch, is_day_open=True).first()
        if working_day:
            initial['collection_date'] = working_day.current_date
        form = CollectionForm(branch=branch, initial=initial)

    working_day = WorkingDay.objects.filter(branch=branch, is_day_open=True).first()
    return render(
        request,
        'agents/collection_create.html',
        {
            'form': form,
            'working_day_date': working_day.current_date.isoformat() if working_day else '',
            'preselected_agent': request.GET.get('agent', ''),
        },
    )


@cashier_required
def agent_clients_api(request, agent_id):
    agent = get_object_or_404(Agent, pk=agent_id, status='active')
    if not has_branch_access(request, agent.branch):
        return JsonResponse({'clients': []})
    accounts = (
        PigmmyAccount.objects.filter(
            agent=agent,
            status='active',
        )
        .select_related('member')
        .order_by('account_no')
    )
    data = [
        {
            'id': acct.id,
            'account_no': acct.account_no,
            'member_name': acct.member.name,
            'deposit_type': acct.get_deposit_type_display(),
            'client_type': acct.client_type,
            'installment_amount': str(acct.installment_amount),
            'current_balance': str(acct.current_balance),
            'paid_installments': acct.paid_installments,
            'total_installments': acct.total_installments,
        }
        for acct in accounts
    ]
    return JsonResponse({'clients': data})


@auditor_or_above
def collection_detail(request, pk):
    collection = get_object_or_404(
        AgentCollection.objects.select_related('agent__member', 'branch', 'reconciled_by'),
        pk=pk,
    )
    if not has_branch_access(request, collection.branch):
        messages.error(request, 'You do not have access to this collection.')
        return redirect('agents:collection_list')
    transactions = (
        PigmmyTransaction.objects.filter(
            collected_by=collection.agent,
            txn_date=collection.collection_date,
            is_reversed=False,
        )
        .select_related('account__member')
        .order_by('account__account_no')
    )
    return render(
        request,
        'agents/collection_detail.html',
        {
            'collection': collection,
            'transactions': transactions,
        },
    )


@auditor_or_above
def collection_posting_list(request):
    from django.db.models import Sum

    branch = request.current_branch
    branch_filter = {}
    if not request.user.can_access_all_branches and branch:
        branch_filter['branch'] = branch

    working_date = get_transaction_date(branch)
    agents = Agent.objects.filter(status='active', **branch_filter).select_related('member')

    # --- Single unified query: all collections except 'open' ---
    qs = (
        AgentCollection.objects.filter(**branch_filter)
        .exclude(status='open')
        .select_related('agent__member', 'branch', 'reconciled_by')
    )

    agent_id = request.GET.get('agent')
    if agent_id:
        qs = qs.filter(agent_id=agent_id)

    from_date = request.GET.get('from_date', '')
    to_date = request.GET.get('to_date', '')
    if from_date:
        qs = qs.filter(collection_date__gte=from_date)
    if to_date:
        qs = qs.filter(collection_date__lte=to_date)

    status_filter = request.GET.get('status', '')
    if status_filter in ('submitted', 'reconciled', 'discrepancy'):
        qs = qs.filter(status=status_filter)

    qs = qs.order_by('-collection_date', '-created_at')

    # Attach client transactions for pending (submitted) rows
    collections = list(qs)
    for col in collections:
        if col.status == 'submitted':
            col.client_transactions = (
                PigmmyTransaction.objects.filter(
                    collected_by=col.agent,
                    txn_date=col.collection_date,
                    is_reversed=False,
                )
                .select_related('account__member')
                .order_by('account__account_no')
            )

    # --- Summary stats ---
    all_collections = AgentCollection.objects.filter(**branch_filter)
    pending_count = all_collections.filter(status='submitted').count()
    posted_total = all_collections.filter(status='reconciled').aggregate(
        total=Sum('collected_amount'),
    )['total'] or Decimal('0')
    rejected_total = all_collections.filter(status='discrepancy').aggregate(
        total=Sum('collected_amount'),
    )['total'] or Decimal('0')
    today_collected = all_collections.filter(
        collection_date=working_date,
        status='reconciled',
    ).aggregate(total=Sum('collected_amount'))['total'] or Decimal('0')

    paginator = Paginator(collections, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'agents/collection_posting.html',
        {
            'entries': page_obj,
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
            'agents': agents,
            'selected_agent': agent_id,
            'from_date': from_date,
            'to_date': to_date,
            'status_filter': status_filter,
            'pending_count': pending_count,
            'posted_total': posted_total,
            'rejected_total': rejected_total,
            'today_collected': today_collected,
        },
    )


@manager_required
@day_open_required
def collection_post(request, pk):
    collection = get_object_or_404(AgentCollection, pk=pk)
    if not has_branch_access(request, collection.branch):
        messages.error(request, 'You do not have access to this collection.')
        return redirect('agents:collection_posting')
    if request.method == 'POST':
        from apps.agents.services import post_collection

        try:
            result = post_collection(collection, posted_by=request.user)
            messages.success(
                request,
                f'Collection posted: {result["posted_count"]} accounts, total {result["total_amount"]}.',
            )
        except ValueError as e:
            messages.error(request, str(e))
    return redirect('agents:collection_posting')


@manager_required
@day_open_required
def collection_reject(request, pk):
    collection = get_object_or_404(AgentCollection, pk=pk)
    if not has_branch_access(request, collection.branch):
        messages.error(request, 'You do not have access to this collection.')
        return redirect('agents:collection_posting')
    if request.method == 'POST':
        if collection.status != 'submitted':
            messages.warning(request, 'Only submitted collections can be rejected.')
        else:
            with transaction.atomic():
                txns = PigmmyTransaction.objects.filter(
                    collected_by=collection.agent,
                    txn_date=collection.collection_date,
                    is_reversed=False,
                ).select_related('account')
                for txn in txns:
                    acct = PigmmyAccount.objects.select_for_update().get(pk=txn.account_id)
                    acct.current_balance -= txn.amount
                    acct.total_deposited -= txn.amount
                    acct.paid_installments -= 1
                    acct.save(update_fields=['current_balance', 'total_deposited', 'paid_installments', 'updated_at'])
                    txn.is_reversed = True
                    txn.save(update_fields=['is_reversed'])
                from apps.accounting.models import JournalEntry
                from apps.accounting.services import reverse_journal_entry

                journals = JournalEntry.objects.filter(
                    reference_type='pigmmy_collection',
                    reference_id=collection.pk,
                    is_reversed=False,
                )
                if not journals.exists():
                    journals = JournalEntry.objects.filter(
                        reference_type='pigmmy_collection',
                        entry_date=collection.collection_date,
                        narration__contains=collection.agent.agent_code,
                        is_reversed=False,
                    )
                for je in journals:
                    reverse_journal_entry(je, request.user)

                collection.status = 'discrepancy'
                collection.remarks = request.POST.get('remarks', '')
                collection.save(update_fields=['status', 'remarks'])
            messages.success(
                request,
                f'Collection for {collection.agent.agent_code} on {collection.collection_date} rejected and transactions reversed.',
            )
    return redirect('agents:collection_posting')


@manager_required
@day_open_required
def collection_rollback(request, pk):
    collection = get_object_or_404(AgentCollection, pk=pk)
    if not has_branch_access(request, collection.branch):
        messages.error(request, 'You do not have access to this collection.')
        return redirect('agents:collection_posting')
    if request.method == 'POST':
        from apps.agents.services import rollback_collection

        try:
            amount = rollback_collection(collection, user=request.user)
            messages.success(
                request,
                f'Collection for {collection.agent.agent_code} on {collection.collection_date} '
                f'rolled back (₹{amount}).',
            )
        except ValueError as e:
            messages.error(request, str(e))
    return redirect('agents:collection_posting')


@manager_required
@day_open_required
def collection_rollback_all(request):
    if request.method != 'POST':
        return redirect('agents:collection_posting')

    from apps.agents.services import rollback_collection

    branch = getattr(request, 'current_branch', None)
    working_date = get_transaction_date(branch)
    qs = AgentCollection.objects.filter(status='reconciled', collection_date=working_date)
    if branch and not request.user.can_access_all_branches:
        qs = qs.filter(branch=branch)

    collections = list(qs)
    if not collections:
        messages.info(request, 'No posted collections to rollback for today.')
        return redirect('agents:collection_posting')

    rolled_back = 0
    total_amount = Decimal('0')
    for collection in collections:
        try:
            amount = rollback_collection(collection, user=request.user)
            rolled_back += 1
            total_amount += amount
        except ValueError:
            pass

    messages.success(request, f'Rolled back {rolled_back} collection(s) — total ₹{total_amount}')
    return redirect('agents:collection_posting')


@manager_required
def member_accounts_api(request, member_id):
    branch = request.current_branch
    savings_qs = SavingsAccount.objects.filter(
        member_id=member_id,
        status='active',
        account_type='savings',
    )
    security_qs = SavingsAccount.objects.filter(
        member_id=member_id,
        status='active',
        account_type='security',
    )
    if branch:
        savings_qs = savings_qs.filter(branch=branch)
        security_qs = security_qs.filter(branch=branch)
    return JsonResponse(
        {
            'savings': [{'id': a.id, 'label': str(a)} for a in savings_qs],
            'security': [{'id': a.id, 'label': str(a)} for a in security_qs],
        }
    )


@auditor_or_above
def agent_client_sheet(request, pk):
    agent = get_object_or_404(Agent.objects.select_related('member', 'branch'), pk=pk)
    if not has_branch_access(request, agent.branch):
        messages.error(request, 'You do not have access to this agent.')
        return redirect('agents:pigmmy_list')
    accounts = (
        PigmmyAccount.objects.filter(
            agent=agent,
            status='active',
        )
        .select_related('member')
        .order_by('account_no')
    )
    total_installment = sum(a.installment_amount for a in accounts)
    return render(
        request,
        'agents/client_sheet.html',
        {
            'agent': agent,
            'accounts': accounts,
            'total_installment': total_installment,
            'today': get_transaction_date(getattr(request, 'current_branch', None)),
        },
    )
