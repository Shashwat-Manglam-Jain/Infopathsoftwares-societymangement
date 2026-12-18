from django.db import migrations


def rename_codes_forward(apps, schema_editor):
    """Rename GL codes from numeric prefix (1/2/3/4) to letter prefix (S/L/I/E)."""
    ChartOfAccounts = apps.get_model('accounting', 'ChartOfAccounts')
    prefix_map = {'1': 'S', '2': 'L', '3': 'I', '4': 'E'}
    for head in ChartOfAccounts.objects.all():
        if head.code and head.code[0] in prefix_map:
            head.code = prefix_map[head.code[0]] + head.code[1:]
            head.save(update_fields=['code'])


def rename_codes_reverse(apps, schema_editor):
    """Reverse: letter prefix (S/L/I/E) back to numeric (1/2/3/4)."""
    ChartOfAccounts = apps.get_model('accounting', 'ChartOfAccounts')
    prefix_map = {'S': '1', 'L': '2', 'I': '3', 'E': '4'}
    for head in ChartOfAccounts.objects.all():
        if head.code and head.code[0] in prefix_map:
            head.code = prefix_map[head.code[0]] + head.code[1:]
            head.save(update_fields=['code'])


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0014_journalline_jl_account_number_idx'),
    ]

    operations = [
        migrations.RunPython(rename_codes_forward, rename_codes_reverse),
    ]
