#!/usr/bin/env bash
# Production report only; require live store and inventory reporting baseline.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Explicit --apply required"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong DEV host"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repository"
BASE=eb54fba06b461c2d8c9e52adbe66d0be2a3c51b0
CANDIDATE=c8a3b4d865ad37eec3033ca57311223494a139a3
DB=erp-yussyakmal-mrp-test-RO_SO
ADDON=ya_capacity_reporting
ACTIVE=/opt/odoo19/custom-addons
CONF=/etc/odoo19.conf
PY=/opt/odoo19/venv/bin/python3
BIN=/opt/odoo19/odoo/odoo-bin
git merge-base --is-ancestor "$CANDIDATE" HEAD || fail "Candidate missing"
git diff --quiet "$CANDIDATE" HEAD -- "addons/$ADDON" || fail "Candidate changed"
sudo -v
sudo systemctl is-active --quiet odoo19 || fail "Service inactive"
sudo -u odoo19 test -r "$CONF" && sudo -u odoo19 test -x "$PY" && sudo -u odoo19 test -r "$BIN" || fail "Runtime missing"
for module in ya_sale_production_capacity ya_workflow_navigation ya_packing_store_delivery ya_mo_component_consumption ya_mo_scrap_navigation; do
    state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$module'")"
    [[ "$state" == installed ]] || fail "Required dependency absent: $module"
done
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
[[ "$state" == installed ]] || fail "Reporting not installed"
pending="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT name FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')")"
[[ -z "$pending" ]] || fail "Other pending module operations: $pending"
CONFIGURED="$(sudo "$PY" - "$CONF" <<'PY'
import configparser,sys
c=configparser.RawConfigParser(strict=False)
assert c.read(sys.argv[1])
print(c.get("options","addons_path"))
PY
)"
IFS=',' read -ra ROOTS <<< "$CONFIGURED"
found=0
for root in "${ROOTS[@]}"; do
    root="$(echo "$root" | xargs)"
    [[ "$root" != "$ACTIVE" ]] || found=$((found+1))
    if [[ "$root" != "$ACTIVE" ]] && sudo test -e "$root/$ADDON"; then
        fail "Duplicate report addon directory: $root/$ADDON"
    fi
done
[[ "$found" == 1 ]] || fail "Configured active addon path not unique"
# Protected source: last deployed six-file label candidate must be unchanged.
for rel in ya_finished_packing_transfer/models/finished_packing.py ya_packing_store_delivery/models/store_delivery.py ya_sale_production_capacity/models/final_packing_delivery_bridge.py ya_sale_production_capacity/models/finished_packing_integration.py ya_sale_production_capacity/models/mo2_finished_goods_wave.py ya_sale_production_capacity/models/mo_scrap_guard.py; do
    git show "588956c82480f68794ce1794543a70949d2bdd8c:addons/$rel" | sudo cmp -s - "$ACTIVE/$rel" || fail "Protected live source drift: $rel"
done
version="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT latest_version FROM ir_module_module WHERE name='$ADDON'")"
[[ "$version" == 19.0.1.0.4 ]] || fail "Reporting baseline 19.0.1.0.4 not verified: $version"
mapfile -t BASE_FILES < <(git ls-tree -r --name-only "$BASE" "addons/$ADDON" | sed "s|^addons/$ADDON/||")
[[ "${#BASE_FILES[@]}" -gt 0 ]] || fail "Missing baseline file list"
FILES=("${BASE_FILES[@]}")
for file in "${FILES[@]}"; do
    sudo test -f "$ACTIVE/$ADDON/$file" && ! sudo test -L "$ACTIVE/$ADDON/$file" || fail "Missing live file: $file"
    git show "$BASE:addons/$ADDON/$file" | sudo cmp -s - "$ACTIVE/$ADDON/$file" || fail "Live report source differs: $file"
done
for file in models/production_source.py models/production_report.py views/production_report_views.xml; do
    sudo test ! -e "$ACTIVE/$ADDON/$file" || fail "Unexpected existing production file: $file"
done
PROTECTED=(models/store_receipt_report.py models/integrated_ro_source.py views/store_receipt_report_views.xml models/inventory_source.py models/inventory_report.py views/inventory_report_views.xml)
for file in "${PROTECTED[@]}"; do
    git diff --quiet "$BASE" "$CANDIDATE" -- "addons/$ADDON/$file" || fail "Existing report candidate changed: $file"
