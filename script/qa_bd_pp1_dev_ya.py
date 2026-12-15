"""Odoo shell on DEV only. Disposable planning and BD, no MO/stock posting."""
import base64
from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook
from odoo import SUPERUSER_ID, fields
from odoo.exceptions import UserError
from odoo.addons.ya_sale_production_capacity.models.pp1_review_contract import read_locked_review
from odoo.addons.ya_sale_production_capacity.models.pp1_mo1_proposals import prepare_mo1_proposals


def packing_environment(env):
    """Use an existing internal operator in this company for PP1 only."""
    users = env["res.users"].sudo().search([
        ("active", "=", True), ("share", "=", False),
        ("id", "!=", SUPERUSER_ID), ("company_ids", "in", [env.company.id]),
    ], order="id")
    for user in users:
        operator = env["ya.consolidation.review.wizard"].with_user(user.id).with_context(
            allowed_company_ids=[env.company.id]).env
        if operator.user.has_group("ya_store_ro.group_ya_packing_admin"):
            return operator
    raise RuntimeError("BD_QA_PENDING_NO_ACTIVE_PACKING_ADMIN_IN_COMPANY")


def check_bd(env):
    if env.cr.dbname != "erp-yussyakmal-mrp-test-RO_SO":
        raise RuntimeError("DEV RO_SO only")
    packing = packing_environment(env)
    Model = env["ya.kitchen.buffer"]
    for view in ("view_bd_list", "view_bd_form", "view_bd_upload", "view_review_bd"):
        v = env.ref("ya_kitchen_buffer." + view)
        viewer = packing if view == "view_review_bd" else env
        viewer[v.model].get_view(view_id=v.id, view_type=v.type)
    print("BD_VIEWS_PASS")
    Plan = env["ya.production.planning"]
    Line = env["ya.production.planning.line"]
    source = Line.search([("planning_id.state", "=", "published"),
                          ("planning_id.workcenter_id.company_id", "=", env.company.id),
                          ("bom_id.active", "=", True), ("max_capacity", ">", 0)], limit=1)
    if not source:
        print("BD_QA_PENDING_NO_PUBLISHED_SAMPLE")
        return
    day = fields.Date.today() + timedelta(days=45)
    for offset in range(30):
        if not Plan.search_count([("delivery_date", "=", day), ("slot", "=", "S1")]):
            break
        day += timedelta(days=1)
    else:
        raise RuntimeError("No free QA date")
    wc = source.planning_id.workcenter_id
    plan = Plan.create(dict(delivery_date=day, slot="S1", workcenter_id=wc.id,
                            kitchen_code=source.planning_id.kitchen_code))
    Line.create(dict(planning_id=plan.id, reference=source.reference, product_id=source.product_id.id,
                     uom_id=source.uom_id.id, bom_id=source.bom_id.id, max_capacity=source.max_capacity))
    plan.action_publish()
    doc = Model.create(dict(delivery_date=day, slot="S1", workcenter_id=wc.id))
    draft = read_locked_review(env, day, "S1", env.company)
    for qty in (1, source.max_capacity + 1):
        action = doc.action_excel()
        upload = env[action["res_model"]].browse(action["res_id"])
        wb = load_workbook(BytesIO(base64.b64decode(upload.sample)))
        wb.active["E3"] = qty
        file = BytesIO()
        wb.save(file)
        upload.upload = base64.b64encode(file.getvalue())
        upload.action_apply()
        assert len(doc.line_ids) == 1 and doc.line_ids.qty == qty
    assert read_locked_review(env, day, "S1", env.company)["digest"] == draft["digest"]
    doc.action_confirm()
    for method in (doc.action_excel, doc.action_confirm, doc.unlink):
        try:
            with env.cr.savepoint():
                method()
        except UserError:
            continue
        raise AssertionError("Confirmed document should be locked")
    final = read_locked_review(packing, day, "S1", packing.company)
    assert final["digest"] != draft["digest"]
    proposals = prepare_mo1_proposals(packing, day, "S1", packing.company, final["digest"])["proposals"]
    assert len(proposals) == 1
    row = proposals[0]["forecast"]
    assert row["bd_requested"] == source.max_capacity + 1
    assert row["bd_included"] == source.max_capacity == proposals[0]["native_mo_vals"]["product_qty"]
    review = packing["ya.consolidation.review.wizard"].create(dict(delivery_date=day, slot="S1", stage="pp1"))
    review.action_review()
    assert review.digest == final["digest"]
    assert review.line_ids.bd_requested == source.max_capacity + 1
    assert review.line_ids.bd_included == review.line_ids.qty_mo1 == source.max_capacity
    print("BD_DRAFT_CONFIRM_REVIEW_MO1_PROPOSAL_PASS")
    return doc.id, plan.id


try:
    ids = check_bd(env)
finally:
    env.cr.rollback()
    env.invalidate_all(flush=False)
if ids:
    assert not env["ya.kitchen.buffer"].browse(ids[0]).exists()
    assert not env["ya.production.planning"].browse(ids[1]).exists()
    print("BD_PP1_DEV_ROLLBACK_PASS")
