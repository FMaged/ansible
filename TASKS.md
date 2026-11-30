# GitLab security upgrade: Tasks

Source: [PLAN.md](PLAN.md). These tasks extend the existing `gitlab_patch` role.
Complete tasks in order. Notes record the state when each task was completed;
earlier references to disabled installation describe the gates used during development.

Current status: Stages 1–3 and T4.1 are complete. All 46 test methods, production lint,
and both playbook syntax checks passed. T4.2 awaits a supplied disposable clone and
SSH/sudo access; T4.3 follows that exercise. Live upgrade and recovery remain untested.

## Stage 1: Validate an upgrade request

Outcome: discovery still works, and an upgrade request can be checked without
changing GitLab. Keep package installation disabled until Stage 3 is complete.

### [x] T1.1: Add the action and upgrade inputs
**What:** Add `discover` and `upgrade` actions with conditional input validation.
**Why:** Existing discovery runs must stay read-only; upgrades need explicit inputs.
**How:** Update defaults, argument specs, task routing, and inventory examples. Default
to `discover`. Require the expected version, exact target package version, snapshot
reference, and readiness URL for `upgrade`. Validate action choices and reject empty
or placeholder upgrade inputs. An unsupported or unfinished action must fail clearly.
**Notes:** Added action routing, conditional version/snapshot/readiness validation,
argument specs, and inventory/documentation updates. Valid upgrade requests explicitly
fail until the upgrade sequence is implemented, in normal and check mode. Production
lint and syntax checks pass; five tests exercise 24 local Ansible cases without
contacting GitLab or changing packages. Package availability, edition consistency,
upgrade paths, and real server health remain for T1.2/T1.3.

### [x] T1.2: Validate the package and upgrade step
**What:** Add version, edition, repository, and upgrade-path checks in `precheck.yml`.
**Why:** The APT candidate may skip required GitLab releases or change the intended scope.
**How:** Reuse discovery. Preserve CE/EE, reject downgrades and unexpected starting
versions, and require recorded vendor advisory and upgrade-path references. Refresh
APT metadata only in a real upgrade run and confirm the exact target is available.
Use Debian package version comparison. If already at the target, select verification
only. In check mode, label cached package availability as unverified for a real upgrade.
**Notes:** Completed package prechecks using discovery and Debian version comparison,
preserving CE/EE and rejecting downgrades, unexpected starting versions, and skipped
recorded stops. Advisory and path references record operator review; the role does
not calculate vendor-required stops or certify CVE coverage. Normal upgrade requests
refresh APT metadata; check mode uses cached metadata and marks freshness unverified.
Availability requires an exact binary package entry, rejecting source-only matches.
At-target runs select verification only and skip APT. All 13 test methods pass
(five input tests and eight package-precheck tests), as do production lint and both
playbook syntax checks. Tests use synthetic repositories; no live GitLab upgrade or
real APT refresh was performed. Installation remains disabled pending later stages.

### [x] T1.3: Enforce health and migration prerequisites
**What:** Turn diagnostic observations into explicit upgrade checks.
**Why:** Successful collection alone does not establish that an upgrade can proceed.
**How:** Check required services, readiness, free space for backups/installing packages,
schema migrations, and background migrations. Use version-appropriate checks; reject
failed, unknown, unavailable, or unfinished results. Identify local versus external
database/storage dependencies and flag recovery coverage that still needs confirmation.
**Notes:** Added bounded read-only service, Rails migration, structured readiness,
and capacity checks. The probe inspects all configured databases, requires regular
and post-deployment migration paths, and reads completed background states from the
installed version. Unknown APIs/results fail closed. Recovery dependencies omit
credentials; free-space budgets are combined per filesystem. Four focused parser
tests, syntax checks, and production lint pass. Stage review findings were fixed.
Ruby is unavailable on the controller; execution of the Rails probe remains part of
the required clone validation in T4.2.

## Stage 2: Prepare recovery and backups

Outcome: a validated upgrade request can produce fresh, identifiable recovery
artifacts while GitLab writes remain paused. Package installation remains disabled.

