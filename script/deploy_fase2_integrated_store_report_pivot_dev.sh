#!/usr/bin/env bash
# Upgrade only isolated reporting addon: integrated store list + native guarded pivot.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Explicit --apply required"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong DEV host"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repository"
BASE=9019d7361f5eea6ff3897dc2d1b7bea583330150
CANDIDATE=2c9c27ccf385c312a639e84da02a50af54bfd262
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
FILES=(__manifest__.py models/store_receipt_report.py views/store_receipt_report_views.xml)
for file in "${FILES[@]}"; do
    sudo test -f "$ACTIVE/$ADDON/$file" && ! sudo test -L "$ACTIVE/$ADDON/$file" || fail "Missing live file: $file"
    git show "$BASE:addons/$ADDON/$file" | sudo cmp -s - "$ACTIVE/$ADDON/$file" || fail "Live report source differs: $file"
done
sudo test ! -e "$ACTIVE/$ADDON/models/integrated_ro_source.py" || fail "Unexpected existing integrated reader; inspect first"
STAGE="$(mktemp -d /tmp/ya-store-report-pivot.XXXXXXXX)"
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
BACKUP="$(mktemp -d "$HOME/backup-fase2-store-report-pivot.XXXXXXXX")"
echo "BACKUP: $BACKUP"
PHASE=backup
sudo systemctl stop odoo19
sudo -u postgres pg_dump -Fc "$DB" > "$BACKUP/RO_SO.dump"
pg_restore -l "$BACKUP/RO_SO.dump" > "$BACKUP/RO_SO-toc.txt"
echo DB_BACKUP_LISTABLE_PASS
PHASE=install
sudo cp -a "$ACTIVE/$ADDON" "$BACKUP/"
FILES+=(models/integrated_ro_source.py)
for file in "${FILES[@]}"; do
    sudo cp "$STAGE/$ADDON/$file" "$ACTIVE/$ADDON/$file"
    sudo chown odoo19:odoo19 "$ACTIVE/$ADDON/$file"
    sudo chmod 0644 "$ACTIVE/$ADDON/$file"
    sudo cmp -s "$STAGE/$ADDON/$file" "$ACTIVE/$ADDON/$file" || fail "Copy failed: $file"
