# Handover DEV · 20 Desember 2026 WIB

Branch aktif `uat03/packing-surplus-e4bc84f` di `bangpei-arch/odoofromzero`. Dasar perubahan [7b6b461](https://github.com/bangpei-arch/odoofromzero/commit/7b6b4619e607a5c46e3d9bd72e0b4efbbc55a2f0). Baseline tiga environment pada commit itu adalah riwayat sebelum pengembangan DEV berikut. Pemeriksaan 20 Desember terbatas pada DEV `uat-03-data`, service `odoo-uat03`, port 8083. Tidak ada pemeriksaan atau promosi staging dan production pada tahap ini.

## Urutan baca dan batas bukti

1. [Buffer Tambahan](CHECKPOINT_BUFFER_TAMBAHAN_DEV.md) — terpasang dan owner melihat form. Uji kalkulasi lokal lulus. Belum ada bukti akhir penerbitan MO2 dan MO3 dari BT oleh owner.
2. [T_RSD](CHECKPOINT_2026-12-19_T_RSD_DEV.md) — konfigurasi gudang melalui ORM. RO, alokasi dan surplus diuji dengan rollback. Gudang bukan data yang dibuat otomatis oleh addon. Saat menyiapkan environment baru, cek gudang, lokasi, rute dan tipe operasi berdasarkan kode, jangan salin ID DEV.
3. [SO Ready Stock](CHECKPOINT_2026-12-19_SO_RSD_DEV.md) — B2B, Shopee dan Tokopedia. Pricelist, ketersediaan, reservasi, pengiriman. Angka stok pada tiap checkpoint adalah keadaan saat uji.
4. [Invoice B2B](CHECKPOINT_2026-12-19_RSD_B2B_DEV.md) — DP, invoice final, piutang, pembayaran dan HPP.
5. [Settlement marketplace](CHECKPOINT_2026-12-20_RSD_MARKETPLACE_DEV.md) — potongan, saldo, pencairan dan rekonsiliasi manual. Belum ada integrasi API.
6. [Retur dan refund](CHECKPOINT_2026-12-20_RSD_RETUR_DEV.md) — pembatalan sebelum kirim, penerimaan barang layak jual, nota kredit dan refund. Uji ORM rollback dan pemeriksaan form tidak menggantikan penerimaan owner untuk seluruh alur Ready Stock.
7. [Checklist produksi](CHECKPOINT_2026-12-20_CHECKLIST_PRODUKSI_DEV.md) — cetak PDF dan Excel. Owner melaporkan unduhan manual berhasil. Panduan wadah saat cetak tetap terpisah dari alokasi final Packing.

## Audit source DEV

Keempat modul berstatus installed. Sebelum perapian seluruh 111 file cocok byte demi byte dengan DEV. Satu-satunya perubahan source lokal sesudah audit adalah menghapus spasi pada baris kosong marketplace.xml baris 71. Hash daftar ya_ready_stock sebelum perapian adalah 1a30dd5f2179685040b4efacfcd37c5011ba60c2b96d6afb7d98685b77204372. Satu file tambahan di DEV, `ya_buffer_tambahan/access.csv`, identik dengan `ir.model.access.csv` yang dipakai manifest. Duplikat dibiarkan di server dan tidak disertakan di Git. Versi modul kapasitas tetap sama meski empat file Python berubah. Periksa isi file saat transport.

| Addon | Versi | File | SHA-256 daftar file kandidat |
|---|---|---:|---|
| ya_buffer_tambahan | 19.0.1.0.0 | 5 | 2152ea40de295c5abfd8a66f31346d2be18193d43986fa423d2a62d70e8ffeae |
| ya_sale_production_capacity | 19.0.1.23.0 | 86 | 36ff8024972a195043c142161404dea1d6489398fa040bc9206a3d7085164a85 |
| ya_ready_stock | 19.0.1.3.0 | 11 | b86329420a07d0b018320d490f8ae45c7991e95fd7fc6a9df0889aa9633fe469 |
| ya_mo_checklist | 19.0.1.1.0 | 9 | f0e0a59ef542f826219f80e24ea611e9ee78ca64a0ba5b0f69392575ab1930de |

Untuk menghitung ulang dari setiap direktori addon kandidat, urutkan path relatif POSIX secara leksikografis, abaikan __pycache__, .pyc dan .pyo. Hash SHA-256 atas gabungan baris UTF-8 berisi SHA-256 file dalam heksadesimal kecil, dua spasi, path relatif dan LF.

## Uji lokal dan langkah berikutnya

Enam skrip lulus pada kandidat. Jalankan dari root branch aktif dengan Python 3 dan opsi -B.

- `script/test_buffer_tambahan.py` — tiga tes, termasuk kondisi tanpa BT.
- `script/test_ya_p3.py` — sepuluh tes.
- `script/test_bd_pp1_ya.py` — 1.488 kasus kuantitas serta XLSX.
- `script/test_fase2_pp1_design_b_pure.py` — prioritas, kapasitas, cutoff dan konservasi.
- `script/check_ya_mo_checklist.py` dan `script/test_checklist_portions.py` — delapan dan empat tes, termasuk 1.365 kombinasi.

Sebelum usulan promosi, selesaikan uji owner BT dan Ready Stock serta tinjau akun DP 28110010, saldo marketplace 1120090 dan beban. Periksa apakah kebijakan saldo negatif setelah refund dan batas retur sudah diterima. Jangan ulang instalasi DEV untuk melanjutkan uji GUI. Promosi tetap memerlukan keputusan tersendiri melalui DEV → staging → production.
