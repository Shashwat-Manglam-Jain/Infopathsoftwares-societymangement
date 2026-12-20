from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction

from apps.accounting.models import ChartOfAccounts
from apps.deposits.models import FixedDeposit
from apps.loans.models import LoanAccount, LoanProduct
from apps.members.models import Member
from apps.savings.models import SavingsAccount
from apps.shares.models import ShareConfig, ShareHolding


def _safe_str(val, default=''):
    if val is None:
        return default
    return str(val).strip() or default


def _safe_decimal(val, default=Decimal('0')):
    if val is None:
        return default
    try:
        return Decimal(str(val).strip())
    except (InvalidOperation, ValueError):
        return default


def _safe_int(val, default=0):
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


PREFIX_LIST = [
    ('Mrs.', 'Mrs.'),
    ('M/S', 'M/S'),
    ('Ms.', 'Ms.'),
    ('Mr.', 'Mr.'),
    ('Dr.', 'Dr.'),
    ('Shri', 'Shri'),
    ('Smt', 'Smt'),
    ('Ku', 'Ku'),
]

NPA_TYPE_MAP = {
    'Standard Asset': 'standard',
    'Sub Standard Asset': 'sub_standard',
    'Doubtfull Asset 1': 'doubtful_1',
    'Doubtfull Asset 2': 'doubtful_2',
    'Doubtfull Asset 3': 'doubtful_3',
    'Doubtful Asset 1': 'doubtful_1',
    'Doubtful Asset 2': 'doubtful_2',
    'Doubtful Asset 3': 'doubtful_3',
}

_LOAN_PRODUCT_DEFAULTS = [
    {
        'name': 'Regular Loan',
        'loan_category': 'regular',
        'mortgage_type': 'none',
        'interest_rate': Decimal('12'),
        'max_amount': Decimal('500000'),
        'max_tenure_months': 120,
        'interest_type': 'reducing_monthly',
        'allow_multiple': False,
        'requires_guarantor': True,
        'min_guarantors': 1,
        'max_guarantors': 2,
        'penal_interest_rate': Decimal('3'),
        'npa_days_threshold': 90,
    },
    {
        'name': 'Emergency Loan',
        'loan_category': 'emergency',
        'mortgage_type': 'none',
        'interest_rate': Decimal('12'),
        'max_amount': Decimal('100000'),
        'max_tenure_months': 24,
        'interest_type': 'reducing_monthly',
        'allow_multiple': False,
        'requires_guarantor': False,
        'penal_interest_rate': Decimal('3'),
        'npa_days_threshold': 90,
    },
    {
        'name': 'Loan Against FD',
        'loan_category': 'mortgage',
        'mortgage_type': 'fixed_deposit',
        'interest_rate': Decimal('10'),
        'max_amount': Decimal('5000000'),
        'max_tenure_months': 120,
        'interest_type': 'reducing_monthly',
        'allow_multiple': True,
        'requires_guarantor': False,
        'max_loan_to_deposit_ratio': Decimal('90'),
        'penal_interest_rate': Decimal('3'),
        'npa_days_threshold': 90,
    },
    {
        'name': 'Loan Against Pigmmy',
        'loan_category': 'mortgage',
        'mortgage_type': 'pigmmy',
        'interest_rate': Decimal('12'),
        'max_amount': Decimal('500000'),
        'max_tenure_months': 60,
        'interest_type': 'reducing_monthly',
        'allow_multiple': True,
        'requires_guarantor': False,
        'penal_interest_rate': Decimal('3'),
        'npa_days_threshold': 90,
    },
    {
        'name': 'Loan Against RD',
        'loan_category': 'mortgage',
        'mortgage_type': 'recurring_deposit',
        'interest_rate': Decimal('12'),
        'max_amount': Decimal('500000'),
        'max_tenure_months': 60,
        'interest_type': 'reducing_monthly',
        'allow_multiple': True,
        'requires_guarantor': False,
        'penal_interest_rate': Decimal('3'),
        'npa_days_threshold': 90,
    },
    {
        'name': 'Property Mortgage Loan',
        'loan_category': 'mortgage',
        'mortgage_type': 'property',
        'interest_rate': Decimal('15'),
        'max_amount': Decimal('10000000'),
        'max_tenure_months': 240,
        'interest_type': 'reducing_monthly',
        'allow_multiple': True,
        'requires_guarantor': True,
        'min_guarantors': 1,
        'max_guarantors': 2,
        'requires_collateral': True,
        'penal_interest_rate': Decimal('3'),
        'npa_days_threshold': 90,
    },
]


