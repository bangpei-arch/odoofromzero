# MASTER PROJECT STATUS — ODOO FROM ZERO
**WAJIB DIBACA PERTAMA SETIAP PINDAH SESSION / HANDOVER.**
Pembaruan: 2026-Dec-13 WIB. Scope: YA Bakery, Odoo 19 Community, repository yussyakmal-dotcom/odoofromzero, main.
Status ini merangkum keputusan owner, source repository dan bukti terminal/GUI yang dilaporkan. Bukan audit live seluruh database atau sertifikasi Go Live. Dokumen ini harus diperbarui setiap milestone dan perubahan prioritas, bukan diganti dengan checkpoint sempit.

## 0. START HERE — urutan membaca
1. Baca file ini secara utuh sebelum mengusulkan desain, mengubah kode atau meminta audit.
2. Baca checkpoint aktif: [WIP Management](CHECKPOINT_2026-12-12_WIP_MANAGEMENT_DESIGN.md), termasuk koreksi owner terakhir tentang master WIP.
3. Baca checkpoint terkait dependency yang akan disentuh, melalui indeks rujukan di bawah; periksa source aktual sebelum coding. Catatan historis bukan status terkini.
4. Rekonsiliasi keputusan owner terbaru dengan status yang sudah terbukti. Jika ada konflik, tandai; jangan menghidupkan kembali proposal yang telah diganti. Jangan ulang tes PASS tanpa perubahan dependency atau alasan spesifik.
5. Setelah milestone, catat bukti, commit, DB/host, batas QA, next action pada checkpoint rinci DAN ringkas perubahan status di file ini. Update pointer checkpoint aktif bila scope berpindah. Jangan hilangkan backlog.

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

