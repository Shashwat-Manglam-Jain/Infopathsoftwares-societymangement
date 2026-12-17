from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Avg, Count, F, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.shortcuts import render

from apps.accounts.permissions import auditor_or_above

D0 = Decimal('0')
D100 = Decimal('100')
TWO = Decimal('0.01')

TOOLS = [
    (1, 'Share Capital & Dividend'),
    (2, 'Savings & RD Interest Payable'),
    (3, 'FD Maturity & Interest Payable'),
    (4, 'Loan EMI Schedule & Loan Book'),
    (5, 'Interest Spread: Loans vs Deposits'),
    (6, 'Overdue Buckets & Provision'),
    (7, 'Collection Agent Commission'),
    (8, 'Liquidity Reserve Check'),
    (9, 'Branch Running Cost'),
    (10, 'Cost per Member'),
    (11, 'Loan Against Deposit Limit'),
    (12, 'Monthly Surplus'),
    (13, 'Break-even Loan Book'),
    (14, 'A4 Member Statement'),
    (15, 'Summary Dashboard'),
]

TOOL_FN = {}


def _d(val, places=TWO):
    if val is None:
        return D0
    return Decimal(str(val)).quantize(places, rounding=ROUND_HALF_UP)


def _pct(num, den):
    if not den:
        return D0
    return _d(Decimal(str(num)) / Decimal(str(den)) * D100)


def _safe_div(a, b):
    if not b:
        return D0
    return _d(Decimal(str(a)) / Decimal(str(b)))


def _fy_start():
    today = date.today()
    return date(today.year if today.month >= 4 else today.year - 1, 4, 1)


# ── Tool 01: Share Capital & Dividend ────────────────────────────
def _tool_01(request):
    from apps.shares.models import ShareConfig, ShareHolding

    dividend_pct = Decimal(request.GET.get('dividend_pct', '10'))

    config = ShareConfig.objects.filter(is_active=True).first()
    face_value = config.face_value_per_share if config else Decimal('10')

    cats = {'A': 'Category A', 'B': 'Category B', 'C': 'Category C', 'D': 'Category D'}
    rows = []
    total_members = 0
    total_shares = 0
    total_capital = D0

    for code, label in cats.items():
        agg = ShareHolding.objects.filter(status='active', member__category=code).aggregate(
            members=Count('member', distinct=True),
            shares=Coalesce(Sum('share_count'), 0),
            capital=Coalesce(Sum('total_amount'), D0),
        )
        m, s, c = agg['members'], agg['shares'], agg['capital']
        if m == 0:
            continue
        avg_shares = _safe_div(s, m)
        div_amt = _d(c * dividend_pct / D100)
        rows.append(
            {
                'group': label,
                'members': m,
                'shares_each': avg_shares,
                'share_capital': c,
                'dividend': div_amt,
            }
        )
        total_members += m
        total_shares += s
        total_capital += c

    dividend_pool = _d(total_capital * dividend_pct / D100)

    scenarios = []
    for pct in [5, 8, 10, 12, 15]:
        scenarios.append(
            {
                'rate': pct,
                'pool': _d(total_capital * Decimal(pct) / D100),
                'per_member': _d(total_capital * Decimal(pct) / D100 / max(total_members, 1)),
            }
        )

    return {
        'tiles': [
            {'label': 'Total Members', 'value': total_members, 'color': 'blue'},
            {'label': 'Total Shares', 'value': total_shares, 'color': 'indigo'},
            {'label': 'Share Capital', 'value': f'₹{total_capital:,.0f}', 'color': 'green'},
            {'label': 'Face Value', 'value': f'₹{face_value:,.0f}', 'color': 'gray'},
            {'label': 'Dividend Rate', 'value': f'{dividend_pct}%', 'color': 'amber'},
            {'label': 'Dividend Pool', 'value': f'₹{dividend_pool:,.0f}', 'color': 'teal'},
        ],
        'table': {
            'headers': ['Group', 'Members', 'Shares Each', 'Share Capital', 'Dividend'],
            'rows': rows,
            'totals': {
                'members': total_members,
                'shares_each': _safe_div(total_shares, total_members),
                'share_capital': total_capital,
                'dividend': dividend_pool,
            },
        },
        'scenarios': {
            'title': 'What If — Dividend Rate Changes?',
            'headers': ['Dividend %', 'Dividend Pool', 'Per Member'],
            'rows': scenarios,
        },
        'insights': [
            f'Share capital stands at ₹{total_capital:,.0f} across {total_members} members.',
            f'At {dividend_pct}% dividend, the payout is ₹{_safe_div(dividend_pool, total_members):,.0f} per member on average.',
            f'Each share has a face value of ₹{face_value:,.0f}.',
        ],
        'inputs': [
            {
                'name': 'dividend_pct',
                'label': 'Dividend Rate (%)',
                'value': dividend_pct,
                'type': 'number',
                'step': '0.5',
                'min': '0',
                'max': '25',
            },
        ],
    }


TOOL_FN[1] = _tool_01


