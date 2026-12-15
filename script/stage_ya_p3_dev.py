"""Build the DEV delta against a verified 19.0.1.22.7 tree. No live writes."""
from pathlib import Path
from hashlib import sha256
from xml.etree import ElementTree
import json
import sys
import re

base = Path(__file__).resolve().parent
source = base.parent / "addons/ya_sale_production_capacity"
live, work = map(Path, sys.argv[1:])
items = json.loads((base/"ya_p3_dev_baseline.json").read_text())
errors = []
for name, expected in items.items():
    src = live/name
    actual = sha256(src.read_bytes().rstrip()).hexdigest() if src.is_file() else None
    if actual != expected or src.is_symlink():
        errors.append(f"{name}: {actual}")
if errors:
    raise SystemExit("STOP. DEV berbeda dari baseline. Tidak ada file terpasang.\n"+"\n".join(errors))
for name in items:
    content = (source/name).read_text()
    if name.endswith(".py"):
        # The verified DEV checkout predates the parameter-based gate.
        # Keep the existing clone-only guard and existing lock_ro_slot.
        content = content.replace("from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled, lock_ro_slot",
                                  "from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot\nfrom .p3_dev_gate import design_b_enabled")
        content = content.replace("from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled",
                                  "from .p3_dev_gate import design_b_enabled")
        if "packing_lock import design_b_enabled" in content:
            raise SystemExit("Unexpected gate in "+name)
        compile(content, name, "exec")
    if name.endswith(".xml"):
        ElementTree.fromstring(content)
    dest = work/name
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(content)
if (live/"models/p3_dev_gate.py").exists():
    raise SystemExit("Unexpected DEV gate file")
(work/"models/p3_dev_gate.py").write_text(
    'from .pp1_native_sources import DB\n\ndef design_b_enabled(env):\n'
    '    return env.cr.dbname == DB == "erp-yussyakmal-mrp-test-RO_SO"\n')
print("DEV_P3_SOURCE_MATCH")
