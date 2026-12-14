"""Check or clean unreferenced native attachment blobs in the reset DEV clone."""
import os
import re
import socket
from pathlib import Path

if env.cr.dbname != 'uat-02' or socket.gethostname().split('.')[0] != 'odoo19c':
    raise SystemExit('STOP: target must be uat-02 on odoo19c.')

# Use a current attachment snapshot and keep attachment writes blocked during cleanup.
env.cr.rollback()
env.cr.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED')
env.cr.execute("SET LOCAL lock_timeout TO '5s'")
env.cr.execute('LOCK TABLE ir_attachment IN SHARE MODE')

env.cr.execute("""
    SELECT (SELECT count(*) FROM stock_move),
           (SELECT count(*) FROM account_move),
           (SELECT count(*) FROM stock_quant)
""")
if env.cr.fetchone() != (0, 0, 0):
    raise SystemExit('STOP: reset the clone before preparing its filestore.')

attachment = env['ir.attachment'].sudo()
root = Path(attachment._filestore())
env.cr.execute("SELECT DISTINCT store_fname FROM ir_attachment WHERE store_fname IS NOT NULL AND store_fname <> ''")
referenced = {row[0] for row in env.cr.fetchall()}
files = set()
blob_name = re.compile(r'([0-9a-f]{2})/([0-9a-f]{40})')

if root.is_symlink():
    raise SystemExit('STOP: unexpected symlink at clone filestore root.')
if root.exists():
    for folder in root.iterdir():
        if folder.is_symlink():
            raise SystemExit('STOP: unexpected symlink in clone filestore.')
        if folder.name == 'checklist' and folder.is_dir():
            # The Odoo checklist contains empty markers rather than payloads.
            for marker in folder.rglob('*'):
                if marker.is_symlink() or (marker.is_file() and marker.stat().st_size):
                    raise SystemExit('STOP: unexpected content in Odoo GC checklist.')
            continue
        if not folder.is_dir() or re.fullmatch(r'[0-9a-f]{2}', folder.name) is None:
            raise SystemExit('STOP: unexpected layout in clone filestore.')
        for file in folder.iterdir():
            relative = file.relative_to(root).as_posix()
            match = blob_name.fullmatch(relative)
            if file.is_symlink() or not file.is_file() or match is None or not match[2].startswith(match[1]):
                raise SystemExit('STOP: unexpected file in clone filestore.')
            files.add(relative)

missing = referenced - files
if missing:
    raise SystemExit(f'STOP: {len(missing)} retained attachment files are missing.')

orphans = files - referenced
print(f'UAT02_FILESTORE_REFERENCED={len(referenced)}')
print(f'UAT02_FILESTORE_ORPHANS={len(orphans)}')
if os.environ.get('YA_APPLY_UAT02_FILESTORE_GC') != '1':
    print('UAT02_FILESTORE_PREVIEW_COMPLETE')
else:
    for orphan in sorted(orphans):
        attachment._mark_for_gc(orphan)
    attachment._gc_file_store_unsafe()
    if any((root / orphan).exists() for orphan in orphans):
        raise SystemExit('STOP: orphan files remain; review filestore before backup.')
    print('UAT02_FILESTORE_CLEAN')
