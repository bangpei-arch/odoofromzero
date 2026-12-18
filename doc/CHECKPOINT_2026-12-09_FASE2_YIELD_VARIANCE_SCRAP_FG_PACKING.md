# CHECKPOINT — FASE 2: SELISIH HASIL PRODUKSI, SCRAP, DAN PRODUK JADI KE PACKING

**Tanggal checkpoint:** 2026-12-09 (Asia/Jakarta)  
**Project:** ODOO FROM ZERO — YA Bakery, Odoo 19 Community  
**Repo sumber:** `bangpei-arch/odoofromzero` — branch `main`  
**Status:** **AUDIT UAT READ-ONLY + KEPUTUSAN DESAIN OWNER; BELUM IMPLEMENTASI, BELUM PASS UAT PERBAIKAN.**  
**PENTING:** **Implementasi dan perbaikan wajib dilakukan lebih dulu di ENVIRONMENT DEVELOPMENT AWAL**, bukan langsung pada UAT `erp-19632`; hasil commit diuji lebih dulu dan baru setelah itu dideploy secara terkendali ke UAT. Production dan Fase 1 tidak disentuh.

> **Baca sebelum kerja:** [Handover aktif tiga konsolidasi](HANDOVER_2026-11-25_FASE2_TIGA_KONSOLIDASI_SO_FIRST.md), [checkpoint desain SO-first](CHECKPOINT_2026-11-25_FASE2_TIGA_KONSOLIDASI_SO_FIRST_FREEZE.md), [checkpoint kumulatif RO/SO](CHECKPOINT_2026-11-25_FASE2_RO_SO_CLONE.md), dan [handover Fase 1 RO→Toko](HANDOVER_ODOO_FROM_ZERO_2026-11-23_RO_TO_STORE_PASS.md). Jangan membaca perbaikan MO→Packing sebagai flow yang berdiri sendiri; tetap jaga PP1→MO1→PP2→MO2 opsional→PCK→Post Produksi→DO→Store Receipt.

## 1. Keputusan owner terbaru — aturan bisnis yang mengikat

1. **MO1 maupun MO2 dapat menghasilkan kuantitas barang jadi berbeda dari Qty rencana**: hasil kurang atau lebih adalah variasi riil produksi, tidak otomatis kesalahan sistem.
2. **Dua keadaan yang harus didukung:** hasil kurang, misalnya produk rusak; dan hasil **lebih** karena takaran/cetakan menghasilkan lebih banyak unit. Perbedaan kecil secara operasional biasanya **di bawah 1% secara keseluruhan** menurut owner; ini *observasi bisnis*, belum metrik terverifikasi oleh audit database.
3. **Jangan gunakan batas 1% sebagai hard stop otomatis**. Varians 1 unit pada MO 30 unit = 3,33% pada MO tersebut, walau secara total batch dapat <1%. Persentase menjadi KPI/evaluasi, bukan alasan sendiri memblokir pergerakan stok.
4. **Scrap produksi harus terintegrasi dalam addon `ya_sale_production_capacity`, dengan akses dari MO1 dan MO2**; gunakan satu mekanisme/registrasi scrap konsisten, bukan dua subsistem. Implementasikan melalui **transaksi native `stock.scrap`** atau mekanisme native setara yang diverifikasi terhadap skema Odoo 19 aktual; bukan edit diam-diam ke stock.quant.
5. **Pisahkan `planned`, `finished actual`, `scrapped`, `available to transfer`, `received in PCK`, `PCK free/eligible`, dan `final allocated`.** Tidak boleh menyamakan angka-angka itu.
6. **MO Done dengan output kurang/lebih yang sah tidak otomatis memblokir seluruh batch**. Tampilan harus menunjukkan varians dan alasannya; `Perlu Perhatian` yang memblokir hanya untuk **anomali belum terjelaskan/belum direkonsiliasi**, atau pelanggaran integritas/rute/stock/lock/reservasi.
7. **Transfer Dapur→PCK hanya untuk Qty yang benar-benar ada dan boleh dipindahkan**. Jangan menaikkan hasil 29 menjadi 30 agar lolos validasi; jangan menghapus atau mengubah snapshot PP1/PP2 yang sudah frozen. Kelebihan fisik tidak boleh dihitung sebagai stok bila belum dibukukan dengan native finished move.
8. **Setelah PCK:** prioritas **SO pelanggan (langsung + komponen Paket) → RO Paket toko → RO toko biasa**. SO shortage membutuhkan exception/stop; RO boleh partial atau 0. Kelebihan output produksi tidak otomatis menjadi jatah tambahan toko atau DO; jangan menghidupkan prorata surplus Fase 1 pada final Fase 2.
9. **Perubahan dilakukan terlebih dulu pada DEVELOPMENT AWAL**, kemudian test, review commit GitHub, baru deploy UAT yang disetujui. **Server UAT baru adalah lingkungan audit/bukti, bukan tempat hotfix langsung.**

