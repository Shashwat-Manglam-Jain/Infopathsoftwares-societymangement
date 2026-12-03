from datetime import date


def get_transaction_date(branch):
    """Get the current transaction date for a branch from WorkingDay.
    Returns current_date whether day is open or closed (last known business date).
    Falls back to FinancialYear end date, then date.today()."""
    from apps.dayend.models import WorkingDay

    try:
        wd = WorkingDay.objects.get(branch=branch)
        return wd.current_date
    except WorkingDay.DoesNotExist:
        pass
    _, fy_end = get_fy_dates()
    if fy_end:
        return min(fy_end, date.today())
    return date.today()


def fy_start_fallback(ref_date):
    """Indian FY start (April 1) for the year containing ref_date."""
    yr = ref_date.year if ref_date.month >= 4 else ref_date.year - 1
    return date(yr, 4, 1)


def get_fy_dates():
    """Return (start_date, end_date) of the current FinancialYear.
    Returns (None, None) if no FY is configured."""
    from apps.dayend.models import FinancialYear

    fy = FinancialYear.objects.filter(is_current=True).first()
    if fy:
        return fy.start_date, fy.end_date
    fy = FinancialYear.objects.order_by('-start_date').first()
    if fy:
        return fy.start_date, fy.end_date
    return None, None