### [x] T2.1: Document maintenance and recovery prerequisites
**What:** Define the operator steps around the upgrade run.
**Why:** The operator owns snapshot creation, and downtime must cover every write path.
**How:** Extend the role README with the sequence for pausing CI work and blocking
application writes, including HTTP and Git access, while preserving Ansible and
required internal services. Record the snapshot reference and recovery procedure.
Document application/configuration backup locations and coverage for external storage
or databases. Distinguish operator attestations from checks Ansible can perform.
**Notes:** Extended the role README with the maintenance sequence, write-path blocks,
preserved management/internal access, snapshot and artifact record, backup locations
and external coverage, operator-run recovery, and controlled reopening. Separated
operator attestations from implemented checks and future automation. Checked against
role defaults/task routing and current vendor backup/restore guidance; documentation
diff checks pass. No live maintenance or restore was performed; clone validation
remains T4.2/T4.3. Existing unrelated root README changes are excluded.

### [x] T2.2: Create and identify fresh GitLab backups
**What:** Implement `backup.yml` for application data and separate configuration/secrets.
**Why:** Package installation must have a usable recovery point for the starting version.
**How:** Use the configured GitLab application backup location and a separate protected
configuration backup destination. Keep sensitive output out of logs. Check commands
and artifacts from this run, recording identifiers, sizes, timestamps, and version/
edition metadata without using an arbitrary newest-file match. Stop on backup failure.
Retain old package details and recovery references. Skip backup creation during
check mode and verification-only reruns; do not claim a restore was tested here.
**Notes:** Added backup tasks after successful prechecks. Each real upgrade request
uses a unique application archive ID and a separate protected configuration run
directory. Commands and fresh, nonempty, private artifacts are checked; failures
stop execution and print safe partial recovery metadata. A root-only recovery.json
records identifiers, sizes, timestamps, starting package/version/edition, and recovery
references. Check mode and verification-only runs create nothing. All 21 test methods
pass, including 12 synthetic backup scenarios; production lint and both playbook
syntax checks pass. Stage 2 Ansible review findings were fixed: failure metadata is
visible and maintenance explicitly excludes concurrent/scheduled backups. No live
GitLab backup or restore was performed; clone validation remains T4.2/T4.3. Package
installation remains disabled. Existing unrelated root README changes are excluded.

## Stage 3: Apply and verify one upgrade step

Outcome: the role can perform the full upgrade sequence and produce a useful success
or failure report. A successful rerun at the target performs verification only.

### [x] T3.1: Install the exact GitLab package
**What:** Implement `upgrade.yml` using `ansible.builtin.apt`.
**Why:** This is the task that actually updates GitLab and its bundled components.
**How:** Install `gitlab-ce` or `gitlab-ee` at the exact reviewed package version only
after all prerequisites and backups succeed. Follow supported package configuration
and migration behavior. Do not change edition, upgrade unrelated OS packages, reboot,
or downgrade. Skip installation if already at the target. Check mode must not perform
package changes, restarts, or migrations.
**Notes:** Added upgrade.yml with matching precheck/backup gates and an exact-version
APT installation that preserves edition, refuses downgrades/removals/held-package
changes, and skips check mode and verification-only runs. Normal package hooks own
reconfiguration and migrations; skip-auto-reconfigure blocks installation. The task
captures APT output and requires a recognized successful result with a sanitized
failure message, avoiding an observed Ansible 2.19 no_log error-summary leak. Seven
installation tests and two routing regression tests pass, along with production
lint and both playbook syntax checks. Ansible review has no remaining findings.
Per the stage gate, installation stays disconnected from main.yml until T3.3;
T3.2 adds post-upgrade verification first. Tests use a fake APT module; no packages
were installed, and real package hooks remain for clone validation in T4.2.

### [x] T3.2: Verify the upgraded instance
**What:** Implement strict post-upgrade checks in `verify.yml`.
**Why:** Installing a package is not sufficient evidence that GitLab is usable.
**How:** Re-read the installed version and verify it matches the target. Check required
services, database migrations, background migrations, and HTTP readiness. Use bounded
waits and fail on unknown or unsuccessful results. Reuse this task file for reruns
already at the target. A check-mode preview must not claim the target was installed
or that post-upgrade verification passed.
**Notes:** Added verify.yml with fresh package-result checks, preserved edition,
Debian target-version comparison, and reused strict health/migration/readiness probes
with bounded attempts and delays. Reports reset on every invocation, retain safe
failure details, and never claim verification under check mode. Verification-only
reruns report changed=0. Tests caught and fixed stale host facts masking fresh
package discovery; verification now reads the registered module result directly.
All 28 existing regression tests passed; all seven new verification test methods
passed after that fix. Production lint, both playbook syntax checks, and Ansible
review pass. Tests use synthetic package/probe responses; no live GitLab verification
was performed. Installation and verification remain disconnected until T3.3; clone
validation remains T4.2. Existing unrelated root README changes are excluded.

