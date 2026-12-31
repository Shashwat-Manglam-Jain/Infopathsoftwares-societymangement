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
BAK_EXT = os.environ.get('BAK_EXT', '.bak')
SA_PASSWORD = os.environ.get('MSSQL_SA_PASSWORD', 'Str0ng!Imp0rt#99')
DB_NAME = 'SocietyDB'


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

        update_status(s3, 'DOWNLOADING', 'Downloading backup from S3...')
        os.makedirs('/var/opt/mssql/backup', exist_ok=True)
        bak_path = '/var/opt/mssql/backup/society.bak'
        dl_key = f'{S3_PREFIX}/society{BAK_EXT}'
        if BAK_EXT == '.rar':
            rar_path = '/var/opt/mssql/backup/society.rar'
            s3.download_file(S3_BUCKET, dl_key, rar_path)
            update_status(s3, 'EXTRACTING', 'Extracting .rar archive...')
            ret = subprocess.run(
                ['unrar', 'e', '-o+', rar_path, '/var/opt/mssql/backup/'],
                capture_output=True, text=True,
            )
            if ret.returncode != 0:
                raise RuntimeError(f'unrar failed: {ret.stderr}')
            os.remove(rar_path)
            extracted = [
                f for f in os.listdir('/var/opt/mssql/backup/')
                if f != 'society.rar'
            ]
            if not extracted:
                raise RuntimeError('No files found after extracting .rar')
            extracted_path = os.path.join('/var/opt/mssql/backup/', extracted[0])
            if extracted_path != bak_path:
                os.rename(extracted_path, bak_path)
            print(f'Extracted: {extracted[0]} -> society.bak')
        else:
            s3.download_file(S3_BUCKET, dl_key, bak_path)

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

        result = {'version': 1, 'source': 'fargate_bak_import', 'tables': all_tables}
        total = len(all_tables)
        for i, table_name in enumerate(all_tables):
            update_status(
                s3, 'EXPORTING', f'Exporting {table_name}... ({i + 1}/{total})', percent=int((i / total) * 80)
            )
            try:
                cur.execute(f'SELECT * FROM [{table_name}]')  # nosec B608
                rows = cur.fetchall()
                result[table_name] = rows
                cols = list(rows[0].keys()) if rows else []
                print(f'Exported {table_name}: {len(rows)} rows | cols={cols}')
            except Exception as e:
                print(f'Warning: table {table_name} failed: {e}', file=sys.stderr)
                result[table_name] = []

        conn.close()

        update_status(s3, 'UPLOADING', 'Uploading JSON to S3...', percent=85)
        json_data = json.dumps(result, default=_json_serial, ensure_ascii=False)
        s3.put_object(
            Bucket=S3_BUCKET,
            Key=f'{S3_PREFIX}/data.json',
            Body=json_data.encode('utf-8'),
            ContentType='application/json',
        )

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
