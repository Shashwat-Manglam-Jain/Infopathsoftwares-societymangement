from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from apps.accounts.permissions import (
    AuditorOrAboveMixin,
    auditor_or_above,
    cashier_required,
    day_open_required,
    has_branch_access,
    manager_required,
)
from apps.core.account_utils import amount_to_words as _amount_to_words
from apps.core.account_utils import generate_account_number

from .forms import (
    GuarantorForm,
    GuarantorFormSet,
    LoanApplicationForm,
    LoanApprovalForm,
    LoanCollateralForm,
)
from .models import (
    EMISchedule,
    LoanAccount,
    LoanCollateral,
    LoanGuarantor,
    LoanRepayment,
    StandingInstruction,
)
from .services import (
    approve_loan,
    disburse_loan,
    reject_loan,
)


@auditor_or_above
def loan_list(request):
    loans = LoanAccount.objects.select_related('member', 'loan_product', 'branch')
    if not request.user.can_access_all_branches:
        loans = loans.filter(branch=request.current_branch)

    status_filter = request.GET.get('status', '')
    if status_filter:
        loans = loans.filter(status=status_filter)
    else:
        loans = loans.exclude(status__in=['rejected', 'written_off'])

    q = request.GET.get('q', '').strip()
    if q:
        from django.db import models as db_models

        loans = loans.filter(
            db_models.Q(loan_no__icontains=q)
            | db_models.Q(member__name__icontains=q)
            | db_models.Q(member__member_no__icontains=q)
        )

    loans = loans.order_by('-applied_date')
    paginator = Paginator(loans, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(
        request,
        'loans/list.html',
        {
            'loans': page_obj,
            'status_filter': status_filter,
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
        },
    )


@auditor_or_above
def loan_detail(request, pk):
    loan = get_object_or_404(
        LoanAccount.objects.select_related('member', 'loan_product', 'branch', 'director_recommendation'),
        pk=pk,
    )
    if not request.user.can_access_all_branches and loan.branch != request.current_branch:
        messages.error(request, 'You do not have access to this loan.')
        return redirect('loans:list')

    from apps.shares.models import ShareHolding

    guarantors = loan.guarantors.select_related('guarantor_member__branch').all()
    for g in guarantors:
        g.active_count = LoanGuarantor.active_guarantee_count(g.guarantor_member)
        holding = ShareHolding.objects.filter(member=g.guarantor_member, status='active').first()
        g.share_count = holding.share_count if holding else 0
        g.share_value = holding.total_amount if holding else 0
    collaterals = loan.collaterals.all()
    emi_schedule = EMISchedule.objects.filter(loan=loan).order_by('installment_no')
    repayments = LoanRepayment.objects.filter(loan=loan).order_by('-payment_date')[:20]

    approval_form = None
    if loan.status == 'applied':
        approval_form = LoanApprovalForm(initial={'approved_amount': loan.applied_amount})

    product = loan.loan_product
    guarantor_count = guarantors.count()
    guarantor_ok = not product.requires_guarantor or guarantor_count >= product.min_guarantors
    collateral_ok = not loan.loan_product.requires_collateral or loan.collaterals.exists()

    has_interest_slab = False
    if loan.gl_head:
        from apps.accounting.models import InterestMaster

        has_interest_slab = InterestMaster.objects.filter(account_head=loan.gl_head, is_active=True).exists()

    standing_instructions = StandingInstruction.objects.filter(loan=loan).order_by('-charge_date')

    from apps.accounting.models import JournalLine

    pending_vouchers = (
        JournalLine.objects.filter(
            account_number=loan.loan_no,
            journal_entry__is_posted=False,
            journal_entry__is_rejected=False,
            journal_entry__is_reversed=False,
        )
        .select_related('journal_entry', 'journal_entry__created_by')
        .order_by('-journal_entry__entry_date')[:20]
    )
    posted_vouchers = (
        JournalLine.objects.filter(
            account_number=loan.loan_no,
            journal_entry__is_posted=True,
            journal_entry__is_reversed=False,
        )
        .select_related('journal_entry', 'journal_entry__created_by')
        .order_by('-journal_entry__entry_date')[:20]
    )

    from apps.dayend.models import WorkingDay

    branch = getattr(request, 'current_branch', None)
    wd = WorkingDay.objects.filter(branch=branch).order_by('-current_date').first() if branch else None
    is_day_open = bool(wd and wd.is_day_open)

    return render(
        request,
        'loans/detail.html',
        {
            'loan': loan,
            'guarantors': guarantors,
            'collaterals': collaterals,
            'emi_schedule': emi_schedule,
            'repayments': repayments,
            'approval_form': approval_form,
            'guarantor_ok': guarantor_ok,
            'collateral_ok': collateral_ok,
            'guarantor_count': guarantor_count,
            'min_guarantors': product.min_guarantors if product.requires_guarantor else 0,
            'has_interest_slab': has_interest_slab,
            'standing_instructions': standing_instructions,
            'pending_vouchers': pending_vouchers,
            'posted_vouchers': posted_vouchers,
            'is_day_open': is_day_open,
            'working_date': wd.current_date if wd else None,
        },
    )


def _save_collateral_from_post(request, loan, mortgage_type):
    from decimal import Decimal

    if mortgage_type == 'gold':
        weight = request.POST.get('gold_weight_grams', '')
        purity = request.POST.get('gold_purity', '')
        value = request.POST.get('gold_estimated_value', '')
        if weight or purity or value:
            LoanCollateral.objects.create(
                loan=loan,
                collateral_type='gold',
                estimated_value=Decimal(value) if value else 0,
                gold_weight_grams=Decimal(weight) if weight else None,
                gold_purity=purity,
            )
    elif mortgage_type == 'lic':
        policy = request.POST.get('lic_policy_no', '')
        assured = request.POST.get('lic_sum_assured', '')
        surrender = request.POST.get('lic_surrender_value', '')
        if policy or assured or surrender:
            LoanCollateral.objects.create(
                loan=loan,
                collateral_type='lic',
                estimated_value=Decimal(surrender) if surrender else 0,
                lic_policy_no=policy,
                lic_sum_assured=Decimal(assured) if assured else None,
                lic_surrender_value=Decimal(surrender) if surrender else None,
            )
    elif mortgage_type == 'vehicle':
        reg = request.POST.get('vehicle_registration', '')
        make = request.POST.get('vehicle_make_model', '')
        year = request.POST.get('vehicle_year', '')
        if reg or make or year:
            LoanCollateral.objects.create(
                loan=loan,
                collateral_type='vehicle',
                estimated_value=0,
                vehicle_registration=reg,
                vehicle_make_model=make,
                vehicle_year=int(year) if year else None,
            )


def _block_deposit(deposit_type, deposit_id, loan):
    from apps.agents.models import PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit

    if deposit_type == 'fd':
        dep = FixedDeposit.objects.get(pk=deposit_id)
        dep.loan_against = True
        dep.blocked_by_loan = loan
        dep.save(update_fields=['loan_against', 'blocked_by_loan'])
        return dep.fd_no
    if deposit_type == 'rd':
        dep = RecurringDeposit.objects.get(pk=deposit_id)
        dep.loan_against = True
        dep.blocked_by_loan = loan
        dep.save(update_fields=['loan_against', 'blocked_by_loan'])
        return dep.rd_no
    if deposit_type == 'pigmmy':
        dep = PigmmyAccount.objects.get(pk=deposit_id)
        dep.loan_against = True
        dep.blocked_by_loan = loan
        dep.save(update_fields=['loan_against', 'blocked_by_loan'])
        return dep.account_no
    return ''


@cashier_required
@day_open_required
def loan_apply(request):
    import json as _json

    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before applying for a loan.')
        return redirect('loans:list')

    from apps.accounting.models import ChartOfAccounts, InterestMaster

    loan_heads = ChartOfAccounts.objects.filter(
        related_table_name='loan',
        is_active=True,
        allow_transactions=True,
    ).order_by('display_order', 'name')

    heads_json = _json.dumps(
        [
            {
                'id': h.pk,
                'code': h.code,
                'name': h.name,
                'ac_code': h.account_code or '',
                'interest_rate': str(
                    InterestMaster.objects.filter(
                        account_head=h,
                        is_active=True,
                    )
                    .values_list('interest_rate', flat=True)
                    .first()
                    or 0
                ),
            }
            for h in loan_heads
        ]
    )

    if request.method == 'POST':
        form = LoanApplicationForm(request.POST)
        guarantor_formset = GuarantorFormSet(request.POST, prefix='guarantors')

        if form.is_valid():
            head = form.cleaned_data['gl_head']
            amount = form.cleaned_data['applied_amount']

            try:
                with transaction.atomic():
                    loan = form.save(commit=False)
                    loan.branch = request.current_branch
                    from apps.core.date_utils import get_transaction_date

                    loan.applied_date = get_transaction_date(request.current_branch)
                    loan.status = 'applied'

                    slab = InterestMaster.objects.filter(
                        account_head=head,
                        is_active=True,
                    ).first()
                    loan.interest_rate = slab.interest_rate if slab else 0
                    loan.penal_interest_rate = 0
                    loan.mortgage_value = amount
                    ac_code = head.account_code or '026'
                    loan.loan_no = generate_account_number(request.current_branch, ac_code)
                    if not loan.loan_form_no:
                        today_str = loan.applied_date.strftime('%Y%m%d')
                        day_count = LoanAccount.objects.filter(
                            loan_form_no__startswith=f'LF-{today_str}-',
                        ).count()
                        loan.loan_form_no = f'LF-{today_str}-{day_count + 1}'
                    if not loan.mortgage_account_no:
                        loan.mortgage_account_no = f'MG-{loan.loan_no}'
                    loan.created_by = request.user
                    loan.save()

                    mortgage_deposit_type = request.POST.get('mortgage_deposit_type', '')
                    mortgage_deposit_id = request.POST.get('mortgage_deposit_id', '')
                    if mortgage_deposit_type and mortgage_deposit_id:
                        loan.mortgage_account_no = _block_deposit(
                            mortgage_deposit_type,
                            int(mortgage_deposit_id),
                            loan,
                        )
                        loan.save(update_fields=['mortgage_account_no'])

                    guarantor_formset = GuarantorFormSet(
                        request.POST,
                        prefix='guarantors',
                        instance=loan,
                    )
                    non_empty_forms = []
                    has_errors = False
                    for gf in guarantor_formset:
                        gf.empty_permitted = True
                        if gf.is_valid():
                            if (
                                gf.cleaned_data
                                and gf.cleaned_data.get('guarantor_member')
                                and not gf.cleaned_data.get('DELETE')
                            ):
                                non_empty_forms.append(gf)
                        else:
                            if not getattr(gf, '_empty', False) and gf.cleaned_data.get('guarantor_member'):
                                has_errors = True

                    if has_errors:
                        errors = []
                        for gf in guarantor_formset:
                            for _, errs in gf.errors.items():
                                errors.extend(errs)
                        if errors:
                            raise ValueError(' '.join(errors))

                    for gf in non_empty_forms:
                        gf.save()

                    _save_collateral_from_post(request, loan, mortgage_deposit_type)

                messages.success(request, f'Loan application {loan.loan_no} submitted.')
                return redirect('loans:detail', pk=loan.pk)
            except (ValueError, ValidationError) as e:
                messages.error(request, str(e))
        else:
            for field, errs in form.errors.items():
                for e in errs:
                    messages.error(request, f'{field}: {e}')
    else:
        form = LoanApplicationForm()
        guarantor_formset = GuarantorFormSet(prefix='guarantors')

    if not request.user.can_access_all_branches:
        form.fields['member'].queryset = form.fields['member'].queryset.filter(
            branch=request.current_branch,
        )

    return render(
        request,
        'loans/apply.html',
        {
            'form': form,
            'guarantor_formset': guarantor_formset,
            'heads_json': heads_json,
        },
    )


@manager_required
def loan_approve(request, pk):
    loan = get_object_or_404(LoanAccount, pk=pk)
    if not has_branch_access(request, loan.branch):
        messages.error(request, 'You do not have access to this loan.')
        return redirect('loans:list')
    if request.method != 'POST':
        return redirect('loans:detail', pk=pk)

    form = LoanApprovalForm(request.POST)
    if form.is_valid():
        action = form.cleaned_data['action']
        try:
            if action == 'approve':
                approved_amount = form.cleaned_data.get('approved_amount') or loan.applied_amount
                approve_loan(loan, approved_amount, request.user)
                messages.success(request, f'Loan {loan.loan_no} approved for {approved_amount}.')
            else:
                remarks = form.cleaned_data.get('remarks', '')
                reject_loan(loan, remarks, request.user)
                messages.warning(request, f'Loan {loan.loan_no} rejected.')
        except ValueError as e:
            messages.error(request, str(e))
    else:
        for field_errors in form.errors.values():
            for e in field_errors:
                messages.error(request, e)

    return redirect('loans:detail', pk=pk)


@manager_required
@day_open_required
def loan_disburse(request, pk):
    loan = get_object_or_404(LoanAccount, pk=pk)
    if not has_branch_access(request, loan.branch):
        messages.error(request, 'You do not have access to this loan.')
        return redirect('loans:list')
    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before disbursing loans.')
        return redirect('loans:detail', pk=pk)
    if request.method != 'POST':
        return redirect('loans:detail', pk=pk)

    try:
        disburse_loan(loan, request.current_branch, request.user)
        messages.success(request, f'Loan {loan.loan_no} disbursed. EMI schedule generated.')
    except ValueError as e:
        messages.error(request, str(e))

    return redirect('loans:detail', pk=pk)


@auditor_or_above
def loan_charge_list(request):
    instructions = StandingInstruction.objects.select_related(
        'loan__member',
        'branch',
        'created_by',
    ).order_by('-charge_date')
    if not request.user.can_access_all_branches:
        instructions = instructions.filter(branch=request.current_branch)
    paginator = Paginator(instructions, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(
        request,
        'loans/loan_charge_list.html',
        {
            'instructions': page_obj,
            'page_obj': page_obj,
            'is_paginated': page_obj.has_other_pages(),
            'paginator': paginator,
        },
    )


@cashier_required
@day_open_required
def loan_charge_create(request):
    from decimal import Decimal, InvalidOperation

    from .services import add_standing_instruction

    if request.current_branch is None:
        messages.warning(request, 'Please select a specific branch before adding loan charges.')
        return redirect('loans:loan_charge_list')

    loans = LoanAccount.objects.filter(
        status__in=['disbursed', 'npa'],
    ).select_related('member')
    if not request.user.can_access_all_branches:
        loans = loans.filter(branch=request.current_branch)

    if request.method == 'POST':
        loan_id = request.POST.get('loan')
        charge_type = request.POST.get('charge_type', '')
        amount_str = request.POST.get('amount', '0')
        narration = request.POST.get('narration', '')

        try:
            loan = LoanAccount.objects.get(pk=loan_id, status__in=['disbursed', 'npa'])
            if not has_branch_access(request, loan.branch):
                messages.error(request, 'You do not have access to this loan.')
                return redirect('loans:loan_charge_list')
            amount = Decimal(amount_str)
            if amount <= 0:
                raise ValueError('Amount must be positive.')
            si = add_standing_instruction(
                loan=loan,
                charge_type=charge_type,
                amount=amount,
                branch=request.current_branch,
                narration=narration,
                created_by=request.user,
            )
            messages.success(
                request, f'Loan charge added: {si.get_charge_type_display()} ₹{si.amount:,.2f} on {loan.loan_no}'
            )
            return redirect('loans:loan_charge_list')
        except LoanAccount.DoesNotExist:
            messages.error(request, 'Invalid loan selected.')
        except (InvalidOperation, ValueError) as e:
            messages.error(request, str(e))

    return render(
        request,
        'loans/loan_charge_form.html',
        {
            'loans': loans,
            'charge_types': StandingInstruction.CHARGE_TYPE_CHOICES,
        },
    )


@manager_required
def guarantor_add(request, loan_pk):
    loan = get_object_or_404(LoanAccount, pk=loan_pk)
    branch = getattr(request, 'current_branch', None)
    if branch and not request.user.can_access_all_branches and loan.branch != branch:
        messages.error(request, 'Access denied.')
        return redirect('loans:list')
    if loan.status in ('closed', 'rejected', 'written_off'):
        messages.error(request, 'Cannot add guarantors to this loan.')
        return redirect('loans:detail', pk=loan.pk)

    current_count = loan.guarantors.count()
    product = loan.loan_product
    if product.max_guarantors and current_count >= product.max_guarantors:
        messages.error(request, f'Maximum {product.max_guarantors} guarantors allowed.')
        return redirect('loans:detail', pk=loan.pk)

    if request.method == 'POST':
        form = GuarantorForm(request.POST)
        form._loan = loan
        if form.is_valid():
            guarantor = form.save(commit=False)
            guarantor.loan = loan
            share_account = form.cleaned_data.get('_share_account', '')
            if share_account and not guarantor.guarantor_share_account:
                guarantor.guarantor_share_account = share_account
            guarantor.save()
            messages.success(request, f'Guarantor {guarantor.guarantor_member.name} added.')
            return redirect('loans:detail', pk=loan.pk)
    else:
        form = GuarantorForm()
        form._loan = loan

    return render(
        request,
        'loans/guarantor_form.html',
        {
            'form': form,
            'loan': loan,
            'title': 'Add Guarantor',
        },
    )


@manager_required
def guarantor_edit(request, pk):
    guarantor = get_object_or_404(
        LoanGuarantor.objects.select_related('loan', 'loan__loan_product', 'guarantor_member'),
        pk=pk,
    )
    loan = guarantor.loan
    branch = getattr(request, 'current_branch', None)
    if branch and not request.user.can_access_all_branches and loan.branch != branch:
        messages.error(request, 'Access denied.')
        return redirect('loans:list')
    if loan.status in ('closed', 'rejected', 'written_off'):
        messages.error(request, 'Cannot edit guarantors on this loan.')
        return redirect('loans:detail', pk=loan.pk)

    if request.method == 'POST':
        form = GuarantorForm(request.POST, instance=guarantor)
        form._loan = loan
        if form.is_valid():
            g = form.save(commit=False)
            share_account = form.cleaned_data.get('_share_account', '')
            if share_account and not g.guarantor_share_account:
                g.guarantor_share_account = share_account
            g.save()
            messages.success(request, f'Guarantor {g.guarantor_member.name} updated.')
            return redirect('loans:detail', pk=loan.pk)
    else:
        form = GuarantorForm(instance=guarantor)
        form._loan = loan

    return render(
        request,
        'loans/guarantor_form.html',
        {
            'form': form,
            'loan': loan,
            'title': f'Edit Guarantor: {guarantor.guarantor_member.name}',
        },
    )


@manager_required
def guarantor_delete(request, pk):
    guarantor = get_object_or_404(
        LoanGuarantor.objects.select_related('loan', 'loan__loan_product', 'guarantor_member'),
        pk=pk,
    )
    loan = guarantor.loan
    branch = getattr(request, 'current_branch', None)
    if branch and not request.user.can_access_all_branches and loan.branch != branch:
        messages.error(request, 'Access denied.')
        return redirect('loans:list')
    if loan.status in ('closed', 'rejected', 'written_off'):
        messages.error(request, 'Cannot modify guarantors on this loan.')
        return redirect('loans:detail', pk=loan.pk)

    if request.method != 'POST':
        return redirect('loans:detail', pk=loan.pk)

    # For disbursed/active loans, enforce minimum guarantor count
    product = loan.loan_product
    if loan.status in ('disbursed', 'npa') and product.requires_guarantor:
        remaining = loan.guarantors.count() - 1
        if remaining < product.min_guarantors:
            messages.error(
                request,
                f'Cannot remove guarantor. Active loans require at least {product.min_guarantors} guarantor(s).',
            )
            return redirect('loans:detail', pk=loan.pk)

    name = guarantor.guarantor_member.name
    guarantor.delete()
    messages.success(request, f'Guarantor {name} removed.')
    return redirect('loans:detail', pk=loan.pk)


class EMIReceiptView(AuditorOrAboveMixin, View):
    def get(self, request, repayment_id):
        repayment = get_object_or_404(
            LoanRepayment.objects.select_related(
                'loan__member',
                'loan__loan_product',
                'branch',
                'created_by',
                'emi_schedule',
            ),
            id=repayment_id,
        )
        if not has_branch_access(request, repayment.branch):
            messages.error(request, 'You do not have access to this receipt.')
            return redirect('loans:list')
        return render(
            request,
            'receipts/emi_receipt.html',
            {
                'repayment': repayment,
                'amount_words': _amount_to_words(repayment.amount),
            },
        )


@manager_required
def collateral_add(request, loan_pk):
    loan = get_object_or_404(LoanAccount, pk=loan_pk)
    branch = getattr(request, 'current_branch', None)
    if branch and not request.user.can_access_all_branches and loan.branch != branch:
        messages.error(request, 'Access denied.')
        return redirect('loans:list')
    if loan.status in ('closed', 'rejected', 'written_off'):
        messages.error(request, 'Cannot add collateral to this loan.')
        return redirect('loans:detail', pk=loan.pk)

    if request.method == 'POST':
        form = LoanCollateralForm(request.POST, request.FILES)
        if form.is_valid():
            collateral = form.save(commit=False)
            collateral.loan = loan
            collateral.save()
            messages.success(request, f'{collateral.get_collateral_type_display()} collateral added.')
            return redirect('loans:detail', pk=loan.pk)
    else:
        form = LoanCollateralForm()

    return render(
        request,
        'loans/collateral_form.html',
        {
            'form': form,
            'loan': loan,
            'title': 'Add Collateral',
        },
    )


@manager_required
def collateral_edit(request, pk):
    collateral = get_object_or_404(LoanCollateral.objects.select_related('loan'), pk=pk)
    loan = collateral.loan
    branch = getattr(request, 'current_branch', None)
    if branch and not request.user.can_access_all_branches and loan.branch != branch:
        messages.error(request, 'Access denied.')
        return redirect('loans:list')

    if request.method == 'POST':
        form = LoanCollateralForm(request.POST, request.FILES, instance=collateral)
        if form.is_valid():
            form.save()
            messages.success(request, 'Collateral updated.')
            return redirect('loans:detail', pk=loan.pk)
    else:
        form = LoanCollateralForm(instance=collateral)

    return render(
        request,
        'loans/collateral_form.html',
        {
            'form': form,
            'loan': loan,
            'title': f'Edit Collateral: {collateral.get_collateral_type_display()}',
        },
    )


@manager_required
def collateral_delete(request, pk):
    collateral = get_object_or_404(LoanCollateral.objects.select_related('loan'), pk=pk)
    loan = collateral.loan
    branch = getattr(request, 'current_branch', None)
    if branch and not request.user.can_access_all_branches and loan.branch != branch:
        messages.error(request, 'Access denied.')
        return redirect('loans:list')
    if loan.status in ('closed', 'rejected', 'written_off'):
        messages.error(request, 'Cannot modify collateral on this loan.')
        return redirect('loans:detail', pk=loan.pk)

    if request.method != 'POST':
        return redirect('loans:detail', pk=loan.pk)

    desc = collateral.get_collateral_type_display()
    collateral.delete()
    messages.success(request, f'{desc} collateral removed.')
    return redirect('loans:detail', pk=loan.pk)


@auditor_or_above
def loan_ledger(request, pk):
    from decimal import Decimal

    loan = get_object_or_404(
        LoanAccount.objects.select_related('member', 'loan_product', 'branch'),
        pk=pk,
    )
    if not request.user.can_access_all_branches and loan.branch != request.current_branch:
        messages.error(request, 'You do not have access to this loan.')
        return redirect('loans:list')

    entries = []
    running_balance = Decimal('0')

    if loan.disbursed_date and loan.disbursed_amount:
        running_balance = loan.disbursed_amount
        entries.append(
            {
                'date': loan.disbursed_date,
                'type': 'Disbursement',
                'debit': loan.disbursed_amount,
                'credit': Decimal('0'),
                'balance': running_balance,
                'narration': f'Loan disbursed — {loan.loan_product.name}',
                'receipt': '',
            }
        )

    repayments = LoanRepayment.objects.filter(loan=loan).order_by('payment_date', 'pk')
    charges = StandingInstruction.objects.filter(loan=loan).order_by('charge_date', 'pk')

    repayment_list = list(repayments)
    charge_list = list(charges)

    ri, ci = 0, 0
    while ri < len(repayment_list) or ci < len(charge_list):
        pick_charge = False
        if ri >= len(repayment_list):
            pick_charge = True
        elif ci < len(charge_list):
            if charge_list[ci].charge_date < repayment_list[ri].payment_date:
                pick_charge = True

        if pick_charge:
            c = charge_list[ci]
            running_balance += c.amount
            entries.append(
                {
                    'date': c.charge_date,
                    'type': c.get_charge_type_display(),
                    'debit': c.amount,
                    'credit': Decimal('0'),
                    'balance': running_balance,
                    'narration': c.narration or c.get_charge_type_display(),
                    'receipt': '',
                }
            )
            ci += 1
        else:
            r = repayment_list[ri]
            running_balance -= r.amount
            entries.append(
                {
                    'date': r.payment_date,
                    'type': 'Repayment',
                    'debit': Decimal('0'),
                    'credit': r.amount,
                    'balance': running_balance,
                    'narration': f'Principal: {r.principal_adjusted}, Interest: {r.interest_adjusted}',
                    'receipt': r.receipt_no,
                }
            )
            ri += 1

    return render(
        request,
        'loans/ledger.html',
        {
            'loan': loan,
            'entries': entries,
            'running_balance': running_balance,
        },
    )


@manager_required
@day_open_required
def loan_reverse_repayment(request, pk, repayment_id):
    from .services import reverse_repayment

    loan = get_object_or_404(LoanAccount, pk=pk)
    if not has_branch_access(request, loan.branch):
        messages.error(request, 'You do not have access to this loan.')
        return redirect('loans:list')
    repayment = get_object_or_404(LoanRepayment, pk=repayment_id, loan=loan)

    from apps.accounts.permissions import is_date_locked

    branch = getattr(request, 'current_branch', None) or repayment.branch
    if is_date_locked(branch, repayment.payment_date):
        messages.error(request, 'Day-end has been completed for this date. Repayment cannot be reversed.')
        return redirect('loans:detail', pk=pk)

    if request.method == 'POST':
        try:
            reverse_repayment(repayment, request.user)
            messages.success(request, f'Repayment {repayment.receipt_no} cancelled successfully.')
        except ValueError as e:
            messages.error(request, str(e))
        return redirect('loans:detail', pk=pk)

    return render(request, 'loans/reverse_repayment.html', {'loan': loan, 'repayment': repayment})


@cashier_required
def member_deposits_api(request):
    from django.http import JsonResponse

    from apps.agents.models import PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit

    member_id = request.GET.get('member_id', '')
    deposit_type = request.GET.get('type', '')
    if not member_id:
        return JsonResponse({'deposits': []})

    deposits = []
    if deposit_type in ('fd', ''):
        for fd in FixedDeposit.objects.filter(
            member_id=member_id,
            status='active',
            loan_against=False,
        ).order_by('fd_no'):
            deposits.append(
                {
                    'id': fd.pk,
                    'type': 'fd',
                    'account_no': fd.fd_no,
                    'amount': str(fd.deposit_amount),
                    'label': f'FD {fd.fd_no} — ₹{fd.deposit_amount:,.2f}',
                }
            )
    if deposit_type in ('rd', ''):
        for rd in RecurringDeposit.objects.filter(
            member_id=member_id,
            status='active',
            loan_against=False,
        ).order_by('rd_no'):
            deposits.append(
                {
                    'id': rd.pk,
                    'type': 'rd',
                    'account_no': rd.rd_no,
                    'amount': str(rd.monthly_installment * rd.tenure_months),
                    'label': f'RD {rd.rd_no} — ₹{rd.monthly_installment:,.2f}/mo',
                }
            )
    if deposit_type in ('pigmmy', ''):
        for p in PigmmyAccount.objects.filter(
            member_id=member_id,
            status='active',
            loan_against=False,
        ).order_by('account_no'):
            deposits.append(
                {
                    'id': p.pk,
                    'type': 'pigmmy',
                    'account_no': p.account_no,
                    'amount': str(p.current_balance),
                    'label': f'Pigmy {p.account_no} — ₹{p.current_balance:,.2f}',
                }
            )
    return JsonResponse({'deposits': deposits})
