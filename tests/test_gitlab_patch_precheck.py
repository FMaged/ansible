import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_gitlab_patch_inputs import REPOSITORY, UPGRADE_INPUTS


class GitLabPatchPrecheckTest(unittest.TestCase):
    def run_precheck(self, overrides=None, available=None, check=True, repository_lines=None, repository_rc=0):
        inputs = {
            **UPGRADE_INPUTS,
            "gitlab_patch_package_name": "gitlab-ee",
            "gitlab_patch_package_version": "19.5.7-ee.0",
            **(overrides or {}),
        }
        if available is None:
            available = [inputs["gitlab_patch_target_version"]]
        if repository_lines is None:
            repository_lines = [
                f" {inputs['gitlab_patch_package_name']} | {version} | https://packages.internal stable/main amd64 Packages"
                for version in available
            ]
        with tempfile.TemporaryDirectory(prefix="gitlab-precheck-test-") as directory:
            root = Path(directory)
            cache_marker = root / "cache-read"
            apt_cache = root / "apt-cache"
            apt_cache.write_text(
                "#!/usr/bin/python3\n"
                "import sys\nfrom pathlib import Path\n"
                f"assert sys.argv[1:] == ['madison', {inputs['gitlab_patch_package_name']!r}]\n"
                f"Path({str(cache_marker)!r}).touch()\n"
                f"lines = {repository_lines!r}\n"
                "for line in lines:\n"
                "    print(line)\n"
                f"sys.exit({repository_rc!r})\n"
            )
            apt_cache.chmod(0o700)
            playbook = root / "playbook.yml"
            playbook.write_text(json.dumps([{
                "name": "Check package prechecks with synthetic package metadata",
                "hosts": "localhost",
                "connection": "local",
                "gather_facts": False,
                "vars": {
                    **inputs,
                    "ansible_remote_tmp": str(root / "remote-tmp"),
                    "ansible_python_interpreter": "/usr/bin/python3",
                },
                "environment": {"PATH": f"{root}:{os.environ['PATH']}"},
                "tasks": [
                    {"name": "Run the package prechecks", "ansible.builtin.import_tasks":
                     str(REPOSITORY / "roles/gitlab_patch/tasks/precheck.yml")},
                    {"name": "Print the precheck report", "ansible.builtin.debug":
                     {"var": "gitlab_patch_precheck_report"}},
                ],
            }]))
            command = ["ansible-playbook", "-i", "localhost,", str(playbook)]
            if check:
                command.append("--check")
            else:
                self.assertEqual(inputs["gitlab_patch_package_version"], inputs["gitlab_patch_target_version"])
            result = subprocess.run(
                command,
                cwd=REPOSITORY,
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(REPOSITORY / "ansible.cfg"),
                    "ANSIBLE_LOCAL_TEMP": str(root / "ansible-tmp"),
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            cache_was_read = cache_marker.exists()
        output = result.stdout + result.stderr
        self.assertIn("changed=0", output)
        return result.returncode, output, cache_was_read

    def test_check_mode_uses_cached_exact_version(self):
        code, output, cache_read = self.run_precheck()
        self.assertEqual(code, 0, output)
        self.assertTrue(cache_read)
        self.assertIn("Cached only; freshness is unverified", output)
        self.assertIn("backup_then_upgrade", output)

    def test_version_neighbour_is_not_an_exact_match(self):
        code, output, _ = self.run_precheck(available=["19.5.80-ee.0"])
        self.assertNotEqual(code, 0, output)
        self.assertIn("exact target package is absent", output)

    def test_source_only_or_other_package_does_not_prove_availability(self):
        for line in (
            "gitlab-ee | 19.5.8-ee.0 | https://packages.internal stable/main Sources",
            "gitlab-ce | 19.5.8-ee.0 | https://packages.internal stable/main amd64 Packages",
            "gitlab-ee | 19.5.8-ee.0 |",
        ):
            with self.subTest(line=line):
                code, output, _ = self.run_precheck(repository_lines=[line])
                self.assertNotEqual(code, 0, output)
                self.assertIn("exact target package is absent", output)

    def test_failed_repository_query_blocks_upgrade(self):
        code, output, _ = self.run_precheck(repository_rc=100)
        self.assertNotEqual(code, 0, output)
        self.assertIn("non-zero return code", output)
        self.assertNotIn("backup_then_upgrade", output)

    def test_community_edition_uses_its_own_package(self):
        code, output, cache_read = self.run_precheck({
            "gitlab_patch_package_name": "gitlab-ce",
            "gitlab_patch_package_version": "19.5.7-ce.0",
            "gitlab_patch_expected_version": "19.5.7-ce.0",
            "gitlab_patch_target_version": "19.5.8-ce.0",
            "gitlab_patch_upgrade_path": ["19.5.7-ce.0", "19.5.8-ce.0"],
        })
        self.assertEqual(code, 0, output)
        self.assertTrue(cache_read)
        self.assertIn("backup_then_upgrade", output)

    def test_invalid_step_stops_before_reading_apt(self):
        cases = [
            ({"gitlab_patch_package_version": "19.5.6-ee.0"}, "Refusing a downgrade or an installed GitLab version"),
            ({"gitlab_patch_package_version": "19.5.9-ee.0", "gitlab_patch_expected_version": "19.5.9-ee.0"}, "Refusing a downgrade"),
            ({"gitlab_patch_target_version": "19.5.8-ce.0"}, "preserve the installed GitLab edition"),
            ({"gitlab_patch_upgrade_path": ["19.5.7-ee.0", "19.5.8-ee.0", "19.5.6-ee.0"]}, "non-zero return code"),
            ({
                "gitlab_patch_package_version": "19.2.9-ee.0",
                "gitlab_patch_expected_version": "19.2.9-ee.0",
                "gitlab_patch_target_version": "19.6.1-ee.0",
                "gitlab_patch_upgrade_path": ["19.2.9-ee.0", "19.5.8-ee.0", "19.6.1-ee.0"],
            }, "do not skip a recorded stop"),
            ({
                "gitlab_patch_package_version": "1:19.5.7-ee.0",
                "gitlab_patch_expected_version": "1:19.5.7-ee.0",
                "gitlab_patch_target_version": "19.6.1-ee.0",
            }, "Refusing a downgrade"),
        ]
        for overrides, message in cases:
            with self.subTest(overrides=overrides):
                code, output, cache_read = self.run_precheck(overrides)
                self.assertNotEqual(code, 0, output)
                self.assertIn(message, output)
                self.assertFalse(cache_read)

    def test_debian_numeric_ordering(self):
        code, output, _ = self.run_precheck({
            "gitlab_patch_expected_version": "19.5.9-ee.0",
            "gitlab_patch_package_version": "19.5.9-ee.0",
            "gitlab_patch_target_version": "19.5.10-ee.0",
            "gitlab_patch_upgrade_path": ["19.5.9-ee.0", "19.5.10-ee.0"],
        })
        self.assertEqual(code, 0, output)

    def test_already_at_target_skips_apt(self):
        for check in (True, False):
            with self.subTest(check=check):
                code, output, cache_read = self.run_precheck({
                    "gitlab_patch_package_version": "19.5.8-ee.0",
                }, available=[], check=check)
                self.assertEqual(code, 0, output)
                self.assertFalse(cache_read)
                self.assertIn("verify_only", output)
                self.assertIn("Not checked; target is already installed", output)


if __name__ == "__main__":
    unittest.main()
