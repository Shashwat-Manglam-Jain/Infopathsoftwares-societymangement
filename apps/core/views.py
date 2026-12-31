import logging
import os
import threading
import time
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_control

from apps.accounts.permissions import admin_required

from .avatar import generate_avatar

logger = logging.getLogger(__name__)


@cache_control(max_age=86400, public=True)
def avatar_view(request, name, size=80):
    size = min(max(int(size), 16), 256)
    png = generate_avatar(name, size)
    return HttpResponse(png, content_type='image/png')


def error_403(request, exception=None):
    return render(request, '403.html', status=403)


def error_404(request, exception=None):
    return render(request, '404.html', status=404)


def error_500(request):
    return render(request, '500.html', status=500)


# ---------------------------------------------------------------------------
# Data Import (SQL Server .bak → Fargate → S3 → JSON → PostgreSQL)
# ---------------------------------------------------------------------------

IMPORT_CACHE_TTL = 3600


def _run_bak_import_thread(task_id, bak_file_path, schema_name):
    """Upload .bak to S3, trigger Fargate, poll for JSON, import."""
    import json

    import boto3
    from django.conf import settings
    from django.db import connection

    cache_key = f'import_progress_{task_id}'
    bucket = settings.AWS_STORAGE_BUCKET_NAME
    s3_prefix = f'imports/{schema_name}'

    def _update(state, detail, **extra):
        try:
            cache.set(cache_key, {'state': state, 'detail': detail, **extra}, IMPORT_CACHE_TTL)
        except Exception:
            pass

    try:
        if not all([settings.ECS_CLUSTER, settings.ECS_TASK_DEFINITION, settings.ECS_SUBNETS]):
            raise RuntimeError(
                'ECS Fargate not configured. Set ECS_CLUSTER, ECS_TASK_DEFINITION, '
                'and ECS_SUBNETS in environment variables.'
            )

        # --- Step 1: Extract .rar if needed, then upload .bak to S3 ---
        _update('UPLOADING', 'Preparing backup file...')
        s3 = boto3.client(
            's3',
            region_name=settings.AWS_S3_REGION_NAME,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )
        if bak_file_path.lower().endswith('.rar'):
            import subprocess

            _update('UPLOADING', 'Extracting .rar archive...')
            extract_dir = os.path.join(os.path.dirname(bak_file_path), f'{task_id}_extract')
            os.makedirs(extract_dir, exist_ok=True)
            ret = subprocess.run(
                ['unrar', 'e', '-o+', bak_file_path, extract_dir],
                capture_output=True,
                text=True,
            )
            os.remove(bak_file_path)
            if ret.returncode != 0:
                raise RuntimeError(f'Failed to extract .rar: {ret.stderr}')
            extracted = os.listdir(extract_dir)
            if not extracted:
                raise RuntimeError('No files found inside .rar archive')
            bak_file_path = os.path.join(extract_dir, extracted[0])

        s3_key = f'{s3_prefix}/society.bak'
        local_size = os.path.getsize(bak_file_path)
        skip_upload = False
        try:
            head = s3.head_object(Bucket=bucket, Key=s3_key)
            if head['ContentLength'] == local_size:
                skip_upload = True
                logger.info('S3 already has %s (%d bytes), skipping upload', s3_key, local_size)
        except Exception:
            pass

        if skip_upload:
            _update('UPLOADING', 'Backup already in cloud, skipping upload...')
            os.remove(bak_file_path)
        else:
            _update('UPLOADING', 'Uploading backup to cloud storage...')
            s3.upload_file(bak_file_path, bucket, s3_key)
            os.remove(bak_file_path)

        # Clean up stale status/data from previous runs on same schema
        for old_key in [f'{s3_prefix}/status.json', f'{s3_prefix}/data.json']:
            try:
                s3.delete_object(Bucket=bucket, Key=old_key)
            except Exception:
                pass

        # --- Step 2: Launch Fargate task ---
        _update('DOCKER_START', 'Starting cloud import task...')
        ecs = boto3.client(
            'ecs',
            region_name=settings.AWS_S3_REGION_NAME,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )

        network_config = {
            'awsvpcConfiguration': {
                'subnets': settings.ECS_SUBNETS,
                'assignPublicIp': 'ENABLED',
            }
        }
        if settings.ECS_SECURITY_GROUP:
            network_config['awsvpcConfiguration']['securityGroups'] = [settings.ECS_SECURITY_GROUP]

        response = ecs.run_task(
            cluster=settings.ECS_CLUSTER,
            taskDefinition=settings.ECS_TASK_DEFINITION,
            launchType='FARGATE',
            count=1,
            networkConfiguration=network_config,
            overrides={
                'containerOverrides': [
                    {
                        'name': 'Main',
                        'environment': [
                            {'name': 'S3_BUCKET', 'value': bucket},
                            {'name': 'S3_PREFIX', 'value': s3_prefix},
                        ],
                    }
                ]
            },
        )

        if not response.get('tasks'):
            failures = response.get('failures', [])
            reason = failures[0]['reason'] if failures else 'Unknown'
            raise RuntimeError(f'Failed to start Fargate task: {reason}')

        task_arn = response['tasks'][0]['taskArn']
        _update('DOCKER_WAIT', 'Cloud import task started, waiting for processing...', ecs_task=task_arn)

        # --- Step 3: Poll S3 for status/completion ---
        status_key = f'{s3_prefix}/status.json'
        json_key = f'{s3_prefix}/data.json'
        max_wait = 900
        poll_interval = 15
        elapsed = 0

        while elapsed < max_wait:
            time.sleep(poll_interval)
            elapsed += poll_interval

            try:
                status_obj = s3.get_object(Bucket=bucket, Key=status_key)
                fargate_status = json.loads(status_obj['Body'].read().decode('utf-8'))
            except s3.exceptions.NoSuchKey:
                _update('DOCKER_WAIT', f'Waiting for cloud task... ({elapsed}s)', ecs_task=task_arn)
                continue
            except Exception:
                _update('DOCKER_WAIT', f'Waiting for cloud task... ({elapsed}s)', ecs_task=task_arn)
                continue

            state = fargate_status.get('state', '')
            detail = fargate_status.get('detail', '')

            if state == 'DONE':
                _update('IMPORTING', 'Downloading exported data...')
                break
            if state == 'FAILED':
                raise RuntimeError(f'Cloud import failed: {detail}')
            _update(state, detail, **{k: v for k, v in fargate_status.items() if k not in ('state', 'detail')})
        else:
            raise RuntimeError('Cloud import timed out after 15 minutes.')

        # --- Step 4: Download JSON from S3 ---
        json_path = os.path.join(settings.MEDIA_ROOT, 'imports', f'{task_id}_fargate.json')
        os.makedirs(os.path.dirname(json_path), exist_ok=True)
        s3.download_file(bucket, json_key, json_path)

        # --- Step 5: Import JSON using existing pipeline ---
        _update('IMPORTING', 'Importing data into database...')
        _run_json_import_thread(task_id, json_path, schema_name)

        # --- Step 6: Cleanup S3 (keep .bak for reuse, delete status/data) ---
        for key in [status_key, json_key]:
            try:
                s3.delete_object(Bucket=bucket, Key=key)
            except Exception:
                pass

    except Exception as exc:
        logger.exception('Fargate BAK import failed')
        _update('FAILED', f'Import failed: {exc}')
    finally:
        if os.path.exists(bak_file_path):
            os.remove(bak_file_path)
        connection.close()


