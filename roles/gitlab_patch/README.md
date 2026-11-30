# GitLab discovery and reviewed upgrades

Inspect an existing GitLab CE or EE Linux package installation on Debian or Ubuntu.
The default `discover` action is read-only. An explicit `upgrade` action now runs
package prechecks, health and capacity checks, fresh backups, exact-version package
installation, and post-upgrade verification. If the target is already installed,
it performs verification only. Under `--check`, it previews prerequisites without
refreshing APT metadata, creating backups, installing packages, or claiming
post-upgrade verification.

The role requires gathered facts, root access through `become`, and `python3-apt`
on the server for package facts. It installs no Ansible dependencies.

Automated validation through T4.1 passed all 46 test methods, production lint, and
both playbook syntax checks. Live upgrade and recovery remain untested: T4.2 awaits
a supplied disposable clone and SSH/sudo access, and T4.3 follows that exercise.
Complete both before production use. See [the task record](../../TASKS.md) for status
and [the repository README](../../README.md) for the connection details needed to begin.

## Input

| Variable | Default | Purpose |
| --- | --- | --- |
| `gitlab_patch_action` | `discover` | `discover` inspects the server; `upgrade` performs one reviewed upgrade step, or verifies an already installed target. |
| `gitlab_patch_expected_version` | Unset | Required for upgrade: exact installed stable APT package version, including `-ce.0` or `-ee.0`. |
| `gitlab_patch_target_version` | Unset | Required for upgrade: exact selected stable APT package version, including the edition suffix. |
| `gitlab_patch_advisory_urls` | Unset | Required for upgrade: nonempty list of vendor advisory HTTPS URLs reviewed for the target. |
| `gitlab_patch_upgrade_path_url` | Unset | Required for upgrade: HTTPS reference used to review the path, such as GitLab's upgrade-path documentation/tool. |
| `gitlab_patch_upgrade_path` | Unset | Required for upgrade: ordered list of exact APT package versions, including the starting release and required stops. |
| `gitlab_patch_snapshot_reference` | Unset | Required for upgrade: your existing VM snapshot reference. |
| `gitlab_patch_readiness_url` | Empty string | Optional for discovery, required for upgrade; use the instance readiness endpoint with `?all=1`. |

Discovery does not require upgrade inputs. `inventory/gitlab.yml` leaves them empty
until actual deployment values are known. Unknown actions are rejected. Upgrade
requests reject empty values, common placeholders, and versions such as `latest`,
wildcards, or version numbers without an edition suffix. Version inputs use the stable
package format `[epoch:]major.minor.patch-ce.revision` or `-ee.revision`.

For upgrade, the readiness URL must be a real HTTP/HTTPS `/-/readiness` endpoint
(a GitLab subpath and `?all=1` are supported). Credentials, tokens, fragments, and
reserved example hostnames are rejected. Snapshot existence and server readiness
are not verified by input validation.

## Package prechecks

The upgrade action reads the installed package and checks the expected and target
versions with `dpkg --compare-versions`. It rejects downgrades, edition changes, and
starting versions that match neither the expected version nor the target. The reviewed
path must ascend using Debian version ordering. Expected and target must be adjacent
in that path, or equal and present in it for a verification-only request.

Record every required stop in `gitlab_patch_upgrade_path` after reviewing the vendor
upgrade notes for the actual instance. The role checks consistency with that supplied
path; it does not fetch advisory pages, calculate missing stops, certify CVE coverage,
or determine whether a vendor's conditional upgrade requirement applies. The URLs
record the operator's review and are not independently verified evidence of it.

When an installation is needed, a normal run refreshes APT metadata and checks the
exact target against binary `apt-cache madison` entries for the installed edition.
Source-only entries do not establish that an installable package exists. It uses the existing
repository configuration and does not add sources or alter package trust settings.
`--check` reads existing metadata without refreshing it and labels availability as
unverified for a real upgrade; missing cached versions fail the preview. Dependency
auto-installation is disabled for the metadata refresh.

