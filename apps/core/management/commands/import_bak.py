"""Import .bak files via Fargate pipeline for one or all tenant societies.

Usage (single society):
    python3 manage.py import_bak --schema mes --bak /tmp/mes.bak

Usage (all 4 societies at once):
    python3 manage.py import_bak --all \
        --mes /tmp/mes.bak \
        --swami /tmp/swami.bak \
        --sawitribai /tmp/sawitribai.bak \
        --santaji /tmp/santaji.bak

Flow: upload .bak → S3 → trigger Fargate → poll for JSON → import into tenant schema.
"""

import json
import os
import sys
import time
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

SOCIETIES = {
    'mes': 'MES Employees Society',
    'swami': 'Swami Vivekanand Society',
    'sawitribai': 'Sawitribai Society',
    'santaji': 'Santaji Society',
}


class Command(BaseCommand):
    help = 'Import .bak files into tenant schemas via AWS Fargate.'

    def add_arguments(self, parser):
        parser.add_argument('--schema', help='Single tenant schema name (e.g. mes)')
        parser.add_argument('--bak', help='Path to .bak file (used with --schema)')
        parser.add_argument('--all', action='store_true', help='Import all 4 societies')
        parser.add_argument(
            '--from-s3',
            action='store_true',
            help='Import from existing data.json in S3 (skip upload & Fargate)',
        )
        for key in SOCIETIES:
            parser.add_argument(f'--{key}', help=f'.bak file for {SOCIETIES[key]}')

    def handle(self, *args, **options):
        self._check_config()

        if options.get('from_s3'):
            schemas = []
            if options.get('all'):
                schemas = list(SOCIETIES.keys())
            elif options.get('schema'):
                schemas = [options['schema']]
            else:
                raise CommandError('Use --from-s3 with --schema X or --all')
            for schema in schemas:
                self.stdout.write(f'\n{"=" * 60}')
                self.stdout.write(self.style.HTTP_INFO(f'  {SOCIETIES.get(schema, schema)} ({schema})'))
                self.stdout.write(f'{"=" * 60}')
                self._import_from_s3(schema)
            return

        if options['all']:
            jobs = []
            for key in SOCIETIES:
                bak_path = options.get(key)
                if bak_path:
                    if not os.path.isfile(bak_path):
                        raise CommandError(f'File not found: {bak_path}')
                    jobs.append((key, bak_path))
            if not jobs:
                raise CommandError('Provide at least one .bak file (e.g. --mes /tmp/mes.bak)')
            for schema, bak_path in jobs:
                self.stdout.write(f'\n{"=" * 60}')
                self.stdout.write(self.style.HTTP_INFO(f'  {SOCIETIES[schema]} ({schema})'))
                self.stdout.write(f'{"=" * 60}')
                self._run_import(schema, bak_path)
        elif options['schema'] and options['bak']:
            if not os.path.isfile(options['bak']):
                raise CommandError(f'File not found: {options["bak"]}')
            self._run_import(options['schema'], options['bak'])
        else:
            raise CommandError('Use --schema X --bak FILE  or  --all --mes FILE ...')

    def _check_config(self):
        missing = []
        if not settings.ECS_CLUSTER:
            missing.append('ECS_CLUSTER')
        if not settings.ECS_TASK_DEFINITION:
            missing.append('ECS_TASK_DEFINITION')
        if not settings.ECS_SUBNETS:
            missing.append('ECS_SUBNETS')
        if not settings.AWS_ACCESS_KEY_ID:
            missing.append('AWS_ACCESS_KEY_ID')
        if missing:
            raise CommandError(f'Missing env vars: {", ".join(missing)}')

    def _import_from_s3(self, schema):
        """Download existing data.json from S3 and import directly (no Fargate)."""
        import boto3
        from django.db import connection

        bucket = settings.AWS_STORAGE_BUCKET_NAME
        s3_prefix = f'imports/{schema}'
        json_key = f'{s3_prefix}/data.json'

        s3 = boto3.client(
            's3',
            region_name=settings.AWS_S3_REGION_NAME,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )

        try:
            s3.head_object(Bucket=bucket, Key=json_key)
        except Exception as exc:
            raise CommandError(f'No data.json found at s3://{bucket}/{json_key}') from exc

        self.stdout.write('  Downloading data.json from S3...')
        json_path = f'/tmp/import_{schema}_s3.json'  # nosec B108
        s3.download_file(bucket, json_key, json_path)
        self.stdout.write(self.style.SUCCESS('  Download complete.'))

        self.stdout.write(f'  Importing into schema "{schema}"...')
        self._import_json(schema, json_path)

        if os.path.exists(json_path):
            os.remove(json_path)
        connection.close()
        self.stdout.write(self.style.SUCCESS(f'  {SOCIETIES.get(schema, schema)} import complete!'))

    def _run_import(self, schema, bak_path):
        import boto3
        from django.db import connection

        bucket = settings.AWS_STORAGE_BUCKET_NAME
        task_id = uuid.uuid4().hex
        s3_prefix = f'imports/{task_id}'

        s3 = boto3.client(
            's3',
            region_name=settings.AWS_S3_REGION_NAME,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )
        ecs = boto3.client(
            'ecs',
            region_name=settings.AWS_S3_REGION_NAME,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )

        # Step 1: Upload .bak/.rar to S3
        bak_ext = os.path.splitext(bak_path)[1] or '.bak'
        self.stdout.write(f'  Uploading {bak_path} ({bak_ext}) to S3...')
        s3_key = f'{s3_prefix}/society{bak_ext}'
        s3.upload_file(bak_path, bucket, s3_key)
        self.stdout.write(self.style.SUCCESS('  Upload complete.'))

        # Step 2: Launch Fargate task
        self.stdout.write('  Starting Fargate task...')
        network_config = {
            'awsvpcConfiguration': {
                'subnets': settings.ECS_SUBNETS,
                'assignPublicIp': 'ENABLED',
            }
        }
        if settings.ECS_SECURITY_GROUP:
            network_config['awsvpcConfiguration']['securityGroups'] = [settings.ECS_SECURITY_GROUP]

        response = ecs.run_task(
            cluster=settings.ECS_CLUSTER,
            taskDefinition=settings.ECS_TASK_DEFINITION,
            launchType='FARGATE',
            count=1,
            networkConfiguration=network_config,
            overrides={
                'containerOverrides': [
                    {
                        'name': 'Main',
                        'environment': [
                            {'name': 'S3_BUCKET', 'value': bucket},
                            {'name': 'S3_PREFIX', 'value': s3_prefix},
                            {'name': 'BAK_EXT', 'value': bak_ext},
                        ],
                    }
                ]
            },
        )

        if not response.get('tasks'):
            failures = response.get('failures', [])
            reason = failures[0]['reason'] if failures else 'Unknown'
            raise CommandError(f'Fargate launch failed: {reason}')

        task_arn = response['tasks'][0]['taskArn']
        self.stdout.write(f'  Fargate task: {task_arn.split("/")[-1]}')

        # Step 3: Poll for completion
        status_key = f'{s3_prefix}/status.json'
        json_key = f'{s3_prefix}/data.json'
        max_wait = 900
        poll_interval = 15
        elapsed = 0

        while elapsed < max_wait:
            time.sleep(poll_interval)
            elapsed += poll_interval

            try:
                status_obj = s3.get_object(Bucket=bucket, Key=status_key)
                fargate_status = json.loads(status_obj['Body'].read().decode('utf-8'))
            except s3.exceptions.NoSuchKey:
                sys.stdout.write(f'\r  Waiting... ({elapsed}s)')
                sys.stdout.flush()
                continue
            except Exception:
                sys.stdout.write(f'\r  Waiting... ({elapsed}s)')
                sys.stdout.flush()
                continue

            state = fargate_status.get('state', '')
            detail = fargate_status.get('detail', '')

            if state == 'DONE':
                self.stdout.write(f'\n  {self.style.SUCCESS("Fargate export complete.")}')
                break
            if state == 'FAILED':
                raise CommandError(f'Fargate failed: {detail}')

            sys.stdout.write(f'\r  [{state}] {detail}')
            sys.stdout.flush()
        else:
            raise CommandError('Fargate timed out after 15 minutes.')

        # Step 4: Download JSON
        self.stdout.write('  Downloading JSON from S3...')
        json_path = f'/tmp/import_{task_id}.json'  # nosec B108
        s3.download_file(bucket, json_key, json_path)

        # Step 5: Import into tenant schema
        self.stdout.write(f'  Importing into schema "{schema}"...')
        self._import_json(schema, json_path)

        # Step 6: Cleanup S3
        for key in [s3_key, status_key, json_key]:
            try:
                s3.delete_object(Bucket=bucket, Key=key)
            except Exception:
                pass

        if os.path.exists(json_path):
            os.remove(json_path)

        connection.close()
        self.stdout.write(self.style.SUCCESS(f'  {SOCIETIES.get(schema, schema)} import complete!'))

    def _import_json(self, schema_name, json_path):
        file_size = os.path.getsize(json_path)
        if file_size > 500 * 1024 * 1024:
            self.stdout.write(f'  Large file ({file_size // (1024 * 1024)}MB) — using streaming import...')
            return self._import_json_streaming(schema_name, json_path)
        return self._import_json_small(schema_name, json_path)

    def _extract_table_mmap(self, mm, table_name):
        """Extract a single table's row array from a memory-mapped JSON file."""
        key = f'"{table_name}"'.encode()
        pos = 0
        while True:
            pos = mm.find(key, pos)
            if pos == -1:
                return None
            if pos > 0 and mm[pos - 1] not in (ord(','), ord('{')):
                pos += len(key)
                continue
            after = pos + len(key)
            while after < len(mm) and mm[after] in (ord(' '), ord('\t'), ord('\n')):
                after += 1
            if after >= len(mm) or mm[after] != ord(':'):
                pos += len(key)
                continue
            after += 1
            while after < len(mm) and mm[after] in (ord(' '), ord('\t'), ord('\n')):
                after += 1
            if after >= len(mm) or mm[after] != ord('['):
                pos += len(key)
                continue
            end = self._find_array_end(mm, after)
            if end == -1:
                return None
            return json.loads(mm[after : end + 1])

    def _find_array_end(self, mm, start):
        """Find matching ] for [ at start, respecting JSON strings."""
        chunk_size = 1024 * 1024
        depth = 0
        in_str = False
        esc = False
        pos = start
        while pos < len(mm):
            end = min(pos + chunk_size, len(mm))
            chunk = mm[pos:end]
            for i, b in enumerate(chunk):
                if esc:
                    esc = False
                    continue
                if b == ord('\\') and in_str:
                    esc = True
                    continue
                if b == ord('"'):
                    in_str = not in_str
                    continue
                if in_str:
                    continue
                if b == ord('['):
                    depth += 1
                elif b == ord(']'):
                    depth -= 1
                    if depth == 0:
                        return pos + i
            pos = end
        return -1

    def _import_json_streaming(self, schema_name, json_path):
        """Import from large JSON using mmap — extracts only needed tables."""
        import mmap

        from django.apps import apps
        from django.contrib.auth import get_user_model
        from django.db import connection, transaction
        from django_tenants.utils import schema_context

        from apps.core.views import (
            _CUSTOM_TABLES,
            _FARGATE_MATCH_KEY,
            _FARGATE_TABLE_MAP,
            _coerce_field_values,
            _import_custom_tables,
            _map_fargate_row,
            _prepare_fargate_row,
            _resolve_head_fks,
        )

        with open(json_path, 'rb') as f:
            mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)

            if mm.find(b'"fargate_bak_import"') == -1:
                mm.close()
                raise CommandError('JSON is not a Fargate export (missing source marker).')

            head_master_rows = None
            imported_models = []
            table_count = 0

            with schema_context(schema_name):
                user_model = get_user_model()
                admin_user = user_model.objects.filter(is_superuser=True).first()
                if not admin_user:
                    admin_user = user_model.objects.create_superuser(username='admin', password='admin123')
                    admin_user.role = 'admin'
                    admin_user.save(update_fields=['role'])
                admin_id = admin_user.pk

                from apps.branches.models import Branch

                branch, _ = Branch.objects.get_or_create(
                    branch_code='HO',
                    defaults={'branch_name': 'Head Office'},
                )

                for sql_table, model_path, col_map in _FARGATE_TABLE_MAP:
                    if col_map is None or model_path == '_skip':
                        continue
                    app_label, model_name = model_path.rsplit('.', 1)
                    try:
                        model_cls = apps.get_model(app_label, model_name)
                    except LookupError:
                        continue

                    self.stdout.write(f'    Extracting {sql_table}...', ending='')
                    rows = self._extract_table_mmap(mm, sql_table)
                    if not rows:
                        self.stdout.write(' not found or empty')
                        continue

                    if sql_table == 'HEAD_MASTER':
                        head_master_rows = rows

                    label = sql_table.replace('_', ' ').title()
                    self.stdout.write(f' {len(rows)} rows')
                    self.stdout.write(f'    {label}: importing...', ending='')
                    created = updated = skipped = 0
                    valid_fields = {f.attname for f in model_cls._meta.get_fields() if hasattr(f, 'column')}
                    match_field = _FARGATE_MATCH_KEY.get(sql_table)

                    for row in rows:
                        clean_row = _map_fargate_row(row, col_map)
                        _prepare_fargate_row(sql_table, clean_row, row, branch.id, admin_id)
                        _coerce_field_values(model_cls, clean_row)
                        clean_row = {k: v for k, v in clean_row.items() if k in valid_fields}
                        if not clean_row:
                            skipped += 1
                            continue
                        pk_val = clean_row.pop('id', None)
                        try:
                            with transaction.atomic():
                                if pk_val is not None:
                                    _, is_new = model_cls.objects.update_or_create(
                                        id=pk_val,
                                        defaults=clean_row,
                                    )
                                elif match_field and match_field in clean_row:
                                    match_val = clean_row.pop(match_field)
                                    _, is_new = model_cls.objects.update_or_create(
                                        **{match_field: match_val},
                                        defaults=clean_row,
                                    )
                                else:
                                    model_cls.objects.create(**clean_row)
                                    is_new = True
                                if is_new:
                                    created += 1
                                else:
                                    updated += 1
                        except Exception as e:
                            skipped += 1
                            if skipped <= 3:
                                self.stderr.write(f'\n      Skip: {e}')

                    self.stdout.write(f' {created} new, {updated} updated, {skipped} skipped')
                    imported_models.append(model_cls)
                    table_count += 1
                    del rows

                if head_master_rows:
                    _resolve_head_fks({'HEAD_MASTER': head_master_rows})

                self.stdout.write('    Importing custom tables (streaming)...')
                custom_data = {}
                custom_tables = list(_CUSTOM_TABLES)
                for fy_suffix in ['202425', '202526', '202627']:
                    cbook_name = f'CBook{fy_suffix}'
                    if cbook_name not in custom_tables:
                        custom_tables.append(cbook_name)
                for tbl in custom_tables:
                    self.stdout.write(f'    Extracting {tbl}...', ending='')
                    tbl_rows = self._extract_table_mmap(mm, tbl)
                    if tbl_rows:
                        self.stdout.write(f' {len(tbl_rows)} rows')
                        custom_data[tbl] = tbl_rows
                    else:
                        self.stdout.write(' not found or empty')
                    del tbl_rows

                def _log(msg, *a):
                    self.stdout.write(f'    {msg % a}')

                _import_custom_tables(custom_data, branch.id, admin_id, log_fn=_log)
                del custom_data

                for model_cls in imported_models:
                    try:
                        table = model_cls._meta.db_table
                        with connection.cursor() as cur:
                            cur.execute(
                                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "  # nosec B608
                                f'COALESCE(MAX(id), 1)) FROM {table}'
                            )
                    except Exception:
                        pass

                for tbl in [
                    'dayend_dayendlog',
                    'accounting_cashbookmaster',
                    'accounting_journalentry',
                    'accounting_journalline',
                ]:
                    try:
                        with connection.cursor() as cur:
                            cur.execute(
                                f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE(MAX(id), 1)) FROM {tbl}"  # nosec B608
                            )
                    except Exception:
                        pass

            mm.close()

        self.stdout.write(
            self.style.SUCCESS(f'    Done — {table_count} standard + custom tables imported (streaming).')
        )

    def _import_json_small(self, schema_name, json_path):
        from django.apps import apps
        from django.contrib.auth import get_user_model
        from django.db import connection, transaction
        from django_tenants.utils import schema_context

        from apps.core.views import (
            _FARGATE_MATCH_KEY,
            _FARGATE_TABLE_MAP,
            _coerce_field_values,
            _import_custom_tables,
            _map_fargate_row,
            _prepare_fargate_row,
            _resolve_head_fks,
        )

        with open(json_path) as f:
            data = json.load(f)

        if data.get('source') != 'fargate_bak_import':
            raise CommandError('JSON is not a Fargate export (missing source marker).')

        import_items = []
        for sql_table, model_path, col_map in _FARGATE_TABLE_MAP:
            if sql_table not in data or not data[sql_table] or col_map is None:
                continue
            if model_path == '_skip':
                continue
            app_label, model_name = model_path.rsplit('.', 1)
            try:
                model_cls = apps.get_model(app_label, model_name)
            except LookupError:
                continue
            import_items.append((sql_table, model_cls, col_map, data[sql_table]))

        if not import_items:
            raise CommandError('No importable tables found in JSON.')

        with schema_context(schema_name):
            user_model = get_user_model()
            admin_user = user_model.objects.filter(is_superuser=True).first()
            if not admin_user:
                admin_user = user_model.objects.create_superuser(username='admin', password='admin123')
                admin_user.role = 'admin'
                admin_user.save(update_fields=['role'])
            admin_id = admin_user.pk

            from apps.branches.models import Branch

            branch, _ = Branch.objects.get_or_create(
                branch_code='HO',
                defaults={'branch_name': 'Head Office'},
            )

            for sql_table, model_cls, col_map, rows in import_items:
                label = sql_table.replace('_', ' ').title()
                self.stdout.write(f'    {label}: {len(rows)} rows...', ending='')
                created = updated = skipped = 0
                valid_fields = {f.attname for f in model_cls._meta.get_fields() if hasattr(f, 'column')}
                match_field = _FARGATE_MATCH_KEY.get(sql_table)

                for row in rows:
                    clean_row = _map_fargate_row(row, col_map)
                    _prepare_fargate_row(sql_table, clean_row, row, branch.id, admin_id)
                    _coerce_field_values(model_cls, clean_row)
                    clean_row = {k: v for k, v in clean_row.items() if k in valid_fields}
                    if not clean_row:
                        skipped += 1
                        continue
                    pk_val = clean_row.pop('id', None)
                    try:
                        with transaction.atomic():
                            if pk_val is not None:
                                _, is_new = model_cls.objects.update_or_create(
                                    id=pk_val,
                                    defaults=clean_row,
                                )
                            elif match_field and match_field in clean_row:
                                match_val = clean_row.pop(match_field)
                                _, is_new = model_cls.objects.update_or_create(
                                    **{match_field: match_val},
                                    defaults=clean_row,
                                )
                            else:
                                model_cls.objects.create(**clean_row)
                                is_new = True
                            if is_new:
                                created += 1
                            else:
                                updated += 1
                    except Exception as e:
                        skipped += 1
                        if skipped <= 3:
                            self.stderr.write(f'\n      Skip: {e}')

                self.stdout.write(f' {created} new, {updated} updated, {skipped} skipped')

            _resolve_head_fks(data)

            self.stdout.write('    Importing custom tables...')

            def _log(msg, *a):
                self.stdout.write(f'    {msg % a}')

            _import_custom_tables(data, branch.id, admin_id, log_fn=_log)

            for _sql_table, model_cls, _col_map, _rows in import_items:
                try:
                    table = model_cls._meta.db_table
                    with connection.cursor() as cur:
                        cur.execute(
                            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE(MAX(id), 1)) FROM {table}"  # nosec B608
                        )
                except Exception:
                    pass

            for tbl in [
                'dayend_dayendlog',
                'accounting_cashbookmaster',
                'accounting_journalentry',
                'accounting_journalline',
            ]:
                try:
                    with connection.cursor() as cur:
                        cur.execute(
                            f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE(MAX(id), 1)) FROM {tbl}"  # nosec B608
                        )
                except Exception:
                    pass

        self.stdout.write(self.style.SUCCESS(f'    Done — {len(import_items)} standard + custom tables imported.'))
