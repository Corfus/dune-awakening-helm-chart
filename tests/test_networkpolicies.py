"""Exercise rendered policy permissions without accessing a cluster."""
import ipaddress
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


def matches(selector, labels):
    if any(labels.get(key) != value for key, value in selector.get('matchLabels', {}).items()):
        return False
    for expr in selector.get('matchExpressions', []):
        key, op, values = expr['key'], expr['operator'], expr.get('values', [])
        if op == 'In' and labels.get(key) not in values:
            return False
        if op == 'NotIn' and labels.get(key) in values:
            return False
        if op == 'Exists' and key not in labels:
            return False
        if op == 'DoesNotExist' and key in labels:
            return False
    return True


@unittest.skipUnless(shutil.which('helm'), 'Helm is required for network policy checks')
class NetworkPolicyTests(unittest.TestCase):
    def render(self, values, *flags, check=True):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'values.yaml'
            path.write_text(yaml.safe_dump(values))
            result = subprocess.run(['helm', 'template', 'test', str(ROOT), '--namespace',
                                     'custom-game', '-f', str(path), *flags],
                                    capture_output=True, text=True, check=check)
        if not check:
            return result
        return [obj for obj in yaml.safe_load_all(result.stdout)
                if obj and obj['kind'] == 'NetworkPolicy']

    def setUp(self):
        self.values = {'networkPolicy': {
            'enabled': True,
            'monitoring': {'enabled': True, 'podSelector': {'matchLabels': {'app': 'prometheus'}}},
        }}

    def allowed(self, policies, target, port, protocol='TCP', *, ip=None,
                namespace='other', labels=None):
        """Evaluate ingress rules for ordinary pod-network endpoints, not hostNetwork."""
        for policy in policies:
            if policy['apiVersion'] != 'networking.k8s.io/v1':
                continue
            if not matches(policy['spec']['podSelector'], target):
                continue
            for rule in policy['spec'].get('ingress', []):
                ports = rule.get('ports', [])
                if ports and not any(
                    entry.get('protocol', 'TCP') == protocol and (
                        entry['port'] == port or
                        isinstance(entry['port'], int) and isinstance(port, int) and
                        entry['port'] <= port <= entry.get('endPort', entry['port'])
                    ) for entry in ports
                ):
                    continue
                if not rule.get('from'):
                    return True
                for peer in rule['from']:
                    if 'ipBlock' in peer:
                        if ip and ipaddress.ip_address(ip) in ipaddress.ip_network(peer['ipBlock']['cidr']):
                            return True
                    else:
                        ns = peer.get('namespaceSelector')
                        if ns is None and namespace != 'custom-game':
                            continue
                        if ns is not None and not matches(ns, {'kubernetes.io/metadata.name': namespace}):
                            continue
                        if matches(peer.get('podSelector', {}), labels or {}):
                            return True
        return False

    def test_disabled_by_default(self):
        self.assertEqual(self.render({}), [])

    def test_ingress_boundaries(self):
        policies = self.render(self.values)
        policies = [p for p in policies if p['apiVersion'] == 'networking.k8s.io/v1']
        self.assertEqual(len(policies), 7)
        for policy in policies:
            self.assertEqual(policy['metadata']['namespace'], 'custom-game')
            self.assertEqual(policy['spec']['policyTypes'], ['Ingress'])
            self.assertNotIn('egress', policy['spec'])
        db = {'role': 'igw-database'}
        admin = {'role': 'igw-message-queue', 'messagequeue': 'admin'}
        game_queue = dict(admin, messagequeue='game')
        router = {'role': 'igw-text-router'}
        local = {'namespace': 'custom-game'}
        for role in ('igw-database-monitor', 'igw-database-pghero', 'igw-database-utility'):
            client = {'role': role}
            self.assertTrue(self.allowed(policies, db, 15432, labels=client, **local))
            self.assertFalse(self.allowed(policies, db, 15432, labels=client))
            self.assertFalse(self.allowed(policies, admin, 'amqp', labels=client, **local))
        source = dict(local, labels=router)
        self.assertTrue(self.allowed(policies, db, 15432, **source))
        self.assertTrue(self.allowed(policies, admin, 'amqp', **source))
        self.assertFalse(self.allowed(policies, admin, 15672, **source))
        self.assertFalse(self.allowed(policies, {}, 15432, **source))
        self.assertTrue(self.allowed(policies, game_queue, 'amqp', labels=router, **local))
        self.assertTrue(self.allowed(policies, router, 8080, labels=admin, **local))
        self.assertFalse(self.allowed(policies, router, 8080, labels=admin))
        self.assertFalse(self.allowed(policies, db, 15432, labels=router))
        self.assertFalse(self.allowed(policies, db, 15432, **local))
        self.assertFalse(self.allowed(policies, admin, 'amqp', **local))
        for target in (db, router, {}, {'role': 'igw-server'}):
            self.assertFalse(self.allowed(policies, target, 15692, namespace='monitoring',
                                          labels={'app': 'prometheus'}))
        # No chart allow policy targets the unauthenticated browser.
        for source in ({'namespace': 'custom-game'},
                       {'namespace': 'monitoring', 'labels': {'app': 'prometheus'}}):
            self.assertFalse(self.allowed(policies, {'role': 'igw-filebrowser'}, 18888, **source))
        game = {'role': 'igw-server'}
        for port in (7777, 7790, 7810):
            self.assertTrue(self.allowed(policies, game, port, 'UDP'))
        self.assertFalse(self.allowed(policies, game, 7811, 'UDP'))
        self.assertFalse(self.allowed(policies, game, 7777, 'TCP'))
        queue = {'role': 'igw-message-queue', 'messagequeue': 'game'}
        self.assertTrue(self.allowed(policies, queue, 'amqp'))
        self.assertFalse(self.allowed(policies, queue, 31982))
        self.assertFalse(self.allowed(policies, dict(queue, messagequeue='admin'), 'amqp'))
        self.assertFalse(self.allowed(policies, queue, 15672))
        for operator in ('battlegroup', 'database', 'server', 'utilities'):
            target = {'control-plane': operator + '-controller-manager'}
            self.assertFalse(self.allowed(policies, target, 9443))
            self.assertFalse(self.allowed(policies, target, 9443, **local))
        self.assertTrue(self.allowed(policies, queue, 15692, namespace='monitoring', labels={'app': 'prometheus'}))
        self.assertFalse(self.allowed(policies, queue, 15692, namespace='monitoring', labels={'app': 'untrusted'}))
        self.assertFalse(self.allowed(policies, queue, 15692, namespace='other', labels={'app': 'prometheus'}))

    def test_calico_host_permissions(self):
        policies = self.render({'networkPolicy': {'enabled': True, 'calico': {'enabled': True}}})
        self.assertNotIn('ipBlock', yaml.safe_dump(policies))
        hosts = {p['metadata']['name']: p for p in policies if p['apiVersion'] == 'projectcalico.org/v3'}
        operators = ', '.join(f"'{name}-controller-manager'" for name in
                              ('battlegroup', 'database', 'server', 'utilities'))
        expected = {
            'dune-host-database': ("role == 'igw-database'", 15432),
            'dune-host-admin-rmq': ("role == 'igw-message-queue' && messagequeue == 'admin'", 'amqp'),
            'dune-host-webhooks': ('control-plane in {' + operators + '}', 9443),
        }
        self.assertEqual(set(hosts), set(expected))
        for name, (target, port) in expected.items():
            source = "projectcalico.org/created-by == 'calico-kube-controllers' && has(kubernetes.io/hostname)"
            if port == 9443:
                source += " && (has(node-role.kubernetes.io/control-plane) || has(node-role.kubernetes.io/master))"
            self.assertEqual(hosts[name]['metadata']['namespace'], 'custom-game')
            self.assertEqual(hosts[name]['spec'], {
                'selector': target, 'types': ['Ingress'],
                'ingress': [{'action': 'Allow', 'protocol': 'TCP',
                             'source': {'namespaceSelector': 'global()', 'selector': source},
                             'destination': {'ports': [port]}}],
            })

    def test_standard_policies_by_default(self):
        policies = self.render({'networkPolicy': {'enabled': True}})
        self.assertNotIn('ipBlock', yaml.safe_dump(policies))
        self.assertEqual(len(policies), 6)
        self.assertTrue(all(p['apiVersion'] == 'networking.k8s.io/v1' for p in policies))

    def test_optional_player_allowlist(self):
        for family in (ipaddress.IPv4Address, ipaddress.IPv6Address):
            player = family(1)
            self.values['networkPolicy']['playerCIDRs'] = [str(ipaddress.ip_network(player))]
            policies = self.render(self.values)
            for target, port, protocol in [
                ({'role': 'igw-server'}, 7777, 'UDP'),
                ({'role': 'igw-message-queue', 'messagequeue': 'game'}, 'amqp', 'TCP'),
            ]:
                self.assertTrue(self.allowed(policies, target, port, protocol, ip=player))
                self.assertFalse(self.allowed(policies, target, port, protocol, ip=player + 1))

    def test_monitoring_is_opt_in(self):
        self.values['networkPolicy']['monitoring']['enabled'] = False
        policies = self.render(self.values)
        self.assertEqual(len(policies), 6)
        self.assertFalse(self.allowed(policies, {}, 15692, namespace='monitoring'))

    def test_invalid_settings_fail_before_install(self):
        invalid = [
            {'playerCIDRs': []}, {'playerCIDRs': ['invalid']},
            {'game': {'port': 7810, 'endPort': 7777}}, {'game': {'port': 0}},
            {'monitoring': {'enabled': True, 'ports': []}},
            {'monitoring': {'enabled': True, 'ports': [{'protocol': 'TCP'}]}},
        ]
        for override in invalid:
            with self.subTest(override=override):
                values = dict(self.values['networkPolicy'], **override)
                self.assertNotEqual(self.render({'networkPolicy': values}, check=False).returncode, 0)
        self.assertNotEqual(self.render(self.values, '--kube-version', '1.24.0', check=False).returncode, 0)

    def test_empty_allow_lists_fail_without_schema(self):
        for key in ('playerCIDRs', 'monitoring'):
            with self.subTest(key=key):
                values = self.values['networkPolicy'].copy()
                values[key] = {'enabled': True, 'ports': []} if key == 'monitoring' else []
                result = self.render({'networkPolicy': values}, '--skip-schema-validation', check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('networkPolicy.' + key, result.stderr)