### Perbedaan skenario yang tidak boleh dicampur

| Contoh | Rencana MO | Finished native Done | Scrap native setelah output Done | Layak ditransfer (jika bebas/tersedia) | Catatan |
|---|---:|---:|---:|---:|---|
| Normal | 30 | 30 | 0 | 30 | Tidak ada varians |
| Output aktual kurang | 30 | 29 | 0 | 29 | Varians hasil -1; **jangan asumsi scrap** |
| Produksi penuh lalu scrap di dapur | 30 | 30 | 1 | 29 | Native scrap harus membuktikan 1 hilang dari dapur |
| Produksi lebih karena cetakan | 30 | 32 | 0 | 32 | +2 harus tercatat di native finished move; cek konsumsi bahan |
| Scrap setelah diterima PCK | 30 | 30 | 1 di PCK | 30 sudah ditransfer; free PCK turun menjadi 29 | Jangan hitung potongan scrap dua kali |

Catatan: angka tabel ilustrasi untuk desain, bukan data transaksi selain audit aktual MO di bagian 2. *Qty layak transfer* harus ditentukan dari bukti MO, scrap, lokasi fisik dan reservasi; perhitungan `actual - scrap` bukan izin untuk mengabaikan transfer atau klaim stok lain. Scrap sebelum barang jadi dibukukan bisa direpresentasikan sebagai hasil produksi hanya 29 (dan catatan kehilangan proses), **jangan otomatis membentuk transaksi scrap barang jadi tambahan bila barang 1 tidak pernah masuk stok**. Kebijakan pencatatan scrap bahan/proses saat MO aktif masih perlu verifikasi skema native.

## 2. Bukti audit nyata dari UAT baru (2026-12-08; READ-ONLY)

**Server bukti:** `erp-19632` (Odoo 19 Community, service `odoo.service`, user `odoo`); Python `/opt/odoo/venv/bin/python3`, config `/etc/odoo.conf`, custom addons `/opt/odoo/custom-addons`.  
**DB yang teridentifikasi dari `pp1_native_sources.py`:** `erp-yussyakmal-mrp-test-RO_SO`.  
**Jangan menganggap path/server UAT ini sama dengan development awal; identitas development belum diverifikasi pada audit ini.**

Ringkasan 3 batch `production_ok` dengan snapshot Design B:

| Batch | PP2 finalized | MO1 Done | MO2 Done | Picking ke PCK | Status tampilan |
|---|---|---:|---:|---|---|
| `Packing 2026-Dec-12 S1` | Ya | 202 | 0 | 0 | **review / Perlu Perhatian** |
| `Packing 2026-Dec-01 S1` | Ya | 3 | 0 | 3 Done | transferred |
| `Packing 2026-Nov-30 S1` | Ya | 2 | 1 | 3 Done | transferred |

Pada batch **2026-Dec-12 S1**, audit semua 202 MO1 Done menemukan **tepat 1 selisih**:

| Bukti | Nilai |
|---|---|
| MO | `PST/MO/00052` |
| Produk | `[12301] Almond Choco Croissant Size M Cafe Supply` |
| Dapur / lokasi selesai | Dapur Pastry / `PST/Stock` |
| Planned | **30 Pcs** |
| Native finished move | `3927`, **Done 29 Pcs** |
| Physical `PST/Stock` saat audit | **29 Pcs** |
| Native reserved quantity | **0 Pcs** |
| Perbedaan output | **-1 Pcs** |
| Bukti scrap? | **BELUM DIAUDIT / TIDAK BOLEH DIASUMSIKAN** |
| Transfer batch ke PCK | **Belum ada** |

