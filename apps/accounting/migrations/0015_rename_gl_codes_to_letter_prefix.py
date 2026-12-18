from django.db import migrations


def rename_codes_forward(apps, schema_editor):
    """Rename GL codes from numeric prefix (1/2/3/4) to letter prefix (S/L/I/E).

    Handles production DBs that may already have some letter-prefix codes
    (e.g. from Sawitribai COA load) by skipping collisions.
    """
    ChartOfAccounts = apps.get_model('accounting', 'ChartOfAccounts')
    prefix_map = {'1': 'S', '2': 'L', '3': 'I', '4': 'E'}
    existing_codes = set(ChartOfAccounts.objects.values_list('code', flat=True))

    for head in ChartOfAccounts.objects.all():
        if head.code and head.code[0] in prefix_map:
            new_code = prefix_map[head.code[0]] + head.code[1:]
            if new_code not in existing_codes:
                existing_codes.discard(head.code)
                existing_codes.add(new_code)
                head.code = new_code
                head.save(update_fields=['code'])


def rename_codes_reverse(apps, schema_editor):
    """Reverse: letter prefix (S/L/I/E) back to numeric (1/2/3/4)."""
    ChartOfAccounts = apps.get_model('accounting', 'ChartOfAccounts')
    prefix_map = {'S': '1', 'L': '2', 'I': '3', 'E': '4'}
    existing_codes = set(ChartOfAccounts.objects.values_list('code', flat=True))

    for head in ChartOfAccounts.objects.all():
        if head.code and head.code[0] in prefix_map:
            new_code = prefix_map[head.code[0]] + head.code[1:]
            if new_code not in existing_codes:
                existing_codes.discard(head.code)
                existing_codes.add(new_code)
                head.code = new_code
                head.save(update_fields=['code'])


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0014_journalline_jl_account_number_idx'),
    ]

    operations = [
        migrations.RunPython(rename_codes_forward, rename_codes_reverse),
    ]
