# Baseline staging uat-02 · 18 Desember 2026 WIB

**AUDIT READ ONLY — PROMOSI BELUM DIOTORISASI.** Owner meminta perbandingan DEV uat-03-data dengan staging uat-02 setelah isolasi environment dan push a221c60/3257522. Kedua runtime terpisah pada erp-19632. Marker `BASELINE_COMPARE_READONLY_COMPLETE`. Tidak ada transaksi atau source server diubah.

| Inventaris | DEV | Staging |
|---|---:|---:|
| Modul installed | 121 | 122 |
| Addon YA | 25 | 21 |
| Modul antre | 0 | 0 |

Empat addon YA terpasang di DEV tetapi tidak di staging: ya_kitchen_buffer, ya_production_menus, ya_mo_checklist, ya_packing_surplus (semua 19.0.1.0.0). Dari 21 YA bersama, 16 source identik; 5 berbeda:

| Addon | DEV vs staging | Temuan |
|---|---|---|
| ya_sale_production_capacity | 19.0.1.23.0 vs 19.0.1.22.7 | 51 file berbeda (47 modified, 4 tambahan: p3.py, p3_dev_gate.py, p3_rules.py, planning_p1_guard.py) |
| ya_store_ro | sama 19.0.8.1.3 | 1 file packing_lock.py, guard dan fence database |
| ya_capacity_reporting | sama 19.0.1.0.5 | 3 file guard report |
| ya_mo_component_consumption | sama 19.0.1.0.0 | 1 file guard konsumsi |
| ya_mo_scrap_navigation | sama 19.0.1.0.0 | 1 file guard navigasi |

Total 57 file berbeda dalam 5 addon YA bersama (51+1+3+1+1). Empat addon baru di DEV terpisah dari lima addon yang berbeda.

Staging memiliki lima addon native Loyalty/POS yang tidak terpasang di DEV: loyalty, pos_discount, pos_loyalty, pos_sale_loyalty, sale_loyalty. Pertahankan. 78 addon native/OCA bersama memiliki fingerprint berbeda pada path eksplisit; base berasal dari implicit core `odoo/addons/base` di kedua runtime dan belum dibandingkan checksum. Ini tidak membuktikan bug, bukan izin menimpa core staging. Native/OCA parity perlu audit terarah jika dependency terkait.

Guard lintas DB merupakan blocker promosi copy langsung. DEV live membawa tujuh referensi `uat-03-data` di planning_revision.py, sale_order.py, capacity_reservation.py, pp1_native_sources.py, mo2_release.py, p3_dev_gate.py dan ya_store_ro/models/packing_lock.py. Staging memiliki `design_b_enabled(env)` berbasis parameter `ya.design_b.enabled`, fence tetap aktif; lima file di report/consumption/scrap navigation bergantung pada helper ini. Jangan mengganti dengan versi hard-coded DEV. Source GitHub branch aktif menggunakan pola parameter untuk baseline utama; p3_dev_gate.py adalah tambahan runtime khusus DEV. Perbandingan source kandidat dengan guard staging harus dilakukan sebelum upgrade.

## Prioritas promosi berdasarkan bukti

- Guard Publish P1: checksum/registry, 89 Draft jadwal tertutup ditolak dan GUI owner PASS. Siapkan kandidat terarah untuk staging dengan policy parameter existing, tambah import/guard yang kompatibel, uji registry/closed-slot dan open-slot control. Tidak perlu menunggu promosi semua P3 jika kompatibilitas terverifikasi.
- Packing Surplus: 16 tes lokal, runtime/preview rollback tiga kasus dan owner GUI PASS. Memerlukan ya_production_menus dan ya_sale_production_capacity; ya_production_menus bergantung pada ya_capacity_reporting dan ya_kitchen_buffer; BD bergantung pada ya_sale_production_capacity. BD punya GUI/QA historis PASS pada DEV sebelumnya (6af5067, 43471f3, 1ec5028). Menu Alokasi Packing & Penerbitan DO telah dipakai owner untuk surplus. Kandidat paket staging harus mencakup dependency yang cocok, termasuk model/field P3/MO3 yang dibaca surplus, dan upgrade schema secara terarah setelah backup GUI dan otorisasi. P3/late SO/MR3/MO3 sendiri belum mendapat bukti transaksi/GUI end-to-end dalam checkpoint yang tersedia.
- ya_mo_checklist: installed DEV, belum ada bukti penerimaan GUI spesifik dalam checkpoint yang tersedia. Jangan ikuti otomatis. ya_pod_qr ada di branch source tetapi tidak installed pada kedua database; jangan install otomatis.

