"""Odoo shell on DEV only. Disposable planning and BD, no MO/stock posting."""
import base64
from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook
from odoo import fields
from odoo.exceptions import UserError
from odoo.addons.ya_sale_production_capacity.models.pp1_review_contract import read_locked_review
from odoo.addons.ya_sale_production_capacity.models.pp1_mo1_proposals import prepare_mo1_proposals


def check_bd(env):
    if env.cr.dbname != "erp-yussyakmal-mrp-test-RO_SO":
        raise RuntimeError("DEV RO_SO only")
    Model = env["ya.kitchen.buffer"]
    for view in ("view_bd_list", "view_bd_form", "view_bd_upload", "view_review_bd"):
        v = env.ref("ya_kitchen_buffer." + view)
        env[v.model].get_view(view_id=v.id, view_type=v.type)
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
    final = read_locked_review(env, day, "S1", env.company)
    assert final["digest"] != draft["digest"]
    proposals = prepare_mo1_proposals(env, day, "S1", env.company, final["digest"])["proposals"]
    assert len(proposals) == 1
    row = proposals[0]["forecast"]
    assert row["bd_requested"] == source.max_capacity + 1
    assert row["bd_included"] == source.max_capacity == proposals[0]["native_mo_vals"]["product_qty"]
    review = env["ya.consolidation.review.wizard"].create(dict(delivery_date=day, slot="S1", stage="pp1"))
    review.action_review()
    assert review.line_ids.bd_included == source.max_capacity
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
