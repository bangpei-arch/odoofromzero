# Environment aktif YA ERP · 18 Desember 2026 WIB

**Owner accepted (GUI login ketiganya).** Host `erp-19632`, Odoo 19 Community, repository `bangpei-arch/odoofromzero`, branch aktif `uat03/packing-surplus-e4bc84f`. DEV → staging → production. Hanya source yang lulus pada satu tahap boleh dipromosikan ke tahap berikutnya setelah persetujuan owner; transaksi/data uji tidak dipindahkan ke production. `odoo19c` dan DB `erp-yussyakmal-mrp-test-RO_SO` adalah environment historis. Nama database dipertahankan.

| Parameter | DEV | Staging | Production |
|---|---|---|---|
| Database | `uat-03-data` | `uat-02` | `erp-yussyakmal-01` |
| Service | `odoo-uat03` | `odoo-uat02` | `odoo` |
| HTTP port | 8083 | 8079 | 8069 |
| Runtime root | `/opt/odoo-dev` | `/opt/odoo-uat02` | `/opt/odoo` |
| Core / launcher | `/opt/odoo-dev/odoo/odoo-bin` | `/opt/odoo-uat02/odoo/odoo-bin` | `/opt/odoo/odoo/odoo-bin` |
| Python | `/opt/odoo-dev/venv/bin/python3` | `/opt/odoo-uat02/venv/bin/python3` | `/opt/odoo/venv/bin/python3` |
| Custom/extra addons | `/opt/odoo-dev/extra-addons` | `/opt/odoo-uat02/extra-addons` | `/opt/odoo/custom-addons` + existing `/opt/odoo/oca-addons` |
| Config | `/etc/odoo-dev.conf` | `/etc/odoo-staging.conf` | `/etc/odoo-prod.conf` |
| OS user/group | `odoo_dev` | `odoo_staging` | `odoo` |
| PostgreSQL role/owner | `odoo_dev` | `odoo_staging` | `odoo_prod` |
| Data dir | `/var/lib/odoo-dev` | `/var/lib/odoo-staging` | `/var/lib/odoo-prod` |
| dbfilter | `^uat-03-data$` | `^uat-02$` | `^erp-yussyakmal-01$` |

DB name eksplisit, list_db=False dan role PostgreSQL non-superuser. Unix socket peer; production OS odoo dipetakan ke role odoo_prod. Role lama PostgreSQL odoo NOLOGIN. Role aplikasi mempunyai akses ke DB sendiri dan katalog sistem postgres untuk discovery Odoo. Enam tes silang ke database aplikasi lain ditolak. Filestore aktif berada di `<data_dir>/filestore/<database>`; sesi dan filestore lama disimpan untuk rollback. DEV/staging cron 0; production kebijakan existing. Runtime dan source terpisah, ketiga login berhasil. Riwayat teknis, marker, backup dan batas QA lihat [rencana isolasi](PLAN_2026-12-18_ISOLASI_ENVIRONMENT_ERP19632.md).

## Workflow pengembangan dan promosi

1. Periksa branch/source dan master status; gunakan DEV dengan data testing yang disetujui owner. Uji lokal secukupnya, lalu deploy terarah pada DEV setelah izin, backup bila perubahan penting. Catat commit/hash, modul, versi, hasil tes dan penerimaan GUI.
2. Setelah DEV diterima, siapkan artefak source persis yang lulus untuk staging. Periksa baseline staging, target, dependency, backup dan rollback. Uji registry, GUI, transaksi yang relevan. Jangan mengasumsikan versi modul yang sama berarti source sama.
3. Setelah staging diterima dan owner mengizinkan production, terapkan artefak yang sama pada runtime production secara terarah; jangan bawa data uji. Backup GUI ZIP, verifikasi login dan fungsi yang berubah. Tidak otomatis install semua addon atau menjalankan script historis.

## Guard untuk script historis

Script lama di repo banyak mengikat hostname odoo19c, DB test, user odoo, `/etc/odoo19.conf`, `/etc/odoo.conf`, `/opt/odoo19`, `/opt/ya03.d1Tauajf/extra-addons`, atau interpreter `/opt/odoo/venv` untuk UAT. Instruksi tersebut merupakan bukti historis, bukan command untuk environment baru. Jangan sekadar mengganti nama DB pada installer/payload lama: preflight exact scope, role, source, hashes, versi dan rollback harus disesuaikan dengan perubahan yang benar-benar akan dipromosikan. Role `odoo` PostgreSQL tidak dapat login lagi. Password, secret, ZIP, data transaksi dan file konfigurasi server mentah tidak disimpan di GitHub.

Source DEV yang diterima: ya_packing_surplus `packing.py` SHA256 `f5e8c90c42a691b7c4a80bc744f43195a3db5af381e16373c8c999d7c40ec23b`; `rules.py` `d68764fdc3f7323e8964b9c935a51140c641816e8f0317890d9f7291c5973835`; `ya_sale_production_capacity/models/planning_p1_guard.py` `91428117e29d81b8de2eb9b8114d807e21036c1f8a635a390b52287175eeebc6`; `models/__init__.py` `6df2e0b64d4c6d1da54db0738220d33d00f522a00387312248742c1cb179c7c8`. Packing Surplus dan guard Publish P1 runtime/GUI owner PASS di DEV (sebelumnya disebut UAT-03); promosi source ke staging/production belum diputuskan. Keberhasilan isolasi/login tidak sama dengan kelulusan fitur di staging atau production.

## Source production setelah transport 19 Des 2026 WIB

Production erp-yussyakmal-01 memakai capacity 19.0.1.23.0, BD/menu produksi/Packing Surplus 19.0.1.0.0, guard Design B parameter 1, enam source previously missing pulih. Installed120 vs DEV/staging126; Checklist dan lima Loyalty/POS tidak ikut transport. Core/OCA serta bridge production dipertahankan pada baseline yang direhearse. Exact11 source dari arsip Git1f2f71a, log dan source lama `/root/production-transport-j31h1kyx`. Owner mengizinkan tanpa backup DB baru. Lihat checkpoint/rencana transport untuk batas GUI/end-to-end.
