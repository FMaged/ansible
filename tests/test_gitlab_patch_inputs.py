import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[1]
UPGRADE_INPUTS = {
    "gitlab_patch_action": "upgrade",
    "gitlab_patch_expected_version": "19.5.7-ee.0",
    "gitlab_patch_target_version": "19.5.8-ee.0",
    "gitlab_patch_snapshot_reference": "vm-42-before-upgrade-20261123",
    "gitlab_patch_readiness_url": "https://gitlab.internal/-/readiness?all=1",
    "gitlab_patch_advisory_urls": ["https://docs.gitlab.com/releases/patches/patch-release-gitlab-19-6-1-released/"],
    "gitlab_patch_upgrade_path_url": "https://docs.gitlab.com/update/upgrade_paths/",
    "gitlab_patch_upgrade_path": ["19.5.7-ee.0", "19.5.8-ee.0"],
}
UNAVAILABLE = "the upgrade action is not implemented yet"
DISCOVERY = "This role requires Debian or Ubuntu with APT"


class GitLabPatchInputsTest(unittest.TestCase):
    def run_role(self, inputs, check=True):
        with tempfile.TemporaryDirectory(prefix="gitlab-input-test-") as directory:
            playbook = Path(directory) / "playbook.yml"
            playbook.write_text(json.dumps([{
                "name": "Validate inputs locally without contacting GitLab",
                "hosts": "localhost",
                "connection": "local",
                "gather_facts": False,
                "vars": {
                    "ansible_facts": {"distribution": "TestOS", "pkg_mgr": "none"},
                    **inputs,
                },
                "roles": ["gitlab_patch"],
            }]))
            command = ["ansible-playbook", "-i", "localhost,", str(playbook)]
            if check:
                command.append("--check")
            result = subprocess.run(
                command,
                cwd=REPOSITORY,
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(REPOSITORY / "ansible.cfg"),
                    "ANSIBLE_LOCAL_TEMP": str(Path(directory) / "ansible-tmp"),
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("changed=0", output)
        return output

    def test_discovery_needs_no_upgrade_inputs(self):
        for inputs in ({}, {"gitlab_patch_action": "discover"}):
            with self.subTest(inputs=inputs):
                output = self.run_role(inputs)
                self.assertIn(DISCOVERY, output)
                self.assertNotIn(UNAVAILABLE, output)

    def test_unknown_action_is_rejected(self):
        output = self.run_role({"gitlab_patch_action": "update"})
        self.assertIn("value of gitlab_patch_action must be one of", output)
        self.assertNotIn(DISCOVERY, output)

    def test_required_inputs_are_missing_or_empty(self):
        required = set(UPGRADE_INPUTS) - {"gitlab_patch_action"}
        for name in sorted(required):
            for missing in (True, False):
                with self.subTest(name=name, missing=missing):
                    inputs = dict(UPGRADE_INPUTS)
                    if missing:
                        del inputs[name]
                    else:
                        inputs[name] = [] if isinstance(inputs[name], list) else ""
                    output = self.run_role(inputs)
                    self.assertIn(name + " must", output)
                    self.assertNotIn(UNAVAILABLE, output)
                    self.assertNotIn(DISCOVERY, output)

    def test_invalid_values_are_rejected(self):
        cases = [
            ("gitlab_patch_expected_version", "19.5.7"),
            ("gitlab_patch_target_version", "latest"),
            ("gitlab_patch_target_version", "19.5.*-ee.0"),
            ("gitlab_patch_snapshot_reference", "<snapshot-id>"),
            ("gitlab_patch_snapshot_reference", "TODO"),
            ("gitlab_patch_readiness_url", "https://gitlab.example.com/-/readiness"),
            ("gitlab_patch_readiness_url", "https://gitlab.internal/users/sign_in"),
            ("gitlab_patch_readiness_url", "https://user:password@gitlab.internal/-/readiness"),
            ("gitlab_patch_readiness_url", "https://gitlab.internal/-/readiness?token=example"),
            ("gitlab_patch_advisory_urls", ["TODO"]),
            ("gitlab_patch_upgrade_path_url", "https://example.com/path"),
        ]
        for name, value in cases:
            with self.subTest(name=name, value=value):
                output = self.run_role({**UPGRADE_INPUTS, name: value})
                self.assertIn(name + " must", output)
                self.assertNotIn(UNAVAILABLE, output)
                self.assertNotIn(DISCOVERY, output)

    def test_valid_upgrade_reaches_package_discovery(self):
        for check in (True, False):
            for edition in ("ce", "ee"):
                with self.subTest(check=check, edition=edition):
                    output = self.run_role({
                        **UPGRADE_INPUTS,
                        "gitlab_patch_expected_version": f"19.5.7-{edition}.0",
                        "gitlab_patch_target_version": f"19.5.8-{edition}.0",
                        "gitlab_patch_readiness_url": "https://gitlab.internal/gitlab/-/readiness",
                    }, check=check)
                    self.assertIn(DISCOVERY, output)
                    self.assertNotIn(UNAVAILABLE, output)


if __name__ == "__main__":
    unittest.main()
