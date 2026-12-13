"""Focused native web_save regression QA; real configured kitchen, rollback only."""
import os
import socket
from odoo import fields
from odoo.exceptions import ValidationError
assert socket.gethostname().split(".")[0]=="odoo19c"
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
assert os.environ.get("YA_WIP_WEB_SAVE_ROLLBACK")=="YES"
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

before=snapshot()
try:
    actor=env.ref("base.user_admin")
    company=actor.company_id
    E=env["ya.wip.planning"].with_user(actor).with_context(
        allowed_company_ids=[company.id]).with_company(company).sudo(False)
    assert actor.id!=1 and actor.has_group("mrp.group_mrp_user")
    cfg=E.env["ya.wip.maximum.stock"].search([
        ("company_id","=",company.id),("maximum_stock",">",0)]).filtered(lambda r:r.status=="ready")
    assert cfg, "No valid positive max in active company"
    base={"warehouse_id":cfg[0].warehouse_id.id,"production_date":fields.Date.context_today(E)}
    # Reproduce browser path: web_save -> create with initial empty x2many.
    for payload in ([],[[6,0,[]]],[[5,0,0]]):
        got=E.web_save(dict(base,line_ids=payload),{"id":{},"name":{},"line_ids":{}})
        plan=E.browse(got[0]["id"])
        assert plan.name.startswith("WIP/") and not plan.line_ids and not plan.snapshot_at
    print("WIP_WEB_SAVE_EMPTY_LINE_IDS_PASS")
    try:
        with env.cr.savepoint():
            E.web_save(dict(base,line_ids=[[0,0,{"recipe_count":1}]]),{"id":{}})
    except ValidationError:
        print("WIP_WEB_SAVE_FORGED_LINE_REJECTED_PASS")
    else:
        raise AssertionError("Client-created line not rejected")
    plan.action_load_data()
    assert plan.line_ids and plan.snapshot_at
    line=plan.line_ids[0]
    got=plan.web_save({"line_ids":[[1,line.id,{"recipe_count":1}]]},{"id":{},"line_ids":{}})
    assert got[0]["id"]==plan.id and line.qty_make==line.recipe_qty
    print("WIP_WEB_SAVE_LOAD_AND_EDIT_PASS:",len(plan.line_ids))
finally:
    env.cr.rollback()
    env.invalidate_all()
assert snapshot()==before
print("WIP_WEB_SAVE_ROLLBACK_PRESERVED_PASS")
