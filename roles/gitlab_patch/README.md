# gitlab_patch

Inspects or upgrades one GitLab server (CE or EE, installed with APT, single node).

**Not yet tried on a real server.** The tests use fake responses. Try an upgrade and
a restore on a copy of your server before using it on production.

## Discover (default)

Reports versions, services, migrations and disk space. It installs nothing.

Set the address and SSH user in `inventory/gitlab.yml`, then run:

```bash
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml
```

Add `--ask-become-pass` if sudo needs a password. A successful run means the
information was collected, not that GitLab is healthy.

## Upgrade

One run performs one upgrade step:

1. Check the inputs and versions.
2. Check services, migrations, readiness and disk space.
3. Back up the application and the configuration.
4. Install the exact target package.
5. Verify the version, services, migrations and readiness.
6. Print a report.

If the target is already installed, it only verifies.

### Before you run it (by hand)

- Read GitLab's security advisories and
  [upgrade path](https://docs.gitlab.com/update/upgrade_paths/). Pick the target.
- Pause runners, schedules and backup jobs. Block user HTTP and Git access, but keep
  your SSH access and leave GitLab's services running.
- Take a VM snapshot.
- Make sure anything outside the VM (database, object storage) has its own backup.
- Create the configuration backup directory:
  `sudo install -d -m 700 /var/backups/gitlab-configuration`

### Inputs

Save these in `upgrade-inputs.yml`. Replace every value; the versions only show the format.

```yaml
gitlab_patch_expected_version: "18.5.1-ce.0"   # installed now
gitlab_patch_target_version: "18.5.2-ce.0"
gitlab_patch_upgrade_path: ["18.5.1-ce.0", "18.5.2-ce.0"]   # include required stops
gitlab_patch_upgrade_path_url: "https://docs.gitlab.com/update/upgrade_paths/"
gitlab_patch_advisory_urls: ["https://..."]
gitlab_patch_snapshot_reference: "your-snapshot-id"
gitlab_patch_readiness_url: "https://your-gitlab/-/readiness?all=1"
gitlab_patch_space_budgets:   # free bytes needed; size these for your data
  /opt/gitlab: 5000000000
  /var/opt/gitlab: 5000000000
  /var/log/gitlab: 1000000000
  /var/cache/apt: 3000000000
  /var/opt/gitlab/backups: 20000000000   # your GitLab backup path
  /var/backups/gitlab-configuration: 100000000
```

Optional: `gitlab_patch_config_backup_directory`, `gitlab_patch_required_services`,
`gitlab_patch_verify_attempts` (6) and `gitlab_patch_verify_delay` (10 seconds).

### Run

Preview first, then upgrade:

```bash
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml -e @upgrade-inputs.yml -e gitlab_patch_action=upgrade --check
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml -e @upgrade-inputs.yml -e gitlab_patch_action=upgrade
```

The preview makes no backups and installs nothing.

### After

- `verified`: check a repository and a CI job, then reopen access.
- `failed`: keep access blocked and look at `failed_step` in the report.

The role never restores or rolls back. To recover, use the VM snapshot, or
[restore the backup](https://docs.gitlab.com/administration/backup_restore/restore_gitlab/)
onto the same GitLab version and edition. Installing the old package alone does not
undo database changes.

Backups stay on the server, so copy them elsewhere. Each configuration backup folder
also has a `recovery.json` listing what was made. Old backups are not cleaned up.

## Workarounds

| Problem | What the role does |
| --- | --- |
| Ansible 2.19 can print a failed APT message even with `no_log` | Does not let the APT task fail itself; a following check fails with a safe message. |
| Cached package facts can hide the new version | Reads the result of a fresh `package_facts` call after installing. |
| The background migration command was renamed | Discovery uses `list` on 18.9+ and `status` before. Below 18.5, check in the Admin area. |
| Command output alone cannot prove migrations finished | The upgrade asks Rails directly (`files/health.rb`). An unknown answer counts as failure. |
| The newest backup file may not be from this run | Gives each backup a unique name and checks that exact file. |
| Two paths on one disk could count the same free space twice | Adds up the budgets per filesystem. |
| A failure could end the run without a report | Prints the report first, then fails the run. |
| Services need time after an upgrade | Retries the checks a limited number of times. |
