# Basic server setup

One Ansible playbook prepares an existing Debian or Ubuntu server:

1. Create an admin user and add your SSH public key.
2. Grant that user passwordless sudo.
3. Verify a new SSH connection and sudo access as that user.
4. Disable SSH password authentication and root login, then reconnect to verify access.
5. Install Docker Engine, Buildx, and Compose, enable Docker at boot, and verify it responds.

VM creation, applications, databases, and firewall configuration are outside this setup.

## Reusable roles

`playbooks/server.yml` coordinates three independent roles. It keeps the initial
login, switch to the admin account, and connection checks in the playbook.

| Role | Purpose | Inputs |
| --- | --- | --- |
| `admin_account` | Create an administrator, add SSH keys, and grant passwordless sudo | Required: `admin_account_name`, `admin_account_public_key` (key content). Optional: `admin_account_shell` (defaults to `/bin/bash`). |
| `ssh_hardening` | Require SSH keys and disable root login | `ssh_hardening_config_path` (defaults to `/etc/ssh/sshd_config`), `ssh_hardening_service_name` (defaults to `ssh`). |
| `docker_engine` | Install and verify Docker Engine, Buildx, and Compose | `docker_engine_repository_url` and `docker_engine_repository_suite` (default to the official repository for the detected distribution and release). |

Each role has `defaults/main.yml`, `meta/argument_specs.yml`, and `tasks/main.yml`.
SSH and Docker also own their handlers. All role inputs use the role name as a prefix.
The existing inventory settings stay the same; the server playbook maps them to role inputs.

To use a role in another playbook, enable `become: true` and gather facts first.
For example, this installs Docker without creating an account or changing SSH:

```yaml
---
- name: Install Docker on existing servers
  hosts: servers
  become: true
  gather_facts: true
  roles:
    - role: docker_engine
```

Run from this repository so `ansible.cfg` finds `roles/`. For another repository,
copy the desired role directory, configure its roles path, and install any required
collections (`admin_account` needs `ansible.posix` from `requirements.yml`).

All roles target Debian or Ubuntu; SSH and Docker require systemd. Before using
`ssh_hardening` separately, install OpenSSH and verify a fresh key-only SSH login
and sudo access as a non-root administrator. Flush its handler and reconnect afterward,
as the server playbook does. The role changes SSH configuration; the caller is responsible
for verifying access. Docker refreshes apt metadata through its handler before installing
packages; its handler flush also runs any other pending handlers in the play.

## Before running

