from django.db import migrations


def fix_head_data(apps, schema_editor):
    COA = apps.get_model('accounting', 'ChartOfAccounts')

    def get(code):
        return COA.objects.filter(code=code).first()

    def move(codes, new_parent_code):
        parent = get(new_parent_code)
        if not parent:
            return
        COA.objects.filter(code__in=codes).update(parent=parent)

    def fix_related(code, new_rel):
        COA.objects.filter(code=code).update(related_table_name=new_rel)

    # ── Assets: Move bank SB/CA/OD accounts → S003 (Bank Accounts) ──
    move(
        ['S019', 'S020', 'S021', 'S022', 'S023', 'S047', 'S051',
         'S053', 'S055', 'S057', 'S059', 'S065', 'S069'],
        'S003',
    )

    # ── Assets: Create FD Investment group under S009 (Investments) ──
    investments = get('S009')
    if investments:
        fd_group, _ = COA.objects.get_or_create(
            code='S009A',
            defaults={
                'name': 'FD/RD Investment Accounts',
                'account_group': 'asset',
                'parent': investments,
                'related_table_name': 'group',
                'allow_transactions': False,
                'is_active': True,
                'display_order': 0,
                'report_position': 'balance_sheet',
            },
        )
        COA.objects.filter(
            code__in=['S024', 'S026', 'S029', 'S048', 'S049', 'S054',
                      'S058', 'S063', 'S064', 'S066', 'S067'],
        ).update(parent=fd_group)

    # ── Assets: Move FIXED ASSET group → S004 (Fixed Assets) ──
    move(['S031', 'S036'], 'S004')

    # ── Assets: Move OTHER RECEIVABLES → S006 ──
    move(['S037'], 'S006')

    # ── Assets: Move LOAN AGAINST GOLD → S010 (Loans & Advances) ──
    move(['S068'], 'S010')

    # ── Assets: Deactivate VISUAL tree remnants (may have journal lines) ──
    COA.objects.filter(code__in=['A001', 'B000', 'B001']).update(
        is_active=False, parent=None,
    )

    # ── Liabilities: Move P&L and Dividend groups → L500 (Capital & Reserves) ──
    move(['L043', 'L046', 'L048'], 'L500')

    # ── Liabilities: Move FIXED ASSET SALE ADVANCE → L021 ──
    move(['L056'], 'L021')

    # ── Liabilities: Deactivate duplicate NOMINAL SHARE HOLDER (L501A exists) ──
    COA.objects.filter(code='L063').update(is_active=False)

    # ── Expenses: Move groups from under E007 → E001 (Expenses root) ──
    move(['E008', 'E009', 'E066', 'E072'], 'E001')

    # ── Income: Move bank interest heads → I020 (Bank Interest Received) ──
    move(['I036', 'I040', 'I043'], 'I020')

    # ── Income: Move misc heads from wrong parents → I001 (Income root) ──
    move(['I034', 'I037', 'I038', 'I039', 'I042'], 'I001')

    # ── Delete junk/test data and old-style duplicates (no journal lines) ──
    COA.objects.filter(code__in=['L514', 'L513', 'L002', 'L004', 'L005']).delete()

    # ── Fix wrong related_table_name values ──
    fix_related('S026', 'general')
    fix_related('S029', 'general')
    fix_related('S033', 'general')
    fix_related('S034', 'general')
    fix_related('S063', 'general')
    fix_related('E074', 'general')
    fix_related('I034', 'general')
    fix_related('I038', 'general')
    fix_related('I044', 'interest_received')
    fix_related('L026', 'general')
    fix_related('L035', 'interest_payable')
    fix_related('L057', 'general')
    fix_related('E063', 'general')


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0017_align_coa_codes_with_legacy'),
    ]

    operations = [
        migrations.RunPython(fix_head_data, migrations.RunPython.noop),
    ]
