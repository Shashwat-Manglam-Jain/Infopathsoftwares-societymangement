"""Generate Excel reports matching the legacy Sawitribai balance sheet format.

26 sheets: TB_OPB, TB, PL, Balance_Sheet, 13 subsidiary ledgers, 6 NPA sheets.
"""

from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADER_FONT = Font(bold=True, size=12)
TITLE_FONT = Font(bold=True, size=11)
DATA_FONT = Font(size=10)
TOTAL_FONT = Font(bold=True, size=10)
TOTAL_FILL = PatternFill(start_color='FFFFCC', end_color='FFFFCC', fill_type='solid')
HEADER_FILL = PatternFill(start_color='D6EAF8', end_color='D6EAF8', fill_type='solid')
THIN_BORDER = Border(
    bottom=Side(style='thin'),
    top=Side(style='thin'),
    left=Side(style='thin'),
    right=Side(style='thin'),
)

SUBSIDIARY_TYPES = [
    ('share_capital', 'SHARE CAPITAL', '003'),
    ('savings', 'SAVING DEPOSIT', '006'),
    ('fixed_deposit', 'FIXED DEPOSIT', '008'),
    ('pigmmy', 'DAILY DEPOSIT', '007'),
    ('recurring_deposit', 'RECURRING DEPOSIT', '034'),
    ('agent_security', 'AGENT SECURITY DEPOSIT', '074'),
    ('director_security', 'DIRECTOR SECURITY DEPOSIT', '075'),
    ('regular_loan', 'REGULAR LOAN', '026'),
    ('emergency_loan', 'EMERGENCY LOAN', '027'),
    ('fd_loan', 'LOAN AGAINST FD', '028'),
    ('pigmmy_loan', 'LOAN AGAINST PIGMMY', '029'),
    ('rd_loan', 'LOAN AGAINST RD', '033'),
    ('mortgage_loan', 'PROPERTY MORTGAGE LOAN', '063'),
]

NPA_LOAN_TYPES = [
    ('regular', 'none', 'Regular_Loan_NPA', 'REGULAR LOAN', '026'),
    ('emergency', 'none', 'Emg_Loan_NPA', 'EMERGENCY LOAN', '027'),
    ('mortgage', 'fixed_deposit', 'FD_Loan_NPA', 'LOAN AGAINST FD', '028'),
    ('mortgage', 'pigmmy', 'Daily_Loan_NPA', 'LOAN AGAINST PIGMMY', '029'),
    ('mortgage', 'property', 'Morgage_Loan_NPA', 'PROPERTY MORTGAGE LOAN', '063'),
    ('mortgage', 'recurring_deposit', 'Monthly_Loan', 'LOAN AGAINST RD', '033'),
]

NPA_HEADERS = [
    'AcNumber',
    'Name',
    'Sac Date',
    'Sac Amount',
    'Total EMI',
    'Inst Amount',
    'Principle Bal',
    'Interest Bal',
    'Penal Bal',
    'Principle Rec',
    'Loan Exp Date',
    'Last Repay Date',
    'NPA Date',
    'NPA Month',
    'NPA %',
    'NPA Provision',
    '       NPA Type',
]

NPA_CATEGORY_DISPLAY = {
    'standard': 'Standard Asset',
    'sub_standard': 'Sub Standard Asset',
    'doubtful_1': 'Doubtfull Asset 1',
    'doubtful_2': 'Doubtfull Asset 2',
    'doubtful_3': 'Doubtfull Asset 3',
    'loss': 'Loss Asset',
}

NPA_SUMMARY_ORDER = [
    ('standard', 'Standard Asset', 0),
    ('sub_standard', 'Sub Standard Asset', 10),
    ('doubtful_1', 'Doubtfull Asset 1', 25),
    ('doubtful_2', 'Doubtfull Asset 2', 50),
    ('doubtful_3', 'Doubtfull Asset 3', 75),
    ('loss', 'Loss Asset', 100),
]


def _format_date_dmy(as_on_date):
    d = date.fromisoformat(as_on_date) if isinstance(as_on_date, str) else as_on_date
    return d.strftime('%d-%m-%Y')


def _get_society_header(request, as_on_date=None, npa=False):
    tenant = getattr(request, 'tenant', None)
    if not tenant:
        return ['', '', '']
    name = tenant.name or ''
    addr = ', '.join(filter(None, [tenant.address, tenant.city, tenant.state]))
    if as_on_date:
        date_str = _format_date_dmy(as_on_date)
        if npa:
            line3 = f'Progressive  Balance As On Date {date_str} and NPA'
        else:
            line3 = f'Progressive Balance As On Date {date_str}'
    else:
        line3 = f'Reg. No: {tenant.registration_no}' if tenant.registration_no else ''
    return [name, addr, line3]


def _write_society_header(ws, society_lines):
    for i, line in enumerate(society_lines):
        ws.cell(row=i + 1, column=1, value=line).font = HEADER_FONT
        ws.cell(row=i + 1, column=1).alignment = Alignment(horizontal='center')