If the target is already installed, the result selects `verify_only` and skips all
APT operations, even when the target has disappeared from repository metadata. It
also skips capacity checks and backup creation, and goes directly to bounded
post-upgrade verification in a normal run. Under `--check`, post-upgrade verification
is skipped even when the target is already installed. For a pending installation,
health and capacity prerequisites run in both normal and check mode.

The readiness request runs from the GitLab server. Its address must be allowed by
GitLab's monitoring endpoint configuration. TLS certificates are verified; use a
trusted certificate. Redirects are not followed, so a login redirect is not reported
as HTTP 200. Provide a URL without credentials or tokens.

## Collected information

Upgrade prechecks additionally require running services (including `puma`, `sidekiq`,
`gitaly`, and `gitlab-workhorse` by default), structured readiness with `all=1`, and
completed schema and batched background migrations in every configured Rails database.
The read-only Rails probe uses the installed version's migration context and status
enum. Missing APIs/tables or unrecognized results block the run; they never count as
completed migrations. Commands have timeouts. Raw Rails and HTTP output is suppressed.
Local versus external database/Gitaly endpoints and configured object stores are
reported without connection credentials. Local endpoints do not prove that mounted
volumes are covered by the VM snapshot; recovery coverage still needs operator review.

Set `gitlab_patch_space_budgets` to a mapping of absolute paths to positive free-byte
budgets. Include `/opt/gitlab`, `/var/opt/gitlab`, `/var/log/gitlab`, `/var/cache/apt`,
the application's configured backup path, and `gitlab_patch_config_backup_directory`
(default `/var/backups/gitlab-configuration`). Create backup directories beforehand.
Budgets on the same filesystem are added, so space cannot be counted twice. Size the
backup budgets for the actual data, temporary backup files, and package hooks; no
universal default can establish enough space. At-target verification skips this gate.

- Operating system, architecture, GitLab edition, and installed package version.
- APT policy and repository versions from existing local metadata.
- GitLab service status and installed bundled Ruby version.
- Database migration status and background migration status.
- Free disk space for `/`, `/var/opt/gitlab`, and `/var/log/gitlab`.
- Optional HTTP readiness status.

Results are printed and exposed as the host fact `gitlab_patch_report`. Failed
diagnostic commands retain their return code, output, and error message. For discovery,
a successful playbook run means collection completed, not that the instance is healthy, patched,
backed up, or ready to upgrade. Empty or failed observations require investigation.

The background migration task uses `list` on GitLab 18.9 and later and `status` on
earlier versions. Versions before 18.5 may lack both commands; the report records
that error. Check those migrations with the version-appropriate Admin UI or vendor
instructions. Database migration output also needs review for entries marked `down`.

## Scope

The default `discover` action issues diagnostic commands only and does not refresh
APT metadata. A real `upgrade` refreshes metadata when needed, creates fresh backups,
and installs the exact selected package. Normal package hooks reconfigure GitLab,
restart services as needed, and execute migrations. Check mode skips all those
mutations; read-only prerequisite probes still run. Normal SSH, sudo, HTTP, and
application logging can occur during inspection.

Use this first on a single-node Linux package installation. Multi-node and Geo
deployments need topology-specific checks and upgrade sequencing. These results
cover only the selected host, not every component of a distributed installation.

An APT candidate is not an approved upgrade target or proof of a CVE fix. Next, review
current vendor advisories, choose a fixed release, check required upgrade stops and
background migrations, and establish backups and recovery before running an upgrade.

## Exact package installation

`tasks/upgrade.yml` installs `gitlab-ce` or `gitlab-ee` at the exact reviewed APT
version after prechecks and backups succeed. Use the public playbook so every
prerequisite runs; do not invoke the task file directly.

The task requires matching package-precheck and completed-backup records, including
both application and configuration artifacts. Check mode and verification-only runs
skip the entire installation block. It uses `ansible.builtin.apt` with an exact
`package=version`, `state: present`, and `only_upgrade: true`; it does not request a
system-wide upgrade, refresh metadata again, install recommendations, or install
Ansible's module dependencies. APT resolves required dependencies normally. Package
removal, downgrades, held-package changes, and unauthenticated packages are refused.
There is no reboot task or forced service restart.

