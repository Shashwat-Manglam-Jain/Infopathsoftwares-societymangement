import logging
import os

from celery import shared_task
from django.core.cache import cache

logger = logging.getLogger(__name__)

IMPORT_CACHE_TTL = 3600


@shared_task(bind=True)
def run_data_import_task(self, file_path, selected_sheets, branch_id, user_id, schema_name):
    """Process an Excel data import in the background."""
    import openpyxl
    from django.db import connection

    connection.set_schema(schema_name)

    from apps.accounts.models import CustomUser
    from apps.branches.models import Branch
    from apps.core.import_service import run_import

    cache_key = f'import_progress_{self.request.id}'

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

    except Exception as exc:
        logger.exception('Data import task failed')
        cache.set(cache_key, {'state': 'FAILED', 'detail': str(exc)}, IMPORT_CACHE_TTL)
        raise
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
