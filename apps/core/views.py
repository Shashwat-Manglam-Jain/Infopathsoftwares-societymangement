import logging
import os
import tempfile
import threading
import uuid

import openpyxl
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
from .import_service import (
    IMPORT_ORDER,
    SHEET_IMPORTERS,
    detect_legacy_format,
    get_legacy_sheets_info,
    run_combined_import,
    run_import,
    run_legacy_import,
)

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
# Data Import (Excel upload)
# ---------------------------------------------------------------------------


IMPORT_CACHE_TTL = 3600


def _try_celery_import(file_path, selected, branch_id, user_id, schema_name):
    """Attempt to dispatch to Celery; return task_id or None if Celery is unavailable."""
    try:
        from .tasks import run_data_import_task

        result = run_data_import_task.delay(file_path, selected, branch_id, user_id, schema_name)
        return result.id
    except Exception:
        return None


def _run_import_in_thread(task_id, file_path, selected_sheets, branch_id, user_id, schema_name):
    """Run import in a background thread with per-sheet progress tracking."""
    from django.db import connection

    cache_key = f'import_progress_{task_id}'

    def on_progress(current, total, label):
        cache.set(
            cache_key,
            {
                'state': 'PROCESSING',
                'current': current,
                'total': total,
                'detail': f'Importing {label}... ({current + 1}/{total})',
            },
            IMPORT_CACHE_TTL,
        )

    try:
        connection.set_schema(schema_name)
        from apps.accounts.models import CustomUser
        from apps.branches.models import Branch

        cache.set(cache_key, {'state': 'READING', 'detail': 'Opening workbook...'}, IMPORT_CACHE_TTL)
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)

        branch = Branch.objects.get(pk=branch_id)
        user = CustomUser.objects.get(pk=user_id)

        results = run_import(wb, selected_sheets, branch, user, progress_cb=on_progress)
        wb.close()

        total_created = sum(r.get('created', 0) for r in results.values())
        total_updated = sum(r.get('updated', 0) for r in results.values())

        serializable = {}
        for k, v in results.items():
            serializable[k] = {
                'label': v.get('label', k),
                'created': v.get('created', 0),
                'updated': v.get('updated', 0),
                'skipped': v.get('skipped', 0),
                'errors': v.get('errors', []),
            }

        cache.set(
            cache_key,
            {
                'state': 'DONE',
                'results': serializable,
                'summary': f'{total_created} created, {total_updated} updated',
            },
            IMPORT_CACHE_TTL,
        )

    except Exception:
        logger.exception('Background import thread failed')
        cache.set(cache_key, {'state': 'FAILED', 'detail': 'Import failed. Please try again.'}, IMPORT_CACHE_TTL)
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
        connection.close()


def _run_legacy_import_in_thread(task_id, file_path, selected_sheets, branch_id, user_id, schema_name):
    """Run legacy .xls import in a background thread."""
    from django.db import connection

    cache_key = f'import_progress_{task_id}'

    def on_progress(current, total, label):
        cache.set(
            cache_key,
            {
                'state': 'PROCESSING',
                'current': current,
                'total': total,
                'detail': f'Importing {label}... ({current + 1}/{total})',
            },
            IMPORT_CACHE_TTL,
        )

    try:
        connection.set_schema(schema_name)
        from apps.accounts.models import CustomUser
        from apps.branches.models import Branch

        cache.set(cache_key, {'state': 'READING', 'detail': 'Opening workbook...'}, IMPORT_CACHE_TTL)
        branch = Branch.objects.get(pk=branch_id)
        user = CustomUser.objects.get(pk=user_id)

        results = run_legacy_import(file_path, selected_sheets, branch, user, progress_cb=on_progress)

        total_created = sum(r.get('created', 0) for r in results.values())
        total_updated = sum(r.get('updated', 0) for r in results.values())

        serializable = {}
        for k, v in results.items():
            serializable[k] = {
                'label': v.get('label', k),
                'created': v.get('created', 0),
                'updated': v.get('updated', 0),
                'skipped': v.get('skipped', 0),
                'errors': v.get('errors', []),
            }

        cache.set(
            cache_key,
            {
                'state': 'DONE',
                'results': serializable,
                'summary': f'{total_created} created, {total_updated} updated',
            },
            IMPORT_CACHE_TTL,
        )

    except Exception as exc:
        logger.exception('Background legacy import thread failed')
        cache.set(cache_key, {'state': 'FAILED', 'detail': f'Import failed: {exc}'}, IMPORT_CACHE_TTL)
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
        connection.close()