## 7. ACTIVE SCOPE — WIP Management (fixed recipe on higher output source ready)
Owner confirms scope 2026-Dec-13: **only WIP preparation, WIP manufacture, WIP movement, WIP scrap and WIP management analysis/reporting.** No workflow dependencies, triggers, or changes in processes outside this scope. WIP identified by existing product category; BoM and producing kitchen already configured. Reuse master; no master rebuild or broad audit.
- WIP planning is stock-based and occurs before finished-product MO. **Do not include finished-product MO demand, RO, SO, PP1, PP2, MR1/MR2 or delivery-slot demand as calculation parameters.** Do not add an integration phase with FG workflows. Native shared stock/valuation/accounting remain authoritative; ordinary WIP consumption elsewhere changes actual physical inventory naturally, not a special workflow coupling.
- Maximum Stock is a single editable parameter, with a dedicated configuration form; no validity periods, automatic seasonal changes or elaborate max scheduling for V1. Existing native orderpoint max is coupled to min/forecast/procurement; separate WIP-specific configuration selected for V1 source; no native orderpoint writes. No native auto-replenishment generated by WIP planning. Per SKU/producing kitchen target; use existing UoM.
- Latest owner correction supersedes auto-proposal: manual template per production date and kitchen, valid positive Max configuration; Reload Data WIP defaults all Jumlah Resep/Qty Buat to zero. Operator enters whole recipe count, blank/zero excluded from future production. Max is only a ceiling, not target. Draft implementation interprets it as Qty Buat <= snapshot Max per SKU per document, no deduction of physical stock or open WIP MO from the cap; both are reference only (MO Open optional hidden). Cumulative cross-document cap and future MO issue/revalidation rules not decided. No minimum required by owner; historical forecast only optional management analysis, never a daily production parameter. No invented values or forced automation.
- Scope: Maximum Stock configuration; WIP Planning; WIP material preparation (adapt native/existing mechanism where appropriate, not FG MR policy); native WIP MO; native inter-kitchen WIP transfer; WIP Scrap; WIP-only management reporting. WIP-specific scrap and cost/valuation checks must avoid double loss. Reuse native mechanisms and existing scrap features when compatible; no shared flow modifications.
Targeted Maximum Stock audit **PASS** (13 Dec DEV, read-only): 118 WIP Dapur active SKU / 69 normal BoM records / 10 warehouse codes; 171 Premix active SKU / 148 normal BoM records / 2 codes. BoM counts do not prove per-SKU coverage. One active manual native orderpoint with min/max zero; no populated WIP max targets evidenced. Dedicated isolated config installed and ORM rollback QA PASS on DEV. Current scope WIP Dapur only; Premix is a different category/workflow and is excluded from V1. Read private decision register update 2026-Dec-13 for process distinction. Source d19820e01ffa2ff74a25bbb19ec2042ddf3d366e: isolated ya_wip_management Maximum Stock model/menu, manual load of valid existing WIP/BoM/kitchen pairs, integer max 0=unconfigured, manager edit / operator read, company rule, repeat load preserves max. DEV install and rollback QA PASS on 13 Dec: 118 active WIP SKU, 69 covered/eligible pairs, 49 review, 0 ambiguous pairs; Premix rejected, max validation and idempotent load PASS. Backup /home/feri/backup-wip-maximum-stock.1NsY2W5V; service active; no existing addon upgrade or persistent business/config test writes. Ordinary operator runtime ACL not tested (no eligible existing actor), static ACL only. Owner reports GUI visible and some actual Maximum Stock values already entered (13 Dec); exact count, values and per-row persistence not independently audited. Preserve all existing config; no reseed/reinstall. Owner subsequently requires Maximum Stock in multiples of one BoM recipe, with Qty 1 Resep visible. Owner further requires integer Qty 1 Resep display and direct Jumlah Resep input. Latest source 1a9cbecaae39a88fffee20d4f8b16276fd5ca37f, v19.0.1.0.2, supersedes v1.1 candidate. Owner reports revised maximum configuration input OK on 13 Dec; GUI acceptance reported, exact deployed version and focused upgrade/rollback terminal evidence not separately supplied. Count integer, max readonly UI, native stored maximum = count × recipe, computed count from valid existing max; invalid prior max untouched until corrected. Preserve existing values; invalid nonmultiple status Koreksi Max, no automatic rounding. Qty converted into stock UoM without rounding; genuinely fractional/incompatible recipe requires review under existing integer SOP. Freeze accepted configuration UX; do not reinstall or reset values. WIP Planning draft source ready; see §§14–17 active checkpoint. Do not silently exclude 49 from eventual coverage or change master; targeted review of exact reasons later, no blanket audit. See WIP checkpoint §§9–25. New isolated addon ya_wip_planning v19.0.1.0.0, source 3834936888c73f091e0d27255150290bb19741df: draft document per kitchen and production date, automatic number/planning date, native stock snapshot, UoM visible, whole recipe count editable. Earlier automatic floor/open MO deduction superseded by manual template and explicit per-document Max cap. No external workflow inputs, no actual MO/stock/material issuance. Owner reached GUI and reported Validation Error 'Isi Dapur dan Tanggal Produksi saja.' on Muat Data after header filled. Initial DEV install terminal markers not supplied. Native web client initializes empty line_ids during create; strict custom whitelist rejects it (source-confirmed likely cause, actual RPC payload not captured). Patch 5e36407ed2f2b421c2d320965692326c4acc9fc1, planning v19.0.1.0.1 source ready. Latest patch 5b483082fed75663cfe65ffa6cce513416eed5af, planning v19.0.1.0.3, incorporates manual template v1.2 and prior native web_save fix. Reload visible after date/kitchen, zero default, blank normalized zero, selected SKU count, server rejects count above Max/recipe. Existing drafts untouched, reload explicitly before use if created under automatic proposal. Targeted script/upgrade_wip_planning_template_dev.sh --apply supports exact installed v1.0/v1.1/v1.2; backup and focused rollback QA next. Latest owner adds per-SKU material method Full Requirement or Shortage Requirement. Source acd0b033849d9ba9922b036c4904c4fe301246ab, planning v19.0.1.0.4 supersedes .3. Full = entire BoM need supplied from CDC/Stock; Shortage = use eligible kitchen stock, request only shortfall. Method stored per draft line, initially blank (no default selected by assistant); positive quantity can be saved incomplete in draft, future issue must require explicit method and exclude zero rows. Reload confirmation resets quantity and method. No actual material computation, stock allocation or issuance yet, no changes to FG MR1/MR2. Same upgrade script supports exact .0–.3 baseline and compares old fields; new nullable method blank for existing drafts. DEV installation version confirmed by actual terminal 13 Dec: ya_wip_planning installed 19.0.1.0.4, ya_wip_management installed 19.0.1.0.2, odoo19 active. Second upgrade stopped at expected baseline guard; first execution log overwritten. Focused runtime QA markers not recovered, do not claim QA PASS or rerun upgrade. Owner now requires Draft -> Confirmed immutable before Material Requirement. New source 8e1ca6d985230941337049f3b4f6bf2331ea4eed, planning v19.0.1.0.5, targeted upgrade pending. Confirm validates positive rows with method, fresh matching Max/recipe/UoM, freezes native BoM gross component evidence, confirmation actor/time; server guards header/line edits, reload, delete, state change, repeat confirm. No reset button or automatic MR/MO/stock action. Existing drafts unchanged. Draft write fence on parent serializes mutations, true concurrent test not yet run. Confirmed evidence is next MR source; Full gross and Shortage eligible kitchen stock residual allocation/CDC request preview remain next phase. Owner further requires zero-quantity template records physically deleted at successful Confirm (not merely hidden). Latest source 818d2c9d2389c070e6de32c82cbf5ea068b7a4f6, planning v19.0.1.0.6 supersedes .5. After validations and gross BoM snapshot, unlink zero lines while still draft, then confirm in same savepoint. Failed confirmation preserves all draft rows; historical confirmed records not changed. Existing config and drafts preserved at upgrade. Same targeted runner supports exact installed .4 or .5; .6 runtime QA pending. See §§18–23. Draft whole-recipe cap implemented; confirmation gate source ready, cumulative cap, actual MR allocation/issue authorization and MO revalidation remain open. Read [active WIP checkpoint](CHECKPOINT_2026-12-12_WIP_MANAGEMENT_DESIGN.md), latest scope override. Do not revive earlier FG integration, projected FG demand or seasonal max proposals.