done
sudo -u odoo19 "$PY" "$BIN" -c "$CONF" -d "$DB" -u "$ADDON" --stop-after-init --no-http --max-cron-threads=0
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
[[ "$state" == installed ]] || fail "Report addon not installed"
echo DEV_INTEGRATED_STORE_REPORT_UPGRADE_PASS
PHASE=qa
sudo -u odoo19 "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
from lxml import etree
from collections import Counter
from odoo.exceptions import AccessError
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.cr.rollback()
env.invalidate_all(flush=False)
env.cr.execute("SET TRANSACTION READ WRITE")
created=[]
try:
    operator=env["res.users"].sudo().browse(2).exists()
    assert operator and operator.active and operator.with_user(operator).has_group("ya_store_ro.group_ya_packing_admin")
    company=operator.company_id
    Report=env["ya.store.receipt.difference"].with_user(operator).with_context(
        allowed_company_ids=[company.id]).with_company(company).sudo(False)
    assert not Report.env.su
    action=Report.action_open_report()
    assert action["view_mode"]=="list,pivot", action
    assert [kind for _,kind in action["views"]]==["list","pivot"],action["views"]
    domain=action["domain"]
    created=list(domain[0][2])
    rows=Report.search(domain)
    assert len(rows)==len(created) and len(rows)>0
    keys={(r.delivery_date,r.slot,r.store_id.id,r.product_id.id) for r in rows}
    assert len(keys)==len(rows)
    print("LIVE_INTEGRATED_REPORT_ROWS:",len(rows),dict(Counter(rows.mapped("report_status"))))
    sample=rows.filtered(lambda r:r.dispatch_id.name=="PCK/OUT/00064" and r.product_id.default_code=="12379").ensure_one()
    assert (sample.qty_ro,sample.qty_sent,sample.qty_received,sample.delta_ro,sample.delta_distribution)==(10,40,30,30,-10)
    assert sample.delivery_date_label=="2026-Dec-20" and sample.receipt_id.name=="T_KD/IN/00006"
    assert sample.action_open_dispatch()["res_id"]==sample.dispatch_id.id
    assert sample.action_open_receipt()["res_id"]==sample.receipt_id.id
    print("LIVE_KEDATON_DETAIL_AND_DRILLDOWN_PASS")
    old,_=Report._read_source_rows()
    new=rows.filtered(lambda r:r.sent_known and r.received_known and r.delta_distribution<0)
    assert {(r.dispatch_id.id,r.receipt_id.id,r.product_id.id,r.qty_difference) for r in new}=={
        (r["dispatch_id"],r["receipt_id"],r["product_id"],r["qty_difference"]) for r in old}
    print("RECEIPT_DISCREPANCY_FILTER_EQUIVALENT_PASS")
    flags=Report._ya_pivot_known
    specs=[name+":sum" for name in flags]
    assert all(Report._fields[name].aggregator=="sum" for name in flags)
    sets=[[],["product_id"],["store_id"],["product_id","store_id"]]
    for interval in ("day","week","month"):
        sets.extend([["delivery_date:"+interval],
            ["product_id","store_id","delivery_date:"+interval]])
    def verify_groups(base_domain, groupings):
        actual=Report.formatted_read_grouping_sets(base_domain,groupings,specs)
        mixed=unknown=zeros=valid=0
        for grouping,result in zip(groupings,actual):
            for group in result:
                subset=Report.search(list(base_domain)+group["__extra_domain"])
                if not subset:
                    assert not any(s in group for s in specs)
                    continue
                same=(len(subset.product_id)==len(subset.uom_id)==len(subset.company_id)==1)
                for name,known in flags.items():
                    key=name+":sum"
                    if not same:
                        assert key not in group,(grouping,key,group)
                        mixed+=1
                    elif not all(all(r[f] for f in known) for r in subset):
                        assert key not in group,(grouping,key,group)
                        unknown+=1
                    else:
                        expected=sum(subset.mapped(name))
                        assert key in group and group[key]==expected,(grouping,key,group,expected)
                        valid+=1
                        if expected==0:
                            zeros+=1
        return mixed,unknown,zeros,valid
    mixed,unknown,zeros,valid=verify_groups(domain,sets)
    assert mixed>0 and unknown>0 and zeros>0 and valid>0,(mixed,unknown,zeros,valid)
    print("PIVOT_DAY_WEEK_MONTH_STORE_SKU_PASS:",valid)
    print("PIVOT_MIXED_SKU_TOTAL_SUPPRESSED_PASS:",mixed)
    print("PIVOT_UNKNOWN_ACTUAL_BLANK_PASS:",unknown)
    print("PIVOT_CONFIRMED_ZERO_RETAINED_PASS:",zeros)
    final_domain=list(domain)+[("sent_known","=",True),("received_known","=",True)]
    assert verify_groups(final_domain,sets)[3]>0
    print("PIVOT_FINAL_COMPARABLE_COHORT_PASS")
    view=env.ref("ya_capacity_reporting.view_store_receipt_difference_pivot")
    arch=etree.fromstring(view.arch_db.encode())
    assert arch.xpath("./field[@name='delivery_date'][@interval='month']")
    assert arch.xpath("./field[@name='product_id'][@type='row']")
    assert arch.xpath("./field[@name='store_id'][@type='row']")
    assert {x.get("name") for x in arch.xpath("./field[@type='measure']")}==set(flags)
    etree.RelaxNG(etree.parse("/opt/odoo19/odoo/odoo/addons/base/rng/pivot_view.rng")).assertValid(arch)
    print("NATIVE_PIVOT_VIEW_SCHEMA_PASS")
    try:
        sample.write({"qty_ro":999})
    except AccessError:
        print("REPORT_EDIT_BLOCKED_PASS")
    else:
        raise AssertionError("Report accepted manual edit")
finally:
    env.cr.rollback()
    env.invalidate_all(flush=False)
    with env.registry.cursor() as cr:
        cr.execute("SET TRANSACTION READ ONLY")
        cr.execute("SELECT count(*) FROM ya_store_receipt_difference WHERE id=ANY(%s)",[created])
        assert cr.fetchone()[0]==0
    print("REPORT_QA_ROWS_ROLLED_BACK")
print("DEV_STORE_REPORT_PIVOT_ROLLBACK_QA_PASS")
PY
sudo systemctl start odoo19
sudo systemctl is-active --quiet odoo19
PHASE=done
echo DEV_INTEGRATED_STORE_REPORT_PIVOT_PASS
echo ODOO19_SERVICE_ACTIVE
echo "ONLY_REPORT_ADDON_UPGRADE; BUSINESS_TRANSACTION_WRITES: NONE"
echo "GUI: PENDING"
