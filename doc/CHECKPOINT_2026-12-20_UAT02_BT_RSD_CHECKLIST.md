# Staging uat-02 · 20 Desember 2026 WIB

**Transport dan uji teknis lulus. Owner mengonfirmasi berhasil login ke staging pada 20 Desember 2026 WIB.** Konfirmasi ini mencakup akses login. Penerimaan seluruh alur bisnis melalui GUI belum tercatat. Belum ada izin deploy production.

Sumber [commit 7fc8518](https://github.com/bangpei-arch/odoofromzero/commit/7fc85183dba61e7a828d5107c8a4e06049b25bb0) pada branch `uat03/packing-surplus-e4bc84f`. [Handover DEV](CHECKPOINT_2026-12-20_DEV_BT_RSD_CHECKLIST.md) memuat hash dan checkpoint per fitur. Perubahan terbatas pada `uat-02` dengan service `odoo-uat02`, role `odoo_staging` dan port 8079. DEV hanya dibaca untuk pembandingan. Production tidak diakses.

## Cakupan transport

| Addon | Tindakan | Versi staging setelah transport | File berubah atau baru |
|---|---|---|---:|
| ya_buffer_tambahan | Instalasi | 19.0.1.0.0 | 5 |
| ya_sale_production_capacity | Pembaruan integrasi BT tanpa perubahan nomor versi | 19.0.1.23.0 | 4 |
| ya_ready_stock | Instalasi tahap 1–5 beserta konfigurasi gudang terpisah | 19.0.1.3.0 | 11 |
| ya_mo_checklist | Upgrade dari 19.0.1.0.0 | 19.0.1.1.0 | 6 |

## Backup dan pelaksanaan

Service staging dihentikan dan koneksi lain ke uat-02 nol. Backup offline /root/uat02-bt-rsd-o3ASmWFQ berisi uat-02.dump, filestore.tgz, source.tgz (extra-addons), toc dan SHA256SUMS. Seluruh dump dibaca pg_restore ke /dev/null, arsip dibandingkan dengan sumber dan 514 blob unik diverifikasi. Checksum diperiksa ulang setelah start. Restore ke DB terpisah belum disimulasikan.

Baseline 126 modul dan 93 tabel transaksi kosong. Hash awal dan target 26 file diperiksa sebelum penyalinan. Gudang READY STOCK DAHLIA T_RSD dibuat melalui ORM, satu langkah, resupply CDC dan PCK, lokasi Stock dan Return. Data XML addon membuat tiga pricelist IDR untuk B2B, Shopee dan Tokopedia. Tidak menyalin transaksi atau filestore DEV.

## Hasil uji rollback staging

- Tuna Pastry 12379. RO T_RSD 10, Max 200, hasil resep 40. Closing manual P1 pada jadwal uji, MO1 40. Simulasi dan konfirmasi BT 10 masing-masing P2 dan P3, terbit MO2 40 dan MO3 40. PDF dan Excel per tahap dan gabungan diuji. Total 120, T_RSD 10, SO 0, BUFF 110. Jatah toko hanya di MO1.
- B2B, Shopee dan Tokopedia memakai stok uji sementara. Harga per channel, penolakan stok kurang, reservasi dan validasi DO lulus. B2B bruto 111000, DP 33300, final 77700, pelunasan dua tahap 20000 dan 57700. HPP 28283,47 sesuai nilai DO staging untuk 5 unit. Nilai HPP dipengaruhi data valuasi masing-masing DB.
- Settlement Shopee 42200, Tokopedia 20000 sesudah potongan masing-masing 2200, pencairan bertahap dan rekonsiliasi hingga saldo nol. Pembatalan, retur, DP, refund, pembalikan HPP dan guard duplikat/kelebihan lulus. Pengujian melalui ORM. Nomor urut uji mungkin terpakai.

## Verifikasi akhir

128 modul dan versi sama, antrean nol, Design B aktif. Semua 111 file empat addon sesuai hash Git. Dari keseluruhan extra-addons, DEV punya duplikat access.csv yang tidak dimuat dan spasi tambahan pada baris kosong marketplace.xml. Staging memakai source Git bersih. Konfigurasi yang dibandingkan cocok untuk 31 gudang, sumber suplai, 8 lokasi, 12 tipe operasi, 8 aturan rute T_RSD, 3 pricelist, 12 akun, BNK1 dan MISC, 99 kolom terkait, 261 XML ID, 13 menu, 7 ACL, 18 view setelah normalisasi ID action checklist 697 DEV dan 705 staging.

Sebelum dan sesudah start odoo-uat02, seluruh 93 tabel transaksi acuan serta enam tabel BT dan Ready Stock kosong. Product Value 5051 tanpa move/lot, 2551 produk dan 955 BoM. Service aktif, halaman login 8079 HTTP 200. Owner kemudian berhasil login.

## Kelanjutan

Pertahankan staging kosong. Uji di atas memakai transaksi sementara yang dibatalkan melalui rollback. Untuk mencetak ulang checklist dengan data, diperlukan MO uji. Tidak perlu mengulang instalasi. Catat hasil uji GUI berikutnya dan keputusan owner tentang akun DP, saldo marketplace, biaya dan retur sebelum mengusulkan promosi.
