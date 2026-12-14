#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 1 || $(hostname -s) != odoo19c ]]; then
    printf '%s\n' 'Usage on odoo19c: bash script/pack_uat02_dev_runtime_ya.sh <DEV audit CSV>' >&2
    exit 2
fi

bundle=$(mktemp --suffix=.tar.gz "$HOME/uat02-dev-runtime.XXXXXXXX")
trap 'rm -f -- "$bundle"' EXIT
pack_code=$(cat <<'PY'
import csv
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile

dev_root = Path('/opt/odoo19')
checkout = dev_root / 'odoo'
data = sys.stdin.read()
rows = list(csv.DictReader(data.splitlines()))
core_row = [row for row in rows if row['name'] == '__odoo_core__']
modules = [row for row in rows if row['name'] != '__odoo_core__']
if (
    len(core_row) != 1 or core_row[0]['status'] != 'FOUND'
    or len(modules) != 117 or len({row['name'] for row in modules}) != 117
    or sum(row['name'].startswith('ya_') for row in modules) != 21
    or any(row['status'] != 'MATCH' or not re.fullmatch(r'[A-Za-z0-9_]+', row['name']) for row in modules)
):
    raise SystemExit('STOP: expected the complete 117-module DEV audit CSV.')

def ignored(name):
    return name in ('.git', '__pycache__', '.DS_Store') or name.endswith(('.pyc', '.pyo'))

def abort_walk(error):
    raise error

def source_files(root, ignore_core_addons=False):
    for directory, subdirs, filenames in os.walk(root, onerror=abort_walk):
        folder = Path(directory)
        subdirs[:] = sorted(
            name for name in subdirs
            if name not in ('.git', '__pycache__')
            and not (ignore_core_addons and folder == root and name == 'addons')
        )
        if any((folder / name).is_symlink() for name in subdirs):
            raise SystemExit('STOP: unexpected symbolic-link directory in runtime code.')
        for name in sorted(filenames):
            if name == '.DS_Store' or name.endswith(('.pyc', '.pyo')):
                continue
            file = folder / name
            if file.is_symlink() or not file.is_file():
                raise SystemExit('STOP: unexpected non-regular runtime file.')
            yield file, file.relative_to(root).as_posix()

def verified_sources(row, core=False):
    root = Path(row['source_path']).resolve()
    allowed = (checkout / 'odoo' / 'addons', checkout / 'addons',
               dev_root / 'custom-addons', dev_root / 'oca-addons')
    if core:
        if root != checkout / 'odoo':
            raise SystemExit('STOP: unexpected DEV core source path.')
    elif root.name != row['name'] or not root.is_dir() or not any(root.is_relative_to(p) for p in allowed):
        raise SystemExit(f"STOP: unexpected source path for {row['name']}.")
    digest = hashlib.sha256()
    files = []
    for file, relative in source_files(root, ignore_core_addons=core):
        file_hash = hashlib.sha256(file.read_bytes()).digest()
        digest.update(relative.encode() + b'\0' + file_hash)
        files.append((file, relative))
    if digest.hexdigest() != row['sha256']:
        raise SystemExit(f"STOP: source has changed since the audit for {row['name']}.")
    return root, files

with tarfile.open(fileobj=sys.stdout.buffer, mode='w|gz') as archive:
    _, files = verified_sources(core_row[0], core=True)
    for file, relative in files:
        archive.add(file, arcname=f'odoo/odoo/{relative}', recursive=False)
    for name in ('odoo-bin', 'requirements.txt'):
        archive.add(checkout / name, arcname=f'odoo/{name}', recursive=False)

    core_addons = checkout / 'odoo' / 'addons'
    for file in core_addons.iterdir():
        if file.is_file() and not file.is_symlink() and not ignored(file.name):
            archive.add(file, arcname=f'odoo/odoo/addons/{file.name}', recursive=False)
    for row in modules:
        root, files = verified_sources(row)
        if root.is_relative_to(core_addons):
            destination = f"odoo/odoo/addons/{row['name']}"
        elif root.is_relative_to(checkout / 'addons'):
            destination = f"odoo/addons/{row['name']}"
        else:
            destination = f"extra-addons/{row['name']}"
        for file, relative in files:
            archive.add(file, arcname=f'{destination}/{relative}', recursive=False)

    packages = sorted(
        (dist.metadata['Name'], dist.version)
        for dist in importlib.metadata.distributions() if dist.metadata.get('Name')
    )
    for name, contents in (
        ('runtime_manifest/uat02_addons_odoo19c.csv', data),
        ('runtime_manifest/python_packages.json', json.dumps(packages, indent=2) + '\n'),
    ):
        payload = contents.encode()
        item = tarfile.TarInfo(name)
        item.size = len(payload)
        item.mode = 0o600
        archive.addfile(item, io.BytesIO(payload))
PY
)

sudo -u odoo19 /opt/odoo19/venv/bin/python3 -B -c "$pack_code" < "$1" > "$bundle"
sha256sum -- "$bundle"
printf 'UAT02_DEV_RUNTIME_BUNDLE_READY=%s\n' "$bundle"
trap - EXIT
