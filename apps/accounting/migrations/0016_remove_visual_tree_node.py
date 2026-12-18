from django.db import migrations


def remove_visual_node(apps, schema_editor):
    """Remove the stale A001 'VISUAL' tree node that is no longer used."""
    ChartOfAccounts = apps.get_model('accounting', 'ChartOfAccounts')
    visual = ChartOfAccounts.objects.filter(code='A001').first()
    if not visual:
        return
    # Reparent any children of A001 to have no parent (they'll be reparented
    # by _reparent_orphan_roots on next view load)
    ChartOfAccounts.objects.filter(parent=visual).update(parent=None)
    visual.delete()


class Migration(migrations.Migration):
    dependencies = [
        ('accounting', '0015_rename_gl_codes_to_letter_prefix'),
    ]

    operations = [
        migrations.RunPython(remove_visual_node, migrations.RunPython.noop),
    ]