_JSON_MODELS = [
    ('branches.Branch', 'branches'),
    ('accounting.ChartOfAccounts', 'gl_heads'),
    ('accounting.InterestMaster', 'interest_rates'),
    ('members.Member', 'members'),
    ('shares.ShareHolding', 'shares'),
    ('savings.SavingsAccount', 'savings'),
    ('deposits.FixedDeposit', 'fixed_deposits'),
    ('deposits.RecurringDeposit', 'recurring_deposits'),
    ('loans.LoanAccount', 'loans'),
    ('agents.Agent', 'agents'),
    ('agents.PigmmyAccount', 'pigmy_accounts'),
    ('savings.AccountTransaction', 'transactions'),
    ('accounting.JournalEntry', 'journal_entries'),
    ('accounting.JournalLine', 'journal_lines'),
    ('accounting.CashbookMaster', 'cashbook'),
]

_FARGATE_TABLE_MAP = [
    (
        'HEAD_MASTER',
        'accounting.ChartOfAccounts',
        {
            'CODE': 'code',
            'head_Name': 'name',
            'HEAD_NAME1': 'head_name_regional',
            'Account_Code': 'account_code',
            'Related_Table_Name': 'related_table_name',
            'INTEREST_AFFECTED': 'interest_affected',
            'OVERDUE_AFFECTED': 'overdue_affected',
            'INTEREST_GIVEN': 'interest_given',
            'OpBalance': 'opening_balance',
            'CrBalance': 'credit_balance',
            'DrBalance': 'debit_balance',
            'Sub_Group': 'sub_group',
            'Default_Code': 'default_code',
            'Ac_Group': 'account_group',
        },
    ),
    (
        'CUSTOMER_MASTER',
        'members.Member',
        {
            'CUST_ID': 'member_no',
            'PREFIX': 'prefix',
            'NAME': 'name',
            'ADDRESS1': 'address',
            'ADDRESS2': 'city',
            'PINCODE': 'pincode',
            'PHONE': 'phone',
            'OCCUPATION': 'occupation',
            'PAN_NO': 'pan_no',
            'BIRTH_DATE': 'dob',
            'MINOR': 'is_minor',
            'INFO': 'info',
            'NameMar': 'name_regional',
            'EMPLOYEE_FLAG': 'is_employee',
            'DIRECTOR_FLAG': 'is_director',
        },
    ),
    (
        'ACCOUNT_MASTER',
        'savings.SavingsAccount',
        {
            'ACCOUNT_NUMBER': 'account_no',
            'LEDGER_NUMBER': 'ledger_number',
            'FOLIO_NUMBER': 'folio_number',
            'OPENING_DATE': 'opening_date',
            'ACCOUNT_STATUS': 'status',
            'BALANCE': 'current_balance',
            'OVERDUE_BALANCE': 'overdue_balance',
            'INTEREST_CHARGED': 'interest_charged',
            'INTEREST_BALANCE': 'interest_balance',
            'PENAL_INTEREST': 'penal_interest',
            'ACCOUNT_TYPE': 'account_type',
            'Closing_Date': 'closing_date',
            'SIGN': 'sign',
            'BMDT': 'meeting_date',
            'BMNO': 'meeting_no',
        },
    ),
    (
        'DEPOSIT_MASTER',
        'deposits.FixedDeposit',
        {
            'ACCOUNT_NUMBER': 'fd_no',
            'DEPOSIT_AMOUNT': 'deposit_amount',
            'DEPOSIT_DATE': 'start_date',
            'DEPOSIT_PERIODS': 'tenure_days',
            'INTEREST_RATE': 'interest_rate',
            'MATURITY_AMOUNT': 'maturity_amount',
            'MATURITY_DATE': 'maturity_date',
            'CERTIFICATE_NUMBER': 'certificate_no',
        },
    ),
    (
        'LOAN_MASTER',
        'loans.LoanAccount',
        {
            'ACCOUNT_NUMBER': 'loan_no',
            'LOAN_FORM_NO': 'loan_form_no',
            'APPLY_LOAN_AMOUNT': 'applied_amount',
            'LOAN_INTEREST_RATE': 'interest_rate',
            'PENEAL_INTEREST_RATE': 'penal_interest_rate',
            'DATE_OF_FIRST_RECOVERY': 'date_of_first_recovery',
            'NO_OF_INSTALLMENT': 'tenure_months',
            'INSTALLMENT_AMOUNT': 'emi_amount',
            'LOAN_EXPIRY_DATE': 'loan_expiry_date',
            'LOAN_DOCUMENT': 'loan_document',
            'SANCTION_DATE': 'sanction_date',
            'SANCTION_AMOUNT': 'sanction_amount',
            'LAPPLY_DATE': 'applied_date',
            'PendingInstallment': 'pending_installments',
            'BalRepayment': 'bal_repayment',
            'BalInterest': 'bal_interest',
            'BalPenal': 'bal_penal',
            'BalOthers': 'bal_others',
            'Remarks': 'remarks',
        },
    ),
    (
        'INTEREST_MASTER',
        'accounting.InterestMaster',
        {
            'INTEREST_RATE': 'interest_rate',
            'PENAL_RATE': 'penal_rate',
            'Last_Posting_Date': 'last_posting_date',
        },
    ),
    (
        'NOMINATION_MASTER',
        'members.AccountNominee',
        {
            'ACCOUNT_NUMBER': 'account_number',
            'NAME': 'name',
            'RELATION': 'relation',
            'ADDRESS': 'address',
            'CITY': 'city',
            'PINCODE': 'pincode',
            'PHONE': 'phone',
            'NJ_TYPE': 'nj_type',
        },
    ),
    ('AGENT_CLIENT_MASTER', '_skip', None),
    ('SCHEME_MASTER', '_scheme_master', None),
]

