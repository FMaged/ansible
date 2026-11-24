import json
import re


def probe_data(result):
    if result.get('rc') != 0:
        return {}
    lines = [line.removeprefix('GITLAB_PATCH_JSON=') for line in result.get('stdout', '').splitlines()
             if line.startswith('GITLAB_PATCH_JSON=')]
    try:
        value = json.loads(lines[0]) if len(lines) == 1 else {}
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def migration_errors(result):
    data = probe_data(result)
    databases = data.get('databases')
    if not isinstance(databases, list) or not databases:
        return ['Database migration results are unavailable or unknown.']
    errors = []
    names = []
    for database in databases:
        if not isinstance(database, dict):
            errors.append('Unknown database result.')
            continue
        names.append(database.get('name'))
        if database.get('schema_complete') is not True:
            errors.append('Schema migrations are incomplete or unknown.')
        remaining = database.get('background_remaining')
        if type(remaining) is not int or remaining != 0:
            errors.append('Background migrations are incomplete or unknown.')
    if 'main' not in names or any(not isinstance(name, str) or not name for name in names):
        errors.append('Expected database inventory is unavailable.')
    return errors


def service_errors(result, required):
    if result.get('rc') != 0:
        return ['GitLab service status failed.']
    lines = result.get('stdout', '').splitlines()
    running = set()
    for line in lines:
        match = re.match(r'^run: ([a-zA-Z0-9_-]+): \(pid [0-9]+\) ', line)
        if not match:
            return ['A service is stopped or its status is unknown.']
        running.add(match[1])
    if not required or not set(required).issubset(running):
        return ['Required GitLab services are missing.']
    return []


def readiness_ok(result):
    body = result.get('json')
    if result.get('status') != 200 or not isinstance(body, dict) or body.get('status', 'ok') != 'ok':
        return False
    if not any(key.endswith('_check') and key != 'master_check' for key in body):
        return False
    checks = [value for key, value in body.items() if key != 'status']
    return bool(checks) and all(
        isinstance(items, list) and items and all(
            isinstance(item, dict) and item.get('status') == 'ok' for item in items
        ) for items in checks
    )


def space_errors(results):
    filesystems = {}
    for result in results:
        lines = result.get('stdout', '').splitlines()
        if result.get('rc') != 0 or len(lines) != 2:
            return ['Disk space could not be measured.']
        fields = lines[1].split()
        try:
            filesystem, available = fields[0], int(fields[3])
            required = int(result['item']['value'])
        except (IndexError, KeyError, TypeError, ValueError):
            return ['Disk space result is unknown.']
        if required <= 0:
            return ['Disk space budgets must be positive.']
        previous = filesystems.get(filesystem, (available, 0))
        filesystems[filesystem] = (min(available, previous[0]), previous[1] + required)
    if not filesystems:
        return ['No disk space budgets were checked.']
    return ['Insufficient disk space for the combined budgets on a filesystem.'] if any(
        available < required for available, required in filesystems.values()
    ) else []


class FilterModule:
    def filters(self):
        return {
            'gitlab_patch_probe_data': probe_data,
            'gitlab_patch_migration_errors': migration_errors,
            'gitlab_patch_service_errors': service_errors,
            'gitlab_patch_readiness_ok': readiness_ok,
            'gitlab_patch_space_errors': space_errors,
        }