Latest actual DEV version verification (2026-Dec-13, Feri PostgreSQL output): ya_wip_planning installed 19.0.1.0.6, ya_wip_management installed 19.0.1.0.2. This supersedes earlier .4 installed-version status. Do not run install/upgrade again. Owner reports 'comfirmed sudah ok' 13 Dec: accept Confirmed GUI by owner report and freeze planning UX; no reinstall, upgrade or repeat accepted GUI test. Focused rollback terminal markers not supplied; no independent full functional QA claim. Next scope Material Requirement WIP based solely on confirmed gross evidence and per-SKU Full/Shortage. Proposed single consolidated row per material in native stock UoM, gross Full plus gross Shortage minus eligible kitchen stock applied only once to Shortage. Header source planning/date/kitchen/CDC source. Native actual stock and outstanding commitments checked before issue, no duplicate deduction or double issue. Exact location, eligibility of free stock vs outstanding commitments, MR document/issue and readiness policy not yet approved or implemented. See §25. No MR/MO issuance yet.


Material Requirement WIP preview **DEV INSTALLED; THREE GUI CORRECTIONS ACCEPTED** (20edb686fd4b413c493846affdcf0e4a088ef080). Owner confirmed consolidation of Full and Shortage in one row per material. Isolated `ya_wip_material_preview` adds a button on Confirmed via view inheritance; existing addon versions and confirmed evidence preserved. Preview reads physical stock less native reservations in the same-company internal kitchen Stock subtree, excluding owner-assigned stock, and shows how much that snapshot could cover for Shortage. This estimate does not account for unreserved commitments and must not be used to issue a transfer. Installed on odoo19c / erp-yussyakmal-mrp-test-RO_SO at repository revision 7c6a895. Feri reported service active and `DEV_WIP_MATERIAL_PREVIEW_INSTALLED`; focused GUI and calculation on actual Odoo data pending. See active checkpoint §§26–27. Preview UX revision v19.0.1.0.1 installed on DEV with service active after preflight correction. Owner accepted all three GUI corrections: visible primary button, whole-number Qty display, and editable source with CDC/Stock default and alternative kitchen Stock. Freeze accepted preview UX. Active scope is WIP requests in the same native Internal Transfers queue used for standard stock operations. Owner requires demand visibility when the source is short, and full quantities on every line before stock is moved. v19.0.1.0.4 source ready. Material Requirement confirms one native picking immediately at full Demand, follows the source operation's native reservation policy, and blocks partial or physically insufficient validation and backorders for WIP. CDC uses native Picking Operations when ready. Uses the WIP counter, warehouse codes and production date in Source Document. Owner reports material transferred CDC → ASN on WIP-01-CDC-ASN-2026-Dec-14. This confirms the readable label and one completed transfer by owner report. Exact installed version, waiting/shortage validation cases and Picking Operations PDF still need evidence. See active checkpoint §§32–37. Draft native WIP MO v19.0.1.0.5 source ready, one order per SKU from Confirmed Planning after its material transfer is Done or current kitchen stock covers the entire Shortage request. No automatic MRP confirmation or inventory posting. Owner supplied an Odoo row reporting ASN/MO/00140 Done for [11076] WIP filling Jamur, 18,000 Gram, origin WIP/00001. Owner also supplied the Done output move for 18,000 Gram from Production to ASN/Stock. Component consumption moves, net stock and valuation are not evidenced by that output row. See active checkpoint §§38–41. Owner proceeded to standalone WIP buffer transfers between kitchens or warehouses, followed by WIP reports. v19.0.1.0.6 source ready for native Internal Transfer WIP and read-only Stok WIP / Riwayat Pergerakan WIP. Owner confirmed Internal Transfer WIP and Report WIP are OK on 2026-Dec-14 WIB. Exact installed version and detailed test evidence were not separately supplied. See §§42–43. v19.0.1.0.7 protects recipe quantities on the first production posting of a linked WIP MO when actual output exceeds confirmed Qty Buat. Odoo still posts actual consumption when explicitly entered. Source ready, DEV acceptance pending, see §44. v19.0.1.0.8 makes frozen Qty Rencana WIP and editable Qty Hasil Aktual distinct on linked native MO, with recovery for mistaken draft demand. Source ready, see §45. Owner supplied GUI evidence for ASN/MO/00141: 1,900 / 1,800 Gram output with all eight component quantities unchanged. Posting not evidenced. See §46.

