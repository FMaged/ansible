import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

from test_gitlab_patch_inputs import REPOSITORY, UPGRADE_INPUTS


ROLE = REPOSITORY / 'roles/gitlab_patch'
TARGET = UPGRADE_INPUTS['gitlab_patch_target_version']
HEALTHY = {
    'services': {'rc': 0, 'stdout': '\n'.join(
        f'run: {name}: (pid 42) 30s' for name in ['puma', 'sidekiq', 'gitaly', 'gitlab-workhorse'])},
    'migrations': {'rc': 0, 'stdout': 'GITLAB_PATCH_JSON=' + json.dumps({'databases': [
        {'name': 'main', 'schema_complete': True, 'background_remaining': 0},
        {'name': 'ci', 'schema_complete': True, 'background_remaining': 0},
    ]})},
    'readiness': {'status': 200, 'json': {'db_check': [{'status': 'ok'}]}},
}


class GitLabPatchVerifyTest(unittest.TestCase):
    def run_verify(self, packages=None, probes=None, check=False, overrides=None, repeat=False, precheck=False,
                   package_status='installed\tok'):
        if packages is None:
            packages = {'gitlab-ee': [{'version': TARGET}]}
        with tempfile.TemporaryDirectory(prefix='gitlab-verify-test-') as directory:
            root = Path(directory)
            library = root / 'library'
            library.mkdir()
            calls_file = root / 'calls.json'
            calls_file.write_text('{}')
            fixture = root / 'fixture.json'
            fixture.write_text(json.dumps({key: [value] for key, value in HEALTHY.items()} | (probes or {})))
            common = (
                'from ansible.module_utils.basic import AnsibleModule\n'
                'import json\nfrom pathlib import Path\n'
                f'calls_file = Path({str(calls_file)!r})\n'
                'calls = json.loads(calls_file.read_text())\n'
            )
            (library / 'fake_packages.py').write_text(common +
                "module = AnsibleModule(argument_spec={'manager': {'type': 'str'}}, supports_check_mode=True)\n"
                "calls['packages'] = calls.get('packages', 0) + 1\n"
                'calls_file.write_text(json.dumps(calls))\n'
                f'module.exit_json(changed=False, ansible_facts={{"packages": {packages!r}}})\n')
            (library / 'fake_probe.py').write_text(common +
                "module = AnsibleModule(argument_spec={\n"
                "    'argv': {'type': 'list', 'elements': 'str'},\n"
                "    **{key: {'type': 'raw'} for key in ['url', 'status_code', 'follow_redirects',\n"
                "        'return_content', 'validate_certs', 'use_netrc', 'timeout']},\n"
                '}, supports_check_mode=True)\n'
                "key = 'readiness' if module.params['url'] else (\n"
                "    'services' if module.params['argv'][-1] == 'status' else 'migrations')\n"
                f'fixtures = json.loads(Path({str(fixture)!r}).read_text())[key]\n'
                'index = calls.get(key, 0)\n'
                'calls[key] = index + 1\n'
                'calls_file.write_text(json.dumps(calls))\n'
                'result = fixtures[min(index, len(fixtures) - 1)]\n'
                "if result.get('failed'): module.fail_json(**{k: v for k, v in result.items() if k != 'failed'})\n"
                'module.exit_json(changed=False, **result)\n')
            verify = (ROLE / 'tasks/verify.yml').read_text().replace('ansible.builtin.package_facts:', 'fake_packages:')
            status_command = root / 'package-status'
            status_command.write_text('#!/usr/bin/python3\n' + f'print({package_status!r})\n')
            status_command.chmod(0o700)
            verify = verify.replace('/usr/bin/dpkg-query', str(status_command))
            health = (ROLE / 'tasks/health.yml').read_text().replace('ansible.builtin.command:', 'fake_probe:')
            health = health.replace('ansible.builtin.uri:', 'fake_probe:')
            (root / 'verify.yml').write_text(verify)
            (root / 'health.yml').write_text(health)
            inputs = {
                **yaml.safe_load((ROLE / 'defaults/main.yml').read_text()), **UPGRADE_INPUTS,
                'gitlab_patch_package_name': 'gitlab-ee',
                'gitlab_patch_package_version': UPGRADE_INPUTS['gitlab_patch_expected_version'],
                'gitlab_patch_verify_attempts': 2, 'gitlab_patch_verify_delay': 0,
                'gitlab_patch_verify_report': {'status': 'verified', 'final_version': 'stale'},
                'ansible_facts': {'packages': {'gitlab-ee': [{'version': TARGET}]}},
                'role_path': str(ROLE), 'ansible_python_interpreter': '/usr/bin/python3',
                'ansible_remote_tmp': str(root / 'remote'), **(overrides or {}),
            }
            imports = [{'name': 'Run verification', 'ansible.builtin.import_tasks':
                        str(root / ('health.yml' if precheck else 'verify.yml'))}]
            playbook = root / 'playbook.yml'
            playbook.write_text(json.dumps([{
                'name': 'Exercise strict verification with synthetic server responses',
                'hosts': 'localhost', 'connection': 'local', 'gather_facts': False, 'vars': inputs,
                'tasks': [{'name': 'Verify and expose the safe report', 'block': imports * (2 if repeat else 1),
                           'always': [{'name': 'Show result', 'ansible.builtin.debug': {
                               'msg': '{{ gitlab_patch_verify_report | to_json }}'}},
                               {'name': 'Preserve starting version', 'ansible.builtin.assert': {'that':
                                'gitlab_patch_package_version == gitlab_patch_expected_version'}}]}],
            }]))
            command = ['ansible-playbook', '-i', 'localhost,', str(playbook)]
            if check:
                command += ['--check', '--diff']
            result = subprocess.run(command, cwd=REPOSITORY, env={
                **os.environ, 'ANSIBLE_LOCAL_TEMP': str(root / 'local'), 'ANSIBLE_NOCOLOR': '1',
                'ANSIBLE_FILTER_PLUGINS': str(ROLE / 'filter_plugins'),
            }, capture_output=True, text=True, timeout=45, check=False)
            output = result.stdout + result.stderr
            self.assertNotIn('SENSITIVE_PROBE_OUTPUT', output)
            self.assertIn('changed=0', output)
            return result.returncode, output, json.loads(calls_file.read_text())

    def test_success_and_verification_only_rerun_read_fresh_state(self):
        code, output, calls = self.run_verify(overrides={'gitlab_patch_verification_only': True}, repeat=True)
        self.assertEqual(code, 0, output)
        self.assertIn('verified', output)
        self.assertEqual(calls, dict.fromkeys(['packages', 'services', 'migrations', 'readiness'], 2))

    def test_wrong_missing_ambiguous_or_changed_edition_blocks_health_checks(self):
        for packages in ({}, {'gitlab-ee': [{'version': '19.5.7-ee.0'}]},
                         {'gitlab-ce': [{'version': '19.5.8-ce.0'}]},
                         {'gitlab-ce': [{'version': '19.5.8-ce.0'}], 'gitlab-ee': [{'version': TARGET}]},
                         {'gitlab-ee': [{'version': TARGET}, {'version': TARGET}]}):
            with self.subTest(packages=packages):
                code, output, calls = self.run_verify(packages=packages)
                self.assertNotEqual(code, 0, output)
                self.assertIn('post-upgrade verification failed', output)
                self.assertEqual(calls, {'packages': 1})

    def test_transient_failures_recover_within_the_attempt_limit(self):
        code, output, calls = self.run_verify(probes={key: [
            {'failed': True, 'msg': 'SENSITIVE_PROBE_OUTPUT'} if key != 'services' else {'rc': 1}, value,
        ] for key, value in HEALTHY.items()})
        self.assertEqual(code, 0, output)
        self.assertEqual(calls, {'packages': 1, 'services': 2, 'migrations': 2, 'readiness': 2})

    def test_unhealthy_unknown_and_unavailable_results_fail_after_bounded_attempts(self):
        cases = [
            ('services', {'rc': 0, 'stdout': 'down: puma: 1s'}),
            ('services', {'rc': 0, 'stdout': ''}),
            ('services', {'rc': 124}),
            ('migrations', {'rc': 0, 'stdout': 'GITLAB_PATCH_JSON=' + json.dumps({'databases': [
                {'name': 'main', 'schema_complete': True, 'background_remaining': 0},
                {'name': 'ci', 'schema_complete': False, 'background_remaining': 0}]})}),
            ('migrations', {'rc': 0, 'stdout': 'GITLAB_PATCH_JSON=' + json.dumps({'databases': [
                {'name': 'main', 'schema_complete': True, 'background_remaining': 1}]})}),
            ('migrations', {'rc': 0, 'stdout': 'unknown'}),
            ('migrations', {'failed': True, 'msg': 'SENSITIVE_PROBE_OUTPUT'}),
            ('readiness', {'status': 503}),
            ('readiness', {'status': 200, 'json': {'status': 'ok'}}),
            ('readiness', {'status': 200, 'json': {'db_check': [{'status': 'failed'}]}}),
            ('readiness', {'failed': True, 'msg': 'SENSITIVE_PROBE_OUTPUT'}),
        ]
        for key, response in cases:
            with self.subTest(key=key, response=response):
                code, output, calls = self.run_verify(probes={key: [response]})
                self.assertNotEqual(code, 0, output)
                self.assertIn('post-upgrade verification failed', output)
                self.assertEqual(calls[key], 2)
                self.assertNotIn('Record successful post-upgrade verification', output)

    def test_check_mode_resets_stale_success_and_skips_all_verification(self):
        for at_target in (False, True):
            with self.subTest(at_target=at_target):
                code, output, calls = self.run_verify(check=True, overrides={'gitlab_patch_verification_only': at_target})
                self.assertEqual(code, 0, output)
                self.assertIn('skipped_check_mode', output)
                self.assertNotIn('stale', output)
                self.assertEqual(calls, {})

    def test_invalid_wait_settings_fail_before_probing(self):
        for overrides in ({'gitlab_patch_verify_attempts': 0}, {'gitlab_patch_verify_attempts': 61},
                          {'gitlab_patch_verify_delay': -1}, {'gitlab_patch_verify_delay': 61}):
            with self.subTest(overrides=overrides):
                code, output, calls = self.run_verify(overrides=overrides)
                self.assertNotEqual(code, 0, output)
                self.assertEqual(calls, {})

    def test_precheck_health_still_uses_one_attempt_in_normal_and_check_mode(self):
        for check in (False, True):
            with self.subTest(check=check):
                code, output, calls = self.run_verify(precheck=True, check=check,
                    probes={'migrations': [{'failed': True, 'msg': 'SENSITIVE_PROBE_OUTPUT'}]})
                self.assertNotEqual(code, 0, output)
                self.assertEqual(calls, {'services': 1, 'migrations': 1})

    def test_incomplete_or_broken_package_configuration_blocks_verification(self):
        for status in ('half-configured\tok', 'unpacked\tok', 'installed\treinstreq', ''):
            with self.subTest(status=status):
                code, output, calls = self.run_verify(package_status=status)
                self.assertNotEqual(code, 0, output)
                self.assertIn('package configuration is incomplete', output)
                self.assertEqual(calls, {'packages': 1})


if __name__ == '__main__':
    unittest.main()
