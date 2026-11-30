import json
from pathlib import Path
import subprocess

from ansible.plugins.action import ActionBase


class ActionModule(ActionBase):
    def run(self, tmp=None, task_vars=None):
        super().run(tmp, task_vars)
        root = Path(task_vars['test_fixture_directory'])
        state_file = root / 'state.json'
        state = json.loads(state_file.read_text())
        args = self._task.args
        operation = self._task.action.removeprefix('gitlab_fake_')
        result = {'changed': False}
        health_results = state['health_results'] if (
            not state['health_after_install'] or 'install' in state['events']) else {}

        def record(event):
            state['events'].append(event)

        if operation == 'packages':
            record('packages')
            if state['failure'] == 'discovery':
                result.update(failed=True, msg='Synthetic package discovery failure')
            else:
                result['ansible_facts'] = {'packages': {'gitlab-ee': [{'version': state['version']}]}}
        elif operation == 'apt':
            if args.get('update_cache'):
                record('refresh')
                result.update(changed=True, cache_updated=True)
            else:
                record('install')
                state['version'] = args['name'].split('=', 1)[1]
                result.update(changed=True, cache_updated=False)
                if state['failure'] == 'installation':
                    result.update(failed=True, msg='SENSITIVE_RUNTIME_OUTPUT')
        elif operation == 'command':
            argv = args['argv']
            result.update(rc=0, stdout='', stderr='')
            if argv[0] == '/usr/bin/dpkg':
                completed = subprocess.run(argv, capture_output=True, text=True, check=False)
                result.update(rc=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)
            elif argv[0] == '/usr/bin/dpkg-query':
                record('package_status')
                result['stdout'] = 'half-configured\tok' if state['failure'] == 'package_status' else 'installed\tok'
            elif argv[0] == 'apt-cache':
                record('repository')
                version = '0.0.0-ee.0' if state['failure'] == 'repository' else task_vars['gitlab_patch_target_version']
                result['stdout'] = f'gitlab-ee | {version} | https://packages.internal stable/main amd64 Packages'
            elif argv[0] == 'df':
                record('capacity')
                result['stdout'] = 'Filesystem Blocks Used Available Use% Mounted\n/dev/fake 9999 1 9998 1% /'
            elif 'status' in argv:
                record('services')
                unhealthy = state['failure'] == 'health' or (
                    state['failure'] == 'verification' and 'install' in state['events'])
                result['stdout'] = 'down: puma: 1s' if unhealthy else '\n'.join(
                    f'run: {name}: (pid 42) 30s' for name in task_vars['gitlab_patch_required_services'])
                result.update(health_results.get('services', {}))
            elif 'runner' in argv:
                record('migrations')
                result['stdout'] = 'GITLAB_PATCH_JSON=' + json.dumps({
                    'databases': [{'name': 'main', 'schema_complete': True, 'background_remaining': 0}],
                    'backup_path': '/var/opt/gitlab/backups',
                })
                result.update(health_results.get('migrations', {}))
            else:
                record('diagnostic')
                result['stdout'] = 'synthetic diagnostic output'
            result['stdout_lines'] = result['stdout'].splitlines()
            result['stderr_lines'] = result['stderr'].splitlines()
        elif operation == 'uri':
            record('readiness')
            result.update(status=200, json={'db_check': [{'status': 'ok'}]})
            if 'readiness' in health_results:
                result = {'changed': False, **health_results['readiness']}
        elif operation == 'stat':
            result['stat'] = {'exists': False}
        elif operation == 'backup':
            record('backup')
            result.update(changed=True, rc=1 if state['failure'] == 'backup' else 0)
        elif operation == 'capture':
            report = task_vars.get('gitlab_patch_report')
            (root / f'report-{args["index"]}.json').write_text(json.dumps(report))
        else:
            raise AssertionError(f'Unexpected fake operation: {operation}')
        if self._task.check_mode and operation in ('apt', 'backup'):
            raise AssertionError('A mutation was attempted during check mode')
        state_file.write_text(json.dumps(state))
        return result
