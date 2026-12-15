# Runbook Odoo 19 Community — Clone DEV ke UAT bersih

Panduan operator YA Bakery untuk membuat database UAT dengan master, konfigurasi, dan versi addon yang sesuai DEV serta stok, reservasi, saldo, dan transaksi operasional mulai dari nol. Kasus yang sudah dijalankan adalah `uat-02`. Untuk pelaksanaan baru, baca [Master Project Status](MASTER_PROJECT_STATUS.md) lebih dulu dan gunakan [checkpoint UAT-02](CHECKPOINT_2026-12-14_UAT02_MASTER_ONLY.md) sebagai bukti historis.

## Isi

1. [Tetapkan sumber, clone kerja, dan tujuan](#1-tetapkan-sumber-clone-kerja-dan-tujuan)
2. [Clone dan audit](#2-clone-dan-audit)
3. [Simulasi dan reset permanen](#3-simulasi-dan-reset-permanen)
4. [Filestore dan ZIP bersih](#4-filestore-dan-zip-bersih)
5. [Kode addon dan restore](#5-kode-addon-dan-restore)
6. [Verifikasi dan serah terima](#6-verifikasi-dan-serah-terima)

## 1. Tetapkan sumber, clone kerja, dan tujuan

| Lokasi | Contoh UAT-02 | Kegunaan |
|---|---|---|
| Sumber DEV | `odoo19c / erp-yussyakmal-mrp-test-RO_SO` | Acuan master, konfigurasi dan addon terpasang |
| Clone kerja di DEV | `odoo19c / uat-02` | Satu-satunya target simulasi dan reset untuk kasus ini |
| Tujuan UAT | `erp-19632 / uat-02` | Database hasil restore untuk tes operator |
| Runtime tujuan | `/opt/odoo-uat02`, `odoo-uat02.service`, port `8079` | Runtime terpisah karena server juga melayani database lain |

Verifikasi host dan database sebelum setiap operasi yang menulis. Nama `uat-02` sama di dua host dengan fungsi berbeda. Feri menjalankan perintah server. Simpan bukti operasi berikut status **audit**, **simulasi**, **reset permanen**, **restore**, atau **uji operator**.

| Pertahankan | Mulai kosong |
|---|---|
| SKU, UoM, kategori, BoM, work center, gudang, lokasi, rute, tipe operasi, kontak master, harga dan konversi pembelian | PO, SO, RO, planning operasional, PP1/PP2, MR, MO, alokasi, picking, DO, receipt, scrap dan retur |
| Maximum Stock WIP, konfigurasi Premix, jadwal, slot, aturan cutoff dan closing, serta konfigurasi POS yang sudah ada | Pergerakan, stok fisik, reservasi, stok dalam transit dan sesi atau pembayaran POS yang lama |
| COA, pajak, jurnal sebagai konfigurasi, harga pokok produk, hak akses, addon dan lampiran yang masih dipakai | Jurnal transaksi, faktur, vendor bill, pembayaran, rekonsiliasi, saldo pembukaan, dan lampiran yang hanya terkait transaksi lama |

## 2. Clone dan audit

1. Di **Database Manager DEV**, pilih **Duplicate** untuk database sumber. Buat nama clone kerja yang disepakati dan centang **Neutralize**. Neutralize menonaktifkan pengaturan operasional tertentu. Transaksi lama masih ada di hasil duplicate. [Panduan Odoo on-premise](https://www.odoo.com/documentation/19.0/administration/maintain/on_premise.html) · [Neutralized database](https://www.odoo.com/documentation/19.0/administration/neutralized_database.html)
2. Ambil inventaris modul terinstal dari database sumber. Simpan daftar nama dan `latest_version` untuk menyiapkan kode native, OCA, dan YA. Cek status modul yang masih antre sebelum lanjut.
3. Jalankan kedua audit berikut di **`odoo19c`**, dari repo `~/odoofromzero`, terhadap **clone kerja**. Pakai perintah ini hanya untuk nama `uat-02` dan baseline yang cocok.

```bash
cd ~/odoofromzero && git pull --ff-only && \
sudo -u postgres psql -X -d uat-02 -f - \
  < script/audit_uat02_clone_readonly_ya.sql > ~/uat02_clone_audit.txt 2>&1 && \
sudo -u postgres psql -X -d uat-02 -f - \
  < script/audit_uat02_mixed_data_readonly_ya.sql > ~/uat02_mixed_data_audit.txt 2>&1
```

Audit pertama memetakan jumlah baris dan relasi, termasuk model custom. Audit kedua membedakan riwayat harga pokok dari koreksi nilai stok, cek referensi jurnal pembukaan, dan memisahkan lampiran serta chatter berdasarkan model pemiliknya. Tinjau hasil sebelum merancang reset. Tabel berisi master dan transaksi harus dipilah berdasarkan referensi masing-masing. Skrip yang ada mengikat nama database dan sebagian jumlah baris pada kasus yang sudah diaudit. Untuk clone baru dengan skema atau data berbeda, siapkan daftar dan urutan target dari bukti baru. Mengganti nama target saja belum cukup.

## 3. Simulasi dan reset permanen

Jalankan simulasi di **clone kerja pada DEV**:

```bash
sudo -u postgres psql -X -d uat-02 -f - \
  < script/rehearse_uat02_reset_ya.sql > ~/uat02_reset_rehearsal.txt 2>&1
tail -n 20 ~/uat02_reset_rehearsal.txt
```

Lanjut hanya setelah tercatat **`UAT02_RESET_REHEARSAL_PASS_ROLLED_BACK`**. Periksa jumlah target yang kosong saat simulasi, data konfigurasi yang tetap cocok, dan jumlah transaksi yang kembali setelah rollback. Jika berhenti pada foreign key, telusuri juga efek **cascade** dari penghapusan induk. Contoh UAT-02 memerlukan urutan rekonsiliasi → baris jurnal → jurnal. Jangan mengandalkan penghapusan massal dengan cascade untuk menentukan sendiri ruang lingkup reset.

Setelah persetujuan reset permanen pada clone tersebut, jalankan:

```bash
bash script/apply_uat02_reset_dev.sh --apply-uat-02 \
  > ~/uat02_reset_apply.txt 2>&1
tail -n 20 ~/uat02_reset_apply.txt
```

Marker suksesnya **`UAT02_PERMANENT_RESET_APPLIED`**. Cek `stock_moves=0` dan `journal_moves=0`. Simpan log pemeriksaan stok, reservasi, dan tabel transaksi custom yang dikosongkan. Pada kasus ini, 88 tabel transaksi kosong, data yang dipertahankan cocok di 616 tabel, dan 5.047 catatan nilai produk tetap ada. Angka ini merekam hasil khusus UAT-02.

## 4. Filestore dan ZIP bersih

Jalankan preview di **`odoo19c`**, dari repo:

```bash
sudo -u odoo19 /opt/odoo19/venv/bin/python3 /opt/odoo19/odoo/odoo-bin shell \
  -c /etc/odoo19.conf -d uat-02 --no-http \
  < script/prepare_uat02_filestore_ya.py
```

Jika hasil preview menemukan file tanpa referensi, gunakan skrip yang sama dengan menambahkan `env YA_APPLY_UAT02_FILESTORE_GC=1` setelah `sudo -u odoo19`. Hentikan ekspor jika ada file yang masih dirujuk tetapi hilang. Untuk UAT-02, 500 file yang masih dirujuk dipertahankan dan 8 file tanpa referensi dibersihkan. Marker pembersihan adalah **`UAT02_FILESTORE_CLEAN`**. Bila preview menunjukkan nol file tanpa referensi dan semua file yang dipakai ada, lanjutkan ke ekspor.

Buat **satu ZIP dengan filestore** dari clone bersih melalui **Database Manager DEV**. Simpan dan pindahkan secara privat. ZIP database, data audit rinci, dan kredensial tidak masuk GitHub. Kode runtime dibawa sebagai artefak terpisah.

## 5. Kode addon dan restore

1. **Cek service tujuan.** Catat service, user Linux, Python, lokasi kode, dan `addons_path` yang aktif. Pada host bersama, pasang runtime UAT terpisah agar database lain tetap dilayani kode mereka. Contoh menggunakan `odoo-uat02.service` dengan filter tepat untuk `uat-02`. Gunakan binding dan akses jaringan yang sudah dipilih untuk UAT. [Konfigurasi deployment Odoo](https://www.odoo.com/documentation/19.0/id/administration/on_premise/deploy.html)
2. **Siapkan kode sebelum restore.** Pakai inventaris modul DEV. Cocokkan kode inti Odoo, native addons, OCA, custom YA, dan dependensi Python. Nomor versi sama bisa berisi kode berbeda. Jika restore sudah dilakukan, cocokkan runtime sebelum membuka tes transaksi. Database restore sudah membawa status modul. Sediakan kode dan dependensi yang cocok untuk modul berstatus `installed`.
3. **Restore via GUI.** Pilih ZIP clone bersih dan konfirmasi nama database tujuan. Kalau nama sudah dipakai oleh UAT berisi data, periksa isinya dan minta persetujuan sebelum menimpanya.
4. **Uji registry tanpa HTTP dan cron.** Cek seluruh daftar modul yang betul-betul terinstal, versi manifest, lokasi kode, dan hasil query transaksi nol. Hindari opsi install atau upgrade saat menguji konsistensi hasil restore. Gunakan proses Odoo terpisah dengan `--no-http --workers=0 --max-cron-threads=0` dan filter database yang tepat.

Untuk kasus UAT-02, [audit runtime](../script/audit_uat02_addon_runtime_ya.sh) dipakai untuk membandingkan kode lama dengan baseline DEV. [Pembuat paket runtime DEV](../script/pack_uat02_dev_runtime_ya.sh) hanya untuk baseline yang diaudit dan paketnya tidak memuat database. Jika muncul modul tambahan, cek `ir_module_module` pada **database tujuan**. Cocokkan daftar terpasang, status antre, dan versi sumber sebelum melengkapi kode. UAT-02 mula-mula 117 modul. Saat aktivasi Design B, jumlah yang terpasang sudah 122 dan lima sumber native Loyalty/POS dilengkapi dari checkout Odoo di server tujuan. Seluruh manifest dan registry lulus. Lima kode tambahan itu tidak diverifikasi terhadap fingerprint DEV dan alur POS belum diuji.

## 6. Verifikasi dan serah terima

| Cek | Bukti |
|---|---|
| **Data bersih** | Transaction targets sesuai hasil audit. Query menunjukkan nol `stock_move`, `stock_quant`, dan `account_move` sebelum transaksi uji. Master dan konfigurasi terverifikasi dari simulasi reset. |
| **Runtime dan login** | Semua modul terinstal termuat dari lokasi runtime target. Login memberi HTTP 200 dari endpoint yang benar. HTTP 200 hanya membuktikan halaman login dilayani. |
| **Design B dan akses** | Gunakan pengaturan database `ya.design_b.enabled=1` pada database yang memang menjalankan Design B. Role Packing Admin tetap mengatur akses operator dan filter service mengatur database yang disajikan. Untuk sumber lama yang masih mengunci nama `RO_SO`, gunakan patch yang sudah diuji terhadap baseline terkait. [Installer kasus UAT-02](../script/apply_uat02_design_b_ya.sh) memasang perubahan setelah preflight registry dan mengecek HTTP setelah restart. |
| **Uji operator** | Masuk sebagai operator yang sesuai dan buka menu yang dipakai. Catat penerimaan menu terpisah dari pengujian transaksi Purchasing/Inventory dan RO/SO → MO → DO, termasuk Packing dan penerimaan toko. |

Kalau command berhenti, simpan baris `STOP`, traceback, atau marker terakhir. Periksa status service dan log sebelum mengulang. Pada UAT-02, installer memulihkan akses setelah satu kegagalan runtime, lalu pemeriksaan registry dalam salinan kode menangkap masalah impor berikutnya sebelum kode aktif diganti. Proses ini berakhir dengan **login HTTP 200 dan semua menu bisa dibuka menurut konfirmasi Yusi**. Uji transaksi dan penerimaan per bagian masih tahap berikutnya.
