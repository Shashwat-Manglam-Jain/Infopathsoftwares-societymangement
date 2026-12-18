from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction

from apps.accounting.models import ChartOfAccounts, InterestMaster
from apps.agents.models import Agent, PigmmyAccount
from apps.deposits.models import FixedDeposit, RecurringDeposit
from apps.loans.models import LoanAccount, LoanGuarantor, LoanProduct
from apps.members.models import Member
from apps.savings.models import SavingsAccount
from apps.shares.models import ShareConfig, ShareHolding

SQL_EXACT = frozenset({'GO'})
SQL_PREFIXES = ('USE [', 'SET ANSI_', 'SET QUOTED_', 'INSERT [', 'SELECT ', 'CREATE ', '/****** Object:')


def _safe_str(val, default=''):
    if val is None:
        return default
    s = str(val).strip()
    if s in SQL_EXACT or any(s.startswith(m) for m in SQL_PREFIXES):
        return default
    return s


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


def _safe_date(val, default=None):
    if val is None:
        return default
    if hasattr(val, 'date'):
        d = val.date()
    elif isinstance(val, date):
        d = val
    else:
        return default
    if d.year <= 1900:
        return default
    return d


RELATED_TABLE_MAP = {
    'Group': ('group', False),
    'AGENT': ('agent', True),
    'Agent': ('agent', True),
    'CLIENT': ('client', True),
    'Client': ('client', True),
    'SB': ('saving', True),
    'FD': ('fixed', True),
    'RD': ('recurring', True),
    'Loan': ('loan', True),
    'Shares': ('shares', True),
    'Bank': ('bank', True),
    'Interest P': ('interest_paid', True),
    'Interest R': ('interest_received', True),
    'Others': ('general', True),
}

ACCOUNT_GROUP_MAP = {
    'A': 'asset',
    'B': 'asset',
    'E': 'expense',
    'I': 'income',
    'L': 'liability',
    'S': 'asset',
}


_LEGACY_CODE_TO_RT = {
    '003': 'shares',
    '006': 'saving',
    '007': 'client',
    '008': 'fixed',
    '026': 'loan',
    '027': 'loan',
    '028': 'loan',
    '029': 'loan',
    '033': 'loan',
    '034': 'recurring',
    '063': 'loan',
    '074': 'agent',
    '075': 'security',
}

_NAME_KEYWORDS_TO_RT = [
    ('share capital', 'shares'),
    ('saving', 'saving'),
    ('current account', 'current'),
    ('current a/c', 'current'),
    ('fixed deposit', 'fixed'),
    ('fdr', 'fixed'),
    ('recurring deposit', 'recurring'),
    ('rd deposit', 'recurring'),
    ('daily deposit', 'client'),
    ('pigmy', 'client'),
    ('pigmmy', 'client'),
    ('agent security', 'agent'),
    ('director security', 'security'),
    ('security deposit', 'security'),
    ('loan', 'loan'),
    ('advance', 'advance'),
]


def _derive_related_table(code, name, rt_from_map):
    """Refine related_table_name when the Excel head_type column was empty."""
    if rt_from_map != 'general':
        return rt_from_map
    code_suffix = code[1:] if len(code) > 1 else ''
    if code_suffix in _LEGACY_CODE_TO_RT:
        return _LEGACY_CODE_TO_RT[code_suffix]
    name_lower = (name or '').lower()
    for keyword, rt in _NAME_KEYWORDS_TO_RT:
        if keyword in name_lower:
            return rt
    return rt_from_map


def _derive_account_type(code, name, related_table):
    """Derive account_type for CRR/SLR calculation from head name and code."""
    name_lower = name.lower()
    if related_table == 'bank':
        return 'bank'
    if 'bank' in name_lower and any(w in name_lower for w in ('account', 'balance', 'deposit', 'saving', 'current')):
        return 'bank'
    if code in ('B000', 'S002'):
        return 'cash'
    if 'cash' in name_lower and 'cashbook' not in name_lower:
        return 'cash'
    return ''


OWNERSHIP_MAP = {
    'Personal': 'personal',
    'Individual': 'personal',
    'Joint': 'joint',
    'Society': 'society',
}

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

MORTGAGE_TYPE_MAP = {
    'FD': ('mortgage', 'fixed_deposit'),
    'PIGMMY': ('mortgage', 'pigmmy'),
    'RD': ('mortgage', 'recurring_deposit'),
    'HOME': ('mortgage', 'property'),
    'Others': ('regular', 'none'),
    '': ('regular', 'none'),
}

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


def ensure_loan_products():
    """Auto-create the 6 standard LoanProducts if they don't exist.
    Returns {(loan_category, mortgage_type): LoanProduct} lookup dict.
    """
    gl_head = ChartOfAccounts.objects.filter(related_table_name='loan').first()
    result = {}
    for defaults in _LOAN_PRODUCT_DEFAULTS:
        cat = defaults['loan_category']
        mt = defaults['mortgage_type']
        product = LoanProduct.objects.filter(
            loan_category=cat,
            mortgage_type=mt,
        ).first()
        if not product:
            product = LoanProduct.objects.create(**defaults, gl_head=gl_head)
        result[(cat, mt)] = product
    for lp in LoanProduct.objects.filter(is_active=True):
        key = (lp.loan_category, lp.mortgage_type)
        if key not in result:
            result[key] = lp
    return result


def _build_share_account_map(workbook):
    """Build {share_acct_no_str: member_no_str} from Account_master Shares rows."""
    result = {}
    if 'Account_master' not in workbook.sheetnames:
        return result
    ws = workbook['Account_master']
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        rt = _safe_str(vals[13]) if len(vals) > 13 else ''
        if rt != 'Shares':
            continue
        cust_id = vals[0]
        acct_no = vals[1]
        if cust_id is not None and acct_no is not None:
            member_no = str(int(cust_id)) if isinstance(cust_id, (int, float)) else str(cust_id)
            share_acct = str(int(acct_no)) if isinstance(acct_no, (int, float)) else str(acct_no)
            result[share_acct] = member_no
    return result


def _build_agent_acct_map(workbook):
    """Build {agent_acct_no_str: member_no_str} from Account_master AGENT rows."""
    result = {}
    if 'Account_master' not in workbook.sheetnames:
        return result
    ws = workbook['Account_master']
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        rt = _safe_str(vals[13]) if len(vals) > 13 else ''
        if rt != 'AGENT':
            continue
        cust_id = vals[0]
        acct_no = vals[1]
        if cust_id is not None and acct_no is not None:
            member_no = str(int(cust_id)) if isinstance(cust_id, (int, float)) else str(cust_id)
            agent_acct = str(int(acct_no)) if isinstance(acct_no, (int, float)) else str(acct_no)
            result[agent_acct] = member_no
    return result


