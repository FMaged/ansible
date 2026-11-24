#!/usr/bin/env bash
# Gather local GitLab Runner information without elevating privileges.
set -euo pipefail

if (( $# == 1 )) && [[ $1 == --help || $1 == -h ]]; then
    printf 'Usage: bash gitlab-runner-report.sh [--help]\nReports information accessible to your account.\n'
    exit 0
fi
if (( $# > 0 )); then
    printf 'Usage: bash gitlab-runner-report.sh [--help]\n' >&2
    exit 2
fi
if ! command -v timeout >/dev/null 2>&1; then
    printf 'GNU timeout is required.\n' >&2
    exit 1
fi

export LC_ALL=C
incomplete=0
section() { printf '\n--- %s ---\n' "$1"; }
check() {
    local code=0
    timeout --kill-after=5s 15s "$@" 2>&1 || code=$?
    if (( code != 0 )); then
        printf '[Information unavailable: %s, exit %s]\n' "$1" "$code"
        incomplete=$((incomplete + 1))
    fi
}

printf 'GitLab Runner host information\n'
check date -Is
section 'Server'
check hostname
check uname -srmo
check grep '^PRETTY_NAME=' /etc/os-release
check uptime
printf 'CPU cores: '
check getconf _NPROCESSORS_ONLN
check free -h
check df -h -x tmpfs -x devtmpfs
check df -i -x tmpfs -x devtmpfs

section 'Runner binary'
if runner_binary=$(command -v gitlab-runner); then
    printf 'Path: %s\n' "$runner_binary"
    check "$runner_binary" --version
else
    printf 'gitlab-runner not found in PATH.\n'
    incomplete=$((incomplete + 1))
fi

section 'APT package information'
if command -v dpkg-query >/dev/null 2>&1; then
    # shellcheck disable=SC2016 # dpkg-query expands these fields.
    check dpkg-query -W '-f=${binary:Package} ${Version} (${Status})\n' 'gitlab-runner*'
else
    printf 'Skipped: dpkg-query is unavailable.\n'
fi

section 'System service'
check systemctl show gitlab-runner.service --no-pager \
    --property=LoadState,ActiveState,SubState,UnitFileState,MainPID,User

section 'Configured runners (standard system and current-user paths)'
check python3 -I -B - /etc/gitlab-runner/config.toml "${HOME:?}/.gitlab-runner/config.toml" <<'PY'
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

try:
    import tomllib
except ImportError:
    print('Configuration summary requires Python 3.11+; raw configuration is not printed.')
    sys.exit(1)


def show(label, value):
    if isinstance(value, (str, int, bool)):
        print(f'  {label}: {json.dumps(value)}')


unavailable = False
for filename in dict.fromkeys(sys.argv[1:]):
    print(f'Config: {filename}')
    try:
        with Path(filename).open('rb') as handle:
            config = tomllib.load(handle)
        runners = config.get('runners', [])
        if not isinstance(runners, list) or any(not isinstance(r, dict) for r in runners):
            raise ValueError
    except FileNotFoundError:
        print('  Not found.')
        continue
    except (OSError, ValueError):
        print('  Unreadable or invalid TOML; contents omitted.')
        unavailable = True
        continue
    for key in ('concurrent', 'check_interval'):
        show(key, config.get(key))
    print(f'  Configured runners: {len(runners)}')
    for index, runner in enumerate(runners, 1):
        print(f'  Runner {index}:')
        for key in ('name', 'executor', 'shell', 'limit', 'request_concurrency'):
            show(key, runner.get(key))
        try:
            url = urlsplit(runner.get('url', ''))
            show('GitLab hostname', url.hostname)
        except (TypeError, ValueError, AttributeError):
            print('  GitLab hostname: unavailable')
            unavailable = True
sys.exit(1 if unavailable else 0)
PY

section 'Collection summary'
printf '%s\n' \
    'Local inspection only: no registration, verification requests, jobs or service changes.' \
    'Tokens, environment variables, raw configuration and service logs are not printed.' \
    'Custom service names, custom config paths, other users and containers are outside scope.' \
    'Configured runners are not proof of current registration or connectivity to GitLab.'
if (( incomplete > 0 )); then
    printf 'Partial report: %s checks unavailable.\n' "$incomplete"
    exit 1
fi
printf 'Information collected for the inspected paths and service.\n'
