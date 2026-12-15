#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || $1 != --apply || $(hostname -s) != erp-19632 || $(id -u) != 0 ]]; then
    printf '%s\n' 'Run as root on erp-19632: bash apply_uat02_design_b_ya.sh --apply' >&2
    exit 2
fi

service=odoo-uat02.service
stage=/opt/odoo-uat02/extra-addons
dropin_dir=/etc/systemd/system/odoo-uat02.service.d
dropin=$dropin_dir/design-b-uat02.conf
launch=$(systemctl show "$service" -p ExecStart --value)
if [[ $launch != *'/opt/odoo-uat02/odoo/odoo-bin'* || $launch != *'-d uat-02'* ]] ||
   ! systemctl is-active --quiet "$service" || [[ -e $dropin ]]; then
    printf '%s\n' 'STOP: expected an active dedicated uat-02 service without this patch.' >&2
    exit 2
fi

cd "$stage"
sha256sum -c --strict <<'BEFORE'
6f420ff8909b06b99b279928378522fd27954d5a1fdf2bed1ee4e01cad689c44  ya_sale_production_capacity/models/capacity_booking.py
dd39a1819798a01c57ffd5c801af6cee90d3806f92f789984ef6de2b21cf8c10  ya_sale_production_capacity/models/capacity_reservation.py
654bb64a5a0cbb1b98839223af2d81baeab9a286c0e074cd67bfa26568eea5ef  ya_sale_production_capacity/models/consolidation_timer_queue.py
c68110f4a47c58be11eb9e2ba4e6094e3edf6a758ed45033ef47102e36cc090c  ya_sale_production_capacity/models/mo2_finished_goods_wave.py
e16c132e697becbcac0001a1bf0a89029b336c6089a6ba2838a4533bb3f85de1  ya_sale_production_capacity/models/mo2_release.py
161af8622afbfc320743785303b8e5557d7967303e38a98f4cbad9239490dc78  ya_sale_production_capacity/models/planning_revision.py
a0771c2f2dd155a1198040f10aa95c17f44e1ddcab99ca0ebed0bd302fb2c7d5  ya_sale_production_capacity/models/pp1_native_sources.py
819de6ceda6eab8674b124349a24763a0d18afeefff7026579d22ef70a3db772  ya_sale_production_capacity/models/sale_order.py
6c90ddba9d7454ef4da34738720ecdb4ee2714d34a19af8463dea6909656fa0a  ya_store_ro/models/packing_lock.py
BEFORE

work=$(mktemp -d /root/uat02-design-b-backup.XXXXXXXX)
armed=0
rollback() {
    local rc=$?
    if (( rc != 0 && armed )); then
        cp -a "$work/source/." "$stage/"
        rm -f -- "$dropin"
        systemctl daemon-reload
        systemctl restart "$service"
        printf 'UAT02_DESIGN_B_ROLLED_BACK=%s\n' "$work" >&2
    fi
}
trap rollback EXIT

mkdir "$work/source"
cp -a --parents \
    ya_sale_production_capacity/models/capacity_booking.py \
    ya_sale_production_capacity/models/capacity_reservation.py \
    ya_sale_production_capacity/models/consolidation_timer_queue.py \
    ya_sale_production_capacity/models/mo2_finished_goods_wave.py \
    ya_sale_production_capacity/models/mo2_release.py \
    ya_sale_production_capacity/models/planning_revision.py \
    ya_sale_production_capacity/models/pp1_native_sources.py \
    ya_sale_production_capacity/models/sale_order.py \
    ya_store_ro/models/packing_lock.py \
    "$work/source/"

cat > "$work/changes.patch" <<'PATCH'
--- a/ya_sale_production_capacity/models/capacity_booking.py
+++ b/ya_sale_production_capacity/models/capacity_booking.py
@@ -9,12 +9,11 @@
 from odoo import fields, models, _
 from odoo.exceptions import UserError
 
-from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
+from odoo.addons.ya_store_ro.models.packing_lock import DESIGN_B_DB as CLONE_DB, lock_ro_slot
 
 from .confirm_capacity_math import CapacityDecisionError, check_so_capacity
 from .consolidation_cutoff_gate import current_clock
 
-CLONE_DB = "erp-yussyakmal-mrp-test-RO_SO"
 
 
 class SaleOrderYACapacityBooking(models.Model):
