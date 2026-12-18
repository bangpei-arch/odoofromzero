# PROMPT PINDAH SESSION — ODOO FROM ZERO / FASE 2 / MO1 MO2 YIELD
Salin seluruh teks setelah garis pemisah ke sesi baru.

---

Lanjutkan proyek **ODOO FROM ZERO**, Odoo 19 Community YA Bakery, langsung dari checkpoint resmi terbaru:
`doc/CHECKPOINT_2026-12-11_FASE2_MO_YIELD_DEV_DEPLOY_HANDOVER.md`
di repository GitHub **`bangpei-arch/odoofromzero`, branch `main`**.

**WAJIB buka dan baca sendiri dokumen tersebut, lalu ikuti referensi handover Fase 1, tiga konsolidasi Fase 2, checkpoint 25 November, checkpoint desain yield/scrap 9 Desember, dan source yang disebut di dalamnya.** Jangan hanya membaca checkpoint terbaru tanpa memahami big picture PP1/release rencana MO1/MR1 → SO Closing/PP2/release MO2/MR2 → MO1 dan MO2 dapat dikerjakan paralel → FG Dapur→PCK→Post Produksi→DO→Store Receipt.

**Status nyata saat pindah:**
- PR #3 minimal yield-only merged main `f639034d2e6255deed6baef897efd486e36947cb`, empat file Fase 2 saja. PR #2 gabungan scrap+yield ditutup tanpa merge, JANGAN DIPAKAI.
- Pure/source PASS, deployment DEV PASS pada `8124fb3`; server `odoo19c`, service `odoo19`, DB `erp-yussyakmal-mrp-test-RO_SO`, active addon `/opt/odoo19/custom-addons/ya_sale_production_capacity/models`, backup tercatat dalam checkpoint. Tidak ada upgrade/DB write saat deployment.
- Native fixture script `script/test_fase2_mo_yield_fixture_rollback.py` pada `adc1506` telah dijalankan Feri dan PASS: MO1 plan250 actual249, MO2 plan250 actual252, MO2 plan250 actual250; native PCK receipt persis 249/252/250; snapshot tetap, repeat tidak menduplikasi transfer, no premature allocation/DO, rollback stock/reservation dan fixture diverifikasi. Marker `NATIVE_MO1_MO2_FG_VARIANCE_ROLLBACK_PASS`, `DB_MUTATIONS: ROLLED_BACK`. Jangan ulang.
- Batas bukti: native ORM rollback dan live DEV deployment PASS; GUI DEV batch MO1-only sampai toko OWNER PASS 12 Desember (screenshot kalkulasi sebelum transfer + konfirmasi owner sesudahnya). MO2 Scrap/independent completion terbukti native ORM, bukan GUI MO2. Belum deployment UAT/production. Baca bagian 7–8 checkpoint. 
- Kebijakan tetap: planned PP1/PP2 immutable, actual finished Done menentukan transfer, SO full/exception → RO Paket → RO toko partial/0, surplus tidak otomatis dialokasikan.
- Environment: user feri, repo ~/odoofromzero, config /etc/odoo19.conf, Python /opt/odoo19/venv/bin/python3, bin /opt/odoo19/odoo/odoo-bin. UAT erp-19632 berbeda server; jangan menyentuhnya tanpa scope owner.

**Cara kerja wajib:** semua script/perbaikan dibuat dahulu di GitHub **main**. Feri hanya jalankan `git pull` + perintah script singkat pada server dan kirim output. Jangan menulis skrip panjang untuk diketik operator, jangan membuat patch bertumpuk, jangan membuka ulang desain yang sudah disetujui, jangan mempertanyakan server/config/path yang sudah tercatat. Jangan mengutak-atik bagian proyek di luar scope aktif. Setiap kali benar-benar perlu mengubah kode: satu akar masalah, perubahan minimal, bukti PASS, lanjut.

**Sekarang:** scope Yield/Scrap DEV ditutup PASS untuk skenario yang sudah diuji. Kandidat `f856e06` aktif, backup `/home/feri/backup-fase2-mo-scrap.sFsVJLcw`, service active, no upgrade. GUI batch Packing 2026-Dec-20 S1: SKU10040 250 actual - 1 Scrap = 249, SKU12379 40 actual - 0 = 40; owner menyatakan "sudah ok sampai toko". Detail qty alokasi/receipt per toko tidak diaudit independen. Checkpoint bagian 8 pada commit `1a3dfab`. Jangan ulang deploy/test yang PASS atau menambah patch tanpa masalah baru. Tunggu/ikuti prioritas berikutnya dari owner. Seluruh batch net-zero, mandatory reason/approval, guard posting PCK Scrap belum diputuskan/teruji; bukan alasan membuka ulang scope tanpa arahan owner. Jangan ubah Fase1, jangan pakai PR#2, jangan sentuh UAT/production tanpa scope. MO1 dan MO2 produksi independen sesudah SO Closing + PP2 final sesuai kesiapan material. Jawab ringkas dan konkret.
