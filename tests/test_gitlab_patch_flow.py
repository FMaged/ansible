import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

from test_gitlab_patch_inputs import REPOSITORY, UPGRADE_INPUTS


HEALTH_FAILURES = {
    'stopped_service': ('services', {'rc': 0, 'stdout': 'down: puma: 1s'}),
    'unfinished_schema': ('migrations', {'rc': 0, 'stdout': 'GITLAB_PATCH_JSON=' + json.dumps({
        'databases': [{'name': 'main', 'schema_complete': False, 'background_remaining': 0}],
    })}),
    'unfinished_background': ('migrations', {'rc': 0, 'stdout': 'GITLAB_PATCH_JSON=' + json.dumps({
        'databases': [{'name': 'main', 'schema_complete': True, 'background_remaining': 1}],
    })}),
    'unknown_migrations': ('migrations', {'rc': 0, 'stdout': 'SENSITIVE_RUNTIME_OUTPUT'}),
    'unavailable_readiness': ('readiness', {'status': 503, 'msg': 'SENSITIVE_RUNTIME_OUTPUT'}),
    'failed_dependency': ('readiness', {'status': 200, 'json': {'db_check': [{'status': 'failed'}]}}),
    'unknown_readiness': ('readiness', {'status': 200, 'json': {'status': 'ok'}}),
}
HEALTH_FAILED_STEPS = {
    'services': 'Require all configured GitLab services to be running',
    'migrations': 'Require known and completed migrations',
    'readiness': 'Require successful structured readiness results',
}