_FARGATE_MATCH_KEY = {
    'HEAD_MASTER': 'code',
    'CUSTOMER_MASTER': 'member_no',
    'ACCOUNT_MASTER': 'account_no',
    'DEPOSIT_MASTER': 'fd_no',
    'LOAN_MASTER': 'loan_no',
}


def _map_fargate_row(row, col_map):
    """Map SQL Server column names to Django field names."""
    mapped = {}
    for sql_col, django_field in col_map.items():
        if sql_col in row:
            mapped[django_field] = row[sql_col]
    return mapped


_BOOL_TRUE = frozenset(('Y', 'y', 'Yes', 'yes', 'TRUE', 'true', '1', True, 1))
_BOOL_FALSE = frozenset(('N', 'n', 'No', 'no', 'FALSE', 'false', '0', False, 0, '', None))


def _coerce_field_values(model_cls, clean_row):
    """Convert raw SQL Server values to types Django model fields expect."""
    from django.db import models

    field_map = {f.attname: f for f in model_cls._meta.get_fields() if hasattr(f, 'attname')}
    for key, val in list(clean_row.items()):
        field = field_map.get(key)
        if field is None:
            continue
        if isinstance(field, (models.BooleanField, models.NullBooleanField)):
            if val in _BOOL_TRUE:
                clean_row[key] = True
            elif val in _BOOL_FALSE:
                clean_row[key] = False
        elif isinstance(field, models.DateField) and isinstance(val, str) and 'T' in val:
            clean_row[key] = val.split('T')[0]
        elif isinstance(field, models.DecimalField) and val is not None:
            try:
                clean_row[key] = str(val).strip() or '0'
            except Exception:
                clean_row[key] = '0'