def _write_subsidiary_sheet(ws, title, gl_code, items, total, count, society_lines, as_on_date):
    _write_society_header(ws, society_lines)
    ws.cell(row=4, column=1, value=f'{title}<>{gl_code}').font = TITLE_FONT
    ws.cell(row=5, column=1, value=f'Date : {_format_date_dmy(as_on_date)}').font = DATA_FONT

    for col_idx, header in enumerate(['AcNumber', 'Name', 'Balance'], 1):
        cell = ws.cell(row=6, column=col_idx, value=header)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER

    for row_idx, item in enumerate(items, 7):
        ws.cell(row=row_idx, column=1, value=item['account_no']).font = DATA_FONT
        ws.cell(row=row_idx, column=2, value=item['member']).font = DATA_FONT
        c = ws.cell(row=row_idx, column=3, value=float(item['balance']))
        c.font = DATA_FONT
        c.number_format = '#,##0.00'

    total_row = 7 + len(items)
    ws.cell(row=total_row, column=1, value=f'A/c :{count}').font = TOTAL_FONT
    ws.cell(row=total_row, column=1).fill = TOTAL_FILL
    ws.cell(row=total_row, column=2, value='Total Balance').font = TOTAL_FONT
    ws.cell(row=total_row, column=2).fill = TOTAL_FILL
    c = ws.cell(row=total_row, column=3, value=float(total))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'

    ws.column_dimensions['A'].width = 15
    ws.column_dimensions['B'].width = 35
    ws.column_dimensions['C'].width = 18

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=3)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=3)
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=3)
    ws.merge_cells(start_row=4, start_column=1, end_row=4, end_column=3)
    ws.merge_cells(start_row=5, start_column=1, end_row=5, end_column=3)


def _write_npa_sheet(ws, loans, society_lines, title, gl_code):
    _write_society_header(ws, society_lines)
    ws.cell(row=4, column=1, value=f'{title}<>{gl_code}').font = TITLE_FONT

    for col_idx, header in enumerate(NPA_HEADERS, 1):
        cell = ws.cell(row=5, column=col_idx, value=header)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER

    cat_stats = {
        cat: {'count': 0, 'principal': Decimal('0'), 'provision': Decimal('0')} for cat, _, _ in NPA_SUMMARY_ORDER
    }

    for row_idx, loan in enumerate(loans, 6):
        ws.cell(row=row_idx, column=1, value=loan.loan_no).font = DATA_FONT
        ws.cell(row=row_idx, column=2, value=loan.member.name if loan.member_id else '').font = DATA_FONT

        sac_date = loan.sanction_date or loan.disbursed_date or loan.applied_date
        ws.cell(row=row_idx, column=3, value=sac_date).font = DATA_FONT
        ws.cell(row=row_idx, column=3).number_format = 'DD-MM-YYYY'

        sac_amount = loan.sanction_amount or loan.disbursed_amount or loan.approved_amount or Decimal('0')
        ws.cell(row=row_idx, column=4, value=float(sac_amount)).number_format = '#,##0.00'

        emi_count = loan.tenure_months if loan.tenure_months and loan.tenure_months > 0 else 0
        ws.cell(row=row_idx, column=5, value=emi_count).font = DATA_FONT
        ws.cell(row=row_idx, column=6, value=float(loan.emi_amount or 0)).number_format = '#,##0.00'
        ws.cell(row=row_idx, column=7, value=float(loan.outstanding_principal or 0)).number_format = '#,##0.00'
        ws.cell(row=row_idx, column=8, value=float(loan.outstanding_interest or 0)).number_format = '#,##0.00'
        ws.cell(row=row_idx, column=9, value=float(loan.bal_penal or 0)).number_format = '#,##0.00'
        ws.cell(row=row_idx, column=10, value=float(loan.bal_repayment or 0)).number_format = '#,##0.00'

        ws.cell(row=row_idx, column=11, value=loan.loan_expiry_date).font = DATA_FONT
        ws.cell(row=row_idx, column=11).number_format = 'DD-MM-YYYY'

        last_repay = getattr(loan, 'last_repay_date', None)
        ws.cell(row=row_idx, column=12, value=last_repay).font = DATA_FONT
        ws.cell(row=row_idx, column=12).number_format = 'DD-MM-YYYY'

        ws.cell(row=row_idx, column=13, value=loan.npa_date).font = DATA_FONT
        ws.cell(row=row_idx, column=13).number_format = 'DD-MM-YYYY'

        npa_months = (loan.overdue_days or 0) // 30
        ws.cell(row=row_idx, column=14, value=npa_months).font = DATA_FONT
        ws.cell(row=row_idx, column=15, value=float(loan.npa_provision_percent or 0)).number_format = '#,##0.00'
        ws.cell(row=row_idx, column=16, value=float(loan.npa_provision_amount or 0)).number_format = '#,##0.00'

        npa_cat = loan.npa_category or 'standard'
        npa_display = NPA_CATEGORY_DISPLAY.get(npa_cat, 'Standard Asset')
        ws.cell(row=row_idx, column=17, value=npa_display).font = DATA_FONT

        if npa_cat in cat_stats:
            cat_stats[npa_cat]['count'] += 1
            cat_stats[npa_cat]['principal'] += loan.outstanding_principal or Decimal('0')
            cat_stats[npa_cat]['provision'] += loan.npa_provision_amount or Decimal('0')

    summary_start = 6 + len(loans) + 2
    summary_headers = ['Sr No', 'NPA Type', 'No of AC', 'Principle Balance', 'Provision %', 'Provision Amount']
    for ci, sh in enumerate(summary_headers, 1):
        cell = ws.cell(row=summary_start, column=ci, value=sh)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER

    total_count = 0
    total_principal = Decimal('0')
    total_provision = Decimal('0')
    for sr_no, (cat_key, cat_label, prov_pct) in enumerate(NPA_SUMMARY_ORDER, 1):
        r = summary_start + sr_no
        stats = cat_stats[cat_key]
        ws.cell(row=r, column=1, value=sr_no).font = DATA_FONT
        ws.cell(row=r, column=2, value=cat_label).font = DATA_FONT
        ws.cell(row=r, column=3, value=stats['count']).font = DATA_FONT
        c = ws.cell(row=r, column=4, value=float(stats['principal']))
        c.font = DATA_FONT
        c.number_format = '#,##0.00'
        ws.cell(row=r, column=5, value=prov_pct).font = DATA_FONT
        c = ws.cell(row=r, column=6, value=float(stats['provision']))
        c.font = DATA_FONT
        c.number_format = '#,##0.00'
        total_count += stats['count']
        total_principal += stats['principal']
        total_provision += stats['provision']

    total_r = summary_start + 7
    ws.cell(row=total_r, column=1, value='').font = TOTAL_FONT
    ws.cell(row=total_r, column=2, value='Total').font = TOTAL_FONT
    ws.cell(row=total_r, column=2).fill = TOTAL_FILL
    ws.cell(row=total_r, column=3, value=total_count).font = TOTAL_FONT
    ws.cell(row=total_r, column=3).fill = TOTAL_FILL
    c = ws.cell(row=total_r, column=4, value=float(total_principal))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'
    ws.cell(row=total_r, column=5, value='').font = TOTAL_FONT
    ws.cell(row=total_r, column=5).fill = TOTAL_FILL
    c = ws.cell(row=total_r, column=6, value=float(total_provision))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'

    for col_idx in range(1, 18):
        ws.column_dimensions[get_column_letter(col_idx)].width = 14
    ws.column_dimensions['B'].width = 30


