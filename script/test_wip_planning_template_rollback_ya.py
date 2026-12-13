"""DEV focused manual-template and native web_save regression; rollback."""
import os
import socket
from odoo import fields
from odoo.exceptions import ValidationError
from odoo.addons.ya_wip_planning.models.planning import draft_recipe_count, validate_planning_count, checked_material_method
assert socket.gethostname().split(".")[0]=="odoo19c"
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
assert os.environ.get("YA_WIP_TEMPLATE_ROLLBACK")=="YES"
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
    except ValidationError:
        return
    raise AssertionError("Expected ValidationError")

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
    today=fields.Date.context_today(E)
    base={"warehouse_id":cfg[0].warehouse_id.id,"production_date":today}
    # Browser new-form path with native empty one2many/default fields.
    got=E.web_save(dict(base,line_ids=[],name="/",planning_date=str(today),
                         state="draft",snapshot_at=False,review_note=False,line_count=0,
                         selected_count=0),{"id":{},"name":{},"line_ids":{}})
    plan=E.browse(got[0]["id"])
    assert plan.name.startswith("WIP/") and not plan.line_ids and not plan.snapshot_at
    reject(lambda:E.web_save(dict(base,line_ids=[[0,0,{"recipe_count":1}]]),{"id":{}}))
    reject(lambda:E.web_save(dict(base,name="FORGED"),{"id":{}}))
    print("WIP_TEMPLATE_WEB_SAVE_PASS")
    assert validate_planning_count(4,3000,12000,"test")==4
    reject(lambda:validate_planning_count(5,3000,12000,"test"))
    plan.action_load_data()
    assert plan.line_ids and plan.snapshot_at
    assert plan.line_count==len(plan.line_ids) and plan.selected_count==0
    configs=cfg.filtered(lambda r:r.warehouse_id==plan.warehouse_id)
    assert set(plan.line_ids.product_id.ids).issubset(set(configs.product_id.ids))
    for line in plan.line_ids:
        c=configs.filtered(lambda r:r.product_id==line.product_id)
        assert len(c)==1 and line.uom_id==c.uom_id and line.maximum_stock==c.maximum_stock
        assert line.recipe_qty==c.recipe_qty and line.recipe_count==0 and line.qty_make==0
    assert not any(plan.line_ids.mapped("material_method"))
    print("WIP_TEMPLATE_ZERO_DEFAULT_PASS:",len(plan.line_ids))
    line=plan.line_ids[0]
    plan.web_save({"line_ids":[[1,line.id,{"recipe_count":1}]]},{"id":{},"line_ids":{}})
    assert line.qty_make==line.recipe_qty and plan.selected_count==1
    assert all(l.qty_make==0 for l in plan.line_ids-line)
    for blank in ("",False,None,0):
        line.write({"recipe_count":1})
        line.write({"recipe_count":blank})
        assert line.recipe_count==0 and line.qty_make==0 and plan.selected_count==0
    reject(lambda:line.write({"recipe_count":-1}))
    reject(lambda:line.write({"recipe_count":1.5}))
    print("WIP_TEMPLATE_MANUAL_SELECTION_PASS")
    limit=line.maximum_stock//line.recipe_qty
    line.write({"recipe_count":limit})
    assert line.qty_make==line.maximum_stock and not line.above_max
    reject(lambda:line.write({"recipe_count":limit+1}))
    assert line.recipe_count==limit
    print("WIP_TEMPLATE_MAX_CAP_PASS")
    plan.web_save({"line_ids":[[1,line.id,{"recipe_count":1,"material_method":"full"}]]},{"id":{},"line_ids":{}})
    assert line.material_method=="full" and line.recipe_count==1
    line.write({"material_method":"shortage"})
    assert line.material_method=="shortage" and line.recipe_count==1
    reject(lambda:line.write({"material_method":"unknown"}))
    others=plan.line_ids-line
    if others:
        other=others[0]
        plan.web_save({"line_ids":[[1,line.id,{"material_method":"full"}],
                                   [1,other.id,{"recipe_count":1,"material_method":"shortage"}]]},{"id":{}})
        assert line.material_method=="full" and other.material_method=="shortage"
        assert line.recipe_count==1 and other.recipe_count==1
        print("WIP_TEMPLATE_MIXED_METHOD_SAME_DOCUMENT_PASS")
    else:
        print("WIP_TEMPLATE_MIXED_METHOD_SAME_DOCUMENT: NOT EXERCISED (ONE ELIGIBLE ROW)")
    line.write({"material_method":False})
    assert not line.material_method and line.recipe_count==1
    print("WIP_TEMPLATE_PER_SKU_MATERIAL_METHOD_PASS")
    line.write({"recipe_count":1})
    plan.action_load_data()
    assert plan.line_ids and not any(plan.line_ids.mapped("qty_make"))
    assert plan.selected_count==0 and not any(plan.line_ids.mapped("material_method"))
    print("WIP_TEMPLATE_RELOAD_ZERO_PASS")
    arch=env.ref("ya_wip_planning.view_wip_planning_form").arch_db
    assert "Reload Data WIP" in arch and 'name="uom_id"' in arch
    assert 'name="suggested_count"' not in arch
    assert 'name="material_method"' in arch
finally:
    env.cr.rollback()
    env.invalidate_all()
assert snapshot()==before
print("WIP_TEMPLATE_ROLLBACK_PRESERVED_PASS")
