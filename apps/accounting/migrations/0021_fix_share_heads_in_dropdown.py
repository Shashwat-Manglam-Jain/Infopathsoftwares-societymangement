from django.db import migrations


def fix_share_heads(apps, schema_editor):
    COA = apps.get_model('accounting', 'ChartOfAccounts')

    # L501, L501A are capital heads — keep active but remove from general
    # account dropdown by changing related_table_name from 'shares' to
    # 'share_capital'.
    COA.objects.filter(code__in=['L501', 'L501A']).update(
        related_table_name='share_capital',
    )

    # L511 "Dividend" duplicates L047 "DIVIDEND" — deactivate it.
    COA.objects.filter(code='L511').update(is_active=False)


def revert(apps, schema_editor):
    COA = apps.get_model('accounting', 'ChartOfAccounts')
    COA.objects.filter(code__in=['L501', 'L501A']).update(
        related_table_name='shares',
    )
    COA.objects.filter(code='L511').update(is_active=True)


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0020_director_security_to_fixed'),
    ]

    operations = [
        migrations.RunPython(fix_share_heads, revert, elidable=True),
    ]
