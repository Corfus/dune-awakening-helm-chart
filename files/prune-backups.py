#!/usr/bin/env python3
"""Apply Barman retention to one world's S3 backup catalog."""
import os
from pathlib import Path
import re
import ssl
import subprocess
import urllib.parse
import urllib.request
import json


def active_operations(namespace, world, request_json):
    query = urllib.parse.urlencode({'labelSelector': 'igw.funcom.com/battlegroup-id=' + world})
    base = '/apis/igw.funcom.com/v1/namespaces/' + urllib.parse.quote(namespace, safe='')
    for resource in ('databasebackups', 'databaserestores'):
        response = request_json(f'{base}/{resource}?{query}')
        for item in response['items']:
            if item.get('status', {}).get('phase') not in ('Succeeded', 'Failed'):
                return True
    return False


def retention_command(world, bucket, endpoint, keep, dry_run):
    if not re.fullmatch(r'[a-z0-9]([-a-z0-9]*[a-z0-9])?', world):
        raise ValueError('Invalid world ID')
    if keep < 1:
        raise ValueError('At least one successful backup must be retained')
    command = ['barman-cloud-backup-delete', '--cloud-provider', 'aws-s3',
               '--endpoint-url', endpoint, '--retention-policy', f'REDUNDANCY {keep}',
               '--minimum-redundancy', str(keep), '--verbose']
    if dry_run:
        command.append('--dry-run')
    return command + [f's3://{bucket}/artifacts/{world}', 'database-backups']


def main():
    world = os.environ['WORLD_ID']
    command = retention_command(world, os.environ['BARMAN_CLOUD_BUCKET_NAME'],
                                os.environ['AWS_ENDPOINT_URL'], int(os.environ['KEEP_LAST']),
                                os.environ.get('DRY_RUN') == 'true')
    account = Path('/var/run/secrets/kubernetes.io/serviceaccount')
    token = (account / 'token').read_text().strip()
    context = ssl.create_default_context(cafile=str(account / 'ca.crt'))

    def request_json(path):
        request = urllib.request.Request('https://kubernetes.default.svc' + path,
                                         headers={'Authorization': 'Bearer ' + token})
        with urllib.request.urlopen(request, context=context, timeout=30) as response:
            return json.load(response)

    if active_operations(os.environ['POD_NAMESPACE'], world, request_json):
        print('Skipping retention: a backup or restore is active.', flush=True)
        return
    # Use the same Barman version and catalog layout as the database image.
    print(f'Applying retention for {world}: keep {os.environ["KEEP_LAST"]} successful backups; '
          f'dry-run={os.environ.get("DRY_RUN") == "true"}', flush=True)
    subprocess.run(command, check=True)


if __name__ == '__main__':
    main()
