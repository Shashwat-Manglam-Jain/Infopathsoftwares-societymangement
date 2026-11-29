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

            _, was_created = ChartOfAccounts.objects.update_or_create(
                code=code,
                defaults={
                    'name': name[:200] or code,
                    'head_name_regional': name_regional[:200],
                    'account_group': account_group,
                    'related_table_name': related_table,
                    'allow_transactions': allow_txn,
                    'opening_balance': opening_balance,
                    'is_active': is_active,
                    'sub_group': sub_group[:10],
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            errors.append(f'Row {row_num}: {e}')

    # Set parent references
    for _, vals in rows:
        code = _safe_str(vals[0])
        parent_code = _safe_str(vals[3]) if len(vals) > 3 else ''
        if parent_code and parent_code != code:
            try:
                parent = ChartOfAccounts.objects.filter(code=parent_code).first()
                if parent:
                    ChartOfAccounts.objects.filter(code=code).update(parent=parent)
            except Exception:
                pass

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_customer_master(ws, branch, user):
    created = updated = skipped = 0
    errors = []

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

            _obj, was_created = Member.objects.update_or_create(
                member_no=member_no,
                defaults={
                    'branch': branch,
                    'name': name[:200],
                    'prefix': prefix,
                    'address': full_address,
                    'phone': phone[:15],
                    'pincode': str(pincode)[:10],
                    'city': city[:100],
                    'occupation': occupation[:100],
                    'join_date': join_date,
                    'is_director': is_director,
                    'is_employee': is_employee,
                    'is_nominal_member': is_nominal,
                    'status': 'active',
                    'created_by': user,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            errors.append(f'Row {i} (member {member_no}): {e}')

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_savings_accounts(ws, branch, user):
    created = updated = skipped = 0
    errors = []

    sb_head = ChartOfAccounts.objects.filter(related_table_name='saving').first()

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
            member = Member.objects.filter(member_no=member_no).first()
            if not member:
                skipped += 1
                errors.append(f'Row {i}: Member {member_no} not found')
                continue

            opening_date = _safe_date(vals[4], date(2018, 3, 31))
            status_flag = _safe_int(vals[5])
            balance = _safe_decimal(vals[6])
            ownership_raw = _safe_str(vals[11]) if len(vals) > 11 else 'Personal'
            ownership = OWNERSHIP_MAP.get(ownership_raw, 'personal')

            _, was_created = SavingsAccount.objects.update_or_create(
                account_no=account_no,
                defaults={
                    'member': member,
                    'branch': branch,
                    'account_type': 'savings',
                    'ownership_type': ownership,
                    'gl_head': sb_head,
                    'opening_date': opening_date,
                    'current_balance': balance,
                    'status': 'active' if status_flag == 0 else 'closed',
                    'created_by': user,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            errors.append(f'Row {i} (account {account_no}): {e}')

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_deposits(ws, branch, user, *, account_balances=None):
    created = updated = skipped = 0
    errors = []

    fd_head = ChartOfAccounts.objects.filter(related_table_name='fixed').first()
    ab = account_balances or {}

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
            member = Member.objects.filter(member_no=member_no).first()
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

            _, was_created = FixedDeposit.objects.update_or_create(
                fd_no=fd_no,
                defaults={
                    'member': member,
                    'branch': branch,
                    'gl_head': fd_head,
                    'deposit_amount': amount,
                    'interest_rate': interest_rate,
                    'start_date': start_date,
                    'maturity_date': maturity_date,
                    'tenure_days': tenure_days,
                    'maturity_amount': maturity_amount or amount,
                    'status': status,
                    'created_by': user,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            errors.append(f'Row {i} (FD {fd_no}): {e}')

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
    ab = account_balances or {}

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
            member = Member.objects.filter(member_no=member_no).first()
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

            # Account_master has actual outstanding (negative = owed)
            if loan_no in ab:
                acct_bal, acct_status = ab[loan_no]
                outstanding = abs(acct_bal)
                is_active = acct_status == 0
            else:
                outstanding = _safe_decimal(vals[19]) if len(vals) > 19 else Decimal('0')
                is_active = outstanding > 0

            status = 'disbursed' if is_active and outstanding > 0 else 'closed'

            applied_date = disbursed_date or start_date

            _, was_created = LoanAccount.objects.update_or_create(
                loan_no=loan_no,
                defaults={
                    'member': member,
                    'branch': branch,
                    'loan_product': loan_product,
                    'gl_head': loan_head,
                    'applied_date': applied_date,
                    'applied_amount': applied_amount,
                    'approved_date': applied_date,
                    'approved_amount': applied_amount,
                    'disbursed_date': disbursed_date or applied_date,
                    'disbursed_amount': applied_amount,
                    'interest_rate': interest_rate,
                    'penal_interest_rate': penal_rate,
                    'tenure_months': tenure_months or 12,
                    'emi_amount': emi,
                    'loan_expiry_date': maturity_date,
                    'outstanding_principal': outstanding,
                    'status': status,
                    'created_by': user,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            errors.append(f'Row {i} (loan {loan_no}): {e}')

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def import_agents(ws, branch, user):
    """Import agents from Account_master rows where head_type is AGENT."""
    created = updated = skipped = 0
    errors = []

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
            member = Member.objects.filter(member_no=member_no).first()
            if not member:
                skipped += 1
                errors.append(f'Row {i}: Member {member_no} not found')
                continue

            savings_acct = SavingsAccount.objects.filter(member=member, status='active').first()
            if not savings_acct:
                savings_acct = SavingsAccount.objects.filter(member=member).first()
            if not savings_acct:
                skipped += 1
                errors.append(f'Row {i}: No savings account for member {member_no}')
                continue

            status_flag = _safe_int(vals[5])
            status = 'active' if status_flag == 0 else 'inactive'
            opening_date = _safe_date(vals[4], date(2018, 3, 31))

            agent_code = f'AG{agent_acct_no[-3:].zfill(3)}'

            _, was_created = Agent.objects.update_or_create(
                member=member,
                defaults={
                    'agent_code': agent_code,
                    'branch': branch,
                    'savings_account': savings_acct,
                    'joining_date': opening_date,
                    'phone': member.phone or '0000000000',
                    'status': status,
                    'created_by': user,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            errors.append(f'Row {i} (agent {agent_acct_no}): {e}')

    return {'created': created, 'updated': updated, 'skipped': skipped, 'errors': errors}


def _find_agent_by_acct(agent_acct_no):
    """Look up Agent by their AGENT-type account number (100xxx)."""
    if not agent_acct_no:
        return None
    try:
        acct_str = str(int(agent_acct_no))
    except (ValueError, TypeError):
        return None
    for agent in Agent.objects.select_related('member').all():
        if agent.member.member_no == acct_str:
            return agent
    return None


def import_pigmmy_accounts(ws, branch, user):
    """Import pigmmy/daily-deposit client accounts from agent_client_master.

    Row layout has two types:
    - Agent rows (col[3] populated): col[1]=agent_acct, col[3]=pigmmy_acct_no
    - Client rows (col[3] is None): col[1]=client_account_no (700xxx),
      col[2]=agent_acct_no (100xxx), col[5..8]=period/installment/rate
    """
    created = updated = skipped = 0
    errors = []

    agent_cache = {}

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
            # Agent-level row — skip (agents imported separately)
            continue

        # Client row: col[1]=account_no, col[2]=agent_acct_no
        acct_raw = vals[1]
        if acct_raw is None:
            continue
        account_no = str(int(acct_raw)) if isinstance(acct_raw, (int, float)) else _safe_str(acct_raw)
        if not account_no:
            continue

        try:
            member = Member.objects.filter(member_no=member_no).first()
            if not member:
                skipped += 1
                continue

            agent_acct_no = vals[2]
            agent_key = str(agent_acct_no) if agent_acct_no else ''
            if agent_key not in agent_cache:
                agent_cache[agent_key] = _find_agent_by_acct(agent_acct_no)
            agent = agent_cache[agent_key]
            if not agent:
                agent = Agent.objects.first()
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

            _, was_created = PigmmyAccount.objects.update_or_create(
                account_no=account_no,
                defaults={
                    'member': member,
                    'branch': branch,
                    'agent': agent,
                    'client_type': client_type,
                    'deposit_type': deposit_type,
                    'installment_amount': installment,
                    'deposit_period_months': period_months,
                    'interest_rate': interest_rate,
                    'opening_date': open_date,
                    'maturity_date': maturity_date,
                    'status': status,
                    'created_by': user,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as e:
            errors.append(f'Row {i} (pigmmy {account_no}): {e}')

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
            member = Member.objects.filter(member_no=member_no).first()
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

            existing = ShareHolding.objects.filter(member=member, status='active').first()
            if existing:
                existing.share_count = share_count
                existing.total_amount = balance
                existing.status = status
                existing.save()
                updated += 1
            else:
                ShareHolding.objects.create(
                    member=member,
                    branch=branch,
                    share_count=share_count,
                    face_value_per_share=face_value,
                    total_amount=balance,
                    purchase_date=purchase_date,
                    status=status,
                    created_by=user,
                )
                created += 1
        except Exception as e:
            errors.append(f'Row {i} (shares member {member_no}): {e}')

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


def run_import(workbook, selected_sheets, branch, user):
    results = {}
    acct_balances = {}
    if 'loan_master' in selected_sheets:
        acct_balances['Loan'] = _build_account_master_balances(workbook, 'Loan')
    if 'deposit_master' in selected_sheets:
        acct_balances['FD'] = _build_account_master_balances(workbook, 'FD')

    for key in IMPORT_ORDER:
        if key not in selected_sheets:
            continue
        sheet_name, label, importer, needs_user = SHEET_IMPORTERS[key]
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
        with transaction.atomic():
            if key == 'loan_master':
                result = importer(ws, branch, user, account_balances=acct_balances.get('Loan'))
            elif key == 'deposit_master':
                result = importer(ws, branch, user, account_balances=acct_balances.get('FD'))
            elif needs_user:
                result = importer(ws, branch, user)
            else:
                result = importer(ws, branch)
        result['label'] = label
        results[key] = result
    return results
