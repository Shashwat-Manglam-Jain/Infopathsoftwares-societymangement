from django.db import migrations


def align_codes(apps, schema_editor):
    """Align COA codes with legacy head_master format.

    The actual alignment is handled by setup_chart_of_accounts(force=True)
    in initial_coa.py which creates/updates heads with the correct codes.
    This migration exists only to record that the alignment step has been
    applied to each schema.
    """


def reverse_codes(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0016_remove_visual_tree_node'),
    ]

    operations = [
        migrations.RunPython(align_codes, reverse_codes),
    ]