Audit memakai Odoo shell read-only; satu percobaan awal dengan `search([('name','=', ...)])` gagal karena `ya.packing.batch.name` computed non-stored; query diperbaiki dengan filter `delivery_date` dan nama di Python. Tidak ada bukti perubahan data oleh audit.

**Kesimpulan terbukti:** status `review` kasus ini disebabkan `actual 29 != planned 30` pada MO Done, bukan karena MO belum Done, bukan pula bukti scrap. Angka physical 29 di lokasi adalah snapshot stok per SKU saat audit, **bukan hak stok khusus MO** atau izin transfer tanpa validasi semua batch.

## 3. Titik penolakan dalam kode saat audit; membutuhkan perbaikan TERKOORDINASI

### A. Tampilan Produk Jadi ke Packing

File `addons/ya_sale_production_capacity/models/finished_packing_display.py`:
- `_compute_ya_fg_display` menandai `matches=False` ketika `abs(actual-plan)>1e-7`, meskipun MO `done`.
- Maka status `review` muncul; XML `views/finished_packing_display_views.xml` menyembunyikan tombol `Pindahkan ke Packing` kecuali `ya_fg_display_status == 'ready'`.
- Status `review` juga mungkin terjadi karena transfer/receipt mismatch atau jumlah picking tidak sesuai; **jangan mengubah semua kondisi review menjadi ready**.

### B. Integrasi native transfer Fase 2

File `addons/ya_sale_production_capacity/models/finished_packing_integration.py`:
- `action_ya_fg_move_to_packing` mensyaratkan PP2 finalized, MO1/MO2 Done, hubungan BoM/rute/company benar dan validasi `abs(actual-qty)>1e-7 or abs(planned-qty)>1e-7`; jadi kasus 29/30 akan ditolak walaupun tombol dibuka.
- MO1 menggunakan mekanisme `super().action_ya_fg_move_to_packing()` dari `ya_finished_packing_transfer`; MO2 memakai helper transfer native sendiri. Satu aksi atomik; harus tetap mencegah transfer parsial/dobel.
- `_ya_fg_validate_native_picking` menggunakan native confirm→assign→verifikasi reservasi/move line→picked→validate. **Jangan bypass reservation atau buat qty manual palsu**.
- File base `addons/ya_finished_packing_transfer/models/finished_packing.py` mengumpulkan `move_finished_ids` Done dan memindahkannya per dapur; kode ini sendiri harus dikaji untuk dampak scrap/stok bebas, WIP, partial, overproduction, dan transfer lintas MO bersama sebelum patch.

### C. Pasokan final PCK

File `addons/ya_sale_production_capacity/models/final_packing_supply.py`:
- `output()` menjaga integritas **native MO planned == frozen qty** dan **native actual == frozen qty**; syarat kedua menolak 29/30.
- `picking_qty()` mengharuskan bukti picking `done` sesuai rute. MO1 picking per batch/dapur; MO2 picking per release line.
- `slot_supply_upper_bound=min(receipts[pid],free)`; ini **hanya upper bound**, bukan alokasi/otoritas yang boleh dijanjikan lintas slot.
- Perlu ganti konsep `planned == actual` dengan kontrak **frozen plan tetap identik, actual direkonsiliasi ke bukti native dan stok/scrap**; receipt PCK harus sama dengan **qty transfer sah**, tidak otomatis sama dengan semua finished output jika ada scrap di dapur.
- Jangan mengubah `min(receipts,free)` menjadi stok yang diklaim/reserved otomatis. Kasus scrap setelah penerimaan PCK harus tercermin dalam free PCK tanpa mengubah histori receipt Done.

### D. Review Post Produksi dan DO downstream

