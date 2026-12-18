#!/usr/bin/env bash
# Targeted XML + two ir.ui.view architecture updates; DEV only.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Use --apply for DEV"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong host"
cd "$(dirname "$0")/.."
[[ "$(git branch --show-current)" == main ]] || fail "Use main"
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repo"
REF=1ea75d7dd9513fa8f2b475ca6c2c169382ae39ca
REL=addons/ya_sale_production_capacity/views/finished_packing_display_views.xml
ACTIVE=/opt/odoo19/custom-addons/ya_sale_production_capacity/views/finished_packing_display_views.xml
DB=erp-yussyakmal-mrp-test-RO_SO
PY=/opt/odoo19/venv/bin/python3
BIN=/opt/odoo19/odoo/odoo-bin
CONF=/etc/odoo19.conf
git merge-base --is-ancestor "$REF" origin/main || fail "Patch missing from main"
sudo -v
sudo systemctl is-active --quiet odoo19 || fail "Service not active"
sudo test -f "$ACTIVE" && ! sudo test -L "$ACTIVE" || fail "Active XML missing or symlink"
STAGE="$(mktemp -d /tmp/ya-packing-colors.XXXXXXXX)"
trap 'rm -rf -- "$STAGE"' EXIT
chmod 755 "$STAGE"
git show "$REF^:$REL" > "$STAGE/old.xml"
git show "$REF:$REL" > "$STAGE/new.xml"
chmod 644 "$STAGE/"*.xml
if ! sudo cmp -s "$STAGE/old.xml" "$ACTIVE" && ! sudo cmp -s "$STAGE/new.xml" "$ACTIVE"; then
    fail "Active XML differs from approved old/new version"
fi
BACKUP="$(mktemp -d "$HOME/backup-packing-status-colors.XXXXXXXX")"
sudo cat "$ACTIVE" > "$BACKUP/finished_packing_display_views.xml"
echo "BACKUP: $BACKUP"
sudo -u odoo19 env YA_PACKING_COLORS_STAGE="$STAGE" "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
import os,socket
from pathlib import Path
from lxml import etree
assert socket.gethostname().split(".")[0]=="odoo19c"
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
assert env["ir.module.module"].sudo().search_count([("name","=","ya_sale_production_capacity"),("state","=","installed")])==1
stage=Path(os.environ["YA_PACKING_COLORS_STAGE"])
parser=etree.XMLParser(remove_blank_text=True)
old=etree.parse(str(stage/"old.xml"),parser)
new=etree.parse(str(stage/"new.xml"),parser)
ids=("view_ya_fg_display_list","view_ya_fg_display_form")
def arch(tree,ident):
    found=tree.xpath("//record[@id=$id]/field[@name='arch']/*",id=ident)
    assert len(found)==1
    return found[0]
def canonical(node):
    return etree.tostring(node,method="c14n")
def status(node):
    found=node.xpath(".//field[@name='ya_fg_display_status']")
    assert len(found)==1
    return found[0]
attrs={"widget":"badge","decoration-info":"ya_fg_display_status == 'ready'",
       "decoration-success":"ya_fg_display_status == 'transferred'",
       "decoration-warning":"ya_fg_display_status in ('waiting_pp2','waiting_mo')",
       "decoration-danger":"ya_fg_display_status in ('review','expired')"}
# Verify source patch changes only the intended attributes on two nodes.
for ident in ids:
    node=status(arch(old,ident))
    node.attrib.update(attrs)
assert canonical(old.getroot())==canonical(new.getroot()),"STOP_UNRELATED_XML_CHANGES"
original=etree.parse(str(stage/"old.xml"),parser)
try:
    views=[]
    for ident in ids:
        view=env.ref("ya_sale_production_capacity."+ident).sudo().with_context(lang="en_US")
        assert view.model=="ya.packing.batch" and not view.inherit_id
        assert not env["ir.ui.view.custom"].sudo().search_count([("ref_id","=",view.id)]),"STOP_CUSTOM_VIEW_EXISTS"
        actual=etree.fromstring(view.arch_db.encode(),parser)
        target=arch(new,ident)
        assert canonical(actual) in (canonical(arch(original,ident)),canonical(target)),("STOP_LIVE_VIEW_DRIFT",ident)
        views.append((view,actual,target))
    for view,actual,target in views:
        if canonical(actual)!=canonical(target):
            # Keep the previous architecture in native arch_prev.
            view.write({"arch_db":etree.tostring(target,encoding="unicode")})
        resolved=view._get_combined_arch()
        if isinstance(resolved,(str,bytes)):
            resolved=etree.fromstring(resolved.encode() if isinstance(resolved,str) else resolved)
        badge=status(resolved)
        assert all(badge.get(k)==v for k,v in attrs.items()),("STOP_EFFECTIVE_VIEW_MISMATCH",view.id)
        print("PACKING_STATUS_VIEW_PASS:",view.xml_id,dict(badge.attrib))
    env.cr.commit()
    print("PACKING_STATUS_DB_VIEW_COMMIT_PASS")
except Exception:
    env.cr.rollback()
    raise
PY
# Copy only the synchronized source XML after the verified DB update.
sudo cp "$STAGE/new.xml" "$ACTIVE"
sudo cmp -s "$STAGE/new.xml" "$ACTIVE" || fail "Source sync failed; database views already updated, inspect before retry"
sudo systemctl restart odoo19
sudo systemctl is-active --quiet odoo19 || fail "Service inactive"
echo "DEV_PACKING_STATUS_COLORS_PASS"
echo "READY: INFO (BLUE); TRANSFERRED: SUCCESS (GREEN)"
echo "BUSINESS_TRANSACTION_WRITES: NONE"
echo "MODULE_UPGRADE: NONE"
echo "GUI_COLOR_CHECK: PENDING"