done
echo LIVE_STORE_INVENTORY_BASELINE_BYTES_AND_VERSION_PASS
STAGE="$(mktemp -d /tmp/ya-production-report-pivot.XXXXXXXX)"
PHASE=preflight
BACKUP=""
cleanup(){
    rc=$?
    trap - EXIT
    rm -rf -- "$STAGE"
    if (( rc )); then
        echo "STOP_REPORT_INSTALL_PHASE: $PHASE BACKUP: $BACKUP" >&2
        case "$PHASE" in
            backup) sudo systemctl start odoo19 || true ;;
            qa) sudo systemctl start odoo19 || true
                echo "Report installed but QA not PASS. Do not use new report until investigated." ;;
            install) echo "Installation interrupted. Preserve backup; inspect module state before retry." >&2 ;;
        esac
    fi
    exit "$rc"
}
trap cleanup EXIT
mkdir "$STAGE/$ADDON"
git archive "$CANDIDATE" "addons/$ADDON" | tar -x -C "$STAGE/$ADDON" --strip-components=2
sudo "$PY" - "$STAGE/$ADDON" <<'PY'
from pathlib import Path
from lxml import etree
import ast,sys
p=Path(sys.argv[1])
for f in p.rglob("*.py"):
    compile(f.read_bytes(),str(f),"exec")
for f in p.rglob("*.xml"):
    etree.parse(str(f))
manifest=ast.literal_eval((p/"__manifest__.py").read_text())
assert manifest["depends"]==["ya_workflow_navigation","ya_sale_production_capacity","ya_packing_store_delivery"]
assert not manifest["auto_install"]
print("REPORT_STATIC_PREFLIGHT_PASS")
PY
BACKUP="$(mktemp -d "$HOME/backup-fase2-production-report-pivot.XXXXXXXX")"
echo "BACKUP: $BACKUP"
PHASE=backup
sudo systemctl stop odoo19
sudo -u postgres pg_dump -Fc "$DB" > "$BACKUP/RO_SO.dump"
pg_restore -l "$BACKUP/RO_SO.dump" > "$BACKUP/RO_SO-toc.txt"
echo DB_BACKUP_LISTABLE_PASS
PHASE=install
sudo cp -a "$ACTIVE/$ADDON" "$BACKUP/"
FILES=(__manifest__.py models/__init__.py security/ir.model.access.csv security/report_rules.xml models/production_source.py models/production_report.py views/production_report_views.xml)
for file in "${FILES[@]}"; do
    sudo cp "$STAGE/$ADDON/$file" "$ACTIVE/$ADDON/$file"
    sudo chown odoo19:odoo19 "$ACTIVE/$ADDON/$file"
    sudo chmod 0644 "$ACTIVE/$ADDON/$file"
    sudo cmp -s "$STAGE/$ADDON/$file" "$ACTIVE/$ADDON/$file" || fail "Copy failed: $file"