def _fy_dates_for_export(as_on_date):
    """Return (fy_start, as_on_date) as date objects for the FY containing as_on_date."""
    if isinstance(as_on_date, str):
        as_on_date = date.fromisoformat(as_on_date)
    from apps.dayend.models import FinancialYear

    fy = FinancialYear.objects.filter(
        start_date__lte=as_on_date,
        end_date__gte=as_on_date,
    ).first()
    if fy:
        return fy.start_date, as_on_date
    fy_start = date(as_on_date.year if as_on_date.month >= 4 else as_on_date.year - 1, 4, 1)
    return fy_start, as_on_date


def _prev_year_date(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d.replace(year=d.year - 1, day=28)


def _write_trial_balance_opb_sheet(ws, accounts, totals, society_lines, from_date, to_date):
    """TB_OPB sheet: Code, Name, Opening Dr/Cr, Period Dr/Cr, Closing Dr/Cr."""
    _write_society_header(ws, society_lines)
    ws.cell(row=4, column=1, value='TRIAL BALANCE (WITH OPENING)').font = TITLE_FONT
    ws.cell(row=5, column=1, value=f'From {from_date} To {to_date}').font = DATA_FONT

    headers = ['Code', 'Account Name', 'Opening Dr', 'Opening Cr', 'Period Dr', 'Period Cr', 'Closing Dr', 'Closing Cr']
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=7, column=col_idx, value=header)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER

    for row_idx, acct in enumerate(accounts, 8):
        ws.cell(row=row_idx, column=1, value=acct['code']).font = DATA_FONT
        ws.cell(row=row_idx, column=2, value=acct['name']).font = DATA_FONT
        for ci, key in enumerate(
            ['opening_debit', 'opening_credit', 'period_debit', 'period_credit', 'closing_debit', 'closing_credit'], 3
        ):
            c = ws.cell(row=row_idx, column=ci, value=float(acct[key]))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'

    total_row = 8 + len(accounts)
    ws.cell(row=total_row, column=1, value='').font = TOTAL_FONT
    ws.cell(row=total_row, column=2, value='TOTAL').font = TOTAL_FONT
    ws.cell(row=total_row, column=2).fill = TOTAL_FILL
    for ci, key in enumerate(
        ['opening_debit', 'opening_credit', 'period_debit', 'period_credit', 'closing_debit', 'closing_credit'], 3
    ):
        c = ws.cell(row=total_row, column=ci, value=float(totals[key]))
        c.font = TOTAL_FONT
        c.fill = TOTAL_FILL
        c.number_format = '#,##0.00'

    ws.column_dimensions['A'].width = 10
    ws.column_dimensions['B'].width = 40
    for col in 'CDEFGH':
        ws.column_dimensions[col].width = 16
    for r in range(1, 6):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)


