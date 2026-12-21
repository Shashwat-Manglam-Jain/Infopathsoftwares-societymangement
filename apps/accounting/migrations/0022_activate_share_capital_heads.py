from django.db import migrations


def activate_share_capital(apps, schema_editor):
    COA = apps.get_model('accounting', 'ChartOfAccounts')
    COA.objects.filter(
        code__in=['L501', 'L501A'],
        related_table_name='share_capital',
    ).update(is_active=True)


def deactivate(apps, schema_editor):
    COA = apps.get_model('accounting', 'ChartOfAccounts')
    COA.objects.filter(
        code__in=['L501', 'L501A'],
        related_table_name='share_capital',
    ).update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0021_fix_share_heads_in_dropdown'),
    ]

    operations = [
        migrations.RunPython(activate_share_capital, deactivate, elidable=True),
    ]
