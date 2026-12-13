"""DEV confirmation boundary: native draft, gross freeze, immutable, rollback."""
import os
import socket
from odoo import fields
from odoo.exceptions import AccessError, ValidationError, UserError
assert socket.gethostname().split(".")[0]=="odoo19c"
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
assert os.environ.get("YA_WIP_CONFIRM_ROLLBACK")=="YES"
env.cr.rollback()

def snapshot():
    env.flush_all()
    out={}
    for t in ("ya_wip_planning","ya_wip_planning_line","ya_wip_maximum_stock"):
        env.cr.execute("SELECT to_jsonb(t) FROM "+t+" t ORDER BY id")
        out[t]=env.cr.fetchall()
    for t in ("mrp_production","stock_picking","stock_move","stock_scrap","stock_warehouse_orderpoint"):
        env.cr.execute("SELECT count(*),coalesce(max(id),0) FROM "+t)
        out[t]=env.cr.fetchone()
    env.cr.execute("SELECT id,quantity,reserved_quantity FROM stock_quant ORDER BY id")
    out["quants"]=env.cr.fetchall()
    return out

def reject(fn):
    try:
        with env.cr.savepoint():
            fn()
    except (AccessError, ValidationError, UserError):
        return
    raise AssertionError("Expected rejection")

before=snapshot()
try:
    actor=env.ref("base.user_admin")
    company=actor.company_id
    E=env["ya.wip.planning"].with_user(actor).with_context(
        allowed_company_ids=[company.id]).with_company(company).sudo(False)
    assert actor.id!=1 and actor.has_group("mrp.group_mrp_user")
    configs=E.env["ya.wip.maximum.stock"].search([
        ("company_id","=",company.id),("maximum_stock",">",0)]).filtered(lambda c:c.status=="ready")
    assert configs, "No valid positive max"
    # Prefer an actual kitchen with enough configured SKU for zero-row QA.
    kitchen=max(configs.warehouse_id, key=lambda wh:len(configs.filtered(lambda c:c.warehouse_id==wh)))
    plan=E.create({"warehouse_id":kitchen.id,
                   "production_date":fields.Date.context_today(E)})
    reject(plan.action_confirm)
    plan.action_load_data()
    template_ids=set(plan.line_ids.ids)
    reject(plan.action_confirm)
    assert set(plan.line_ids.ids)==template_ids
    line=plan.line_ids[0]
    line.write({"recipe_count":1})
    reject(plan.action_confirm)
    assert set(plan.line_ids.ids)==template_ids and plan.state=="draft"
    line.write({"material_method":"full"})
    other=(plan.line_ids-line)[:1]
    if other and len(plan.line_ids)>=3:
        other.write({"recipe_count":1,"material_method":"shortage"})
    zero=plan.line_ids.filtered(lambda l:l.recipe_count==0)
    if zero:
        zero[0].write({"material_method":"shortage"})  # method alone does not select SKU
    zero_ids=zero.ids
    selected=plan.line_ids.filtered(lambda l:l.recipe_count>0)
    expected={l.id:(l.recipe_count,l.qty_make,l.material_method) for l in selected}
    reject(lambda:plan.write({"state":"confirmed"}))
    plan.action_confirm()
    assert plan.state=="confirmed" and plan.confirmed_by_id==actor and plan.confirmed_at
    assert set(plan.line_ids.ids)==set(expected)
    assert all(l.recipe_count>0 for l in plan.line_ids)
    assert plan.line_count==plan.selected_count==len(expected)
    assert not E.env["ya.wip.planning.line"].browse(zero_ids).exists()
    if zero_ids:
        print("WIP_CONFIRM_ZERO_ROWS_DELETED_PASS:",len(zero_ids))
    else:
        print("WIP_CONFIRM_ZERO_ROWS_DELETED: NOT EXERCISED (ONE ELIGIBLE ROW)")
    evidence=plan.confirmed_materials
    assert {r["planning_line_id"] for r in evidence}==set(expected)
    for row in evidence:
        assert (row["recipe_count"],row["qty_make"],row["material_method"])==expected[row["planning_line_id"]]
        assert row["bom_id"] and row["materials"] and all(m["gross_qty"]>0 for m in row["materials"])
    print("WIP_CONFIRM_GROSS_BOM_SNAPSHOT_PASS:",len(evidence))
    reject(plan.action_confirm)
    reject(plan.action_load_data)
    reject(lambda:plan.write({"production_date":plan.production_date}))
    reject(lambda:plan.write({"state":"draft"}))
    reject(lambda:plan.write({"confirmed_materials":[]}))
    reject(lambda:plan.web_save({"line_ids":[[1,line.id,{"recipe_count":0}]]},{"id":{}}))
    reject(lambda:line.write({"recipe_count":0}))
    reject(lambda:line.write({"material_method":"shortage"}))
    reject(line.unlink)
    reject(plan.unlink)
    assert plan.state=="confirmed" and plan.confirmed_materials==evidence
    print("WIP_CONFIRM_IMMUTABLE_PASS")
    now=snapshot()
    assert all(now[k]==before[k] for k in before if k not in ("ya_wip_planning","ya_wip_planning_line"))
    print("WIP_CONFIRM_NO_STOCK_OR_CONFIG_WRITES_PASS")
finally:
    env.cr.rollback()
    env.invalidate_all()
assert snapshot()==before
print("WIP_CONFIRM_ROLLBACK_PRESERVED_PASS")
