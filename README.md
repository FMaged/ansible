# Server setup and GitLab upgrades

Ansible code for Debian and Ubuntu servers. It does two separate jobs:

| Playbook | Inventory | What it does |
| --- | --- | --- |
| `playbooks/server.yml` | `inventory/hosts.yml` | Prepares a new server |
| `playbooks/patch_gitlab.yml` | `inventory/gitlab.yml` | Inspects or upgrades GitLab ([guide](roles/gitlab_patch/README.md)) |

You need Ansible Core 2.19 or newer on your computer:

```bash
ansible-galaxy collection install -r requirements.yml
```

## Server setup

The playbook runs these steps:

1. `admin_account`: creates the admin user, adds your SSH key, gives passwordless sudo.
2. Logs in again as that user to prove the key and sudo work.
3. `ssh_hardening`: turns off password login and root login, then reconnects.
4. `docker_engine`: installs Docker, Buildx and Compose from Docker's repository.

Set these in `inventory/hosts.yml`: `ansible_host`, `admin_user` and
`admin_public_key_file`. Connect once with plain SSH first to accept the host key.

First run (replace `root` with the server's initial account):

```bash
ansible-playbook -i inventory/hosts.yml playbooks/server.yml -e bootstrap_user=root
```

Add `--ask-pass` or `--ask-become-pass` if that account needs a password.

Later runs:

```bash
ansible-playbook -i inventory/hosts.yml playbooks/server.yml
```

`--check --diff` previews changes, but only on an already configured server.
Use `sudo docker` on the server. Installed packages are not upgraded.

## Report scripts

Copy one to a server and run it without `sudo`. Neither changes services or
configuration.

```bash
bash gitlab-report.sh          # GitLab server
bash gitlab-runner-report.sh   # GitLab Runner host
```

Exit code 0 means complete, 1 means some checks were unavailable, 2 means wrong
arguments. The GitLab report contains internal hostnames and database names. The
runner report leaves out tokens.

## Workarounds

| Problem | What the code does |
| --- | --- |
| A bad SSH change can lock you out | Tests a fresh admin login before and after changing SSH. |
| `sshd` uses the first value it reads | Writes the settings at the top of `sshd_config`, above included files. |
| A new server has no admin user yet | Uses `bootstrap_user` for the first play, then switches to the admin. Do not override `ansible_user`. |
| Docker's repository is unknown to APT until a refresh | Runs the refresh handler right after adding the repository, before installing. |

## Checks

```bash
ansible-lint
python3 -m unittest discover -s tests
```

## Not done yet

Rootless Docker is only planned: [plan](docs/docker-rootless/PLAN.md),
[tasks](docs/docker-rootless/TASKS.md). Today Docker runs as root.
