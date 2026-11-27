#!/usr/bin/env python3
"""Provision a bucket and import an app's S3 keypair into shared Garage."""

import argparse
import base64
import json
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request


def read_secret(kube: list[str], namespace: str, name: str, fields: list[str],
                required: bool = True) -> list[str] | None:
    result = subprocess.run(
        kube + ['-n', namespace, 'get', 'secret', name, '-o', 'json'],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        if not required and 'NotFound' in result.stderr:
            return None
        sys.exit(f'Could not read secret {namespace}/{name}: {result.stderr.strip()}')
    data = json.loads(result.stdout).get('data', {})
    try:
        return [base64.b64decode(data[field]).decode('utf-8').strip() for field in fields]
    except KeyError as err:
        sys.exit(f'Missing key {err} in secret {namespace}/{name}')


def port_forward(kube: list[str], namespace: str) -> tuple[subprocess.Popen, str]:
    process = subprocess.Popen(
        kube + ['-n', namespace, 'port-forward', '--address', '127.0.0.1', 'statefulset/garage', ':3903'],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    match = re.match(r'Forwarding from 127\.0\.0\.1:(\d+) ', process.stdout.readline())
    if not match:
        process.kill()
        sys.exit(f'kubectl port-forward failed: {process.communicate()[1].strip()}')
    return process, f'http://127.0.0.1:{match[1]}'


def admin(base: str, token: str, endpoint: str, params: dict | None = None,
          body: dict | None = None, missing_ok: bool = False) -> dict | None:
    """Call the Garage admin API; credentials travel only in headers and request bodies."""
    query = f'?{urllib.parse.urlencode(params)}' if params else ''
    request = urllib.request.Request(
        f'{base}/v2/{endpoint}{query}',
        data=None if body is None else json.dumps(body).encode('utf-8'),
        method='GET' if body is None else 'POST',
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        if missing_ok and err.code == 404:
            return None
        try:
            detail = json.loads(err.read()).get('message', '')
        except ValueError:
            detail = ''
        sys.exit(f'Garage {endpoint} failed: HTTP {err.code} {detail}')
    except urllib.error.URLError as err:
        sys.exit(f'Garage {endpoint} failed: {err.reason}')


def ensure_key(base: str, token: str, access_key: str, secret_key: str, name: str) -> None:
    key = admin(base, token, 'GetKeyInfo', {'id': access_key, 'showSecretKey': 'true'}, missing_ok=True)
    if key is None:
        admin(base, token, 'ImportKey', body={
            'accessKeyId': access_key,
            'secretAccessKey': secret_key,
            'name': name,
        })
        print(f'Imported key {name} ({access_key}).')
    elif key.get('secretAccessKey') != secret_key:
        sys.exit(
            f'Key {access_key} exists in Garage with a different secret. Garage cannot change a '
            'secret or reuse a key ID: give the Secret a new access key ID, rerun, then '
            'delete the old key.'
        )
    else:
        print(f'Key {access_key} already imported.')


def grant(base: str, token: str, bucket: dict, access_key: str, write: bool) -> None:
    admin(base, token, 'AllowBucketKey', body={
        'bucketId': bucket['id'],
        'accessKeyId': access_key,
        'permissions': {'read': True, 'write': write, 'owner': write},
    })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kube', required=True, help='kubectl command prefix')
    parser.add_argument('--garage-namespace', default='garage')
    parser.add_argument('--bucket', required=True, help='Garage bucket name')
    parser.add_argument('--secret-namespace', required=True, help='Namespace holding app Secret')
    parser.add_argument('--secret-name', required=True, help='Secret name with S3 credentials')
    parser.add_argument('--access-key-field', default='S3_ACCESS_KEY_ID')
    parser.add_argument('--secret-key-field', default='S3_SECRET_ACCESS_KEY')
    parser.add_argument('--key-name', required=True, help='Friendly key name in Garage')
    args = parser.parse_args()

    kube = shlex.split(args.kube)
    access_key, secret_key = read_secret(
        kube, args.secret_namespace, args.secret_name, [args.access_key_field, args.secret_key_field]
    )
    if not access_key or not secret_key:
        sys.exit(f'Empty S3 credentials in secret {args.secret_namespace}/{args.secret_name}')
    (token,) = read_secret(kube, args.garage_namespace, 'garage-secrets', ['GARAGE_ADMIN_TOKEN'])
    backup = read_secret(
        kube, args.garage_namespace, 'garage-backup',
        ['GARAGE_BACKUP_ACCESS_KEY_ID', 'GARAGE_BACKUP_SECRET_ACCESS_KEY'], required=False,
    )

    process, base = port_forward(kube, args.garage_namespace)
    try:
        bucket = admin(base, token, 'GetBucketInfo', {'globalAlias': args.bucket}, missing_ok=True)
        if bucket is None:
            bucket = admin(base, token, 'CreateBucket', body={'globalAlias': args.bucket})
            print(f'Created bucket {args.bucket}.')
        else:
            print(f'Bucket {args.bucket} already exists.')

        ensure_key(base, token, access_key, secret_key, args.key_name)
        grant(base, token, bucket, access_key, write=True)
        print(f'Granted read/write/owner on {args.bucket} to {access_key}.')

        if backup is None:
            print('No garage/garage-backup Secret: this bucket is not in the R2 backup yet. '
                  'Rerun after go-task garage:backup-setup is deployed.')
        else:
            ensure_key(base, token, *backup, 'backup')
            grant(base, token, bucket, backup[0], write=False)
            print(f'Granted read on {args.bucket} to backup key {backup[0]}.')
    finally:
        process.terminate()
        process.wait()


if __name__ == '__main__':
    main()