def _ensure_loan_products():
    """Auto-create the 6 standard LoanProducts if they don't exist."""
    gl_head = ChartOfAccounts.objects.filter(related_table_name='loan').first()
    result = {}
    for defaults in _LOAN_PRODUCT_DEFAULTS:
        cat = defaults['loan_category']
        mt = defaults['mortgage_type']
        product = LoanProduct.objects.filter(loan_category=cat, mortgage_type=mt).first()
        if not product:
            product = LoanProduct.objects.create(**defaults, gl_head=gl_head)
        result[(cat, mt)] = product
    for lp in LoanProduct.objects.filter(is_active=True):
        key = (lp.loan_category, lp.mortgage_type)
        if key not in result:
            result[key] = lp
    return result


# ---------------------------------------------------------------------------
# Legacy Subsidiary Ledger Import (Balance Sheet .xls format)
# ---------------------------------------------------------------------------

LEGACY_GL_MAP = {
    '003': {'type': 'shares', 'label': 'Share Capital'},
    '006': {'type': 'saving', 'label': 'Savings Deposit'},
    '007': {'type': 'client', 'label': 'Daily Deposit (Pigmmy)'},
    '008': {'type': 'fixed', 'label': 'Fixed Deposit'},
    '026': {'type': 'loan', 'label': 'Regular Loan', 'loan_cat': 'regular', 'mortgage_type': 'none'},
    '027': {'type': 'loan', 'label': 'Emergency Loan', 'loan_cat': 'emergency', 'mortgage_type': 'none'},
    '028': {'type': 'loan', 'label': 'Loan Against FD', 'loan_cat': 'mortgage', 'mortgage_type': 'fixed_deposit'},
    '029': {'type': 'loan', 'label': 'Loan Against Pigmmy', 'loan_cat': 'mortgage', 'mortgage_type': 'pigmmy'},
    '033': {'type': 'loan', 'label': 'Loan Against RD', 'loan_cat': 'mortgage', 'mortgage_type': 'recurring_deposit'},
    '034': {'type': 'recurring', 'label': 'Recurring Deposit'},
    '063': {'type': 'loan', 'label': 'Property Mortgage Loan', 'loan_cat': 'mortgage', 'mortgage_type': 'property'},
    '074': {'type': 'agent_security', 'label': 'Agent Security Deposit'},
    '075': {'type': 'director_security', 'label': 'Director Security Deposit'},
}


def _parse_legacy_name(raw_name):
    """Extract prefix and name from legacy format like 'Mrs.KOUTKAR MAYA A'."""
    raw = str(raw_name).strip()
    prefix = ''
    for pfx, mapped in PREFIX_LIST:
        if raw.startswith(pfx):
            prefix = mapped
            raw = raw[len(pfx) :].strip()
            break
    name = raw.strip('.').strip()
    return prefix, name


def _parse_legacy_gl_code(row3_value):
    """Extract GL code from row 3 like 'SHARE CAPITAL<>003'."""
    s = str(row3_value)
    if '<>' in s:
        return s.split('<>')[1].strip()
    return ''