def _prepare_fargate_row(table_name, clean_row, raw_row, branch_id, admin_id=None):
    """Resolve FK references and set required defaults for Fargate rows."""
    from datetime import date

    if table_name == 'CUSTOMER_MASTER':
        cust_id = raw_row.get('CUST_ID')
        if cust_id is not None:
            try:
                clean_row['id'] = int(cust_id)
            except (ValueError, TypeError):
                pass
        clean_row.setdefault('branch_id', branch_id)
        clean_row.setdefault('join_date', date(2000, 1, 1))
        if not clean_row.get('name'):
            clean_row['name'] = f'Member {clean_row.get("member_no", "?")}'
        if clean_row.get('phone') is None:
            clean_row['phone'] = ''

    elif table_name in ('ACCOUNT_MASTER', 'DEPOSIT_MASTER', 'LOAN_MASTER'):
        cust_id = raw_row.get('CUST_ID')
        if cust_id is not None:
            try:
                clean_row['member_id'] = int(cust_id)
            except (ValueError, TypeError):
                pass
        clean_row.setdefault('branch_id', branch_id)
        if table_name == 'ACCOUNT_MASTER':
            if 'account_no' in clean_row:
                clean_row['account_no'] = _convert_account_number(clean_row['account_no'])
            clean_row.setdefault('opening_date', date(2000, 1, 1))
        elif table_name == 'DEPOSIT_MASTER':
            if 'fd_no' in clean_row:
                clean_row['fd_no'] = _convert_account_number(clean_row['fd_no'])
            clean_row.setdefault('start_date', date(2000, 1, 1))
            clean_row.setdefault('maturity_date', date(2001, 1, 1))
            clean_row.setdefault('tenure_days', 365)
            clean_row.setdefault('maturity_amount', clean_row.get('deposit_amount', 0))
            clean_row.setdefault('deposit_amount', 0)
            clean_row.setdefault('interest_rate', 0)
            if admin_id:
                clean_row.setdefault('created_by_id', admin_id)
        elif table_name == 'LOAN_MASTER':
            if 'loan_no' in clean_row:
                clean_row['loan_no'] = _convert_account_number(clean_row['loan_no'])
            clean_row.setdefault('applied_date', date(2000, 1, 1))
            clean_row.setdefault('applied_amount', 0)
            clean_row.setdefault('interest_rate', 0)
            clean_row.setdefault('tenure_months', 12)

    elif table_name == 'NOMINATION_MASTER':
        if 'account_number' in clean_row:
            clean_row['account_number'] = _convert_account_number(clean_row['account_number'])
        clean_row.setdefault('nj_type', 'N')

    elif table_name == 'INTEREST_MASTER':
        code = raw_row.get('ACCOUNT_CODE', '')
        if code:
            from apps.accounting.models import ChartOfAccounts

            head = ChartOfAccounts.objects.filter(account_code=str(code)).first()
            if head:
                clean_row['account_head_id'] = head.id
        clean_row.setdefault('min_period', 0)
        clean_row.setdefault('max_period', 9999)


def _convert_account_number(old_no):
    """Convert legacy 8-digit account number to new 12-char format.

    Old: 00300001 → New: H00030000001
    Structure: H + account_code(4 digits) + sequence(7 digits)
    """
    old_no = str(old_no).strip()
    digits = ''.join(c for c in old_no if c.isdigit())
    if len(digits) < 4 or len(digits) > 8:
        return old_no
    ac_code = digits[:3]
    seq = digits[3:]
    return f'H{ac_code.zfill(4)}{seq.zfill(7)}'


def _resolve_head_fks(data):
    """After importing ChartOfAccounts, resolve parent and interest_code FKs by code lookup."""
    from apps.accounting.models import ChartOfAccounts

    head_rows = data.get('HEAD_MASTER', [])
    if not head_rows:
        return
    code_to_id = dict(ChartOfAccounts.objects.values_list('code', 'id'))
    for row in head_rows:
        code = str(row.get('CODE', ''))
        head_id = code_to_id.get(code)
        if not head_id:
            continue
        updates = {}
        parent_code = row.get('Parent_Code')
        if parent_code and str(parent_code) in code_to_id:
            updates['parent_id'] = code_to_id[str(parent_code)]
        interest_code = row.get('INTEREST_CODE')
        if interest_code and str(interest_code) in code_to_id:
            updates['interest_code_id'] = code_to_id[str(interest_code)]
        if updates:
            ChartOfAccounts.objects.filter(id=head_id).update(**updates)


def _import_dayend_rows(rows, branch_id):
    """Import DayEnd_Master rows into DayEndLog."""
    from apps.dayend.models import DayEndLog

    created = skipped = 0
    for row in rows:
        tr_date = str(row.get('TR_DATE', ''))[:10]
        if not tr_date or tr_date == '':
            skipped += 1
            continue
        is_complete = row.get('TR_DAYEND') in _BOOL_TRUE
        try:
            DayEndLog.objects.update_or_create(
                branch_id=branch_id,
                processing_date=tr_date,
                defaults={
                    'status': 'completed' if is_complete else 'running',
                    'cashbook_entries_posted': 1 if row.get('CASH_BOOK') in _BOOL_TRUE else 0,
                },
            )
            created += 1
        except Exception:
            skipped += 1
    return created, skipped


def _import_cashbook_rows(rows, branch_id):
    """Import CASHBOOK_MASTER/CBook* rows into CashbookMaster daily summaries."""
    from collections import defaultdict
    from decimal import Decimal

    from apps.accounting.models import CashbookMaster

    by_date = defaultdict(list)
    for row in rows:
        dt = str(row.get('TR_DATE', ''))[:10]
        if dt:
            by_date[dt].append(row)

    created = 0
    for dt, entries in by_date.items():
        opening = closing = Decimal('0')
        receipt_cash = receipt_transfer = Decimal('0')
        payment_cash = payment_transfer = Decimal('0')

        for r in entries:
            amt = Decimal(str(r.get('TR_AMOUNT', 0)).strip() or '0')
            tr_type = str(r.get('TR_TYPE', '')).strip()
            tr_mode = str(r.get('TR_MODE', '')).strip().upper()
            tr_no = str(r.get('TR_NO', '')).strip()
            code = str(r.get('CODE', '')).strip()
            remarks = str(r.get('REMARKS', '')).strip()

            if code == 'S002' and tr_no == '98' and 'Opning' in remarks:
                opening = amt
                continue
            if code == 'S002' and tr_no == '99' and 'Closing' in remarks:
                closing = amt
                continue

            if tr_type == 'CR':
                if 'CASH' in tr_mode:
                    receipt_cash += amt
                else:
                    receipt_transfer += amt
            elif tr_type == 'DR':
                if 'CASH' in tr_mode:
                    payment_cash += amt
                else:
                    payment_transfer += amt

        try:
            CashbookMaster.objects.update_or_create(
                branch_id=branch_id,
                txn_date=dt,
                defaults={
                    'opening_balance': opening,
                    'closing_balance': closing,
                    'total_receipts': receipt_cash + receipt_transfer,
                    'total_payments': payment_cash + payment_transfer,
                    'receipt_cash': receipt_cash,
                    'receipt_transfer': receipt_transfer,
                    'payment_cash': payment_cash,
                    'payment_transfer': payment_transfer,
                    'is_closed': True,
                },
            )
            created += 1
        except Exception:
            pass
    return created


