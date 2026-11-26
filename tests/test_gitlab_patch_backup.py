import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_gitlab_patch_inputs import REPOSITORY, UPGRADE_INPUTS


class GitLabPatchBackupTest(unittest.TestCase):
    def run_backup(self, scenario="success", check=False, verify=False):
        with tempfile.TemporaryDirectory(prefix="gitlab-backup-test-") as directory:
            root = Path(directory)
            application = root / "application"
            configuration = root / "configuration"
            application.mkdir(mode=0o700)
            configuration.mkdir(mode=0o700)
            stale = application / "old_gitlab_backup.tar"
            stale.write_text("old recovery point")
            marker = root / "commands"
            executable = root / "fake-backup"
            executable.write_text(
                "#!/usr/bin/python3\n"
                "import os, sys\nfrom pathlib import Path\n"
                f"scenario = {scenario!r}\n"
                f"marker = Path({str(marker)!r})\n"
                "with marker.open('a') as output: output.write(sys.argv[1] + '\\n')\n"
                "print('SENSITIVE_BACKUP_OUTPUT')\n"
                "if sys.argv[1] == 'create':\n"
                "    if scenario == 'application_failure': sys.exit(1)\n"
                "    if scenario == 'missing_application': sys.exit(0)\n"
                f"    archive = Path({str(application)!r}) / (os.environ['BACKUP'] + '_gitlab_backup.tar')\n"
                "    archive.write_text('' if scenario == 'empty_application' else 'application archive')\n"
                "    archive.chmod(0o600)\n"
                "    if scenario == 'stale_application': os.utime(archive, (1, 1))\n"
                "else:\n"
                "    assert sys.argv[1:3] == ['backup-etc', '--backup-path']\n"
                "    if scenario == 'configuration_failure': sys.exit(2)\n"
                "    if scenario == 'missing_configuration': sys.exit(0)\n"
                "    archive = Path(sys.argv[3]) / 'gitlab_config_test.tar'\n"
                "    archive.write_text('configuration archive')\n"
                "    archive.chmod(0o644 if scenario == 'public_configuration' else 0o600)\n"
                "    if scenario == 'ambiguous_configuration':\n"
                "        other = archive.with_name('second.tar')\n"
                "        other.write_text('second archive')\n"
                "        other.chmod(0o600)\n"
            )
            executable.chmod(0o700)
            tasks = (REPOSITORY / "roles/gitlab_patch/tasks/backup.yml").read_text()
            # synthetic local runs enforce the invoking user instead of requiring root
            tasks = tasks.replace("uid == 0", f"uid == {os.getuid()}")
            tasks = tasks.replace("owner: root", f"owner: '{os.getuid()}'")
            tasks = tasks.replace("group: root", f"group: '{os.getgid()}'")
            tasks = tasks.replace("/opt/gitlab/bin/gitlab-backup", str(executable))
            tasks = tasks.replace("/opt/gitlab/bin/gitlab-ctl", str(executable))
            task_file = root / "backup.yml"
            task_file.write_text(tasks)
            playbook = root / "playbook.yml"
            playbook.write_text(json.dumps([{
                "name": "Exercise backup tasks with isolated fake GitLab commands",
                "hosts": "localhost", "connection": "local", "gather_facts": False,
                "vars": {
                    **UPGRADE_INPUTS,
                    "gitlab_patch_package_name": "gitlab-ee",
                    "gitlab_patch_package_version": UPGRADE_INPUTS["gitlab_patch_expected_version"],
                    "gitlab_patch_verification_only": verify,
                    "gitlab_patch_dependencies": {"backup_path": str(application)},
                    "gitlab_patch_config_backup_directory": str(configuration),
                    "ansible_remote_tmp": str(root / "remote-tmp"),
                    "ansible_python_interpreter": "/usr/bin/python3",
                },
                "tasks": [{"name": "Run backup tasks and expose safe results", "block": [
                    {"name": "Import backup tasks", "ansible.builtin.import_tasks": str(task_file)},
                ], "always": [
                    {"name": "Show recovery record", "ansible.builtin.debug": {"var": "gitlab_patch_backup_report"}},
                ]}],
            }]))
            command = ["ansible-playbook", "-i", "localhost,", str(playbook)]
            if check:
                command.append("--check")
            result = subprocess.run(command, cwd=REPOSITORY, env={
                **os.environ, "ANSIBLE_LOCAL_TEMP": str(root / "local-tmp"), "ANSIBLE_NOCOLOR": "1",
            }, capture_output=True, text=True, timeout=60, check=False)
            output = result.stdout + result.stderr
            commands = marker.read_text().splitlines() if marker.exists() else []
            manifests = list(configuration.glob("*/recovery.json"))
            record = json.loads(manifests[0].read_text()) if manifests else None
            if record:
                self.assertEqual(manifests[0].stat().st_mode & 0o777, 0o600)
                for artifact in record["artifacts"].values():
                    self.assertEqual(Path(artifact["path"]).stat().st_size, artifact["size_bytes"])
            self.assertEqual(stale.read_text(), "old recovery point")
            self.assertNotIn("SENSITIVE_BACKUP_OUTPUT", output)
            return result.returncode, output, commands, record

    def test_success_records_exact_artifacts_and_recovery_version(self):
        code, output, commands, record = self.run_backup()
        self.assertEqual(code, 0, output)
        self.assertEqual(commands, ["create", "backup-etc"])
        self.assertEqual(record["status"], "created")
        self.assertEqual(record["version"], UPGRADE_INPUTS["gitlab_patch_expected_version"])
        self.assertEqual(record["snapshot_reference"], UPGRADE_INPUTS["gitlab_patch_snapshot_reference"])
        self.assertFalse(record["restore_tested"])
        self.assertTrue(record["artifacts"]["application"]["id"].startswith("gitlab-patch-"))

    def test_check_and_verification_only_create_nothing(self):
        for check, verify in ((True, False), (False, True), (True, True)):
            with self.subTest(check=check, verify=verify):
                code, output, commands, record = self.run_backup(check=check, verify=verify)
                self.assertEqual(code, 0, output)
                self.assertIn("changed=0", output)
                self.assertEqual(commands, [])
                self.assertIsNone(record)
                self.assertIn("skipped_", output)

    def test_failed_or_invalid_application_stops_before_configuration(self):
        for scenario in ("application_failure", "missing_application", "empty_application", "stale_application"):
            with self.subTest(scenario=scenario):
                code, output, commands, record = self.run_backup(scenario)
                self.assertNotEqual(code, 0, output)
                self.assertEqual(commands, ["create"])
                self.assertIsNone(record)
                self.assertIn('status: failed', output)

    def test_failed_or_invalid_configuration_retains_application_metadata(self):
        for scenario in ("configuration_failure", "missing_configuration", "ambiguous_configuration", "public_configuration"):
            with self.subTest(scenario=scenario):
                code, output, commands, record = self.run_backup(scenario)
                self.assertNotEqual(code, 0, output)
                self.assertEqual(commands, ["create", "backup-etc"])
                self.assertIsNone(record)
                self.assertIn('application:', output)
                self.assertIn('status: failed', output)


if __name__ == "__main__":
    unittest.main()
