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
