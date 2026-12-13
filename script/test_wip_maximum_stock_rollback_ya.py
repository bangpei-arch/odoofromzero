"""DEV-only actual master + configuration ORM rollback smoke test."""
import os
import socket
from odoo.exceptions import AccessError, ValidationError, UserError
from psycopg2 import IntegrityError

assert socket.gethostname().split(".")[0] == "odoo19c"
assert env.cr.dbname == "erp-yussyakmal-mrp-test-RO_SO"
assert os.environ.get("YA_WIP_CONFIG_ROLLBACK") == "YES"
env.cr.rollback()


def expect_error(fn, exceptions):
    try:
        with env.cr.savepoint():
            fn()
    except exceptions:
        return
    raise AssertionError("Expected rejection")


def business_snapshot():
    # A narrow count/quantity check; no business operations are invoked.
    result = {}
    for name in ("mrp_production", "stock_picking", "stock_move", "stock_scrap",
                 "stock_warehouse_orderpoint"):
        env.cr.execute("SELECT count(*), coalesce(max(id),0) FROM " + name)
        result[name] = env.cr.fetchone()
    env.cr.execute("SELECT count(*), coalesce(sum(quantity),0), "
                   "coalesce(sum(reserved_quantity),0) FROM stock_quant")
    result["stock_quant"] = env.cr.fetchone()
    return result


try:
    actor = env.ref("base.user_admin")
    assert actor.id != 1 and actor.active and actor.has_group("mrp.group_mrp_manager")
    company = actor.company_id
    M = env["ya.wip.maximum.stock"].with_user(actor).with_context(
        allowed_company_ids=[company.id]).with_company(company).sudo(False)
    before = business_snapshot()
    assert not M.search_count([]), "New install must have no pre-existing configuration rows"
    pairs, stats = M._master_pairs(company)
    assert pairs, "No eligible WIP SKU / kitchen pairs"
    print("WIP_MASTER_SCOPE:", stats, "ELIGIBLE_PAIRS:", len(pairs))
    first = M._sync_master()
    rows = M.search([])
    assert first["created"] == len(rows) == len(pairs)
    assert all(r.maximum_stock == 0 and r.status == "unset" for r in rows)
    assert {(r.warehouse_id.id,r.product_id.id) for r in rows} == set(pairs)
    assert all(r.uom_id == r.product_id.uom_id for r in rows)
    print("WIP_EXISTING_MASTER_LOAD_PASS:", len(rows))
    row = rows[0]
    row.write({"maximum_stock": 40})
    assert row.maximum_stock == 40 and row.status == "ready"
    for value in (-1, 1.5, "NaN", 2147483648):
        expect_error(lambda: row.write({"maximum_stock": value}), ValidationError)
    expect_error(lambda: row.write({"product_id": row.product_id.id}), ValidationError)
    expect_error(lambda: row.unlink(), (AccessError, UserError))
    expect_error(lambda: M.create({"warehouse_id":row.warehouse_id.id,
                                  "product_id":row.product_id.id}), IntegrityError)
    premix = M.env["product.category"].search([("complete_name","=","All / Premix")])
    if premix:
        p = M.env["product.product"].search([("categ_id","child_of",premix.id)],limit=1)
        if p:
            expect_error(lambda: M.create({"warehouse_id":row.warehouse_id.id,
                                          "product_id":p.id}), ValidationError)
            print("PREMIX_SCOPE_REJECTION_PASS")
    second = M._sync_master()
    assert second["created"] == 0 and row.maximum_stock == 40
    row.write({"maximum_stock": 0})
    assert row.status == "unset"
    print("MAX_EDIT_VALIDATION_AND_IDEMPOTENT_LOAD_PASS")
    users = env["res.users"].search([("active","=",True),("share","=",False)])
    operators = users.filtered(lambda u: u.id != 1 and company in u.company_ids
        and u.has_group("mrp.group_mrp_user") and not u.has_group("mrp.group_mrp_manager"))
    if operators:
        readonly = row.with_user(operators[0]).with_context(allowed_company_ids=[company.id]).sudo(False)
        assert readonly.maximum_stock == 0
        expect_error(lambda: readonly.write({"maximum_stock":10}), AccessError)
        expect_error(lambda: readonly.action_load_master(), AccessError)
        print("WIP_OPERATOR_READ_ONLY_PASS")
    else:
        print("WIP_OPERATOR_READ_ONLY_QA: NO EXISTING ACTOR; ACL STATIC ONLY")
    assert env.ref("ya_wip_management.menu_wip_maximum_stock")
    assert env.ref("ya_wip_management.view_wip_maximum_stock_list")
    env.flush_all()
    assert business_snapshot() == before, "Unexpected business count or quantity change"
    print("WIP_CONFIGURATION_ORM_QA_PASS")
finally:
    env.cr.rollback()
    env.invalidate_all()
assert not env["ya.wip.maximum.stock"].search_count([])
assert business_snapshot() == before
print("WIP_CONFIGURATION_ROLLBACK_PASS")
print("NO_PERSISTENT_MAX_VALUES_NO_STOCK_MOVES")