def _write_trial_balance_sheet(ws, accounts, totals, society_lines, from_date, to_date):
    """TB sheet: Code, Name, Debit, Credit (closing only)."""
    _write_society_header(ws, society_lines)
    ws.cell(row=4, column=1, value='TRIAL BALANCE').font = TITLE_FONT
    ws.cell(row=5, column=1, value=f'From {from_date} To {to_date}').font = DATA_FONT

    headers = ['Code', 'Account Name', 'Debit', 'Credit']
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=7, column=col_idx, value=header)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER

    for row_idx, acct in enumerate(accounts, 8):
        ws.cell(row=row_idx, column=1, value=acct['code']).font = DATA_FONT
        ws.cell(row=row_idx, column=2, value=acct['name']).font = DATA_FONT
        c = ws.cell(row=row_idx, column=3, value=float(acct['closing_debit']))
        c.font = DATA_FONT
        c.number_format = '#,##0.00'
        c = ws.cell(row=row_idx, column=4, value=float(acct['closing_credit']))
        c.font = DATA_FONT
        c.number_format = '#,##0.00'

    total_row = 8 + len(accounts)
    ws.cell(row=total_row, column=2, value='TOTAL').font = TOTAL_FONT
    ws.cell(row=total_row, column=2).fill = TOTAL_FILL
    c = ws.cell(row=total_row, column=3, value=float(totals['closing_debit']))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'
    c = ws.cell(row=total_row, column=4, value=float(totals['closing_credit']))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'

    ws.column_dimensions['A'].width = 10
    ws.column_dimensions['B'].width = 40
    ws.column_dimensions['C'].width = 16
    ws.column_dimensions['D'].width = 16
    for r in range(1, 6):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)


