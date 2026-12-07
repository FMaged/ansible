# Rootless Docker implementation tasks

Start with T1.1. Check off each implementation step as you finish it. Mark a task complete when its **Done when** criteria pass. T4.2 (operator instructions) and T5.1 (local tests) can proceed independently after T4.1. Paths are relative to the repository root. [Rootless Docker plan](PLAN.md)

## Stage 1 — Identify hosts the role can configure

### [ ] T1.1 Define the reusable role and its inputs

**Deliverable and reason.** Callers need one role that can be invoked on an existing server independently of account bootstrapping and SSH hardening.

- [ ] Add `roles/docker_rootless/defaults/main.yml`, `meta/argument_specs.yml` and `tasks/main.yml`. Define `docker_rootless_user` (default `docker-rootless`), `docker_rootless_repository_url` and `docker_rootless_repository_suite`. Mirror the URL/codename defaults from `roles/docker_engine/defaults/main.yml`. Keep `docker_mode` at playbook level.
- [ ] Give each input its type and purpose. Reject a blank repository URL or suite, unsupported account names and the literal `root`. Validate the account against target identity in T1.2. Use role-prefixed names for internal variables and fully qualified Ansible modules.
- [ ] Put the input checks in `roles/docker_rootless/tasks/preflight.yml` and import that file from `tasks/main.yml`. T1.2 will extend this entry point with host checks. Add later task files as they are implemented.
- [ ] Invoke the role from a minimal play with gathered facts and its default arguments, then with an explicit service-account name. Exercise an invalid input and check that the error identifies the argument. The play must work independently of `admin_account`, `ssh_hardening`, and `docker_engine`.

**Done when** a minimal play with gathered facts can load the role using defaults or an explicit account. An invalid argument produces a named validation failure with zero changes.

### [ ] T1.2 Detect an incompatible host before making Docker changes

**Depends on T1.1.** A host with a running workload, or a stopped installation with data, needs an explicit migration decision before packages or services change.

- [ ] In `tasks/preflight.yml`, require Debian or Ubuntu, APT and a systemd system manager. Check the actual SSH identity with an unprivileged read-only command. Reject the admin username, its numeric UID aliases, UID 0 and a conflicting existing owner record. Inspect an existing service account before planning to adopt it.
- [ ] Read package facts, system unit states and socket paths. Inspect both `docker.service` and `docker.socket` because the socket can activate a stopped daemon. Check system `containerd.service`, its socket, and standard runtime data under `/var/lib/docker` and `/var/lib/containerd`. Distinguish nonempty stores from empty package-created directories. Avoid connecting to the system Docker socket during discovery.
- [ ] Reject active or enabled system runtimes, conflicting distribution packages such as `docker.io`, `podman-docker`, `containerd` or `runc`, and existing runtime data that would need migration. Include the detected unit, package, socket or path in the error. For a known rootful Docker installation, explain the inventory setting `docker_mode: rootful`. Accept the absent or role-managed masked units of a fresh install or rerun.
- [ ] Run read-only probes in check mode with `changed_when: false`. Interpret expected “unit not found” results separately from permission errors and failed inspection. Stop on an unknown state before masking or installing anything.

**Done when** fixtures for a clean host and a previously configured rootless host pass. Socket-only activation, a stopped rootful installation with data, and an active standalone containerd each fail before account creation, package changes or unit masking.

## Stage 2 — Prepare the account and install packages

### [ ] T2.1 Create or validate the dedicated service account

**Depends on T1.2.** Docker will run as this UID, and existing volume data will continue to belong to it on later runs.

- [ ] In `tasks/account.yml`, inspect any existing account or group before the first write. Require a local, dedicated identity, an appropriately private primary group and an owned, private local home. Check login configuration, privileged memberships and effective sudo grants. Fail on a collision with a human, privileged or directory-managed account, or an unsafe home.
- [ ] On a fresh host, create the private group and service account. Use an ordinary local UID so the distribution can allocate subordinate IDs. Create a `0700` home, lock password login and set the distribution's `nologin` shell. For an existing compatible account reuse its UID and home. Leave SSH keys, sudo grants and supplementary Docker group membership out of provisioning.
- [ ] Resolve the final UID, primary GID and absolute home from the target after creation. Check the backing filesystem for the default data directory, including a separate mount if it exists. Report unsupported NFS storage. Derive `/run/user/<uid>` from the resolved UID. Retain these facts for all later tasks.