class GitLabPatchFlowTest(unittest.TestCase):
    def run_flow(self, failure='', check=False, at_target=False, discover=False, repeat=False, overrides=None,
                 health_results=None, health_after_install=False):
        with tempfile.TemporaryDirectory(prefix='gitlab-flow-test-') as directory:
            root = Path(directory)
            role = root / 'roles/gitlab_patch'
            shutil.copytree(REPOSITORY / 'roles/gitlab_patch', role)
            plugins = root / 'action_plugins'
            plugins.mkdir()
            replacements = {
                'package_facts': 'packages', 'apt': 'apt', 'command': 'command', 'uri': 'uri', 'stat': 'stat',
            }
            for operation in [*replacements.values(), 'backup', 'capture']:
                shutil.copyfile(REPOSITORY / 'tests/fixtures/gitlab_patch_flow_action.py',
                                plugins / f'gitlab_fake_{operation}.py')
            for path in (role / 'tasks').glob('*.yml'):
                source = path.read_text()
                for module, operation in replacements.items():
                    source = source.replace(f'ansible.builtin.{module}:', f'gitlab_fake_{operation}:')
                path.write_text(source)
            # backup artifact creation has separate real-filesystem tests; retain its routing and rescue here
            backup_path = role / 'tasks/backup.yml'
            backup = yaml.safe_load(backup_path.read_text())
            backup[1]['block'] = [
                {'name': 'Record synthetic recovery artifacts', 'ansible.builtin.set_fact': {
                    'gitlab_patch_backup_report': "{{ gitlab_patch_backup_report | combine({'status': 'created', "
                    "'artifacts': {'application': {'id': 'test-run', 'path': '/backup/application.tar', 'size_bytes': 12, "
                    "'mtime_epoch': 42}, 'configuration': {'id': 'test-config', 'path': '/config/configuration.tar', "
                    "'size_bytes': 14, 'mtime_epoch': 42}}}) }}"}},
                {'name': 'Create synthetic backups', 'gitlab_fake_backup': {}, 'register': 'test_backup'},
                {'name': 'Require synthetic backups', 'ansible.builtin.assert': {'that': 'test_backup.rc == 0'}},
            ]
            backup_path.write_text(yaml.safe_dump(backup, sort_keys=False))
            version = UPGRADE_INPUTS['gitlab_patch_target_version' if at_target else 'gitlab_patch_expected_version']
            (root / 'state.json').write_text(json.dumps({
                'version': version, 'events': [], 'failure': failure,
                'health_results': health_results or {}, 'health_after_install': health_after_install,
            }))
            inputs = {
                **({} if discover else UPGRADE_INPUTS),
                'test_fixture_directory': str(root),
                'ansible_facts': {'distribution': 'Debian', 'distribution_version': '13',
                                  'architecture': 'x86_64', 'pkg_mgr': 'apt',
                                  'packages': {'gitlab-ee': [{'version': '0.0.0-ee.0'}]}},
                'gitlab_patch_verify_attempts': 1, 'gitlab_patch_verify_delay': 0,
                'gitlab_patch_space_budgets': dict.fromkeys([
                    '/opt/gitlab', '/var/opt/gitlab', '/var/log/gitlab', '/var/cache/apt',
                    '/var/opt/gitlab/backups', '/var/backups/gitlab-configuration'], 1),
                'gitlab_patch_package_version': 'stale',
                'gitlab_patch_backup_report': {'status': 'created', 'artifacts': {'stale': {}}},
                'gitlab_patch_verify_report': {'status': 'verified', 'final_version': 'stale'},
                **(overrides or {}),
            }
            tasks = []
            for index in range(2 if repeat else 1):
                tasks.append({'name': 'Run and capture the public role', 'block': [
                    {'name': 'Run GitLab action', 'ansible.builtin.include_role': {'name': 'gitlab_patch'}},
                ], 'always': [{'name': 'Capture report', 'gitlab_fake_capture': {'index': index}}]})
            playbook = root / 'playbook.yml'
            playbook.write_text(json.dumps([{'name': 'Exercise the connected GitLab role locally',
                'hosts': 'localhost', 'connection': 'local', 'gather_facts': False, 'vars': inputs, 'tasks': tasks}]))
            command = ['ansible-playbook', '-i', 'localhost,', str(playbook)]
            if check:
                command += ['--check', '--diff']
            result = subprocess.run(command, cwd=REPOSITORY, env={
                **os.environ, 'ANSIBLE_LOCAL_TEMP': str(root / 'tmp'), 'ANSIBLE_NOCOLOR': '1',
                'ANSIBLE_ROLES_PATH': str(root / 'roles'), 'ANSIBLE_ACTION_PLUGINS': str(plugins),
            }, capture_output=True, text=True, check=False, timeout=60)
            output = result.stdout + result.stderr
            self.assertNotIn('SENSITIVE_RUNTIME_OUTPUT', output)
            reports = [json.loads(path.read_text()) for path in sorted(root.glob('report-*.json'))]
            state = json.loads((root / 'state.json').read_text())
            return result.returncode, output, reports, state['events']

    def test_upgrade_then_rerun_reports_fresh_versions_and_runs_mutations_once(self):
        code, output, reports, events = self.run_flow(repeat=True)
        self.assertEqual(code, 0, output)
        first, second = reports
        self.assertEqual(first['status'], 'verified')
        self.assertEqual(first['starting_version'], UPGRADE_INPUTS['gitlab_patch_expected_version'])
        self.assertEqual(first['final_version'], UPGRADE_INPUTS['gitlab_patch_target_version'])
        self.assertTrue(first['installation_attempted'])
        self.assertEqual(first['backups']['status'], 'created')
        self.assertEqual(first['snapshot_reference'], UPGRADE_INPUTS['gitlab_patch_snapshot_reference'])
        self.assertEqual(first['advisory_urls'], UPGRADE_INPUTS['gitlab_patch_advisory_urls'])
        self.assertEqual(second['starting_version'], first['final_version'])
        self.assertTrue(second['verification_only'])
        self.assertFalse(second['installation_attempted'])
        self.assertEqual(second['backups']['status'], 'skipped_verify_only')
        self.assertEqual(second['backups']['artifacts'], {})
        for mutation in ('refresh', 'backup', 'install'):
            self.assertEqual(events.count(mutation), 1, events)
        self.assertLess(events.index('readiness'), events.index('backup'))
        self.assertLess(events.index('backup'), events.index('install'))
        self.assertGreater(len(events) - 1 - events[::-1].index('readiness'), events.index('install'))

    def test_at_target_verification_only_changes_nothing(self):
        code, output, reports, events = self.run_flow(at_target=True)
        self.assertEqual(code, 0, output)
        self.assertIn('changed=0', output)
        self.assertEqual(reports[0]['status'], 'verified')
        self.assertEqual(events, ['packages', 'packages', 'package_status', 'services', 'migrations', 'readiness'])

    def test_check_mode_reports_preview_without_post_upgrade_success(self):
        for at_target in (False, True):
            with self.subTest(at_target=at_target):
                code, output, reports, events = self.run_flow(check=True, at_target=at_target)
                self.assertEqual(code, 0, output)
                self.assertIn('changed=0', output)
                report = reports[0]
                self.assertEqual(report['status'], 'preview')
                self.assertIsNone(report['final_version'])
                self.assertEqual(report['verification']['status'], 'skipped_check_mode')
                self.assertEqual(report['backups']['status'], 'skipped_check_mode')
                self.assertFalse(report['installation_attempted'])
                self.assertEqual(events.count('packages'), 1)
                for mutation in ('refresh', 'backup', 'install'):
                    self.assertNotIn(mutation, events)

    def test_failures_report_recovery_and_remain_fatal(self):
        for failure in ('discovery', 'repository', 'health', 'backup', 'installation', 'verification'):
            with self.subTest(failure=failure):
                code, output, reports, events = self.run_flow(failure=failure)
                self.assertNotEqual(code, 0, output)
                self.assertEqual(len(reports), 1, output)
                report = reports[0]
                self.assertEqual(report['status'], 'failed')
                self.assertTrue(report['failed_step'])
                self.assertIn('Keep writes and CI paused', report['maintenance'])
                self.assertEqual(report['snapshot_reference'], UPGRADE_INPUTS['gitlab_patch_snapshot_reference'])
                self.assertNotIn('stale', json.dumps(report))
                self.assertIn('Preserve failure after presenting', output)
                if failure not in ('installation', 'verification'):
                    self.assertNotIn('install', events)
                    self.assertFalse(report['installation_attempted'])
                else:
                    self.assertTrue(report['installation_attempted'])
                    self.assertEqual(report['backups']['status'], 'created')
                if failure == 'backup':
                    self.assertEqual(report['failed_step'], 'Create synthetic backups')
                    self.assertIn('application', report['backups']['artifacts'])
                if failure == 'verification':
                    self.assertEqual(report['failed_step'], 'Require all configured GitLab services to be running')
                    self.assertEqual(report['final_version'], UPGRADE_INPUTS['gitlab_patch_target_version'])
                else:
                    self.assertIsNone(report['final_version'])

    def test_default_discovery_remains_read_only(self):
        for check in (False, True):
            with self.subTest(check=check):
                code, output, reports, events = self.run_flow(discover=True, check=check)
                self.assertEqual(code, 0, output)
                self.assertIn('changed=0', output)
                self.assertIn('observations', reports[0])
                self.assertNotIn('status', reports[0])
                for mutation in ('refresh', 'backup', 'install'):
                    self.assertNotIn(mutation, events)

    def test_invalid_verification_limits_stop_before_server_operations(self):
        code, output, reports, events = self.run_flow(overrides={'gitlab_patch_verify_attempts': 0,
            'gitlab_patch_report': {'status': 'verified', 'final_version': 'stale'}})
        self.assertNotEqual(code, 0, output)
        self.assertEqual(events, [])
        self.assertEqual(reports, [{'action': 'upgrade', 'status': 'validation_pending'}])

    def test_half_configured_target_fails_without_reinstalling(self):
        code, output, reports, events = self.run_flow(at_target=True, failure='package_status')
        self.assertNotEqual(code, 0, output)
        self.assertEqual(reports[0]['status'], 'failed')
        self.assertIn('Require completed package configuration', reports[0]['failed_step'])
        self.assertNotIn('install', events)

    def test_version_guards_stop_before_apt_and_backups(self):
        expected = UPGRADE_INPUTS['gitlab_patch_expected_version']
        target = UPGRADE_INPUTS['gitlab_patch_target_version']
        cases = {
            'unexpected_start': {'gitlab_patch_expected_version': '19.5.6-ee.0',
                                 'gitlab_patch_upgrade_path': ['19.5.6-ee.0', target]},
            'edition_change': {'gitlab_patch_target_version': '19.5.8-ce.0',
                               'gitlab_patch_upgrade_path': [expected, '19.5.8-ce.0']},
            'downgrade': {'gitlab_patch_target_version': '19.5.6-ee.0',
                          'gitlab_patch_upgrade_path': [expected, '19.5.6-ee.0']},
        }
        for case, overrides in cases.items():
            with self.subTest(case=case):
                code, output, reports, events = self.run_flow(overrides=overrides)
                self.assertNotEqual(code, 0, output)
                report, = reports
                self.assertEqual(report['status'], 'failed')
                self.assertEqual(report['starting_version'], expected)
                self.assertEqual(report['backups']['status'], 'not_started')
                self.assertFalse(report['installation_attempted'])
                self.assertEqual(events, ['packages'])

    def test_health_prerequisites_block_backups_in_normal_and_check_mode(self):
        for case, (probe, response) in HEALTH_FAILURES.items():
            for check in (False, True):
                with self.subTest(case=case, check=check):
                    code, output, reports, events = self.run_flow(check=check, health_results={probe: response})
                    self.assertNotEqual(code, 0, output)
                    report, = reports
                    self.assertEqual(report['status'], 'failed')
                    self.assertEqual(report['failed_step'], HEALTH_FAILED_STEPS[probe])
                    self.assertEqual(report['backups']['status'], 'not_started')
                    self.assertEqual(report['verification']['status'], 'not_started')
                    self.assertIsNone(report['final_version'])
                    self.assertFalse(report['installation_attempted'])
                    self.assertNotIn('backup', events)
                    self.assertNotIn('install', events)
                    if check:
                        self.assertNotIn('refresh', events)
                        self.assertIn('changed=0', output)

    def test_failed_post_upgrade_health_retains_recovery_without_success(self):
        for case in ('unfinished_schema', 'unknown_migrations', 'failed_dependency', 'unknown_readiness'):
            probe, response = HEALTH_FAILURES[case]
            with self.subTest(case=case):
                code, output, reports, events = self.run_flow(
                    health_results={probe: response}, health_after_install=True)
                self.assertNotEqual(code, 0, output)
                report, = reports
                self.assertEqual(report['status'], 'failed')
                self.assertEqual(report['verification']['status'], 'failed')
                self.assertEqual(report['failed_step'], HEALTH_FAILED_STEPS[probe])
                self.assertEqual(report['final_version'], UPGRADE_INPUTS['gitlab_patch_target_version'])
                self.assertEqual(report['backups']['status'], 'created')
                self.assertEqual(set(report['backups']['artifacts']), {'application', 'configuration'})
                self.assertEqual(report['snapshot_reference'], UPGRADE_INPUTS['gitlab_patch_snapshot_reference'])
                self.assertTrue(report['installation_attempted'])
                self.assertIn('Keep writes and CI paused', report['maintenance'])
                self.assertEqual(events.count('backup'), 1)
                self.assertEqual(events.count('install'), 1)
                self.assertEqual(events.count(probe), 2)

    def test_unhealthy_target_fails_verification_without_mutations(self):
        for case, (probe, response) in HEALTH_FAILURES.items():
            with self.subTest(case=case):
                code, output, reports, events = self.run_flow(at_target=True, health_results={probe: response})
                self.assertNotEqual(code, 0, output)
                self.assertIn('changed=0', output)
                report, = reports
                self.assertEqual(report['status'], 'failed')
                self.assertEqual(report['verification']['status'], 'failed')
                self.assertEqual(report['failed_step'], HEALTH_FAILED_STEPS[probe])
                self.assertTrue(report['verification_only'])
                self.assertFalse(report['installation_attempted'])
                self.assertEqual(report['backups']['status'], 'skipped_verify_only')
                self.assertEqual(report['backups']['artifacts'], {})
                for mutation in ('refresh', 'backup', 'install'):
                    self.assertNotIn(mutation, events)


if __name__ == '__main__':
    unittest.main()
