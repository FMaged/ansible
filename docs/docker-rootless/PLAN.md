# Rootless Docker Ansible role

This is an implementation plan. Track progress in the [task list](TASKS.md).

## Outcome

A fresh Debian or Ubuntu server gets rootless Docker by default. A dedicated service account owns the daemon, socket, and Docker data. The SSH admin provisions the host and can run Docker commands as that account. Containers, Buildx, and Compose work with the service account's permissions. Docker starts at boot and survives admin logout. The system Docker socket stays unavailable throughout installation and after reboot.

## How operators will use it

| Setting | Proposed behavior | Reason |
| --- | --- | --- |
| `docker_mode` | Host or group inventory setting for `playbooks/server.yml`. An omitted setting uses `rootless`. Accept explicit `rootless` or `rootful`. | Rootless is the requested default for new servers. Existing rootful deployments can select the original role explicitly. A misspelled value should fail before server setup starts. |
| `docker_rootless_user` | Proposed default `docker-rootless`. The role creates a local account and private primary group, or validates a compatible existing service account. It must be separate from the SSH admin. | A workload that can access the Docker socket acts with the service account's permissions. Keeping the socket away from the passwordless-sudo admin matters on these servers. |
| `docker_rootless_repository_url` and `docker_rootless_repository_suite` | Role defaults follow the official Docker APT URL and the detected distribution codename, following `docker_engine`. | Consistent package sourcing and support for a compatible mirror with the same signing-key layout. |

A fresh server needs no Docker inventory setting. On a server already running the system daemon, set `docker_mode: rootful` in that host's inventory before the next server playbook run. With the mode omitted, the rootless preflight reports the conflict and leaves Docker running. A standalone play gathers facts and invokes `docker_rootless` through an SSH administrator with sudo. The account name can be overridden before the first install. A later account rename or data transfer is a migration.

## Design decisions

