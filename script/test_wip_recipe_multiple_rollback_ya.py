"""Focused DEV rollback QA for recipe multiple patch; preserve all existing max values."""
import os
import socket
from odoo.exceptions import ValidationError
from odoo.addons.ya_wip_management.models.maximum_stock import (
    check_recipe_max, whole_recipe, recipe_stock_quantity, maximum_from_recipes,
)
assert socket.gethostname().split(".")[0] == "odoo19c"
assert env.cr.dbname == "erp-yussyakmal-mrp-test-RO_SO"
assert os.environ.get("YA_WIP_RECIPE_ROLLBACK") == "YES"
env.cr.rollback()

def snapshot():
    env.flush_all()
    env.cr.execute("SELECT id,company_id,warehouse_id,product_id,uom_id,maximum_stock FROM ya_wip_maximum_stock ORDER BY id")
    return env.cr.fetchall()

def reject(fn):
    try:
        with env.cr.savepoint():
            fn()
    except ValidationError:
        return
    raise AssertionError("Expected ValidationError")

before = snapshot()
try:
    assert check_recipe_max(12000,3000,"test")==12000
    assert check_recipe_max(0,3000,"test")==0
    reject(lambda: check_recipe_max(10000,3000,"test"))
    reject(lambda: check_recipe_max(5,2.5,"test"))
    assert whole_recipe(3000.000000000001)==3000
    assert maximum_from_recipes(5,3000,"test")==15000
    reject(lambda: maximum_from_recipes(-1,3000,"test"))
    reject(lambda: maximum_from_recipes(1.5,3000,"test"))
    reject(lambda: maximum_from_recipes(2147483647,3000,"test"))
    print("WIP_RECIPE_MULTIPLE_RULE_PASS")
    actor=env.ref("base.user_admin")
    assert actor.id != 1 and actor.has_group("mrp.group_mrp_manager")
    company=actor.company_id
    M=env["ya.wip.maximum.stock"].with_user(actor).with_context(allowed_company_ids=[company.id]).with_company(company).sudo(False)
    rows=M.search([])
    assert rows, "Expected persisted GUI configuration"
    pairs,_=M._master_pairs(company)
    invalid=rows.filtered(lambda r:r.status=="invalid_max")
    review=rows.filtered(lambda r:r.status=="review")
    print("WIP_EXISTING_CONFIG_ROWS:",len(rows),"POSITIVE_MAX:",len(rows.filtered(lambda r:r.maximum_stock>0)))
    print("WIP_EXISTING_MAX_NEEDS_CORRECTION:",len(invalid),"MASTER_REVIEW:",len(review))
    candidates=rows.filtered(lambda r:whole_recipe(r.recipe_qty)>1 and r.status!="review")
    assert candidates, "No eligible nontrivial recipe for actual ORM QA"
    row=candidates[0]
    batch=whole_recipe(row.recipe_qty)
    assert row.recipe_qty == whole_recipe(recipe_stock_quantity(pairs[(row.warehouse_id.id,row.product_id.id)],row.product_id))
    assert M._fields["recipe_qty"].type == "integer" and M._fields["recipe_count"].type == "integer"
    row.write({"recipe_count":1})
    assert row.status=="ready" and row.maximum_stock==batch and row.recipe_count==1
    reject(lambda:row.write({"maximum_stock":batch-1}))
    assert row.maximum_stock==batch
    if batch <= 1073741823:
        row.write({"recipe_count":2})
        assert row.maximum_stock==2*batch and row.recipe_count==2
        reject(lambda:row.write({"recipe_count":2,"maximum_stock":batch}))
    reject(lambda:row.write({"recipe_count":-1}))
    reject(lambda:row.write({"recipe_count":1.5}))
    row.write({"recipe_count":0})
    assert row.status=="unset" and row.maximum_stock==0 and row.recipe_count==0
    print("WIP_RECIPE_COUNT_INPUT_PASS")
    print("WIP_RECIPE_ORM_VALIDATION_PASS")
    assert "recipe_qty" in M._fields
    view=env.ref("ya_wip_management.view_wip_maximum_stock_list")
    assert "recipe_qty" in view.arch_db and "recipe_count" in view.arch_db
    # Exercise native pseudo-record onchange without persisting changes.
    draft=M.new({"company_id":company.id,"warehouse_id":row.warehouse_id.id,
                 "product_id":row.product_id.id,"uom_id":row.uom_id.id,
                 "maximum_stock":0}, origin=row)
    assert draft.recipe_qty==batch and draft.status=='unset'
    draft.recipe_count=1
    draft._onchange_recipe_count()
    assert draft.maximum_stock==batch
    print("WIP_RECIPE_COUNT_ONCHANGE_PASS")
finally:
    env.cr.rollback()
    env.invalidate_all()
assert snapshot()==before
print("WIP_RECIPE_ROLLBACK_EXISTING_CONFIG_PRESERVED_PASS")
