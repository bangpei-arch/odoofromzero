# MASTER PROJECT STATUS — ODOO FROM ZERO
**WAJIB DIBACA PERTAMA SETIAP PINDAH SESSION / HANDOVER.**
Pembaruan: 2026-Dec-13 WIB. Scope: YA Bakery, Odoo 19 Community, dua repository (public code/doc dan private business documentation), branch main.
Status ini merangkum keputusan owner, source repository dan bukti terminal/GUI yang dilaporkan. Bukan audit live seluruh database atau sertifikasi Go Live. Dokumen ini harus diperbarui setiap milestone dan perubahan prioritas, bukan diganti dengan checkpoint sempit.

## 0. START HERE — urutan membaca
1. Baca file ini secara utuh sebelum mengusulkan desain, mengubah kode atau meminta audit.
2. Buka repository private dan baca README, blueprint dan decision register terkait scope aktif (lihat §0A). Gunakan keputusan owner terbaru; dokumentasi bisnis lama bukan bukti implementasi.
3. Baca checkpoint aktif: [WIP Management](CHECKPOINT_2026-12-12_WIP_MANAGEMENT_DESIGN.md), termasuk koreksi owner terakhir tentang master WIP.
4. Baca checkpoint terkait dependency yang akan disentuh, melalui indeks rujukan di bawah; periksa source aktual sebelum coding. Catatan historis bukan status terkini.
5. Rekonsiliasi keputusan owner terbaru dengan status yang sudah terbukti. Jika ada konflik, tandai; jangan menghidupkan kembali proposal yang telah diganti. Jangan ulang tes PASS tanpa perubahan dependency atau alasan spesifik.
6. Setelah milestone, catat bukti, commit, DB/host, batas QA, next action pada checkpoint rinci DAN ringkas perubahan status di file ini. Update pointer checkpoint aktif bila scope berpindah. Jangan hilangkan backlog.

