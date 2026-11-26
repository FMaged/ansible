# GitLab discovery

Inspect an existing GitLab CE or EE Linux package installation on Debian or Ubuntu.
This is the discovery stage of `gitlab_patch`; upgrade and backup tasks are not yet
implemented. An explicit `upgrade` action validates inputs and package prerequisites,
then fails with an unavailable-action message, including under `--check`. A normal
upgrade request may refresh APT metadata. The role requires gathered facts, root access through `become`, and
`python3-apt` on the server for package facts. It installs no dependencies.

## Input

| Variable | Default | Purpose |
| --- | --- | --- |
| `gitlab_patch_action` | `discover` | `discover` inspects the server; `upgrade` validates the request, may refresh APT metadata, and currently stops before installing packages. |
| `gitlab_patch_expected_version` | Unset | Required for upgrade: exact installed stable APT package version, including `-ce.0` or `-ee.0`. |
| `gitlab_patch_target_version` | Unset | Required for upgrade: exact selected stable APT package version, including the edition suffix. |
| `gitlab_patch_advisory_urls` | Unset | Required for upgrade: nonempty list of vendor advisory HTTPS URLs reviewed for the target. |
| `gitlab_patch_upgrade_path_url` | Unset | Required for upgrade: HTTPS reference used to review the path, such as GitLab's upgrade-path documentation/tool. |
| `gitlab_patch_upgrade_path` | Unset | Required for upgrade: ordered list of exact APT package versions, including the starting release and required stops. |
| `gitlab_patch_snapshot_reference` | Unset | Required for upgrade: your existing VM snapshot reference. |
| `gitlab_patch_readiness_url` | Empty string | Optional full URL such as `https://gitlab.example.com/-/readiness?all=1`. An empty value skips HTTP checks. |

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
APT operations, even when the target has disappeared from repository metadata. Full
health and migration verification is still pending, so the current role stops after
printing `gitlab_patch_precheck_report` for both execution paths. Successful package
prechecks do not indicate that GitLab is ready to upgrade or resume service.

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
diagnostic commands retain their return code, output, and error message. A successful
playbook run means collection completed, not that the instance is healthy, patched,
backed up, or ready to upgrade. Empty or failed observations require investigation.

The background migration task uses `list` on GitLab 18.9 and later and `status` on
earlier versions. Versions before 18.5 may lack both commands; the report records
that error. Check those migrations with the version-appropriate Admin UI or vendor
instructions. Database migration output also needs review for entries marked `down`.

## Scope

The default `discover` action issues diagnostic commands only and does not refresh
APT metadata. The `upgrade` action can refresh metadata as described above. Neither
action installs packages, restarts services, reconfigures GitLab, executes migrations,
or creates backups in the current implementation.
Normal SSH, sudo, HTTP, and application logging may still occur during inspection.
Read-only commands also execute under `--check`, so check mode produces a report.

Use this first on a single-node Linux package installation. Multi-node and Geo
deployments need topology-specific checks and upgrade sequencing. These results
cover only the selected host, not every component of a distributed installation.

An APT candidate is not an approved upgrade target or proof of a CVE fix. Next, review
current vendor advisories, choose a fixed release, check required upgrade stops and
background migrations, and establish backups and recovery before implementing updates.

## Maintenance and recovery prerequisites

This is the operator procedure for the planned upgrade flow. Backup creation,
installation, and post-upgrade verification remain unimplemented; the current
`upgrade` action deliberately fails after prechecks. Do not interpret that failure
as a completed upgrade. Validate the full procedure on a disposable clone in T4.2
and T4.3 before using the completed flow on production.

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
   incoming email, and deployment/registry writers. Record each resume operation.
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
planned configuration backup. GitLab's `gitlab-ctl backup-etc --backup-path DIRECTORY`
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
| Fresh identifiable archives and installation/post-upgrade results | Planned automation in T2.2 and Stage 3; unavailable today. |
| Restore success and permission to resume service | Operator validation, including the clone recovery exercise; never implied by a snapshot reference or successful backup command. |

## Local validation tests

From the repository root, run `python3 -m unittest discover -s tests -v`.
The tests use local Ansible runs with synthetic inputs. They verify rejected inputs,
default discovery routing, Debian version ordering, recorded upgrade stops, cached
package availability, and verification-only selection. Repository queries use a fake
`apt-cache`; version comparisons use the real read-only `dpkg` command. Normal-mode
precheck tests run only when the target is already installed, so they skip APT entirely.
Tests do not connect to GitLab, refresh real APT metadata, or install packages. Versions
in the fixtures are examples, not a recommended upgrade target.

## References

- [GitLab service status](https://docs.gitlab.com/omnibus/maintenance/)
- [Database migration status](https://docs.gitlab.com/administration/raketasks/maintenance/)
- [Background migration checks](https://docs.gitlab.com/update/background_migrations/)
- [Readiness checks](https://docs.gitlab.com/administration/monitoring/health_check/)
- [Upgrade paths](https://docs.gitlab.com/update/upgrade_paths/)
