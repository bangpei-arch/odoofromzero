#!/usr/bin/env bash
set -euo pipefail

case "$(hostname -s)" in
    odoo19c)
        service_user=odoo19
        odoo_dir=/opt/odoo19/odoo
        python_bin=/opt/odoo19/venv/bin/python3
        config_file=/etc/odoo19.conf
        ;;
    erp-19632)
        service_user=odoo
        odoo_dir=/opt/odoo/odoo
        python_bin=/opt/odoo/venv/bin/python3
        config_file=/etc/odoo.conf
        ;;
    *)
        printf '%s\n' 'STOP: run only on odoo19c or erp-19632.' >&2
        exit 2
        ;;
esac

audit_code=$(cat <<'PY'
import csv
import hashlib
import os
from pathlib import Path
import re
import sys

odoo_dir, config_file = sys.argv[1:3]
sys.path.insert(0, odoo_dir)

from odoo import release
from odoo.modules.module import Manifest, initialize_sys_path
from odoo.tools import config

installed = list(csv.DictReader(sys.stdin))
if (
    not installed or any(
        not re.fullmatch(r'[a-zA-Z0-9_]+', row['name']) or row['state'] != 'installed'
        for row in installed
    )
):
    raise SystemExit('STOP: no installed-module baseline or a module is queued for changes.')

config.parse_config(['-c', config_file], setup_logging=False)
initialize_sys_path()

def abort_walk(error):
    raise error


def source_hash(path, ignored_root_dirs=()):
    digest = hashlib.sha256()
    legacy_name_hits = []
    root = Path(path).resolve()
    for directory, subdirs, filenames in os.walk(root, onerror=abort_walk):
        folder = Path(directory)
        subdirs[:] = sorted(
            name for name in subdirs
            if name not in ('.git', '__pycache__')
            and not (folder == root and name in ignored_root_dirs)
        )
        if any((folder / name).is_symlink() for name in subdirs):
            raise OSError('Nested symbolic-link directory requires review')
        for name in sorted(filenames):
            if name in ('.DS_Store',) or name.endswith(('.pyc', '.pyo')):
                continue
            file = folder / name
            if file.is_symlink() or not file.is_file():
                raise OSError('Non-regular addon source file requires review')
            relative = file.relative_to(root).as_posix()
            data = file.read_bytes()
            digest.update(relative.encode() + b'\0' + hashlib.sha256(data).digest())
            if name.endswith('.py') and b'erp-yussyakmal-mrp-test-RO_SO' in data:
                legacy_name_hits.append(relative)
    return digest.hexdigest(), legacy_name_hits

writer = csv.writer(sys.stdout, lineterminator='\n')
writer.writerow(('name', 'database_version', 'source_version', 'status', 'sha256', 'source_path', 'legacy_db_name_files'))
core_path = Path(release.__file__).parent
core_hash, _ = source_hash(core_path, ignored_root_dirs=('addons',))
writer.writerow(('__odoo_core__', '', release.version, 'FOUND', core_hash, core_path, ''))
for row in installed:
    name = row['name']
    expected = row['latest_version']
    module = Manifest.for_addon(name, display_warning=False)
    if module is None:
        writer.writerow((name, expected, '', 'MISSING', '', '', ''))
        continue
    version = module.version
    status = 'MATCH' if expected == version else 'VERSION_MISMATCH'
    try:
        digest, hits = source_hash(module.path)
    except OSError:
        writer.writerow((name, expected, version, 'SOURCE_REVIEW', '', module.path, ''))
        continue
    writer.writerow((name, expected, version, status, digest, module.path, '|'.join(hits) if name.startswith('ya_') else ''))
PY
)

sudo -u postgres env PGOPTIONS='-c default_transaction_read_only=on' \
    psql -X --csv -v ON_ERROR_STOP=1 -d uat-02 -c "
SELECT name, state, latest_version
FROM ir_module_module
WHERE state IN ('installed', 'to install', 'to upgrade', 'to remove')
ORDER BY name;" |
    sudo -u "$service_user" "$python_bin" -B -c "$audit_code" "$odoo_dir" "$config_file"
