"""ECS Fargate worker: restore .bak → export ALL tables as JSON → upload to S3."""

import json
import os
import subprocess
import sys
import time
from datetime import date, datetime
from decimal import Decimal

S3_BUCKET = os.environ['S3_BUCKET']
S3_PREFIX = os.environ['S3_PREFIX']
SA_PASSWORD = os.environ.get('MSSQL_SA_PASSWORD', 'Str0ng!Imp0rt#99')
DB_NAME = 'SocietyDB'
JSON_PATH = '/tmp/data.json'
BATCH_SIZE = 10000


def _json_serial(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, bytes):
        return obj.decode('utf-8', errors='replace')
    raise TypeError(f'Not serializable: {type(obj)}')


def update_status(s3, state, detail, **extra):
    body = json.dumps({'state': state, 'detail': detail, **extra})
    s3.put_object(Bucket=S3_BUCKET, Key=f'{S3_PREFIX}/status.json', Body=body)


def _write_rows_streaming(cur, fp):
    """Fetch rows in batches and write JSON array to file without holding all in memory."""
    fp.write('[')
    first = True
    total_rows = 0
    while True:
        rows = cur.fetchmany(BATCH_SIZE)
        if not rows:
            break
        for row in rows:
            if not first:
                fp.write(',')
            json.dump(row, fp, default=_json_serial, ensure_ascii=False)
            first = False
            total_rows += 1
    fp.write(']')
    return total_rows


def main():
    import boto3

    s3 = boto3.client('s3')

    try:
        update_status(s3, 'STARTING', 'Starting SQL Server...')

        proc = subprocess.Popen(
            ['/opt/mssql/bin/sqlservr'],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

        update_status(s3, 'DOWNLOADING', 'Downloading .bak from S3...')
        bak_path = '/var/opt/mssql/backup/society.bak'
        os.makedirs('/var/opt/mssql/backup', exist_ok=True)
        s3.download_file(S3_BUCKET, f'{S3_PREFIX}/society.bak', bak_path)

        update_status(s3, 'DOCKER_WAIT', 'Waiting for SQL Server to start...')
        import pymssql

        ready = False
        for _ in range(90):
            try:
                c = pymssql.connect(
                    server='localhost', user='sa', password=SA_PASSWORD, database='master', login_timeout=5
                )
                c.close()
                ready = True
                break
            except Exception:
                time.sleep(2)

        if not ready:
            raise RuntimeError('SQL Server did not start within 180 seconds.')

        update_status(s3, 'RESTORING', 'Reading backup structure...')
        conn = pymssql.connect(server='localhost', user='sa', password=SA_PASSWORD, database='master', login_timeout=10)
        conn.autocommit(True)
        cur = conn.cursor(as_dict=True)

        cur.execute("RESTORE FILELISTONLY FROM DISK = '/var/opt/mssql/backup/society.bak'")
        files = cur.fetchall()

        moves = []
        for f in files:
            logical = f['LogicalName']
            if f['Type'] == 'D':
                moves.append(f"MOVE '{logical}' TO '/var/opt/mssql/data/{DB_NAME}.mdf'")
            elif f['Type'] == 'L':
                moves.append(f"MOVE '{logical}' TO '/var/opt/mssql/data/{DB_NAME}_log.ldf'")
            elif f['Type'] == 'F':
                moves.append(f"MOVE '{logical}' TO '/var/opt/mssql/data/{DB_NAME}_ft'")

        update_status(s3, 'RESTORING', 'Restoring database...')
        restore_sql = f"RESTORE DATABASE [{DB_NAME}] FROM DISK = '/var/opt/mssql/backup/society.bak' WITH {', '.join(moves)}, REPLACE"
        cur.execute(restore_sql)
        while cur.nextset():
            pass
        conn.close()

        update_status(s3, 'EXPORTING', 'Discovering tables...')
        conn = pymssql.connect(server='localhost', user='sa', password=SA_PASSWORD, database=DB_NAME, login_timeout=10)
        cur = conn.cursor(as_dict=True)

        cur.execute(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_CATALOG = %s",
            (DB_NAME,),
        )
        all_tables = [row['TABLE_NAME'] for row in cur.fetchall()]
        print(f'Found {len(all_tables)} tables: {all_tables}')

        # Stream JSON to disk to avoid OOM on large databases
        with open(JSON_PATH, 'w') as fp:
            fp.write('{"version":1,"source":"fargate_bak_import","tables":')
            json.dump(all_tables, fp)

            total = len(all_tables)
            for i, table_name in enumerate(all_tables):
                update_status(
                    s3, 'EXPORTING', f'Exporting {table_name}... ({i + 1}/{total})', percent=int((i / total) * 80)
                )
                fp.write(f',{json.dumps(table_name)}:')
                try:
                    cur.execute(f'SELECT * FROM [{table_name}]')  # nosec B608
                    row_count = _write_rows_streaming(cur, fp)
                    print(f'Exported {table_name}: {row_count} rows')
                except Exception as e:
                    print(f'Warning: table {table_name} failed: {e}', file=sys.stderr)
                    fp.write('[]')

            fp.write('}')

        conn.close()

        update_status(s3, 'UPLOADING', 'Uploading JSON to S3...', percent=85)
        s3.upload_file(JSON_PATH, S3_BUCKET, f'{S3_PREFIX}/data.json')
        os.remove(JSON_PATH)

        update_status(s3, 'DONE', 'Export completed successfully.', percent=100)
        print('Export completed successfully.')

    except Exception as e:
        print(f'FATAL: {e}', file=sys.stderr)
        try:
            update_status(s3, 'FAILED', str(e))
        except Exception:
            pass
        sys.exit(1)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            pass


if __name__ == '__main__':
    main()