## 0A. Arsitektur DUA repository — wajib dipahami
| Repository (main) | Akses | Peran |
|---|---|---|
| [odoofromzero](https://github.com/yussyakmal-dotcom/odoofromzero) | Public | Source code, custom addon, script generik, konfigurasi/template yang disetujui untuk publikasi, panduan teknis dan checkpoint teknis yang aman. |
| [ya-bakery-internal](https://github.com/yussyakmal-dotcom/ya-bakery-internal) | Private | Blueprint bisnis internal AS-IS/TO-BE, handover discovery, register keputusan dan dokumentasi internal; tempat untuk master data sensitif bila perlu disimpan di Git, bukan bukti seluruh master sudah diunggah. |

Kedua repo dan status aksesnya diverifikasi melalui GitHub 2026-Dec-13. Repository private saat ini memiliki README dan folder docs. Baca README private, lalu dokumen AS-IS, TO-BE, handover, decision register dan dokumen scope terkait sesuai indeks private. Keputusan bisnis internal adalah referensi wajib; detailnya tetap private. Dokumen public tidak menggantikan decision register private. Jika akses private gagal, nyatakan keterbatasan dan jangan mengarang keputusan. Jangan campurkan repo YA dengan LV-DOC/LV-DATA Odoo20 La Visione.

**Data boundary:** Feri melakukan git pull repository public pada server Odoo; jangan clone/pull repository private di server Odoo. Data master sensitif ditransfer secara terpisah dengan izin owner dan tidak di-hardcode ke script public. Jangan publikasikan isi dokumen internal, data transaksi pribadi, file master privat atau kredensial. Password/token/kredensial tidak disimpan pada kedua repo. Pengecualian publikasi konfigurasi tertentu hanya jika sudah secara eksplisit disetujui owner. File ini adalah indeks status teknis aman; rincian bisnis sensitif diperbarui pada repo private.

## 1. Tujuan dan prinsip proyek
Sistem ERP YA end-to-end yang sesuai bisnis bakery multi-dapur dan multi-toko: purchasing, persediaan, WIP, produksi, sales, distribusi, toko/POS, konsinyasi, akuntansi, dan kontrol operasional. Native Odoo + custom yang hanya diperlukan untuk kebutuhan bisnis nyata. Fokus volume transaksi (ratusan SKU × banyak gudang/dapur), kurangi input berulang dan human error, bukan membangun semua modul dari nol.
Owner menetapkan aturan bisnis dan prioritas. Feri menjalankan perintah server; asisten menyiapkan source/script GitHub main. Protect What Has Passed. Tidak diam-diam mengganti desain karena algoritma lebih efisien, tidak menambah approval/WO/field/fitur tanpa kebutuhan, tidak mengarang master/qty/transaksi. Pisahkan layar operasi dari laporan manajemen dan audit. Native stock moves, MO, Scrap, valuation/accounting tetap sumber kebenaran; tidak ada ledger stok kedua.
Status: **BUILT** = source/fitur ada; **TEST PASS** = skenario tertentu terbukti; **DEV PASS** = deployment/QA tertentu pada DEV; **OWNER OK** = penerimaan yang dilaporkan owner; **DESIGN/PENDING/HOLD** = belum implementasi/QA atau sengaja ditunda. Tidak ekuivalen dengan produksi siap.

## 2. Peta sistem terintegrasi
```text
Master Data (COA, product/category, UoM, warehouse/location, vendor, BoM, workcenter)
    |
Purchase -> Receiving CDC -> Vendor Bill -> Accounting
    |
CDC / permanent kitchen buffers <---- native inter-kitchen transfer
    |                                    ^
    +--> WIP production / stock / scrap --+  [SCOPE AKTIF: planning & workflow]
    |          | (WIP sebagai komponen bila BoM memerlukan)
    v          v
Published Planning & Max -> RO Toko / RO Paket + confirmed SO
    -> PP1 -> MO1 / MR1
    -> SO Closing & PP2 -> incremental MO2 / MR2 bila perlu
    -> MO1/MO2 produksi independen -> FG Scrap (jika ada)
    -> seluruh MO eligible Done -> native FG handoff Dapur -> PCK
    -> Post Produksi / prioritas SO, RO Paket, RO Toko
    -> PCK Paket assembly bila diperlukan -> native DO
       +--> Customer (delivery confirmation / invoice / AR lanjutan)
       +--> Transit -> Store Receipt -> persediaan toko -> POS (lanjutan)
    Reporting: Toko | Material Produksi | Hasil Produksi [DEV terpasang]

Konsinyasi: sumber persediaan tersendiri, bukan otomatis MO.
Big Order: jalur tersendiri, jangan dipaksa mengikuti jadwal reguler.
Scrap / Adjustment / discrepancy resolution: transaksi native terpisah.
Accounting/HPP/valuation/closing melintasi semua arus fisik, bukan sekadar tahap terakhir.
```
Tidak semua produk jadi memakai WIP. PCK assembly bukan dapur pembuat FG reguler. Stok CDC, dapur, WIP, Packing, Transit, Toko harus mengikuti lokasi native dan tidak dihitung ganda.

## 3. Status fondasi dan Purchasing (historis TEST; verifikasi target sebelum rollout)
| Area | Status dan bukti / batas |
|---|---|
| COA dan kategori | Master dibuat; 391 kode YA, total historis 489 akun termasuk bawaan dan 3 BOP tambahan; 76 kategori. Tidak mengasumsikan angka live sama. |
| Product master | 2.543 SKU YA audit historis cocok; aktivasi Sales/POS berikutnya tercatat persisted PASS di checkpoint clone §15. Produk teknis POS tidak dihitung sebagai SKU YA. |
| UoM | Master base unit terkecil bermakna per SKU, integer input SOP; konversi pembelian khusus per SKU. Koreksi UoM WIP/filling dan BoM sudah dikerjakan. |
| Warehouse/location/operation types | Historis 30 warehouse, 64 lokasi, 90 operation types audit 0 isu. CDC, dapur, PCK, toko, KONS, transit. Rute otomatis global belum diputuskan. |
| Vendor/telepon kedua | Historis 561 partner di test, audit PASS; jangan mengasumsikan master test tersalin ke semua DB. |
| Workcenter/BoM | Master dibuat, impor dan audit historis 955 BoM PASS; master WIP, BoM dan dapur pembuat sudah ada menurut koreksi owner 13 Dec. Jangan buat ulang. |
| Multi-UoM Purchase | Unit, ORM dan UI PASS; per SKU, ekuivalensi harga dalam PO, bukan lintas vendor. Aturan historis yang sudah dipakai tidak diubah. |
| Integer Quantity | Purchase/Inventory/Sales/MRP/BoM test PASS; POS operasional belum terbukti menyeluruh. |
| Purchase discount | Persen/Rp; line atau global eksklusif; test PASS. |
| Receiving Multi-UoM | ORM dan Validate PASS, test pengguna dan report dicatat lulus pada status MRP berikutnya; qty fisik dikonversi ke base unit. Kurang dianggap selesai tanpa backorder; kiriman berikutnya PO baru. |
| Vendor Bill | Qty mengikuti receipt; audit Debit/Kredit dan akun pajak PASS contoh pembelian. |
| Purchase reports | PO, Receipt, Vendor Bill HTML/PDF dan review user PASS. |
| OCA Accounting / Inventory / Purchase / Sale / POS / MRP | Native/OCA foundation tersedia bertahap; jangan samakan installed dengan operasional siap. |
| Negative stock | OCA stock_no_negative guard bekerja pada tes; preserve. Scope POS exception mengikuti kebijakan yang disetujui, bukan izin stok minus dapur. |
| Multi-SKU Scrap | ya_scrap_multi, form terpasang di MRP test; 3 SKU -> 3 native Scrap -> 3 moves -> 1 batch rollback PASS; alasan Rusak/Expired setup committed. Status di RO_SO perlu verifikasi terarah sebelum reuse. |

Sumber: [handoff awal](ODOO_FROM_ZERO_HANDOFF_2026-11-20.md), [status MRP](STATUS_PENGEMBANGAN_MRP.md), [handover Fase1](HANDOVER_ODOO_FROM_ZERO_2026-11-23_RO_TO_STORE_PASS.md), [clone Fase2](CHECKPOINT_2026-11-25_FASE2_RO_SO_CLONE.md). Status historis pada sumber lama yang menyatakan RO belum dibuat sudah superseded.

## 4. Manufacturing Fase 1 — RO Toko
**OWNER PASS alur RO Toko -> Stok Toko (23 Nov).** Pertahankan baseline:
- Upload Planning Excel multi-sheet -> draft per dapur/date-slot -> publish per dapur; Max per SKU, locked setelah publish, revisi terkendali; BoM multiple.
- RO Toko per toko+dapur+date-slot, RO Paket, Excel qty pesan, confirmed dan koreksi sebelum closing sesuai SOP.
- Konsolidasi -> MO native per SKU/dapur/jadwal; MR CDC ke buffer dapur; produksi native; produk jadi ke Packing.
- Alokasi actual PCK -> DO Toko per toko/date-slot -> Transit -> receipt toko. Qty kirim tidak diinput ulang; selisih aktual tetap tercatat.
- Paket adalah SKU rakitan BoM di PCK: kebutuhan komponen FG diekspansi sebelum produksi; komponen PCK-sourced terpisah; native assembly mengonsumsi komponen dan menghasilkan paket. Fase2 memperluas ini; QA Paket kompleks masih backlog, bukan klaim semua skenario PASS.
Bukti dan histori: [Fase1](HANDOVER_ODOO_FROM_ZERO_2026-11-23_RO_TO_STORE_PASS.md), [Paket](CHECKPOINT_2026-11-23_PACKING_PACKAGE_ASSEMBLY_DEFERRED.md). Judul lama deferred bukan bukti seluruh Paket saat ini belum dibuat.

## 5. Manufacturing Fase 2 — RO + SO (Design B)
| Fungsi | Status / batas |
|---|---|
| Quotation, SO normal/Big Order, discount, date-slot, proforma | Fitur dikembangkan; Big Order independen; kesiapan GUI/print/akses setiap variasi perlu bukti. |
| SO capacity, pre-confirm Simulasi Dampak Produksi | Pure/native test PASS termasuk SO kecil dan pengaruh batch; yellow warning bukan otomatis block. |
| PP1, PP2, frozen snapshot | Native release / fixture PASS; tidak ubah rencana historis. |
| MO1/MO2 dan MR1/MR2 | Native integration PASS pada fixture Full MR1 / Shortage MR2; zero transfer dan kondisi khusus masih perlu bukti sesuai scope. |
| Inter-kitchen material supply | Native transfer sebagai opsi sebelum MR terbit, refresh shortage; jangan buat modul transfer MR baru tanpa kebutuhan. QA partial/zero/pending lebih luas belum selesai. |
| MO yield kurang/lebih | Native fixture 250 -> 249/252/250 PASS; live DEV f639034d. |
| Scrap FG | Native linked kitchen scrap, net handoff, PCK loss proof; staged rollback dan DEV PASS f856e0607; owner MO1 Scrap -> toko OK. MO2-first native PASS, tidak membuktikan true concurrency. |
| Component consumption | Isolated ya_mo_component_consumption b24741be, planned recipe vs actual packaging; native costing/rollback PASS, Tuna80 ->85 GUI PASS; 535 BoM bulk reviewed configured, 420 review pending, bukan semuanya WIP. |
| Scrap shortcut | ya_mo_scrap_navigation live DEV; native popup, UX patch 131c9475; backend PASS, separate GUI shortcut acceptance not independently evidenced. |
| FG transfer to PCK | Native linked Done receipts based actual less kitchen scrap; one-click all waves after all Done; preserve provenance and no duplicate. |
| Post Produksi | Final review/release/auto allocation SO-first; actual PCK supply cap; Tuna80 ->85, SO20+RO50 -> RO65 surplus15 rollback audit PASS. |
| Paket assembly PCK | Source/flow developed; complex native Paket/RO/SO case broader QA not independently closed. |
| DO Customer / DO Toko / Store Receipt | Native delivery flows built; owner reports MO1 scrap until store PASS. Early customer DO at SO Confirm, customer confirmation, all-zero/exception, prints/invoice features need verify current completion; do not silently implement old backlog. |
| Source Document | Final label patch 588956c8 live DEV PASS; preserve existing prefix plus date-slot suffix, no history rewrite; broad universal addon HOLD. |
| Reporting | All three installed DEV; details §6. |

**Latest owner rules — mandatory:**
- PP1 = original RO/RO Paket + eligible confirmed SO early, PP2 = cumulative confirmed SO counted once, creates incremental MO2 only for SO need (not merely RO shortage). Planning order PP1 then PP2; actual MO1/MO2 can run in parallel after SO Closing + PP2 final and each material ready. No WO required for current design; no premature production, no duplicate MO.
- PP1 Scheduled / PP2 Manual defaults configurable; MR1 Full / MR2 Shortage defaults configurable **before issue**. Full entire stage requirement; Shortage gross less projected available after other commitments, capped gross; no double reserve subtraction. Issued decisions/transfer obligations immutable, no automatic reissue/reduction. Kitchen buffer permanent, not transit. Native inter-kitchen before issue, Done then Refresh, remainder CDC or zero decision without empty picking.
- Signed yield actual vs frozen plan; actual packaging may scale, recipe plan preserved per approved component policy. Scrap kitchen subtract once from gross to obtain net; PCK scrap after receipt separately, not historical receipt deduction. FG handoff after all eligible MO Done, actual positive stock/reservation/native proofs.
- Final Packing SO direct & SO Paket first (full or explicit exception), RO Paket next, ordinary RO last. Ordinary RO prorata shortage **and surplus** by original ordering stores, may exceed RO or receive 0; latest owner restored Fase1 behavior, superseding older no-auto-surplus proposal. No invented destination. Allocation editable within legal actual supply.
- Date-slot is logical delivery identity, not physical production timestamp. Expired not automatically rescheduled/cancelled or stock returned. Physical lot/batch tracking deferred by owner; no automatic new lot feature. WIP planning is a separate stock cycle.
- Native DO and receipt preserve original demand, actual sent, actual received, exception variance. No automatic correction of discrepancies. Anti-fraud separation investigator vs executor for correction; native Scrap/Adjustment separately.

Sources: [three consolidations](HANDOVER_2026-11-25_FASE2_TIGA_KONSOLIDASI_SO_FIRST.md), [freeze](CHECKPOINT_2026-11-25_FASE2_TIGA_KONSOLIDASI_SO_FIRST_FREEZE.md), [QA handover](CHECKPOINT_2026-11-27_FASE2_DESIGN_COMPLETE_QA_HANDOVER.md), [inter-kitchen](CHECKPOINT_2026-11-27_MR_INTER_KITCHEN_HANDOVER.md), [latest prorata](CHECKPOINT_2026-11-27_AUTO_ALLOCATION_GUI_PASS_RECEIPT_HANDOVER.md), [yield/scrap](CHECKPOINT_2026-12-11_FASE2_MO_YIELD_DEV_DEPLOY_HANDOVER.md), [component/scrap navigation](DESIGN_2026-12-12_FASE2_COMPONENT_CONSUMPTION_AND_SCRAP_NAV.md), [labels](DESIGN_2026-12-12_FASE2_UNIVERSAL_DELIVERY_SCHEDULE.md), [reporting](DESIGN_2026-12-12_FASE2_REPORTING_RO_SO_TO_STORE.md), [WIP checkpoint §2](CHECKPOINT_2026-12-12_WIP_MANAGEMENT_DESIGN.md).

## 6. Reporting — freeze additions; 3/3 installed DEV
Addon ya_capacity_reporting v19.0.1.0.5, live candidate c8a3b4d865ad37eec3033ca57311223494a139a3.
| Perspective | Status |
|---|---|
| Evaluasi Pemenuhan RO Toko | Installed; owner OK, source 23 rows staged PASS; prior full pivot deployment log not independently received; exact live baseline bytes/version later verified. |
| Evaluasi Material Produksi | DEV PASS, 170 rows, 4380 valid aggregate checks; 102 mixed suppressed, 1444 known zeros. |
| Evaluasi Hasil Produksi | DEV PASS, 15 MOs (14 MO1/1 MO2), 410 valid aggregate checks, 72 mixed suppressed, 10 unknown receipts blank, 117 known zeros; owner good. |
Common List/Pivot, day/week/month, SKU/name, logical date YYYY-Mon-DD and slot, same SKU/UoM/company totals only, unknown vs zero separated. No stock balance aggregation. Existing models/views preserved; QA rows rolled back; no business writes. Latest DEV backup production /home/feri/backup-fase2-production-report-pivot.cK6fbmOK. Checkpoint 8ba11c0526fdb375fc5f3255f1205a5eab32dc92, [reporting sections 1–21](DESIGN_2026-12-12_FASE2_REPORTING_RO_SO_TO_STORE.md).
Limitations: GUI separate evidence incomplete; broader role ACL, RO Paket reporting, inventory historical MR without decision excluded, native shortage/zero/pending report cases and production under-yield/unfinished/draft-scrap/zero-net/PCK loss report cases not independently observed. Synthetic report fixtures prove aggregation, not native source behavior. No reporting UAT deployment. Freeze feature additions; use normal testing to close evidence gaps without repeating unaffected PASS.

## 7. ACTIVE SCOPE — WIP Management (design only)
Owner scope: plan WIP production per kitchen, manufacture WIP, transfer WIP between kitchens when needed, scrap WIP damaged during production. Owner correction 13 Dec: **WIP is identified by existing product category, BoM and producing kitchen already configured.** Master mapping is not a new master-building project. Use existing product/BoM/UoM/kitchen/stock and native transactions; verify only relevant data/ambiguities read-only if required. No re-import or wholesale audit unless specific problem.
Owner proposes Maximum Stock: WIP A stock20 max40, suggested15–20. Assistant proposal: gap20, editable Qty Buat15 or20, maximum per SKU/warehouse as planning target, optional minimum priority and historical usage forecast as evaluation of max. These are proposals; owner has not finalized min, exact calculation, projected demand horizon, max hard/soft cap, batching or approval authority. No fictitious max values. Keep simple initial UI; do not turn forecasting into compulsory engine.
**Actual new work:** Maximum Stock configuration (first check existing native config), WIP Planning suggestion and approved MO release. Adapt existing material requirement as needed, use native MO/stock/Scrap and existing multi-scrap/navigation if compatible. Native inter-kitchen transfer already part of project, not new stock engine. Review scope of existing FG gates, component consumption and MR source routing; do not expand blindly. Standalone WIP stock cycle first; integrate with FG without changing approved Full/Shortage/closing flow. WIP cost, loss and valuation are integral; zero output and reject handling must not double-count.
Next: agree max-only vs min/max and exact stock/commitment/batch basis using existing category/BoM/dapur. Verify actual master only to ground WIP design; do not rebuild. No WIP addon/code/config/transaksional change yet. Read [active WIP checkpoint](CHECKPOINT_2026-12-12_WIP_MANAGEMENT_DESIGN.md); its earlier WIP01 audit-heavy proposal narrowed by owner correction.

## 8. Remaining business scope and QA backlog (not a new approved ordering)
| Area | Status / outstanding |
|---|---|
| WIP Management | ACTIVE, design as §7. |
| Consignment / Konsinyasi | Master category/warehouse known; dedicated receipt/stock ownership/settlement/accounting and allocation workflow not completed; not MO by default. |
| POS & toko retail | Product flags/native POS available, operational flows/testing deferred; sales, payment, stock and accounting reconciliation need validation. |
| Retur / rusak / stock discrepancy | Native mechanisms and partial receipt differences exist; exception/reconciliation, roles, correction evidence and remaining transit must be finalized. Damaged goods separated and scrapped per approved policy, not ordinary return. |
| Customer confirmation / Invoice / AR | Customer documentary receipt confirmation (no second stock move), DO early publication, links/print invoice & collections/tempo and signed proof have backlog; verify latest source before determining gaps. Native invoice not evidence full workflow. |
| Inventory/Manufacturing accounting, HPP | Vendor bill and native MO costing tests PASS in scope; end-to-end valuation/GL/HPP/WIP/POS/consignment and reconciliation not certified. Odoo19 posting timing differs from older versions; no invented journal assumptions. |
| Financial closing | Period closing and financial statements end-to-end not proven; tax/company configuration/official logo decisions deferred in earlier handoff. |
| Remaining QA Fase2 | 420 BoM review, package and complex role/ACL, source edge cases §6, concurrent/cross-slot claims, expired open commitments, all-zero net/batch, customer DO/print/signature and receipt exceptions; verify live gap before work. No repeat existing PASS. |
| Final UAT & Go Live | Departmental acceptance, data migration, cutover/rollback, roles and reconciliation, production rollout still not certified. Existing parallel operational test described by owner (limited real transactions daily following same chain) does not prove all latest DEV changes on UAT. No fixed Go Live date. |
Owner sets subsequent priorities. Do not interpret backlog as permission to implement all at once. Before revisiting outstanding scope, read the existing private decision register and relevant blueprint: outstanding implementation is not the same as undecided business policy.

## 9. Repository addon inventory (19 manifest directories on main)
A source folder is not proof of installed version or QA in a particular DB.
| Addon | Function / evidence |
|---|---|
| ya_purchase_multi_uom | Multi-UoM purchasing; historical test PASS |
| ya_integer_quantity | Integer controls; historical module test PASS |
| ya_purchase_discount | PO discount; test PASS |
| ya_partner_phone2 | Second phone; installed/tested historically |
| ya_multi_uom_receiving | Physical receipt conversion; test PASS |
| ya_purchase_reports | Purchase/receipt/bill reports; test PASS |
| ya_scrap_multi | Multi-SKU native scrap; original MRP test PASS, RO_SO scope to verify |
| ya_production_planning | Planning import/publish/capacity; built/tested |
| ya_store_ro | RO store/core consolidation; Fase1 owner PASS |
| ya_package_store_ro | RO Paket/source expansion; built, package QA outstanding |
| ya_material_requirement | Material demand and native transfer; integrated tests |
| ya_finished_packing_transfer | Kitchen FG native handoff; integrated tests |
| ya_packing_store_delivery | Store dispatch/transit/receipt; integrated tests |
| ya_sale_production_capacity | Fase2 SO capacity and integrated MO/Packing/DO; targeted native/DEV proofs |
| ya_workflow_navigation | Operator menu structure; built |
| ya_mo_component_consumption | Plan/actual basis; DEV PASS, review remainder |
| ya_mo_scrap_navigation | Native scrap shortcut; DEV PASS, GUI scope to verify |
| ya_capacity_reporting | Three reports live DEV v19.0.1.0.5 |
| ya_delivery_schedule | HOLD — broad universal design not authorized for install; final narrow origin patch elsewhere |
Native Odoo/OCA modules are separate from these custom addons. Do not install all folders by default.

## 10. Environment and workflow guard
DEV host odoo19c / user feri / repo ~/odoofromzero / DB erp-yussyakmal-mrp-test-RO_SO / service odoo19 / config /etc/odoo19.conf / Python /opt/odoo19/venv/bin/python3 / bin /opt/odoo19/odoo/odoo-bin / active addons /opt/odoo19/custom-addons.
UAT erp-19632 distinct server even with same DB name; no implicit authorization. Original test DB erp-yussyakmal-mrp-test, purchasing test erp-yussyakmal-integer-test, original main erp-yussyakmal: historical, not target for current DEV. Do not ask repeatedly what is already documented. Never treat pull as install. Use GitHub main scripts, short Feri commands, redirect long log to ~/name.txt 2>&1, tail -n 15/25; full log only when needed. Backup before explicit apply, exact baseline checks, narrow upgrade, rollback QA, no production data writes without authorization. Read [addon workflow](SKILL_ODOO19_ADDON_WORKFLOW.md). No public upload of private masters or credentials.

## 11. Mandatory session prompt (stable)
"Lanjutkan ODOO FROM ZERO — YA Bakery, Odoo 19 Community. WAJIB membaca doc/MASTER_PROJECT_STATUS.md di repository public yussyakmal-dotcom/odoofromzero main terlebih dahulu, lalu README dan referensi bisnis internal di repository private yussyakmal-dotcom/ya-bakery-internal main, khususnya AS-IS, TO-BE, handover dan decision register terkait scope aktif. Pahami keseluruhan proyek, modul yang sudah dibangun, keputusan bisnis, hasil testing, pekerjaan outstanding dan checkpoint aktif. Jika akses private tidak tersedia, laporkan keterbatasan; jangan menebak keputusan bisnis. Jangan salin data internal ke public, jangan clone repo private ke server Odoo. Jangan mengulang pekerjaan yang sudah selesai atau mengubah desain tanpa persetujuan. Protect What Has Passed. Perbarui MASTER_PROJECT_STATUS dan checkpoint aktif setiap milestone."

## 12. Maintenance
This is a living index, not a replacement for technical checkpoints. Every change must preserve historical evidence and list actual commit/target/test markers in relevant checkpoint. Update this file at every handoff, record unresolved business decisions separately from defects/QA gaps, and change active pointer only when owner changes priority. If evidence is missing, state missing; never fabricate completion percentages or production readiness.
