#!/usr/bin/env bash
# Targeted view/action sync only; no module upgrade or business writes.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Use --apply"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong host"
cd "$(dirname "$0")/.."
[[ "$(git branch --show-current)" == main ]] || fail "Use main"
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repo"
REF=131c9475e12bfa28158b75d06a0c7be78bb192ad
BASE=98371e0c4780e1221b86783c96750894a2c1d17a
REL=addons/ya_mo_scrap_navigation/views/scrap_navigation_views.xml
ACTIVE=/opt/odoo19/custom-addons/ya_mo_scrap_navigation/views/scrap_navigation_views.xml
DB=erp-yussyakmal-mrp-test-RO_SO
PY=/opt/odoo19/venv/bin/python3
BIN=/opt/odoo19/odoo/odoo-bin
CONF=/etc/odoo19.conf
git merge-base --is-ancestor "$REF" origin/main || fail "Patch missing"
sudo -v
sudo systemctl is-active --quiet odoo19 || fail "Service inactive"
sudo test -f "$ACTIVE" && ! sudo test -L "$ACTIVE" || fail "Active XML missing or symlink"
STAGE="$(mktemp -d /tmp/ya-scrap-ux.XXXXXXXX)"
trap 'rm -rf -- "$STAGE"' EXIT
chmod 755 "$STAGE"
git show "$BASE:$REL" > "$STAGE/old.xml"
git show "$REF:$REL" > "$STAGE/new.xml"
chmod 644 "$STAGE/"*.xml
if ! sudo cmp -s "$STAGE/old.xml" "$ACTIVE" && ! sudo cmp -s "$STAGE/new.xml" "$ACTIVE"; then
    fail "Active XML drift"
fi
BACKUP="$(mktemp -d "$HOME/backup-scrap-navigation-ux.XXXXXXXX")"
sudo cat "$ACTIVE" > "$BACKUP/scrap_navigation_views.xml"
echo "BACKUP: $BACKUP"
sudo -u odoo19 env YA_SCRAP_UX_STAGE="$STAGE" "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
import os, socket
from pathlib import Path
from lxml import etree
assert socket.gethostname().split(".")[0]=="odoo19c"
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
assert env["ir.module.module"].sudo().search_count([("name","=","ya_mo_scrap_navigation"),("state","=","installed")])==1
stage=Path(os.environ["YA_SCRAP_UX_STAGE"])
parser=etree.XMLParser(remove_blank_text=True)
old=etree.parse(str(stage/"old.xml"),parser)
new=etree.parse(str(stage/"new.xml"),parser)
def arch(tree):
    return tree.xpath("//record[@id='view_scrap_production_list']/field[@name='arch']/*")[0]
def canonical(node):
    return etree.tostring(node,method="c14n")
def action_mode(tree):
    return tree.xpath("//record[@id='action_scrap_production']/field[@name='view_mode']")[0]
# Verify the only XML changes are presentation/row navigation.
a=arch(old)
a.set("action","action_ya_scrap_from_list")
a.set("type","object")
a.xpath("./field[@name='product_id']")[0].set("options","{'no_open': True}")
button=a.xpath("./button[@name='action_ya_scrap_from_list']")[0]
button.set("string","Input Scrap")
button.set("class","btn-primary")
del button.attrib["icon"]
action_mode(old).text="list"
assert canonical(old.getroot())==canonical(new.getroot()),"STOP_UNRELATED_XML_CHANGE"
original=etree.parse(str(stage/"old.xml"),parser)
try:
    v=env.ref("ya_mo_scrap_navigation.view_scrap_production_list").sudo().with_context(lang="en_US")
    action=env.ref("ya_mo_scrap_navigation.action_scrap_production").sudo()
    assert v.model=="mrp.production" and not v.inherit_id
    assert not env["ir.ui.view.custom"].sudo().search_count([("ref_id","=",v.id)]),"STOP_CUSTOM_VIEW_EXISTS"
    current=etree.fromstring(v.arch_db.encode(),parser)
    target=arch(new)
    assert canonical(current) in (canonical(arch(original)),canonical(target)),"STOP_LIVE_VIEW_DRIFT"
    assert action.res_model=="mrp.production" and action.view_id==v and action.view_mode in ("list,form","list")
    assert not action.view_ids.filtered(lambda av:av.view_mode!="list"),"STOP_UNEXPECTED_ACTION_VIEW"
    rng=etree.RelaxNG(etree.parse("/opt/odoo19/odoo/odoo/addons/base/rng/list_view.rng"))
    rng.assertValid(target)
    print("ODOO19_LIST_XML_SCHEMA_PASS")
    if canonical(current)!=canonical(target):
        v.write({"arch_db":etree.tostring(target,encoding="unicode")})
    if action.view_mode!="list":
        action.write({"view_mode":"list"})
    resolved=v._get_combined_arch()
    if isinstance(resolved,(str,bytes)):
        resolved=etree.fromstring(resolved.encode() if isinstance(resolved,str) else resolved)
    assert resolved.get("action")=="action_ya_scrap_from_list" and resolved.get("type")=="object"
    assert "no_open" not in resolved.attrib
    btn=resolved.xpath("./button[@name='action_ya_scrap_from_list']")
    assert len(btn)==1 and btn[0].get("string")=="Input Scrap" and btn[0].get("type")=="object"
    assert btn[0].get("invisible")=="ya_scrap_nav_status != 'ready'" and not btn[0].get("icon")
    assert all(kind!="form" for vid,kind in action.views)
    assert not resolved.xpath("//button[contains(@name,'unbuild')]")
    print("SCRAP_ROW_ACTION_AND_EXPLICIT_BUTTON_PASS")
    mo=env["mrp.production"].search([("name","=","ASN/MO/00124"),("company_id","=",env.company.id)],limit=1)
    if mo and mo.ya_scrap_nav_status=="ready":
        native=mo.button_scrap()
        modal=mo.action_ya_scrap_from_list()
        assert modal==native,"STOP_NATIVE_ACTION_NOT_IDENTICAL"
        print("SCRAP_MENU_AND_ORIGINAL_NATIVE_ACTION_IDENTICAL_PASS")
        assert modal["res_model"]=="stock.scrap" and modal["target"]=="new"
        assert modal["context"]["default_production_id"]==mo.id
        assert modal["context"]["default_product_id"]==mo.product_id.id
        assert not modal["context"]["default_should_replenish"]
        print("LIVE_NATIVE_SCRAP_POPUP_ACTION_PASS",mo.name,modal["res_model"],modal["target"])
    else:
        print("LIVE_NATIVE_SCRAP_POPUP_CHECK_SKIPPED: MO no longer eligible")
    env.cr.commit()
    print("SCRAP_NAV_UX_VIEW_COMMIT_PASS")
except Exception:
    env.cr.rollback()
    raise
PY
sudo cp "$STAGE/new.xml" "$ACTIVE"
sudo cmp -s "$STAGE/new.xml" "$ACTIVE" || fail "Source sync failed after DB view update"
sudo systemctl restart odoo19
sudo systemctl is-active --quiet odoo19 || fail "Service inactive"
echo "DEV_SCRAP_NAV_UX_PASS"
echo "BUSINESS_TRANSACTION_WRITES: NONE"
echo "MODULE_UPGRADE: NONE"
echo "GUI: PENDING"