def _import_ledger_rows(rows, branch_id, admin_id):
    """Import Ledger_MASTER rows into JournalEntry/JournalLine."""
    from decimal import Decimal

    from django.db import transaction

    from apps.accounting.models import ChartOfAccounts, JournalEntry, JournalLine

    code_to_head = {h.code: h for h in ChartOfAccounts.objects.all()}
    accode_to_head = {}
    for h in code_to_head.values():
        if h.account_code:
            accode_to_head[h.account_code] = h
    cash_head = code_to_head.get('S002')

    created = skipped = 0
    for row in rows:
        amt = Decimal(str(row.get('TR_AMOUNT', 0)).strip() or '0')
        if amt == 0:
            skipped += 1
            continue

        tr_date = str(row.get('TR_DATE', ''))[:10]
        if not tr_date:
            skipped += 1
            continue

        account_number = str(row.get('ACCOUNT_NUMBER', '')).strip()
        tr_type = str(row.get('TR_TYPE', '')).strip()
        mode = str(row.get('MODE', '')).strip().upper()
        ch_bk_code = str(row.get('CH_BK_CODE', '')).strip()
        tr_no = str(row.get('TR_NO', '')).strip()
        description = str(row.get('DESCRIPTION', '')).strip()
        remarks = str(row.get('REMARKS', '')).strip()
        chq_no = str(row.get('CHQ_NO', '') or '').strip()

        personal_head = code_to_head.get(ch_bk_code)
        if 'CASH' in mode:
            contra_head = cash_head
        elif len(account_number) >= 3:
            contra_head = accode_to_head.get(account_number[:3])
        else:
            contra_head = cash_head
        if not personal_head or not contra_head:
            skipped += 1
            continue

        new_account_number = _convert_account_number(account_number)
        voucher_type = 'receipt' if tr_type == 'CR' else 'payment'
        payment_mode = 'transfer' if 'TRANSFER' in mode else 'cash'

        try:
            with transaction.atomic():
                je = JournalEntry.objects.create(
                    entry_date=tr_date,
                    voucher_no=f'IMP-{tr_date}-{tr_no}',
                    voucher_type=voucher_type,
                    branch_id=branch_id,
                    narration=description or remarks,
                    payment_mode=payment_mode,
                    cheque_no=chq_no,
                    is_posted=True,
                    created_by_id=admin_id,
                    reference_type='legacy_import',
                )
                if tr_type == 'CR':
                    JournalLine.objects.create(
                        journal_entry=je,
                        gl_account=personal_head,
                        credit_amount=amt,
                        account_number=new_account_number,
                        narration=description,
                    )
                    JournalLine.objects.create(
                        journal_entry=je,
                        gl_account=contra_head,
                        debit_amount=amt,
                        narration=description,
                    )
                else:
                    JournalLine.objects.create(
                        journal_entry=je,
                        gl_account=personal_head,
                        debit_amount=amt,
                        account_number=new_account_number,
                        narration=description,
                    )
                    JournalLine.objects.create(
                        journal_entry=je,
                        gl_account=contra_head,
                        credit_amount=amt,
                        narration=description,
                    )
                created += 1
        except Exception:
            skipped += 1
    return created, skipped


def _import_kyc_data(rows):
    """Update Member fields from Data_Entry KYC data."""
    from apps.members.models import Member

    updated = skipped = 0
    for row in rows:
        ac_no = row.get('Ac_no')
        if not ac_no:
            skipped += 1
            continue
        try:
            member_no = str(int(float(ac_no)))
        except (ValueError, TypeError):
            skipped += 1
            continue

        updates = {}
        aadhar = str(row.get('Adhar_no', '')).strip()
        if aadhar and aadhar != '0':
            updates['aadhar_no'] = aadhar[:12]
        pan = str(row.get('pan_no', '')).strip()
        if pan and pan != '0':
            updates['pan_no'] = pan[:10]

        if updates:
            count = Member.objects.filter(member_no=member_no).update(**updates)
            if count:
                updated += 1
            else:
                skipped += 1
        else:
            skipped += 1
    return updated, skipped


_CUSTOM_TABLES = ['DayEnd_Master', 'CASHBOOK_MASTER', 'Ledger_MASTER', 'Data_Entry']


