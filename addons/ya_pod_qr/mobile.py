import hmac
import re
from psycopg2.errors import UniqueViolation
from odoo import http
from odoo.http import request
from .models import eligible
from .codec import LIMIT, prepare_photo


class DriverPage(http.Controller):

    @http.route("/ya/pod/<string:token>", type="http",auth="user",methods=["GET","POST"],csrf=True)
    def customer_pod(self,token,**kwargs):
        user = request.env.user
        if user.share or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return request.not_found()
        ticket = request.env["ya.pod.ticket"].sudo().search([
            ("token","=",token), ("driver_id","=",user.id),
            ("picking_id.company_id","in",user.company_ids.ids)],limit=1)
        if not ticket or not hmac.compare_digest(ticket.token,token) or not eligible(ticket.picking_id):
            return request.not_found()
        p=ticket.picking_id
        status = "pending" if p.state!="done" else p.ya_pod_ids[:1].state or "waiting"
        error = ""
        receiver = ""
        if request.httprequest.method=="POST" and status=="waiting":
            receiver = request.httprequest.form.get("receiver","").strip()
            upload = request.httprequest.files.get("photo")
            if not 1<=len(receiver)<=100 or not upload:
                error="Isi nama penerima dan pilih foto DO bertanda tangan."
            else:
                try:
                    data=prepare_photo(upload.stream.read(LIMIT+1))
                except ValueError as exc:
                    error=str(exc)
                else:
                    try:
                        with request.env.cr.savepoint():
                            ticket._submit_photo(receiver,data)
                    except UniqueViolation:
                        # A simultaneous submission already created the one allowed proof.
                        pass
                    return request.redirect("/ya/pod/"+token,code=303)
        response=request.render("ya_pod_qr.driver",dict(number=p.name,customer=p.partner_id.name,
                                status=status,receiver=receiver,error=error))
        response.headers["Cache-Control"]="private, no-store"
        response.headers["Referrer-Policy"]="no-referrer"
        return response
