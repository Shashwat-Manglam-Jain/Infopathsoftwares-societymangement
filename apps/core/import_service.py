from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction

from apps.accounting.models import ChartOfAccounts
from apps.agents.models import Agent, PigmmyAccount
from apps.deposits.models import FixedDeposit
from apps.loans.models import LoanAccount, LoanProduct
from apps.members.models import Member
from apps.savings.models import SavingsAccount

SQL_MARKERS = ('USE [', 'GO', 'SET ', 'INSERT ', 'SELECT ')


def _safe_str(val, default=''):
    if val is None:
        return default
    s = str(val).strip()
    if any(s.startswith(m) for m in SQL_MARKERS):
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
        'related_table_name',
        'allow_transactions',
        'opening_balance',
        'is_active',
        'sub_group',
    ]

    for row_num, vals in rows:
        try:
            code = _safe_str(vals[0])
            name = _safe_str(vals[1])
            name_regional = _safe_str(vals[2])
            rt_raw = _safe_str(vals[5]) if len(vals) > 5 else ''
            related_table, allow_txn = RELATED_TABLE_MAP.get(rt_raw, ('general', True))
            opening_balance = _safe_decimal(vals[9]) if len(vals) > 9 else Decimal('0')
            is_active = _safe_str(vals[13]) == 'Y' if len(vals) > 13 else True
            sub_group = _safe_str(vals[12]) if len(vals) > 12 else ''

            prefix = code[0] if code else 'S'
            account_group = ACCOUNT_GROUP_MAP.get(prefix, 'asset')

            existing = existing_by_code.get(code)
            if existing:
                existing.name = name[:200] or code
                existing.head_name_regional = name_regional[:200]
                existing.account_group = account_group
                existing.related_table_name = related_table
                existing.allow_transactions = allow_txn
                existing.opening_balance = opening_balance
                existing.is_active = is_active
                existing.sub_group = sub_group[:10]
                objects_to_update.append(existing)
            else:
                obj = ChartOfAccounts(
                    code=code,
                    name=name[:200] or code,
                    head_name_regional=name_regional[:200],
                    account_group=account_group,
                    related_table_name=related_table,
                    allow_transactions=allow_txn,
                    opening_balance=opening_balance,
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


def import_loans(ws, branch, user, *, account_balances=None):
    created = updated = skipped = 0
    errors = []

    loan_product = LoanProduct.objects.filter(loan_category='regular').first()
    if not loan_product:
        loan_product = LoanProduct.objects.first()
    if not loan_product:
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
    to_create = []
    to_update = []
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

            if loan_no in ab:
                acct_bal, acct_status = ab[loan_no]
                outstanding = abs(acct_bal)
                is_active = acct_status == 0
            else:
                outstanding = _safe_decimal(vals[19]) if len(vals) > 19 else Decimal('0')
                is_active = outstanding > 0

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
                    status=status,
                    created_by=user,
                )
                to_create.append(obj)
                existing_by_loan[loan_no] = obj
        except Exception as e:
            errors.append(f'Row {i} (loan {loan_no}): {e}')

    if to_create:
        LoanAccount.objects.bulk_create(to_create, batch_size=500)
        created = len(to_create)
    if to_update:
        LoanAccount.objects.bulk_update(to_update, update_fields, batch_size=500)
        updated = len(to_update)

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


def import_pigmmy_accounts(ws, branch, user):
    """Import pigmmy/daily-deposit client accounts from agent_client_master.

    Row layout has two types:
    - Agent rows (col[3] populated): col[1]=agent_acct, col[3]=pigmmy_acct_no
    - Client rows (col[3] is None): col[1]=client_account_no (700xxx),
      col[2]=agent_acct_no (100xxx), col[5..8]=period/installment/rate
    """
    created = updated = skipped = 0
    errors = []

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

        try:
            member = members_by_no.get(member_no)
            if not member:
                skipped += 1
                continue

            agent_acct_no = vals[2]
            agent_key = str(int(agent_acct_no)) if agent_acct_no is not None else ''
            agent = agents_by_member_no.get(agent_key) or fallback_agent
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

            status = 'active' if status_raw == 'A' else 'closed'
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
    existing_holdings = {sh.member_id: sh for sh in ShareHolding.objects.filter(status='active')}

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
            if balance <= 0:
                skipped += 1
                continue

            status_flag = _safe_int(vals[5])
            status = 'active' if status_flag == 0 else 'surrendered'
            purchase_date = _safe_date(vals[4], date(2018, 3, 31))
            share_count = int(balance / face_value) if face_value > 0 else 0
            if share_count <= 0:
                share_count = 1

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


SHEET_IMPORTERS = {
    'head_master': ('Head_master', 'Chart of Accounts', import_head_master, False),
    'customer_master': ('Customer_master', 'Members', import_customer_master, True),
    'account_master': ('Account_master', 'Savings Accounts', import_savings_accounts, True),
    'agents': ('Account_master', 'Agents', import_agents, True),
    'shares': ('Account_master', 'Share Holdings', import_shares, True),
    'deposit_master': ('Deposit_master', 'Fixed Deposits', import_deposits, True),
    'loan_master': ('Loan_master', 'Loans', import_loans, True),
    'agent_client': ('agent_client_master', 'Pigmmy Accounts', import_pigmmy_accounts, True),
}

IMPORT_ORDER = [
    'head_master',
    'customer_master',
    'account_master',
    'agents',
    'shares',
    'deposit_master',
    'loan_master',
    'agent_client',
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
    if 'loan_master' in selected_sheets:
        acct_balances['Loan'] = _build_account_master_balances(workbook, 'Loan')
    if 'deposit_master' in selected_sheets:
        acct_balances['FD'] = _build_account_master_balances(workbook, 'FD')

    ordered = [k for k in IMPORT_ORDER if k in selected_sheets]
    total = len(ordered)

    for idx, key in enumerate(ordered):
        sheet_name, label, importer, needs_user = SHEET_IMPORTERS[key]

        if progress_cb:
            progress_cb(idx, total, label)

        if sheet_name not in workbook.sheetnames:
            results[key] = {
                'label': label,
                'created': 0,
                'updated': 0,
                'skipped': 0,
                'errors': [f"Sheet '{sheet_name}' not found in workbook"],
            }
            continue

        ws = workbook[sheet_name]
        try:
            with transaction.atomic():
                if key == 'loan_master':
                    result = importer(ws, branch, user, account_balances=acct_balances.get('Loan'))
                elif key == 'deposit_master':
                    result = importer(ws, branch, user, account_balances=acct_balances.get('FD'))
                elif needs_user:
                    result = importer(ws, branch, user)
                else:
                    result = importer(ws, branch)
        except Exception as exc:
            result = {'created': 0, 'updated': 0, 'skipped': 0, 'errors': [str(exc)]}
        result['label'] = label
        results[key] = result
    return results