def _import_custom_tables(data, branch_id, admin_id, log_fn=None):
    """Import tables that need custom handling (not simple column mapping)."""
    if log_fn is None:
        log_fn = logger.info

    dayend = data.get('DayEnd_Master', [])
    if dayend:
        c, s = _import_dayend_rows(dayend, branch_id)
        log_fn('DayEnd: %d imported, %d skipped', c, s)

    cb_rows = list(data.get('CASHBOOK_MASTER', []))
    for key in data:
        if key.startswith('CBook') and isinstance(data[key], list):
            cb_rows.extend(data[key])
    if cb_rows:
        c = _import_cashbook_rows(cb_rows, branch_id)
        log_fn('Cashbook: %d daily summaries created', c)

    ledger = data.get('Ledger_MASTER', [])
    if ledger:
        c, s = _import_ledger_rows(ledger, branch_id, admin_id)
        log_fn('Ledger: %d entries imported, %d skipped', c, s)

    kyc = data.get('Data_Entry', [])
    if kyc:
        u, s = _import_kyc_data(kyc)
        log_fn('KYC: %d members updated, %d skipped', u, s)


def _run_json_import_thread(task_id, json_path, schema_name):
    """Import data from a JSON transfer file or Fargate .bak export."""
    import json

    from django.db import connection, transaction
    from django_tenants.utils import schema_context

    cache_key = f'import_progress_{task_id}'

    def _update(state, detail, **extra):
        try:
            cache.set(cache_key, {**extra, 'state': state, 'detail': detail}, IMPORT_CACHE_TTL)
        except Exception:
            pass

    try:
        _update('IMPORTING', 'Reading JSON file...')
        with open(json_path) as f:
            data = json.load(f)

        if not isinstance(data, dict) or 'version' not in data:
            raise RuntimeError('Invalid transfer file. Use a file exported from InfoSociety.')

        is_fargate = data.get('source') == 'fargate_bak_import'

        from django.apps import apps

        if is_fargate:
            import_items = []
            for sql_table, model_path, col_map in _FARGATE_TABLE_MAP:
                if sql_table not in data or not data[sql_table] or col_map is None:
                    continue
                app, model_name = model_path.rsplit('.', 1)
                try:
                    model_cls = apps.get_model(app, model_name)
                except LookupError:
                    continue
                import_items.append((sql_table, model_cls, col_map, data[sql_table]))
        else:
            import_items = []
            for model_path, key in _JSON_MODELS:
                if key not in data or not data[key]:
                    continue
                app, model_name = model_path.rsplit('.', 1)
                try:
                    model_cls = apps.get_model(app, model_name)
                except LookupError:
                    continue
                import_items.append((key, model_cls, None, data[key]))

        total = len(import_items)
        if not total:
            raise RuntimeError('No importable data found in the JSON file.')

        with schema_context(schema_name):
            from django.contrib.auth import get_user_model

            user_model = get_user_model()
            admin_user = user_model.objects.filter(is_superuser=True).first()
            if not admin_user:
                admin_user = user_model.objects.create_superuser(username='admin', password='admin123')
                admin_user.role = 'admin'
                admin_user.save(update_fields=['role'])
            admin_id = admin_user.pk

            default_branch_id = None
            if is_fargate:
                from apps.branches.models import Branch

                branch, _ = Branch.objects.get_or_create(
                    branch_code='HO',
                    defaults={'branch_name': 'Head Office'},
                )
                default_branch_id = branch.id

            imported_models = []
            for i, (key, model_cls, col_map, rows) in enumerate(import_items):
                pct = int((i / total) * 100)
                label = key.replace('_', ' ').title()
                _update('IMPORTING', f'Importing {label}... ({i + 1}/{total})', percent=pct, step=label)
                imported_models.append(model_cls)
                created = updated = skipped = 0
                valid_fields = {f.attname for f in model_cls._meta.get_fields() if hasattr(f, 'column')}
                match_field = _FARGATE_MATCH_KEY.get(key) if col_map else None
                for row in rows:
                    if col_map:
                        clean_row = _map_fargate_row(row, col_map)
                        _prepare_fargate_row(key, clean_row, row, default_branch_id, admin_id)
                        _coerce_field_values(model_cls, clean_row)
                    else:
                        valid_cols = {f.column: f.attname for f in model_cls._meta.get_fields() if hasattr(f, 'column')}
                        clean_row = {
                            valid_cols.get(k, k): v for k, v in row.items() if valid_cols.get(k, k) in valid_fields
                        }
                    clean_row = {k: v for k, v in clean_row.items() if k in valid_fields}
                    if not clean_row:
                        skipped += 1
                        continue
                    pk_val = clean_row.pop('id', None)
                    try:
                        with transaction.atomic():
                            if pk_val is not None:
                                _obj, is_new = model_cls.objects.update_or_create(
                                    id=pk_val,
                                    defaults=clean_row,
                                )
                            elif match_field and match_field in clean_row:
                                match_val = clean_row.pop(match_field)
                                _obj, is_new = model_cls.objects.update_or_create(
                                    **{match_field: match_val},
                                    defaults=clean_row,
                                )
                            else:
                                model_cls.objects.create(**clean_row)
                                is_new = True
                            if is_new:
                                created += 1
                            else:
                                updated += 1
                    except Exception as e:
                        skipped += 1
                        logger.warning('Import skip %s row: %s', key, e)
                logger.info('Imported %s: %d created, %d updated, %d skipped', key, created, updated, skipped)

            if is_fargate:
                _resolve_head_fks(data)
                _import_custom_tables(data, default_branch_id, admin_id)

            for m in imported_models:
                try:
                    table = m._meta.db_table
                    from django.db import connection as db_conn

                    with db_conn.cursor() as cur:
                        cur.execute(
                            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE(MAX(id), 1)) FROM {table}"  # nosec B608
                        )
                except Exception:
                    pass

        _update('DONE', 'Import completed successfully.', summary=f'{total} categories imported.', percent=100)

    except Exception as exc:
        logger.exception('JSON import failed')
        _update('FAILED', f'Import failed: {exc}')
    finally:
        if os.path.exists(json_path):
            os.remove(json_path)
        connection.close()