# ── Tool 02: Savings & RD Interest ───────────────────────────────
def _tool_02(request):
    from apps.deposits.models import RecurringDeposit
    from apps.savings.models import SavingsAccount

    today = date.today()
    savings_rate_input = request.GET.get('savings_rate', '')

    sav = SavingsAccount.objects.filter(status='active').aggregate(
        balance=Coalesce(Sum('current_balance'), D0),
        avg_rate=Coalesce(Avg('interest_rate'), D0),
        count=Count('id'),
    )
    sav_balance = sav['balance']
    sav_rate = Decimal(savings_rate_input) if savings_rate_input else _d(sav['avg_rate'])
    sav_interest_yr = _d(sav_balance * sav_rate / D100)

    rds = (
        RecurringDeposit.objects.filter(status='active')
        .values(
            scheme=F('rd_product__name'),
        )
        .annotate(
            accounts=Count('id'),
            avg_instalment=Avg('monthly_installment'),
            avg_tenure=Avg('tenure_months'),
            avg_rate=Avg('interest_rate'),
        )
        .order_by('scheme')
    )

    rd_rows = []
    total_rd_balance = D0
    total_rd_interest = D0

    for r in rds:
        scheme = r['scheme'] or 'Default RD'
        accts = r['accounts']
        instalment = _d(r['avg_instalment'])
        rate = _d(r['avg_rate'])

        per_rd = RecurringDeposit.objects.filter(status='active', rd_product__name=r['scheme'])
        rd_balance = D0
        rd_interest_total = D0
        total_months_paid = 0
        for rd in per_rd:
            months_paid = min(max((today - rd.start_date).days // 30, 0), rd.tenure_months)
            bal = rd.monthly_installment * months_paid
            interest = _d(bal * rd.interest_rate / D100 * Decimal(months_paid) / Decimal('12'))
            rd_balance += bal
            rd_interest_total += interest
            total_months_paid += months_paid

        avg_months_paid = total_months_paid // max(accts, 1)
        interest_per_month = _safe_div(rd_interest_total, max(avg_months_paid, 1))

        rd_rows.append(
            {
                'scheme': scheme,
                'accounts': accts,
                'instalment': instalment,
                'months_paid': avg_months_paid,
                'rate': rate,
                'rd_balance': _d(rd_balance),
                'interest_built': _d(rd_interest_total),
                'interest_month': interest_per_month,
            }
        )
        total_rd_balance += rd_balance
        total_rd_interest += rd_interest_total

    total_rd_balance = _d(total_rd_balance)
    total_rd_interest = _d(total_rd_interest)
    total_deposits = sav_balance + total_rd_balance
    total_interest_yr = sav_interest_yr + total_rd_interest

    scenarios = []
    for r in ['3', '4', '5', '6']:
        s_int = _d(sav_balance * Decimal(r) / D100)
        scenarios.append({'rate': f'{r}%', 'savings_interest': s_int, 'total': s_int + total_rd_interest})

    return {
        'tiles': [
            {'label': 'Savings Balance', 'value': f'₹{sav_balance:,.0f}', 'color': 'blue'},
            {'label': 'Savings Interest/Yr', 'value': f'₹{sav_interest_yr:,.0f}', 'color': 'teal'},
            {'label': 'RD Accounts', 'value': sum(r['accounts'] for r in rd_rows), 'color': 'indigo'},
            {'label': 'RD Balance', 'value': f'₹{total_rd_balance:,.0f}', 'color': 'green'},
            {'label': 'Total Deposits', 'value': f'₹{total_deposits:,.0f}', 'color': 'purple'},
            {'label': 'Total Interest/Yr', 'value': f'₹{total_interest_yr:,.0f}', 'color': 'amber'},
        ],
        'table': {
            'headers': [
                'Scheme',
                'Accounts',
                'Instalment',
                'Months Paid',
                '% a Year',
                'RD Balance',
                'Interest Built Up',
                'Interest/Month',
            ],
            'rows': rd_rows,
        },
        'scenarios': {
            'title': 'What If — Savings Rate Changes?',
            'headers': ['Savings Rate', 'Savings Interest/Yr', 'Total Interest/Yr'],
            'rows': scenarios,
        },
        'insights': [
            f'Total savings balance is ₹{sav_balance:,.0f} at {sav_rate}% average rate.',
            f'RD portfolio is ₹{total_rd_balance:,.0f} generating ₹{total_rd_interest:,.0f} in accrued interest.',
            f'Combined deposit interest cost is ₹{total_interest_yr:,.0f} per year.',
        ],
        'inputs': [
            {
                'name': 'savings_rate',
                'label': 'Savings Rate (% p.a.)',
                'value': sav_rate,
                'type': 'number',
                'step': '0.25',
                'min': '0',
                'max': '15',
            },
        ],
    }


TOOL_FN[2] = _tool_02


# ── Tool 03: FD Maturity & Interest ──────────────────────────────
def _tool_03(request):
    from apps.deposits.models import FixedDeposit

    today = date.today()
    soon_cutoff = today + timedelta(days=90)

    fds = FixedDeposit.objects.filter(status__in=['active', 'matured'])
    rate_groups = {}
    for fd in fds:
        rate_key = str(fd.interest_rate)
        if rate_key not in rate_groups:
            rate_groups[rate_key] = []
        rate_groups[rate_key].append(fd)

    rows = []
    total_fds = 0
    total_amount = D0
    total_maturity = D0
    matured_amount = D0
    soon_amount = D0

    for rate_key in sorted(rate_groups.keys(), key=lambda x: Decimal(x)):
        group = rate_groups[rate_key]
        count = len(group)
        amount = sum(fd.deposit_amount for fd in group)
        maturity_val = sum(fd.maturity_amount for fd in group)
        avg_tenure = Decimal(sum(fd.tenure_days for fd in group)) / count
        avg_months_left = Decimal(sum(max((fd.maturity_date - today).days, 0) for fd in group)) / (count * 30)
        interest_over_term = maturity_val - amount
        term_months = max(avg_tenure / Decimal('30'), Decimal('1'))
        interest_per_month = _d(interest_over_term / term_months)

        matured_in_group = sum(fd.deposit_amount for fd in group if fd.maturity_date < today)
        soon_in_group = sum(fd.deposit_amount for fd in group if today <= fd.maturity_date < soon_cutoff)

        if matured_in_group > 0:
            flag = 'Matured'
        elif soon_in_group > amount / 2:
            flag = 'Matures Soon'
        else:
            flag = 'Running'

        rows.append(
            {
                'band': f'{rate_key}%',
                'fds': count,
                'amount': _d(amount),
                'rate': Decimal(rate_key),
                'term_months': int(term_months),
                'months_left': int(avg_months_left),
                'maturity_value': _d(maturity_val),
                'interest_over_term': _d(interest_over_term),
                'interest_month': interest_per_month,
                'flag': flag,
            }
        )
        total_fds += count
        total_amount += amount
        total_maturity += maturity_val
        matured_amount += matured_in_group
        soon_amount += soon_in_group

    total_interest = total_maturity - total_amount
    avg_rate = D0
    if total_fds:
        avg_rate = _d(sum(Decimal(r) * len(g) for r, g in rate_groups.items()) / total_fds)
    interest_yr = _d(total_interest * 12 / max(sum(r['term_months'] for r in rows), 1)) if rows else D0

    return {
        'tiles': [
            {'label': 'Total FDs', 'value': total_fds, 'color': 'blue'},
            {'label': 'FD Amount', 'value': f'₹{_d(total_amount):,.0f}', 'color': 'green'},
            {'label': 'Avg Rate', 'value': f'{avg_rate}%', 'color': 'indigo'},
            {'label': 'Interest/Year', 'value': f'₹{interest_yr:,.0f}', 'color': 'teal'},
            {'label': 'Matured Amount', 'value': f'₹{_d(matured_amount):,.0f}', 'color': 'amber'},
            {'label': 'Soon Maturing', 'value': f'₹{_d(soon_amount):,.0f}', 'color': 'red'},
        ],
        'table': {
            'headers': [
                'Band',
                'FDs',
                'Amount',
                '% a Year',
                'Term Months',
                'Months Left',
                'Maturity Value',
                'Interest Over Term',
                'Interest/Month',
                'Flag',
            ],
            'rows': rows,
        },
        'scenarios': None,
        'insights': [
            f'FD portfolio is ₹{_d(total_amount):,.0f} across {total_fds} deposits at {avg_rate}% average.',
            f'₹{_d(matured_amount):,.0f} in FDs have matured and need renewal or payout.',
            f'₹{_d(soon_amount):,.0f} in FDs mature within the next 90 days.',
        ],
        'inputs': [],
    }


TOOL_FN[3] = _tool_03


# ── Tool 04: Loan EMI & Loan Book ────────────────────────────────
def _tool_04(request):
    from apps.loans.models import LoanAccount

    calc_amount = Decimal(request.GET.get('calc_amount', '100000'))
    calc_rate = Decimal(request.GET.get('calc_rate', '12'))
    calc_months = int(request.GET.get('calc_months', '24'))

    loans = LoanAccount.objects.filter(status='disbursed')
    by_product = (
        loans.values(
            type_name=F('loan_product__name'),
        )
        .annotate(
            count=Count('id'),
            avg_loan=Avg('disbursed_amount'),
            avg_rate=Avg('interest_rate'),
            avg_tenure=Avg('tenure_months'),
            loan_book=Sum('outstanding_principal'),
            avg_emi=Avg('emi_amount'),
        )
        .order_by('type_name')
    )

    rows = []
    total_loans = 0
    total_book = D0
    total_emi_month = D0
    total_interest_month = D0
    weighted_rate_sum = D0

    for p in by_product:
        count = p['count']
        avg_loan = _d(p['avg_loan'] or 0)
        rate = _d(p['avg_rate'] or 0)
        tenure = int(p['avg_tenure'] or 12)
        book = _d(p['loan_book'] or 0)
        emi_each = _d(p['avg_emi'] or 0)
        emis_month = _d(emi_each * count)
        interest_month = _d(book * rate / Decimal('1200'))

        rows.append(
            {
                'type': p['type_name'] or 'Default',
                'loans': count,
                'avg_loan': avg_loan,
                'rate': rate,
                'months': tenure,
                'loan_book': book,
                'emi_each': emi_each,
                'emis_month': emis_month,
                'interest_month': interest_month,
            }
        )
        total_loans += count
        total_book += book
        total_emi_month += emis_month
        total_interest_month += interest_month
        weighted_rate_sum += book * rate

    weighted_avg_rate = _safe_div(weighted_rate_sum, total_book)
    avg_loan_size = _safe_div(total_book, total_loans)

    # EMI Calculator
    r_m = calc_rate / Decimal('1200')
    if r_m > 0:
        factor = (1 + r_m) ** calc_months
        emi = _d(calc_amount * r_m * factor / (factor - 1))
    else:
        emi = _d(calc_amount / max(calc_months, 1))

    total_payment = emi * calc_months
    total_calc_interest = total_payment - calc_amount

    # 12-month amortization schedule
    schedule = []
    balance = calc_amount
    for m in range(1, min(calc_months + 1, 13)):
        int_part = _d(balance * r_m) if r_m > 0 else D0
        prin_part = emi - int_part
        balance = balance - prin_part
        if balance < 0:
            balance = D0
        schedule.append(
            {
                'month': m,
                'opening': _d(balance + prin_part),
                'interest': int_part,
                'principal': prin_part,
                'closing': _d(balance),
            }
        )

    return {
        'tiles': [
            {'label': 'Active Loans', 'value': total_loans, 'color': 'blue'},
            {'label': 'Loan Book', 'value': f'₹{total_book:,.0f}', 'color': 'green'},
            {'label': 'Avg Loan Size', 'value': f'₹{avg_loan_size:,.0f}', 'color': 'indigo'},
            {'label': 'Wtd Avg Rate', 'value': f'{weighted_avg_rate}%', 'color': 'purple'},
            {'label': 'Total EMI/Month', 'value': f'₹{total_emi_month:,.0f}', 'color': 'teal'},
            {'label': 'Interest/Month', 'value': f'₹{total_interest_month:,.0f}', 'color': 'amber'},
        ],
        'table': {
            'headers': [
                'Type',
                'Loans',
                'Avg Loan',
                '% a Year',
                'Months',
                'Loan Book',
                'EMI Each',
                'EMIs/Month',
                'Interest/Month',
            ],
            'rows': rows,
        },
        'calculator': {
            'emi': emi,
            'total_interest': _d(total_calc_interest),
            'total_payment': _d(total_payment),
            'schedule': schedule,
        },
        'scenarios': None,
        'insights': [
            f'Loan book is ₹{total_book:,.0f} across {total_loans} loans at {weighted_avg_rate}% weighted average rate.',
            f'Monthly EMI inflow is ₹{total_emi_month:,.0f}, of which ₹{total_interest_month:,.0f} is interest income.',
            f'Average loan size is ₹{avg_loan_size:,.0f}.',
        ],
        'inputs': [
            {
                'name': 'calc_amount',
                'label': 'Loan Amount (₹)',
                'value': calc_amount,
                'type': 'number',
                'step': '1000',
                'min': '0',
            },
            {
                'name': 'calc_rate',
                'label': 'Rate (% p.a.)',
                'value': calc_rate,
                'type': 'number',
                'step': '0.5',
                'min': '0',
                'max': '36',
            },
            {
                'name': 'calc_months',
                'label': 'Tenure (months)',
                'value': calc_months,
                'type': 'number',
                'step': '1',
                'min': '1',
                'max': '360',
            },
        ],
    }


TOOL_FN[4] = _tool_04


# ── Tool 05: Interest Spread ─────────────────────────────────────
def _tool_05(request):
    from apps.agents.models import PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.loans.models import LoanAccount
    from apps.savings.models import SavingsAccount

    today = date.today()

    sav = SavingsAccount.objects.filter(status='active').aggregate(
        total=Coalesce(Sum('current_balance'), D0),
        avg_rate=Coalesce(Avg('interest_rate'), D0),
    )
    fd = FixedDeposit.objects.filter(status='active').aggregate(
        total=Coalesce(Sum('deposit_amount'), D0),
        avg_rate=Coalesce(Avg('interest_rate'), D0),
    )
    rd_qs = RecurringDeposit.objects.filter(status='active')
    rd_balance = D0
    for r in rd_qs:
        months = min(max((today - r.start_date).days // 30, 0), r.tenure_months)
        rd_balance += r.monthly_installment * months
    rd_avg_rate = rd_qs.aggregate(r=Coalesce(Avg('interest_rate'), D0))['r']

    pig = PigmmyAccount.objects.filter(status='active').aggregate(
        total=Coalesce(Sum('current_balance'), D0),
        avg_rate=Coalesce(Avg('interest_rate'), D0),
    )

    deposits_table = [
        {
            'source': 'Savings Accounts',
            'kind': 'Deposit',
            'amount': _d(sav['total']),
            'rate': _d(sav['avg_rate']),
            'interest_yr': _d(sav['total'] * sav['avg_rate'] / D100),
        },
        {
            'source': 'Fixed Deposits',
            'kind': 'Deposit',
            'amount': _d(fd['total']),
            'rate': _d(fd['avg_rate']),
            'interest_yr': _d(fd['total'] * fd['avg_rate'] / D100),
        },
        {
            'source': 'Recurring Deposits',
            'kind': 'Deposit',
            'amount': _d(rd_balance),
            'rate': _d(rd_avg_rate),
            'interest_yr': _d(rd_balance * rd_avg_rate / D100),
        },
        {
            'source': 'Pigmmy Deposits',
            'kind': 'Deposit',
            'amount': _d(pig['total']),
            'rate': _d(pig['avg_rate']),
            'interest_yr': _d(pig['total'] * pig['avg_rate'] / D100),
        },
    ]

    total_deposits = sum(r['amount'] for r in deposits_table)
    total_deposit_interest = sum(r['interest_yr'] for r in deposits_table)
    cost_of_deposits = _pct(total_deposit_interest, total_deposits)

    loan_agg = LoanAccount.objects.filter(status='disbursed').aggregate(
        total=Coalesce(Sum('outstanding_principal'), D0),
    )
    loan_book = _d(loan_agg['total'])

    weighted_loan = LoanAccount.objects.filter(status='disbursed').aggregate(
        w=Sum(F('outstanding_principal') * F('interest_rate')),
    )
    loan_yield = _safe_div(weighted_loan['w'] or 0, loan_book) if loan_book else D0
    loan_interest_yr = _d(loan_book * loan_yield / D100)

    deposits_table.append(
        {
            'source': 'Loan Portfolio',
            'kind': 'Loan',
            'amount': loan_book,
            'rate': loan_yield,
            'interest_yr': loan_interest_yr,
        }
    )

    spread = _d(loan_yield - cost_of_deposits)
    net_interest = _d(loan_interest_yr - total_deposit_interest)
    net_interest_month = _d(net_interest / 12)
    loans_to_deposits = _pct(loan_book, total_deposits)

    scenarios = []
    for lr in [10, 12, 14, 16, 18]:
        new_interest = _d(loan_book * Decimal(lr) / D100)
        scenarios.append(
            {
                'loan_rate': f'{lr}%',
                'net_interest_yr': _d(new_interest - total_deposit_interest),
                'spread': _d(Decimal(lr) - cost_of_deposits),
            }
        )

    return {
        'tiles': [
            {'label': 'Total Deposits', 'value': f'₹{total_deposits:,.0f}', 'color': 'blue'},
            {'label': 'Cost of Deposits', 'value': f'{cost_of_deposits}%', 'color': 'red'},
            {'label': 'Loan Book', 'value': f'₹{loan_book:,.0f}', 'color': 'green'},
            {'label': 'Loan Yield', 'value': f'{loan_yield}%', 'color': 'teal'},
            {'label': 'Spread', 'value': f'{spread}%', 'color': 'purple'},
            {'label': 'Net Interest/Mo', 'value': f'₹{net_interest_month:,.0f}', 'color': 'amber'},
        ],
        'table': {
            'headers': ['Source', 'Kind', 'Amount', '% a Year', 'Interest/Year'],
            'rows': deposits_table,
        },
        'scenarios': {
            'title': 'If Loans Earn',
            'headers': ['Loan %', 'Net Interest/Year', 'Spread'],
            'rows': scenarios,
        },
        'insights': [
            f'Loans earn {loan_yield}%, deposits cost {cost_of_deposits}%: spread {spread}%.',
            f'Net interest ₹{net_interest_month:,.0f}/month. Loans are {loans_to_deposits}% of deposits.',
        ],
        'inputs': [],
    }


TOOL_FN[5] = _tool_05


# ── Tool 06: Overdue Buckets & Provision ─────────────────────────
def _tool_06(request):
    from apps.loans.models import LoanAccount

    provision_held = Decimal(request.GET.get('provision_held', '0'))
    months_to_build = int(request.GET.get('months_to_build', '12'))
    past_due_limit = Decimal(request.GET.get('past_due_limit', '6'))

    loans = LoanAccount.objects.filter(status='disbursed')

    if provision_held == D0:
        provision_held = loans.aggregate(t=Coalesce(Sum('npa_provision_amount'), D0))['t']

    buckets = [
        ('1-30 days', 1, 30, Decimal('5')),
        ('31-90 days', 31, 90, Decimal('25')),
        ('90+ days', 91, 99999, Decimal('100')),
    ]

    total_book = loans.aggregate(t=Coalesce(Sum('outstanding_principal'), D0))['t']
    not_past_due = loans.filter(overdue_days=0).aggregate(t=Coalesce(Sum('outstanding_principal'), D0))['t']
    total_past_due = D0
    rows = []
    total_provision_needed = D0

    for label, lo, hi, prov_pct in buckets:
        qs = loans.filter(overdue_days__gte=lo, overdue_days__lte=hi)
        agg = qs.aggregate(
            amount=Coalesce(Sum('outstanding_principal'), D0),
        )
        amount = agg['amount']
        provision = _d(amount * prov_pct / D100)
        total_past_due += amount

        rows.append(
            {
                'bucket': label,
                'amount': _d(amount),
                'provision_pct': f'{prov_pct}%',
                'provision': provision,
                'share_book': _pct(amount, total_book),
                'share_past_due': D0,
            }
        )
        total_provision_needed += provision

    for r in rows:
        if total_past_due:
            r['share_past_due'] = _pct(r['amount'], total_past_due)

    gap = _d(max(total_provision_needed - provision_held, D0))
    provision_month = _d(gap / max(months_to_build, 1))
    past_due_share = _pct(total_past_due, total_book)
    ninety_plus = rows[-1]['share_book'] if rows else D0

    if past_due_share <= past_due_limit:
        verdict = 'Within your limit'
    else:
        verdict = 'Above your limit'

    return {
        'tiles': [
            {'label': 'Past Due', 'value': f'₹{_d(total_past_due):,.0f}', 'color': 'red'},
            {'label': 'Of the Loan Book', 'value': f'{past_due_share}%', 'color': 'amber'},
            {'label': '90+ Days', 'value': f'{ninety_plus}%', 'color': 'orange'},
            {'label': 'Provision Needed', 'value': f'₹{total_provision_needed:,.0f}', 'color': 'purple'},
            {'label': 'Provision/Month', 'value': f'₹{provision_month:,.0f}', 'color': 'teal'},
            {'label': 'Not Past Due', 'value': f'₹{_d(not_past_due):,.0f}', 'color': 'green'},
        ],
        'table': {
            'headers': [
                'Bucket',
                'Amount',
                'Provision %',
                'Provision',
                'Of the Loan Book',
                'Of Past Due',
            ],
            'rows': rows,
        },
        'scenarios': None,
        'insights': [
            f'Past due is {past_due_share}% of the loan book (₹{_d(total_past_due):,.0f}). {verdict}.',
            f'Provision needed ₹{total_provision_needed:,.0f}, held ₹{_d(provision_held):,.0f}.',
            f'Provision gap ₹{gap:,.0f} over {months_to_build} months = ₹{provision_month:,.0f}/month.'
            if gap > 0
            else 'Provision is adequate.',
        ],
        'inputs': [
            {
                'name': 'provision_held',
                'label': 'Provision Held Now (₹)',
                'value': provision_held,
                'type': 'number',
                'step': '10000',
                'min': '0',
            },
            {
                'name': 'months_to_build',
                'label': 'Months to Build Gap',
                'value': months_to_build,
                'type': 'number',
                'step': '1',
                'min': '1',
                'max': '36',
            },
            {
                'name': 'past_due_limit',
                'label': 'Past Due Limit (%)',
                'value': past_due_limit,
                'type': 'number',
                'step': '1',
                'min': '1',
                'max': '20',
            },
        ],
    }


TOOL_FN[6] = _tool_06


# ── Tool 07: Agent Commission ────────────────────────────────────
def _tool_07(request):
    from apps.agents.models import Agent, AgentCollection

    today = date.today()
    month_start = today.replace(day=1)

    agents = Agent.objects.filter(status='active').select_related('member')
    rows = []
    total_collection = D0
    total_commission = D0
    best_agent = ''
    best_collection = D0

    for agent in agents:
        colls = AgentCollection.objects.filter(
            agent=agent,
            collection_date__gte=month_start,
            collection_date__lte=today,
        )
        agg = colls.aggregate(
            total=Coalesce(Sum('collected_amount'), D0),
            days=Count('id'),
        )
        coll_month = _d(agg['total'])
        days_worked = agg['days']
        coll_day = _safe_div(coll_month, max(days_worked, 1))
        commission = _d(coll_month * agent.commission_rate / D100)

        if coll_month > best_collection:
            best_collection = coll_month
            best_agent = agent.member.name if agent.member else agent.agent_code

        rows.append(
            {
                'agent': agent.member.name if agent.member else agent.agent_code,
                'area': agent.area or '—',
                'collection_day': coll_day,
                'days_worked': days_worked,
                'commission_pct': agent.commission_rate,
                'collection_month': coll_month,
                'commission': commission,
                'flag': 'High' if coll_month > D0 else 'Low',
            }
        )
        total_collection += coll_month
        total_commission += commission

    if rows:
        avg_coll = total_collection / len(rows)
        for r in rows:
            if r['collection_month'] >= avg_coll * Decimal('1.5'):
                r['flag'] = 'High'
            elif r['collection_month'] >= avg_coll * Decimal('0.5'):
                r['flag'] = 'Medium'
            else:
                r['flag'] = 'Low'

    from apps.agents.models import PigmmyAccount
    from apps.members.models import Member

    pigmmy_count = PigmmyAccount.objects.filter(status='active').count()
    member_count = Member.objects.filter(status='active').count()
    coverage = _pct(pigmmy_count, member_count)

    avg_per_agent = _safe_div(total_collection, max(len(rows), 1))
    scenarios = []
    for n in [2, 5, 10, 15]:
        scenarios.append(
            {
                'agents': n,
                'collection': _d(avg_per_agent * n),
                'commission': _d(avg_per_agent * n * Decimal('5') / D100),
            }
        )

    return {
        'tiles': [
            {'label': 'Active Agents', 'value': len(rows), 'color': 'blue'},
            {'label': 'Collection/Month', 'value': f'₹{total_collection:,.0f}', 'color': 'green'},
            {'label': 'Commission/Month', 'value': f'₹{total_commission:,.0f}', 'color': 'amber'},
            {'label': 'Avg/Agent', 'value': f'₹{avg_per_agent:,.0f}', 'color': 'indigo'},
            {'label': 'Best Agent', 'value': best_agent or '—', 'color': 'teal'},
            {'label': 'Coverage', 'value': f'{coverage}%', 'color': 'purple'},
        ],
        'table': {
            'headers': [
                'Agent',
                'Area',
                'Collection/Day',
                'Days Worked',
                'Commission %',
                'Collection/Month',
                'Commission',
                'Flag',
            ],
            'rows': rows,
        },
        'scenarios': {
            'title': 'What If — Agent Count Changes?',
            'headers': ['Agents', 'Est. Collection/Month', 'Est. Commission/Month'],
            'rows': scenarios,
        },
        'insights': [
            f'{len(rows)} active agents collected ₹{total_collection:,.0f} this month.',
            f'Total commission is ₹{total_commission:,.0f}.',
            f'Pigmmy coverage is {coverage}% of members.',
        ],
        'inputs': [],
    }


TOOL_FN[7] = _tool_07


# ── Tool 08: Liquidity Reserve ───────────────────────────────────
def _tool_08(request):
    from apps.accounting.models import ChartOfAccounts
    from apps.agents.models import PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.savings.models import SavingsAccount

    today = date.today()
    reserve_pct = Decimal(request.GET.get('reserve_pct', '25'))

    heads = ChartOfAccounts.objects.filter(account_group='asset', is_active=True)
    cash_heads = heads.filter(Q(account_type='cash') | Q(name__icontains='cash'))
    bank_heads = heads.filter(Q(account_type='bank') | Q(related_table_name='bank'))

    cash_in_hand = cash_heads.aggregate(t=Coalesce(Sum('current_balance'), D0))['t']
    bank_balance = bank_heads.aggregate(t=Coalesce(Sum('current_balance'), D0))['t']

    soon_fds = FixedDeposit.objects.filter(
        status='active',
        maturity_date__lte=today + timedelta(days=90),
    ).aggregate(t=Coalesce(Sum('deposit_amount'), D0))['t']

    liquid_rows = [
        {'source': 'Cash in Hand', 'amount': _d(cash_in_hand)},
        {'source': 'Bank Accounts', 'amount': _d(bank_balance)},
        {'source': 'Short-term FD (< 90 days)', 'amount': _d(soon_fds)},
    ]
    total_liquid = _d(cash_in_hand + bank_balance + soon_fds)

    sav_total = SavingsAccount.objects.filter(status='active').aggregate(t=Coalesce(Sum('current_balance'), D0))['t']
    fd_total = FixedDeposit.objects.filter(status='active').aggregate(t=Coalesce(Sum('deposit_amount'), D0))['t']
    rd_qs = RecurringDeposit.objects.filter(status='active')
    rd_total = D0
    for r in rd_qs:
        months = min(max((today - r.start_date).days // 30, 0), r.tenure_months)
        rd_total += r.monthly_installment * months
    pig_total = PigmmyAccount.objects.filter(status='active').aggregate(t=Coalesce(Sum('current_balance'), D0))['t']

    total_deposits = _d(sav_total + fd_total + rd_total + pig_total)
    reserve_needed = _d(total_deposits * reserve_pct / D100)
    reserve_ratio = _pct(total_liquid, total_deposits)

    if total_liquid >= reserve_needed:
        verdict = 'OK'
        verdict_color = 'green'
    elif total_liquid >= reserve_needed * Decimal('0.8'):
        verdict = 'Near'
        verdict_color = 'amber'
    else:
        verdict = 'Short'
        verdict_color = 'red'

    scenarios = []
    for pct in [15, 20, 25, 30]:
        needed = _d(total_deposits * Decimal(pct) / D100)
        ok = 'OK' if total_liquid >= needed else ('Near' if total_liquid >= needed * Decimal('0.8') else 'Short')
        scenarios.append({'reserve_pct': f'{pct}%', 'needed': needed, 'verdict': ok})

    return {
        'tiles': [
            {'label': 'Cash in Hand', 'value': f'₹{_d(cash_in_hand):,.0f}', 'color': 'blue'},
            {'label': 'Bank Balance', 'value': f'₹{_d(bank_balance):,.0f}', 'color': 'indigo'},
            {'label': 'Short-term FD', 'value': f'₹{_d(soon_fds):,.0f}', 'color': 'purple'},
            {'label': 'Total Liquid', 'value': f'₹{total_liquid:,.0f}', 'color': 'green'},
            {'label': 'Total Deposits', 'value': f'₹{total_deposits:,.0f}', 'color': 'gray'},
            {'label': f'Reserve ({reserve_ratio}%)', 'value': verdict, 'color': verdict_color},
        ],
        'table': {
            'headers': ['Source', 'Amount'],
            'rows': liquid_rows,
        },
        'scenarios': {
            'title': 'What If — Reserve % Changes?',
            'headers': ['Reserve %', 'Reserve Needed', 'Verdict'],
            'rows': scenarios,
        },
        'insights': [
            f'Total liquid assets are ₹{total_liquid:,.0f} against ₹{total_deposits:,.0f} in deposits.',
            f'Reserve ratio is {reserve_ratio}% — verdict: {verdict}.',
            f'At {reserve_pct}% reserve target, ₹{reserve_needed:,.0f} is needed.',
        ],
        'inputs': [
            {
                'name': 'reserve_pct',
                'label': 'Reserve Target (%)',
                'value': reserve_pct,
                'type': 'number',
                'step': '1',
                'min': '5',
                'max': '50',
            },
        ],
    }


TOOL_FN[8] = _tool_08


# ── Tool 09: Branch Running Cost ─────────────────────────────────
def _tool_09(request):
    from apps.branches.models import Branch
    from apps.members.models import Member

    avg_pay = Decimal(request.GET.get('avg_pay', '15000'))
    avg_rent = Decimal(request.GET.get('avg_rent', '8000'))
    avg_power = Decimal(request.GET.get('avg_power', '3000'))
    avg_other = Decimal(request.GET.get('avg_other', '2000'))
    pf_pct = Decimal(request.GET.get('pf_pct', '12'))
    bonus_months = Decimal(request.GET.get('bonus_months', '1'))
    audit_yr = Decimal(request.GET.get('audit_yr', '50000'))
    software_yr = Decimal(request.GET.get('software_yr', '24000'))
    printing_yr = Decimal(request.GET.get('printing_yr', '12000'))
    misc_yr = Decimal(request.GET.get('misc_yr', '6000'))

    branches = Branch.objects.filter(status='active')
    rows = []
    total_staff = 0
    total_payroll = D0
    total_rent = D0
    total_cost = D0

    for br in branches:
        staff = Member.objects.filter(branch=br, is_employee=True, status='active').count() or 1
        pay_month = avg_pay * staff
        staff_cost = _d(pay_month * (1 + pf_pct / D100) + pay_month * bonus_months / Decimal('12'))
        branch_total = _d(staff_cost + avg_rent + avg_power + avg_other)

        rows.append(
            {
                'branch': br.branch_name,
                'staff': staff,
                'pay': _d(pay_month),
                'rent': avg_rent,
                'power': avg_power,
                'other': avg_other,
                'staff_cost': staff_cost,
                'total_month': branch_total,
            }
        )
        total_staff += staff
        total_payroll += staff_cost
        total_rent += avg_rent
        total_cost += branch_total

    common = [
        {'item': 'Audit Fees', 'yearly': audit_yr, 'monthly': _d(audit_yr / 12)},
        {'item': 'Software', 'yearly': software_yr, 'monthly': _d(software_yr / 12)},
        {'item': 'Printing & Stationery', 'yearly': printing_yr, 'monthly': _d(printing_yr / 12)},
        {'item': 'Miscellaneous', 'yearly': misc_yr, 'monthly': _d(misc_yr / 12)},
    ]
    common_monthly = sum(c['monthly'] for c in common)
    grand_total = _d(total_cost + common_monthly)

    return {
        'tiles': [
            {'label': 'Branches', 'value': len(rows), 'color': 'blue'},
            {'label': 'Total Staff', 'value': total_staff, 'color': 'indigo'},
            {'label': 'Payroll/Month', 'value': f'₹{total_payroll:,.0f}', 'color': 'green'},
            {'label': 'Rent/Month', 'value': f'₹{total_rent:,.0f}', 'color': 'purple'},
            {'label': 'Common Costs/Mo', 'value': f'₹{common_monthly:,.0f}', 'color': 'amber'},
            {'label': 'Grand Total/Mo', 'value': f'₹{grand_total:,.0f}', 'color': 'teal'},
        ],
        'table': {
            'headers': ['Branch', 'Staff', 'Pay/Month', 'Rent', 'Power', 'Other', 'Staff Cost', 'Total/Month'],
            'rows': rows,
        },
        'common_costs': common,
        'scenarios': None,
        'insights': [
            f'{len(rows)} branches with {total_staff} staff cost ₹{total_cost:,.0f}/month.',
            f'Common costs add ₹{common_monthly:,.0f}/month.',
            f'Grand total running cost is ₹{grand_total:,.0f}/month.',
        ],
        'inputs': [
            {
                'name': 'avg_pay',
                'label': 'Avg Pay/Staff (₹)',
                'value': avg_pay,
                'type': 'number',
                'step': '1000',
                'min': '0',
            },
            {
                'name': 'avg_rent',
                'label': 'Avg Rent/Branch (₹)',
                'value': avg_rent,
                'type': 'number',
                'step': '500',
                'min': '0',
            },
            {
                'name': 'avg_power',
                'label': 'Avg Power/Branch (₹)',
                'value': avg_power,
                'type': 'number',
                'step': '500',
                'min': '0',
            },
            {
                'name': 'avg_other',
                'label': 'Avg Other/Branch (₹)',
                'value': avg_other,
                'type': 'number',
                'step': '500',
                'min': '0',
            },
            {
                'name': 'pf_pct',
                'label': 'PF/ESI (%)',
                'value': pf_pct,
                'type': 'number',
                'step': '1',
                'min': '0',
                'max': '30',
            },
            {
                'name': 'bonus_months',
                'label': 'Bonus (months)',
                'value': bonus_months,
                'type': 'number',
                'step': '0.5',
                'min': '0',
                'max': '3',
            },
        ],
    }


TOOL_FN[9] = _tool_09


# ── Tool 10: Cost per Member ─────────────────────────────────────
def _tool_10(request):
    from apps.branches.models import Branch
    from apps.members.models import Member

    avg_pay = Decimal(request.GET.get('avg_pay', '15000'))
    avg_rent = Decimal(request.GET.get('avg_rent', '8000'))
    avg_power = Decimal(request.GET.get('avg_power', '3000'))
    avg_other = Decimal(request.GET.get('avg_other', '2000'))
    pf_pct = Decimal(request.GET.get('pf_pct', '12'))

    branches = Branch.objects.filter(status='active')
    rows = []
    total_members = 0
    total_cost = D0

    for br in branches:
        members = Member.objects.filter(branch=br, status='active').count()
        staff = Member.objects.filter(branch=br, is_employee=True, status='active').count() or 1
        pay_month = avg_pay * staff
        staff_cost = _d(pay_month * (1 + pf_pct / D100))
        branch_cost = _d(staff_cost + avg_rent + avg_power + avg_other)
        cost_per = _safe_div(branch_cost, max(members, 1))

        if cost_per > 500:
            flag = 'High'
        elif cost_per > 200:
            flag = 'OK'
        else:
            flag = 'Low'

        rows.append(
            {
                'branch': br.branch_name,
                'members': members,
                'branch_cost': branch_cost,
                'cost_per_member': cost_per,
                'flag': flag,
            }
        )
        total_members += members
        total_cost += branch_cost

    cost_per_member = _safe_div(total_cost, max(total_members, 1))

    from apps.loans.models import LoanAccount

    loan_interest_month = D0
    loans = LoanAccount.objects.filter(status='disbursed')
    for loan in loans:
        loan_interest_month += loan.outstanding_principal * loan.interest_rate / Decimal('1200')
    income_per_member = _safe_div(loan_interest_month, max(total_members, 1))
    surplus_per_member = _d(income_per_member - cost_per_member)
    cost_per_year = _d(cost_per_member * 12)

    return {
        'tiles': [
            {'label': 'Cost/Member', 'value': f'₹{cost_per_member:,.0f}', 'color': 'amber'},
            {'label': 'A Year', 'value': f'₹{cost_per_year:,.0f}', 'color': 'red'},
            {'label': 'Income/Member', 'value': f'₹{income_per_member:,.0f}', 'color': 'green'},
            {'label': 'Surplus/Member', 'value': f'₹{surplus_per_member:,.0f}', 'color': 'teal'},
            {'label': 'Total Members', 'value': total_members, 'color': 'blue'},
            {'label': 'Running Cost/Mo', 'value': f'₹{total_cost:,.0f}', 'color': 'indigo'},
        ],
        'table': {
            'headers': ['Branch', 'Members', 'Branch Cost/Mo', 'Cost/Member', 'Flag'],
            'rows': rows,
        },
        'scenarios': None,
        'insights': [
            f'{total_members} members, running cost ₹{total_cost:,.0f}/month — ₹{cost_per_member:,.0f} per member (₹{cost_per_year:,.0f}/year).',
            f'Income per member ₹{income_per_member:,.0f}, surplus ₹{surplus_per_member:,.0f}/month.',
        ],
        'inputs': [
            {
                'name': 'avg_pay',
                'label': 'Avg Pay/Staff (₹)',
                'value': avg_pay,
                'type': 'number',
                'step': '1000',
                'min': '0',
            },
            {
                'name': 'avg_rent',
                'label': 'Avg Rent/Branch (₹)',
                'value': avg_rent,
                'type': 'number',
                'step': '500',
                'min': '0',
            },
            {
                'name': 'avg_power',
                'label': 'Avg Power/Branch (₹)',
                'value': avg_power,
                'type': 'number',
                'step': '500',
                'min': '0',
            },
            {
                'name': 'avg_other',
                'label': 'Avg Other/Branch (₹)',
                'value': avg_other,
                'type': 'number',
                'step': '500',
                'min': '0',
            },
        ],
    }


TOOL_FN[10] = _tool_10


# ── Tool 11: Loan Against Deposit Limit ──────────────────────────
def _tool_11(request):
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.loans.models import LoanAccount

    today = date.today()
    limit_ratio = Decimal(request.GET.get('limit_ratio', '90'))

    fds_pledged = FixedDeposit.objects.filter(loan_against=True, status='active')
    rds_pledged = RecurringDeposit.objects.filter(loan_against=True, status='active')

    member_deposits = {}
    for fd in fds_pledged:
        mid = fd.member_id
        if mid not in member_deposits:
            member_deposits[mid] = {'name': '', 'deposit_type': 'FD', 'deposit_amount': D0}
        member_deposits[mid]['deposit_amount'] += fd.deposit_amount
        member_deposits[mid]['name'] = fd.member.name

    for rd in rds_pledged:
        mid = rd.member_id
        months = min(max((today - rd.start_date).days // 30, 0), rd.tenure_months)
        bal = rd.monthly_installment * months
        if mid not in member_deposits:
            member_deposits[mid] = {'name': rd.member.name, 'deposit_type': 'RD', 'deposit_amount': D0}
        else:
            member_deposits[mid]['deposit_type'] = 'FD+RD'
        member_deposits[mid]['deposit_amount'] += bal

    rows = []
    total_deposits_pledged = D0
    total_loans_against = D0
    over_limit_count = 0

    for mid, dep in member_deposits.items():
        loan_outstanding = LoanAccount.objects.filter(
            member_id=mid,
            status='disbursed',
        ).aggregate(t=Coalesce(Sum('outstanding_principal'), D0))['t']

        deposit_amt = _d(dep['deposit_amount'])
        limit = _d(deposit_amt * limit_ratio / D100)
        available = _d(limit - loan_outstanding)
        used_pct = _pct(loan_outstanding, limit)

        if used_pct > D100:
            flag = 'Over Limit'
            over_limit_count += 1
        elif used_pct > Decimal('75'):
            flag = 'Near Limit'
        else:
            flag = 'OK'

        rows.append(
            {
                'member': dep['name'],
                'deposit_type': dep['deposit_type'],
                'deposit_amount': deposit_amt,
                'loan_now': _d(loan_outstanding),
                'loan_limit': limit,
                'available': available,
                'used_pct': used_pct,
                'flag': flag,
            }
        )
        total_deposits_pledged += deposit_amt
        total_loans_against += loan_outstanding

    rows.sort(key=lambda x: x['used_pct'], reverse=True)
    avg_util = (
        _pct(total_loans_against, _d(total_deposits_pledged * limit_ratio / D100)) if total_deposits_pledged else D0
    )
    total_limit = _d(total_deposits_pledged * limit_ratio / D100)
    available_room = _d(total_limit - total_loans_against)

    return {
        'tiles': [
            {'label': 'Members with LAD', 'value': len(rows), 'color': 'blue'},
            {'label': 'Deposits Pledged', 'value': f'₹{total_deposits_pledged:,.0f}', 'color': 'green'},
            {'label': 'Loans Against', 'value': f'₹{_d(total_loans_against):,.0f}', 'color': 'red'},
            {'label': 'Avg Utilization', 'value': f'{avg_util}%', 'color': 'amber'},
            {'label': 'Over Limit', 'value': over_limit_count, 'color': 'red'},
            {'label': 'Available Room', 'value': f'₹{available_room:,.0f}', 'color': 'teal'},
        ],
        'table': {
            'headers': [
                'Member',
                'Deposit Type',
                'Deposit Amount',
                'Loan Now',
                'Loan Limit',
                'Still Available',
                'Used %',
                'Flag',
            ],
            'rows': rows,
        },
        'scenarios': None,
        'insights': [
            f'{len(rows)} members have loans against deposits totalling ₹{total_deposits_pledged:,.0f}.',
            f'Average utilization is {avg_util}% of the {limit_ratio}% limit.',
            f'{over_limit_count} member(s) are over the limit.'
            if over_limit_count
            else 'All members are within limit.',
        ],
        'inputs': [
            {
                'name': 'limit_ratio',
                'label': 'Loan-to-Deposit Limit (%)',
                'value': limit_ratio,
                'type': 'number',
                'step': '5',
                'min': '50',
                'max': '100',
            },
        ],
    }


TOOL_FN[11] = _tool_11


# ── Tool 12: Monthly Surplus ─────────────────────────────────────
def _tool_12(request):
    from apps.accounting.models import ChartOfAccounts, JournalLine

    today = date.today()
    fy_start = _fy_start()

    income_heads = ChartOfAccounts.objects.filter(account_group='income', is_active=True)
    expense_heads = ChartOfAccounts.objects.filter(account_group='expense', is_active=True)

    income_ids = set(income_heads.values_list('id', flat=True))
    expense_ids = set(expense_heads.values_list('id', flat=True))

    monthly_data = (
        JournalLine.objects.filter(
            journal_entry__entry_date__gte=fy_start,
            journal_entry__entry_date__lte=today,
            journal_entry__is_posted=True,
        )
        .annotate(month=TruncMonth('journal_entry__entry_date'))
        .values('month', 'gl_account_id')
        .annotate(
            debit=Coalesce(Sum('debit_amount'), D0),
            credit=Coalesce(Sum('credit_amount'), D0),
        )
    )

    months = {}
    for item in monthly_data:
        m = item['month']
        if m not in months:
            months[m] = {'income': D0, 'spend': D0}
        gl_id = item['gl_account_id']
        net = item['credit'] - item['debit']
        if gl_id in income_ids:
            months[m]['income'] += net
        elif gl_id in expense_ids:
            months[m]['spend'] += abs(net)

    rows = []
    ytd_surplus = D0
    for m in sorted(months.keys()):
        data = months[m]
        surplus = data['income'] - data['spend']
        surplus_pct = _pct(surplus, data['income'])
        ytd_surplus += surplus
        rows.append(
            {
                'month': m.strftime('%b %Y'),
                'income': _d(data['income']),
                'spend': _d(data['spend']),
                'surplus': _d(surplus),
                'surplus_pct': surplus_pct,
            }
        )

    n_months = max(len(rows), 1)
    avg_income = _d(sum(r['income'] for r in rows) / n_months)
    avg_spend = _d(sum(r['spend'] for r in rows) / n_months)
    avg_surplus = _d(avg_income - avg_spend)
    avg_surplus_pct = _pct(avg_surplus, avg_income)
    annualized = _d(avg_surplus * 12)

    income_breakdown = []
    for head in income_heads:
        agg = JournalLine.objects.filter(
            journal_entry__entry_date__gte=fy_start,
            journal_entry__entry_date__lte=today,
            journal_entry__is_posted=True,
            gl_account=head,
        ).aggregate(
            credit=Coalesce(Sum('credit_amount'), D0),
            debit=Coalesce(Sum('debit_amount'), D0),
        )
        amt = _d(agg['credit'] - agg['debit'])
        if amt != D0:
            income_breakdown.append({'source': head.name, 'amount': amt})
    income_breakdown.sort(key=lambda x: x['amount'], reverse=True)

    scenarios = []
    base_loan_interest = income_breakdown[0]['amount'] if income_breakdown else avg_income
    for chg in [-10, -5, 0, 5, 10]:
        new_income = _d(avg_income + base_loan_interest * Decimal(chg) / D100 / n_months)
        scenarios.append(
            {
                'change': f'{chg:+d}%',
                'income': new_income,
                'surplus': _d(new_income - avg_spend),
            }
        )

    return {
        'tiles': [
            {'label': 'Avg Income/Mo', 'value': f'₹{avg_income:,.0f}', 'color': 'green'},
            {'label': 'Avg Spend/Mo', 'value': f'₹{avg_spend:,.0f}', 'color': 'red'},
            {'label': 'Avg Surplus/Mo', 'value': f'₹{avg_surplus:,.0f}', 'color': 'teal'},
            {'label': 'Surplus %', 'value': f'{avg_surplus_pct}%', 'color': 'purple'},
            {'label': 'YTD Surplus', 'value': f'₹{_d(ytd_surplus):,.0f}', 'color': 'blue'},
            {'label': 'Annualized', 'value': f'₹{annualized:,.0f}', 'color': 'amber'},
        ],
        'table': {
            'headers': ['Month', 'Income', 'Spend', 'Surplus', 'Surplus %'],
            'rows': rows,
        },
        'income_breakdown': income_breakdown,
        'scenarios': {
            'title': 'What If — Loan Interest Changes?',
            'headers': ['Change', 'Monthly Income', 'Monthly Surplus'],
            'rows': scenarios,
        },
        'insights': [
            f'Average monthly surplus is ₹{avg_surplus:,.0f} ({avg_surplus_pct}% of income).',
            f'YTD surplus stands at ₹{_d(ytd_surplus):,.0f}.',
            f'Annualized surplus projection is ₹{annualized:,.0f}.',
        ],
        'inputs': [],
    }


TOOL_FN[12] = _tool_12


# ── Tool 13: Break-even Loan Book ────────────────────────────────
def _tool_13(request):
    from apps.agents.models import PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.loans.models import LoanAccount
    from apps.savings.models import SavingsAccount

    today = date.today()
    running_cost_month = Decimal(request.GET.get('running_cost_month', '50000'))
    commission_month = Decimal(request.GET.get('commission_month', '5000'))
    other_income_month = Decimal(request.GET.get('other_income_month', '10000'))
    expected_loss = Decimal(request.GET.get('expected_loss', '1'))

    sav_agg = SavingsAccount.objects.filter(status='active').aggregate(
        total=Coalesce(Sum('current_balance'), D0),
        avg_rate=Coalesce(Avg('interest_rate'), D0),
    )
    fd_agg = FixedDeposit.objects.filter(status='active').aggregate(
        total=Coalesce(Sum('deposit_amount'), D0),
        avg_rate=Coalesce(Avg('interest_rate'), D0),
    )
    rd_qs = RecurringDeposit.objects.filter(status='active')
    rd_total = D0
    for r in rd_qs:
        months = min(max((today - r.start_date).days // 30, 0), r.tenure_months)
        rd_total += r.monthly_installment * months
    rd_avg = rd_qs.aggregate(r=Coalesce(Avg('interest_rate'), D0))['r']
    pig_agg = PigmmyAccount.objects.filter(status='active').aggregate(
        total=Coalesce(Sum('current_balance'), D0),
        avg_rate=Coalesce(Avg('interest_rate'), D0),
    )

    dep_total = sav_agg['total'] + fd_agg['total'] + rd_total + pig_agg['total']
    dep_interest = (
        sav_agg['total'] * sav_agg['avg_rate'] / D100
        + fd_agg['total'] * fd_agg['avg_rate'] / D100
        + rd_total * rd_avg / D100
        + pig_agg['total'] * pig_agg['avg_rate'] / D100
    )
    deposit_cost_pct = _pct(dep_interest, dep_total) if dep_total else D0

    loan_agg = LoanAccount.objects.filter(status='disbursed').aggregate(
        total=Coalesce(Sum('outstanding_principal'), D0),
    )
    loan_book = _d(loan_agg['total'])
    w = LoanAccount.objects.filter(status='disbursed').aggregate(
        w=Sum(F('outstanding_principal') * F('interest_rate')),
    )
    loan_yield = _safe_div(w['w'] or 0, loan_book) if loan_book else D0

    expected_loss_pct = _d(expected_loss)
    net_spread = _d(loan_yield - deposit_cost_pct - expected_loss_pct)

    fixed_cost_month = _d(running_cost_month + commission_month)
    fixed_costs_yr = _d(fixed_cost_month * 12)
    other_income_yr = _d(other_income_month * 12)
    net_cost_yr = _d(fixed_costs_yr - other_income_yr)

    if net_spread > 0:
        breakeven_book = _d(net_cost_yr / net_spread * D100)
    else:
        breakeven_book = D0

    room = _d(loan_book - breakeven_book)
    safety_margin = _pct(room, loan_book) if loan_book else D0
    avg_loan = _safe_div(loan_book, LoanAccount.objects.filter(status='disbursed').count() or 1)
    loans_needed = int(breakeven_book / avg_loan) if avg_loan else 0
    surplus_yr = _d(loan_book * net_spread / D100 - net_cost_yr) if net_spread > 0 else D0

    breakdown = [
        {'item': 'Cost of Deposits', 'pct': deposit_cost_pct, 'share': _pct(deposit_cost_pct, loan_yield)},
        {'item': 'Expected Loss', 'pct': expected_loss_pct, 'share': _pct(expected_loss_pct, loan_yield)},
        {
            'item': 'Left for Costs and Surplus',
            'pct': net_spread,
            'share': _pct(net_spread, loan_yield),
        },
    ]

    scenarios = []
    for book_lakh in [50, 100, 150, 200, 250, 300]:
        book_val = Decimal(book_lakh) * 100000
        s_yr = _d(book_val * net_spread / D100 - net_cost_yr) if net_spread > 0 else D0
        scenarios.append({'book': f'₹{book_lakh}L', 'surplus_yr': s_yr, 'surplus_mo': _d(s_yr / 12)})

    return {
        'tiles': [
            {'label': 'Break-even Book', 'value': f'₹{breakeven_book:,.0f}', 'color': 'amber'},
            {'label': 'Net Spread', 'value': f'{net_spread}%', 'color': 'teal'},
            {'label': 'Above Break-even', 'value': f'₹{room:,.0f}', 'color': 'green' if room > 0 else 'red'},
            {'label': 'Loan Book Now', 'value': f'₹{loan_book:,.0f}', 'color': 'blue'},
            {'label': 'Loans Needed', 'value': loans_needed, 'color': 'indigo'},
            {'label': 'Surplus/Year', 'value': f'₹{surplus_yr:,.0f}', 'color': 'purple'},
        ],
        'table': {
            'headers': ['Where Loan % Goes', '% a Year', 'Share'],
            'rows': breakdown,
        },
        'scenarios': {
            'title': 'If the Loan Book Is',
            'headers': ['Loan Book', 'Surplus/Year', 'Surplus/Month'],
            'rows': scenarios,
        },
        'insights': [
            f'Net spread {net_spread}%: costs ₹{fixed_costs_yr:,.0f} - other income ₹{other_income_yr:,.0f} need a loan book of ₹{breakeven_book:,.0f}.',
            f'Book of ₹{loan_book:,.0f} is ₹{room:,.0f} ({safety_margin}%) above break-even; about {loans_needed} loans at the average size.'
            if room > 0
            else f'Book of ₹{loan_book:,.0f} is below break-even.',
        ],
        'inputs': [
            {
                'name': 'running_cost_month',
                'label': 'Running Cost/Month (₹)',
                'value': running_cost_month,
                'type': 'number',
                'step': '5000',
                'min': '0',
            },
            {
                'name': 'commission_month',
                'label': 'Agent Commission/Month (₹)',
                'value': commission_month,
                'type': 'number',
                'step': '1000',
                'min': '0',
            },
            {
                'name': 'other_income_month',
                'label': 'Other Income/Month (₹)',
                'value': other_income_month,
                'type': 'number',
                'step': '1000',
                'min': '0',
            },
            {
                'name': 'expected_loss',
                'label': 'Expected Loss (% of book)',
                'value': expected_loss,
                'type': 'number',
                'step': '0.5',
                'min': '0',
                'max': '10',
            },
        ],
    }


TOOL_FN[13] = _tool_13


# ── Tool 14: Member Statement ────────────────────────────────────
def _tool_14(request):
    from apps.accounting.models import JournalLine
    from apps.agents.models import PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.loans.models import LoanAccount
    from apps.members.models import Member
    from apps.savings.models import SavingsAccount
    from apps.shares.models import ShareHolding

    member_id = request.GET.get('member')
    members = Member.objects.filter(status='active').order_by('name')

    if not member_id:
        return {
            'tiles': [],
            'table': {'headers': [], 'rows': []},
            'scenarios': None,
            'insights': ['Select a member to view their statement.'],
            'inputs': [],
            'member_select': True,
            'members': members,
            'member': None,
        }

    try:
        member = Member.objects.get(pk=member_id)
    except Member.DoesNotExist:
        return {
            'tiles': [],
            'table': {'headers': [], 'rows': []},
            'scenarios': None,
            'insights': ['Member not found.'],
            'inputs': [],
            'member_select': True,
            'members': members,
            'member': None,
        }

    shares = ShareHolding.objects.filter(member=member, status='active')
    total_shares = sum(s.share_count for s in shares)
    total_share_amt = sum(s.total_amount for s in shares)

    savings = SavingsAccount.objects.filter(member=member, status='active')
    total_savings = sum(s.current_balance for s in savings)

    fds = FixedDeposit.objects.filter(member=member, status='active')
    total_fd = sum(f.deposit_amount for f in fds)

    rds = RecurringDeposit.objects.filter(member=member, status='active')
    today = date.today()
    total_rd = D0
    for r in rds:
        months = min(max((today - r.start_date).days // 30, 0), r.tenure_months)
        total_rd += r.monthly_installment * months

    pigmmy = PigmmyAccount.objects.filter(member=member, status='active')
    total_pigmmy = sum(p.current_balance for p in pigmmy)

    total_deposits = _d(total_savings + total_fd + total_rd + total_pigmmy)

    loan_accounts = LoanAccount.objects.filter(member=member, status='disbursed')
    total_loans = sum(la.outstanding_principal for la in loan_accounts)

    net_position = _d(total_deposits + total_share_amt - total_loans)

    fy_start = _fy_start()
    recent_entries = (
        JournalLine.objects.filter(
            account_number=member.member_no,
            journal_entry__entry_date__gte=fy_start,
            journal_entry__is_posted=True,
        )
        .select_related('journal_entry', 'gl_account')
        .order_by('-journal_entry__entry_date')[:20]
    )

    txn_rows = []
    for line in recent_entries:
        txn_rows.append(
            {
                'date': line.journal_entry.entry_date.strftime('%d-%b-%Y'),
                'particular': line.gl_account.name if line.gl_account else '—',
                'narration': line.narration or line.journal_entry.narration,
                'debit': _d(line.debit_amount) if line.debit_amount else '',
                'credit': _d(line.credit_amount) if line.credit_amount else '',
            }
        )

    deposits_detail = []
    for s in savings:
        deposits_detail.append({'type': 'Savings', 'account': s.account_no, 'balance': _d(s.current_balance)})
    for f in fds:
        deposits_detail.append({'type': 'FD', 'account': f.fd_no, 'balance': _d(f.deposit_amount)})
    for r in rds:
        months = min(max((today - r.start_date).days // 30, 0), r.tenure_months)
        deposits_detail.append({'type': 'RD', 'account': r.rd_no, 'balance': _d(r.monthly_installment * months)})
    for p in pigmmy:
        deposits_detail.append({'type': 'Pigmmy', 'account': p.account_no, 'balance': _d(p.current_balance)})

    loan_detail = []
    for la in loan_accounts:
        loan_detail.append(
            {
                'type': la.loan_product.name,
                'account': la.loan_no,
                'sanctioned': _d(la.disbursed_amount or la.approved_amount or 0),
                'outstanding': _d(la.outstanding_principal),
                'emi': _d(la.emi_amount or 0),
            }
        )

    fd_total_for_limit = sum(f.deposit_amount for f in fds.filter(loan_against=True))
    loan_limit_on_fd = _d(fd_total_for_limit * Decimal('90') / D100)

    return {
        'tiles': [
            {'label': 'Member Since', 'value': member.join_date.strftime('%d-%b-%Y'), 'color': 'blue'},
            {'label': 'Total Shares', 'value': total_shares, 'color': 'indigo'},
            {'label': 'Total Deposits', 'value': f'₹{total_deposits:,.0f}', 'color': 'green'},
            {'label': 'Total Loans', 'value': f'₹{_d(total_loans):,.0f}', 'color': 'red'},
            {'label': 'Net Position', 'value': f'₹{net_position:,.0f}', 'color': 'teal'},
            {'label': 'Loan Limit on FD', 'value': f'₹{loan_limit_on_fd:,.0f}', 'color': 'purple'},
        ],
        'table': {
            'headers': ['Date', 'Particular', 'Narration', 'Debit', 'Credit'],
            'rows': txn_rows,
        },
        'scenarios': None,
        'insights': [
            f'{member.name} has been a member since {member.join_date.strftime("%d-%b-%Y")}.',
            f'Net position: ₹{net_position:,.0f} (deposits ₹{total_deposits:,.0f} - loans ₹{_d(total_loans):,.0f}).',
        ],
        'inputs': [],
        'member_select': True,
        'members': members,
        'member': member,
        'shares_detail': [{'count': s.share_count, 'amount': _d(s.total_amount)} for s in shares],
        'deposits_detail': deposits_detail,
        'loan_detail': loan_detail,
    }


TOOL_FN[14] = _tool_14


# ── Tool 15: Dashboard ──────────────────────────────────────────
def _tool_15(request):
    from apps.accounting.models import ChartOfAccounts, JournalLine
    from apps.agents.models import Agent, PigmmyAccount
    from apps.deposits.models import FixedDeposit, RecurringDeposit
    from apps.loans.models import LoanAccount
    from apps.members.models import Member
    from apps.savings.models import SavingsAccount
    from apps.shares.models import ShareHolding

    today = date.today()
    fy_start = _fy_start()

    total_members = Member.objects.filter(status='active').count()

    loan_book = LoanAccount.objects.filter(status='disbursed').aggregate(
        t=Coalesce(Sum('outstanding_principal'), D0),
    )['t']

    sav_total = SavingsAccount.objects.filter(status='active').aggregate(
        t=Coalesce(Sum('current_balance'), D0),
    )['t']
    fd_total = FixedDeposit.objects.filter(status='active').aggregate(
        t=Coalesce(Sum('deposit_amount'), D0),
    )['t']
    rd_qs = RecurringDeposit.objects.filter(status='active')
    rd_total = D0
    for r in rd_qs:
        months = min(max((today - r.start_date).days // 30, 0), r.tenure_months)
        rd_total += r.monthly_installment * months
    pig_total = PigmmyAccount.objects.filter(status='active').aggregate(
        t=Coalesce(Sum('current_balance'), D0),
    )['t']
    total_deposits = _d(sav_total + fd_total + rd_total + pig_total)

    share_capital = ShareHolding.objects.filter(status='active').aggregate(
        t=Coalesce(Sum('total_amount'), D0),
    )['t']

    overdue_loans = LoanAccount.objects.filter(status='disbursed', overdue_days__gt=0)
    past_due_amount = overdue_loans.aggregate(t=Coalesce(Sum('outstanding_principal'), D0))['t']
    npa_pct = _pct(past_due_amount, loan_book)

    income_heads = set(
        ChartOfAccounts.objects.filter(account_group='income', is_active=True).values_list('id', flat=True)
    )
    expense_heads = set(
        ChartOfAccounts.objects.filter(account_group='expense', is_active=True).values_list('id', flat=True)
    )
    monthly_data = (
        JournalLine.objects.filter(
            journal_entry__entry_date__gte=fy_start,
            journal_entry__entry_date__lte=today,
            journal_entry__is_posted=True,
        )
        .annotate(month=TruncMonth('journal_entry__entry_date'))
        .values('month', 'gl_account_id')
        .annotate(
            debit=Coalesce(Sum('debit_amount'), D0),
            credit=Coalesce(Sum('credit_amount'), D0),
        )
    )
    months_map = {}
    for item in monthly_data:
        m = item['month']
        if m not in months_map:
            months_map[m] = {'income': D0, 'expense': D0}
        net = item['credit'] - item['debit']
        if item['gl_account_id'] in income_heads:
            months_map[m]['income'] += net
        elif item['gl_account_id'] in expense_heads:
            months_map[m]['expense'] += abs(net)

    mis_rows = []
    for m in sorted(months_map.keys()):
        d = months_map[m]
        surplus = d['income'] - d['expense']
        mis_rows.append(
            {
                'month': m.strftime('%b %Y'),
                'income': _d(d['income']),
                'expense': _d(d['expense']),
                'surplus': _d(surplus),
            }
        )

    n = max(len(mis_rows), 1)
    avg_surplus = _d(sum(r['surplus'] for r in mis_rows) / n)

    cash_heads = ChartOfAccounts.objects.filter(
        account_group='asset',
        is_active=True,
    ).filter(Q(account_type='cash') | Q(name__icontains='cash'))
    bank_heads = ChartOfAccounts.objects.filter(
        account_group='asset',
        is_active=True,
    ).filter(Q(account_type='bank') | Q(related_table_name='bank'))
    cash_bank = (
        cash_heads.aggregate(t=Coalesce(Sum('current_balance'), D0))['t']
        + bank_heads.aggregate(t=Coalesce(Sum('current_balance'), D0))['t']
    )

    agents_count = Agent.objects.filter(status='active').count()

    w = LoanAccount.objects.filter(status='disbursed').aggregate(
        w=Sum(F('outstanding_principal') * F('interest_rate')),
    )
    loan_yield = _safe_div(w['w'] or 0, loan_book) if loan_book else D0
    dep_interest_yr = D0
    sav_rate = SavingsAccount.objects.filter(status='active').aggregate(r=Coalesce(Avg('interest_rate'), D0))['r']
    dep_interest_yr += sav_total * sav_rate / D100
    fd_rate = FixedDeposit.objects.filter(status='active').aggregate(r=Coalesce(Avg('interest_rate'), D0))['r']
    dep_interest_yr += fd_total * fd_rate / D100
    rd_rate = RecurringDeposit.objects.filter(status='active').aggregate(r=Coalesce(Avg('interest_rate'), D0))['r']
    dep_interest_yr += rd_total * rd_rate / D100
    pig_rate = PigmmyAccount.objects.filter(status='active').aggregate(r=Coalesce(Avg('interest_rate'), D0))['r']
    dep_interest_yr += pig_total * pig_rate / D100
    deposit_cost_pct = _pct(dep_interest_yr, total_deposits) if total_deposits else D0
    spread = _d(loan_yield - deposit_cost_pct)
    loans_to_deposits = _pct(loan_book, total_deposits)

    total_collection = D0
    from apps.agents.models import AgentCollection

    month_start = today.replace(day=1)
    total_collection = AgentCollection.objects.filter(
        collection_date__gte=month_start,
        collection_date__lte=today,
    ).aggregate(t=Coalesce(Sum('collected_amount'), D0))['t']

    key_numbers = [
        {'tool': '01', 'area': 'Shares', 'metric': 'Share Capital', 'value': f'₹{_d(share_capital):,.0f}'},
        {'tool': '04', 'area': 'Loans', 'metric': 'Loan Book', 'value': f'₹{_d(loan_book):,.0f}'},
        {'tool': '05', 'area': 'Spread', 'metric': 'Interest Spread', 'value': f'{spread}%'},
        {'tool': '06', 'area': 'Past Due', 'metric': 'Past Due Share', 'value': f'{npa_pct}%'},
        {'tool': '07', 'area': 'Agents', 'metric': 'Collection/Month', 'value': f'₹{_d(total_collection):,.0f}'},
        {'tool': '08', 'area': 'Liquidity', 'metric': 'Liquid Money', 'value': f'₹{_d(cash_bank):,.0f}'},
        {'tool': '12', 'area': 'Surplus', 'metric': 'Surplus/Month', 'value': f'₹{avg_surplus:,.0f}'},
    ]

    return {
        'tiles': [
            {'label': 'Members', 'value': total_members, 'color': 'blue'},
            {'label': 'Loan Book', 'value': f'₹{_d(loan_book):,.0f}', 'color': 'green'},
            {'label': 'Deposits', 'value': f'₹{total_deposits:,.0f}', 'color': 'indigo'},
            {'label': 'Surplus/Month', 'value': f'₹{avg_surplus:,.0f}', 'color': 'teal'},
            {'label': 'Past Due', 'value': f'{npa_pct}%', 'color': 'red' if npa_pct > 5 else 'amber'},
            {'label': 'Loans/Deposits', 'value': f'{loans_to_deposits}%', 'color': 'purple'},
        ],
        'table': {
            'headers': ['Month', 'Income', 'Expense', 'Surplus'],
            'rows': mis_rows,
        },
        'key_numbers': key_numbers,
        'scenarios': None,
        'insights': [
            f'{total_members} members, {agents_count} agents. Share capital ₹{_d(share_capital):,.0f}.',
            f'Loan book ₹{_d(loan_book):,.0f} ({loans_to_deposits}% of deposits). Spread {spread}%.',
            f'Past due {npa_pct}% of the book. Surplus ₹{avg_surplus:,.0f}/month.',
        ],
        'inputs': [],
    }


TOOL_FN[15] = _tool_15


# ── Main View ────────────────────────────────────────────────────
@auditor_or_above
def toolkit_view(request):
    try:
        tool_num = int(request.GET.get('tool', '15'))
    except (ValueError, TypeError):
        tool_num = 15
    if tool_num not in TOOL_FN:
        tool_num = 15

    tool_fn = TOOL_FN[tool_num]
    tool_name = dict(TOOLS).get(tool_num, '')
    data = tool_fn(request)

    return render(
        request,
        'reports/toolkit.html',
        {
            'tool_num': tool_num,
            'tool_name': tool_name,
            'tools': TOOLS,
            'data': data,
        },
    )