done
sudo -u odoo19 "$PY" "$BIN" -c "$CONF" -d "$DB" -u "$ADDON" --stop-after-init --no-http --max-cron-threads=0
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
[[ "$state" == installed ]] || fail "Report addon not installed"
echo DEV_PRODUCTION_REPORT_UPGRADE_PASS
PHASE=qa
sudo -u odoo19 "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
from collections import Counter
from math import isclose
from lxml import etree
from odoo.exceptions import AccessError
from odoo.addons.ya_capacity_reporting.models.production_report import _TOKEN
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.cr.rollback()
env.invalidate_all(flush=False)
env.cr.execute("SET TRANSACTION READ WRITE")
created=[]
try:
    operator=env["res.users"].sudo().browse(2).exists()
    assert operator and operator.active and operator.with_user(operator).has_group("ya_store_ro.group_ya_packing_admin")
    company=operator.company_id
    Report=env["ya.production.output.report"].with_user(operator).with_context(
        allowed_company_ids=[company.id]).with_company(company).sudo(False)
    assert not Report.env.su
    action=Report.action_open_report()
    assert action["view_mode"]=="list,pivot" and [kind for _,kind in action["views"]]==["list","pivot"]
    domain=action["domain"]
    created=list(domain[0][2])
    rows=Report.search(domain)
    assert len(rows)==len(created)>0 and len(rows)==len(rows.mo_id)
    print("LIVE_PRODUCTION_REPORT_ROWS:",len(rows),dict(Counter(rows.mapped("report_status"))))
    sample=rows.filtered(lambda r:r.mo_id.name=="ASN/MO/00122").ensure_one()
    assert (sample.qty_plan,sample.qty_actual,sample.delta_yield,sample.qty_scrap,sample.qty_net,sample.qty_received)==(250,250,0,1,249,249)
    assert sample.delivery_date_label=="2026-Dec-20" and sample.warehouse_id.code=="ASN"
    assert sample.action_open_mo()["res_id"]==sample.mo_id.id
    assert sample.action_open_transfer()["res_id"]==sample.picking_id.id
    assert sample.scrap_ids and sample.action_open_scraps()["domain"]==[("id","in",sample.scrap_ids.ids)]
    pending=rows.filtered(lambda r:r.mo_id.name=="ASN/MO/00124").ensure_one()
    assert pending.net_known and pending.qty_net==249 and not pending.receipt_known and pending.report_status=="BELUM_PACKING"
    print("LIVE_PRODUCTION_SAMPLE_AND_DRILLDOWN_PASS")
    flags=Report._ya_pivot_known
    specs=[name+":sum" for name in flags]
    assert all(Report._fields[name].aggregator=="sum" for name in flags)
    sets=[[],["product_id"],["warehouse_id"],["product_id","warehouse_id"],["stage"]]
    for interval in ("day","week","month"):
        sets.extend([["delivery_date:"+interval],
            ["product_id","warehouse_id","delivery_date:"+interval],
            ["product_id","warehouse_id","stage","delivery_date:"+interval]])
    def verify_groups(base_domain, groupings):
        actual=Report.formatted_read_grouping_sets(base_domain,groupings,specs)
        mixed=unknown=zeros=valid=0
        for grouping,result in zip(groupings,actual):
            for group in result:
                subset=Report.search(list(base_domain)+group["__extra_domain"])
                same=(len(subset.product_id)==len(subset.uom_id)==len(subset.company_id)==1)
                for name,known in flags.items():
                    key=name+":sum"
                    if not subset or not same:
                        assert key not in group,(grouping,key,group)
                        mixed+=bool(subset)
                    elif not all(all(r[f] for f in known) for r in subset):
                        assert key not in group,(grouping,key,group)
                        unknown+=1
                    else:
                        expected=sum(subset.mapped(name))
                        assert key in group and isclose(group[key],expected,rel_tol=1e-10,abs_tol=1e-7),(grouping,key,group,expected)
                        valid+=1
                        zeros+=expected==0
        return mixed,unknown,zeros,valid
    mixed,unknown,zeros,valid=verify_groups(domain,sets)
    assert mixed>0 and unknown>0 and zeros>0 and valid>0
    print("PRODUCTION_PIVOT_DAY_WEEK_MONTH_KITCHEN_SKU_PASS:",valid)
    print("PRODUCTION_PIVOT_MIXED_SKU_SUPPRESSED_PASS:",mixed)
    print("PRODUCTION_PIVOT_UNKNOWN_RECEIPT_BLANK_PASS:",unknown)
    print("PRODUCTION_PIVOT_CONFIRMED_ZERO_PASS:",zeros)
    # Report-only synthetic fixtures; no operational MO/Scrap/transfer changes.
    common=dict(company_id=company.id,batch_id=sample.batch_id.id,
        delivery_date=sample.delivery_date,slot=sample.slot,stage="mo1",
        warehouse_id=sample.warehouse_id.id,product_id=sample.product_id.id,
        uom_id=sample.uom_id.id,mo_id=sample.mo_id.id,qty_plan=100,
        picking_id=False,scrap_ids=[(6,0,[])])
    cases=[
        dict(common,qty_actual=0,delta_yield=0,qty_scrap=0,qty_net=0,qty_received=0,
            actual_known=False,net_known=False,receipt_known=False,report_status="BELUM_PRODUKSI"),
        dict(common,qty_actual=90,delta_yield=-10,qty_scrap=0,qty_net=0,qty_received=0,
            actual_known=True,net_known=False,receipt_known=False,report_status="REVIEW_SCRAP"),
        dict(common,qty_actual=90,delta_yield=-10,qty_scrap=90,qty_net=0,qty_received=0,
            actual_known=True,net_known=True,receipt_known=True,report_status="NETTO_NOL")]
    fixture=Report.with_context(_ya_production_report_token=_TOKEN).create(cases)
    created+=fixture.ids
    a,b,c=fixture
    fd=[("id","in",fixture.ids)]
    assert verify_groups(fd,sets)[1]>0
    def group_for(records):
        return Report.formatted_read_grouping_sets([("id","in",records.ids)],[[]],specs)[0][0]
    g=group_for(fixture)
    assert g["qty_plan:sum"]==300 and all(k+":sum" not in g for k in flags if k!="qty_plan")
    g=group_for(b|c)
    assert g["qty_actual:sum"]==180 and g["delta_yield:sum"]==-20
    assert all(k+":sum" not in g for k in ("qty_scrap","qty_net","qty_received"))
    g=group_for(c)
    assert g["qty_actual:sum"]==90 and g["delta_yield:sum"]==-10
    assert g["qty_scrap:sum"]==90 and g["qty_net:sum"]==g["qty_received:sum"]==0
    print("REPORT_ONLY_UNDER_YIELD_PENDING_DRAFT_SCRAP_ZERO_NET_AGGREGATION_PASS")
    view=env.ref("ya_capacity_reporting.view_production_output_report_pivot")
    arch=etree.fromstring(view.arch_db.encode())
    assert arch.xpath("./field[@name='delivery_date'][@interval='month']")
    assert arch.xpath("./field[@name='product_id'][@type='row']")
    assert arch.xpath("./field[@name='warehouse_id'][@type='row']")
    assert {x.get("name") for x in arch.xpath("./field[@type='measure']")}==set(flags)
    print("PRODUCTION_NATIVE_PIVOT_ARCH_PASS")
    try:
        sample.write({"qty_plan":999})
    except AccessError:
        print("PRODUCTION_REPORT_EDIT_BLOCKED_PASS")
    else:
        raise AssertionError("Report accepted manual edit")
    try:
        Report.create([cases[0]])
    except AccessError:
        print("PRODUCTION_REPORT_MANUAL_CREATE_BLOCKED_PASS")
    else:
        raise AssertionError("Report accepted manual create")
    for action_xml,menu_xml in (
        ("action_store_receipt_difference","menu_store_receipt_difference"),
        ("action_inventory_material_report","menu_inventory_material_report"),
        ("action_production_output_report","menu_production_output_report")):
        assert env.ref("ya_capacity_reporting."+action_xml).view_mode=="list,pivot"
        assert env.ref("ya_capacity_reporting."+menu_xml).parent_id==env.ref("ya_capacity_reporting.menu_ya_reporting")
    print("STORE_INVENTORY_REPORT_NAVIGATION_PRESERVED_PASS")