def _xldate_to_date(xldate, datemode=0):
    """Convert Excel serial date to Python date."""
    if not xldate or xldate == 0:
        return None
    try:
        import xlrd

        return date(*xlrd.xldate_as_tuple(xldate, datemode)[:3])
    except Exception:
        return None


def _read_subsidiary_rows(ws):
    """Read data rows from a 3-column subsidiary ledger sheet (xlrd worksheet)."""
    rows = []
    for i in range(6, ws.nrows):
        acct_val = ws.cell_value(i, 0)
        if not isinstance(acct_val, (int, float)):
            continue
        try:
            acct_no = str(int(acct_val))
        except (ValueError, OverflowError):
            continue
        name = _safe_str(ws.cell_value(i, 1))
        try:
            balance = _safe_decimal(ws.cell_value(i, 2))
        except Exception:
            balance = Decimal('0')
        rows.append((i, acct_no, name, balance))
    return rows


def _get_or_create_member(member_cache, name, prefix, branch, user, next_no_ref):
    """Find an existing member by name or create a new one."""
    key = (prefix, name.upper())
    if key in member_cache:
        return member_cache[key], False

    existing = Member.objects.filter(name__iexact=name, prefix=prefix).first()
    if existing:
        member_cache[key] = existing
        return existing, False

    next_no_ref[0] += 1
    member_no = str(next_no_ref[0])
    member = Member(
        member_no=member_no,
        branch=branch,
        name=name[:200],
        prefix=prefix,
        phone='0000000000',
        join_date=date(2018, 3, 31),
        status='active',
        created_by=user,
    )
    member.save()
    member_cache[key] = member
    return member, True


def _find_gl_head(_legacy_code, account_type):
    """Find matching GL head by related_table_name."""
    head = ChartOfAccounts.objects.filter(related_table_name=account_type, allow_transactions=True).first()
    if head:
        return head
    return ChartOfAccounts.objects.filter(related_table_name=account_type).first()


