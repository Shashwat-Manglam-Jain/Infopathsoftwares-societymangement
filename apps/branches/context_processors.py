from datetime import date


def branch_context(request):
    branch = getattr(request, 'current_branch', None)
    ctx = {
        'current_branch': branch,
        'available_branches': getattr(request, 'available_branches', []),
    }
    if branch and hasattr(request, 'user') and request.user.is_authenticated:
        from apps.core.date_utils import get_fy_dates, get_transaction_date

        txn_date = get_transaction_date(branch)
        fy_start, fy_end = get_fy_dates()
        ctx['working_date'] = txn_date
        ctx['working_date_iso'] = txn_date.isoformat()
        ctx['fy_start'] = (
            fy_start or date(txn_date.year if txn_date.month >= 4 else txn_date.year - 1, 4, 1)
        ).isoformat()
        ctx['fy_end'] = (fy_end or txn_date).isoformat()
    return ctx