## 8. Remaining business scope and QA backlog (not a new approved ordering)
| Area | Status / outstanding |
|---|---|
| WIP Management | ACTIVE, Maximum Stock and WIP Planning Confirmed accepted in GUI; Material Requirement preview installed on DEV and three GUI corrections accepted; Standard Internal Transfers queue for WIP source ready, one completed CDC → ASN transfer and label confirmed by owner report. Pending transfer scenarios see §37. Draft MO implementation and reported output see §§38–41. Standalone buffer transfers and read-only stock reports accepted by owner, see §§42–43. Fixed recipe on increased WIP output verified before posting on ASN/MO/00141 by owner evidence, see §§44–46. |
| Consignment / Konsinyasi | Master category/warehouse known; dedicated receipt/stock ownership/settlement/accounting and allocation workflow not completed; not MO by default. |
| POS & toko retail | Product flags/native POS available, operational flows/testing deferred; sales, payment, stock and accounting reconciliation need validation. |
| Retur / rusak / stock discrepancy | Native mechanisms and partial receipt differences exist; exception/reconciliation, roles, correction evidence and remaining transit must be finalized. Damaged goods separated and scrapped per approved policy, not ordinary return. |
| Customer confirmation / Invoice / AR | Customer documentary receipt confirmation (no second stock move), DO early publication, links/print invoice & collections/tempo and signed proof have backlog; verify latest source before determining gaps. Native invoice not evidence full workflow. |
| Inventory/Manufacturing accounting, HPP | Vendor bill and native MO costing tests PASS in scope; end-to-end valuation/GL/HPP/WIP/POS/consignment and reconciliation not certified. Odoo19 posting timing differs from older versions; no invented journal assumptions. |
| Financial closing | Period closing and financial statements end-to-end not proven; tax/company configuration/official logo decisions deferred in earlier handoff. |
| Remaining QA Fase2 | 420 BoM review, package and complex role/ACL, source edge cases §6, concurrent/cross-slot claims, expired open commitments, all-zero net/batch, customer DO/print/signature and receipt exceptions; verify live gap before work. No repeat existing PASS. |
| Final UAT & Go Live | Departmental acceptance, data migration, cutover/rollback, roles and reconciliation, production rollout still not certified. Existing parallel operational test described by owner (limited real transactions daily following same chain) does not prove all latest DEV changes on UAT. No fixed Go Live date. |
Owner sets subsequent priorities. Do not interpret backlog as permission to implement all at once.

