# GitLab security upgrade

Confirmed scope: 2026-11-23

## Goal

Extend the existing `gitlab_patch` role to upgrade one APT-installed GitLab server
to an explicitly selected security-fixed version, with a maintenance window,
backups, and verification. The operator creates the VM snapshot before running Ansible.

Discovery and the complete reviewed upgrade sequence are implemented. Stages 1–3
and automated validation in T4.1 are complete: all 46 test methods, production lint,
and both playbook syntax checks passed. These tests use synthetic local responses.

T4.2 is awaiting a supplied disposable GitLab clone and SSH/sudo access. A live
upgrade, verification-only rerun, and recovery exercise have not been performed;
T4.2 and T4.3 remain open. See [TASKS.md](TASKS.md) for implementation notes and
[the role run instructions](roles/gitlab_patch/README.md) for operator prerequisites.

## MVP Features

- Keep `discover` as the default action; add an explicit `upgrade` action.
- Detect GitLab CE or EE and preserve that edition.
- Validate one reviewed upgrade step and install its exact APT package version.
- Require the operator's VM snapshot reference and a documented recovery procedure.
- Create fresh GitLab application and configuration backups before an upgrade.
- Check services, schema migrations, background migrations, and HTTP readiness.
- Record the old/new versions, backup artifacts, snapshot reference, and outcome.
- Stop on failure; report recovery information without automatically restoring data.

## Later / Out of Scope

- PHP and Java servers, Docker installations, multi-node GitLab, and Geo.
- Automatic VM snapshot creation or restoration.
- Automatic CVE discovery and target-version selection.
- Unattended schedules, multi-step upgrade loops, edition changes, or downgrades.
- General OS upgrades, reboots, and changes to the existing server-setup roles.

## Stack

| Part | Choice |
| --- | --- |
| Execution | Existing Ansible playbook and reusable `gitlab_patch` role |
| Target | One Debian/Ubuntu VM with an existing `gitlab-ce` or `gitlab-ee` APT installation |
| Access | Existing SSH account with sudo |
| Database | Existing GitLab PostgreSQL; discover whether it is local or external |
| Recovery | Operator-created VM snapshot plus GitLab application/configuration backups |
| Hosting integration | No hypervisor API integration in the first version |

## Structure

- `playbooks/patch_gitlab.yml`: select hosts and coordinate one server at a time.
- `inventory/gitlab.yml`: connection details and per-run upgrade inputs.
- `roles/gitlab_patch/tasks/main.yml`: select discovery or the upgrade sequence.
- `roles/gitlab_patch/tasks/discover.yml`: existing installed-version discovery.
- `roles/gitlab_patch/tasks/inspect.yml`: existing diagnostic observations.
- `roles/gitlab_patch/tasks/precheck.yml`: enforce upgrade prerequisites.
- `roles/gitlab_patch/tasks/backup.yml`: create and identify fresh backup artifacts.
- `roles/gitlab_patch/tasks/upgrade.yml`: install the exact selected package.
- `roles/gitlab_patch/tasks/verify.yml`: enforce post-upgrade checks.
- `roles/gitlab_patch/tasks/report.yml`: discovery and upgrade results.
- `roles/gitlab_patch/README.md`: run instructions, maintenance steps, and recovery procedure.

## Upgrade Process

1. Run discovery. Use vendor advisories to choose a fixed release and review the path
   from the installed version. Record advisory links and the exact target package
   version. A cached APT candidate is not an approved target.
2. Schedule downtime and follow the documented maintenance steps to pause CI work
   and prevent application writes, including Git access. Preserve Ansible access.
   The operator creates a consistent VM snapshot and supplies its reference.
3. Run upgrade prechecks: verify the expected starting version, edition, supported
   upgrade step, free space, required service health, and completed migrations.
   Refresh APT metadata for the upgrade action and confirm the exact target exists.
4. Create fresh GitLab application and separate configuration/secrets backups while
   writes remain paused. Use the existing configured application backup location.
   Check command results, identify artifacts from this run, and record their metadata.
   Retain the previous package/version details needed for recovery. Confirm backup
   coverage for any external database, object storage, or other data outside the VM.
