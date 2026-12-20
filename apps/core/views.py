import logging
import os
import tempfile
import threading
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
from .import_service import (
    detect_legacy_format,
    get_legacy_sheets_info,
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


def _run_import_in_thread(task_id, file_path, selected_sheets, branch_id, user_id, schema_name):
    """Run balance sheet .xls import in a background thread."""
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
        logger.exception('Background import thread failed')
        cache.set(cache_key, {'state': 'FAILED', 'detail': f'Import failed: {exc}'}, IMPORT_CACHE_TTL)
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
        connection.close()


@admin_required
def data_import(request):
    task_id = request.GET.get('task_id')
    if task_id:
        return render(
            request,
            'core/data_import.html',
            {'title': _('Balance Sheet Import'), 'task_id': task_id},
        )

    if request.method == 'POST':
        excel_file = request.FILES.get('excel_file')

        if not excel_file:
            messages.error(request, _('Please upload an Excel file.'))
            return redirect('core:data_import')

        filename = excel_file.name.lower()
        if not filename.endswith('.xls') or filename.endswith('.xlsx'):
            messages.error(request, _('Please upload a Balance Sheet file (.xls)'))
            return redirect('core:data_import')

        upload_dir = os.path.join(settings.MEDIA_ROOT, 'imports')
        os.makedirs(upload_dir, exist_ok=True)
        schema_name = request.tenant.schema_name
        branch_id = request.current_branch.pk
        user_id = request.user.pk

        fd, tmp_path = tempfile.mkstemp(suffix='.xls', dir=upload_dir)
        with os.fdopen(fd, 'wb') as tmp:
            for chunk in excel_file.chunks():
                tmp.write(chunk)

        if not detect_legacy_format(tmp_path):
            os.remove(tmp_path)
            messages.error(request, _('File is not a valid Balance Sheet format.'))
            return redirect('core:data_import')

        selected = request.POST.getlist('sheets')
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
        {'title': _('Balance Sheet Import')},
    )


@admin_required
def detect_sheets(request):
    """AJAX endpoint: detect importable sheets from an uploaded Balance Sheet .xls file."""
    if request.method != 'POST' or not request.FILES.get('excel_file'):
        return JsonResponse({'sheets': [], 'file_type': ''})

    excel_file = request.FILES['excel_file']
    filename = excel_file.name.lower()

    if not filename.endswith('.xls') or filename.endswith('.xlsx'):
        return JsonResponse({'sheets': [], 'file_type': '', 'error': 'Only .xls Balance Sheet files are supported'})

    upload_dir = os.path.join(settings.MEDIA_ROOT, 'imports')
    os.makedirs(upload_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix='.xls', dir=upload_dir)
    with os.fdopen(fd, 'wb') as tmp:
        for chunk in excel_file.chunks():
            tmp.write(chunk)

    try:
        if detect_legacy_format(tmp_path):
            sheets = get_legacy_sheets_info(tmp_path)
            return JsonResponse({'file_type': 'legacy_xls', 'sheets': sheets})
        return JsonResponse({'file_type': 'unknown', 'sheets': [], 'error': 'File is not a valid Balance Sheet format'})
    except Exception as exc:
        return JsonResponse({'sheets': [], 'file_type': '', 'error': str(exc)})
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