Belum ada script staging apply disiapkan atau dijalankan. Next: rekonsiliasi lima addon bersama, gunakan parameter Design B staging dan bandingkan 51 file kapasitas dengan exact source branch; susun kandidat dependency untuk promosi bertahap dan periksa QA yang belum ditutup. Owner menetapkan scope promosi. Jangan salin data testing, ulang instalasi DEV, atau mengubah production.

## Kandidat staging dan script update lokal

Owner menyetujui persiapan source P1 guard, Buffer Dapur, menu produksi dan Packing Surplus; deployment belum diizinkan. Kandidat source memakai branch `a221c60`: ketiga addon baru (`ya_kitchen_buffer`, `ya_production_menus`, `ya_packing_surplus`) identik byte-for-byte dengan runtime DEV. Pemeriksaan source 39 file berbeda capacity Git vs runtime DEV menemukan perbedaan guard khusus DB dan wording pesan, tanpa perubahan algoritma. Gunakan canonical `ya.design_b.enabled` untuk staging, bukan `p3_dev_gate.py`/DB hard-coded. Empat addon guard staging (ya_store_ro, ya_capacity_reporting, ya_mo_component_consumption, ya_mo_scrap_navigation) identik dengan canonical dan harus dipertahankan. P1 masuk dalam upgrade ya_sale_production_capacity 19.0.1.22.7 → 19.0.1.23.0; upgrade juga membawa model P3/MO3 yang dibutuhkan surplus/menu. Scope QA P3 transaksi end-to-end belum ditutup dan tidak boleh diklaim PASS menyeluruh. Checklist dan QR POD tidak ikut paket.

`script/promote_uat02_p1_bd_surplus.py` disiapkan dengan exact baseline `script/uat02_staging_promotion_baseline.json` (122 installed, versi dan SHA256 file delapan addon terkait, tiga path baru absent). `--source-check` lokal, `--check` read-only di erp-19632. Atas persetujuan owner, `--apply` membuat backup server-side konsisten saat `odoo-uat02` berhenti: pg_dump custom database `uat-02` dan arsip filestore `/var/lib/odoo-staging/filestore/uat-02`, memvalidasi TOC PostgreSQL, daftar arsip filestore, serta SHA256 sebelum perubahan source/schema. Scope host erp-19632, service odoo-uat02, user/role odoo_staging, DB uat-02, config /etc/odoo-staging.conf, interpreter /opt/odoo-uat02/venv/bin/python3. Upgrade hanya capacity dan install tiga dependency baru, expected installed 125; lima native Loyalty/POS tetap. Tidak mengubah guard lain/DB lain. Backup source, stop staging saja, verify registry dan view serta mock clock P1 read-only, restart/login HTTP 200 dan periksa PID kedua service lain. Jika upgrade sudah dimulai lalu gagal, hentikan staging dan evaluasi database; jangan mengembalikan source otomatis yang mungkin tidak cocok schema. Backup database+filestore dan backup source di direktori root yang sama menjadi pasangan rollback. Tidak ada deployment production.

