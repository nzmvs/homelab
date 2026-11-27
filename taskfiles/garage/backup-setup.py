#!/usr/bin/env python3
"""Prompt for R2 credentials, generate backup keys, and write only SOPS ciphertext."""

import getpass
import json
from pathlib import Path
import secrets
import subprocess
import sys


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    destination = root / 'infrastructure/garage/backup-secrets.sops.yaml'
    if destination.exists():
        sys.exit(f'Already exists: {destination}; use sops to edit it. '
                 'Never regenerate CRYPT_PASSWORD or CRYPT_SALT: existing R2 backups would become unreadable.')
    if not sys.stdin.isatty():
        sys.exit('Run interactively in your terminal so credentials stay hidden.')
    access_key = getpass.getpass('R2 Access Key ID for homelab-garage-backups (hidden): ').strip()
    secret_key = getpass.getpass('R2 Secret Access Key (hidden): ').strip()
    if not access_key or not secret_key:
        sys.exit('Both R2 credentials are required; nothing written.')
    secret = {
        'apiVersion': 'v1',
        'kind': 'Secret',
        'metadata': {'name': 'garage-backup', 'namespace': 'garage'},
        'type': 'Opaque',
        'stringData': {
            'R2_ACCESS_KEY_ID': access_key,
            'R2_SECRET_ACCESS_KEY': secret_key,
            'GARAGE_BACKUP_ACCESS_KEY_ID': 'GK' + secrets.token_hex(12),
            'GARAGE_BACKUP_SECRET_ACCESS_KEY': secrets.token_hex(32),
            'CRYPT_PASSWORD': secrets.token_urlsafe(32),
            'CRYPT_SALT': secrets.token_urlsafe(32),
        },
    }
    # Pass plaintext through stdin, never through argv or a plaintext file.
    encrypted = subprocess.run(
        [
            'sops', '--encrypt', '--config', str(root / '.sops.yaml'),
            '--filename-override', str(destination),
            '--input-type', 'json', '--output-type', 'yaml', '/dev/stdin',
        ],
        input=json.dumps(secret).encode(), capture_output=True,
    )
    if encrypted.returncode:
        sys.exit('SOPS encryption failed; nothing written. Check SOPS and .sops.yaml.')
    if encrypted.stdout.count(b'ENC[AES256_GCM,') < 6:
        sys.exit('Encrypted credential fields were not found; nothing written.')
    with destination.open('xb') as output:
        output.write(encrypted.stdout)
    print(f'Created encrypted Secret: {destination.relative_to(root)}')
    print('Copy CRYPT_PASSWORD and CRYPT_SALT into your password manager '
          f'(sops -d {destination.relative_to(root)}); restores need both.')


if __name__ == '__main__':
    main()