@admin_required
def data_transfer_export(request):
    """Export all society data as a JSON file for transfer to another server."""
    import json

    from django.apps import apps
    from django.core.serializers.json import DjangoJSONEncoder

    result = {'version': 1, 'exported_at': str(time.time())}
    for model_path, key in _JSON_MODELS:
        app, model_name = model_path.rsplit('.', 1)
        try:
            model_cls = apps.get_model(app, model_name)
        except LookupError:
            continue
        rows = []
        for obj in model_cls.objects.all():
            row = {}
            for field in obj._meta.get_fields():
                if not hasattr(field, 'column'):
                    continue
                val = getattr(obj, field.attname, None)
                if hasattr(val, 'name'):
                    val = val.name if val else None
                row[field.attname] = val
            rows.append(row)
        result[key] = rows

    response = HttpResponse(
        json.dumps(result, cls=DjangoJSONEncoder, ensure_ascii=False),
        content_type='application/json',
    )
    society_name = str(request.tenant).replace(' ', '_')
    response['Content-Disposition'] = f'attachment; filename="{society_name}_transfer.json"'
    return response


@admin_required
def data_import(request):
    task_id = request.GET.get('task_id')
    if task_id:
        return render(
            request,
            'core/data_import.html',
            {'title': _('Database Import'), 'task_id': task_id},
        )

    if request.method == 'POST':
        bak_file = request.FILES.get('bak_file')
        if not bak_file:
            messages.error(request, _('Please select a backup file.'))
            return redirect('core:data_import')

        name_lower = bak_file.name.lower()
        rejected_ext = (
            '.jpg',
            '.jpeg',
            '.png',
            '.gif',
            '.svg',
            '.webp',
            '.mp4',
            '.avi',
            '.mov',
            '.mp3',
            '.wav',
            '.pdf',
            '.doc',
            '.docx',
            '.xls',
            '.xlsx',
            '.csv',
            '.ppt',
            '.pptx',
            '.zip',
            '.7z',
            '.tar',
            '.gz',
            '.exe',
            '.dll',
            '.py',
            '.html',
        )
        if name_lower.endswith(rejected_ext):
            messages.error(
                request,
                _('Only .bak, .rar (SQL Server backup) or .json (transfer) files are accepted.'),
            )
            return redirect('core:data_import')

        try:
            is_json = name_lower.endswith('.json')
            is_rar = name_lower.endswith('.rar')
            task_id = uuid.uuid4().hex
            import_dir = os.path.join(settings.MEDIA_ROOT, 'imports')
            os.makedirs(import_dir, exist_ok=True)
            ext = '.json' if is_json else '.rar' if is_rar else '.bak'
            file_path = os.path.join(import_dir, f'{task_id}{ext}')

            with open(file_path, 'wb') as dest:
                for chunk in bak_file.chunks():
                    dest.write(chunk)

            schema_name = request.tenant.schema_name
            try:
                cache.set(
                    f'import_progress_{task_id}',
                    {'state': 'PENDING', 'detail': 'Preparing import...'},
                    IMPORT_CACHE_TTL,
                )
            except Exception:
                logger.warning('Cache unavailable, import progress will not be tracked')

            if is_json:
                target = _run_json_import_thread
            else:
                if not all([settings.ECS_CLUSTER, settings.ECS_TASK_DEFINITION, settings.ECS_SUBNETS]):
                    os.remove(file_path)
                    messages.error(
                        request,
                        _(
                            'Fargate import not configured. Set ECS_CLUSTER, ECS_TASK_DEFINITION, '
                            'and ECS_SUBNETS, or use a .json transfer file.'
                        ),
                    )
                    return redirect('core:data_import')
                target = _run_bak_import_thread

            thread = threading.Thread(
                target=target,
                args=(task_id, file_path, schema_name),
                daemon=True,
            )
            thread.start()

            from django.urls import reverse

            request.session['active_import_task'] = task_id
            redirect_url = f'{reverse("core:data_import")}?task_id={task_id}'

            is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            if is_ajax:
                return JsonResponse({'redirect': redirect_url, 'task_id': task_id})
            return redirect(redirect_url)

        except Exception:
            logger.exception('Data import upload failed')
            is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            if is_ajax:
                return JsonResponse({'error': 'Upload failed. Check server logs.'}, status=500)
            messages.error(request, _('Upload failed. Please try again.'))
            return redirect('core:data_import')

    return render(
        request,
        'core/data_import.html',
        {'title': _('Database Import')},
    )


@admin_required
def import_status(request, task_id):
    cache_key = f'import_progress_{task_id}'
    try:
        progress = cache.get(cache_key)
    except Exception:
        progress = None
    if progress:
        return JsonResponse(progress)
    return JsonResponse(
        {'state': 'UNKNOWN', 'detail': 'No progress info found — task may have expired or not started.'}
    )


