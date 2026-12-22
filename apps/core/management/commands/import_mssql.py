"""Import legacy Microsoft SQL Server data into Django PostgreSQL.

Usage:
    python manage.py import_mssql --schema <tenant_schema> [--host localhost] [--port 1433]
        [--mssql-user sa] [--mssql-pass 'password'] [--mssql-db SocietyDB]

Requires: pymssql, a running SQL Server instance with the restored .bak database,
          and an existing tenant schema in PostgreSQL.
"""

import logging
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import pymssql
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django_tenants.utils import schema_context

logger = logging.getLogger(__name__)
User = get_user_model()

ACCOUNT_STATUS_MAP = {0: 'active', 1: 'closed'}


def _d(val):
    if val is None:
        return Decimal('0')
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return Decimal('0')


def _dt(val):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date() if val.year > 1900 else None
    if isinstance(val, date):
        return val if val.year > 1900 else None
    return None


def _s(val, default=''):
    if val is None:
        return default
    return str(val).strip()


def _bool(val, true_char='Y'):
    if val is None:
        return False
    return str(val).strip().upper() == true_char


class Command(BaseCommand):
    help = 'Import data from a Microsoft SQL Server backup into a tenant schema.'

    def add_arguments(self, parser):
        parser.add_argument('--schema', required=True, help='Target tenant schema name')
        parser.add_argument('--host', default='localhost', help='MSSQL host')
        parser.add_argument('--port', type=int, default=1433, help='MSSQL port')
        parser.add_argument('--mssql-user', default='sa', help='MSSQL username')
        parser.add_argument('--mssql-pass', default='Str0ng!Pass123', help='MSSQL password')
        parser.add_argument('--mssql-db', default='SocietyDB', help='MSSQL database name')
        parser.add_argument('--tables', nargs='*', help='Import only these tables (default: all)')
        parser.add_argument('--dry-run', action='store_true', help='Preview without importing')

    def handle(self, *args, **options):
        schema = options['schema']
        self.dry_run = options['dry_run']
        self.stdout.write(f'Connecting to MSSQL {options["host"]}:{options["port"]}/{options["mssql_db"]}...')

        self.mssql = pymssql.connect(
            server=options['host'],
            port=options['port'],
            user=options['mssql_user'],
            password=options['mssql_pass'],
            database=options['mssql_db'],
        )
        self.stdout.write(self.style.SUCCESS('Connected to MSSQL.'))

        with schema_context(schema):
            self._ensure_admin_user()
            self.admin_user = User.objects.filter(is_superuser=True).first()
            self._import_all(options.get('tables'))

        self.mssql.close()
        self.stdout.write(self.style.SUCCESS('Import complete.'))

    def _query(self, sql):
        cursor = self.mssql.cursor(as_dict=True)
        cursor.execute(sql)
        return cursor.fetchall()

    def _ensure_admin_user(self):
        if not User.objects.filter(is_superuser=True).exists():
            user = User.objects.create_superuser(username='admin', password='admin123')
            user.role = 'admin'
            user.save(update_fields=['role'])
            self.stdout.write('Created admin superuser.')

    IMPORT_STEPS = [
        ('branches', 'Branches', '_import_branches'),
        ('head_master', 'GL Heads', '_import_head_master'),
        ('interest_master', 'Interest Rates', '_import_interest_master'),
        ('members', 'Members', '_import_members'),
        ('shares', 'Share Holdings', '_import_shares'),
        ('savings', 'Savings Accounts', '_import_savings_accounts'),
        ('deposits', 'Fixed & Recurring Deposits', '_import_deposits'),
        ('loans', 'Loan Accounts', '_import_loans'),
        ('agents', 'Agents & Pigmy', '_import_agents'),
        ('transactions', 'Transactions', '_import_transactions'),
        ('cashbook', 'Cashbook / Journal', '_import_cashbook'),
        ('users', 'Users', '_import_users'),
        ('balance_sheet', 'Balance Sheet', '_import_balance_sheet'),
    ]

    def _import_all(self, tables=None, progress_cb=None):
        active_steps = [(key, label, method) for key, label, method in self.IMPORT_STEPS if not tables or key in tables]
        total = len(active_steps)

        for i, (key, label, method_name) in enumerate(active_steps):
            if progress_cb:
                progress_cb(i, total, label)
            self.stdout.write(f'\n--- Importing {key} ---')
            try:
                getattr(self, method_name)()
            except Exception as e:
                self.stderr.write(self.style.ERROR(f'Error importing {key}: {e}'))
                logger.exception(f'Import error for {key}')

        if progress_cb:
            progress_cb(total, total, 'Complete')

    # ------------------------------------------------------------------ branches
    def _import_branches(self):
        from apps.branches.models import Branch

        rows = self._query('SELECT * FROM BRANCH_MASTER')
        if not rows:
            if not Branch.objects.exists():
                Branch.objects.create(
                    branch_code='HO',
                    branch_name='Head Office',
                    is_head_office=True,
                    city='Nagpur',
                )
                self.stdout.write('  Created default Head Office branch.')
            return

        for r in rows:
            Branch.objects.update_or_create(
                branch_code=_s(r.get('BR_CODE', 'HO')),
                defaults={
                    'branch_name': _s(r.get('BR_NAME', 'Head Office')),
                    'city': _s(r.get('CITY', '')),
                    'is_head_office': True,
                },
            )
        self.stdout.write(f'  Imported {len(rows)} branches.')

    # ------------------------------------------------------------------ head_master
    def _import_head_master(self):
        from apps.accounting.models import ChartOfAccounts

        rows = self._query(
            'SELECT CODE, head_Name, HEAD_NAME1, Parent_Code, Account_Code, '
            'Related_Table_Name, INTEREST_AFFECTED, OVERDUE_AFFECTED, INTEREST_GIVEN, '
            'OpBalance, CrBalance, DrBalance, Sub_Group, Default_Code, Ac_Group, '
            'p_Order, INTEREST_CODE FROM HEAD_MASTER ORDER BY CODE'
        )

        related_map = {
            'SB': 'saving',
            'Shares': 'shares',
            'FD': 'fixed',
            'RD': 'recurring',
            'Loan': 'loan',
            'AGENT': 'agent',
            'CLIENT': 'client',
            'Group': '',
            '': '',
            'Interest Payable': 'interest_payable',
            'Interest Receivable': 'interest_receivable',
            'Interest Paid': 'interest_paid',
            'Interest Received': 'interest_received',
            'Interest P': 'interest_paid',
            'Interest R': 'interest_received',
            'Bank': 'bank',
            'Others': 'others',
        }
        group_map = {
            'L': 'liability',
            'S': 'asset',
            'I': 'income',
            'E': 'expense',
            'A': 'asset',
            'B': 'asset',
        }

        head_map = {}
        for r in rows:
            code = _s(r['CODE'])
            related_raw = _s(r['Related_Table_Name'])
            related = related_map.get(related_raw, related_raw.lower())

            try:
                display_order = int(_s(r.get('p_Order', '0')) or '0')
            except (ValueError, TypeError):
                display_order = 0

            head, _ = ChartOfAccounts.objects.update_or_create(
                code=code,
                defaults={
                    'name': _s(r['head_Name']),
                    'head_name_regional': _s(r.get('HEAD_NAME1', '')),
                    'account_code': _s(r.get('Account_Code', '')),
                    'related_table_name': related,
                    'interest_affected': _bool(r.get('INTEREST_AFFECTED'), 'Y'),
                    'overdue_affected': _bool(r.get('OVERDUE_AFFECTED'), 'Y'),
                    'interest_given': _bool(r.get('INTEREST_GIVEN'), 'Y'),
                    'opening_balance': _d(r.get('OpBalance')),
                    'credit_balance': _d(r.get('CrBalance')),
                    'debit_balance': _d(r.get('DrBalance')),
                    'sub_group': _s(r.get('Sub_Group', '')),
                    'default_code': _bool(r.get('Default_Code'), 'Y'),
                    'account_group': group_map.get(code[0], '') if code else '',
                    'report_position': 'profit_loss' if code and code[0] in ('I', 'E') else 'balance_sheet',
                    'display_order': display_order,
                    'is_active': True,
                    'allow_transactions': True,
                },
            )
            head_map[code] = head

        # Set parent relationships (skip root nodes and avoid cycles)
        root_codes = {'S001', 'L001', 'I001', 'E001'}
        for r in rows:
            code = _s(r['CODE'])
            if code in root_codes:
                continue
            parent_code = _s(r.get('Parent_Code', ''))
            if parent_code and parent_code != code and parent_code in head_map:
                parent = head_map[parent_code]
                ancestor = parent
                is_cycle = False
                for _ in range(20):
                    if ancestor is None or ancestor.parent_id is None:
                        break
                    if ancestor.parent_id == head_map[code].pk:
                        is_cycle = True
                        break
                    ancestor = head_map.get(next((c for c, h in head_map.items() if h.pk == ancestor.parent_id), None))
                if not is_cycle:
                    head = head_map[code]
                    head.parent = parent
                    head.save(update_fields=['parent'])

        # Set interest_code FK
        for r in rows:
            code = _s(r['CODE'])
            int_code = _s(r.get('INTEREST_CODE', ''))
            if int_code and int_code in head_map:
                head = head_map[code]
                head.interest_code = head_map[int_code]
                head.save(update_fields=['interest_code'])

        # Disable transactions on group/parent nodes (those that have children)
        parent_ids = set(
            ChartOfAccounts.objects.filter(parent__isnull=False).values_list('parent_id', flat=True).distinct()
        )
        if parent_ids:
            ChartOfAccounts.objects.filter(pk__in=parent_ids).update(allow_transactions=False)

        # Deactivate display-only nodes and reparent their children
        for code in ('A001',):
            if code in head_map:
                node = head_map[code]
                target = head_map.get({'A': 'S001', 'B': 'S001'}.get(code[0], 'S001'))
                if target:
                    ChartOfAccounts.objects.filter(parent=node).exclude(code__in=root_codes).update(parent=target)
                node.is_active = False
                node.parent = None
                node.save(update_fields=['is_active', 'parent'])

        self.stdout.write(f'  Imported {len(rows)} GL heads.')

    # ------------------------------------------------------------------ interest_master
    def _import_interest_master(self):
        from apps.accounting.models import ChartOfAccounts, InterestMaster

        rows = self._query('SELECT * FROM INTEREST_MASTER')

        for r in rows:
            ac_code = _s(r.get('ACCOUNT_CODE', ''))
            head = ChartOfAccounts.objects.filter(account_code=ac_code).first()
            if not head:
                continue

            InterestMaster.objects.update_or_create(
                account_head=head,
                defaults={
                    'interest_rate': _d(r.get('INTEREST_RATE')),
                    'penal_rate': _d(r.get('PENAL_RATE')),
                    'min_period': 0,
                    'max_period': 9999,
                    'period_unit': 'days',
                    'is_active': True,
                },
            )

        # Also import from SCHEME_MASTER for FD/RD rate slabs
        schemes = self._query(
            "SELECT * FROM SCHEME_MASTER WHERE RELATED_TABLE_NAME IN ('FD', 'RD') ORDER BY SCHEME_CODE, STARTING_RANGE"
        )
        for s in schemes:
            ac_code = _s(s.get('SCHEME_CODE', ''))
            related = _s(s.get('RELATED_TABLE_NAME', '')).lower()
            if related == 'fd':
                related = 'fixed'
            elif related == 'rd':
                related = 'recurring'

            head = ChartOfAccounts.objects.filter(related_table_name=related, is_active=True).first()
            if not head:
                continue

            unit = _s(s.get('DEPOSIT_UNIT', 'Months')).lower()
            period_unit = 'months' if 'month' in unit else 'days'

            InterestMaster.objects.update_or_create(
                account_head=head,
                min_period=int(_d(s.get('STARTING_RANGE', 0))),
                max_period=int(_d(s.get('ENDING_RANGE', 9999))),
                defaults={
                    'period_unit': period_unit,
                    'interest_rate': _d(s.get('INTEREST_RATE')),
                    'penal_rate': Decimal('0'),
                    'is_active': True,
                },
            )

        self.stdout.write(f'  Imported {len(rows)} interest rates + {len(schemes)} scheme slabs.')

    # ------------------------------------------------------------------ members
    def _import_members(self):
        from apps.branches.models import Branch
        from apps.members.models import Member

        branch = Branch.objects.first()
        rows = self._query('SELECT * FROM CUSTOMER_MASTER ORDER BY CUST_ID')

        created = 0
        for r in rows:
            cust_id = str(int(r['CUST_ID']))
            name = _s(r.get('NAME', ''))
            if not name:
                continue

            dob = _dt(r.get('BIRTH_DATE'))
            join = _dt(r.get('JOIN_DATE')) or _dt(r.get('OPENING_DATE')) or dob or date(2000, 1, 1)
            phone = _s(r.get('MOBILE_NO', '')) or _s(r.get('MOBILE', '')) or _s(r.get('PHONE', ''))
            acct_status = r.get('ACCOUNT_STATUS')
            status = 'active' if acct_status in (0, None, '') else 'closed'
            _, is_new = Member.objects.update_or_create(
                member_no=cust_id,
                defaults={
                    'name': name.upper(),
                    'prefix': _s(r.get('PREFIX', '')).rstrip('.'),
                    'father_name': _s(r.get('FATHER_NAME', '')),
                    'mother_name': _s(r.get('MOTHER_NAME', '')),
                    'gender': {'m': 'male', 'f': 'female', 'male': 'male', 'female': 'female'}.get(
                        _s(r.get('GENDER', '') or r.get('SEX', '')).lower().strip(), ''
                    ),
                    'address': ' '.join(filter(None, [_s(r.get('ADDRESS1', '')), _s(r.get('ADDRESS2', ''))])),
                    'city': _s(r.get('CITY', '')),
                    'state': _s(r.get('STATE', '')),
                    'pincode': str(int(r['PINCODE'])) if r.get('PINCODE') else '',
                    'phone': phone,
                    'email': _s(r.get('EMAIL', '')),
                    'occupation': _s(r.get('OCCUPATION', '')),
                    'pan_no': _s(r.get('PAN_NO', '')),
                    'aadhar_no': _s(r.get('AADHAR_NO', '') or r.get('AADHAR', '')),
                    'dob': dob,
                    'is_director': _bool(r.get('DIRECTOR_FLAG'), 'Y'),
                    'is_employee': _bool(r.get('EMPLOYEE_FLAG'), 'Y'),
                    'is_minor': _bool(r.get('MINOR'), 'Y'),
                    'guardian_name': _s(r.get('GUARDIAN_NAME', '')),
                    'name_regional': _s(r.get('NameMar', '')),
                    'info': _s(r.get('INFO', '')),
                    'status': status,
                    'branch': branch,
                    'join_date': join,
                },
            )
            if is_new:
                created += 1

        self.stdout.write(f'  Imported {created} new members (total {len(rows)}).')

    # ------------------------------------------------------------------ shares
    def _import_shares(self):
        from apps.branches.models import Branch
        from apps.members.models import Member
        from apps.shares.models import ShareHolding

        rows = self._query(
            'SELECT am.CUST_ID, am.ACCOUNT_NUMBER, am.BALANCE, am.ACCOUNT_STATUS, '
            'am.OPENING_DATE, am.LEDGER_NUMBER, am.FOLIO_NUMBER '
            "FROM ACCOUNT_MASTER am WHERE am.RELATED_TABLE_NAME = 'Shares' ORDER BY am.ACCOUNT_NUMBER"
        )

        member_cache = {m.member_no: m for m in Member.objects.all()}
        branch_obj = Branch.objects.first()

        created = 0
        face_value = Decimal('10')

        for r in rows:
            cust_id = str(int(r['CUST_ID']))
            member = member_cache.get(cust_id)
            if not member:
                continue

            balance = _d(r.get('BALANCE'))
            share_count = int(balance / face_value) if balance > 0 else 0
            status = 'active' if r.get('ACCOUNT_STATUS') == 0 else 'closed'

            _, is_new = ShareHolding.objects.update_or_create(
                member=member,
                defaults={
                    'share_count': share_count,
                    'face_value_per_share': face_value,
                    'total_amount': balance,
                    'purchase_date': _dt(r.get('OPENING_DATE')) or date(2000, 1, 1),
                    'certificate_no': _s(r.get('ACCOUNT_NUMBER', '')),
                    'status': status,
                    'branch': branch_obj,
                    'created_by': self.admin_user,
                },
            )
            if is_new:
                created += 1

        self.stdout.write(f'  Imported {created} share holdings (total {len(rows)}).')

    # ------------------------------------------------------------------ savings accounts
    def _import_savings_accounts(self):
        from apps.accounting.models import ChartOfAccounts
        from apps.branches.models import Branch
        from apps.members.models import Member
        from apps.savings.models import SavingsAccount

        rows = self._query("SELECT * FROM ACCOUNT_MASTER WHERE RELATED_TABLE_NAME = 'SB' ORDER BY ACCOUNT_NUMBER")

        member_cache = {m.member_no: m for m in Member.objects.all()}
        branch = Branch.objects.first()

        type_map = {'Personal': 'savings', 'savings': 'savings', 'Current': 'current', 'Security': 'security'}
        sb_head_cache = {}
        for h in ChartOfAccounts.objects.filter(is_active=True, allow_transactions=True):
            if h.account_code:
                sb_head_cache[h.account_code] = h
        default_sb_head = ChartOfAccounts.objects.filter(
            related_table_name='saving',
            is_active=True,
        ).first()

        created = 0
        for r in rows:
            cust_id = str(int(r['CUST_ID']))
            member = member_cache.get(cust_id)
            if not member:
                continue

            acct_no = _s(r['ACCOUNT_NUMBER'])
            acct_code = _s(r.get('ACCOUNT_CODE', ''))
            acct_type_raw = _s(r.get('ACCOUNT_TYPE', 'Personal'))
            acct_type = type_map.get(acct_type_raw, 'savings')
            status = 'active' if r.get('ACCOUNT_STATUS') in (0, None, '') else 'closed'

            gl_head = sb_head_cache.get(acct_code, default_sb_head)

            _, is_new = SavingsAccount.objects.update_or_create(
                account_no=acct_no,
                defaults={
                    'member': member,
                    'branch': branch,
                    'gl_head': gl_head,
                    'account_type': acct_type,
                    'ledger_number': int(r.get('LEDGER_NUMBER', 0) or 0),
                    'folio_number': _s(r.get('FOLIO_NUMBER', '')),
                    'opening_date': _dt(r.get('OPENING_DATE')) or date(2000, 1, 1),
                    'status': status,
                    'current_balance': _d(r.get('BALANCE')),
                    'ownership_type': 'personal',
                    'created_by': self.admin_user,
                },
            )
            if is_new:
                created += 1

        self.stdout.write(f'  Imported {created} savings accounts (total {len(rows)}).')

    # ------------------------------------------------------------------ deposits (FD/RD)
    def _import_deposits(self):
        from apps.accounting.models import ChartOfAccounts
        from apps.branches.models import Branch
        from apps.deposits.models import FixedDeposit, RecurringDeposit
        from apps.members.models import Member

        rows = self._query('SELECT * FROM DEPOSIT_MASTER ORDER BY ACCOUNT_NUMBER')
        member_cache = {m.member_no: m for m in Member.objects.all()}
        branch = Branch.objects.first()
        fd_head_cache = {
            h.account_code: h
            for h in ChartOfAccounts.objects.filter(
                related_table_name='fixed',
                is_active=True,
            )
            if h.account_code
        }
        default_fd_head = ChartOfAccounts.objects.filter(related_table_name='fixed', is_active=True).first()
        rd_head = ChartOfAccounts.objects.filter(related_table_name='recurring', is_active=True).first()

        fd_count = rd_count = 0
        for r in rows:
            cust_id = str(int(r['CUST_ID']))
            member = member_cache.get(cust_id)
            if not member:
                continue

            acct_no = _s(r['ACCOUNT_NUMBER'])
            acct_code = _s(r.get('ACCOUNT_CODE', ''))
            related = _s(r.get('RELATED_TABLE_NAME', '')).upper()
            deposit_amount = _d(r.get('DEPOSIT_AMOUNT'))
            interest_rate = min(_d(r.get('INTEREST_RATE')), Decimal('999'))
            deposit_date = _dt(r.get('DEPOSIT_DATE')) or date(2000, 1, 1)
            maturity_date = _dt(r.get('MATURITY_DATE')) or date(2030, 1, 1)
            maturity_amount = _d(r.get('MATURITY_AMOUNT'))
            periods = int(r.get('DEPOSIT_PERIODS') or 0)
            unit = _s(r.get('DEPOSIT_UNITS', 'Months')).lower()
            cert_no = _s(r.get('CERTIFICATE_NUMBER', ''))
            loan_against = _bool(r.get('LOAN_AGAINST'), 'Y')

            if 'month' in unit:
                tenure_days = periods * 30
            else:
                tenure_days = periods

            acct_status = r.get('ACCOUNT_STATUS')
            status = 'active' if acct_status in (0, None, '') else 'closed'

            if related == 'FD':
                fd_head = fd_head_cache.get(acct_code, default_fd_head)
                FixedDeposit.objects.update_or_create(
                    fd_no=acct_no,
                    defaults={
                        'member': member,
                        'branch': branch,
                        'gl_head': fd_head,
                        'deposit_amount': deposit_amount,
                        'interest_rate': interest_rate,
                        'start_date': deposit_date,
                        'maturity_date': maturity_date,
                        'tenure_days': tenure_days,
                        'maturity_amount': maturity_amount if maturity_amount > 0 else deposit_amount,
                        'certificate_no': cert_no or f'FDC-{acct_no}',
                        'loan_against': loan_against,
                        'status': status,
                        'compounding_type': 'quarterly',
                        'created_by': self.admin_user,
                    },
                )
                fd_count += 1
            else:
                RecurringDeposit.objects.update_or_create(
                    rd_no=acct_no,
                    defaults={
                        'member': member,
                        'branch': branch,
                        'gl_head': rd_head,
                        'monthly_installment': deposit_amount,
                        'interest_rate': interest_rate,
                        'start_date': deposit_date,
                        'maturity_date': maturity_date,
                        'tenure_months': periods if 'month' in unit else periods // 30,
                        'status': status,
                        'created_by': self.admin_user,
                    },
                )
                rd_count += 1

        self.stdout.write(f'  Imported {fd_count} FDs, {rd_count} RDs.')

    # ------------------------------------------------------------------ loans
    def _import_loans(self):
        from apps.accounting.models import ChartOfAccounts
        from apps.branches.models import Branch
        from apps.loans.models import LoanAccount, LoanGuarantor
        from apps.members.models import Member

        rows = self._query('SELECT * FROM LOAN_MASTER ORDER BY ACCOUNT_NUMBER')
        member_cache = {m.member_no: m for m in Member.objects.all()}
        branch = Branch.objects.first()

        head_cache = {
            h.account_code: h
            for h in ChartOfAccounts.objects.filter(
                related_table_name='loan',
                is_active=True,
            )
            if h.account_code
        }
        default_loan_head = ChartOfAccounts.objects.filter(
            related_table_name='loan',
            is_active=True,
        ).first()
        created = 0

        for r in rows:
            cust_id = str(int(r['CUST_ID']))
            member = member_cache.get(cust_id)
            if not member:
                continue

            acct_no = _s(r['ACCOUNT_NUMBER'])
            acct_code = _s(r.get('ACCOUNT_CODE', ''))
            loan_head = head_cache.get(acct_code, default_loan_head)
            sanction_date = _dt(r.get('SANCTION_DATE')) or date(2000, 1, 1)
            bal_repayment = _d(r.get('BalRepayment'))
            bal_interest = _d(r.get('BalInterest'))
            acct_status = r.get('ACCOUNT_STATUS')

            if acct_status in (1, '1', 'C', 'Closed') or (bal_repayment <= 0 and bal_interest <= 0):
                status = 'closed'
            else:
                status = 'disbursed'

            loan, is_new = LoanAccount.objects.update_or_create(
                loan_no=acct_no,
                defaults={
                    'member': member,
                    'branch': branch,
                    'gl_head': loan_head,
                    'loan_form_no': _s(r.get('LOAN_FORM_NO', '')),
                    'applied_amount': _d(r.get('APPLY_LOAN_AMOUNT')),
                    'applied_date': sanction_date,
                    'disbursed_amount': _d(r.get('SANCTION_AMOUNT')),
                    'sanction_date': sanction_date,
                    'sanction_amount': _d(r.get('SANCTION_AMOUNT')),
                    'interest_rate': _d(r.get('LOAN_INTEREST_RATE')),
                    'tenure_months': int(r.get('NO_OF_INSTALLMENT') or 0),
                    'emi_amount': _d(r.get('INSTALLMENT_AMOUNT')),
                    'outstanding_principal': bal_repayment,
                    'outstanding_interest': bal_interest,
                    'status': status,
                    'created_by': self.admin_user,
                },
            )

            if is_new:
                created += 1
                # Import guarantors
                for g_field in ['Garenter1', 'Garenter2', 'Garenter3']:
                    g_acct = _s(r.get(g_field, ''))
                    if g_acct:
                        g_member = None
                        for m in member_cache.values():
                            if str(m.member_no) == g_acct or g_acct.lstrip('0') == str(m.member_no):
                                g_member = m
                                break
                        if g_member and g_member != member:
                            LoanGuarantor.objects.get_or_create(
                                loan=loan,
                                guarantor_member=g_member,
                                defaults={'guarantee_amount': loan.disbursed_amount},
                            )

        self.stdout.write(f'  Imported {created} loans (total {len(rows)}).')

    # ------------------------------------------------------------------ agents & pigmy
    def _import_agents(self):
        from apps.agents.models import Agent, PigmmyAccount
        from apps.branches.models import Branch
        from apps.members.models import Member
        from apps.savings.models import SavingsAccount

        rows = self._query('SELECT * FROM AGENT_CLIENT_MASTER ORDER BY ACCOUNT_NUMBER')
        member_cache = {m.member_no: m for m in Member.objects.all()}
        branch = Branch.objects.first()

        agent_map = {}
        agent_count = pigmy_count = 0

        # First pass: create agents
        for r in rows:
            flag = _s(r.get('AGENT_CLIENT_FLAG', '')).upper()
            if flag != 'A':
                continue

            cust_id = str(int(r['CUST_ID']))
            member = member_cache.get(cust_id)
            if not member:
                continue

            acct_no = _s(r['ACCOUNT_NUMBER'])
            savings_acct = SavingsAccount.objects.filter(member=member).first()
            if not savings_acct:
                savings_acct = SavingsAccount.objects.create(
                    account_no=f'AGT-{acct_no}',
                    member=member,
                    branch=branch,
                    account_type='savings',
                    opening_date=date(2000, 1, 1),
                    status='active',
                    current_balance=Decimal('0'),
                    ownership_type='personal',
                    created_by=self.admin_user,
                )
            agent, _ = Agent.objects.update_or_create(
                agent_code=acct_no,
                defaults={
                    'member': member,
                    'branch': branch,
                    'savings_account': savings_acct,
                    'status': 'active',
                    'joining_date': date(2000, 1, 1),
                    'created_by': self.admin_user,
                },
            )
            agent_map[acct_no] = agent
            agent_count += 1

        default_agent = Agent.objects.first()

        # Second pass: create pigmy accounts
        for r in rows:
            flag = _s(r.get('AGENT_CLIENT_FLAG', '')).upper()
            if flag != 'C':
                continue

            cust_id = str(int(r['CUST_ID']))
            member = member_cache.get(cust_id)
            if not member:
                continue

            acct_no = _s(r['ACCOUNT_NUMBER'])
            client_type = _s(r.get('CLIENT_TYPE', 'D')).upper()
            sb_acct = _s(r.get('SB_ACCOUNT_NUMBER', ''))
            agent = agent_map.get(sb_acct, default_agent)
            if not agent:
                continue

            client_type_map = {'D': 'D', 'M': 'M', 'W': 'L'}
            deposit_type = client_type_map.get(client_type, 'D')
            periods = int(r.get('DEPOSIT_PERIODS') or 12)
            opening = _dt(r.get('OPENING_DATE')) or date(2000, 1, 1)
            maturity = _dt(r.get('MATURITY_DATE'))
            if not maturity:
                try:
                    maturity = date(opening.year + (periods // 12), opening.month + (periods % 12), 1)
                except ValueError:
                    maturity = date(opening.year + 1, opening.month, 1)
            acct_status = r.get('ACCOUNT_STATUS')
            pigmy_status = 'active' if acct_status in (0, None, '') else 'closed'

            PigmmyAccount.objects.update_or_create(
                account_no=acct_no,
                defaults={
                    'member': member,
                    'agent': agent,
                    'branch': branch,
                    'client_type': deposit_type,
                    'deposit_type': 'daily' if deposit_type == 'D' else 'monthly',
                    'installment_amount': _d(r.get('INSTALLMENT_AMOUNT')),
                    'deposit_period_months': periods,
                    'interest_rate': min(_d(r.get('INTEREST_RATE')), Decimal('999')),
                    'opening_date': opening,
                    'maturity_date': maturity,
                    'status': pigmy_status,
                    'current_balance': Decimal('0'),
                    'created_by': self.admin_user,
                },
            )
            pigmy_count += 1

        self.stdout.write(f'  Imported {agent_count} agents, {pigmy_count} pigmy accounts.')

    # ------------------------------------------------------------------ transactions
    def _import_transactions(self):
        from apps.branches.models import Branch
        from apps.savings.models import AccountTransaction, SavingsAccount

        rows = self._query('SELECT * FROM Ledger_MASTER ORDER BY ACCOUNT_NUMBER, TR_DATE, SR_NO')
        if not rows:
            self.stdout.write('  No ledger data found.')
            return

        acct_cache = {a.account_no: a for a in SavingsAccount.objects.all()}
        branch = Branch.objects.first()

        count = 0
        batch = []
        for r in rows:
            acct_no = _s(r.get('ACCOUNT_NUMBER', ''))
            account = acct_cache.get(acct_no)
            if not account:
                continue

            txn_date = _dt(r.get('TR_DATE'))
            if not txn_date:
                continue

            tr_type_raw = _s(r.get('TR_TYPE', 'CR')).upper()
            txn_type = 'deposit' if tr_type_raw == 'CR' else 'withdrawal'
            mode_raw = _s(r.get('MODE', 'CASH')).upper().strip()
            mode = 'cash' if 'CASH' in mode_raw else 'transfer' if 'TRANS' in mode_raw else 'cheque'

            batch.append(
                AccountTransaction(
                    account=account,
                    branch=branch,
                    txn_date=txn_date,
                    value_date=txn_date,
                    txn_type=txn_type,
                    amount=_d(r.get('TR_AMOUNT')),
                    running_balance=_d(r.get('BALANCE')),
                    voucher_no=str(int(r.get('VOUNO', 0) or 0)),
                    payment_mode=mode,
                    created_by=self.admin_user,
                )
            )
            count += 1

            if len(batch) >= 1000:
                AccountTransaction.objects.bulk_create(batch, ignore_conflicts=True)
                batch = []

        if batch:
            AccountTransaction.objects.bulk_create(batch, ignore_conflicts=True)

        self.stdout.write(f'  Imported {count} ledger transactions.')

    # ------------------------------------------------------------------ cashbook
    def _import_cashbook(self):
        from apps.accounting.models import ChartOfAccounts, JournalEntry, JournalLine
        from apps.branches.models import Branch

        rows = self._query('SELECT * FROM CBook202425 ORDER BY TR_NO')
        branch = Branch.objects.first()
        head_cache = {h.code: h for h in ChartOfAccounts.objects.all()}

        created = 0
        for r in rows:
            code = _s(r.get('CODE', ''))
            tr_no = int(r.get('TR_NO', 0))
            tr_date = _dt(r.get('TR_DATE'))
            if not tr_date:
                continue

            tr_type_raw = _s(r.get('TR_TYPE', ''))
            type_map = {'CR': 'receipt', 'DR': 'payment', 'JV': 'journal', 'CV': 'contra'}
            voucher_type = type_map.get(tr_type_raw.upper(), 'journal')

            mode_raw = _s(r.get('TR_MODE', 'C'))
            mode = 'cash' if mode_raw == 'C' else 'transfer' if mode_raw == 'T' else 'cheque'

            entry, is_new = JournalEntry.objects.get_or_create(
                voucher_no=str(tr_no),
                entry_date=tr_date,
                defaults={
                    'branch': branch,
                    'voucher_type': voucher_type,
                    'narration': _s(r.get('REMARKS', '')),
                    'payment_mode': mode,
                    'is_posted': True,
                    'created_by': self.admin_user,
                },
            )

            gl_head = head_cache.get(code)
            if gl_head and is_new:
                amount = _d(r.get('TR_AMOUNT'))
                if voucher_type in ('receipt', 'journal'):
                    JournalLine.objects.create(
                        journal_entry=entry,
                        gl_account=gl_head,
                        debit_amount=Decimal('0'),
                        credit_amount=amount,
                    )
                else:
                    JournalLine.objects.create(
                        journal_entry=entry,
                        gl_account=gl_head,
                        debit_amount=amount,
                        credit_amount=Decimal('0'),
                    )
                created += 1

        self.stdout.write(f'  Imported {created} cashbook entries (total {len(rows)}).')

    # ------------------------------------------------------------------ users
    def _import_users(self):
        rows = self._query('SELECT * FROM User_Master')

        for r in rows:
            username = _s(r.get('User_Name', ''))
            if not username:
                continue

            password = _s(r.get('UPW', 'admin123'))
            level = _s(r.get('USER_LEVEL', ''))

            is_super = level.lower() in ('admin', 'superadmin', 'sa')

            if User.objects.filter(username__iexact=username).exists():
                continue
            user, is_new = User.objects.get_or_create(
                username=username.upper(),
                defaults={
                    'is_superuser': is_super,
                    'is_staff': True,
                },
            )
            if is_new:
                user.set_password(password)
                user.save()

        self.stdout.write(f'  Imported {len(rows)} users.')

    # ------------------------------------------------------------------ balance sheet
    def _import_balance_sheet(self):
        from apps.accounting.models import ChartOfAccounts

        rows = self._query('SELECT * FROM BSheet202425')

        updated = 0
        for r in rows:
            code = _s(r.get('CODE', ''))
            head = ChartOfAccounts.objects.filter(code=code).first()
            if not head:
                continue

            head.opening_balance = _d(r.get('OpBalance'))
            head.credit_balance = _d(r.get('CrBalance'))
            head.debit_balance = _d(r.get('DrBalance'))
            head.save(update_fields=['opening_balance', 'credit_balance', 'debit_balance'])
            updated += 1

        self.stdout.write(f'  Updated {updated} balance sheet entries.')