**Done when** a fresh VM has a distinct, unprivileged, locked account and a private home. A compatible existing account retains its UID, home and files. Trying the SSH admin, a second name for UID 0, or an unsafe pre-existing home fails with the reason.

### [ ] T2.2 Validate subordinate IDs and record the daemon owner

**Depends on T2.1.** The mapping files determine which host IDs represent users and groups inside containers. Reallocating them can invalidate existing volume ownership.

- [ ] Read `/etc/subuid` and `/etc/subgid`. Match entries by the exact service account name or numeric UID. Interpret each row as start plus count. Check both files independently for at least 65,536 usable IDs for the owner. Handle multiple entries, malformed counts, duplicate ranges and overlaps with allocations to other accounts. UID and GID allocations are separate number spaces.
- [ ] Let normal OS account allocation supply ranges on fresh images. If it did not, fail before installing Docker. Name the affected file, user and shortfall, and document how the administrator can assign verified free ranges with `usermod --add-subuids` or `--add-subgids`. Preserve existing allocations through reruns.
- [ ] Once the identity and mappings pass, write the name and numeric UID to `/etc/docker-rootless-owner` atomically as root, mode `0644`. Check existing contents before creating an account or replacing anything. Treat a missing recorded account, changed UID, different requested owner or unreadable/malformed record as an operator issue. The same valid record is a no-op.

**Done when** valid mappings including numeric-owner rows pass, and missing GIDs, 65,535 available IDs and overlapping ranges each have a distinct failing case. A retry leaves both mapping files and the owner record byte-for-byte identical.

### [ ] T2.3 Configure signed APT packages and rootless prerequisites

**Depends on T2.2.** A minimal server needs both the repository module's Python dependency and the OS tools used by the user daemon.

- [ ] In `tasks/packages.yml`, install `ca-certificates`, `python3-debian`, `uidmap`, `dbus-user-session`, `slirp4netns` and `acl` as appropriate for the supported images. The ACL tools let Ansible hand a module to the service user when the SSH connection itself is unprivileged. Verify systemd/logind support on minimal images.
- [ ] Use the existing role's deb822 repository name, stable component and scoped signing-key convention. Install the Python dependency before invoking `ansible.builtin.deb822_repository`. Refresh metadata after a source change and handle a retry where the source exists but its package indexes have not yet been downloaded.
- [ ] On Ubuntu images with restricted user namespaces, verify the distribution's packaged AppArmor integration for the packaged RootlessKit path. Confirm helper availability after the engine packages land in T2.4. Surface policy failures with the affected path or package. Keep the host's namespace and AppArmor policy in force.

**Done when** APT can resolve the CE packages from the intended signed source on both target distributions. A retry after an interrupted cache refresh works. An immediate rerun reuses the existing source and cached metadata.

### [ ] T2.4 Install Docker without activating any system daemon

**Depends on T2.3.** Docker's Debian and Ubuntu packages normally arrange system service startup. Suppressing a start during APT alone would leave a boot-time activation path.

- [ ] After the conflict checks, persist masks for the system-scope `docker.service`, `docker.socket` and `containerd.service` before installing the engine. Support a clean image where their vendor unit files do not exist yet. Use idempotent system masks, reload the system manager when needed and retain the user-scope `docker.service` name for Stage 3.
- [ ] Install `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-ce-rootless-extras`, `docker-buildx-plugin` and `docker-compose-plugin` with `ansible.builtin.apt`, `state: present`, `policy_rc_d: 101` and removal protection. Let the module restore any existing host service-start policy. Use the packaged helper and its dependencies, including the networking tools needed on the selected image.
- [ ] Re-read system unit states immediately after APT. Require all three to be masked and inactive, and the system Docker socket to be absent. Check for `newuidmap`, `newgidmap`, `rootlesskit`, and `dockerd-rootless-setuptool.sh`. An unexpected system start fails the run before user setup. During live acceptance inspect the system journal covering the package transaction to catch a transient start.