5. Install only the exact selected GitLab package version using `ansible.builtin.apt`.
   Follow the package's supported configuration and migration behavior.
6. Verify the installed version, required services, database migrations, background
   migrations, and the configured readiness endpoint, with bounded waits. Treat
   unknown, unavailable, failed, or unfinished checks as an incomplete upgrade.
7. Produce the report. Resume writes and CI work only after verification succeeds.
   On failure, keep the maintenance state and report the failed step and recovery
   references. Recovery follows a separate operator-run procedure.

Each run performs one valid upgrade step. Repeat for required intermediate releases,
with completed migrations and a fresh recovery point for each step.

## Inputs

| Input | Purpose |
| --- | --- |
| `gitlab_patch_action` | `discover` by default; explicit `upgrade` to change packages |
| `gitlab_patch_expected_version` | Starting APT package version used to plan this run |
| `gitlab_patch_target_version` | Exact reviewed APT package version, including the edition suffix |
| `gitlab_patch_snapshot_reference` | Operator-supplied identifier for the recovery snapshot |
| `gitlab_patch_readiness_url` | Existing optional discovery input; required for upgrade verification |

Backup locations, the maintenance procedure, and advisory/upgrade-path references
must be documented for the actual installation before the first upgrade. No secret
values belong in inventory or reports. Snapshot references are operator attestations;
Ansible cannot verify the snapshot through a hypervisor API in this version.

## Decisions

### D1: Extend the existing role
- **Choice:** Add upgrade tasks to `gitlab_patch` and preserve default discovery behavior.
- **Why:** Reuses edition/version discovery and keeps GitLab-specific operations together.
- **Alternatives:** A separate upgrade role would duplicate discovery and inputs.

### D2: One explicit upgrade step per run
- **Choice:** Install a reviewed exact version through APT and preserve CE/EE.
- **Why:** GitLab can require intermediate releases and completed migrations between them.
- **Alternatives:** Installing the unqualified latest package can skip required stops.

### D3: Manual snapshots plus fresh GitLab backups
- **Choice:** The operator creates the VM snapshot; Ansible records its reference and
  creates fresh application and configuration backups before changing the package.
- **Why:** This matches the agreed recovery approach without hypervisor integration.
- **Alternatives:** Automatic snapshots require platform-specific credentials and code.
  Snapshot-only recovery does not cover data outside the VM.

### D4: Planned downtime
- **Choice:** Use a documented maintenance window for the single-server upgrade.
- **Why:** It permits consistent recovery points and application restarts.
- **Alternatives:** A zero-downtime procedure requires a different deployment design.

### D5: Explicit failure handling
- **Choice:** Stop on failure, retain maintenance state, and report recovery information.
- **Why:** Automatic rollback can discard new data and may require restoring database state.
- **Alternatives:** Installing an older package alone is not a complete rollback.

### D6: Reruns and check mode
- **Choice:** If already at the target, run verification only. Refuse downgrades and
  unexpected starting versions. Keep backups and package changes out of check mode.
- **Why:** Reruns must not repeat successful upgrades or imply a failed upgrade is healthy.
- **Alternatives:** Always backing up and reinstalling wastes time and obscures recovery.

## Validation

- Pass production `ansible-lint` and syntax checks.
- Test guards for missing inputs, wrong edition/version, unavailable target packages,
  failed backups, and failed or unfinished migration/readiness checks.
- Exercise a real upgrade on a disposable clone and verify a second run makes no changes.
- Exercise recovery using the matching old package, backup, and configuration on that clone.
- Confirm `--check` does not create backups, change packages, restart services, or execute migrations.

## Vendor References

- [Linux package upgrades](https://docs.gitlab.com/update/package/)
- [Required upgrade paths](https://docs.gitlab.com/update/upgrade_paths/)
- [Application backups and coverage](https://docs.gitlab.com/administration/backup_restore/backup_gitlab/)
- [Configuration and secrets backups](https://docs.gitlab.com/omnibus/settings/backups/)
- [Migration checks](https://docs.gitlab.com/update/background_migrations/)
- [Rollback prerequisites](https://docs.gitlab.com/update/package/downgrade/)