Use a fresh server with systemd, Python 3, working SSH access, and outbound HTTPS access.
Wait for the provider's initial setup or cloud-init to finish. The initial account must
be root or have sudo access; if it is root, sudo does not need to be installed yet.
Use a release supported by Docker's [Debian](https://docs.docker.com/engine/install/debian/)
or [Ubuntu](https://docs.docker.com/engine/install/ubuntu/) packages. Existing installations
of Docker from distribution packages are outside this playbook's scope.

On your computer, install Ansible Core 2.19 or newer and the required collection:

```bash
ansible-galaxy collection install -r requirements.yml
```

Edit `inventory/hosts.yml`:

- `ansible_host`: your server's IP address or hostname.
- `admin_user`: your desired admin username; defaults to `deploy`.
- `admin_public_key_file`: path to your public key on your computer.

The matching private key must be available through your SSH agent or `--private-key`.
Never copy the private key to the server or put it in this repository. Keep host-key
checking enabled; connect with SSH first and verify the host fingerprint with your provider.

## First run

From this directory, replace `root` with the server's initial login account:

```bash
ansible-playbook -i inventory/hosts.yml playbooks/server.yml -e bootstrap_user=root
```

If the initial account needs a sudo password, add `--ask-become-pass`. If its SSH login
needs a password, add `--ask-pass`. The admin verification still requires SSH key access.
Use `bootstrap_user` for the initial account; do not override `ansible_user`, because
the playbook switches to the admin account before changing SSH settings.

The new admin has full passwordless sudo access. Run Docker using `sudo docker`;
the playbook does not need to add anyone to the Docker group.

## Later runs and checks

Later runs connect directly as the admin user:

```bash
ansible-playbook -i inventory/hosts.yml playbooks/server.yml
```

Check syntax without connecting to the server:

```bash
ansible-playbook -i inventory/hosts.yml playbooks/server.yml --syntax-check
ansible-lint
```

Preview changes on an already configured server:

```bash
ansible-playbook -i inventory/hosts.yml playbooks/server.yml --check --diff
```

Check mode cannot complete a first setup: the admin account and required packages
do not exist yet. After a successful real run, run it again to check that no
configuration changes are needed. Package metadata may refresh when its cache expires.
Installed packages are kept at their existing versions; this is not an upgrade playbook.

## Inspect a GitLab Runner host

Run the standalone report without `sudo`:

```bash
set -o pipefail
bash gitlab-runner-report.sh | tee gitlab-runner-report.txt
```

It gathers host resources and storage, the runner binary version, APT package
information when available, the standard system service state, and a selected
summary of `/etc/gitlab-runner/config.toml` and your `~/.gitlab-runner/config.toml`.
Readable configurations show runner names, GitLab hostnames, executors and
concurrency settings. Tokens, environment variables, raw configuration and service
logs are omitted. It does not register or verify runners, contact GitLab, start jobs,
change services, or inspect containers. Custom service names and configuration paths
and other users' runners are outside scope.

GNU `timeout` is required; the configuration summary also needs Python 3.11+.
Inaccessible or failed checks do not stop the report. Exit codes are 0 for completed
collection, 1 for a partial report, and 2 for invalid arguments. A local configuration
entry does not confirm registration or connectivity. The optional `tee` command
creates or overwrites the report file.

## Inspect GitLab before patching

For a standalone report without Ansible, copy `gitlab-report.sh` to the Linux server
and run:

```bash
set -o pipefail
bash gitlab-report.sh | tee gitlab-report.txt
```

No `sudo` is required to run the script. It uses your account's existing permissions
and continues when a check is inaccessible. GitLab environment, service, database
and migration information may require permissions your account does not have; those
checks are marked unavailable and the report exits with status 1. The script does
not elevate privileges or change permissions.

The script gathers information about an APT-installed GitLab server: OS, CPU count,
load, memory, storage space and inodes, block devices, package and component versions,
GitLab services, PostgreSQL version, database sizes and connections, database and
background migration status, and listening TCP ports. PostgreSQL metrics cover the
local bundled cluster; migration tasks use GitLab's configured databases. Background
migration status tasks require GitLab 18.5 or later. Containers and source installs
are outside scope.

It performs no upgrades, restarts, configuration changes or migration execution.
SQL metrics use a read-only transaction; `PGOPTIONS` also requests read-only database
sessions for diagnostics. GitLab tasks may still write logs or caches. Configuration
files are not printed, but the report includes internal hostnames, URLs and database
names. The optional `tee` command creates or overwrites the output file.

GNU `timeout` is required. Checks continue after failures and report unavailable
information. Exit 0 means collection completed, 1 means a partial report, and 2 means
invalid arguments. GitLab Rake tasks can take up to 180 seconds each. Collection
success does not mean all migrations are applied or that the application is healthy.

The separate `playbooks/patch_gitlab.yml` playbook runs the `gitlab_patch` role
against APT-installed GitLab servers. Its default discovery action reports what is
installed and what needs review; it does not apply patches.

Edit `inventory/gitlab.yml` with your existing GitLab server's address and SSH user.
That user must already have sudo access. Optionally set `gitlab_patch_readiness_url`
to `https://your-gitlab-host/-/readiness?all=1` to inspect HTTP readiness.

```bash
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml --syntax-check
ansible-playbook -i inventory/gitlab.yml playbooks/patch_gitlab.yml --check
```

Add `--ask-become-pass` if sudo requires a password. The normal run without `--check`
also performs discovery only. Each host prints a `gitlab_patch_report` with installed
versions, cached APT candidates, service status, migration status, disk space, and
any diagnostic errors. No server needs to run the initial setup playbook first.

Read the [role documentation](roles/gitlab_patch/README.md) for requirements and
limitations. The report does not certify CVE remediation or authorize an upgrade.

An explicit `gitlab_patch_action=upgrade` now performs one reviewed package upgrade:
prechecks, fresh application/configuration backups, exact-version installation, and
strict verification. At-target reruns verify only; `--check` previews prerequisites
without backups or package changes. Failures report recovery details and retain a
nonzero exit status. Follow the [role maintenance and run instructions](roles/gitlab_patch/README.md)
and validate upgrade/recovery on a disposable clone before production use.

## GitLab validation status

The upgrade implementation and T4.1 automated validation are complete. The latest
local validation passed all 46 test methods, production `ansible-lint`, and both
playbook syntax checks. Tests use synthetic responses and temporary backup artifacts.

T4.2 (live upgrade and rerun) is awaiting a disposable GitLab clone and SSH/sudo
access. `inventory/gitlab.yml` still contains an example hostname and empty upgrade
inputs. To begin discovery, supply the clone hostname/IP or SSH alias, SSH user,
existing key path or agent, and sudo method. Before the upgrade, record the reviewed
source/target versions, readiness URL, maintenance and snapshot details, backup
capacity, and a representative repository to read. Keep credentials outside the repo.

T4.3 (recovery) remains pending after the clone upgrade exercise. Neither a live
upgrade nor a restore has been demonstrated yet. See [TASKS.md](TASKS.md) for progress,
[PLAN.md](PLAN.md) for scope, and the [role documentation](roles/gitlab_patch/README.md)
for maintenance, execution, and recovery instructions.
