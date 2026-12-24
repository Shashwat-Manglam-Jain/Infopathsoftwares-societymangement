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
    s3_prefix = f'imports/{task_id}'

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

        # --- Step 1: Upload .bak to S3 ---
        _update('UPLOADING', 'Uploading backup to cloud storage...')
        s3 = boto3.client(
            's3',
            region_name=settings.AWS_S3_REGION_NAME,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )
        s3_key = f'{s3_prefix}/society.bak'
        s3.upload_file(bak_file_path, bucket, s3_key)
        os.remove(bak_file_path)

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

        # --- Step 6: Cleanup S3 ---
        for key in [s3_key, status_key, json_key]:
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


def _run_json_import_thread(task_id, json_path, schema_name):
    """Import data from a JSON transfer file (no Docker needed)."""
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

        tables = [(key, key.replace('_', ' ').title()) for _model, key in _JSON_MODELS if key in data]
        total = len(tables)
        if not total:
            raise RuntimeError('No importable data found in the JSON file.')

        from django.apps import apps

        model_map = {}
        for model_path, key in _JSON_MODELS:
            app, model_name = model_path.rsplit('.', 1)
            try:
                model_map[key] = apps.get_model(app, model_name)
            except LookupError:
                pass

        with schema_context(schema_name):
            from django.contrib.auth import get_user_model

            user_model = get_user_model()
            if not user_model.objects.filter(is_superuser=True).exists():
                admin = user_model.objects.create_superuser(username='admin', password='admin123')
                admin.role = 'admin'
                admin.save(update_fields=['role'])

            with transaction.atomic():
                all_models = [model_map[k] for k, _l in tables if k in model_map]

                for i, (key, label) in enumerate(tables):
                    pct = int((i / total) * 100)
                    _update('IMPORTING', f'Importing {label}... ({i + 1}/{total})', percent=pct, step=label)
                    model_cls = model_map.get(key)
                    if not model_cls:
                        continue
                    rows = data[key]
                    created = updated = 0
                    valid_cols = {f.column: f.attname for f in model_cls._meta.get_fields() if hasattr(f, 'column')}
                    for row in rows:
                        clean_row = {
                            valid_cols.get(k, k): v
                            for k, v in row.items()
                            if valid_cols.get(k, k)
                            in {f.attname for f in model_cls._meta.get_fields() if hasattr(f, 'column')}
                        }
                        pk_val = clean_row.pop('id', None)
                        sid = transaction.savepoint()
                        try:
                            if pk_val is not None:
                                _obj, is_new = model_cls.objects.update_or_create(
                                    id=pk_val,
                                    defaults=clean_row,
                                )
                                if is_new:
                                    created += 1
                                else:
                                    updated += 1
                            else:
                                model_cls.objects.create(**clean_row)
                                created += 1
                            transaction.savepoint_commit(sid)
                        except Exception as e:
                            transaction.savepoint_rollback(sid)
                            logger.warning('JSON import skip %s row: %s', key, e)
                    logger.info('Imported %s: %d created, %d updated', key, created, updated)

                for m in all_models:
                    table = m._meta.db_table
                    from django.db import connection as db_conn

                    with db_conn.cursor() as cur:
                        cur.execute(
                            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE(MAX(id), 1)) FROM {table}"  # nosec B608 — table name from model metadata, not user input
                        )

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
            '.rar',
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
                _('Only .bak (SQL Server backup) or .json (transfer) files are accepted.'),
            )
            return redirect('core:data_import')

        try:
            is_json = name_lower.endswith('.json')
            task_id = uuid.uuid4().hex
            import_dir = os.path.join(settings.MEDIA_ROOT, 'imports')
            os.makedirs(import_dir, exist_ok=True)
            ext = '.json' if is_json else '.bak'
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