finally:
    env.cr.rollback()
    env.invalidate_all(flush=False)
    with env.registry.cursor() as cr:
        cr.execute("SET TRANSACTION READ ONLY")
        cr.execute("SELECT count(*) FROM ya_production_output_report WHERE id=ANY(%s)",[created])
        assert cr.fetchone()[0]==0
    print("PRODUCTION_REPORT_QA_ROWS_ROLLED_BACK")
print("DEV_PRODUCTION_REPORT_PIVOT_ROLLBACK_QA_PASS")
PY
for file in "${PROTECTED[@]}"; do
    git show "$BASE:addons/$ADDON/$file" | sudo cmp -s - "$ACTIVE/$ADDON/$file" || fail "Existing report source drift after upgrade: $file"
done
sudo systemctl start odoo19
sudo systemctl is-active --quiet odoo19
PHASE=done
echo DEV_PRODUCTION_REPORT_PIVOT_PASS
echo ODOO19_SERVICE_ACTIVE
echo "ONLY_REPORT_ADDON_UPGRADE; BUSINESS_TRANSACTION_WRITES: NONE"
echo "GUI: PENDING"
echo "NATIVE_UNDER_YIELD_PENDING_MO_DRAFT_SCRAP_ZERO_NET_PCK_LOSS_SOURCE_CASES: NOT YET VERIFIED IN REPORT"
