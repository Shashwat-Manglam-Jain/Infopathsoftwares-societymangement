import logging
import os
import shutil
import socket
import subprocess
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
# Data Import (SQL Server .bak file → Docker → PostgreSQL)
# ---------------------------------------------------------------------------

IMPORT_CACHE_TTL = 3600
MSSQL_IMAGE = 'mcr.microsoft.com/mssql/server:2022-latest'
SA_PASSWORD = 'Str0ng!Imp0rt#99'
CONTAINER_PREFIX = 'infosociety_import_'
DB_NAME = 'SocietyDB'


def _find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]


def _docker_cmd():
    """Return 'docker' or 'podman', whichever is available."""
    for cmd in ('docker', 'podman'):
        if shutil.which(cmd):
            return cmd
    return None


def _run_bak_import_thread(task_id, bak_file_path, schema_name):
    """Full automated pipeline: .bak → Docker SQL Server → import → cleanup."""
    from django.db import connection

    cache_key = f'import_progress_{task_id}'
    container_name = f'{CONTAINER_PREFIX}{task_id[:12]}'
    docker = _docker_cmd()
    port = _find_free_port()

    def _update(state, detail, **extra):
        data = {'state': state, 'detail': detail, **extra}
        cache.set(cache_key, data, IMPORT_CACHE_TTL)

    docker_was_stopped = False

    def _cleanup():
        if docker:
            subprocess.run([docker, 'stop', container_name], capture_output=True, timeout=30)
            subprocess.run([docker, 'rm', '-f', container_name], capture_output=True, timeout=30)
        if docker_was_stopped:
            subprocess.run(['sudo', 'systemctl', 'stop', 'docker'], capture_output=True, timeout=30)
            subprocess.run(['sudo', 'systemctl', 'stop', 'containerd'], capture_output=True, timeout=30)
        if os.path.exists(bak_file_path):
            os.remove(bak_file_path)

    try:
        if not docker:
            raise RuntimeError('Docker/Podman not found. Install Docker to use .bak import.')

        # --- Step 0: Ensure Docker daemon is running ---
        check = subprocess.run([docker, 'info'], capture_output=True, timeout=10)
        if check.returncode != 0:
            _update('DOCKER_START', 'Starting Docker service...')
            subprocess.run(['sudo', 'systemctl', 'start', 'docker'], capture_output=True, timeout=30)
            docker_was_stopped = True
            time.sleep(3)

        # --- Step 1: Start SQL Server container ---
        _update('DOCKER_START', 'Starting SQL Server container...')
        result = subprocess.run(
            [
                docker,
                'run',
                '-d',
                '--name',
                container_name,
                '--memory=2g',
                '-e',
                'ACCEPT_EULA=Y',
                '-e',
                f'MSSQL_SA_PASSWORD={SA_PASSWORD}',
                '-e',
                'MSSQL_MEMORY_LIMIT_MB=512',
                '-p',
                f'{port}:1433',
                MSSQL_IMAGE,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(f'Failed to start container: {result.stderr.strip()}')

        # --- Step 2: Wait for SQL Server to be ready ---
        _update('DOCKER_WAIT', 'Waiting for SQL Server to start (up to 120s)...')
        import pymssql

        ready = False
        for _attempt in range(60):
            try:
                test_conn = pymssql.connect(
                    server='localhost',
                    port=port,
                    user='sa',
                    password=SA_PASSWORD,
                    database='master',
                    login_timeout=5,
                )
                test_conn.close()
                ready = True
                break
            except Exception:
                time.sleep(2)

        if not ready:
            logs = subprocess.run(
                [docker, 'logs', '--tail', '20', container_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
            log_tail = logs.stdout.strip() or logs.stderr.strip()
            raise RuntimeError(f'SQL Server did not become ready within 120 seconds. Container logs:\n{log_tail}')

        # --- Step 3: Copy .bak file into container ---
        _update('COPYING', 'Copying backup file to SQL Server...')
        subprocess.run(
            [docker, 'exec', container_name, 'mkdir', '-p', '/var/opt/mssql/backup'],
            capture_output=True,
            timeout=10,
        )
        cp_result = subprocess.run(
            [docker, 'cp', bak_file_path, f'{container_name}:/var/opt/mssql/backup/society.bak'],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if cp_result.returncode != 0:
            raise RuntimeError(f'Failed to copy backup: {cp_result.stderr.strip()}')

        # --- Step 4: Get logical file names from .bak ---
        _update('RESTORING', 'Reading backup file structure...')
        conn = pymssql.connect(
            server='localhost',
            port=port,
            user='sa',
            password=SA_PASSWORD,
            database='master',
            login_timeout=10,
        )
        conn.autocommit(True)
        cursor = conn.cursor(as_dict=True)

        cursor.execute("RESTORE FILELISTONLY FROM DISK = '/var/opt/mssql/backup/society.bak'")
        files = cursor.fetchall()

        move_clauses = []
        for f in files:
            logical = f['LogicalName']
            ftype = f['Type']
            if ftype == 'D':
                move_clauses.append(f"MOVE '{logical}' TO '/var/opt/mssql/data/{DB_NAME}.mdf'")
            elif ftype == 'L':
                move_clauses.append(f"MOVE '{logical}' TO '/var/opt/mssql/data/{DB_NAME}_log.ldf'")
            elif ftype == 'F':
                move_clauses.append(f"MOVE '{logical}' TO '/var/opt/mssql/data/{DB_NAME}_ft'")

        if not move_clauses:
            raise RuntimeError('Could not read backup file structure.')

        # --- Step 5: Restore database ---
        _update('RESTORING', 'Restoring database from backup (this may take a few minutes)...')
        move_sql = ', '.join(move_clauses)
        restore_sql = (
            f"RESTORE DATABASE [{DB_NAME}] FROM DISK = '/var/opt/mssql/backup/society.bak' WITH {move_sql}, REPLACE"
        )
        cursor.execute(restore_sql)

        while cursor.nextset():
            pass
        conn.close()

        # --- Step 6: Import data into PostgreSQL ---
        _update('IMPORTING', 'Importing data into PostgreSQL...', step='', percent=0)

        from io import StringIO

        from django_tenants.utils import schema_context

        from apps.core.management.commands.import_mssql import Command as ImportCmd

        def on_import_progress(current, total, step_label):
            pct = int((current / total) * 100) if total else 0
            _update(
                'IMPORTING',
                f'Importing {step_label}... ({current}/{total})',
                step=step_label,
                current=current,
                total=total,
                percent=pct,
            )

        cmd = ImportCmd()
        cmd.dry_run = False
        out = StringIO()
        cmd.stdout = out
        cmd.stderr = out

        mssql_conn = pymssql.connect(
            server='localhost',
            port=port,
            user='sa',
            password=SA_PASSWORD,
            database=DB_NAME,
            login_timeout=10,
        )
        cmd.mssql = mssql_conn

        with schema_context(schema_name):
            cmd._ensure_admin_user()
            from django.contrib.auth import get_user_model

            cmd.admin_user = (
                get_user_model()
                .objects.filter(
                    is_superuser=True,
                )
                .first()
            )
            cmd._import_all(progress_cb=on_import_progress)  # runs inside transaction.atomic()

        mssql_conn.close()

        output = out.getvalue()
        lines = [line.strip() for line in output.split('\n') if line.strip()]
        import_lines = [ln for ln in lines if ln.startswith(('Imported', 'Updated', 'Created'))]

        # --- Done ---
        _update(
            'DONE',
            'Import completed successfully.',
            summary=f'Import complete — {len(import_lines)} categories processed.',
            output=import_lines or lines[-20:],
            percent=100,
        )

    except Exception as exc:
        logger.exception('BAK import thread failed')
        _update('FAILED', f'Import failed: {exc}')
    finally:
        try:
            _cleanup()
        except Exception:
            logger.exception('Cleanup failed')
        connection.close()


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
            messages.error(request, _('Please select a .bak backup file.'))
            return redirect('core:data_import')

        name_lower = bak_file.name.lower()
        blocked_ext = ('.zip', '.rar', '.7z', '.tar', '.gz', '.xls', '.xlsx', '.csv')
        if name_lower.endswith(blocked_ext):
            messages.error(
                request,
                _('Please upload the SQL Server backup file directly, not an archive or spreadsheet.'),
            )
            return redirect('core:data_import')

        docker = _docker_cmd()
        if not docker:
            messages.error(
                request,
                _('Docker or Podman is not installed on this server. Please install Docker to use database import.'),
            )
            return redirect('core:data_import')

        task_id = uuid.uuid4().hex
        import_dir = os.path.join(settings.MEDIA_ROOT, 'imports')
        os.makedirs(import_dir, exist_ok=True)
        bak_path = os.path.join(import_dir, f'{task_id}.bak')

        with open(bak_path, 'wb') as dest:
            for chunk in bak_file.chunks():
                dest.write(chunk)

        schema_name = request.tenant.schema_name
        cache.set(
            f'import_progress_{task_id}',
            {'state': 'PENDING', 'detail': 'Preparing import...'},
            IMPORT_CACHE_TTL,
        )

        thread = threading.Thread(
            target=_run_bak_import_thread,
            args=(task_id, bak_path, schema_name),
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

    return render(
        request,
        'core/data_import.html',
        {'title': _('Database Import')},
    )


@admin_required
def import_status(request, task_id):
    cache_key = f'import_progress_{task_id}'
    progress = cache.get(cache_key)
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
    cache_key = f'export_progress_{task_id}'
    progress = cache.get(cache_key)
    if progress:
        resp = {k: v for k, v in progress.items() if k != 'file_path'}
        return JsonResponse(resp)
    return JsonResponse({'state': 'DONE', 'detail': 'Export completed.', 'summary': ''})


@admin_required
def export_download(request, task_id):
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
