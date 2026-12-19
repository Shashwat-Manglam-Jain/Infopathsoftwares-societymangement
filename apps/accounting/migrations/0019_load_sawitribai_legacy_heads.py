from decimal import Decimal

from django.db import migrations

# (code, name, group, parent_code, related, report, allow_txn, opening, current)
LEGACY_HEADS = [
    ('E008', 'ADMINISTRATIVE EXPENSES', 'expense', 'E001', 'group', 'balance_sheet', False, 0, 0),
    ('E009', 'PROVISIONS', 'expense', 'E001', 'group', 'balance_sheet', False, 0, 0),
    ('E062', 'MEMBER WELFARE FUND EXPENSES', 'expense', 'E009', 'general', 'balance_sheet', True, 0, 0),
    ('E063', 'NPA PROVISSION EXPENSES', 'expense', 'E009', 'general', 'balance_sheet', True, 0, 0),
    ('E064', 'INCOME TAX EXPENSES', 'expense', 'E008', 'general', 'balance_sheet', True, 0, 0),
    ('E065', 'AGENT DEVELOPMENT EXPENSES', 'expense', 'E009', 'general', 'balance_sheet', True, 0, 0),
    ('E066', 'OTHER PROVISIONAL EXPENSES', 'expense', 'E001', 'group', 'balance_sheet', False, 0, 0),
    ('E067', 'COMPUTER SOFTWARE EXPENSES', 'expense', 'E066', 'general', 'balance_sheet', True, 0, 0),
    ('E068', 'PRINTER EXPENSES', 'expense', 'E066', 'general', 'balance_sheet', True, 0, 0),
    ('E069', 'CCTV CAMERA EXPENSES', 'expense', 'E066', 'general', 'balance_sheet', True, 0, 0),
    ('E070', 'CASH COUNTING MACHINE EXPENSES', 'expense', 'E066', 'general', 'balance_sheet', True, 0, 0),
    ('E071', 'TDS ON BANK FD', 'expense', 'E008', 'general', 'balance_sheet', True, 0, 0),
    ('E072', 'NIRMAL URBAN BANK OD INTT PAID', 'expense', 'E001', 'general', 'balance_sheet', True, 0, 0),
    ('E073', 'CO OPRATIVE SOCIETY CONTRIBUTION', 'expense', 'E009', 'general', 'balance_sheet', True, 0, 0),
    ('E074', 'BUILDING FUND PROVISION EXP', 'expense', 'E009', 'general', 'balance_sheet', True, 0, 0),
    ('I034', 'RRC ACCOUNT', 'income', 'I001', 'general', 'balance_sheet', True, 0, 0),
    ('I036', 'NIRMAL ARBAN CO OP BANK', 'income', 'I020', 'general', 'balance_sheet', True, 0, 0),
    ('I037', 'BANK CHARGE RECEIVED', 'income', 'I001', 'general', 'balance_sheet', True, 0, 0),
    ('I038', 'LOAN RECOVERY CHARGES RECEIVED', 'income', 'I001', 'general', 'balance_sheet', True, 0, 0),
    ('I039', 'FIXED ASSET SALE INTEREST PROFIT', 'income', 'I001', 'general', 'balance_sheet', True, 0, 0),
    ('I040', 'SADHNA SAHAKARI BANK SB INTT', 'income', 'I020', 'general', 'balance_sheet', True, 0, 0),
    ('I041', 'TDS RECEIVIED', 'income', 'I021', 'general', 'balance_sheet', True, 0, 0),
    ('I042', 'CHEQUE RETURN CHARGES RECEIVED', 'income', 'I001', 'general', 'balance_sheet', True, 0, 0),
    ('I043', 'THE MS STATE CO OP BANK CA AC', 'income', 'I020', 'general', 'balance_sheet', True, 0, 0),
    ('I044', 'FIXED DEPOSIT INTEREST RECOVERED', 'income', 'I002', 'interest_received', 'balance_sheet', True, 0, 0),
    ('L022', 'TRAINING FUND', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L023', 'AUDIT FEES', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L025', 'UTTAM JINDAGI', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L026', 'ELECTION FUND', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L035', 'FIXED DEPOSIT INTEREST PAYABLE', 'liability', 'L021', 'interest_payable', 'balance_sheet', True, 0, 0),
    ('L043', 'PROFIT AND LOSS', 'liability', 'L500', 'group', 'balance_sheet', False, 0, 0),
    ('L044', 'SANCHIT PROFIT', 'liability', 'L043', 'general', 'balance_sheet', True, 0, 0),
    ('L045', 'NPA PROFIT AND LOSS', 'liability', 'L043', 'general', 'balance_sheet', True, 0, 0),
    ('L046', 'DIVIDEND', 'liability', 'L500', 'group', 'balance_sheet', False, 0, 0),
    ('L047', 'DIVIDEND', 'liability', 'L046', 'shares', 'balance_sheet', True, 0, 0),
    ('L048', 'SOCIAL WELFARE FUND', 'liability', 'L500', 'general', 'balance_sheet', True, 0, 0),
    ('L054', 'EMPLOYEE BONUS FUND', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L055', 'AGENT DEVELOPMENT FUND', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L056', 'FIXED ASSET SALE ADVANCE RECEIVED', 'liability', 'L021', 'advance', 'balance_sheet', True, 0, 0),
    ('L057', 'LOAN RECOVERY PATHAK NIDHI', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L058', 'NPA PROVISION', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L059', 'OD AC NIRMAL URBAN BANK', 'liability', 'L051', 'bank', 'balance_sheet', True, 0, 0),
    ('L060', 'CO OPRATIVE SOCIETY FUND CONTIBUTION', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L061', 'BUILDING FUND PROVISION', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('L062', 'AGENT TDS PAYABLE', 'liability', 'L021', 'general', 'balance_sheet', True, 0, 0),
    ('S019', 'SB AC NAVODAY URBAN CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S020', 'SB AC THE YAWATMAL CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S021', 'SB AC TIRUPATI URBAN CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S022', 'CA AC THE MAHARASHTRA STATE CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S023', 'OD AC THE MAHARASHTRA STATE CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S024', 'FD AC THE YAWATAMAL URBAN CO OP BANK', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    ('S026', 'RD AC THE YAWATMAL URBAN CO OP BANK', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    (
        'S029',
        'THE MAHARASHTRA STATE CO OP BANK RESERVE FUND FD',
        'asset',
        'S009A',
        'general',
        'balance_sheet',
        True,
        0,
        0,
    ),
    ('S030', 'NAGPUR DIST SAHAKARI PATH SANSTHA SHARE AC', 'asset', 'S009', 'general', 'balance_sheet', True, 0, 0),
    ('S031', 'FIXED ASSET', 'asset', 'S004', 'group', 'balance_sheet', False, 0, 0),
    ('S032', 'FURNITURE', 'asset', 'S031', 'general', 'balance_sheet', True, 0, 0),
    ('S033', 'COMPUTER SOFTWARE', 'asset', 'S031', 'general', 'balance_sheet', True, 0, 0),
    ('S034', 'PRINTER', 'asset', 'S031', 'general', 'balance_sheet', True, 0, 0),
    ('S035', 'CCTV CAMERA', 'asset', 'S031', 'general', 'balance_sheet', True, 0, 0),
    ('S036', 'SOCIETY FIXED ASSET', 'asset', 'S004', 'general', 'balance_sheet', True, 0, 0),
    ('S037', 'OTHER RECEIVABLES', 'asset', 'S006', 'general', 'balance_sheet', True, 0, 0),
    ('S038', 'ADVANCE DEPOSIT HOUSE OWNER', 'asset', 'S037', 'advance', 'balance_sheet', True, 0, 0),
    ('S039', 'ADVANCE DEPOSIT TELEPHONE', 'asset', 'S037', 'advance', 'balance_sheet', True, 0, 0),
    ('S040', 'SOFTWARE ADVANCE', 'asset', 'S037', 'advance', 'balance_sheet', True, 0, 0),
    ('S041', 'DATA ENTRY ADVANCE', 'asset', 'S037', 'advance', 'balance_sheet', True, 0, 0),
    ('S042', 'AUDIT FEE ADVANCE', 'asset', 'S037', 'advance', 'balance_sheet', True, 0, 0),
    ('S043', 'COURT FEES EXPENSES', 'asset', 'S037', 'general', 'balance_sheet', True, 0, 0),
    ('S044', 'ADVOCATE FEES EXPENSES', 'asset', 'S037', 'general', 'balance_sheet', True, 0, 0),
    ('S045', 'NOTICE FEE EXPENSES', 'asset', 'S037', 'general', 'balance_sheet', True, 0, 0),
    ('S047', 'CA AC NIRMAL ARBAN CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S048', 'FD AC NIRMAL URBAN CO OP BANK', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    (
        'S049',
        'FD AC MAHAKALI GRAMIN SAHAKARI PATH SANSTA NGP',
        'asset',
        'S009A',
        'general',
        'balance_sheet',
        True,
        0,
        0,
    ),
    ('S050', 'CASH COUNTING MACHINE', 'asset', 'S031', 'general', 'balance_sheet', True, 0, 0),
    ('S051', 'SB AC ICIC BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S052', 'RRC EXPENSES ADVANCE', 'asset', 'S037', 'advance', 'balance_sheet', True, 0, 0),
    ('S053', 'CA AC THE YAWATMAL CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S054', 'FD AC SADHNA SAHAKARI BANK LTD  AYODHYA NAGAR', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    ('S055', 'SB AC SADHNA SAHAKARI BANK LTD  AYODHYA NAGAR', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S056', 'ADVANCE ADR OFFICE', 'asset', 'S037', 'advance', 'balance_sheet', True, 0, 0),
    ('S057', 'NEW CA AC THE YAWATMAL CO OP BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S058', 'FD AC SHISHAK SAHAKARI BANK ITWARI BRANCH', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    ('S059', 'SB AC LATUR URBAN BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S061', 'THE MS STATE CO OP BANK INT RECEIVABLE', 'asset', 'S060', 'general', 'balance_sheet', True, 0, 0),
    ('S062', 'THE MS STATE CO OP BANK TDS RECEIVABLE', 'asset', 'S060', 'general', 'balance_sheet', True, 0, 0),
    ('S063', 'FD ARVIND SAHAKARI BANK', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    ('S064', 'FD AC SAMRUDHI SAHAKARI BANK', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    ('S065', 'CA AC LATUR URBAN BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
    ('S066', 'FD SWAYAMSHAKTI CO OP BANK', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    ('S067', 'FD AC LATUR URBAN BANK', 'asset', 'S009A', 'general', 'balance_sheet', True, 0, 0),
    ('S068', 'LOAN AGAINST GOLD', 'asset', 'S010', 'loan', 'balance_sheet', True, 0, 0),
    ('S069', 'ASU BANK', 'asset', 'S003', 'bank', 'balance_sheet', True, 0, 0),
]


def load_legacy_heads(apps, schema_editor):
    COA = apps.get_model('accounting', 'ChartOfAccounts')
    parent_cache = {}

    for code, name, group, parent_code, related, report, allow_txn, _ob, _cb in LEGACY_HEADS:
        if parent_code and parent_code not in parent_cache:
            parent_cache[parent_code] = COA.objects.filter(code=parent_code).first()

        parent = parent_cache.get(parent_code) if parent_code else None
        if parent_code and not parent:
            continue

        COA.objects.get_or_create(
            code=code,
            defaults={
                'name': name,
                'account_group': group,
                'parent': parent,
                'related_table_name': related,
                'report_position': report,
                'allow_transactions': allow_txn,
                'is_active': True,
                'display_order': 0,
                'opening_balance': Decimal('0'),
                'current_balance': Decimal('0'),
                'credit_balance': Decimal('0'),
                'debit_balance': Decimal('0'),
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0018_fix_head_parents_and_cleanup'),
    ]

    operations = [
        migrations.RunPython(load_legacy_heads, migrations.RunPython.noop),
    ]
