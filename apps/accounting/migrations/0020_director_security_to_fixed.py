from django.db import migrations


def fix_l050(apps, schema_editor):
    ChartOfAccounts = apps.get_model('accounting', 'ChartOfAccounts')
    ChartOfAccounts.objects.filter(code='L050').update(related_table_name='fixed')


def revert_l050(apps, schema_editor):
    ChartOfAccounts = apps.get_model('accounting', 'ChartOfAccounts')
    ChartOfAccounts.objects.filter(code='L050').update(related_table_name='security')


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0019_load_sawitribai_legacy_heads'),
    ]

    operations = [
        migrations.RunPython(fix_l050, revert_l050),
    ]