Tes lokal: source-check PASS, 5 tes guard/plan/probe script PASS; P1 9 PASS, BD PP1 1.488 kombinasi dan XLSX PASS, menus/source dan queue domain PASS, Packing Surplus 16 PASS, P3 10 PASS, Customer Validate 8 PASS. Runtime preflight `--check` dari kandidat asli lulus. Belum ada bukti registry atau GUI staging untuk paket ini. Persetujuan owner berikutnya mencakup backup server terbaru yang valid, update dan uji staging saja; production tetap di luar scope.

## Preflight staging PASS

Commit kandidat `f6ddc43` dipush ke branch aktif. Arsip commit yang sama dijalankan sementara di erp-19632 sebagai root dengan `--check`, direktori sementara dibersihkan. Marker `STAGING_PROMOTION_SOURCE_CHECK_PASS` dan `UAT02_STAGING_BASELINE_CHECK_PASS`; runtime, role, parameter Design B, 122 modul, fingerprint source dan login staging sesuai baseline. Percobaan pengiriman arsip pertama gagal karena stdin shell menimpa stream tar, tidak mencapai preflight; diulang berhasil. Belum apply/deploy atau uji runtime kandidat.

## Promosi staging dan runtime check PASS

Owner menyetujui backup database+filestore terbaru di server, promosi source terarah, dan uji staging; production dilarang disentuh. Script dengan backup tervalidasi dan checkpoint diperbarui pada commit `9609f2f`, dipush ke branch `uat03/packing-surplus-e4bc84f`. Pemeriksaan local source-check PASS; exact baseline read-only staging PASS sebelum apply.

Pada 18 Des 2026 WIB, di `erp-19632`, script menghentikan hanya `odoo-uat02`, memastikan PID service nol dan tidak ada koneksi lain ke `uat-02`, lalu membuat:
- `/root/uat02-stage-promotion-5tb6a3v3/uat-02.dump` — custom `pg_dump`, `pg_restore --list` menemukan SCHEMA dan TABLE DATA; SHA256 `06fb666aadcb01ac14c95ada3404a4a141c829b37b36e3394c445447b660df7e`.
- `/root/uat02-stage-promotion-5tb6a3v3/uat-02-filestore.tar.gz` — arsip saat Odoo berhenti, `tar -tzf` lulus; SHA256 `f2080009f21229fd784bbe24ad43228d763db86371a5f94fe0db07ed14a36389`.

Marker backup valid tercatat pada `BACKUP_VALIDATED.txt`. Hanya setelah pemeriksaan tersebut lulus, source empat addon terkait dipromosikan dan upgrade/install terbatas berjalan: `ya_sale_production_capacity` 19.0.1.22.7 → 19.0.1.23.0; install `ya_kitchen_buffer`, `ya_production_menus`, `ya_packing_surplus` 19.0.1.0.0. Marker `UAT02_STAGING_PROMOTION_REGISTRY_OK` dan `UAT02_STAGING_PROMOTION_APPLIED_LOGIN_OK`. Pemeriksaan akhir baca-saja: modul installed `125`, antre `0`; versi empat addon sesuai; ketiga service aktif; login form `uat-02` HTTP 200. Script memverifikasi PID DEV dan production tidak berubah. Disk tersisa sekitar 6.0 GB. Backup dan source rollback tersimpan berpasangan di direktori root tersebut; belum ada restore rehearsal.

Log mencatat warning konfigurasi boolean lama, direktori logfile tidak tersedia, manifest tanpa author, peringatan constraint schema dan role alert pada view; upgrade dan semua pemeriksaan tetap berhasil. Belum ada penerimaan GUI owner setelah promosi dan belum ada uji transaksi P1/BD/Packing Surplus di staging. P3/MO3 end-to-end tetap belum teruji. Next: owner login GUI staging dan uji alur terarah tanpa mengubah transaksi produksi; kumpulkan bukti QA transaksi staging sesuai rencana. Production belum diubah.

## GUI smoke staging setelah login · 18 Des 2026 WIB