**Done when** a clean installation provides the binaries and plugins, never opens the system socket, and retains the masks after package installation. A second run performs no reinstall, package upgrade, or daemon restart.

## Stage 3 — Run and verify the per-user daemon

### [ ] T3.1 Make the service account's systemd manager available without SSH login

**Depends on T2.4.** A non-login account has no interactive session to supply a runtime directory or a D-Bus address.

- [ ] In `tasks/session.yml`, query linger state and enable it via `loginctl enable-linger` only when absent. Handle an owner with no session yet. If necessary, start the system's `user@<uid>.service`. Use a bounded wait for the logind-created runtime directory and user bus at `/run/user/<uid>/bus`. Verify the directory belongs to the account with mode `0700`.
- [ ] For user tasks, explicitly set `become: true` and `become_user` to the service account. Set `HOME`, `XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/<uid>/bus`. Use a direct command through sudo, which works with a non-login shell. Keep Ansible temporary files restricted when switching between unprivileged users.
- [ ] Probe the effective UID and user manager as the service account. A missing bus or incorrect UID should stop the role with the UID, expected path and failing unit. Let logind own the runtime directory across reboots.

**Done when** the role can query the service account's user manager over an admin SSH connection on a host where the service account has never logged in. A rerun leaves the manager running with the same linger state.

### [ ] T3.2 Install the user unit and reconcile the Docker context

**Depends on T3.1.** A failed first run can leave a unit file without an enabled service or a working client context.

- [ ] In `tasks/daemon.yml`, inspect the user unit, `rootless` context and endpoint as the service account. Distinguish an absent item from a command failure. Reject an existing custom unit with an incompatible executable or an existing `rootless` context pointing at another endpoint before running the installer.
- [ ] Run the packaged `dockerd-rootless-setuptool.sh install` as the service user when initial setup is needed. Use its normal prerequisite checks. Report the actual error if RootlessKit or AppArmor rejects setup. Verify the expected user unit exists under the owner's home. Keep installer execution out of check mode.
- [ ] Reconcile the service's enabled and active states through `ansible.builtin.systemd_service` with `scope: user`. Create a missing `rootless` CLI context for `unix:///run/user/<uid>/docker.sock` and select it for the dedicated account if necessary. Preserve unrelated named contexts and credentials. Do not replace the admin's CLI config or export a machine-wide `DOCKER_HOST`.
- [ ] Handle the unit-created/context-missing and enabled-but-stopped cases separately. Repair only the missing state. Keep the daemon data directory intact on failure and retry.

**Done when** a clean install works and both partial-state cases recover on a retry. A healthy rerun never invokes the setup tool or restarts the engine. A conflicting context names the endpoint that prevented adoption.

### [ ] T3.3 Prove the responding engine is rootless

**Depends on T3.2.** A CLI binary, plugin version or successful connection to the wrong daemon can all give a misleading success.

- [ ] In `tasks/verify.yml`, check the target is a Unix socket owned by the service UID with no world access. Verify the unit is active and enabled in the user manager. Verify the host UID of the actual `dockerd` process from that unit's cgroup, accounting for a RootlessKit wrapper as the unit's main PID.
- [ ] As the service account, use `docker --host unix:///run/user/<uid>/docker.sock info` with structured output and require the rootless entry in `SecurityOptions`. Inspect the selected context's endpoint and run an ordinary `docker info` with no inherited Docker endpoint/context override. Verify `docker compose version` and `docker buildx version` under the same identity.
- [ ] Allow a bounded socket/API readiness retry after startup. Report the user unit, socket and failed check on timeout. Mark these probes read-only. In check mode, run checks supported by current state and explicitly defer a health check that depends on a predicted start. Avoid image pulls or test workloads during normal role execution.

**Done when** the expected owner, endpoint, rootless security option and both plugins are independently verified. A responding daemon without the rootless option, a wrong socket owner, and a wrong selected context each fail.