--- a/ya_sale_production_capacity/models/capacity_reservation.py
+++ b/ya_sale_production_capacity/models/capacity_reservation.py
@@ -7,7 +7,7 @@
 from odoo import api, fields, models, _
 from odoo.exceptions import UserError, ValidationError
 
-CLONE_DB = "erp-yussyakmal-mrp-test-RO_SO"
+from odoo.addons.ya_store_ro.models.packing_lock import DESIGN_B_DB as CLONE_DB
 
 
 class YaSaleCapacityReservation(models.Model):
--- a/ya_sale_production_capacity/models/consolidation_timer_queue.py
+++ b/ya_sale_production_capacity/models/consolidation_timer_queue.py
@@ -58,8 +58,10 @@
     def action_refresh_queue(self):
         # List object buttons pass record IDs; server actions call an empty recordset.
         # Both entrypoints refresh the same global queue, irrespective of selection.
-        if self.env.cr.dbname!=DB or not self.env.user.has_group(GROUP):
-            raise UserError(_("Hanya Packing Admin di clone RO_SO."))
+        if self.env.cr.dbname != DB:
+            raise UserError(_("Antrean P1/P2 hanya tersedia di database Design B yang aktif."))
+        if not self.env.user.has_group(GROUP):
+            raise UserError(_("Hanya Packing Admin yang dapat membuka antrean P1/P2."))
         self._refresh_demand_queue()
         return self.env.ref("ya_sale_production_capacity.action_ya_consolidation_timer_queue").read()[0]
 
@@ -164,8 +166,10 @@
 
     def action_open_review(self):
         self.ensure_one()
-        if self.env.cr.dbname!=DB or not self.env.user.has_group(GROUP):
-            raise UserError(_("Hanya Packing Admin di clone RO_SO."))
+        if self.env.cr.dbname != DB:
+            raise UserError(_("Antrean P1/P2 hanya tersedia di database Design B yang aktif."))
+        if not self.env.user.has_group(GROUP):
+            raise UserError(_("Hanya Packing Admin yang dapat membuka antrean P1/P2."))
         self.check_access("read")
         # Reconcile live status under the same slot fence before navigating.
         self._prepare_slot(self.delivery_date,self.slot)
--- a/ya_sale_production_capacity/models/mo2_finished_goods_wave.py
+++ b/ya_sale_production_capacity/models/mo2_finished_goods_wave.py
@@ -12,7 +12,7 @@
 from odoo.exceptions import UserError
 from odoo.tools import float_compare
 