Owner menyatakan login staging selesai; browser menunjukkan pengguna online pada `uat-02` / port 8079. Read-only GUI membuka Manufacturing → YA Production Capacity → **Alokasi Packing & Penerbitan DO** (menu tersedia) dan daftar batch tampil kosong. **Buffer Dapur** berhasil dibuka, daftarnya kosong. **Production Planning** berhasil dibuka; 20 baris tampil dengan state Draft/Published. **Produk Jadi ke Packing** menampilkan satu batch `Packing 2026-Dec-27 S1` dengan status **Menunggu MO Done**. Tidak ada batch eligible yang tampak untuk alokasi.

Tidak ada tombol simpan/publish/transfer/validasi dipanggil; tidak ada perubahan dokumen. Karena antrean alokasi kosong, wizard Distribusi Sisa Packing tidak dapat diuji dari GUI staging dengan data saat ini. Ini GUI smoke untuk login, menu, dan rendering daftar, bukan uji fungsi transaksi atau penerimaan owner. Langkah lanjutan: siapkan fixture uji staging yang eksplisit (MO/batch/persediaan) atau owner arahkan jadwal test yang sudah tersedia; baru jalankan alur GUI dengan kontrol rollback dan tanpa production. P1 publish guard, BD perhitungan, dan transfer surplus belum diverifikasi melalui GUI staging.

## Uji runtime staging dengan fixture rollback · 18 Des 2026 WIB

Owner mengizinkan fixture transaksi test dan posting stok pada `uat-02`. Karena queue GUI kosong, uji logika dilakukan melalui Odoo shell dalam satu transaksi yang selalu rollback, tanpa restart service. Fixture transient memakai product 10008, 5 pcs native inventory adjustment ke ASN, native transfer selesai ASN→PCK 5 pcs, dan regular dispatch PCK→transit 2 pcs. Snapshot/evidence PP1/review/release/distribution dibuat hanya di transaksi test untuk memenuhi guard immutable; ini bukan jalur PP1/PP2 end-to-end. Database shell otomatis rollback setelah skrip berakhir.

Hasil: `_sp_balance` memberi surplus 3; `action_sp_open` menghasilkan wizard `ya.packing.surplus` dengan toko T_KD/T_SD; `action_split` membagi 2 dan 1; `action_transfer` membuat dua native transfer reserved/assigned dengan kuantitas 2 dan 1. Marker: `UAT02_SURPLUS_RUNTIME_FIXTURE_BALANCE_PASS`, `...FORM_PASS`, `...SPLIT_PASS`, `...NATIVE_TRANSFER_RESERVATION_PASS`, `...ROLLED_BACK_PASS`. Semua marker selesai pada `erp-19632` / DB `uat-02`; transfer surplus tidak divalidasi menjadi Done.

Uji aksi actual `action_publish()` pada Draft ID 201 (GRG, 16 Des 2026 S1) mengembalikan pesan `P1 sudah ditutup...` dan marker `UAT02_P1_CLOSED_DRAFT_PUBLISH_BLOCKED_PASS`; shell rollback lalu memastikan record tetap Draft. Verifikasi pasca-test read-only: tidak ada batch 2099, picking ber-origin `CODEX UAT02 FIXTURE`, atau quant positif SKU 10008 di PCK; 125 modul tetap terpasang; ketiga service aktif dan halaman login staging HTTP 200. Ini membuktikan guard P1 backend aktual dan fungsi surplus backend pada fixture transaksi sementara, tetapi tidak membuktikan browser membuka wizard atau proses PP1/PP2/DO end-to-end.

GUI smoke sebelumnya tetap batas bukti UI: menu Alokasi tampil tetapi queue kosong; satu batch regular menunggu MO Done. P1, Buffer Dapur dan Packing Surplus belum uji fungsi lewat klik GUI. Untuk membuka wizard di browser diperlukan batch eligible persisten; review/release/distribution source bersifat immutable sehingga fixture tersebut akan meninggalkan jejak permanen meskipun stok dapat dikembalikan. Minta keputusan owner sebelum membuat fixture persisten atau menambah transaksi staging. Production tetap tidak disentuh.