## Stage 4 — Connect server setup and document operation

### [ ] T4.1 Make rootless the server default and retain an explicit rootful path

**Depends on T3.3.** The current final task in `playbooks/server.yml` always imports `docker_engine`. Both modes need exactly one owner for Docker setup.

- [ ] Validate `docker_mode | default('rootless')` in the first play before creating an admin account or modifying SSH. Accept exactly `rootless` and `rootful`.
- [ ] Before invoking `admin_account`, compare `admin_user` against any recorded daemon owner and, when provisioning rootless, the requested owner. Compare names for accounts yet to be created and resolved UIDs for existing accounts. A collision must fail before the play can grant the daemon owner sudo or an admin SSH key. Use the same owner default as the standalone role.
- [ ] Place Docker installation in the second play immediately after the hardened SSH connection has been verified. Retain the existing access checks for both modes.
- [ ] An omitted or explicit `rootless` mode invokes `docker_rootless` with its dedicated account. An explicit `rootful` invokes the existing `docker_engine` role and honors its repository overrides. Inspect the rootless owner record before dispatching the rootful role and fail if it exists. Keep a role-mode switch from starting a second engine.
- [ ] Update the example in `inventory/hosts.yml` to show the default and a commented, per-host `docker_mode: rootful` override for an existing rootful host. Keep account naming and repository overrides in the right role's namespace.

**Done when** omitted and explicit rootless select only the new installation role, explicit rootful on a suitable host selects the original one, and an invalid mode or admin/owner collision fails before bootstrap writes a key or grants sudo. An old rootful host with no setting reports how to keep its installation. Adding the explicit override restores its usual rerun.

### [ ] T4.2 Write the operator and troubleshooting instructions

**Depends on T4.1.** Operators need to distinguish the SSH login, the daemon's identity, and the endpoint used by automation.

- [ ] Update the top-level `README.md` bootstrap and rerun examples and reusable-role table. Put detailed instructions in `roles/docker_rootless/README.md`. Show default server setup, a standalone role invocation, an account-name override for first install, and the explicit rootful setting for existing machines.
- [ ] Give copyable commands from the admin SSH session. For the default account, show `id -u docker-rootless`, `loginctl show-user docker-rootless -p Linger`, and `sudo -H -u docker-rootless docker --context rootless ps`. Include user unit status and journal commands with the resolved UID and user bus environment. Identify the normal config, socket and data locations. Explain who can access bind-mounted files and the host ownership of files created by mapped container users.
- [ ] Give diagnostic and recovery steps for missing sub-IDs, a missing user bus, a package conflict, a mismatched context, or an AppArmor denial. Explain the default restrictions on low ports, cgroup-dependent resource limits and NFS data storage. For a partial install, correct the reported prerequisite and rerun. For retiring the daemon, document how to stop and disable only its user service while retaining volumes, and when disabling linger is appropriate. Treat data removal, changing the owner, and rootful migration as separate operator decisions.

**Done when** a reader can identify the SSH admin, service account, socket, and correct command for each example. The runbook includes a complete first run, rerun, and stopped-service diagnostic. T5.2 and T5.3 exercise those instructions on the VMs.

## Stage 5 — Demonstrate the behavior

### [ ] T5.1 Automate guard, routing and check-mode cases locally

**Depends on T4.1.** The failure paths must be repeatable without a Docker daemon, root access on the controller or network access to a VM.

- [ ] Reuse the temporary-playbook and Python `unittest` approach under `tests/`. Exercise the actual role routing and tasks with synthetic facts and captured command results. Stub host mutations and fail a test if a forbidden package, service, account or installer operation is reached.
- [ ] Cover all three valid routing cases, invalid mode, conflicting runtime, owner collision/changed UID, missing and overlapping sub-IDs, interrupted setup, missing user bus, wrong daemon and failed verification. For each refusal assert a nonzero result, an actionable message and that the next mutation did not execute.
- [ ] Cover check mode on a configured host, a host with a stopped daemon, and a fresh host missing the account or repository module dependency. On a fresh preview, report the planned account and package changes, then defer UID-dependent probes, repository modules with missing dependencies, and checks requiring the future user bus. Prevent installer execution, linger changes, repository writes, service starts and context creation in a preview. Document the existing server bootstrap limitation when a future SSH admin login is unavailable.
- [ ] Run the full suite with `python3 -m unittest discover -s tests` and the repository's production lint profile with `ansible-lint`.
- [ ] Run `ansible-playbook -i inventory/hosts.yml playbooks/server.yml --syntax-check` and `ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml --syntax-check`. Resolve failures before VM acceptance.

