import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

from test_gitlab_patch_inputs import REPOSITORY, UPGRADE_INPUTS


class GitLabPatchUpgradeTest(unittest.TestCase):
    def run_upgrade(self, overrides=None, check=False, skip_reconfigure=False, apt_failure=False, apt_result=None):
        if apt_result is None:
            apt_result = {"cache_updated": False, "cache_update_time": 1}
        inputs = {
            **UPGRADE_INPUTS,
            "gitlab_patch_package_name": "gitlab-ee",
            "gitlab_patch_package_version": UPGRADE_INPUTS["gitlab_patch_expected_version"],
            "gitlab_patch_verification_only": False,
            "gitlab_patch_precheck_report": {
                "next_step": "backup_then_upgrade", "package": "gitlab-ee",
                "installed_version": UPGRADE_INPUTS["gitlab_patch_expected_version"],
                "target_version": UPGRADE_INPUTS["gitlab_patch_target_version"],
            },
            "gitlab_patch_backup_report": {
                "status": "created", "package": "gitlab-ee",
                "version": UPGRADE_INPUTS["gitlab_patch_expected_version"],
                "snapshot_reference": UPGRADE_INPUTS["gitlab_patch_snapshot_reference"],
                "artifacts": {"application": {"path": "/backup/application.tar"},
                              "configuration": {"path": "/config/backup.tar"}},
            },
            **(overrides or {}),
        }
        with tempfile.TemporaryDirectory(prefix="gitlab-install-test-") as directory:
            root = Path(directory)
            marker = root / "apt-invocation.json"
            skip = root / "skip-auto-reconfigure"
            if skip_reconfigure:
                skip.touch()
            library = root / "library"
            library.mkdir()
            (library / "fake_gitlab_apt.py").write_text(
                "from ansible.module_utils.basic import AnsibleModule\n"
                "import json\nfrom pathlib import Path\n"
                "module = AnsibleModule(argument_spec={\n"
                "    'name': {'type': 'str', 'required': True},\n"
                "    'state': {'type': 'str'},\n"
                "    **{key: {'type': 'bool'} for key in [\n"
                "        'only_upgrade', 'update_cache', 'auto_install_module_deps',\n"
                "        'force_apt_get', 'install_recommends', 'fail_on_autoremove',\n"
                "        'allow_downgrade', 'allow_change_held_packages', 'allow_unauthenticated']},\n"
                "}, supports_check_mode=True)\n"
                f"Path({str(marker)!r}).write_text(json.dumps(module.params))\n"
                f"if {apt_failure!r}: module.fail_json(msg='SENSITIVE_PACKAGE_OUTPUT')\n"
                f"module.exit_json(changed=True, stdout='SENSITIVE_PACKAGE_OUTPUT', **{apt_result!r})\n"
            )
            tasks = (REPOSITORY / "roles/gitlab_patch/tasks/upgrade.yml").read_text()
            tasks = tasks.replace("ansible.builtin.apt:", "fake_gitlab_apt:")
            tasks = tasks.replace("/etc/gitlab/skip-auto-reconfigure", str(skip))
            task_file = root / "upgrade.yml"
            task_file.write_text(tasks)
            playbook = root / "playbook.yml"
            playbook.write_text(json.dumps([{
                "name": "Exercise installation gates without invoking APT",
                "hosts": "localhost", "connection": "local", "gather_facts": False,
                "vars": {**inputs, "ansible_remote_tmp": str(root / "remote"),
                         "ansible_python_interpreter": "/usr/bin/python3"},
                "tasks": [{"name": "Run installation tasks", "ansible.builtin.import_tasks": str(task_file)}],
            }]))
            command = ["ansible-playbook", "-i", "localhost,", str(playbook)]
            if check:
                command.append("--check")
            result = subprocess.run(command, cwd=REPOSITORY, env={
                **os.environ, "ANSIBLE_LOCAL_TEMP": str(root / "local"), "ANSIBLE_NOCOLOR": "1",
            }, capture_output=True, text=True, timeout=45, check=False)
            output = result.stdout + result.stderr
            self.assertNotIn("SENSITIVE_PACKAGE_OUTPUT", output)
            invocation = json.loads(marker.read_text()) if marker.exists() else None
            return result.returncode, output, invocation

    def test_installs_only_the_exact_reviewed_package(self):
        code, output, invocation = self.run_upgrade()
        self.assertEqual(code, 0, output)
        self.assertEqual(invocation["name"], "gitlab-ee=19.5.8-ee.0")
        self.assertEqual(invocation["state"], "present")
        for option in ("only_upgrade", "force_apt_get", "fail_on_autoremove"):
            self.assertTrue(invocation[option], option)
        for option in ("update_cache", "auto_install_module_deps", "install_recommends",
                       "allow_downgrade", "allow_change_held_packages", "allow_unauthenticated"):
            self.assertFalse(invocation[option], option)

    def test_check_mode_and_at_target_skip_installation(self):
        for check, verify in ((True, False), (False, True)):
            with self.subTest(check=check, verify=verify):
                code, output, invocation = self.run_upgrade({
                    "gitlab_patch_verification_only": verify,
                    "gitlab_patch_backup_report": {},
                }, check=check)
                self.assertEqual(code, 0, output)
                self.assertIsNone(invocation)
                self.assertIn("changed=0", output)

    def test_missing_failed_or_mismatched_recovery_blocks_installation(self):
        for report in ({}, {"status": "failed"}, {"status": "created", "package": "gitlab-ce"}):
            with self.subTest(report=report):
                code, output, invocation = self.run_upgrade({"gitlab_patch_backup_report": report})
                self.assertNotEqual(code, 0, output)
                self.assertIsNone(invocation)

    def test_changed_target_or_disabled_hooks_block_installation(self):
        for overrides, skip in (({"gitlab_patch_target_version": "19.5.9-ee.0"}, False), ({}, True)):
            with self.subTest(overrides=overrides, skip=skip):
                code, output, invocation = self.run_upgrade(overrides, skip_reconfigure=skip)
                self.assertNotEqual(code, 0, output)
                self.assertIsNone(invocation)

    def test_package_failure_remains_a_failed_run(self):
        code, output, invocation = self.run_upgrade(apt_failure=True)
        self.assertNotEqual(code, 0, output)
        self.assertIsNotNone(invocation)

    def test_unknown_or_nonzero_result_cannot_report_success(self):
        for result in ({}, {"cache_updated": False, "rc": 1}):
            with self.subTest(result=result):
                code, output, invocation = self.run_upgrade(apt_result=result)
                self.assertNotEqual(code, 0, output)
                self.assertIsNotNone(invocation)
                self.assertIn("installation failed or returned an unknown result", output)

    def test_public_entrypoint_does_not_enable_installation_before_stage_completion(self):
        tasks = yaml.safe_load((REPOSITORY / "roles/gitlab_patch/tasks/main.yml").read_text())
        def walk(items):
            for task in items:
                yield task
                yield from walk(task.get("block", []))
        self.assertFalse(any(task.get("ansible.builtin.import_tasks") == "upgrade.yml" for task in walk(tasks)))
        self.assertTrue(any("ansible.builtin.fail" in task for task in tasks))


if __name__ == "__main__":
    unittest.main()
