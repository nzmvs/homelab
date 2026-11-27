#!/usr/bin/env python3
"""Generate SOPS-encrypted cluster secrets for shared Garage S3."""

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile


def atomic_write(path: Path, content: bytes) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--replace',
        action='store_true',
        help='regenerate and overwrite existing infrastructure/garage/secrets.sops.yaml',
    )
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]
    destination = root / 'infrastructure/garage/secrets.sops.yaml'
    if destination.exists() and not args.replace:
        sys.exit('Garage secrets already exist; pass --replace to regenerate them.')

    secret_manifest = {
        'apiVersion': 'v1',
        'kind': 'Secret',
        'metadata': {'name': 'garage-secrets', 'namespace': 'garage'},
        'type': 'Opaque',
        'stringData': {
            # Key name required by the chart's garage.existingRpcSecret.
            'rpcSecret': secrets.token_hex(32),
            'GARAGE_ADMIN_TOKEN': secrets.token_hex(32),
            'GARAGE_METRICS_TOKEN': secrets.token_hex(32),
        },
    }

    result = subprocess.run(
        [
            'sops',
            '--encrypt',
            '--config',
            str(root / '.sops.yaml'),
            '--filename-override',
            str(destination),
            '--input-type',
            'json',
            '--output-type',
            'yaml',
            '/dev/stdin',
        ],
        input=json.dumps(secret_manifest).encode('utf-8'),
        capture_output=True,
    )
    if result.returncode or b'rpcSecret: ENC[AES256_GCM,' not in result.stdout:
        sys.exit(f'SOPS encryption failed: {result.stderr.decode("utf-8", "replace").strip()}')

    atomic_write(destination, result.stdout)
    print(f'Wrote SOPS-encrypted secrets to {destination.relative_to(root)}.')
    if args.replace:
        print('Increment homelab/secrets-revision in infrastructure/garage/helm.yaml '
              'in the same commit so Garage restarts with the new secrets.')
    print('Review, commit and deploy through Flux.')


if __name__ == '__main__':
    main()