def _import_legacy_shares(rows, branch, user, member_cache, next_no_ref):
    created = updated = skipped = 0
    errors = []
    config = ShareConfig.objects.filter(is_active=True).first()
    face_value = config.face_value_per_share if config else Decimal('100')
    existing = {sh.member_id: sh for sh in ShareHolding.objects.all()}

    to_create = []
    to_update = []

    for row_idx, _acct_no, raw_name, balance in rows:
        if balance <= 0:
            skipped += 1
            continue
        try:
            prefix, name = _parse_legacy_name(raw_name)
            member, _ = _get_or_create_member(member_cache, name, prefix, branch, user, next_no_ref)
            share_count = max(int(balance / face_value), 1) if face_value > 0 else 1

            ex = existing.get(member.pk)
            if ex:
                ex.share_count = share_count
                ex.total_amount = balance
                ex.status = 'active'
                to_update.append(ex)
            else:
                sh = ShareHolding(
                    member=member,
                    branch=branch,
                    share_count=share_count,
                    face_value_per_share=face_value,
                    total_amount=balance,
                    purchase_date=date(2018, 3, 31),
                    status='active',
                    created_by=user,
                )
                to_create.append(sh)
                existing[member.pk] = sh
        except Exception as e:
            errors.append(f'Row {row_idx}: {e}')

    if to_create:
        ShareHolding.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        ShareHolding.objects.bulk_update(to_update, ['share_count', 'total_amount', 'status'], batch_size=500)
        updated = len(to_update)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def _import_legacy_savings(rows, branch, user, gl_head, member_cache, next_no_ref):
    created = updated = skipped = 0
    errors = []
    existing = {sa.account_no: sa for sa in SavingsAccount.objects.all()}
    to_create = []
    to_update = []
    update_fields = ['member', 'current_balance', 'gl_head', 'status']

    for row_idx, acct_no, raw_name, balance in rows:
        try:
            prefix, name = _parse_legacy_name(raw_name)
            member, _ = _get_or_create_member(member_cache, name, prefix, branch, user, next_no_ref)
            ex = existing.get(acct_no)
            if ex:
                ex.member = member
                ex.current_balance = balance
                ex.gl_head = gl_head
                ex.status = 'active'
                to_update.append(ex)
            else:
                sa = SavingsAccount(
                    account_no=acct_no,
                    member=member,
                    branch=branch,
                    account_type='savings',
                    ownership_type='personal',
                    gl_head=gl_head,
                    opening_date=date(2018, 3, 31),
                    current_balance=balance,
                    status='active',
                    created_by=user,
                )
                to_create.append(sa)
                existing[acct_no] = sa
        except Exception as e:
            errors.append(f'Row {row_idx}: {e}')

    if to_create:
        SavingsAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        SavingsAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)
    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def _import_legacy_fixed_deposits(rows, branch, user, gl_head, member_cache, next_no_ref):
    created = updated = skipped = 0
    errors = []
    existing = {fd.fd_no: fd for fd in FixedDeposit.objects.all()}
    to_create = []
    to_update = []
    update_fields = ['member', 'deposit_amount', 'maturity_amount', 'gl_head', 'status']

    for row_idx, acct_no, raw_name, balance in rows:
        try:
            prefix, name = _parse_legacy_name(raw_name)
            member, _ = _get_or_create_member(member_cache, name, prefix, branch, user, next_no_ref)
            ex = existing.get(acct_no)
            if ex:
                ex.member = member
                ex.deposit_amount = abs(balance)
                ex.maturity_amount = abs(balance)
                ex.gl_head = gl_head
                ex.status = 'active'
                to_update.append(ex)
            else:
                fd = FixedDeposit(
                    fd_no=acct_no,
                    member=member,
                    branch=branch,
                    gl_head=gl_head,
                    deposit_amount=abs(balance),
                    interest_rate=Decimal('0'),
                    start_date=date(2018, 3, 31),
                    maturity_date=date(2028, 3, 31),
                    tenure_days=3650,
                    maturity_amount=abs(balance),
                    status='active',
                    created_by=user,
                )
                to_create.append(fd)
                existing[acct_no] = fd
        except Exception as e:
            errors.append(f'Row {row_idx}: {e}')

    if to_create:
        FixedDeposit.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        FixedDeposit.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)
    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def _ensure_fallback_agent(branch, user, member_cache, next_no_ref):
    """Return the first active agent, creating a default one if none exists."""
    from apps.agents.models import Agent

    agent = Agent.objects.first()
    if agent:
        return agent
    member, _ = _get_or_create_member(member_cache, 'DEFAULT AGENT', '', branch, user, next_no_ref)
    sa = SavingsAccount.objects.filter(member=member).first()
    if not sa:
        sa = SavingsAccount.objects.create(
            account_no=f'AGT-{member.member_no}',
            member=member,
            branch=branch,
            account_type='savings',
            ownership_type='personal',
            gl_head=ChartOfAccounts.objects.filter(related_table_name='saving').first(),
            opening_date=date(2018, 3, 31),
            status='active',
            created_by=user,
        )
    return Agent.objects.create(
        agent_code='AGT001',
        member=member,
        branch=branch,
        savings_account=sa,
        joining_date=date(2018, 3, 31),
        phone='0000000000',
        status='active',
        created_by=user,
    )


