import importlib.util
import json
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location(
    'gitlab_patch_filters', Path(__file__).resolve().parents[1] / 'roles/gitlab_patch/filter_plugins/gitlab_patch.py')
filters = importlib.util.module_from_spec(spec)
spec.loader.exec_module(filters)


class HealthTest(unittest.TestCase):
    def probe(self, databases):
        return {'rc': 0, 'stdout': 'GITLAB_PATCH_JSON=' + json.dumps({'databases': databases})}

    def test_all_databases_must_have_completed_migrations(self):
        good = {'name': 'main', 'schema_complete': True, 'background_remaining': 0}
        self.assertEqual(filters.migration_errors(self.probe([good])), [])
        for change in ({'schema_complete': False}, {'background_remaining': 1},
                       {'background_remaining': None}, {'background_remaining': False}):
            self.assertTrue(filters.migration_errors(self.probe([good, {**good, 'name': 'ci', **change}])))
        for result in ({'rc': 1}, {'rc': 0, 'stdout': ''}, self.probe([]), self.probe([{}])):
            self.assertTrue(filters.migration_errors(result))

    def test_services_must_be_present_running_and_recognized(self):
        good = {'rc': 0, 'stdout': 'run: puma: (pid 42) 30s; run: log: (pid 40) 40s'}
        self.assertEqual(filters.service_errors(good, ['puma']), [])
        self.assertTrue(filters.service_errors(good, ['puma', 'sidekiq']))
        for result in ({'rc': 1}, {'rc': 0, 'stdout': ''}, {'rc': 0, 'stdout': 'down: puma: 1s'},
                       {'rc': 0, 'stdout': 'unexpected status'}):
            self.assertTrue(filters.service_errors(result, ['puma']))

    def test_readiness_requires_dependency_results(self):
        good = {'status': 200, 'json': {'master_check': [{'status': 'ok'}], 'db_check': [{'status': 'ok'}]}}
        self.assertTrue(filters.readiness_ok(good))
        for result in ({'status': 503}, {'status': 200, 'json': {'status': 'ok'}},
                       {'status': 200, 'json': {'status': 'ok', 'db_check': [{'status': 'failed'}]}},
                       {'status': 200, 'content': '<html>login</html>'}):
            self.assertFalse(filters.readiness_ok(result))

    def test_capacity_sums_budgets_on_shared_filesystems(self):
        result = {'rc': 0, 'stdout': 'Filesystem 1B-blocks Used Available Use% Mounted\n/dev/sda 1000 100 900 10% /',
                  'item': {'value': 500}}
        self.assertEqual(filters.space_errors([result]), [])
        self.assertTrue(filters.space_errors([result, result]))
        self.assertTrue(filters.space_errors([{'rc': 1}]))
        self.assertTrue(filters.space_errors([]))


if __name__ == '__main__':
    unittest.main()