@login_required
def active_import_check(request):
    for kind, cache_prefix, session_key in [
        ('import', 'import_progress_', 'active_import_task'),
        ('export', 'export_progress_', 'active_export_task'),
    ]:
        task_id = request.session.get(session_key)
        if not task_id:
            continue

        try:
            progress = cache.get(f'{cache_prefix}{task_id}')
        except Exception:
            progress = None
        if not progress:
            del request.session[session_key]
            continue

        state = progress.get('state', 'PENDING')
        resp = {
            'active': state not in ('DONE', 'FAILED'),
            'kind': kind,
            'task_id': task_id,
            'state': state,
            'detail': progress.get('detail', ''),
            'current': progress.get('current', 0),
            'total': progress.get('total', 0),
            'percent': progress.get('percent', 0),
            'step': progress.get('step', ''),
        }
        if state == 'DONE':
            resp['summary'] = progress.get('summary', '')
            del request.session[session_key]
        elif state == 'FAILED':
            del request.session[session_key]

        return JsonResponse(resp)

    return JsonResponse({'active': False})


# ---------------------------------------------------------------------------
# Data Export (Excel download)
# ---------------------------------------------------------------------------


def _run_export_in_thread(task_id, selected_sheets, language, filename, schema_name):
    """Run export in a background thread with per-sheet progress tracking."""
    from django.db import connection

    cache_key = f'export_progress_{task_id}'

    def _cache_set(key, value):
        try:
            cache.set(key, value, IMPORT_CACHE_TTL)
        except Exception:
            pass

    def on_progress(current, total, label):
        _cache_set(
            cache_key,
            {
                'state': 'PROCESSING',
                'current': current,
                'total': total,
                'detail': f'Exporting {label}... ({current + 1}/{total})',
            },
        )

    try:
        connection.set_schema(schema_name)
        from .export_service import run_export_styled

        _cache_set(cache_key, {'state': 'PROCESSING', 'detail': 'Preparing export...'})
        wb = run_export_styled(language=language, selected_sheets=selected_sheets, progress_cb=on_progress)

        export_dir = os.path.join(settings.MEDIA_ROOT, 'exports')
        os.makedirs(export_dir, exist_ok=True)
        file_path = os.path.join(export_dir, f'{task_id}.xlsx')
        wb.save(file_path)

        _cache_set(
            cache_key,
            {
                'state': 'DONE',
                'file_path': file_path,
                'filename': filename,
                'summary': f'{len(selected_sheets)} sheets exported',
            },
        )
    except Exception:
        logger.exception('Background export thread failed')
        _cache_set(cache_key, {'state': 'FAILED', 'detail': 'Export failed. Please try again.'})
    finally:
        connection.close()


@admin_required
def data_export(request):
    from datetime import date as dt_date

    from .export_service import EXPORT_SHEETS, SHEET_CONFIG

    sheets_info = [{'key': key, 'label': SHEET_CONFIG[key][1]} for key in EXPORT_SHEETS]

    task_id = request.GET.get('task_id')
    if task_id:
        return render(
            request,
            'core/data_export.html',
            {'title': _('Data Export'), 'sheets_info': sheets_info, 'task_id': task_id},
        )

    if request.method == 'POST':
        selected = request.POST.getlist('sheets')
        language = request.POST.get('language', 'en')

        if not selected:
            messages.error(request, _('Please select at least one sheet to export.'))
            return redirect('core:data_export')

        society_name = getattr(request, 'tenant', None)
        society_label = str(society_name).replace(' ', '_') if society_name else 'Society'
        filename = f'{society_label}_Data_Export_{dt_date.today().isoformat()}.xlsx'

        task_id = uuid.uuid4().hex
        schema_name = request.tenant.schema_name
        try:
            cache.set(
                f'export_progress_{task_id}', {'state': 'PENDING', 'detail': 'Starting export...'}, IMPORT_CACHE_TTL
            )
        except Exception:
            logger.warning('Cache unavailable, export progress will not be tracked')

        thread = threading.Thread(
            target=_run_export_in_thread,
            args=(task_id, selected, language, filename, schema_name),
            daemon=True,
        )
        thread.start()

        request.session['active_export_task'] = task_id
        from django.urls import reverse

        return redirect(f'{reverse("core:data_export")}?task_id={task_id}')

    return render(
        request,
        'core/data_export.html',
        {
            'title': _('Data Export'),
            'sheets_info': sheets_info,
        },
    )


@admin_required
def export_status(request, task_id):
    cache_key = f'export_progress_{task_id}'
    try:
        progress = cache.get(cache_key)
    except Exception:
        progress = None
    if progress:
        resp = {k: v for k, v in progress.items() if k != 'file_path'}
        return JsonResponse(resp)
    return JsonResponse({'state': 'DONE', 'detail': 'Export completed.', 'summary': ''})


@admin_required
def export_download(request, task_id):
    cache_key = f'export_progress_{task_id}'
    try:
        progress = cache.get(cache_key)
    except Exception:
        progress = None
    if not progress or progress.get('state') != 'DONE':
        messages.error(request, _('Export not ready or has expired.'))
        return redirect('core:data_export')

    file_path = progress.get('file_path', '')
    if not os.path.exists(file_path):
        messages.error(request, _('Export file not found.'))
        return redirect('core:data_export')

    filename = progress.get('filename', 'export.xlsx')
    with open(file_path, 'rb') as f:
        response = HttpResponse(
            f.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    os.remove(file_path)
    cache.delete(cache_key)
    if request.session.get('active_export_task') == task_id:
        del request.session['active_export_task']

    return response