def import_head_master(ws, _branch):
    created = updated = skipped = 0
    errors = []
    rows = []
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        code = _safe_str(vals[0])
        if not code:
            continue
        rows.append((i, vals))

    existing_by_code = {h.code: h for h in ChartOfAccounts.objects.all()}
    objects_to_create = []
    objects_to_update = []
    update_fields = [
        'name',
        'head_name_regional',
        'account_group',
        'account_type',
        'related_table_name',
        'allow_transactions',
        'opening_balance',
        'debit_balance',
        'credit_balance',
        'current_balance',
        'account_code',
        'is_active',
        'sub_group',
    ]

    for row_num, vals in rows:
        try:
            code = _safe_str(vals[0])
            name = _safe_str(vals[1])
            name_regional = _safe_str(vals[2])
            account_code_raw = _safe_int(vals[4]) if len(vals) > 4 else 0
            account_code = str(account_code_raw).zfill(3) if account_code_raw > 0 else ''
            rt_raw = _safe_str(vals[5]) if len(vals) > 5 else ''
            related_table, allow_txn = RELATED_TABLE_MAP.get(rt_raw, ('general', True))
            related_table = _derive_related_table(code, name, related_table)
            opening_balance = _safe_decimal(vals[9]) if len(vals) > 9 else Decimal('0')
            debit_balance = _safe_decimal(vals[10]) if len(vals) > 10 else Decimal('0')
            credit_balance = _safe_decimal(vals[11]) if len(vals) > 11 else Decimal('0')
            is_active = True
            sub_group = _safe_str(vals[12]) if len(vals) > 12 else ''

            prefix = code[0] if code else 'S'
            account_group = ACCOUNT_GROUP_MAP.get(prefix, 'asset')
            account_type = _derive_account_type(code, name, related_table)

            if account_group in ('asset', 'expense'):
                current_balance = opening_balance + debit_balance - credit_balance
            else:
                current_balance = opening_balance + credit_balance - debit_balance

            existing = existing_by_code.get(code)
            if existing:
                existing.name = name[:200] or code
                existing.head_name_regional = name_regional[:200]
                existing.account_group = account_group
                existing.related_table_name = related_table
                existing.allow_transactions = allow_txn
                existing.opening_balance = opening_balance
                existing.debit_balance = debit_balance
                existing.credit_balance = credit_balance
                existing.current_balance = current_balance
                existing.account_type = account_type
                if account_code:
                    existing.account_code = account_code[:3]
                existing.is_active = is_active
                existing.sub_group = sub_group[:10]
                objects_to_update.append(existing)
            else:
                obj = ChartOfAccounts(
                    code=code,
                    name=name[:200] or code,
                    head_name_regional=name_regional[:200],
                    account_group=account_group,
                    account_type=account_type,
                    related_table_name=related_table,
                    allow_transactions=allow_txn,
                    opening_balance=opening_balance,
                    debit_balance=debit_balance,
                    credit_balance=credit_balance,
                    current_balance=current_balance,
                    account_code=account_code[:3] if account_code else '',
                    is_active=is_active,
                    sub_group=sub_group[:10],
                )
                objects_to_create.append(obj)
                existing_by_code[code] = obj
        except Exception as e:
            errors.append(f'Row {row_num}: {e}')

    if objects_to_create:
        ChartOfAccounts.objects.bulk_create(objects_to_create, batch_size=500)
        created = len(objects_to_create)
    if objects_to_update:
        ChartOfAccounts.objects.bulk_update(objects_to_update, update_fields, batch_size=500)
        updated = len(objects_to_update)

    # Set parent references in bulk
    code_to_parent = {}
    for _, vals in rows:
        code = _safe_str(vals[0])
        parent_code = _safe_str(vals[3]) if len(vals) > 3 else ''
        if parent_code and parent_code != code:
            code_to_parent[code] = parent_code

    if code_to_parent:
        all_heads = {h.code: h for h in ChartOfAccounts.objects.all()}
        to_update_parents = []
        for code, parent_code in code_to_parent.items():
            head = all_heads.get(code)
            parent = all_heads.get(parent_code)
            if head and parent:
                head.parent = parent
                to_update_parents.append(head)
        if to_update_parents:
            ChartOfAccounts.objects.bulk_update(to_update_parents, ['parent'], batch_size=500)

    imported_codes = {_safe_str(vals[0]) for _, vals in rows}
    imported_rts = set(
        ChartOfAccounts.objects.filter(code__in=imported_codes)
        .exclude(related_table_name__in=('general', 'group'))
        .values_list('related_table_name', flat=True)
        .distinct()
    )
    if imported_rts:
        deactivated = (
            ChartOfAccounts.objects.filter(related_table_name__in=imported_rts, is_active=True)
            .exclude(code__in=imported_codes)
            .update(is_active=False)
        )
        if deactivated:
            errors.append(f'Deactivated {deactivated} pre-existing heads superseded by imported heads')

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_customer_master(ws, branch, user):
    created = updated = skipped = 0
    errors = []

    existing_by_no = {m.member_no: m for m in Member.objects.all()}
    to_create = []
    to_update = []
    update_fields = [
        'branch',
        'name',
        'prefix',
        'address',
        'phone',
        'pincode',
        'city',
        'occupation',
        'join_date',
        'is_director',
        'is_employee',
        'is_nominal_member',
        'status',
        'created_by',
    ]

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        cust_id = vals[0]
        if cust_id is None:
            continue
        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue

        try:
            prefix_raw = _safe_str(vals[1]).lower()
            prefix = ''
            for match, mapped in PREFIX_LIST:
                if match.rstrip('.').lower() in prefix_raw:
                    prefix = mapped
                    break

            name = _safe_str(vals[2])
            if not name:
                skipped += 1
                continue

            address = _safe_str(vals[3])
            address2 = _safe_str(vals[4])
            pincode = _safe_str(vals[5])
            city = _safe_str(vals[6])
            phone = _safe_str(vals[7])
            occupation = _safe_str(vals[8]) if len(vals) > 8 else ''
            join_date = _safe_date(vals[13], date(2018, 3, 31)) if len(vals) > 13 else date(2018, 3, 31)
            is_director = _safe_str(vals[10]).upper() == 'Y' if len(vals) > 10 else False
            is_employee = _safe_str(vals[11]).upper() == 'Y' if len(vals) > 11 else False
            is_nominal = _safe_str(vals[15]).upper() == 'Y' if len(vals) > 15 else False

            full_address = address
            if address2 and address2 not in ('-', ' '):
                full_address = f'{address}\n{address2}'

            if not phone or phone in (' ', '-', '0'):
                phone = '0000000000'

            existing = existing_by_no.get(member_no)
            if existing:
                existing.branch = branch
                existing.name = name[:200]
                existing.prefix = prefix
                existing.address = full_address
                existing.phone = phone[:15]
                existing.pincode = str(pincode)[:10]
                existing.city = city[:100]
                existing.occupation = occupation[:100]
                existing.join_date = join_date
                existing.is_director = is_director
                existing.is_employee = is_employee
                existing.is_nominal_member = is_nominal
                existing.status = 'active'
                existing.created_by = user
                to_update.append(existing)
            else:
                obj = Member(
                    member_no=member_no,
                    branch=branch,
                    name=name[:200],
                    prefix=prefix,
                    address=full_address,
                    phone=phone[:15],
                    pincode=str(pincode)[:10],
                    city=city[:100],
                    occupation=occupation[:100],
                    join_date=join_date,
                    is_director=is_director,
                    is_employee=is_employee,
                    is_nominal_member=is_nominal,
                    status='active',
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_no[member_no] = obj
        except Exception as e:
            errors.append(f'Row {i} (member {member_no}): {e}')

    if to_create:
        Member.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        Member.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_savings_accounts(ws, branch, user):
    created = updated = skipped = 0
    errors = []

    sb_head = ChartOfAccounts.objects.filter(related_table_name='saving').first()
    members_by_no = {m.member_no: m for m in Member.objects.all()}
    existing_by_acct = {sa.account_no: sa for sa in SavingsAccount.objects.all()}
    to_create = []
    to_update = []
    update_fields = [
        'member',
        'branch',
        'account_type',
        'ownership_type',
        'gl_head',
        'opening_date',
        'current_balance',
        'status',
        'created_by',
    ]

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        rt = _safe_str(vals[13]) if len(vals) > 13 else ''
        if rt != 'SB':
            continue

        cust_id = vals[0]
        acct_no = vals[1]
        if cust_id is None or acct_no is None:
            continue

        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue
        account_no = str(int(acct_no)) if isinstance(acct_no, (int, float)) else _safe_str(acct_no)

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                errors.append(f'Row {i}: Member {member_no} not found')
                continue

            opening_date = _safe_date(vals[4], date(2018, 3, 31))
            status_flag = _safe_int(vals[5])
            balance = _safe_decimal(vals[6])
            ownership_raw = _safe_str(vals[11]) if len(vals) > 11 else 'Personal'
            ownership = OWNERSHIP_MAP.get(ownership_raw, 'personal')
            status = 'active' if status_flag == 0 else 'closed'

            existing = existing_by_acct.get(account_no)
            if existing:
                existing.member = member
                existing.branch = branch
                existing.account_type = 'savings'
                existing.ownership_type = ownership
                existing.gl_head = sb_head
                existing.opening_date = opening_date
                existing.current_balance = balance
                existing.status = status
                existing.created_by = user
                to_update.append(existing)
            else:
                obj = SavingsAccount(
                    account_no=account_no,
                    member=member,
                    branch=branch,
                    account_type='savings',
                    ownership_type=ownership,
                    gl_head=sb_head,
                    opening_date=opening_date,
                    current_balance=balance,
                    status=status,
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_acct[account_no] = obj
        except Exception as e:
            errors.append(f'Row {i} (account {account_no}): {e}')

    if to_create:
        SavingsAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        SavingsAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

    interest_slab = InterestMaster.objects.filter(account_head__related_table_name='saving', is_active=True).first()
    if interest_slab:
        zero_rate = SavingsAccount.objects.filter(interest_rate=0, status='active')
        rate_updated = zero_rate.update(interest_rate=interest_slab.interest_rate)
        if rate_updated:
            errors.append(f'Set interest_rate={interest_slab.interest_rate}% on {rate_updated} savings accounts')
    else:
        zero_count = SavingsAccount.objects.filter(interest_rate=0, status='active').count()
        if zero_count:
            errors.append(
                f'{zero_count} savings accounts have interest_rate=0. '
                'Configure Interest Master for savings to enable interest accrual.'
            )

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_deposits(ws, branch, user, *, account_balances=None):
    created = updated = skipped = 0
    errors = []

    fd_head = ChartOfAccounts.objects.filter(related_table_name='fixed').first()
    members_by_no = {m.member_no: m for m in Member.objects.all()}
    existing_by_fd = {fd.fd_no: fd for fd in FixedDeposit.objects.all()}
    ab = account_balances or {}
    to_create = []
    to_update = []
    update_fields = [
        'member',
        'branch',
        'gl_head',
        'deposit_amount',
        'interest_rate',
        'start_date',
        'maturity_date',
        'tenure_days',
        'maturity_amount',
        'status',
        'created_by',
    ]

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        cust_id = vals[0]
        deposit_no = vals[1]
        if cust_id is None or deposit_no is None:
            continue

        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue
        fd_no = str(int(deposit_no)) if isinstance(deposit_no, (int, float)) else _safe_str(deposit_no)

        if fd_no.startswith('74'):
            skipped += 1
            continue

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                errors.append(f'Row {i}: Member {member_no} not found')
                continue

            amount = _safe_decimal(vals[3])
            start_date = _safe_date(vals[4], date(2018, 3, 31))
            tenure_val = _safe_int(vals[5])
            tenure_unit = _safe_str(vals[6]).lower()
            interest_rate = min(_safe_decimal(vals[7]), Decimal('999.99'))
            maturity_amount = _safe_decimal(vals[8])
            maturity_date = _safe_date(vals[9])

            if 'day' in tenure_unit:
                tenure_days = tenure_val
            elif 'year' in tenure_unit:
                tenure_days = tenure_val * 365
            else:
                tenure_days = tenure_val * 30

            if not maturity_date:
                maturity_date = start_date + timedelta(days=tenure_days)

            if fd_no in ab:
                _acct_bal, acct_status = ab[fd_no]
                status = 'active' if acct_status == 0 else 'closed'
            else:
                status = 'active'

            existing = existing_by_fd.get(fd_no)
            if existing:
                existing.member = member
                existing.branch = branch
                existing.gl_head = fd_head
                existing.deposit_amount = amount
                existing.interest_rate = interest_rate
                existing.start_date = start_date
                existing.maturity_date = maturity_date
                existing.tenure_days = tenure_days
                existing.maturity_amount = maturity_amount or amount
                existing.status = status
                existing.created_by = user
                to_update.append(existing)
            else:
                obj = FixedDeposit(
                    fd_no=fd_no,
                    member=member,
                    branch=branch,
                    gl_head=fd_head,
                    deposit_amount=amount,
                    interest_rate=interest_rate,
                    start_date=start_date,
                    maturity_date=maturity_date,
                    tenure_days=tenure_days,
                    maturity_amount=maturity_amount or amount,
                    status=status,
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_fd[fd_no] = obj
        except Exception as e:
            errors.append(f'Row {i} (FD {fd_no}): {e}')

    if to_create:
        FixedDeposit.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        FixedDeposit.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def _build_account_master_balances(workbook, head_type):
    """Build {acct_no: (balance, status_flag)} from Account_master for a head_type."""
    if 'Account_master' not in workbook.sheetnames:
        return {}
    ws = workbook['Account_master']
    balances = {}
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        rt = _safe_str(vals[13]) if len(vals) > 13 else ''
        if rt != head_type:
            continue
        acct_no = vals[1]
        if acct_no is None:
            continue
        acct_str = str(int(acct_no)) if isinstance(acct_no, (int, float)) else _safe_str(acct_no)
        balance = _safe_decimal(vals[6])
        status_flag = _safe_int(vals[5])
        balances[acct_str] = (balance, status_flag)
    return balances


def import_loans(ws, branch, user, *, account_balances=None, share_account_members=None):
    created = updated = skipped = 0
    errors = []

    product_map = ensure_loan_products()
    default_product = product_map.get(('regular', 'none')) or next(iter(product_map.values()), None)
    if not default_product:
        return {
            'created': 0,
            'updated': 0,
            'skipped': 0,
            'errors': ['No LoanProduct exists. Create at least one loan product first.'],
        }

    loan_head = ChartOfAccounts.objects.filter(related_table_name='loan').first()
    members_by_no = {m.member_no: m for m in Member.objects.all()}
    existing_by_loan = {la.loan_no: la for la in LoanAccount.objects.all()}
    ab = account_balances or {}
    sa_members = share_account_members or {}
    to_create = []
    to_update = []
    guarantor_pairs = []
    update_fields = [
        'member',
        'branch',
        'loan_product',
        'gl_head',
        'applied_date',
        'applied_amount',
        'approved_date',
        'approved_amount',
        'disbursed_date',
        'disbursed_amount',
        'interest_rate',
        'penal_interest_rate',
        'tenure_months',
        'emi_amount',
        'loan_expiry_date',
        'outstanding_principal',
        'outstanding_interest',
        'bal_penal',
        'bal_others',
        'overdue_amount',
        'sanction_date',
        'sanction_amount',
        'status',
        'created_by',
    ]

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        cust_id = vals[0]
        loan_no_raw = vals[1]
        if cust_id is None or loan_no_raw is None:
            continue

        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue
        loan_no = str(int(loan_no_raw)) if isinstance(loan_no_raw, (int, float)) else _safe_str(loan_no_raw)

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                errors.append(f'Row {i}: Member {member_no} not found')
                continue

            applied_amount = _safe_decimal(vals[3])
            interest_rate = min(_safe_decimal(vals[4]), Decimal('999.99'))
            penal_rate = min(_safe_decimal(vals[5]), Decimal('999.99'))
            start_date = _safe_date(vals[6], date(2018, 3, 31))
            tenure_months = _safe_int(vals[7], 12)
            emi = _safe_decimal(vals[8])
            maturity_date = _safe_date(vals[9])
            disbursed_date = _safe_date(vals[11])

            g1_raw = _safe_str(vals[13]) if len(vals) > 13 else ''
            g2_raw = _safe_str(vals[14]) if len(vals) > 14 else ''
            mortgage_raw = _safe_str(vals[16]) if len(vals) > 16 else ''
            sanction_date = _safe_date(vals[18]) if len(vals) > 18 else None

            cat, mt = MORTGAGE_TYPE_MAP.get(mortgage_raw, ('regular', 'none'))
            loan_product = product_map.get((cat, mt), default_product)

            if loan_no in ab:
                acct_bal, acct_status = ab[loan_no]
                outstanding = abs(acct_bal)
                is_active = acct_status == 0
            else:
                outstanding = _safe_decimal(vals[19]) if len(vals) > 19 else Decimal('0')
                is_active = outstanding > 0

            outstanding_interest = _safe_decimal(vals[20]) if len(vals) > 20 else Decimal('0')
            bal_penal = _safe_decimal(vals[21]) if len(vals) > 21 else Decimal('0')
            bal_others = _safe_decimal(vals[22]) if len(vals) > 22 else Decimal('0')
            overdue_amount = _safe_decimal(vals[23]) if len(vals) > 23 else Decimal('0')

            status = 'disbursed' if is_active and outstanding > 0 else 'closed'
            applied_date = disbursed_date or start_date

            existing = existing_by_loan.get(loan_no)
            if existing:
                existing.member = member
                existing.branch = branch
                existing.loan_product = loan_product
                existing.gl_head = loan_head
                existing.applied_date = applied_date
                existing.applied_amount = applied_amount
                existing.approved_date = applied_date
                existing.approved_amount = applied_amount
                existing.disbursed_date = disbursed_date or applied_date
                existing.disbursed_amount = applied_amount
                existing.interest_rate = interest_rate
                existing.penal_interest_rate = penal_rate
                existing.tenure_months = tenure_months or 12
                existing.emi_amount = emi
                existing.loan_expiry_date = maturity_date
                existing.outstanding_principal = outstanding
                existing.outstanding_interest = outstanding_interest
                existing.bal_penal = bal_penal
                existing.bal_others = bal_others
                existing.overdue_amount = overdue_amount
                existing.sanction_date = sanction_date or applied_date
                existing.sanction_amount = applied_amount
                existing.status = status
                existing.created_by = user
                to_update.append(existing)
            else:
                obj = LoanAccount(
                    loan_no=loan_no,
                    member=member,
                    branch=branch,
                    loan_product=loan_product,
                    gl_head=loan_head,
                    applied_date=applied_date,
                    applied_amount=applied_amount,
                    approved_date=applied_date,
                    approved_amount=applied_amount,
                    disbursed_date=disbursed_date or applied_date,
                    disbursed_amount=applied_amount,
                    interest_rate=interest_rate,
                    penal_interest_rate=penal_rate,
                    tenure_months=tenure_months or 12,
                    emi_amount=emi,
                    loan_expiry_date=maturity_date,
                    outstanding_principal=outstanding,
                    outstanding_interest=outstanding_interest,
                    bal_penal=bal_penal,
                    bal_others=bal_others,
                    overdue_amount=overdue_amount,
                    sanction_date=sanction_date or applied_date,
                    sanction_amount=applied_amount,
                    status=status,
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_loan[loan_no] = obj

            if g1_raw:
                guarantor_pairs.append((loan_no, g1_raw, None))
            if g2_raw:
                guarantor_pairs.append((loan_no, g2_raw, None))
        except Exception as e:
            errors.append(f'Row {i} (loan {loan_no}): {e}')

    if to_create:
        LoanAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        LoanAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

    if guarantor_pairs:
        all_loans = {la.loan_no: la for la in LoanAccount.objects.all()}
        guarantor_objs = []
        for loan_no, g_acct, _ in guarantor_pairs:
            loan = all_loans.get(loan_no)
            if not loan:
                continue
            g_member_no = sa_members.get(g_acct)
            if not g_member_no:
                continue
            g_member = members_by_no.get(g_member_no)
            if not g_member:
                continue
            if LoanGuarantor.objects.filter(loan=loan, guarantor_member=g_member).exists():
                continue
            guarantor_objs.append(
                LoanGuarantor(
                    loan=loan,
                    guarantor_member=g_member,
                    guarantee_amount=loan.applied_amount,
                    guarantor_share_account=g_acct,
                )
            )
        if guarantor_objs:
            LoanGuarantor.objects.bulk_create(guarantor_objs, batch_size=500)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_agents(ws, branch, user):
    """Import agents from Account_master rows where head_type is AGENT."""
    created = updated = skipped = 0
    errors = []

    members_by_no = {m.member_no: m for m in Member.objects.all()}
    savings_by_member = {}
    for sa in SavingsAccount.objects.all():
        mid = sa.member_id
        if mid not in savings_by_member or sa.status == 'active':
            savings_by_member[mid] = sa
    existing_by_member = {a.member_id: a for a in Agent.objects.all()}

    to_create = []
    to_update = []
    update_fields = [
        'agent_code',
        'branch',
        'savings_account',
        'joining_date',
        'phone',
        'status',
        'created_by',
    ]

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        rt = _safe_str(vals[13]) if len(vals) > 13 else ''
        if rt != 'AGENT':
            continue

        cust_id = vals[0]
        acct_no = vals[1]
        if cust_id is None or acct_no is None:
            continue

        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue
        agent_acct_no = str(int(acct_no)) if isinstance(acct_no, (int, float)) else _safe_str(acct_no)

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                errors.append(f'Row {i}: Member {member_no} not found')
                continue

            savings_acct = savings_by_member.get(member.pk)
            if not savings_acct:
                skipped += 1
                errors.append(f'Row {i}: No savings account for member {member_no}')
                continue

            status_flag = _safe_int(vals[5])
            status = 'active' if status_flag == 0 else 'inactive'
            opening_date = _safe_date(vals[4], date(2018, 3, 31))
            agent_code = f'AG{agent_acct_no[-3:].zfill(3)}'

            existing = existing_by_member.get(member.pk)
            if existing:
                existing.agent_code = agent_code
                existing.branch = branch
                existing.savings_account = savings_acct
                existing.joining_date = opening_date
                existing.phone = member.phone or '0000000000'
                existing.status = status
                existing.created_by = user
                to_update.append(existing)
            else:
                obj = Agent(
                    member=member,
                    agent_code=agent_code,
                    branch=branch,
                    savings_account=savings_acct,
                    joining_date=opening_date,
                    phone=member.phone or '0000000000',
                    status=status,
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_member[member.pk] = obj
        except Exception as e:
            errors.append(f'Row {i} (agent {agent_acct_no}): {e}')

    if to_create:
        Agent.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        Agent.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_pigmmy_accounts(ws, branch, user, *, agent_acct_map=None, account_balances=None):
    """Import pigmmy/daily-deposit client accounts from agent_client_master.

    Row layout has two types:
    - Agent rows (col[3] populated): col[1]=agent_acct, col[3]=pigmmy_acct_no
    - Client rows (col[3] is None): col[1]=client_account_no (700xxx),
      col[2]=agent_acct_no (100xxx), col[5..8]=period/installment/rate
    """
    created = updated = skipped = 0
    errors = []

    agent_map = agent_acct_map or {}
    ab = account_balances or {}
    members_by_no = {m.member_no: m for m in Member.objects.all()}
    agents_by_member_no = {}
    for agent in Agent.objects.select_related('member').all():
        agents_by_member_no[agent.member.member_no] = agent
    fallback_agent = Agent.objects.first()
    existing_by_acct = {pa.account_no: pa for pa in PigmmyAccount.objects.all()}

    to_create = []
    to_update = []
    update_fields = [
        'member',
        'branch',
        'agent',
        'client_type',
        'deposit_type',
        'installment_amount',
        'deposit_period_months',
        'interest_rate',
        'opening_date',
        'maturity_date',
        'current_balance',
        'status',
        'created_by',
    ]

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        cust_id = vals[0]
        if cust_id is None:
            continue

        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue

        col3 = vals[3] if len(vals) > 3 else None
        if col3 is not None:
            continue

        acct_raw = vals[1]
        if acct_raw is None:
            continue
        account_no = str(int(acct_raw)) if isinstance(acct_raw, (int, float)) else _safe_str(acct_raw)
        if not account_no:
            continue

        if not account_no.startswith('7'):
            continue

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                continue

            agent_acct_no = vals[2]
            agent_acct_str = str(int(agent_acct_no)) if agent_acct_no is not None else ''
            agent_member_no = agent_map.get(agent_acct_str, '')
            agent = agents_by_member_no.get(agent_member_no) or fallback_agent
            if not agent:
                skipped += 1
                errors.append(f'Row {i}: No agent found')
                continue

            period_months = _safe_int(vals[5], 12) if len(vals) > 5 else 12
            period_unit = _safe_str(vals[6]) if len(vals) > 6 else ''
            installment = _safe_decimal(vals[7]) if len(vals) > 7 else Decimal('100')
            interest_rate = min(_safe_decimal(vals[8]), Decimal('999.99')) if len(vals) > 8 else Decimal('0')
            status_raw = _safe_str(vals[9]) if len(vals) > 9 else 'A'
            client_type = _safe_str(vals[10]) if len(vals) > 10 else 'D'
            open_date = _safe_date(vals[11], date(2018, 3, 31)) if len(vals) > 11 else date(2018, 3, 31)

            if account_no in ab:
                acct_bal, acct_status = ab[account_no]
                status = 'active' if acct_status == 0 else 'closed'
                current_balance = acct_bal
            else:
                status = 'active' if status_raw == 'A' else 'closed'
                current_balance = Decimal('0')

            if client_type not in ('D', 'M', 'L'):
                client_type = 'D'
            deposit_type = {'D': 'daily', 'M': 'monthly', 'L': 'daily'}.get(client_type, 'daily')

            if 'year' in period_unit.lower():
                period_months = period_months * 12

            maturity_date = open_date + timedelta(days=period_months * 30)

            existing = existing_by_acct.get(account_no)
            if existing:
                existing.member = member
                existing.branch = branch
                existing.agent = agent
                existing.client_type = client_type
                existing.deposit_type = deposit_type
                existing.installment_amount = installment
                existing.deposit_period_months = period_months
                existing.interest_rate = interest_rate
                existing.opening_date = open_date
                existing.maturity_date = maturity_date
                existing.current_balance = current_balance
                existing.status = status
                existing.created_by = user
                to_update.append(existing)
            else:
                obj = PigmmyAccount(
                    account_no=account_no,
                    member=member,
                    branch=branch,
                    agent=agent,
                    client_type=client_type,
                    deposit_type=deposit_type,
                    installment_amount=installment,
                    deposit_period_months=period_months,
                    interest_rate=interest_rate,
                    opening_date=open_date,
                    maturity_date=maturity_date,
                    current_balance=current_balance,
                    status=status,
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_acct[account_no] = obj
        except Exception as e:
            errors.append(f'Row {i} (pigmmy {account_no}): {e}')

    if to_create:
        PigmmyAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        PigmmyAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


# ─────────────────────────────────────────────────────────────
# ACCOUNT MASTER (Shares) → ShareHolding
# ─────────────────────────────────────────────────────────────


def import_shares(ws, branch, user):
    """Import share holdings from Account_master rows where head_type is Shares."""
    from apps.shares.models import ShareConfig, ShareHolding

    created = updated = skipped = 0
    errors = []

    config = ShareConfig.objects.filter(is_active=True).first()
    face_value = config.face_value_per_share if config else Decimal('100')
    members_by_no = {m.member_no: m for m in Member.objects.all()}
    existing_holdings = {sh.member_id: sh for sh in ShareHolding.objects.all()}

    to_create = []
    to_bulk_update = []

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        rt = _safe_str(vals[13]) if len(vals) > 13 else ''
        if rt != 'Shares':
            continue

        cust_id = vals[0]
        if cust_id is None:
            continue

        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                continue

            balance = _safe_decimal(vals[6])

            status_flag = _safe_int(vals[5])
            status = 'active' if status_flag == 0 else 'surrendered'
            purchase_date = _safe_date(vals[4], date(2018, 3, 31))
            share_count = max(int(balance / face_value), 1) if face_value > 0 and balance > 0 else 1

            existing = existing_holdings.get(member.pk)
            if existing:
                existing.share_count = share_count
                existing.total_amount = balance
                existing.status = status
                to_bulk_update.append(existing)
            else:
                to_create.append(
                    ShareHolding(
                        member=member,
                        branch=branch,
                        share_count=share_count,
                        face_value_per_share=face_value,
                        total_amount=balance,
                        purchase_date=purchase_date,
                        status=status,
                        created_by=user,
                    )
                )
        except Exception as e:
            errors.append(f'Row {i} (shares member {member_no}): {e}')

    if to_create:
        ShareHolding.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_bulk_update:
        ShareHolding.objects.bulk_update(to_bulk_update, ['share_count', 'total_amount', 'status'], batch_size=500)
        updated = len(to_bulk_update)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


# ─────────────────────────────────────────────────────────────
# ACCOUNT MASTER (Client 3400xxx) → RecurringDeposit
# ─────────────────────────────────────────────────────────────


def _build_rd_details_from_agent_client(workbook):
    """Build {rd_acct_no: (period_months, installment, rate)} from agent_client_master 3400xxx rows."""
    result = {}
    sheet_name = 'agent_client_master'
    if sheet_name not in workbook.sheetnames:
        return result
    ws = workbook[sheet_name]
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        if vals[0] is None:
            continue
        col3 = vals[3] if len(vals) > 3 else None
        if col3 is not None:
            continue
        acct_raw = vals[1]
        if acct_raw is None:
            continue
        acct_no = str(int(acct_raw)) if isinstance(acct_raw, (int, float)) else str(acct_raw).strip()
        if not acct_no.startswith('34'):
            continue
        period = _safe_int(vals[5], 12) if len(vals) > 5 else 12
        period_unit = _safe_str(vals[6]) if len(vals) > 6 else ''
        installment = _safe_decimal(vals[7]) if len(vals) > 7 else Decimal('500')
        rate = _safe_decimal(vals[8]) if len(vals) > 8 else Decimal('0')
        if 'year' in period_unit.lower():
            period = period * 12
        result[acct_no] = (period, installment, rate)
    return result


def import_recurring_deposits(ws, branch, user, *, rd_details=None):
    """Import recurring deposits from Account_master rows where head_type is Client (3400xxx)."""
    created = updated = skipped = 0
    errors = []

    rd_detail_map = rd_details or {}
    rd_head = ChartOfAccounts.objects.filter(related_table_name='recurring').first()
    members_by_no = {m.member_no: m for m in Member.objects.all()}
    existing_by_rd = {rd.rd_no: rd for rd in RecurringDeposit.objects.all()}
    to_create = []
    to_update = []
    update_fields = [
        'member',
        'branch',
        'gl_head',
        'monthly_installment',
        'interest_rate',
        'start_date',
        'maturity_date',
        'tenure_months',
        'maturity_amount',
        'status',
        'created_by',
    ]

    interest_slab = InterestMaster.objects.filter(account_head__related_table_name='recurring', is_active=True).first()
    default_rate = interest_slab.interest_rate if interest_slab else Decimal('7')
    default_installment = Decimal('500')
    default_tenure = 12

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        rt = _safe_str(vals[13]) if len(vals) > 13 else ''
        if rt != 'Client':
            continue

        cust_id = vals[0]
        acct_no = vals[1]
        if cust_id is None or acct_no is None:
            continue

        try:
            member_no = str(int(cust_id))
        except (ValueError, TypeError):
            continue
        rd_no = str(int(acct_no)) if isinstance(acct_no, (int, float)) else _safe_str(acct_no)

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                errors.append(f'Row {i}: Member {member_no} not found')
                continue

            opening_date = _safe_date(vals[4], date(2018, 3, 31))
            status_flag = _safe_int(vals[5])
            status = 'active' if status_flag == 0 else 'closed'

            detail = rd_detail_map.get(rd_no)
            if detail:
                tenure_months, installment, rate = detail
                if rate <= 0:
                    rate = default_rate
            else:
                tenure_months = default_tenure
                installment = default_installment
                rate = default_rate

            maturity_date = opening_date + timedelta(days=tenure_months * 30)
            maturity_amount = installment * tenure_months

            existing = existing_by_rd.get(rd_no)
            if existing:
                existing.member = member
                existing.branch = branch
                existing.gl_head = rd_head
                existing.monthly_installment = installment
                existing.interest_rate = rate
                existing.start_date = opening_date
                existing.maturity_date = maturity_date
                existing.tenure_months = tenure_months
                existing.maturity_amount = maturity_amount
                existing.status = status
                existing.created_by = user
                to_update.append(existing)
            else:
                obj = RecurringDeposit(
                    rd_no=rd_no,
                    member=member,
                    branch=branch,
                    gl_head=rd_head,
                    monthly_installment=installment,
                    interest_rate=rate,
                    start_date=opening_date,
                    maturity_date=maturity_date,
                    tenure_months=tenure_months,
                    maturity_amount=maturity_amount,
                    status=status,
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_rd[rd_no] = obj
        except Exception as e:
            errors.append(f'Row {i} (RD {rd_no}): {e}')

    if to_create:
        RecurringDeposit.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        RecurringDeposit.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_ledger_master(ws, branch, user):
    """Import ledger entries from Ledger_master → JournalEntry + JournalLine."""
    from collections import defaultdict

    from apps.accounting.models import JournalEntry, JournalLine

    created_entries = 0
    created_lines = 0
    skipped = 0
    errors = []

    heads_by_code = {h.code: h for h in ChartOfAccounts.objects.all()}

    vouchers = defaultdict(list)
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        if vals[0] is None:
            continue
        vch_ref = vals[2]
        if vch_ref is None:
            continue
        ref_str = str(int(vch_ref)) if isinstance(vch_ref, (int, float)) else _safe_str(vch_ref)
        if not ref_str:
            continue
        vouchers[ref_str].append((i, vals))

    existing_vchs = set(
        JournalEntry.objects.filter(reference_type='legacy_ledger').values_list('voucher_no', flat=True)
    )

    batch_entries = []
    batch_lines_map = {}

    for vch_no, rows in vouchers.items():
        if vch_no in existing_vchs:
            skipped += len(rows)
            continue

        first_vals = rows[0][1]
        entry_date = _safe_date(first_vals[3], date(2018, 3, 31))
        mode_raw = _safe_str(first_vals[6]).lower()
        if 'transfer' in mode_raw:
            payment_mode = 'transfer'
        elif 'cheque' in mode_raw:
            payment_mode = 'cheque'
        else:
            payment_mode = 'cash'

        narration = _safe_str(first_vals[14])
        cheque_date = _safe_date(first_vals[9])

        has_dr = any(_safe_str(r[1][5]) == 'DR' for r in rows)
        has_cr = any(_safe_str(r[1][5]) == 'CR' for r in rows)
        if has_dr and has_cr:
            voucher_type = 'journal'
        elif has_dr:
            voucher_type = 'payment'
        else:
            voucher_type = 'receipt'

        entry = JournalEntry(
            entry_date=entry_date,
            voucher_no=vch_no,
            voucher_type=voucher_type,
            branch=branch,
            narration=narration[:300] if narration else '',
            payment_mode=payment_mode,
            cheque_date=cheque_date,
            is_posted=True,
            is_reversed=False,
            created_by=user,
            reference_type='legacy_ledger',
        )
        batch_entries.append(entry)

        lines = []
        for _row_num, vals in rows:
            gl_code = _safe_str(vals[10])
            gl_head = heads_by_code.get(gl_code)
            if not gl_head:
                skipped += 1
                continue
            dr_cr = _safe_str(vals[5])
            amount = _safe_decimal(vals[12])
            if dr_cr == 'DR':
                debit_amount = amount
                credit_amount = Decimal('0')
            else:
                debit_amount = Decimal('0')
                credit_amount = amount
            acct_no = ''
            party = vals[4]
            if party is not None:
                acct_no = str(int(party)) if isinstance(party, (int, float)) else _safe_str(party)

            lines.append(
                JournalLine(
                    gl_account=gl_head,
                    debit_amount=debit_amount,
                    credit_amount=credit_amount,
                    narration=narration[:300] if narration else '',
                    account_number=acct_no[:20],
                )
            )
        batch_lines_map[vch_no] = lines

        if len(batch_entries) >= 500:
            JournalEntry.objects.bulk_create(batch_entries, batch_size=500)
            all_lines = []
            for e in batch_entries:
                for line in batch_lines_map.get(e.voucher_no, []):
                    line.journal_entry = e
                    all_lines.append(line)
            JournalLine.objects.bulk_create(all_lines, batch_size=1000)
            created_entries += len(batch_entries)
            created_lines += len(all_lines)
            batch_entries = []
            batch_lines_map = {}

    if batch_entries:
        JournalEntry.objects.bulk_create(batch_entries, batch_size=500)
        all_lines = []
        for e in batch_entries:
            for line in batch_lines_map.get(e.voucher_no, []):
                line.journal_entry = e
                all_lines.append(line)
        JournalLine.objects.bulk_create(all_lines, batch_size=1000)
        created_entries += len(batch_entries)
        created_lines += len(all_lines)

    return {
        'created': created_entries,
        'updated': 0,
        'skipped': skipped,
        'errors': errors,
        'detail': f'{created_entries} vouchers, {created_lines} lines',
    }


def import_cashbook_master(ws, branch, user):
    """Import cashbook entries from Cashbook_master → JournalEntry + JournalLine."""
    from apps.accounting.models import JournalEntry, JournalLine

    created = skipped = 0
    errors = []

    heads_by_code = {h.code: h for h in ChartOfAccounts.objects.all()}
    cash_head = None
    for h in heads_by_code.values():
        if h.related_table_name == 'general' and 'cash' in h.name.lower() and 'hand' in h.name.lower():
            cash_head = h
            break
    if not cash_head:
        cash_head = heads_by_code.get('B000') or heads_by_code.get('1001-HO')

    existing_vchs = set(
        JournalEntry.objects.filter(reference_type='legacy_cashbook').values_list('voucher_no', flat=True)
    )

    batch_entries = []
    batch_lines_map = {}

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        gl_code = _safe_str(vals[0])
        if not gl_code:
            continue

        entry_date = _safe_date(vals[2], date(2018, 3, 31))
        dr_cr = _safe_str(vals[3])
        mode_raw = _safe_str(vals[4]).lower()
        amount = _safe_decimal(vals[5])
        narration = _safe_str(vals[6])
        seq = _safe_int(vals[10]) if len(vals) > 10 else i

        vch_no = f'CB-{entry_date.strftime("%Y%m%d")}-{seq:04d}'
        if vch_no in existing_vchs:
            skipped += 1
            continue

        gl_head = heads_by_code.get(gl_code)
        if not gl_head:
            skipped += 1
            errors.append(f'Row {i}: GL head {gl_code} not found')
            continue

        if 'transfer' in mode_raw:
            payment_mode = 'transfer'
        elif 'cheque' in mode_raw:
            payment_mode = 'cheque'
        else:
            payment_mode = 'cash'

        cheque_no = ''
        cheque_date = None
        if narration and 'ChqNo:' in narration:
            import re as _re

            m = _re.search(r'ChqNo:\s*(\S+)', narration)
            if m:
                cheque_no = m.group(1)
            m = _re.search(r'ChqDt:\s*(\d{2}-\d{2}-\d{4})', narration)
            if m:
                try:
                    from datetime import datetime as _dt

                    cheque_date = _dt.strptime(m.group(1), '%d-%m-%Y').date()
                except ValueError:
                    pass

        if dr_cr == 'CR':
            voucher_type = 'receipt'
        else:
            voucher_type = 'payment'

        entry = JournalEntry(
            entry_date=entry_date,
            voucher_no=vch_no,
            voucher_type=voucher_type,
            branch=branch,
            narration=narration[:300] if narration else '',
            payment_mode=payment_mode,
            cheque_no=cheque_no[:30],
            cheque_date=cheque_date,
            is_posted=True,
            is_reversed=False,
            created_by=user,
            reference_type='legacy_cashbook',
        )
        batch_entries.append(entry)

        lines = []
        if dr_cr == 'CR':
            lines.append(
                JournalLine(
                    gl_account=gl_head,
                    debit_amount=Decimal('0'),
                    credit_amount=amount,
                    narration=narration[:300] if narration else '',
                )
            )
            if cash_head:
                lines.append(
                    JournalLine(
                        gl_account=cash_head,
                        debit_amount=amount,
                        credit_amount=Decimal('0'),
                    )
                )
        else:
            lines.append(
                JournalLine(
                    gl_account=gl_head,
                    debit_amount=amount,
                    credit_amount=Decimal('0'),
                    narration=narration[:300] if narration else '',
                )
            )
            if cash_head:
                lines.append(
                    JournalLine(
                        gl_account=cash_head,
                        debit_amount=Decimal('0'),
                        credit_amount=amount,
                    )
                )
        batch_lines_map[vch_no] = lines

        if len(batch_entries) >= 500:
            JournalEntry.objects.bulk_create(batch_entries, batch_size=500)
            all_lines = []
            for e in batch_entries:
                for line in batch_lines_map.get(e.voucher_no, []):
                    line.journal_entry = e
                    all_lines.append(line)
            JournalLine.objects.bulk_create(all_lines, batch_size=1000)
            created += len(batch_entries)
            batch_entries = []
            batch_lines_map = {}

    if batch_entries:
        JournalEntry.objects.bulk_create(batch_entries, batch_size=500)
        all_lines = []
        for e in batch_entries:
            for line in batch_lines_map.get(e.voucher_no, []):
                line.journal_entry = e
                all_lines.append(line)
        JournalLine.objects.bulk_create(all_lines, batch_size=1000)
        created += len(batch_entries)

    return {'created': created, 'updated': 0, 'skipped': skipped, 'errors': errors}


def import_dayend_master(ws, branch, user):
    """Import day-end records from Dayend_master → DayEndLog."""
    from apps.dayend.models import DayEndLog, FinancialYear, WorkingDay

    created = skipped = 0
    errors = []
    all_dates = []

    existing_dates = set(DayEndLog.objects.filter(branch=branch).values_list('processing_date', flat=True))
    to_create = []

    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        processing_date = _safe_date(vals[0])
        if not processing_date:
            continue

        all_dates.append(processing_date)

        if processing_date in existing_dates:
            skipped += 1
            continue

        day_closed = _safe_str(vals[1]).upper() == 'Y' if len(vals) > 1 else True
        status = 'completed' if day_closed else 'failed'

        to_create.append(
            DayEndLog(
                branch=branch,
                processing_date=processing_date,
                status=status,
                run_by=user,
            )
        )
        existing_dates.add(processing_date)

    if to_create:
        DayEndLog.objects.bulk_create(to_create, batch_size=500, ignore_conflicts=True)
        created = len(to_create)

    if all_dates:
        max_date = max(all_dates)
        fy_start_year = max_date.year if max_date.month >= 4 else max_date.year - 1
        fy_start = date(fy_start_year, 4, 1)
        fy_end = date(fy_start_year + 1, 3, 31)
        fy_code = f'{fy_start_year}-{(fy_start_year + 1) % 100:02d}'

        fy, _ = FinancialYear.objects.update_or_create(
            fy_code=fy_code,
            defaults={'start_date': fy_start, 'end_date': fy_end, 'is_current': True},
        )
        FinancialYear.objects.exclude(pk=fy.pk).update(is_current=False)

        WorkingDay.objects.update_or_create(
            branch=branch,
            defaults={'current_date': max_date, 'last_working_date': max_date},
        )

    return {'created': created, 'updated': 0, 'skipped': skipped, 'errors': errors}


def _import_empty_sheet(ws, branch, user=None):
    """Stub importer for sheets with no usable data (SQL metadata only)."""
    data_rows = 0
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i == 1:
            continue
        vals = list(row)
        if any(v is not None and _safe_str(v) for v in vals):
            data_rows += 1
    return {
        'created': 0,
        'updated': 0,
        'skipped': data_rows,
        'errors': [] if data_rows == 0 else [f'{data_rows} rows skipped (metadata only)'],
    }


SHEET_IMPORTERS = {
    'head_master': ('Head_master', 'Chart of Accounts', import_head_master, False),
    'customer_master': ('Customer_master', 'Members', import_customer_master, True),
    'account_master': ('Account_master', 'Savings Accounts (SB)', import_savings_accounts, True),
    'agents': ('Account_master', 'Agents (AGENT)', import_agents, True),
    'shares': ('Account_master', 'Share Holdings (Shares)', import_shares, True),
    'recurring_deposits': ('Account_master', 'Recurring Deposits (RD)', import_recurring_deposits, True),
    'deposit_master': ('Deposit_master', 'Fixed Deposits', import_deposits, True),
    'loan_master': ('Loan_master', 'Loans', import_loans, True),
    'agent_client': ('agent_client_master', 'Pigmmy Accounts (CLIENT)', import_pigmmy_accounts, True),
    'ledger_master': ('Ledger_master', 'Ledger Entries', import_ledger_master, True),
    'cashbook_master': ('Cashbook_master', 'Cashbook Entries', import_cashbook_master, True),
    'dayend_master': ('Dayend_master', 'Day-End Records', import_dayend_master, True),
    'cashbook_transaction': ('cashbook_transaction', 'Cashbook Transactions', _import_empty_sheet, True),
    'transaction_master': ('Transaction_master', 'Transaction Types', _import_empty_sheet, True),
    'pigmmy_transaction': ('pigmmy transaction', 'Pigmmy Transactions', _import_empty_sheet, True),
}

IMPORT_ORDER = [
    'head_master',
    'customer_master',
    'account_master',
    'agents',
    'shares',
    'recurring_deposits',
    'deposit_master',
    'loan_master',
    'agent_client',
    'ledger_master',
    'cashbook_master',
    'dayend_master',
    'cashbook_transaction',
    'transaction_master',
    'pigmmy_transaction',
]


def run_import(workbook, selected_sheets, branch, user, progress_cb=None):
    """Import selected sheets. Each sheet runs in its own transaction so a
    failure in one sheet doesn't roll back others.

    Args:
        progress_cb: optional ``fn(current_index, total, sheet_label)`` called
            before each sheet starts processing.
    """
    results = {}
    acct_balances = {}
    share_account_members = {}
    agent_acct_map = {}
    rd_details = {}
    if 'loan_master' in selected_sheets:
        acct_balances['Loan'] = _build_account_master_balances(workbook, 'Loan')
        share_account_members = _build_share_account_map(workbook)
    if 'deposit_master' in selected_sheets:
        acct_balances['FD'] = _build_account_master_balances(workbook, 'FD')
    if 'agent_client' in selected_sheets:
        acct_balances['CLIENT'] = _build_account_master_balances(workbook, 'CLIENT')
        agent_acct_map = _build_agent_acct_map(workbook)
    if 'recurring_deposits' in selected_sheets:
        rd_details = _build_rd_details_from_agent_client(workbook)

    ordered = [k for k in IMPORT_ORDER if k in selected_sheets]
    total = len(ordered)

    for idx, key in enumerate(ordered):
        sheet_name, label, importer, needs_user = SHEET_IMPORTERS[key]

        if progress_cb:
            progress_cb(idx, total, label)

        actual_sheet = sheet_name
        if sheet_name not in workbook.sheetnames:
            fallback = next((s for s in workbook.sheetnames if s.lower() == sheet_name.lower()), None)
            if not fallback and key == 'head_master':
                fallback = next((s for s in workbook.sheetnames if s.startswith('Sheet')), None)
            if fallback:
                actual_sheet = fallback
            else:
                available = ', '.join(workbook.sheetnames)
                results[key] = {
                    'label': label,
                    'created': 0,
                    'updated': 0,
                    'skipped': 0,
                    'errors': [f"Sheet '{sheet_name}' not found. Available: {available}"],
                }
                continue

        ws = workbook[actual_sheet]
        try:
            with transaction.atomic():
                if key == 'loan_master':
                    result = importer(
                        ws,
                        branch,
                        user,
                        account_balances=acct_balances.get('Loan'),
                        share_account_members=share_account_members,
                    )
                elif key == 'deposit_master':
                    result = importer(ws, branch, user, account_balances=acct_balances.get('FD'))
                elif key == 'agent_client':
                    result = importer(
                        ws,
                        branch,
                        user,
                        agent_acct_map=agent_acct_map,
                        account_balances=acct_balances.get('CLIENT'),
                    )
                elif key == 'recurring_deposits':
                    result = importer(ws, branch, user, rd_details=rd_details)
                elif needs_user:
                    result = importer(ws, branch, user)
                else:
                    result = importer(ws, branch)
        except Exception as exc:
            result = {'created': 0, 'updated': 0, 'skipped': 0, 'errors': [str(exc)]}
        result['label'] = label
        results[key] = result
    return results


# ---------------------------------------------------------------------------
# Legacy Subsidiary Ledger Import (Balance Sheet .xls format)
# ---------------------------------------------------------------------------

# Maps legacy GL codes (from "SHARE CAPITAL<>003") to system GL related_table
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
    """Read data rows from a 3-column subsidiary ledger sheet (xlrd worksheet).
    Returns list of (row_index, account_no_str, name_str, balance_decimal).
    """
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
    agent = Agent.objects.first()
    if agent:
        return agent
    member, _ = _get_or_create_member(
        member_cache,
        'DEFAULT AGENT',
        '',
        branch,
        user,
        next_no_ref,
    )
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


def _import_legacy_pigmmy(rows, branch, user, gl_head, deposit_type, member_cache, next_no_ref):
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


def _find_gl_head(legacy_code, account_type):
    """Find matching GL head in system by related_table_name, falling back to code search."""
    head = ChartOfAccounts.objects.filter(related_table_name=account_type, allow_transactions=True).first()
    if head:
        return head
    return ChartOfAccounts.objects.filter(related_table_name=account_type).first()


def get_xlsx_sheets_info(file_path):
    """Return list of importable sheets from a master data .xlsx file with row counts."""
    import openpyxl

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    sheets = []
    for key in IMPORT_ORDER:
        sheet_name, label, _func, _needs_user = SHEET_IMPORTERS[key]
        actual_sheet = None
        if sheet_name in wb.sheetnames:
            actual_sheet = sheet_name
        else:
            fallback = next((s for s in wb.sheetnames if s.lower() == sheet_name.lower()), None)
            if not fallback and key == 'head_master':
                fallback = next((s for s in wb.sheetnames if s.startswith('Sheet')), None)
            actual_sheet = fallback

        if actual_sheet:
            ws = wb[actual_sheet]
            data_rows = sum(1 for _ in ws.iter_rows(min_row=2)) if ws.max_row else 0
            if data_rows > 0:
                sheets.append(
                    {
                        'key': key,
                        'sheet': actual_sheet,
                        'label': label,
                        'data_rows': data_rows,
                    }
                )
    wb.close()
    return sheets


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
    """Import data from legacy subsidiary ledger .xls format."""
    import xlrd

    ensure_loan_products()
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


def _set_savings_interest_rates():
    """Set interest_rate on savings accounts from InterestMaster config.
    Returns count of accounts updated and any warnings.
    """
    sb_head = ChartOfAccounts.objects.filter(related_table_name='saving').first()
    if not sb_head:
        return 0, ['No savings GL head found']

    slab = InterestMaster.objects.filter(account_head=sb_head, is_active=True).first()
    if not slab:
        return 0, ['Configure Interest Master for savings to enable interest accrual']

    count = SavingsAccount.objects.filter(
        interest_rate=Decimal('0'),
        status='active',
    ).update(interest_rate=slab.interest_rate)
    return count, []


def run_combined_import(xlsx_path, xls_path, branch, user, progress_cb=None):
    """Two-phase import: xlsx master data first, then xls balance sheet overlay."""
    import openpyxl

    ensure_loan_products()

    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    all_sheets = list(IMPORT_ORDER)

    def phase1_cb(idx, total, label):
        if progress_cb:
            progress_cb(idx, total + 1, f'Phase 1: {label}')

    xlsx_results = run_import(wb, all_sheets, branch, user, progress_cb=phase1_cb)
    wb.close()

    interest_count, interest_warnings = _set_savings_interest_rates()
    xlsx_results['_savings_interest'] = {
        'label': 'Savings Interest Rates',
        'created': 0,
        'updated': interest_count,
        'skipped': 0,
        'errors': interest_warnings,
    }

    xls_sheets_info = get_legacy_sheets_info(xls_path)
    xls_sheet_keys = [s['key'] for s in xls_sheets_info]
    xls_total = len(xls_sheet_keys)

    def phase2_cb(idx, total, label):
        if progress_cb:
            progress_cb(idx, xls_total, f'Phase 2: {label}')

    xls_results = run_legacy_import(xls_path, xls_sheet_keys, branch, user, progress_cb=phase2_cb)

    combined = {}
    for k, v in xlsx_results.items():
        combined[f'xlsx_{k}'] = v
    for k, v in xls_results.items():
        combined[f'xls_{k}'] = v
    return combined