def _run_combined_import_in_thread(task_id, xlsx_path, xls_path, branch_id, user_id, schema_name):
    """Run combined xlsx+xls import in a background thread."""
    from django.db import connection

    cache_key = f'import_progress_{task_id}'

    def on_progress(current, total, label):
        cache.set(
            cache_key,
            {
                'state': 'PROCESSING',
                'current': current,
                'total': total,
                'detail': f'Importing {label}... ({current + 1}/{total})',
            },
            IMPORT_CACHE_TTL,
        )

    try:
        connection.set_schema(schema_name)
        from apps.accounts.models import CustomUser
        from apps.branches.models import Branch

        cache.set(cache_key, {'state': 'READING', 'detail': 'Opening files...'}, IMPORT_CACHE_TTL)
        branch = Branch.objects.get(pk=branch_id)
        user = CustomUser.objects.get(pk=user_id)

        results = run_combined_import(xlsx_path, xls_path, branch, user, progress_cb=on_progress)

        total_created = sum(r.get('created', 0) for r in results.values())
        total_updated = sum(r.get('updated', 0) for r in results.values())

        serializable = {}
        for k, v in results.items():
            serializable[k] = {
                'label': v.get('label', k),
                'created': v.get('created', 0),
                'updated': v.get('updated', 0),
                'skipped': v.get('skipped', 0),
                'errors': v.get('errors', []),
            }

        cache.set(
            cache_key,
            {
                'state': 'DONE',
                'results': serializable,
                'summary': f'{total_created} created, {total_updated} updated',
            },
            IMPORT_CACHE_TTL,
        )

    except Exception as exc:
        logger.exception('Background combined import thread failed')
        cache.set(cache_key, {'state': 'FAILED', 'detail': f'Import failed: {exc}'}, IMPORT_CACHE_TTL)
    finally:
        for path in [xlsx_path, xls_path]:
            if os.path.exists(path):
                os.remove(path)
        connection.close()


@admin_required
def data_import(request):
    sheets_info = [
        {'key': key, 'label': SHEET_IMPORTERS[key][1], 'sheet': SHEET_IMPORTERS[key][0]} for key in IMPORT_ORDER
    ]

    task_id = request.GET.get('task_id')
    if task_id:
        return render(
            request,
            'core/data_import.html',
            {'title': _('Data Import'), 'sheets_info': sheets_info, 'task_id': task_id},
        )

    if request.method == 'POST':
        master_file = request.FILES.get('master_file')
        balance_file = request.FILES.get('balance_file')
        excel_file = request.FILES.get('excel_file')

        if not (master_file or balance_file or excel_file):
            messages.error(request, _('Please upload at least one Excel file.'))
            return redirect('core:data_import')

        upload_dir = os.path.join(settings.MEDIA_ROOT, 'imports')
        os.makedirs(upload_dir, exist_ok=True)
        schema_name = request.tenant.schema_name
        branch_id = request.current_branch.pk
        user_id = request.user.pk

        if master_file and balance_file:
            fd1, xlsx_path = tempfile.mkstemp(suffix='.xlsx', dir=upload_dir)
            with os.fdopen(fd1, 'wb') as tmp:
                for chunk in master_file.chunks():
                    tmp.write(chunk)

            fd2, xls_path = tempfile.mkstemp(suffix='.xls', dir=upload_dir)
            with os.fdopen(fd2, 'wb') as tmp:
                for chunk in balance_file.chunks():
                    tmp.write(chunk)

            task_id = uuid.uuid4().hex
            cache.set(
                f'import_progress_{task_id}', {'state': 'PENDING', 'detail': 'Starting import...'}, IMPORT_CACHE_TTL
            )
            thread = threading.Thread(
                target=_run_combined_import_in_thread,
                args=(task_id, xlsx_path, xls_path, branch_id, user_id, schema_name),
                daemon=True,
            )
            thread.start()

        else:
            single_file = master_file or excel_file or balance_file
            is_xls = single_file.name.endswith('.xls') and not single_file.name.endswith('.xlsx')

            if not single_file.name.endswith(('.xlsx', '.xls')):
                messages.error(request, _('Please upload an Excel file (.xlsx or .xls)'))
                return redirect('core:data_import')

            suffix = '.xls' if is_xls else '.xlsx'
            fd, tmp_path = tempfile.mkstemp(suffix=suffix, dir=upload_dir)
            with os.fdopen(fd, 'wb') as tmp:
                for chunk in single_file.chunks():
                    tmp.write(chunk)

            if is_xls and detect_legacy_format(tmp_path):
                selected = request.POST.getlist('balance_sheets')
                if not selected:
                    selected = [s['key'] for s in get_legacy_sheets_info(tmp_path)]
                if not selected:
                    os.remove(tmp_path)
                    messages.error(request, _('No importable sheets found in the file.'))
                    return redirect('core:data_import')
                task_id = uuid.uuid4().hex
                cache.set(
                    f'import_progress_{task_id}', {'state': 'PENDING', 'detail': 'Starting import...'}, IMPORT_CACHE_TTL
                )
                thread = threading.Thread(
                    target=_run_legacy_import_in_thread,
                    args=(task_id, tmp_path, selected, branch_id, user_id, schema_name),
                    daemon=True,
                )
                thread.start()
            else:
                selected = request.POST.getlist('sheets') or request.POST.getlist('master_sheets')
                if not selected:
                    os.remove(tmp_path)
                    messages.error(request, _('Please select at least one sheet to import.'))
                    return redirect('core:data_import')
                task_id = _try_celery_import(tmp_path, selected, branch_id, user_id, schema_name)
                if not task_id:
                    task_id = uuid.uuid4().hex
                    cache.set(
                        f'import_progress_{task_id}',
                        {'state': 'PENDING', 'detail': 'Starting import...'},
                        IMPORT_CACHE_TTL,
                    )
                    thread = threading.Thread(
                        target=_run_import_in_thread,
                        args=(task_id, tmp_path, selected, branch_id, user_id, schema_name),
                        daemon=True,
                    )
                    thread.start()

        from django.urls import reverse

        request.session['active_import_task'] = task_id
        return redirect(f'{reverse("core:data_import")}?task_id={task_id}')

    return render(
        request,
        'core/data_import.html',
        {
            'title': _('Data Import'),
            'sheets_info': sheets_info,
        },
    )