### [x] T3.3: Connect the sequence and report failures
**What:** Wire the complete action flow and extend the existing report.
**Why:** Operators need to know whether to resume work or begin recovery.
**How:** Route real upgrades through discovery, prechecks, backups, installation, and
verification. Preserve the default discovery behavior. Report starting/target/final
versions, advisory references, backup artifacts, snapshot reference, and the failed
step when applicable. Preserve a failed playbook exit status after reporting; do not
automatically restore data or reopen access on failure. Document resuming writes/CI
only after verification succeeds and the maintenance state to retain on failure.
**Notes:** Connected discovery, package/health/capacity prechecks, fresh backups,
exact-version installation, and strict verification. Reports reset per invocation
and retain starting/target/observed final versions, advisory/path/snapshot references,
partial backup metadata, installation-attempted state, and the underlying failed
task. Reporting is followed by an explicit fatal task on failure. At-target reruns
skip APT, capacity checks, and backups; verification also rejects incomplete dpkg
configuration. Check mode reports only a preview. Documented operator-controlled
reopening after verification and retained maintenance on failure, including cases
where an unreachable host or controller interruption prevents a final report.
All 42 test methods pass, including seven connected-flow tests covering ordering,
discovery, check mode, reruns, and failures across the sequence. Production lint,
both playbook syntax checks, and the Stage 3 Ansible review pass. Tests use synthetic
server responses; live upgrade and recovery remain T4.2/T4.3. Unrelated root README
edits are excluded.

## Stage 4: Validate execution and recovery

Outcome: automated checks pass, and upgrade, rerun, check-mode, and recovery behavior
have been exercised on a disposable clone before use on the real GitLab instance.

### [x] T4.1: Check failure paths and Ansible validation
**What:** Add focused tests for conditions that must block or fail an upgrade.
**Why:** A failed backup or ambiguous health result must never allow a reported success.
**How:** Cover missing inputs, unexpected versions, edition changes, downgrades,
unavailable target packages, failed backups, stopped services, incomplete/unknown
migrations, and failed readiness. Verify discovery performs no changes and at-target
runs skip backups/installing packages. Run syntax checks and production `ansible-lint`.
**Notes:** Added 28 complete-role scenarios in four test methods. Stopped services,
unfinished schema/background migrations, unknown migration output, and failed or
ambiguous readiness must block backups and installation in normal and check mode.
Post-installation failures retain recovery metadata and a failed exit status;
unhealthy at-target reruns make no changes. Unexpected starting versions, edition
changes, and downgrades stop before APT or backups. Existing tests cover missing
inputs, unavailable packages, failed/invalid backups, read-only discovery, and
successful verification-only reruns. All 46 test methods pass, as do production
lint and both playbook syntax checks. Documented validation commands and coverage.
No production role changes were needed. Tests use synthetic local server responses;
live upgrade and restore evidence still require the clone exercises in T4.2/T4.3.

### [ ] T4.2: Exercise an upgrade and rerun on a clone
**What:** Run one valid version transition on a disposable single-node GitLab clone.
**Why:** Real package hooks, migrations, and service behavior need integration evidence.
**How:** Select a supported source/target pair and prepare maintenance, a snapshot,
and backups. Exercise check mode and confirm it changes no server configuration or
APT metadata. Perform the real upgrade and verify version, health, and a repository
read. Run again and require `changed=0`. Record versions, commands, and outcomes.
This task requires a supplied test VM and SSH access; placeholders are not evidence.
**Notes:** Awaiting a supplied disposable GitLab clone and SSH/sudo access. The
repository inventory still contains `gitlab.example.com` and empty upgrade inputs;
no clone connection or version transition has been exercised. After discovery,
record the reviewed target, readiness URL, maintenance/snapshot details, and a
repository to read before running the preview, upgrade, and verification-only rerun.

### [ ] T4.3: Exercise recovery and finish the run instructions
**What:** Test recovery on the clone and finalize the operator instructions.
**Why:** Backup creation alone does not demonstrate that the previous GitLab can be restored.
**How:** Restore the previous version/edition using its matching package, application
backup, and configuration/secrets, following vendor guidance. Validate service health
and representative repository data; record results and snapshot recovery boundaries.
Document exact discovery, preview, upgrade, verification-only rerun, and recovery
commands, including any external-storage recovery steps. Keep recovery operator-run.
**Notes:** Not started; depends on T4.2 and its recorded starting version, recovery
artifacts, snapshot, and external-storage coverage. Existing run instructions describe
the procedure but are not evidence of a successful restore.
