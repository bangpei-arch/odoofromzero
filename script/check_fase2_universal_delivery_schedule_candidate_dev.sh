#!/usr/bin/env bash
# Read-only preflight: candidate compile, dependency paths and field collision.
# No addon install, no restart, no database writes.
set -euo pipefail
[[ "$(hostname -s)" == odoo19c ]] || { echo STOP_WRONG_HOST; exit 1; }
cd "$(dirname "$0")/.."
[[ "$(git branch --show-current)" == main ]] || { echo STOP_WRONG_BRANCH; exit 1; }
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || { echo STOP_WRONG_REPO; exit 1; }
CANDIDATE=6fe7c806228d78dad7ea44c18f5b5e771c102c03
git merge-base --is-ancestor "$CANDIDATE" origin/main
git diff --quiet "$CANDIDATE" -- addons/ya_delivery_schedule
PY=/opt/odoo19/venv/bin/python3
STAGE="$(mktemp -d /tmp/ya-schedule-preflight.XXXXXXXX)"
trap 'rm -rf "$STAGE"' EXIT
chmod 755 "$STAGE"
"$PY" - "$STAGE" <<'PYCODE'
import ast, json, sys, importlib.util
from pathlib import Path
root=Path("addons/ya_delivery_schedule")
for path in root.rglob("*.py"):
    compile(path.read_bytes(),str(path),"exec")
manifest=ast.literal_eval((root/"__manifest__.py").read_text())
tree=ast.parse((root/"models/delivery_schedule.py").read_text())
models={}
reverse={}
for cls in (node for node in tree.body if isinstance(node,ast.ClassDef)):
    model=next(ast.literal_eval(n.value) for n in cls.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=="_inherit")
    declared=[]
    dependencies=[]
    for n in cls.body:
        if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Attribute) and isinstance(n.value.func.value,ast.Name) and n.value.func.value.id=="fields":
            name=n.targets[0].id
            declared.append(name)
            if n.value.func.attr in ("Many2many","One2many"):
                reverse[(model,name)]=ast.literal_eval(n.value.args[0])
        if isinstance(n,ast.FunctionDef) and n.name=="_compute_ya_delivery_schedule":
            for dec in n.decorator_list:
                if isinstance(dec,ast.Call) and isinstance(dec.func,ast.Attribute) and dec.func.attr=="depends":
                    dependencies.extend(ast.literal_eval(a) for a in dec.args)
    models[model]={"fields":declared,"depends":dependencies}
dest=Path(sys.argv[1])/"schema.json"
dest.write_text(json.dumps({"modules":manifest["depends"],"models":models,"reverse":[[m,f,target] for (m,f),target in reverse.items()]}))
dest.chmod(0o644)
spec=importlib.util.spec_from_file_location("schedule_rules",root/"models/schedule_rules.py")
import datetime
from types import ModuleType
module=ModuleType("schedule_rules")
exec(compile((root/"models/schedule_rules.py").read_bytes(),"schedule_rules","exec"),module.__dict__)
day=datetime.date(2026,12,18)
assert module.resolve_schedule([])==(False,False,"unlinked")
assert module.resolve_schedule([(day,"S1"),(day,"S1")])==(day,"S1","ok")
assert module.resolve_schedule([(day,"S1"),(day,"S2")])==(False,False,"review")
assert module.resolve_schedule([(day,"S1"),(False,False)])==(False,False,"review")
assert module.resolve_schedule([(day,"S4")])==(False,False,"review")
print("CANDIDATE_COMPILE_AND_PURE_RULES_PASS")
PYCODE
sudo -u odoo19 env YA_SCHEDULE_SCHEMA="$STAGE/schema.json" "$PY" /opt/odoo19/odoo/odoo-bin shell -c /etc/odoo19.conf -d erp-yussyakmal-mrp-test-RO_SO --no-http <<'ODOO'
import json, os, socket
assert socket.gethostname().split(".")[0]=="odoo19c"
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.cr.rollback()
env.invalidate_all(flush=False)
env.cr.execute("SET TRANSACTION READ ONLY")
try:
    spec=json.load(open(os.environ["YA_SCHEDULE_SCHEMA"]))
    modules=env["ir.module.module"].sudo()
    for name in spec["modules"]:
        assert modules.search_count([("name","=",name),("state","=","installed")])==1,("MISSING_DEPENDENCY",name)
    assert not modules.search_count([("name","=","ya_delivery_schedule"),("state","=","installed")]),"ADDON_ALREADY_INSTALLED"
    reverse={(model,field):target for model,field,target in spec["reverse"]}
    pending={(model,field) for model,info in spec["models"].items() for field in info["fields"]}
    for model,field in sorted(pending):
        assert field not in env[model]._fields,("FIELD_COLLISION",model,field)
        assert not env["ir.model.fields"].sudo().search_count([("model","=",model),("name","=",field)]),("METADATA_COLLISION",model,field)
    for model,info in spec["models"].items():
        for path in info["depends"]:
            current=model
            parts=path.split(".")
            for idx,part in enumerate(parts):
                field=env[current]._fields.get(part)
                if field:
                    if idx<len(parts)-1:
                        current=field.comodel_name
                elif (current,part) in pending:
                    if idx<len(parts)-1:
                        current=reverse[(current,part)]
                else:
                    raise AssertionError(("MISSING_DEPENDENCY_PATH",model,path,current,part))
        print("MODEL_FIELD_AND_DEPENDENCY_PATHS_PASS:",model,len(info["fields"]),len(info["depends"]))
    sale=env["sale.order"]
    assert sale._fields["ya_delivery_date"].type=="date"
    assert sale._fields["ya_slot"].type=="selection"
    missing=sale.sudo().search([("ya_is_capacity_so","=",True),("company_id","=",env.company.id),"|",("ya_delivery_date","=",False),("ya_slot","=",False)])
    for order in missing:
        print("SO_SCHEDULE_REVIEW:",order.id,order.name,order.state,order.ya_delivery_date,order.ya_slot)
    print("SO_EXISTING_FIELDS_REUSED_PASS")
    print("UNIVERSAL_DELIVERY_SCHEDULE_CANDIDATE_PREFLIGHT_PASS")
    print("BUSINESS_DATA_WRITES: NONE")
finally:
    env.cr.rollback()
ODOO
echo "NO_INSTALL_NO_RESTART"
