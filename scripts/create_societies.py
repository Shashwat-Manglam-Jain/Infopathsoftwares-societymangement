"""Run on production: python manage.py shell < scripts/create_societies.py"""

from apps.tenants.models import Domain, Society
from django.contrib.auth import get_user_model
from django_tenants.utils import schema_context

User = get_user_model()

# Delete ALL existing societies
print('Deleting existing societies...')
for s in Society.objects.all():
    print(f'  Dropping: {s.schema_name} ({s.name})')
    Domain.objects.filter(tenant=s).delete()
    s.delete(force_drop=True)

SOCIETIES = [
    ('mes', 'MES Employees Society', 'mes.infopathsolutions.in'),
    ('swami', 'Swami Vivekanand Society', 'swami.infopathsolutions.in'),
    ('sawitribai', 'Sawitribai Society', 'sawitribai.infopathsolutions.in'),
    ('santaji', 'Santaji Society', 'santaji.infopathsolutions.in'),
]

for schema, name, domain_name in SOCIETIES:
    print(f'\nCreating {name} (schema={schema})...')
    soc = Society(schema_name=schema, name=name)
    soc.save()
    Domain.objects.create(domain=domain_name, tenant=soc, is_primary=True)
    with schema_context(schema):
        if not User.objects.filter(username='admin').exists():
            admin = User.objects.create_superuser(username='admin', password='admin123')
            admin.role = 'admin'
            admin.save(update_fields=['role'])
    print(f'  OK -> https://{domain_name}')

print('\n=== Done ===')
for s in Society.objects.all():
    d = Domain.objects.filter(tenant=s).first()
    print(f'  {s.schema_name}: {s.name} -> {d.domain}')