@admin_required
def legacy_import_sheets(request):
    """AJAX endpoint: return available sheets from an uploaded legacy .xls file."""
    if request.method != 'POST' or not request.FILES.get('excel_file'):
        return JsonResponse({'sheets': []})

    excel_file = request.FILES['excel_file']
    if not excel_file.name.endswith('.xls') or excel_file.name.endswith('.xlsx'):
        return JsonResponse({'sheets': [], 'legacy': False})

    upload_dir = os.path.join(settings.MEDIA_ROOT, 'imports')
    os.makedirs(upload_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix='.xls', dir=upload_dir)
    with os.fdopen(fd, 'wb') as tmp:
        for chunk in excel_file.chunks():
            tmp.write(chunk)

    try:
        is_legacy = detect_legacy_format(tmp_path)
        if is_legacy:
            sheets = get_legacy_sheets_info(tmp_path)
            return JsonResponse({'legacy': True, 'sheets': sheets})
        return JsonResponse({'legacy': False, 'sheets': []})
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@admin_required
def import_status(request, task_id):
    """AJAX endpoint: return current progress of a background import task."""
    cache_key = f'import_progress_{task_id}'
    progress = cache.get(cache_key)
    if progress:
        return JsonResponse(progress)
    # Cache is pre-set to PENDING before thread starts, so a miss here means
    # the cache expired after the task finished (LocMemCache TTL) or the
    # task_id is unknown.  Return DONE so the UI stops polling.
    return JsonResponse({'state': 'DONE', 'detail': 'Task completed.', 'summary': ''})


@login_required
def active_import_check(request):
    """Return progress of the session's active import or export, if any."""
    for kind, cache_prefix, session_key in [
        ('import', 'import_progress_', 'active_import_task'),
        ('export', 'export_progress_', 'active_export_task'),
    ]:
        task_id = request.session.get(session_key)
        if not task_id:
            continue

        progress = cache.get(f'{cache_prefix}{task_id}')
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

    def on_progress(current, total, label):
        cache.set(
            cache_key,
            {
                'state': 'PROCESSING',
                'current': current,
                'total': total,
                'detail': f'Exporting {label}... ({current + 1}/{total})',
            },
            IMPORT_CACHE_TTL,
        )

    try:
        connection.set_schema(schema_name)
        from .export_service import run_export_styled

        cache.set(cache_key, {'state': 'PROCESSING', 'detail': 'Preparing export...'}, IMPORT_CACHE_TTL)
        wb = run_export_styled(language=language, selected_sheets=selected_sheets, progress_cb=on_progress)

        export_dir = os.path.join(settings.MEDIA_ROOT, 'exports')
        os.makedirs(export_dir, exist_ok=True)
        file_path = os.path.join(export_dir, f'{task_id}.xlsx')
        wb.save(file_path)

        cache.set(
            cache_key,
            {
                'state': 'DONE',
                'file_path': file_path,
                'filename': filename,
                'summary': f'{len(selected_sheets)} sheets exported',
            },
            IMPORT_CACHE_TTL,
        )
    except Exception:
        logger.exception('Background export thread failed')
        cache.set(cache_key, {'state': 'FAILED', 'detail': 'Export failed. Please try again.'}, IMPORT_CACHE_TTL)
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
        cache.set(f'export_progress_{task_id}', {'state': 'PENDING', 'detail': 'Starting export...'}, IMPORT_CACHE_TTL)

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
    """AJAX endpoint: return current progress of a background export task."""
    cache_key = f'export_progress_{task_id}'
    progress = cache.get(cache_key)
    if progress:
        resp = {k: v for k, v in progress.items() if k != 'file_path'}
        return JsonResponse(resp)
    return JsonResponse({'state': 'DONE', 'detail': 'Export completed.', 'summary': ''})


@admin_required
def export_download(request, task_id):
    """Serve the completed export file."""
    cache_key = f'export_progress_{task_id}'
    progress = cache.get(cache_key)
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
