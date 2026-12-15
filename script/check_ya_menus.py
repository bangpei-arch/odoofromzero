"""Source test without an Odoo process. Execute the actual menu updates on sample records."""
import ast
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET
import csv

module=Path(__file__).resolve().parents[1]/"addons/ya_production_menus"
for py in module.glob("*.py"):
    compile(py.read_text(),str(py),"exec")
manifest=ast.literal_eval((module/"__manifest__.py").read_text())
assert all((module/name).is_file() for name in manifest["data"])
xml=ET.parse(module/"menus.xml")
code=ast.parse((module/"navigation.py").read_text())
methods={n.name:n for n in ast.walk(code) if isinstance(n,ast.FunctionDef)}
for b in xml.iter("button"):
    if b.get("type")=="object":
        assert b.get("name") in methods or b.get("name")=="action_ya_final_packing_review_history"
assert len(list(csv.DictReader((module/"ir.model.access.csv").open())))==1
class Menu:
    def __init__(self):
        self.id=len(records)+1
        self.sequence=41
        self.parent_id=None
        self.groups=("unchanged",)
    def write(self,vals):
        vars(self).update(vals)
    def __len__(self):
        return 1
records={}
def ref(key,**kw):
    return records.setdefault(key,Menu())
cap="ya_sale_production_capacity."
root=ref("mrp.root")
capacity=ref("ya_production_planning.menu_ya_capacity_root")
cfg=ref("mrp.menu_mrp_configuration")
cfg.parent_id=capacity.parent_id=root
report=ref("ya_capacity_reporting.menu_ya_reporting")
report.parent_id=capacity
children=[Menu() for _ in range(3)]
for child in children:
    child.parent_id=report
fn=methods[xml.find("function").get("name")]
fn.decorator_list=[]
namespace=dict(CAP=cap,UserError=ValueError)
exec(compile(ast.Module(body=[fn],type_ignores=[]),"navigation","exec"),namespace)
for _ in range(2):
    namespace[fn.name](SimpleNamespace(env=SimpleNamespace(ref=ref,su=True)))
    assert report.name=="Report" and report.parent_id==root.id and report.sequence==42
    assert all(c.parent_id is report for c in children)
    assert all(ref(cap+name).parent_id==cfg.id for name in ["menu_ya_cutoff_settings","menu_ya_consolidation_review_wizard"])
    assert [ref(cap+"menu_ya_consolidation_timer_queue"+s).sequence for s in ("","_p2","_p3")]==[51,52,53]
    assert all(m.groups==("unchanged",) for m in records.values())
    assert [i.get("sequence") for i in xml.iter("menuitem")]==["20","40"]
    assert ref("ya_packing_store_delivery.menu_ya_store_distribution_batches").sequence==30
print("YA_MENU_SOURCE_OK")

class Rows(list):
    def filtered(self, predicate):
        return Rows(r for r in self if predicate(r))
    @property
    def ids(self):
        return [r.id for r in self]

class Env(dict):
    company=SimpleNamespace(id=1)
    user=SimpleNamespace(has_group=lambda group: True)
    def ref(self, key):
        return SimpleNamespace(id=3)

for name in ("action_ya_allocation_queue","action_ya_pod_queue"):
    fn=methods[name]
    fn.decorator_list=[]
    exec(compile(ast.Module(body=[fn],type_ignores=[]),"navigation","exec"),namespace)
namespace.update(packing_access=lambda env:None,PREFIX="ya_production_menus.")
sample=Rows(SimpleNamespace(id=i,ya_fg_display_status=s) for i,s in enumerate(("ready","review","transferred","waiting_mo"),1))
env=Env()
env["ya.final.packing.distribution"]=SimpleNamespace(search=lambda d: SimpleNamespace(
    customer_ids=Rows([SimpleNamespace(id=77)]),dispatch_ids=Rows([SimpleNamespace(id=99)])))
queue=SimpleNamespace(env=env,_name="ya.packing.batch",search=lambda d:sample,
                      action_ya_open_fg_display=lambda:dict(res_model="ya.packing.batch",domain=[]))
assert namespace["action_ya_allocation_queue"](queue)["domain"]==[("id","in",[3])]
queue._name="stock.picking"
assert namespace["action_ya_pod_queue"](queue)["domain"]==[("id","in",[77]),("state","=","done"),("company_id","=",1)]
print("YA_QUEUE_DOMAIN_OK")