- `final_packing_demand.py` membaca supply dari fungsi C, memperluas kebutuhan SO Paket/RO Paket, menjaga PP1 frozen dan ledger SO. Menghasilkan `preview_only=True`, `operational_allocation_allowed=False` pada pembacaan demand; **belum bukti native E2E aman**.
- `final_packing_proposal_rules.py` memvalidasi template proposal dengan `source_digest` dan batas supply, SO harus full; juga ada `ro_prorata_v1` dalam source. Periksa konsistensi dengan freeze owner **tidak otomatis prorata/menyalurkan surplus** untuk final Fase 2; jangan diam-diam mengubah kebijakan alokasi antartoko.
- `final_packing_review.py` menyimpan review evidence/digest; `final_packing_release.py` revalidasi sumber/digest, membuat native Paket assembly/reservasi dan tidak langsung menerbitkan DO. Jangan lewati recheck tersebut.
- `ya_packing_store_delivery` dan customer delivery perlu dites lanjutan untuk angka 29 dan 32 agar tidak menghasilkan double claim, stock negatif, atau fake stock.

## 4. Desain koreksi — target, bukan klaim implementasi

**Satu konsep bernama sementara: `Production Yield Variance & Scrap Handling` dalam addon `ya_sale_production_capacity`.**

### Status & UI

- MO1 dan MO2 memiliki akses **Scrap** kontekstual, dengan relasi ke MO, SKU, date, slot, kitchen/source location, qty, reason, actor/time, native scrap reference, dan status. Detail field native wajib diinspeksi pada Odoo 19 development sebelum dibuat.
- Registrasi hasil aktual/scrap/varians dapat ditampilkan pada MO serta ringkasan batch `Produk Jadi ke Packing` (Qty Plan / Finished Actual / Scrap / Transfer Eligible / Transferred).
- `ready`: semua MO Done/PP2 finalized, selisih yang sah terjelaskan, native free/eligible stock cukup, tidak ada pelanggaran hard gate.
- `review`: output tidak memiliki bukti native, scrap tidak valid/dobel, rute salah, kekurangan stock/reservasi, data stale/transfer sebagian atau klaim lintas slot tak teratasi.
- Persentase varians sebagai informasi; **tidak membuat approval tambahan hanya karena varians melewati 1%** tanpa keputusan owner lain.

### Integritas angka dan akuntansi

1. Snapshot rencana PP1/PP2 immutable, jangan diubah untuk menyamakan 29 atau 32. Native planned MO/rute/BoM harus dapat dibandingkan dengan freeze, bukan mengubah freeze diam-diam.
2. Kelebihan produksi harus masuk finished `done` nyata. Jika Odoo native secara teknis memodifikasi `product_qty` saat overproduction, verifikasi mekanismenya dan pertahankan jejak plan frozen vs actual; jangan menetapkan teknik update sebelum introspeksi/test.
3. Untuk barang jadi yang telah tercatat `done`, native scrap menurunkan stok lokasi saat scrap `done`. **Jangan lagi mengurangkan qty scrap dari `stock.quant` yang sudah net**; hindari double subtraction.
4. Jika barang rusak sebelum tercatat finished product, investigasi cara mencatat produksi kurang dan loss proses (bukan mengklaim stock.scrap FG Done 1 tanpa barang yang pernah masuk FG).
5. Scrap di kitchen sebelum transfer berbeda dari scrap di PCK setelah transfer; pertahankan lokasi & timestamp. Jangan memindahkan scrap dapur ke data PCK atau membatalkan receipt historis.
6. Transfer MO1/MO2 harus menjaga identitas per batch/kitchen/line, lock date-slot, company, SKU, complete output route, no tracked/WIP exception bypass, native reservasi, idempotency, rollback atomik, dan no duplicated issue.
7. Post Produksi memakai actual received + free PCK yang eligible per slot, dikurangi klaim/reservasi nyata. Kekurangan SO stop; RO partial/0; surplus tidak otomatis didistribusi.
8. Validasi bahan baku/BoM/accounting/cost untuk kasus yield > planned wajib direview; jangan otomatis membuat tambahan konsumsi bahan atau MO baru berdasarkan dugaan.

## 5. STOP RULE & batas environment

