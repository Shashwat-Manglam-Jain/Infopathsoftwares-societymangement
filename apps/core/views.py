import openpyxl
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_control

from apps.accounts.permissions import admin_required

from .avatar import generate_avatar
from .import_service import IMPORT_ORDER, SHEET_IMPORTERS, run_import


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


@admin_required
def data_import(request):
    sheets_info = [
        {'key': key, 'label': SHEET_IMPORTERS[key][1], 'sheet': SHEET_IMPORTERS[key][0]} for key in IMPORT_ORDER
    ]
    results = None

    if request.method == 'POST' and request.FILES.get('excel_file'):
        excel_file = request.FILES['excel_file']
        if not excel_file.name.endswith(('.xlsx', '.xls')):
            messages.error(request, _('Please upload an Excel file (.xlsx)'))
            return redirect('core:data_import')

        selected = request.POST.getlist('sheets')
        if not selected:
            messages.error(request, _('Please select at least one sheet to import.'))
            return redirect('core:data_import')

        try:
            wb = openpyxl.load_workbook(excel_file, read_only=True, data_only=True)
        except Exception as e:
            messages.error(request, _('Could not read Excel file: %(err)s') % {'err': str(e)})
            return redirect('core:data_import')

        branch = request.current_branch
        results = run_import(wb, selected, branch, request.user)
        wb.close()

        total_created = sum(r['created'] for r in results.values())
        total_updated = sum(r['updated'] for r in results.values())
        messages.success(
            request,
            _('Import complete: %(created)d created, %(updated)d updated.')
            % {'created': total_created, 'updated': total_updated},
        )

    return render(
        request,
        'core/data_import.html',
        {
            'title': _('Data Import'),
            'sheets_info': sheets_info,
            'results': results,
        },
    )