def _import_legacy_pigmmy(rows, branch, user, _gl_head, deposit_type, member_cache, next_no_ref):
    from apps.agents.models import PigmmyAccount

    created = updated = skipped = 0
    errors = []
    existing = {pa.account_no: pa for pa in PigmmyAccount.objects.all()}
    fallback_agent = _ensure_fallback_agent(branch, user, member_cache, next_no_ref)
    to_create = []
    to_update = []
    update_fields = ['member', 'deposit_type', 'current_balance', 'status']
    client_type = 'D' if deposit_type == 'daily' else 'M'

    for row_idx, acct_no, raw_name, balance in rows:
        try:
            prefix, name = _parse_legacy_name(raw_name)
            member, _ = _get_or_create_member(member_cache, name, prefix, branch, user, next_no_ref)
            ex = existing.get(acct_no)
            if ex:
                ex.member = member
                ex.deposit_type = deposit_type
                ex.current_balance = abs(balance) if balance else Decimal('0')
                ex.status = 'active'
                to_update.append(ex)
            else:
                if not fallback_agent:
                    skipped += 1
                    errors.append(f'Row {row_idx}: No agent exists')
                    continue
                pa = PigmmyAccount(
                    account_no=acct_no,
                    member=member,
                    branch=branch,
                    agent=fallback_agent,
                    client_type=client_type,
                    deposit_type=deposit_type,
                    installment_amount=abs(balance) if balance else Decimal('100'),
                    deposit_period_months=12,
                    interest_rate=Decimal('0'),
                    opening_date=date(2018, 3, 31),
                    maturity_date=date(2019, 3, 31),
                    status='active',
                    created_by=user,
                )
                to_create.append(pa)
                existing[acct_no] = pa
        except Exception as e:
            errors.append(f'Row {row_idx}: {e}')

    if to_create:
        PigmmyAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        PigmmyAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)
    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def _import_legacy_loans(rows, branch, user, gl_head, loan_cat, member_cache, next_no_ref, mortgage_type='none'):
    created = updated = skipped = 0
    errors = []

    loan_product = LoanProduct.objects.filter(loan_category=loan_cat, mortgage_type=mortgage_type).first()
    if not loan_product:
        loan_product = LoanProduct.objects.filter(loan_category=loan_cat).first()
    if not loan_product:
        loan_product = LoanProduct.objects.first()
    if not loan_product:
        return {
            'created': 0,
            'updated': 0,
            'skipped': 0,
            'errors': ['No LoanProduct exists. Create at least one loan product first.'],
        }

    existing = {la.loan_no: la for la in LoanAccount.objects.all()}
    to_create = []
    to_update = []
    update_fields = ['member', 'outstanding_principal', 'gl_head', 'loan_product', 'status']

    for row_idx, acct_no, raw_name, balance in rows:
        try:
            prefix, name = _parse_legacy_name(raw_name)
            member, _ = _get_or_create_member(member_cache, name, prefix, branch, user, next_no_ref)
            outstanding = abs(balance)
            status = 'disbursed' if outstanding > 0 else 'closed'

            ex = existing.get(acct_no)
            if ex:
                ex.member = member
                ex.outstanding_principal = outstanding
                ex.gl_head = gl_head
                ex.loan_product = loan_product
                ex.status = status
                to_update.append(ex)
            else:
                la = LoanAccount(
                    loan_no=acct_no,
                    member=member,
                    branch=branch,
                    loan_product=loan_product,
                    gl_head=gl_head,
                    applied_date=date(2018, 3, 31),
                    applied_amount=outstanding,
                    approved_date=date(2018, 3, 31),
                    approved_amount=outstanding,
                    disbursed_date=date(2018, 3, 31),
                    disbursed_amount=outstanding,
                    interest_rate=Decimal('12'),
                    penal_interest_rate=Decimal('3'),
                    tenure_months=24,
                    emi_amount=Decimal('0'),
                    outstanding_principal=outstanding,
                    status=status,
                    created_by=user,
                )
                to_create.append(la)
                existing[acct_no] = la
        except Exception as e:
            errors.append(f'Row {row_idx}: {e}')

    if to_create:
        LoanAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        LoanAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)
    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def _import_legacy_loan_npa(
    ws, datemode, branch, user, gl_head, loan_cat, member_cache, next_no_ref, mortgage_type='none'
):
    """Import from NPA sheet (17 cols) with detailed loan data and NPA classification."""
    import xlrd

    created = updated = skipped = 0
    errors = []

    loan_product = LoanProduct.objects.filter(loan_category=loan_cat, mortgage_type=mortgage_type).first()
    if not loan_product:
        loan_product = LoanProduct.objects.filter(loan_category=loan_cat).first()
    if not loan_product:
        loan_product = LoanProduct.objects.first()
    if not loan_product:
        return {
            'created': 0,
            'updated': 0,
            'skipped': 0,
            'errors': ['No LoanProduct exists.'],
        }

    existing = {la.loan_no: la for la in LoanAccount.objects.all()}
    to_create = []
    to_update = []
    update_fields = [
        'member',
        'applied_amount',
        'approved_amount',
        'disbursed_amount',
        'sanction_date',
        'sanction_amount',
        'emi_amount',
        'outstanding_principal',
        'outstanding_interest',
        'bal_penal',
        'bal_repayment',
        'disbursed_date',
        'loan_expiry_date',
        'npa_date',
        'npa_category',
        'npa_provision_percent',
        'npa_provision_amount',
        'overdue_days',
        'gl_head',
        'loan_product',
        'status',
    ]

    for i in range(5, ws.nrows):
        acct_val = ws.cell_value(i, 0)
        if not isinstance(acct_val, float):
            continue
        acct_no = str(int(acct_val))
        raw_name = str(ws.cell_value(i, 1)).strip()

        try:
            prefix, name = _parse_legacy_name(raw_name)
            member, _ = _get_or_create_member(member_cache, name, prefix, branch, user, next_no_ref)
            sac_date = _xldate_to_date(ws.cell_value(i, 2), datemode) or date(2018, 3, 31)
            sac_amount = _safe_decimal(ws.cell_value(i, 3))
            emi_amount = _safe_decimal(ws.cell_value(i, 5))
            principal_bal = abs(_safe_decimal(ws.cell_value(i, 6)))
            interest_bal = _safe_decimal(ws.cell_value(i, 7)) if ws.ncols > 7 else Decimal('0')
            penal_bal = _safe_decimal(ws.cell_value(i, 8)) if ws.ncols > 8 else Decimal('0')

            if ws.ncols > 9 and ws.cell_type(i, 9) != xlrd.XL_CELL_DATE:
                repayment_bal = _safe_decimal(ws.cell_value(i, 9))
            else:
                repayment_bal = Decimal('0')

            expiry_date = _xldate_to_date(ws.cell_value(i, 10), datemode) if ws.ncols > 10 else None

            npa_date = _xldate_to_date(ws.cell_value(i, 12), datemode) if ws.ncols > 12 else None
            npa_months = _safe_int(ws.cell_value(i, 13)) if ws.ncols > 13 else 0
            overdue_days = npa_months * 30
            npa_pct = _safe_decimal(ws.cell_value(i, 14)) if ws.ncols > 14 else Decimal('0')
            npa_provision = abs(_safe_decimal(ws.cell_value(i, 15))) if ws.ncols > 15 else Decimal('0')
            npa_type_raw = _safe_str(ws.cell_value(i, 16)) if ws.ncols > 16 else ''
            npa_category = NPA_TYPE_MAP.get(npa_type_raw, 'standard')

            is_npa = npa_type_raw and npa_type_raw != 'Standard Asset'
            if is_npa:
                status = 'npa'
            elif principal_bal > 0:
                status = 'disbursed'
            else:
                status = 'closed'

            ex = existing.get(acct_no)
            if ex:
                ex.member = member
                ex.applied_amount = sac_amount
                ex.approved_amount = sac_amount
                ex.disbursed_amount = sac_amount
                ex.sanction_date = sac_date
                ex.sanction_amount = sac_amount
                ex.emi_amount = emi_amount
                ex.outstanding_principal = principal_bal
                ex.outstanding_interest = abs(interest_bal)
                ex.bal_penal = abs(penal_bal)
                ex.bal_repayment = abs(repayment_bal)
                ex.disbursed_date = sac_date
                ex.loan_expiry_date = expiry_date
                ex.npa_date = npa_date
                ex.npa_category = npa_category
                ex.npa_provision_percent = npa_pct
                ex.npa_provision_amount = npa_provision
                ex.overdue_days = overdue_days
                ex.gl_head = gl_head
                ex.loan_product = loan_product
                ex.status = status
                to_update.append(ex)
            else:
                la = LoanAccount(
                    loan_no=acct_no,
                    member=member,
                    branch=branch,
                    loan_product=loan_product,
                    gl_head=gl_head,
                    applied_date=sac_date,
                    applied_amount=sac_amount,
                    approved_date=sac_date,
                    approved_amount=sac_amount,
                    disbursed_date=sac_date,
                    disbursed_amount=sac_amount,
                    sanction_date=sac_date,
                    sanction_amount=sac_amount,
                    interest_rate=Decimal('12'),
                    penal_interest_rate=Decimal('3'),
                    tenure_months=24,
                    emi_amount=emi_amount,
                    loan_expiry_date=expiry_date,
                    outstanding_principal=principal_bal,
                    outstanding_interest=abs(interest_bal),
                    bal_penal=abs(penal_bal),
                    bal_repayment=abs(repayment_bal),
                    npa_date=npa_date,
                    npa_category=npa_category,
                    npa_provision_percent=npa_pct,
                    npa_provision_amount=npa_provision,
                    overdue_days=overdue_days,
                    status=status,
                    created_by=user,
                )
                to_create.append(la)
                existing[acct_no] = la
        except Exception as e:
            errors.append(f'Row {i}: {e}')

    if to_create:
        LoanAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        LoanAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)
    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def detect_legacy_format(file_path):
    """Check if a file is in legacy subsidiary ledger format (.xls with <> GL codes)."""
    try:
        import xlrd

        wb = xlrd.open_workbook(file_path)
        names = wb.sheet_names()
        wb.release_resources()
        for name in names:
            if any(
                kw in name.lower()
                for kw in ['share_capital', 'saving_deposit', 'fixeddeposit', 'dailydeposit', 'regularloan', 'loan_npa']
            ):
                return True
    except Exception:
        pass
    return False