**Done when** all four commands pass and new tests distinguish a successful read-only check from a skipped assertion. A fully synthetic run cannot be recorded as a VM pass.

### [ ] T5.2 Apply twice and run a container on Debian and Ubuntu

**Depends on T4.2 and T5.1.** Real APT maintainer scripts, user namespaces, systemd and AppArmor need a full VM on each distribution. Use Debian 13 and Ubuntu 24.04 LTS for the initial pair.

- [ ] Prepare disposable systemd VMs with reachable SSH, sudo or initial root access, and access to the signed package source. Record the image, release, architecture, kernel and controller version for each run. On Ubuntu verify restricted unprivileged user namespaces are enabled so the run exercises the packaged AppArmor profile.
- [ ] Put the VMs in a temporary inventory and omit `docker_mode` on both. Run `ansible-playbook -i <vm-inventory> playbooks/server.yml -e bootstrap_user=<initial-login>` with the appropriate initial login for each host. Record installed Docker versions, the recap and the system-unit journal over the installation window.
- [ ] Check the service account's UID, sub-ID ranges, linger, user unit, masks and Unix socket. From the SSH admin session, run the documented Docker commands as the service account. Confirm a default-context command and an explicit-socket command reach the same rootless daemon.
- [ ] Use a recorded, architecture-compatible smoke image on the disposable machines. Run it with `--rm` as the service account. Check the expected output and exit code. Create a named test volume and write a unique sentinel to it for T5.3. If the VM is offline, preload the image into the service account's engine.
- [ ] Immediately rerun `ansible-playbook -i <vm-inventory> playbooks/server.yml` using the provisioned admin login. Require `changed=0` and zero failures on each host. Compare the user service start timestamp across runs to confirm it kept running.
- [ ] Run `ansible-playbook -i <vm-inventory> playbooks/server.yml --check --diff` against the configured hosts. Require `changed=0` and zero failures. Save the apply and preview recaps separately for each distribution.

**Done when** both VMs pass the real container, rootless identity, plugin and idempotence checks. Record outstanding VM cases individually if an image or host is unavailable.

### [ ] T5.3 Test boot persistence, repair and existing rootful installations

**Depends on T5.2.** A successful first run does not exercise logout, cold boot, an interrupted install, or an existing server from this repository.

- [ ] Close the admin SSH session, reconnect and verify the user daemon remained available. Reboot the disposable VM. Log in only as the admin and inspect the active user manager, daemon process owner and Docker socket **before** running any command as the service account. Then verify the rootless API and read the T5.2 sentinel through the container. Check that the three system units remain inactive and masked, including `docker.socket`.
- [ ] On a disposable host stop the user unit. Run `--check --diff` and confirm the preview predicts a start while the unit stays stopped. Apply once to repair, then apply again for zero changes. Repeat with the service account's test context missing, and verify the named volume survives both repairs.
- [ ] On a separate disposable VM use the original rootful setup with `docker_mode: rootful`. Create a sample workload or named volume. Omit the mode and rerun. Expect a rootful-conflict diagnostic, with the system service, socket, workload/data and package set intact. Restore explicit rootful and verify `sudo docker info` and workload access. Also try explicit rootful on the managed rootless VM and verify the owner-record guard prevents a switch.
- [ ] Record the command, release, result and relevant evidence for each scenario in the role documentation or implementation notes. Include the exact observed limitations and the VM checks still open. Clean up only the disposable test resources after collecting the evidence.

**Done when** the daemon starts without a service-account login, the same volume data remains readable after reboot and repair, both accidental mode switches are refused, and explicit rootful operation still passes.