## 9. Repository addon inventory (22 manifest directories on main)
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
| ya_wip_management | Maximum Stock configuration DEV install/rollback QA PASS; owner revised GUI OK, partial max entry reported |
| ya_wip_planning | Manual template / Max cap / per-SKU material method installed DEV v19.0.1.0.4; confirmation lock and zero-row cleanup v19.0.1.0.6 DEV installed, owner Confirmed GUI accepted, focused QA markers unavailable, no issue workflow |
| ya_wip_material_preview | Material Requirement WIP v19.0.1.0.1 installed on DEV and accepted for three GUI corrections; v19.0.1.0.6 buffer transfers and stock reports accepted by owner. v19.0.1.0.8 fixed recipe and distinct plan/actual Qty source ready |
| ya_delivery_schedule | HOLD — broad universal design not authorized for install; final narrow origin patch elsewhere |
Native Odoo/OCA modules are separate from these custom addons. Do not install all folders by default.

## 10. Environment and workflow guard
DEV host odoo19c / user feri / repo ~/odoofromzero / DB erp-yussyakmal-mrp-test-RO_SO / service odoo19 / config /etc/odoo19.conf / Python /opt/odoo19/venv/bin/python3 / bin /opt/odoo19/odoo/odoo-bin / active addons /opt/odoo19/custom-addons.
UAT erp-19632 distinct server even with same DB name; no implicit authorization. Original test DB erp-yussyakmal-mrp-test, purchasing test erp-yussyakmal-integer-test, original main erp-yussyakmal: historical, not target for current DEV. Do not ask repeatedly what is already documented. Never treat pull as install. Use GitHub main scripts, short Feri commands, redirect long log to ~/name.txt 2>&1, tail -n 15/25; full log only when needed. Backup before explicit apply, exact baseline checks, narrow upgrade, rollback QA, no production data writes without authorization. Read [addon workflow](SKILL_ODOO19_ADDON_WORKFLOW.md). No public upload of private masters or credentials.

## 11. Mandatory session prompt (stable)
"Lanjut ODOO FROM ZERO YA Bakery Odoo19 Community. WAJIB buka dan baca doc/MASTER_PROJECT_STATUS.md di yussyakmal-dotcom/odoofromzero main terlebih dahulu, kemudian checkpoint aktif dan rujukan dependency. Jangan kehilangan big picture. Pisahkan keputusan owner, desain, source, DEV/UAT/GUI evidence. Protect What Has Passed. Jangan ulang tes atau ubah master/modul yang sudah selesai tanpa alasan. Feri menjalankan script dari GitHub main. Ikuti scope aktif dan perbarui MASTER_PROJECT_STATUS setelah milestone."

## 12. Maintenance
This is a living index, not a replacement for technical checkpoints. Every change must preserve historical evidence and list actual commit/target/test markers in relevant checkpoint. Update this file at every handoff, record unresolved business decisions separately from defects/QA gaps, and change active pointer only when owner changes priority. If evidence is missing, state missing; never fabricate completion percentages or production readiness.