def _write_pl_sheet(
    ws,
    income_groups,
    expense_groups,
    total_income,
    total_expense,
    prev_total_income,
    prev_total_expense,
    net_profit,
    prev_net_profit,
    society_lines,
    from_date,
    to_date,
    prev_from,
    prev_to,
):
    """PL sheet: Expenses left, Income right — side by side with current and previous year."""
    _write_society_header(ws, society_lines)
    ws.cell(row=4, column=1, value='PROFIT & LOSS ACCOUNT').font = TITLE_FONT
    ws.cell(row=5, column=1, value=f'From {from_date} To {to_date}').font = DATA_FONT

    # Left: Expenditure headers (cols 1-3)
    exp_headers = ['Expenditure', f'Current ({from_date} to {to_date})', f'Previous ({prev_from} to {prev_to})']
    # Right: Income headers (cols 4-6)
    inc_headers = ['Income', f'Current ({from_date} to {to_date})', f'Previous ({prev_from} to {prev_to})']

    row = 7
    for ci, h in enumerate(exp_headers, 1):
        cell = ws.cell(row=row, column=ci, value=h)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER
    for ci, h in enumerate(inc_headers, 4):
        cell = ws.cell(row=row, column=ci, value=h)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER

    exp_row = 8
    for grp in expense_groups:
        ws.cell(row=exp_row, column=1, value=grp['name']).font = TITLE_FONT
        exp_row += 1
        for item in grp['items']:
            ws.cell(row=exp_row, column=1, value=f'  {item["name"]}').font = DATA_FONT
            c = ws.cell(row=exp_row, column=2, value=float(item['current_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            c = ws.cell(row=exp_row, column=3, value=float(item['prev_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            exp_row += 1
        ws.cell(row=exp_row, column=1, value=f'Sub-Total: {grp["name"]}').font = TOTAL_FONT
        c = ws.cell(row=exp_row, column=2, value=float(grp['current_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        c = ws.cell(row=exp_row, column=3, value=float(grp['prev_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        exp_row += 1

    inc_row = 8
    for grp in income_groups:
        ws.cell(row=inc_row, column=4, value=grp['name']).font = TITLE_FONT
        inc_row += 1
        for item in grp['items']:
            ws.cell(row=inc_row, column=4, value=f'  {item["name"]}').font = DATA_FONT
            c = ws.cell(row=inc_row, column=5, value=float(item['current_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            c = ws.cell(row=inc_row, column=6, value=float(item['prev_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            inc_row += 1
        ws.cell(row=inc_row, column=4, value=f'Sub-Total: {grp["name"]}').font = TOTAL_FONT
        c = ws.cell(row=inc_row, column=5, value=float(grp['current_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        c = ws.cell(row=inc_row, column=6, value=float(grp['prev_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        inc_row += 1

    bottom = max(exp_row, inc_row) + 1
    # Total Expenditure
    ws.cell(row=bottom, column=1, value='Total Expenditure').font = TOTAL_FONT
    ws.cell(row=bottom, column=1).fill = TOTAL_FILL
    c = ws.cell(row=bottom, column=2, value=float(total_expense))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'
    c = ws.cell(row=bottom, column=3, value=float(prev_total_expense))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'
    # Total Income
    ws.cell(row=bottom, column=4, value='Total Income').font = TOTAL_FONT
    ws.cell(row=bottom, column=4).fill = TOTAL_FILL
    c = ws.cell(row=bottom, column=5, value=float(total_income))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'
    c = ws.cell(row=bottom, column=6, value=float(prev_total_income))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'

    # Net Profit row
    bottom += 1
    ws.cell(row=bottom, column=1, value='Net Profit / (Loss)').font = TOTAL_FONT
    ws.cell(row=bottom, column=1).fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
    c = ws.cell(row=bottom, column=2, value=float(net_profit))
    c.font = TOTAL_FONT
    c.fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
    c.number_format = '#,##0.00'
    c = ws.cell(row=bottom, column=3, value=float(prev_net_profit))
    c.font = TOTAL_FONT
    c.fill = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')
    c.number_format = '#,##0.00'

    ws.column_dimensions['A'].width = 35
    ws.column_dimensions['B'].width = 18
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 35
    ws.column_dimensions['E'].width = 18
    ws.column_dimensions['F'].width = 18
    for r in range(1, 6):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)


def _write_balance_sheet_sheet(
    ws,
    liability_groups,
    asset_groups,
    total_liability,
    total_asset,
    prev_total_liability,
    prev_total_asset,
    net_profit,
    prev_net_profit,
    society_lines,
    as_on_date,
    prev_year_date,
):
    """Balance_Sheet sheet: Liabilities left, Assets right — side by side."""
    _write_society_header(ws, society_lines)
    ws.cell(row=4, column=1, value='BALANCE SHEET').font = TITLE_FONT
    ws.cell(row=5, column=1, value=f'As on {as_on_date}').font = DATA_FONT

    liab_headers = ['Liabilities & Equity', f'Current ({as_on_date})', f'Previous ({prev_year_date})']
    asset_headers = ['Assets', f'Current ({as_on_date})', f'Previous ({prev_year_date})']

    row = 7
    for ci, h in enumerate(liab_headers, 1):
        cell = ws.cell(row=row, column=ci, value=h)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER
    for ci, h in enumerate(asset_headers, 4):
        cell = ws.cell(row=row, column=ci, value=h)
        cell.font = TITLE_FONT
        cell.fill = HEADER_FILL
        cell.border = THIN_BORDER

    liab_row = 8
    for grp in liability_groups:
        ws.cell(row=liab_row, column=1, value=grp['name']).font = TITLE_FONT
        liab_row += 1
        for item in grp['items']:
            ws.cell(row=liab_row, column=1, value=f'  {item["name"]}').font = DATA_FONT
            c = ws.cell(row=liab_row, column=2, value=float(item['current_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            c = ws.cell(row=liab_row, column=3, value=float(item['prev_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            liab_row += 1
        ws.cell(row=liab_row, column=1, value=f'Sub-Total: {grp["name"]}').font = TOTAL_FONT
        c = ws.cell(row=liab_row, column=2, value=float(grp['current_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        c = ws.cell(row=liab_row, column=3, value=float(grp['prev_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        liab_row += 1

    asset_row = 8
    for grp in asset_groups:
        ws.cell(row=asset_row, column=4, value=grp['name']).font = TITLE_FONT
        asset_row += 1
        for item in grp['items']:
            ws.cell(row=asset_row, column=4, value=f'  {item["name"]}').font = DATA_FONT
            c = ws.cell(row=asset_row, column=5, value=float(item['current_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            c = ws.cell(row=asset_row, column=6, value=float(item['prev_amount']))
            c.font = DATA_FONT
            c.number_format = '#,##0.00'
            asset_row += 1
        ws.cell(row=asset_row, column=4, value=f'Sub-Total: {grp["name"]}').font = TOTAL_FONT
        c = ws.cell(row=asset_row, column=5, value=float(grp['current_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        c = ws.cell(row=asset_row, column=6, value=float(grp['prev_total']))
        c.font = TOTAL_FONT
        c.number_format = '#,##0.00'
        asset_row += 1

    bottom = max(liab_row, asset_row) + 1
    ws.cell(row=bottom, column=1, value='Total Liabilities & Equity').font = TOTAL_FONT
    ws.cell(row=bottom, column=1).fill = TOTAL_FILL
    c = ws.cell(row=bottom, column=2, value=float(total_liability))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'
    c = ws.cell(row=bottom, column=3, value=float(prev_total_liability))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'

    ws.cell(row=bottom, column=4, value='Total Assets').font = TOTAL_FONT
    ws.cell(row=bottom, column=4).fill = TOTAL_FILL
    c = ws.cell(row=bottom, column=5, value=float(total_asset))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'
    c = ws.cell(row=bottom, column=6, value=float(prev_total_asset))
    c.font = TOTAL_FONT
    c.fill = TOTAL_FILL
    c.number_format = '#,##0.00'

    bottom += 1
    diff = total_asset - total_liability
    ws.cell(row=bottom, column=1, value='Difference (Asset - Liability)').font = TOTAL_FONT
    c = ws.cell(row=bottom, column=2, value=float(diff))
    c.font = TOTAL_FONT
    c.number_format = '#,##0.00'

    ws.column_dimensions['A'].width = 35
    ws.column_dimensions['B'].width = 18
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 35
    ws.column_dimensions['E'].width = 18
    ws.column_dimensions['F'].width = 18
    for r in range(1, 6):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)


def _fetch_subsidiary_items(ledger_type, branch=None):
    items = []
    total = Decimal('0')
    count = 0

    if ledger_type in ('savings', 'current', 'security', 'director_security'):
        from apps.savings.models import SavingsAccount

        qs = (
            SavingsAccount.objects.filter(account_type=ledger_type, status='active')
            .select_related('member')
            .order_by('account_no')
        )
        if branch:
            qs = qs.filter(branch=branch)
        for acct in qs:
            items.append(
                {
                    'account_no': acct.account_no,
                    'member': acct.member.name,
                    'member_no': acct.member.member_no,
                    'balance': acct.current_balance,
                }
            )
            total += acct.current_balance
            count += 1

    elif ledger_type == 'fixed_deposit':
        from apps.deposits.models import FixedDeposit

        qs = FixedDeposit.objects.filter(status='active').select_related('member').order_by('fd_no')
        if branch:
            qs = qs.filter(branch=branch)
        for fd in qs:
            items.append(
                {
                    'account_no': fd.fd_no,
                    'member': fd.member.name,
                    'member_no': fd.member.member_no,
                    'balance': fd.deposit_amount,
                }
            )
            total += fd.deposit_amount
            count += 1

    elif ledger_type == 'recurring_deposit':
        from apps.deposits.models import RecurringDeposit

        qs = RecurringDeposit.objects.filter(status='active').select_related('member').order_by('rd_no')
        if branch:
            qs = qs.filter(branch=branch)
        for rd in qs:
            paid = rd.installments.filter(status='paid').aggregate(t=Sum('paid_amount'))['t'] or Decimal('0')
            items.append(
                {
                    'account_no': rd.rd_no,
                    'member': rd.member.name,
                    'member_no': rd.member.member_no,
                    'balance': paid,
                }
            )
            total += paid
            count += 1

    elif ledger_type == 'pigmmy':
        from apps.agents.models import PigmmyAccount

        qs = PigmmyAccount.objects.filter(status='active').select_related('member').order_by('account_no')
        if branch:
            qs = qs.filter(branch=branch)
        for pa in qs:
            items.append(
                {
                    'account_no': pa.account_no,
                    'member': pa.member.name,
                    'member_no': pa.member.member_no,
                    'balance': pa.current_balance,
                }
            )
            total += pa.current_balance
            count += 1

    elif ledger_type == 'share_capital':
        from apps.shares.models import ShareHolding

        qs = ShareHolding.objects.filter(status='active').select_related('member').order_by('member__member_no')
        if branch:
            qs = qs.filter(branch=branch)
        for sh in qs:
            items.append(
                {
                    'account_no': sh.certificate_no or str(sh.member.member_no),
                    'member': sh.member.name,
                    'member_no': sh.member.member_no,
                    'balance': sh.total_amount,
                }
            )
            total += sh.total_amount
            count += 1

    elif ledger_type == 'agent_security':
        from apps.agents.models import Agent

        qs = Agent.objects.filter(status='active').select_related('member').order_by('agent_code')
        if branch:
            qs = qs.filter(branch=branch)
        for agent in qs:
            items.append(
                {
                    'account_no': agent.agent_code,
                    'member': agent.member.name,
                    'member_no': agent.member.member_no,
                    'balance': agent.security_deposit_amount,
                }
            )
            total += agent.security_deposit_amount
            count += 1

    else:
        from apps.loans.models import LoanAccount

        loan_type_map = {
            'regular_loan': {'loan_product__loan_category': 'regular'},
            'emergency_loan': {'loan_product__loan_category': 'emergency'},
            'mortgage_loan': {'loan_product__mortgage_type': 'property'},
            'fd_loan': {'loan_product__mortgage_type': 'fixed_deposit'},
            'pigmmy_loan': {'loan_product__mortgage_type': 'pigmmy'},
            'rd_loan': {'loan_product__mortgage_type': 'recurring_deposit'},
        }
        filters = loan_type_map.get(ledger_type, {})
        qs = (
            LoanAccount.objects.filter(status__in=['disbursed', 'npa'], **filters)
            .select_related('member', 'loan_product')
            .order_by('loan_no')
        )
        if branch:
            qs = qs.filter(branch=branch)
        for loan in qs:
            items.append(
                {
                    'account_no': loan.loan_no,
                    'member': loan.member.name,
                    'member_no': loan.member.member_no,
                    'balance': loan.outstanding_principal,
                }
            )
            total += loan.outstanding_principal
            count += 1

    return items, total, count


def _fetch_npa_loans(loan_category, mortgage_type, branch=None):
    from apps.loans.models import LoanAccount

    filters = {'loan_product__loan_category': loan_category}
    if mortgage_type != 'none':
        filters['loan_product__mortgage_type'] = mortgage_type
    qs = (
        LoanAccount.objects.filter(status__in=['disbursed', 'npa'], **filters)
        .select_related('member', 'loan_product')
        .order_by('loan_no')
    )
    if branch:
        qs = qs.filter(branch=branch)
    return list(qs)


def export_subsidiary_xlsx(request, ledger_type, as_on_date=None):
    """Export a single subsidiary ledger in legacy format."""
    if not as_on_date:
        as_on_date = date.today().isoformat()

    branch = None if request.user.can_access_all_branches else request.current_branch
    society_lines = _get_society_header(request, as_on_date)

    type_info = {t[0]: (t[1], t[2]) for t in SUBSIDIARY_TYPES}
    title, gl_code = type_info.get(ledger_type, (ledger_type.upper(), '000'))

    items, total, count = _fetch_subsidiary_items(ledger_type, branch)

    aod = date.fromisoformat(as_on_date) if isinstance(as_on_date, str) else as_on_date
    year_suffix = str(aod.year)

    wb = Workbook()
    ws = wb.active
    ws.title = (title.replace(' ', '_').replace('/', '_') + year_suffix)[:31]
    _write_subsidiary_sheet(ws, title, gl_code, items, total, count, society_lines, as_on_date)

    return _xlsx_response(wb, f'subsidiary_{ledger_type}_{as_on_date}.xlsx')


def export_npa_xlsx(request, as_on_date=None):
    """Export NPA report in legacy format with per-loan-type sheets."""
    if not as_on_date:
        as_on_date = date.today().isoformat()

    branch = None if request.user.can_access_all_branches else request.current_branch
    society_lines = _get_society_header(request, as_on_date, npa=True)

    wb = Workbook()
    if 'Sheet' in wb.sheetnames:
        del wb['Sheet']

    for loan_cat, mort_type, sheet_name, title, gl_code in NPA_LOAN_TYPES:
        loans = _fetch_npa_loans(loan_cat, mort_type, branch)
        if not loans:
            continue
        ws = wb.create_sheet(title=sheet_name[:31])
        _write_npa_sheet(ws, loans, society_lines, title, gl_code)

    if not wb.sheetnames:
        ws = wb.create_sheet(title='No NPA Data')
        ws.cell(row=1, column=1, value='No NPA loans found')

    return _xlsx_response(wb, f'npa_report_{as_on_date}.xlsx')


def _compute_financial_data(as_on_date_str, branch):
    """Compute TB, P&L, and BS data for the full export."""
    from apps.accounting.models import ChartOfAccounts, JournalLine
    from apps.accounting.services import get_trial_balance

    aod = date.fromisoformat(as_on_date_str) if isinstance(as_on_date_str, str) else as_on_date_str
    fy_start, _ = _fy_dates_for_export(aod)
    prev_aod = _prev_year_date(aod)
    prev_fy_start = _prev_year_date(fy_start)

    tb_result = get_trial_balance(from_date=fy_start.isoformat(), to_date=as_on_date_str, branch=branch)

    # P&L data
    pl_heads = list(
        ChartOfAccounts.objects.filter(
            account_group__in=['income', 'expense'],
            allow_transactions=True,
            is_active=True,
        ).select_related('parent')
    )

    base_filter = Q(
        journal_entry__is_reversed=False,
        journal_entry__is_posted=True,
        gl_account__in=pl_heads,
    )
    if branch:
        base_filter &= Q(journal_entry__branch=branch)

    def _pl_balances(f_date, t_date):
        pre_aggs = (
            JournalLine.objects.filter(base_filter, journal_entry__entry_date__lt=f_date)
            .values('gl_account_id')
            .annotate(dr=Sum('debit_amount'), cr=Sum('credit_amount'))
        )
        pre_map = {row['gl_account_id']: row for row in pre_aggs}
        period_aggs = (
            JournalLine.objects.filter(
                base_filter,
                journal_entry__entry_date__gte=f_date,
                journal_entry__entry_date__lte=t_date,
            )
            .values('gl_account_id')
            .annotate(dr=Sum('debit_amount'), cr=Sum('credit_amount'))
        )
        period_map = {row['gl_account_id']: row for row in period_aggs}
        balances = {}
        for head in pl_heads:
            ob = head.opening_balance or 0
            pre = pre_map.get(head.pk, {})
            prd = period_map.get(head.pk, {})
            if head.account_group == 'income':
                ob += (pre.get('cr') or 0) - (pre.get('dr') or 0)
                period = (prd.get('cr') or 0) - (prd.get('dr') or 0)
            else:
                ob += (pre.get('dr') or 0) - (pre.get('cr') or 0)
                period = (prd.get('dr') or 0) - (prd.get('cr') or 0)
            balances[head.pk] = ob + period
        return balances

    from apps.reports.views import _aggregate_journal_lines, _build_groups, _compute_head_balances

    cur_pl_bals = _pl_balances(fy_start.isoformat(), as_on_date_str)
    prev_pl_bals = _pl_balances(prev_fy_start.isoformat(), prev_aod.isoformat())

    income_groups, total_income, prev_total_income = _build_groups(
        pl_heads, cur_pl_bals, prev_pl_bals, lambda h: h.account_group == 'income'
    )
    expense_groups, total_expense, prev_total_expense = _build_groups(
        pl_heads, cur_pl_bals, prev_pl_bals, lambda h: h.account_group == 'expense'
    )
    net_profit = total_income - total_expense
    prev_net_profit = prev_total_income - prev_total_expense

    # BS data
    all_heads = list(
        ChartOfAccounts.objects.filter(
            account_group__in=['asset', 'liability', 'equity', 'income', 'expense'],
            allow_transactions=True,
            is_active=True,
        ).select_related('parent')
    )

    cur_agg = _aggregate_journal_lines(all_heads, as_on_date_str, branch)
    prev_agg = _aggregate_journal_lines(all_heads, prev_aod.isoformat(), branch)
    cur_bals = _compute_head_balances(all_heads, cur_agg)
    prev_bals = _compute_head_balances(all_heads, prev_agg)

    liability_groups, total_liability, prev_total_liability = _build_groups(
        all_heads, cur_bals, prev_bals, lambda h: h.account_group in ('liability', 'equity')
    )
    asset_groups, total_asset, prev_total_asset = _build_groups(
        all_heads, cur_bals, prev_bals, lambda h: h.account_group == 'asset'
    )

    if net_profit != 0 or prev_net_profit != 0:
        liability_groups.append(
            {
                'name': 'Profit & Loss',
                'items': [
                    {
                        'name': 'Net Profit / (Loss)',
                        'code': '—',
                        'current_amount': net_profit,
                        'prev_amount': prev_net_profit,
                    }
                ],
                'current_total': net_profit,
                'prev_total': prev_net_profit,
            }
        )
        total_liability += net_profit
        prev_total_liability += prev_net_profit

    return {
        'tb': tb_result,
        'fy_start': fy_start.isoformat(),
        'income_groups': income_groups,
        'expense_groups': expense_groups,
        'total_income': total_income,
        'total_expense': total_expense,
        'prev_total_income': prev_total_income,
        'prev_total_expense': prev_total_expense,
        'net_profit': net_profit,
        'prev_net_profit': prev_net_profit,
        'prev_fy_start': prev_fy_start.isoformat(),
        'prev_aod': prev_aod.isoformat(),
        'liability_groups': liability_groups,
        'asset_groups': asset_groups,
        'total_liability': total_liability,
        'total_asset': total_asset,
        'prev_total_liability': prev_total_liability,
        'prev_total_asset': prev_total_asset,
    }


def export_full_balance_sheet_xlsx(request, as_on_date=None):
    """Export complete balance sheet: TB, P&L, BS + all subsidiary ledgers + NPA sheets."""
    if not as_on_date:
        as_on_date = date.today().isoformat()

    aod = date.fromisoformat(as_on_date) if isinstance(as_on_date, str) else as_on_date
    year_suffix = str(aod.year)

    branch = None if request.user.can_access_all_branches else request.current_branch
    tb_society = _get_society_header(request)
    sub_society = _get_society_header(request, as_on_date)
    npa_society = _get_society_header(request, as_on_date, npa=True)

    wb = Workbook()
    if 'Sheet' in wb.sheetnames:
        del wb['Sheet']

    fin = _compute_financial_data(as_on_date, branch)
    tb = fin['tb']

    ws = wb.create_sheet(title='TB_OPB')
    _write_trial_balance_opb_sheet(
        ws,
        tb['accounts'],
        tb['totals'],
        tb_society,
        fin['fy_start'],
        as_on_date,
    )

    ws = wb.create_sheet(title='TB')
    _write_trial_balance_sheet(
        ws,
        tb['accounts'],
        tb['totals'],
        tb_society,
        fin['fy_start'],
        as_on_date,
    )

    ws = wb.create_sheet(title='PL')
    _write_pl_sheet(
        ws,
        fin['income_groups'],
        fin['expense_groups'],
        fin['total_income'],
        fin['total_expense'],
        fin['prev_total_income'],
        fin['prev_total_expense'],
        fin['net_profit'],
        fin['prev_net_profit'],
        tb_society,
        fin['fy_start'],
        as_on_date,
        fin['prev_fy_start'],
        fin['prev_aod'],
    )

    ws = wb.create_sheet(title='Balance_Sheet')
    _write_balance_sheet_sheet(
        ws,
        fin['liability_groups'],
        fin['asset_groups'],
        fin['total_liability'],
        fin['total_asset'],
        fin['prev_total_liability'],
        fin['prev_total_asset'],
        fin['net_profit'],
        fin['prev_net_profit'],
        tb_society,
        as_on_date,
        fin['prev_aod'],
    )

    sheet_name_map = {
        'share_capital': 'Share_Capital',
        'savings': 'Saving_Deposit',
        'fixed_deposit': 'FixedDeposit',
        'pigmmy': 'DailyDeposit',
        'recurring_deposit': 'RECURRING_DEPOSIT',
        'agent_security': 'AgentSecurityDeposit',
        'director_security': 'DIRECTOR_SECURITY_DEPOSIT',
        'regular_loan': 'RegularLoan',
        'emergency_loan': 'EmgLoan',
        'fd_loan': 'LoanagainstFD',
        'pigmmy_loan': 'LoanagainstPigmmy',
        'rd_loan': 'lOANAGAINSTRD',
        'mortgage_loan': 'PropertyMorgageLoan',
    }

    for ledger_type, title, gl_code in SUBSIDIARY_TYPES:
        items, total, count = _fetch_subsidiary_items(ledger_type, branch)
        if not items:
            continue
        sn = (sheet_name_map.get(ledger_type, ledger_type) + year_suffix)[:31]
        ws = wb.create_sheet(title=sn)
        _write_subsidiary_sheet(ws, title, gl_code, items, total, count, sub_society, as_on_date)

    for loan_cat, mort_type, sheet_name, title, gl_code in NPA_LOAN_TYPES:
        loans = _fetch_npa_loans(loan_cat, mort_type, branch)
        if not loans:
            continue
        ws = wb.create_sheet(title=sheet_name[:31])
        _write_npa_sheet(ws, loans, npa_society, title, gl_code)

    if not wb.sheetnames:
        ws = wb.create_sheet(title='Empty')
        ws.cell(row=1, column=1, value='No data found')

    return _xlsx_response(wb, f'Balance_Sheet_{as_on_date}.xlsx')


def _xlsx_response(wb, filename):
    from django.http import HttpResponse

    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response