| Decision | Implementation and rationale |
| --- | --- |
| Separate reusable role | Add `roles/docker_rootless/`. Select exactly one Docker role at the existing install step, after SSH has been rechecked. Importing the whole `docker_engine` role would start the system service. Reuse its signed repository and package conventions where applicable. |
| Fresh host or compatible rerun | Inspect system Docker, socket activation, containerd, conflicting packages, and existing runtime data before Docker host changes. Stop with the specific conflict on a rootful or shared-runtime host. Moving workloads and volumes between daemons requires a separate migration. |
| Separate host and account privileges | Use root for account creation, APT, system unit masks, and enabling linger. Use an ordinary local UID with a private home, a locked password and a non-login shell. Debian and Ubuntu normally allocate subordinate IDs for ordinary users during creation. Resolve the actual UID, primary GID and home afterward. Execute all user service, context, and Docker commands directly as that UID. The role grants no sudo, Docker group membership or SSH key. |
| Protect the chosen owner on reruns | Record the validated name and UID in a root-owned `/etc/docker-rootless-owner` before installing the engine. Both server mode selection and the standalone rootless role can then reject a conflicting mode, renamed account, or reused UID. This avoids starting a second daemon over a configuration mistake. |
| Use the host's subordinate ID allocation | Check the owner's allocations in both `/etc/subuid` and `/etc/subgid`. Reuse valid ranges. Report missing, insufficient, or overlapping allocations with the affected file and account. The host administrator owns address allocation so a retry cannot renumber existing container files. [Docker prerequisites](https://docs.docker.com/engine/security/rootless/#prerequisites) |
| Prevent the system daemon from starting | On a clean, dedicated host, mask the system `docker.service`, `docker.socket`, and `containerd.service` before installing Docker packages. Suppress package-triggered starts with APT's `policy_rc_d: 101`. Rootless Docker launches its own containerd. Refuse an existing system containerd workload before applying masks. [Docker package installation](https://docs.docker.com/engine/install/debian/) and [Ansible APT service policy](https://docs.ansible.com/projects/ansible/latest/collections/ansible/builtin/apt_module.html#parameter-policy_rc_d) |
| Use packaged tools and systemd | Install Docker CE, rootless extras, Buildx and Compose from the signed repository. Use the packaged setup tool as the owner, a systemd user unit, and logind lingering. Let logind manage the runtime directory. On Ubuntu with restricted user namespaces, use the distribution's packaged RootlessKit AppArmor profile. [Rootless installation](https://docs.docker.com/engine/security/rootless/#install), [boot and runtime paths](https://docs.docker.com/engine/security/rootless/tips/), and [distribution requirements](https://docs.docker.com/engine/security/rootless/troubleshoot/) |
| Verify the endpoint and the daemon | Address the owner's Unix socket directly and check the daemon's reported security options. Separately verify the owner's ordinary CLI context resolves to the same socket. A successful CLI version check alone can occur with the daemon stopped. |

## Execution order

1. Validate the mode and compare the proposed admin and daemon identities before the first play grants sudo or installs an SSH key. Check names even on a fresh host, numeric UIDs when accounts exist, and the recorded owner on a rerun. At the Docker step, check the OS, systemd and existing runtime and data. A rootless request on a host previously prepared by `docker_engine` ends here. On a clean host create the dedicated account, then validate its actual identity, local home and subordinate IDs before installing Docker.
2. Prepare the signed APT source and distributions' prerequisites. Protect the three system units before any Docker package installation. Install missing packages with `state: present` and verify the system runtime is still inactive.
3. Enable linger, obtain the owner's user manager and D-Bus session, and establish the owner environment. Run `dockerd-rootless-setuptool.sh install` for initial setup. Reconcile the unit, context and selected endpoint separately so a partial install can recover on the next run.
4. Verify service scope, ownership, socket, rootless security options, Buildx, and Compose. Keep routine verification read-only and independent of a container registry. Run a real container and a reboot test on disposable VMs during acceptance.

## Planned files

| Location | Responsibility |
| --- | --- |
| `roles/docker_rootless/defaults/main.yml`, `meta/argument_specs.yml` | Public role inputs and validation |
| `roles/docker_rootless/tasks/{main,preflight,account,packages,session,daemon,verify}.yml` | Ordered host and owner operations, with privilege scope explicit at each boundary |
| `playbooks/server.yml`, `inventory/hosts.yml` | Mode validation, role selection and an explicit rootful inventory example |
| `roles/docker_rootless/README.md`, top-level `README.md` | Standalone use, bootstrap commands, diagnostics and recovery |
| `tests/test_docker_rootless*.py` | Focused local cases using the repository's unittest and temporary Ansible playbook pattern |

## Completion criteria

- A fresh Debian VM and a fresh Ubuntu VM on Docker-supported releases pass a container smoke test, including an Ubuntu image with restricted unprivileged user namespaces. Record the exact images, architecture, package versions and Ansible version tested. [Debian packages](https://docs.docker.com/engine/install/debian/) and [Ubuntu packages](https://docs.docker.com/engine/install/ubuntu/)
- A command executed as the service account uses its rootless context. The daemon process has that account's host UID, its security options include rootless, and its API is reachable at `/run/user/<uid>/docker.sock`. The user service is available after logout and after boot before any command is run as the service account.
- An immediate second apply and a configured-host `--check --diff` report `changed=0`. A deliberately stopped user unit is predicted in check mode and repaired by a real run. A fresh-host preview reports prerequisites it cannot yet verify and makes no host changes.
- Rootful conflicts and insufficient subordinate IDs produce actionable failures. Rerunning after a partial initial setup recovers without deleting Docker data. With `docker_mode: rootful` the existing setup still works, including its original repository overrides and `sudo docker` workflow.

The first version covers one owner per target and the default local Unix socket and local data location. Existing workload migration, multiple daemons per host, registry credentials, application deployment, privileged port tuning, custom storage drivers and host-wide kernel policy changes are outside this plan.