GitLab's normal package hooks own reconfiguration, service changes, and migrations;
the role neither suppresses them nor separately runs migrations. The task refuses
`/etc/gitlab/skip-auto-reconfigure`. Keep automatic migrations enabled in the site's
GitLab configuration for this single-node procedure. Existing automatic-backup
behavior is left intact, so capacity budgets must include package-hook backups too.
See [GitLab's Linux package upgrade procedure](https://docs.gitlab.com/update/package/).
Package output is hidden because hooks may print sensitive configuration details.
APT failure remains a failed run; successful package installation alone does not
establish service readiness.

## Post-upgrade verification

`tasks/verify.yml` re-reads package facts, requires exactly the original GitLab edition,
and compares its installed version with the target using Debian version rules. It
also requires dpkg to report a fully installed package without error flags, rejecting
unpacked or half-configured packages after failed hooks. It preserves the
starting-version facts for recovery reporting. The same task file supports
verification-only reruns without backups or installation.

After the version matches, it reuses the strict service, schema/background migration,
and structured readiness checks. Each probe gets at most `gitlab_patch_verify_attempts`
attempts (default `6`, allowed `1`–`60`), separated by `gitlab_patch_verify_delay`
seconds (default `10`, allowed `0`–`60`). Service and Rails commands have respective
120-second and 300-second timeouts, with forced termination after 10 further seconds;
HTTP requests have a 15-second socket timeout. These are per-probe limits, not a
single overall maintenance deadline. Prechecks retain one attempt. Failed, unfinished,
unavailable, and unknown results cannot pass verification when attempts run out.
No task starts services or executes migrations to make the checks pass.

`gitlab_patch_verify_report` records the package, target, observed final version, and
status (`in_progress`, `verified`, `failed`, or `skipped_check_mode`). A failure records
the task name and keeps a failed playbook exit status; raw Rails/HTTP responses are
hidden. Every invocation resets the report so an earlier success cannot survive a
failed or skipped verification. Under `--check`, all verification probes are skipped
and the final version remains null: the preview establishes neither installation nor
post-upgrade health. Verification settings are checked before any server operations.
Keep maintenance controls in place until the complete flow succeeds.

## Running the complete sequence

Populate the inventory connection and readiness settings, then store the reviewed
upgrade inputs in an operator-managed `upgrade-inputs.yml` file. Include the expected
and target versions, advisory/path references, snapshot reference, and capacity
budgets described above. Keep credentials and backup contents out of that file.
After completing the maintenance procedure, run:

```bash
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml -e gitlab_patch_action=discover
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml -e @upgrade-inputs.yml -e gitlab_patch_action=upgrade --check --diff
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml -e @upgrade-inputs.yml -e gitlab_patch_action=upgrade
```

Repeating the last command with the same reviewed inputs verifies an already
installed target and must report `changed=0`. It creates no new backups and does
not retrieve the previous run's recovery record; retain the original `recovery.json`
and off-host references. Add `--ask-become-pass` if sudo requires a password.

## Outcomes and failure reports

`gitlab_patch_report` retains the existing discovery format for `discover`. Upgrade
reports include starting, expected, target, and observed final versions; advisory
and upgrade-path references; snapshot reference; backup identifiers, paths, sizes,
and timestamps; installation-attempted and verification-only flags; and the failed
task when present. Raw package, Rails, and HTTP responses are excluded.

| Upgrade status | Meaning and operator action |
| --- | --- |
| `preview` | Prerequisites passed under check mode. No installation or post-upgrade verification is established. Keep maintenance controls for the real upgrade. |
| `verified` | Target version, package configuration, services, migrations, and readiness passed. Complete representative repository reads and controlled application write/CI checks before reopening access and resuming jobs. |
| `failed` | A discovery, precheck, backup, installation, or verification task failed. The report is printed and the playbook exits nonzero. Keep writes and CI paused; investigate or follow the recorded operator recovery procedure. |
| `validation_pending` | The report was reset before input validation. Invalid inputs stop before server operations and before the full operational report; use Ansible's validation error. This status is never success. |

Every upgrade invocation clears earlier outcomes before validating inputs. Backup
or verification failures retain the underlying failed task rather than only the
outer abort task. Partial backup metadata remains available. A null final version
means post-upgrade verification did not observe it; after an installation attempt,
package state may have changed despite failure. Do not infer an automatic rollback.

An unreachable host, controller interruption, or invalid task definition can prevent
Ansible's report handler from running. Preserve the earlier backup report and
protected recovery record; missing or incomplete reports never authorize reopening.
The role never restores data, removes maintenance controls, or unpauses runners.

## Fresh backup behavior

After successful upgrade prechecks, `backup.yml` creates application and configuration
backups. It skips all backup filesystem operations and commands under `--check` or
when the target is already installed. A real request that still needs an upgrade
creates a new recovery point each time; old artifacts are retained.

Prepare the configuration destination as an existing root-owned directory with mode
`0700`. Its resolved path must be separate from the application backup directory,
with neither nested inside the other. Each run allocates a private `gitlab-patch-*`
subdirectory and uses that unique name as the application's `BACKUP` identifier.
It refuses an existing application filename, invokes `gitlab-backup create`, and
requires the exact resulting file to be fresh, nonempty, regular, and mode `0600`.
GitLab's custom backup IDs disable its normal age-based cleanup; manage retention
separately after preserving the required recovery points. See [backup filename
options](https://docs.gitlab.com/administration/backup_restore/backup_gitlab/#backup-filename).

The configuration command writes into the new private directory. Exactly one fresh,
nonempty, root-owned `0600` tar archive must result. Command output is suppressed to
protect sensitive data. A failure aborts the run and preserves existing artifacts;
`gitlab_patch_backup_report` retains the failed task name and any application metadata
already verified. Do not run concurrent upgrades or backup jobs against this instance.
Keep writes paused using the maintenance procedure below.

On success, the report records artifact IDs, paths, sizes, modification times as Unix
seconds, starting package/version/edition, advisory/path references, and the operator's
snapshot reference. A root-only `recovery.json` in the run's configuration directory
persists that record. The sequence proceeds directly from verified local backups to
installation. Arrange protected off-host copies or replication independently; the role
does not copy archives off-host or pause between backup and installation. The record
identifies the old package; it does not download or retain a package binary.
Backup command success and file checks do not prove archive contents,
external-storage coverage, or a tested restore; T4.2/T4.3 still require clone evidence.

## Maintenance and recovery prerequisites

Validate this procedure on a disposable clone in T4.2 and T4.3 before using the
completed flow on production. Backup creation and a successful automated report
do not establish that recovery has been tested.

### Prepare the maintenance record

Keep a restricted change record outside this repository. Fill in actual values
before the window; references may identify secure records but must not contain
passwords, tokens, or backup contents.

| Record | Required details |
| --- | --- |
| Scope and ownership | Host, operator, window, recovery decision deadline, and who can restore the VM and external dependencies. |
| Reviewed step | Starting package name/version/architecture, exact target, advisory URLs, and required upgrade stops; populate the corresponding role inputs. Retain access to the matching old package. |
| Access controls | Every write entry point, its block/resume commands, runner and integration owners, and evidence that the blocks work. |
| Snapshot | Hypervisor/VM ID, snapshot ID and UTC creation time, included disks, excluded mounts, consistency method, retention, and restore instructions. Set `gitlab_patch_snapshot_reference` to this identifier. |
| Recovery artifacts | Exact application and configuration archive paths/IDs, sizes, UTC timestamps, starting version/edition, protected off-host copies, and external backup references. Fill these in as artifacts are created. |
| Recovery procedure | Version-specific vendor instructions, local commands and access requirements, dependency restore order, validation steps, and last clone restore result. |

### Pause work and establish the recovery point

1. Run discovery and review the actual deployment, migration state, storage mounts,
   and backup configuration. Resolve unknown health results and complete required
   migrations before the window. Prepare the backup directories and capacity budgets
   described above, including temporary files and recovery space.
2. Notify users. Pause all runners serving the instance so they accept no new jobs;
   allow active jobs and artifact uploads to finish, or explicitly cancel them and
   confirm their processes have stopped. Suspend pipeline schedules and external
   automation that creates work, including API clients, webhooks, repository mirrors,
   incoming email, and deployment/registry writers. Pause scheduled backup jobs
   (cron, timers, and external automation) and exclude concurrent operator runs;
   GitLab backups share a staging directory even when archive IDs differ. Record
   each resume operation.
3. Block client HTTP/HTTPS at the proxy or firewall, including UI, API, Git over
   HTTPS, registry and any alternate listeners. Close direct-to-host bypasses and
   existing write sessions. Block Git over SSH on every configured listener while
   preserving the management account and controller access. If Git and Ansible
   share port 22, use a tested account-aware control or restricted management route;
   a blanket SSH block would also prevent Ansible and recovery access.
4. Test the blocks from representative client and runner networks, including direct
   host addresses. Preserve SSH/sudo for Ansible, the server's readiness probe route,
   package repository access, and the internal database, Redis and Gitaly connections.
   A maintenance banner alone does not establish that writes are blocked.
5. Drain outstanding application/background work and address scheduled internal
   writers using the installed release's supported procedure. The role requires
   Puma, Sidekiq, Gitaly and Workhorse running, plus healthy dependencies. Stopping
   all GitLab services is incompatible with its prechecks. If the site's quiescence
   procedure cannot satisfy these checks, stop here and resolve that conflict on the
   clone; do not weaken service or migration checks to proceed.
6. With writes paused, create the operator-managed consistent VM snapshot. If the
   snapshot procedure requires shutdown or filesystem quiescing, complete it and
   return required services to health behind the access blocks before Ansible runs.
   Coordinate external recovery points over the same paused-write interval. Record
   which volumes and dependencies the snapshot actually covers.
7. Keep access blocks and producer pauses in place through prechecks, fresh backups,
   installation and verification. A check-mode preview creates no recovery artifacts.
   Repeat this preparation with a fresh recovery point for each required upgrade step.

### Backup locations and coverage

The application archive uses the installation's configured
`gitlab_rails['backup_path']`, normally `/var/opt/gitlab/backups`; confirm the effective
path rather than assuming the default. Record the archive produced by this run, not
an arbitrary newest file. Review any configured exclusions. Linux package application
backups omit object storage, Redis/Sidekiq jobs, configuration, and system keys/hooks;
inventory these separately. See [application backup coverage](https://docs.gitlab.com/administration/backup_restore/backup_gitlab/).

Use `gitlab_patch_config_backup_directory` (default
`/var/backups/gitlab-configuration`) as the separate protected destination for the
configuration backup. GitLab's `gitlab-ctl backup-etc --backup-path DIRECTORY`
backs up `/etc/gitlab`, including `gitlab.rb` and `gitlab-secrets.json`; its own default
destination is `/etc/gitlab/config_backup`. Preserve root-only access and keep secrets
separate from application archives in off-host storage too. Inventory TLS certificates,
SSH host keys, hooks, and other required files outside `/etc/gitlab` separately.
See [configuration backup guidance](https://docs.gitlab.com/omnibus/settings/backups/).

For each external PostgreSQL database, object-storage bucket, repository storage,
registry store, or mounted volume, record its owner, backup mechanism, artifact ID,
timestamp, restore commands, and consistency relationship to the application archive.
Verify whether the application backup covers each configured database and repository;
an external endpoint is neither proof of coverage nor proof of exclusion. Arrange
separate recovery for anything omitted. Confirm off-host copies remain accessible
after losing or reverting the VM. Unknown coverage blocks the upgrade.

### Recovery and reopening access

On any failure, retain the maintenance controls and capture the failed step and
available artifact references. The operator decides whether to investigate or recover
before the recorded deadline. The role neither restores data nor reopens access.

For snapshot recovery, follow the recorded hypervisor procedure and restore external
data to the coordinated recovery point; reverting the VM alone cannot revert external
databases or buckets. Keep the recovered host isolated from clients and job producers
until validation finishes.

For archive recovery, prepare a working installation of the exact backup version and
CE/EE edition, restore its configuration/secrets, and follow the release-appropriate
service-stop, application restore, and reconfigure sequence. Restore external data
according to the recorded dependency order. See [GitLab restore prerequisites and
procedure](https://docs.gitlab.com/administration/backup_restore/restore_gitlab/).
Installing the old package alone does not undo database migrations; use the matching
backup and [package rollback instructions](https://docs.gitlab.com/update/package/downgrade/).

Before reopening after an upgrade or recovery, verify the intended package version,
required services, readiness, schema/background migrations, and representative
repository reads. Perform controlled application write/CI checks under operator-only
access and record their outcomes. Confirm restored encrypted data is usable after
recovery. Then remove the recorded access blocks, restore integrations/schedules,
and unpause runners in a controlled order. Monitor the resumed workload. Backup
creation and healthy prechecks alone do not demonstrate a successful restore.

### What Ansible can establish

| Evidence | Current responsibility |
| --- | --- |
| Package/version/path consistency, service status, structured readiness, migration state, free-space budgets | Automated prechecks; results describe the selected host at check time. |
| Advisory applicability, complete upgrade path, paused jobs/writes, snapshot existence/consistency, external coverage, usable old package, and tested recovery | Operator attestations recorded outside Ansible; input validation does not prove them. |
| Fresh identifiable archives | Backup command results, exact application filename, and a dedicated configuration directory are checked; this does not establish restorability. |
| Installation/post-upgrade results | Automated exact-package installation followed by strict verification; failures retain a nonzero exit status and recovery metadata. |
| Restore success and permission to resume service | Operator validation, including the clone recovery exercise; never implied by a snapshot reference or successful backup command. |

## Local validation tests

From the repository root, run `python3 -m unittest discover -s tests -v`.
The tests use local Ansible runs with synthetic inputs. They verify rejected inputs,
default discovery routing, Debian version ordering, recorded upgrade stops, cached
package availability, and verification-only selection. Repository queries use a fake
`apt-cache`; version comparisons use the real read-only `dpkg` command. Normal-mode
precheck tests run only when the target is already installed, so they skip APT entirely.
Backup tests run the actual task file with isolated fake GitLab executables and
current-user ownership checks, covering artifact identity, failures, private output,
and skipped execution. Tests do not connect to GitLab, refresh real APT metadata,
or install packages. Installation tests substitute a local fake APT module to check
exact arguments, prerequisite gates, skipped runs, and failure propagation; they do
not exercise real package hooks. Verification tests substitute package facts and health
responses to exercise fresh version checks, transient recovery, retry exhaustion,
unknown results, hidden output, check mode, and read-only reruns. Versions in the
fixtures are examples, not a recommended upgrade target. Flow tests run the connected
role with local action-plugin substitutes for server probes and APT. They replace
artifact creation inside the backup block while retaining its skip conditions and
rescue behavior; the separate backup tests validate real temporary artifacts. Flow
tests cover ordering, failure reporting, check mode, default discovery, and reruns.
They also exercise stopped services, unfinished schema/background migrations, unknown
migration output, and failed or ambiguous readiness through the complete role. These
cases must stop before backups and installation in normal and check mode. Failures
after installation must retain recovery metadata and a nonzero exit status; unhealthy
at-target reruns must fail without mutations. Unexpected versions, edition changes,
and downgrades must stop before any APT or backup operation.

Validate the Ansible files without connecting to inventory hosts:

```bash
ansible-lint --offline
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml --syntax-check
ansible-playbook -i inventory/hosts.yml playbooks/server.yml --syntax-check
```

The repository's lint configuration requires the production profile. Offline lint
expects the collections pinned in `requirements.yml` to be installed already.

## References

- [GitLab service status](https://docs.gitlab.com/omnibus/maintenance/)
- [Database migration status](https://docs.gitlab.com/administration/raketasks/maintenance/)
- [Background migration checks](https://docs.gitlab.com/update/background_migrations/)
- [Readiness checks](https://docs.gitlab.com/administration/monitoring/health_check/)
- [Upgrade paths](https://docs.gitlab.com/update/upgrade_paths/)
