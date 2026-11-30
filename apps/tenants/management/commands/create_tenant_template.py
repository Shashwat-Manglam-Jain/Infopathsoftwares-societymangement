from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django_tenants.utils import schema_exists

TEMPLATE_SCHEMA = '_tenant_template'


class Command(BaseCommand):
    help = 'Create a template schema for fast tenant provisioning via clone.'

    def handle(self, *args, **options):
        if schema_exists(TEMPLATE_SCHEMA):
            self.stdout.write(f'{TEMPLATE_SCHEMA} already exists — drop it first to recreate.')
            return

        with connection.cursor() as cur:
            cur.execute(f'CREATE SCHEMA "{TEMPLATE_SCHEMA}"')

        call_command('migrate_schemas', schema_name=TEMPLATE_SCHEMA, verbosity=0)
        self.stdout.write(self.style.SUCCESS(f'Created {TEMPLATE_SCHEMA} with all tenant migrations.'))
