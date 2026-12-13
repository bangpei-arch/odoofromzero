"""Focused planning draft rollback QA; no business operations."""
import os
import socket
from odoo import fields
from odoo.exceptions import ValidationError, AccessError, UserError
from odoo.addons.ya_wip_planning.models.planning import propose_recipes, signed_whole
assert socket.gethostname().split(".")[0]=="odoo19c"
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
assert os.environ.get("YA_WIP_PLANNING_ROLLBACK")=="YES"
env.cr.rollback()

def snapshot():
    env.flush_all()
    result={}
    for table in ("mrp_production","stock_picking","stock_move","stock_scrap","stock_warehouse_orderpoint"):
        env.cr.execute("SELECT count(*),coalesce(max(id),0) FROM "+table)
        result[table]=env.cr.fetchone()
    env.cr.execute("SELECT id,quantity,reserved_quantity FROM stock_quant ORDER BY id")
    result["quants"]=env.cr.fetchall()
    env.cr.execute("SELECT id,company_id,warehouse_id,product_id,uom_id,maximum_stock FROM ya_wip_maximum_stock ORDER BY id")
    result["max"]=env.cr.fetchall()
    env.cr.execute("SELECT id FROM ya_wip_planning ORDER BY id")
    result["planning"]=env.cr.fetchall()
    return result

def reject(fn):
    try:
        with env.cr.savepoint():
            fn()
    except (ValidationError, AccessError, UserError):
        return
    raise AssertionError("Expected rejection")

before=snapshot()
try:
    assert propose_recipes(12000,5000,0,3000)==2
    assert propose_recipes(12000,5000,3000,3000)==1
    assert propose_recipes(12000,13000,0,3000)==0
    assert propose_recipes(12000,12000,0,3000)==0
    reject(lambda: signed_whole(2.5))
    print("WIP_DRAFT_PROPOSAL_RULE_PASS")
    actor=env.ref("base.user_admin")
    company=actor.company_id
    assert actor.id!=1 and actor.has_group("mrp.group_mrp_user")
    E=env["ya.wip.planning"].with_user(actor).with_context(
        allowed_company_ids=[company.id]).with_company(company).sudo(False)
    configs=E.env["ya.wip.maximum.stock"].search([
        ("company_id","=",company.id),("maximum_stock",">",0)]).filtered(lambda r:r.status=="ready")
    assert configs, "No valid configured positive maximum; preserve and inspect"
    plan=E.create({"warehouse_id":configs[0].warehouse_id.id,
                   "production_date":fields.Date.context_today(E)})
    plan.action_load_data()
    assert plan.name.startswith("WIP/") and plan.state=="draft" and plan.snapshot_at
    assert plan.line_ids and all(l.uom_id==l.product_id.uom_id for l in plan.line_ids)
    assert all(l.qty_make==l.recipe_count*l.recipe_qty for l in plan.line_ids)
    assert all(l.recipe_count==propose_recipes(l.maximum_stock,l.physical_stock,
        l.open_mo_qty,l.recipe_qty) for l in plan.line_ids)
    print("WIP_DRAFT_NATIVE_SNAPSHOT_PASS:",len(plan.line_ids))
    line=plan.line_ids[0]
    line.write({"recipe_count":1})
    assert line.qty_make==line.recipe_qty
    reject(lambda:line.write({"recipe_count":-1}))
    reject(lambda:line.write({"recipe_count":1.5}))
    reject(lambda:line.write({"physical_stock":999}))
    reject(lambda:plan.write({"production_date":plan.production_date}))
    plan.write({"line_ids":[(1,line.id,{"recipe_count":0})]})
    assert line.qty_make==0
    print("WIP_DRAFT_RECIPE_EDIT_PASS")
    plan.action_load_data()
    assert plan.line_ids and len(set(plan.line_ids.product_id.ids))==len(plan.line_ids)
    assert all(l.recipe_count==l.suggested_count for l in plan.line_ids)
    print("WIP_DRAFT_REFRESH_PASS")
    now=snapshot()
    assert all(now[k]==before[k] for k in before if k!="planning")
    assert env.ref("ya_wip_planning.menu_wip_planning")
finally:
    env.cr.rollback()
    env.invalidate_all()
assert snapshot()==before
print("WIP_DRAFT_ROLLBACK_CONFIG_AND_STOCK_PRESERVED_PASS")
