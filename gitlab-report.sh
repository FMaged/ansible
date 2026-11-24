#!/usr/bin/env bash
# Gather information from an APT-installed GitLab server.
set -euo pipefail

if (( $# == 1 )) && [[ $1 == --help || $1 == -h ]]; then
    printf 'Usage: bash gitlab-report.sh [--help]\nPrints server, GitLab, database and migration information accessible to your account.\n'
    exit 0
fi
if (( $# > 0 )); then
    printf 'Usage: bash gitlab-report.sh [--help]\n' >&2
    exit 2
fi
if ! command -v timeout >/dev/null 2>&1; then
    printf 'GNU timeout is required.\n' >&2
    exit 1
fi

export LC_ALL=C
export PGCONNECT_TIMEOUT=5
export PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=15000 -c lock_timeout=3000'
incomplete=0
section() { printf '\n--- %s ---\n' "$1"; }
check() {
    local seconds=$1 code=0
    shift
    timeout --kill-after=5s "${seconds}s" "$@" 2>&1 || code=$?
    if (( code != 0 )); then
        printf '[Information unavailable: %s, exit %s]\n' "$1" "$code"
        incomplete=$((incomplete + 1))
    fi
}

printf 'GitLab server information (APT installation)\n'
check 15 date -Is
if (( EUID != 0 )); then
    printf 'Running without root: some information may be inaccessible.\n'
fi

section 'Server'
check 15 hostname
check 15 uname -srmo
check 15 grep '^PRETTY_NAME=' /etc/os-release
check 15 uptime
printf 'CPU cores: '
check 15 getconf _NPROCESSORS_ONLN
check 15 free -h

section 'Storage'
check 15 df -h -x tmpfs -x devtmpfs
check 15 df -i -x tmpfs -x devtmpfs
check 15 lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT

section 'GitLab package'
# shellcheck disable=SC2016 # dpkg-query expands these fields.
check 15 dpkg-query -W '-f=${binary:Package} ${Version} (${Status})\n' 'gitlab-?e'

section 'GitLab environment and component versions'
check 180 /opt/gitlab/bin/gitlab-rake gitlab:env:info

section 'GitLab services'
check 15 /opt/gitlab/bin/gitlab-ctl status

section 'PostgreSQL (local bundled cluster)'
printf 'External PostgreSQL servers are not included in this section.\n'
check 30 /opt/gitlab/bin/gitlab-psql -X -w -v ON_ERROR_STOP=1 -P pager=off -c "
BEGIN READ ONLY;
SET LOCAL statement_timeout = 15000;
SET LOCAL lock_timeout = 3000;
SELECT version() AS postgresql_version,
       pg_postmaster_start_time() AS started_at,
       pg_is_in_recovery() AS is_replica;
SELECT d.datname AS database,
       pg_size_pretty(pg_database_size(d.oid)) AS size,
       s.numbackends AS connections
FROM pg_database AS d
LEFT JOIN pg_stat_database AS s ON s.datid = d.oid
WHERE NOT d.datistemplate
ORDER BY d.datname;
ROLLBACK;"

section 'Database migrations'
printf 'up = applied; down = pending. This command only displays status.\n'
check 180 /opt/gitlab/bin/gitlab-rake db:migrate:status

section 'Background migrations'
version_file=/opt/gitlab/embedded/service/gitlab-rails/VERSION
if [[ -r $version_file ]] && version=$(< "$version_file") &&
    [[ $version =~ ^([0-9]+)\.([0-9]+)\. ]]; then
    major=${BASH_REMATCH[1]}
    minor=${BASH_REMATCH[2]}
    if (( 10#$major > 18 || (10#$major == 18 && 10#$minor >= 9) )); then
        check 180 /opt/gitlab/bin/gitlab-rake gitlab:background_migrations:list
    elif (( 10#$major == 18 && 10#$minor >= 5 )); then
        check 180 /opt/gitlab/bin/gitlab-rake gitlab:background_migrations:status
    else
        printf 'Status task unavailable before GitLab 18.5; inspect background migrations in the Admin area.\n'
        incomplete=$((incomplete + 1))
    fi
else
    printf 'Cannot read the GitLab version to select the background migration status task.\n'
    incomplete=$((incomplete + 1))
fi

section 'Listening TCP ports'
check 15 ss -lnt

section 'Collection summary'
printf '%s\n' \
    'Information only: no upgrades, restarts, configuration changes or migration execution.' \
    'GitLab diagnostics may write logs or caches. SQL metrics run in a read-only transaction.' \
    'Containers and source installations are not inspected.'
if (( incomplete > 0 )); then
    printf 'Partial report: %s checks unavailable.\n' "$incomplete"
    exit 1
fi
printf 'Information collected. This does not certify application health or migration completion.\n'