def get_legacy_sheets_info(file_path):
    """Return list of importable sheets from a legacy .xls file."""
    import xlrd

    wb = xlrd.open_workbook(file_path)
    sheets = []
    for name in wb.sheet_names():
        ws = wb.sheet_by_name(name)
        if ws.nrows < 6:
            continue
        gl_code = _parse_legacy_gl_code(ws.cell_value(3, 0) if ws.nrows > 3 else '')
        if not gl_code or gl_code not in LEGACY_GL_MAP:
            continue
        info = LEGACY_GL_MAP[gl_code]
        data_rows = sum(1 for i in range(6, ws.nrows) if isinstance(ws.cell_value(i, 0), float))
        if data_rows == 0:
            continue
        is_npa = ws.ncols > 10
        sheets.append(
            {
                'key': name,
                'label': f'{info["label"]} ({data_rows} accounts)' + (' [NPA Detail]' if is_npa else ''),
                'gl_code': gl_code,
                'data_rows': data_rows,
                'is_npa': is_npa,
            }
        )
    wb.release_resources()
    return sheets


def run_legacy_import(file_path, selected_sheets, branch, user, progress_cb=None):
    """Import data from legacy subsidiary ledger .xls format (balance sheet)."""
    import xlrd

    _ensure_loan_products()
    wb = xlrd.open_workbook(file_path)
    datemode = wb.datemode
    results = {}

    max_member_no = 0
    for m in Member.objects.values_list('member_no', flat=True):
        try:
            max_member_no = max(max_member_no, int(m))
        except (ValueError, TypeError):
            pass
    next_no_ref = [max_member_no]
    member_cache = {}
    for m in Member.objects.all():
        key = (m.prefix, m.name.upper())
        member_cache[key] = m

    ordered = [s for s in selected_sheets if s in wb.sheet_names()]
    total = len(ordered)

    for idx, sheet_name in enumerate(ordered):
        ws = wb.sheet_by_name(sheet_name)
        gl_code = _parse_legacy_gl_code(ws.cell_value(3, 0) if ws.nrows > 3 else '')
        info = LEGACY_GL_MAP.get(gl_code, {})
        account_type = info.get('type', '')
        label = info.get('label', sheet_name)

        if progress_cb:
            progress_cb(idx, total, label)

        is_npa = ws.ncols > 10

        try:
            with transaction.atomic():
                if account_type == 'shares':
                    rows = _read_subsidiary_rows(ws)
                    result = _import_legacy_shares(rows, branch, user, member_cache, next_no_ref)

                elif account_type == 'saving':
                    gl_head = _find_gl_head(gl_code, 'saving')
                    rows = _read_subsidiary_rows(ws)
                    result = _import_legacy_savings(rows, branch, user, gl_head, member_cache, next_no_ref)

                elif account_type == 'fixed':
                    gl_head = _find_gl_head(gl_code, 'fixed')
                    rows = _read_subsidiary_rows(ws)
                    result = _import_legacy_fixed_deposits(rows, branch, user, gl_head, member_cache, next_no_ref)

                elif account_type in ('client',):
                    gl_head = _find_gl_head(gl_code, 'client')
                    deposit_type = 'daily' if gl_code == '007' else 'monthly'
                    rows = _read_subsidiary_rows(ws)
                    result = _import_legacy_pigmmy(rows, branch, user, gl_head, deposit_type, member_cache, next_no_ref)

                elif account_type == 'recurring':
                    gl_head = _find_gl_head(gl_code, 'recurring')
                    rows = _read_subsidiary_rows(ws)
                    result = _import_legacy_pigmmy(rows, branch, user, gl_head, 'monthly', member_cache, next_no_ref)

                elif account_type == 'loan':
                    loan_cat = info.get('loan_cat', 'regular')
                    mort_type = info.get('mortgage_type', 'none')
                    gl_head = ChartOfAccounts.objects.filter(
                        related_table_name='loan', name__icontains=label.split('(')[0].strip()
                    ).first() or _find_gl_head(gl_code, 'loan')

                    if is_npa:
                        result = _import_legacy_loan_npa(
                            ws,
                            datemode,
                            branch,
                            user,
                            gl_head,
                            loan_cat,
                            member_cache,
                            next_no_ref,
                            mortgage_type=mort_type,
                        )
                    else:
                        rows = _read_subsidiary_rows(ws)
                        result = _import_legacy_loans(
                            rows,
                            branch,
                            user,
                            gl_head,
                            loan_cat,
                            member_cache,
                            next_no_ref,
                            mortgage_type=mort_type,
                        )

                elif account_type in ('agent_security', 'director_security'):
                    gl_head = _find_gl_head(gl_code, 'fixed')
                    rows = _read_subsidiary_rows(ws)
                    result = _import_legacy_fixed_deposits(rows, branch, user, gl_head, member_cache, next_no_ref)

                else:
                    result = {
                        'created': 0,
                        'updated': 0,
                        'skipped': 0,
                        'errors': [f'Unknown account type: {account_type}'],
                    }

        except Exception as exc:
            result = {'created': 0, 'updated': 0, 'skipped': 0, 'errors': [str(exc)]}

        result['label'] = label
        results[sheet_name] = result

    new_members = next_no_ref[0] - max_member_no
    if new_members > 0:
        results['_members'] = {
            'label': 'Customers (auto-created)',
            'created': new_members,
            'updated': 0,
            'skipped': 0,
            'errors': [],
        }

    wb.release_resources()
    return results