-from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
+from odoo.addons.ya_store_ro.models.packing_lock import DESIGN_B_DB as CLONE_DB, lock_ro_slot
 
 from .mo2_finished_goods_rules import (
     Mo2FinishedGoodsError, plan_mo2_finished_goods_handoff,
@@ -21,7 +21,6 @@
 from .mo_scrap_native_source import read_mo_scrap_proof, read_kitchen_scrap_entitlement
 from .pp1_native_sources import PP1SourceError
 
-CLONE_DB = "erp-yussyakmal-mrp-test-RO_SO"
 
 
 class YaMo2FinishedGoodsPicking(models.Model):
--- a/ya_sale_production_capacity/models/mo2_release.py
+++ b/ya_sale_production_capacity/models/mo2_release.py
@@ -15,11 +15,10 @@
 from odoo import api, fields, models, _
 from odoo.exceptions import UserError
 
-from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
+from odoo.addons.ya_store_ro.models.packing_lock import DESIGN_B_DB as CLONE_DB, lock_ro_slot
 
 from .mo2_priority_rules import calculate_mo2_release, Mo2PriorityError
 
-CLONE_DB = "erp-yussyakmal-mrp-test-RO_SO"
 _INTERNAL_CONTEXT = "ya_mo2_finalization_locked"
 
 
--- a/ya_sale_production_capacity/models/planning_revision.py
+++ b/ya_sale_production_capacity/models/planning_revision.py
@@ -1,9 +1,8 @@
 from odoo import api, fields, models, _
 from odoo.exceptions import UserError
-from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
+from odoo.addons.ya_store_ro.models.packing_lock import DESIGN_B_DB as CLONE_DB, lock_ro_slot
 from .planning_revision_rules import validate_revision
 
-CLONE_DB = "erp-yussyakmal-mrp-test-RO_SO"
 _TOKEN = object()
 
 
--- a/ya_sale_production_capacity/models/pp1_native_sources.py
+++ b/ya_sale_production_capacity/models/pp1_native_sources.py
@@ -6,9 +6,8 @@
 """
 from collections import defaultdict
 from odoo import fields
+from odoo.addons.ya_store_ro.models.packing_lock import DESIGN_B_DB as DB
 from .pp1_design_b_rules import plan_pp1
-
-DB = "erp-yussyakmal-mrp-test-RO_SO"
 
 class PP1SourceError(ValueError):
     pass
--- a/ya_sale_production_capacity/models/sale_order.py
+++ b/ya_sale_production_capacity/models/sale_order.py
@@ -6,6 +6,7 @@
 from odoo import api, fields, models, _
 from odoo.exceptions import UserError
 from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
+from odoo.addons.ya_store_ro.models.packing_lock import DESIGN_B_DB
 
 
 class SaleOrder(models.Model):
@@ -142,7 +143,7 @@
         PCK shipment must be created and linked by Packing later.
         """
         self.ensure_one()
-        if self.env.cr.dbname != 'erp-yussyakmal-mrp-test-RO_SO':
+        if self.env.cr.dbname != DESIGN_B_DB:
             raise UserError(_('YA Confirm integration may run only on the RO_SO clone.'))
         if not self.ya_is_capacity_so or self.state not in ('draft', 'sent'):
             raise UserError(_('Expected one YA Draft/Sent quotation.'))
--- a/ya_store_ro/models/packing_lock.py
+++ b/ya_store_ro/models/packing_lock.py
@@ -6,8 +6,11 @@
 The caller must retry the WHOLE transaction, never just a savepoint.
 """
 from datetime import date
+import os
 
-CLONE_DB = "erp-yussyakmal-mrp-test-RO_SO"
+# The dedicated UAT service opts in at process startup. Other workers keep RO_SO.
+DESIGN_B_DB = "uat-02" if os.environ.get("YA_DESIGN_B_UAT02") == "1" else "erp-yussyakmal-mrp-test-RO_SO"
+CLONE_DB = DESIGN_B_DB
 
 
 def lock_ro_slot(cr, delivery_date, slot):
PATCH
patch --batch --forward --fuzz=0 --dry-run -p1 < "$work/changes.patch"
armed=1
patch --batch --forward --fuzz=0 -p1 < "$work/changes.patch"

sha256sum -c --strict <<'AFTER'
b26d33b012b8feef156b321cb215c11cde6ab5913672f6baf56d09dae569032c  ya_sale_production_capacity/models/capacity_booking.py
d5a64a4e9ebc8f2e639520b2b1c71c32c408d107304b8c768e70338c756026a7  ya_sale_production_capacity/models/capacity_reservation.py
42a11be4a26a93452e709643fc518cdbe4b229f89414c91202064fb0b612ab24  ya_sale_production_capacity/models/consolidation_timer_queue.py
d8248862e3ee98c64e1daca980ef2d5297f092f60898c14dd6f70eefbf83fac3  ya_sale_production_capacity/models/mo2_finished_goods_wave.py
f7c94d689b411e7e46ae776f5d20fd46c4e92412c5efa6231f33d5e83a7e1201  ya_sale_production_capacity/models/mo2_release.py
50bb3f81ec0ff9831a420d81e7996c362d8219d811d909a62433de48fce3974f  ya_sale_production_capacity/models/planning_revision.py
f83ece0af32680dbc385ec3698e843a03974b62c892c826eb754c33909b07e06  ya_sale_production_capacity/models/pp1_native_sources.py
79894f71a61badac2be58e48affdc68c235af760adea2ea73823741445b07e84  ya_sale_production_capacity/models/sale_order.py
d4a17eb70e9a16cad5cb90892276b0b6ea069d706a5f67e64f560f8df9679559  ya_store_ro/models/packing_lock.py
AFTER
install -d -m 0755 "$dropin_dir"
cat > "$dropin" <<'UNIT'
[Service]
Environment=YA_DESIGN_B_UAT02=1
UNIT
systemctl daemon-reload
systemctl restart "$service"
status=$(curl -sS --retry 12 --retry-connrefused --retry-delay 1 --max-time 10 \
    -o /dev/null -w '%{http_code}' 'http://127.0.0.1:8079/web/login?db=uat-02')
[[ $status == 200 ]]
systemctl is-active --quiet "$service"
armed=0
printf 'UAT02_DESIGN_B_ENABLED HTTP=%s BACKUP=%s\n' "$status" "$work"
