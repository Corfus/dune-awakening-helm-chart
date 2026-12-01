"""Retention safety checks and public CronJob wiring; no cluster mutations."""
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import MagicMock, patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('retention', ROOT / 'files/prune-backups.py')
retention = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retention)


class RetentionSafetyTests(unittest.TestCase):
    def test_active_or_unknown_operations_block_cleanup(self):
        for kind in ('databasebackups', 'databaserestores'):
            for phase in ('Preparing', 'Ongoing', 'Cleanup', 'Finishing', None):
                def get(path):
                    items = [{'status': {'phase': phase}}] if '/' + kind + '?' in path else []
                    return {'items': items}
                self.assertTrue(retention.active_operations('dune', 'sh-world', get))

    def test_only_completed_operations_allow_cleanup_and_world_is_filtered(self):
        paths = []
        def get(path):
            paths.append(path)
            return {'items': [{'status': {'phase': 'Succeeded'}}, {'status': {'phase': 'Failed'}}]}
        self.assertFalse(retention.active_operations('dune', 'sh-world', get))
        self.assertEqual(len(paths), 2)
        for path in paths:
            self.assertIn('igw.funcom.com%2Fbattlegroup-id%3Dsh-world', path)

    def test_no_delete_if_api_fails_or_operation_active(self):
        for mode in ('active', 'api-error', 'idle'):
            env = {'WORLD_ID': 'sh-world', 'KEEP_LAST': '7', 'DRY_RUN': 'true',
                   'POD_NAMESPACE': 'dune', 'BARMAN_CLOUD_BUCKET_NAME': 'backups',
                   'AWS_ENDPOINT_URL': 'http://10.0.0.1:8333'}
            with patch.dict(retention.os.environ, env, clear=True), \
                 patch.object(Path, 'read_text', return_value='test-token'), \
                 patch.object(retention.ssl, 'create_default_context'), \
                 patch.object(retention.urllib.request, 'urlopen') as urlopen, \
                 patch.object(retention.subprocess, 'run') as run:
                if mode == 'api-error':
                    urlopen.side_effect = OSError('API unavailable')
                    with self.assertRaises(OSError):
                        retention.main()
                else:
                    def response(*args, **kwargs):
                        stream = io.BytesIO(json.dumps({'items': [{'status': {'phase': 'Ongoing'}}]
                                                       if mode == 'active' else []}).encode())
                        result = MagicMock()
                        result.__enter__.return_value = stream
                        return result
                    urlopen.side_effect = response
                    retention.main()
                self.assertEqual(run.call_count, int(mode == 'idle'))
                if mode == 'idle':
                    cmd = run.call_args.args[0]
                    self.assertIn('--dry-run', cmd)
                    self.assertIn('REDUNDANCY 7', cmd)
                    self.assertEqual(cmd[-2:], ['s3://backups/artifacts/sh-world', 'database-backups'])
                    self.assertEqual(run.call_args.kwargs, {'check': True})

    def test_invalid_retention_cannot_delete_everything(self):
        with self.assertRaises(ValueError):
            retention.retention_command('sh-world', 'backups', 'http://host', 0, False)


@unittest.skipUnless(shutil.which('helm'), 'Helm is required')
class RetentionRenderTests(unittest.TestCase):
    def render(self, *args):
        return subprocess.run(['helm', 'template', 'dune', str(ROOT), '--namespace', 'test-game', *args],
                              capture_output=True, text=True)

    def test_default_retention_wiring_and_explicit_opt_out(self):
        result = self.render('--set', 'backups.enabled=true')
        self.assertEqual(result.returncode, 0, result.stderr)
        objects = {(d['kind'], d['metadata']['name']): d for d in yaml.safe_load_all(result.stdout) if d}
        cron = objects['CronJob', 'dune-backup-retention']['spec']
        self.assertEqual(cron['schedule'], '0 6 * * *')
        self.assertEqual(cron['timeZone'], 'Etc/UTC')
        self.assertEqual(cron['concurrencyPolicy'], 'Forbid')
        pod = cron['jobTemplate']['spec']['template']['spec']
        container = pod['containers'][0]
        env = {item['name']: item for item in container['env']}
        self.assertEqual(env['KEEP_LAST']['value'], '7')
        self.assertEqual(env['DRY_RUN']['value'], 'false')
        self.assertEqual(env['WORLD_ID']['valueFrom']['secretKeyRef']['key'], 'world-id')
        self.assertEqual([e['secretRef']['name'] for e in container['envFrom']],
                         ['dune-backup-config', 'dune-backup-credentials'])
        rules = objects['Role', 'dune-backup-retention']['rules']
        self.assertEqual(rules, [{'apiGroups': ['igw.funcom.com'],
                                 'resources': ['databasebackups', 'databaserestores'], 'verbs': ['list']}])
        for args in ((), ('--set', 'backups.enabled=true', '--set', 'backups.retention.enabled=false')):
            output = self.render(*args)
            self.assertEqual(output.returncode, 0, output.stderr)
            self.assertFalse(any(d and d['metadata']['name'] == 'dune-backup-retention'
                                 for d in yaml.safe_load_all(output.stdout)))

    def test_custom_and_invalid_settings(self):
        result = self.render('--set', 'backups.enabled=true', '--set', 'backups.retention.keepLast=3',
                             '--set', 'backups.retention.dryRun=true',
                             '--set-string', 'backups.retention.schedule=30 7 * * *')
        self.assertEqual(result.returncode, 0, result.stderr)
        cron = next(d for d in yaml.safe_load_all(result.stdout) if d and d['kind'] == 'CronJob')['spec']
        self.assertEqual(cron['schedule'], '30 7 * * *')
        env = cron['jobTemplate']['spec']['template']['spec']['containers'][0]['env']
        self.assertIn({'name': 'KEEP_LAST', 'value': '3'}, env)
        self.assertIn({'name': 'DRY_RUN', 'value': 'true'}, env)
        for key in ('keepLast=0', 'keepLast=-1', 'keepLast=1.5', 'schedule=invalid', 'unknown=true'):
            self.assertNotEqual(self.render('--set', 'backups.retention.' + key).returncode, 0)
        self.assertNotEqual(self.render('--set', 'backups.enabled=true', '--kube-version', '1.26.0').returncode, 0)
