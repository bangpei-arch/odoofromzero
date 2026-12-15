import base64
import secrets
from odoo import api, fields, models
from odoo.exceptions import UserError
from .codec import link, png

ADMIN = "ya_store_ro.group_ya_packing_admin"
_SUBMIT = object()


def eligible(picking):
    return (picking.state in ("assigned","done") and picking.env["ya.final.packing.distribution"].sudo().search_count(
        [("customer_ids","in",picking.ids),("release_id.company_id","=",picking.company_id.id)]) == 1)


class Picking(models.Model):
    _inherit = "stock.picking"

    ya_can_print_pod = fields.Boolean(compute="_can_print_pod",groups=ADMIN)

    @api.depends("state","company_id")
    def _can_print_pod(self):
        for p in self:
            p.ya_can_print_pod = bool(p.id and p.company_id == self.env.company and eligible(p))

    def _qr_admin_check(self):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group(ADMIN) or self.company_id!=self.env.company or not eligible(self):
            raise UserError("Pilih DO Customer yang berstatus Ready atau Done di perusahaan aktif.")

    def action_prepare_customer_qr(self):
        self._qr_admin_check()
        ticket = self.env["ya.pod.ticket"].search([("picking_id","=",self.id)], limit=1)
        return dict(type="ir.actions.act_window",res_model="ya.pod.prepare",view_mode="form",
                    target="new",name="Cetak DO Customer dengan QR",
                    context={"default_picking_id":self.id,"default_driver_id":ticket.driver_id.id or False})

    def _check_customer_delivery(self):
        # Only the authenticated, server-side upload may submit for this single picking.
        if (self.env.su and self.env.context.get("_ya_submit") is _SUBMIT
                and self.ids == [self.env.context.get("_ya_submission_picking")]
                and self.state=="done" and self.company_id==self.env.company and eligible(self)):
            return
        return super()._check_customer_delivery()


class Prepare(models.TransientModel):
    _name = "ya.pod.prepare"
    _description = "Cetak DO dengan QR"

    picking_id = fields.Many2one("stock.picking",required=True)
    driver_id = fields.Many2one("res.users",required=True)

    def action_print(self):
        self.ensure_one()
        p = self.picking_id
        p._qr_admin_check()
        driver = self.driver_id
        if not driver.active or driver.share or p.company_id not in driver.sudo().company_ids:
            raise UserError("Pilih akun internal driver yang aktif di perusahaan ini.")
        self.env.cr.execute("SELECT id FROM stock_picking WHERE id=%s FOR UPDATE",(p.id,))
        Ticket = self.env["ya.pod.ticket"].sudo()
        ticket = Ticket.search([("picking_id","=",p.id)],limit=1)
        if not ticket or ticket.driver_id != driver:
            if p.ya_pod_ids:
                raise UserError("Bukti sudah ada. Gunakan Periksa POD untuk melihatnya.")
            vals = dict(driver_id=driver.id,token=secrets.token_urlsafe(32))
            if ticket:
                ticket.write(vals)
            else:
                ticket = Ticket.create(dict(vals,picking_id=p.id))
        ticket._url()
        return self.env.ref("ya_pod_qr.do_qr").report_action(ticket.with_env(self.env))


class Ticket(models.Model):
    _name = "ya.pod.ticket"
    _description = "Penugasan QR DO Customer"
    _rec_name = "picking_id"

    picking_id = fields.Many2one("stock.picking",required=True,ondelete="restrict")
    driver_id = fields.Many2one("res.users",required=True,ondelete="restrict")
    token = fields.Char(required=True,copy=False,groups="base.group_system")
    _one = models.Constraint("UNIQUE(picking_id)","QR sudah ada pada DO ini.")
    _unique = models.Constraint("UNIQUE(token)","Kode QR sudah digunakan.")

    def _url(self):
        self.ensure_one()
        params = self.env["ir.config_parameter"].sudo()
        base = params.get_param("ya.pod.base_url") or params.get_param("web.base.url")
        try:
            return link(base, self.env.cr.dbname, self.sudo().token)
        except ValueError as exc:
            raise UserError(str(exc)) from exc

    def _qr_src(self):
        self.ensure_one()
        self.check_access("read")
        self.picking_id._qr_admin_check()
        return "data:image/png;base64," + base64.b64encode(png(self._url())).decode()

    def _submit_photo(self,receiver,data):
        self.ensure_one()
        self.env.cr.execute("SELECT id FROM ya_pod_ticket WHERE id=%s FOR UPDATE",(self.id,))
        self.invalidate_recordset()
        p = self.picking_id
        if (self.driver_id.id != self.env.uid or self.env.user.share
                or p.company_id not in self.env.user.company_ids or not eligible(p) or p.state!="done"):
            raise UserError("DO belum siap atau penugasan driver sudah berubah.")
        if p.ya_pod_ids:
            raise UserError("Bukti sudah diterima.")
        proof = self.env["ya.delivery.proof"].sudo().with_company(p.company_id).with_context(
            _ya_submit=_SUBMIT,_ya_submission_picking=p.id)
        return proof.create(dict(picking_id=p.id,receiver=receiver,photo=base64.b64encode(data)))
