#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || $1 != --apply-uat-02 ]]; then
    printf '%s\n' 'STOP: confirm the permanent reset of the DEV clone with --apply-uat-02.' >&2
    exit 2
fi
if [[ $(hostname -s) != odoo19c ]]; then
    printf '%s\n' 'STOP: this reset only runs on DEV host odoo19c.' >&2
    exit 2
fi

script_dir=$(dirname -- "$0")
sudo -u postgres psql -X -d uat-02 -v uat02_apply=on -f - \
    < "$script_dir/rehearse_uat02_reset_ya.sql"