- **TIDAK ADA HOTFIX pada UAT `erp-19632`.** Jangan edit file di `/opt/odoo/custom-addons` server UAT, jangan `-u`, restart, install/uninstall addon, create scrap, adjust quant, MO, internal transfer, DO atau Post Produksi di server UAT hanya untuk menghilangkan badge.
- **DEVELOPMENT AWAL** adalah target berikutnya untuk audit teknik & implementasi setelah path, service, database aman dipastikan di server awal. Jangan salah menyebut UAT baru sebagai development.
- `erp-yussyakmal-mrp-test-RO_SO` adalah **nama DB Fase 2 yang digunakan audit UAT baru**. Nama sama di server lain tidak membuktikan itu instance yang sama. Audit read-only dan perubahan harus mengonfirmasi host+DB+git commit.
- Jangan sentuh production `erp-yussyakmal` atau clone Fase 1 `erp-yussyakmal-mrp-test`; jangan menimpa snapshot PP1/PP2 historis.
- Kode, migrasi, dan uji native harus lewat review dan rollback di development/clone yang ditetapkan; kemudian GitHub, lalu deploy UAT **setelah persetujuan**.
- **Checkpoint ini dokumentasi saja**; tidak menyatakan patch, upgrade, instalasi, commit kode, native scrap, atau UAT end-to-end sudah PASS.

## 6. Langkah selanjutnya (belum dijalankan)

1. **Identifikasi environment development awal secara eksplisit** (host, DB, service, path, commit) dengan READ-ONLY; jangan ulang perintah UAT pada server yang salah.
2. **Audit schema dan native Odoo 19**: `stock.scrap`, relasi scrap ↔ MO, sebelum/setelah Done, source/destination, native overproduction finished moves, stock moves/reversals, dampak konsumsi bahan, track/untrack, dan accounting. Inspeksi kode awal yang terpasang dibanding GitHub `main`.
3. **Tulis kontrak rekonsiliasi per MO dan per SKU/kitchen**: frozen plan, native Done yield, native Done scrap by location/time, reservations/free, eligible transfer, actual PCK done receipt; idempotent and immutable provenance.
4. Buat **pure tests** untuk 30→29 without scrap, 30→30 scrap dapur1, 30→32, 30→30 scrap PCK1, 0 output, semua MO Done, multi-MO same SKU, multiple slots, reserved stock, stock shortage, WIP excluded, no double scrap, SO shortage, RO partial/0.
5. Implementasikan minimal terkoordinasi di extension `ya_sale_production_capacity` (UI + native scrap bridge + transfer gate + final supply + downstream). **Jangan** hanya ubah tampilan atau hanya buang kondisi `actual==qty`.
6. Test integrasi development termasuk rollback/snapshot/stock native; jika PASS commit PR/patch GitHub dengan bukti. Setelah approval, deploy ke **UAT `erp-19632`** dan test end-to-end MO1/MO2→Scrap/Overyield→PCK→Post Produksi→SO/RO DO→Store Receipt. Test Fase 1 regression.
7. Evaluasi label status operator agar varians yang direkonsiliasi tidak membuat seluruh batch macet, tanpa menyembunyikan exception yang nyata.

## 7. Belum diputuskan / jangan diisi dengan asumsi

- Otorisasi operator untuk scrap dan apakah koreksi setelah MO Done membutuhkan approval khusus.
- Cara native scrap yang tepat untuk rusak **sebelum** finished Done dibanding scrap **setelah** finished Done.
- Kebijakan bukti/limit toleransi kualitas per dapur/SKU (1% hanya indikator keseluruhan; bukan hard gate).
- Kewajiban input alasan selisih non-scrap dan cara mengikat ke output native.
- Kebijakan atas produk lebih ketika sudah melebihi Published Max: tampilkan exception/keputusan eksplisit, jangan auto DO atau menyembunyikan output.
- Ketentuan cutoff S2/S3, alokasi kekurangan antar toko, disposal surplus dan edit SO Confirmed masih mengikuti checkpoint sebelumnya (belum otomatis diputuskan di sini).

**Resume point:** Kasus UAT `PST/MO/00052` 30→29 menyebabkan `Perlu Perhatian` dan tombol PCK terblokir oleh **tiga validasi berantai**. Owner menetapkan dukungan **kurang/scrap serta kelebihan hasil cetakan** dalam **satu addon Fase 2** dan perbaikan **hanya dimulai dari development awal**. Jangan menyentuh UAT sampai perubahan terverifikasi.
