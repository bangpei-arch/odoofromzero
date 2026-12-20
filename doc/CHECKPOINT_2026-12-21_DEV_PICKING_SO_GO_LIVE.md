# Handover DEV · Picking List Sales Order dan Initial Balance & Go Live

21 Desember 2026 WIB · Odoo 19 Community · bangpei-arch/odoofromzero · `uat03/packing-surplus-e4bc84f`

## Posisi pekerjaan

Basis Git [deb5fd4](https://github.com/bangpei-arch/odoofromzero/commit/deb5fd49d4ea93e03876f3f65a0ce6df19a1d83a) menyimpan [transport sebelumnya](CHECKPOINT_2026-12-20_UAT02_BT_RSD_CHECKLIST.md). Penunjuk main sebelum paket ini ada di 9c25ed1. Untuk fitur terbaru, mulai dari [rekonsiliasi akhir](CHECKPOINT_2026-12-21_REKONSILIASI_AKHIR_DEV.md). Baca rincian terkait sesuai urutan di bawah. Versi pada setiap baris menunjukkan saat fitur diperkenalkan. Seluruh tahap saldo awal terkumpul dalam satu addon 19.0.1.9.0.

| Fitur | Versi | Bukti dan batas uji |
|---|---|---|
| [Picking SO dan perakitan](CHECKPOINT_2026-12-20_PICKING_SO_DEV.md) | 19.0.1.0.0 | SO produksi terkonfirmasi, filter tanggal dan jadwal, komponen paket, PDF dan XLSX |
| [Template dan simulasi](CHECKPOINT_2026-12-20_INITIAL_BALANCE_DEV.md) | 19.0.1.0.0 | Validasi 13 sheet dan riwayat |
| [Posting saldo](CHECKPOINT_2026-12-20_POSTING_SALDO_DEV.md) | 19.0.1.1.0 | Satu jurnal MISC dan pembalikan |
| [Stok awal](CHECKPOINT_2026-12-20_STOK_AWAL_DEV.md) | 19.0.1.2.0 | Stok fisik, HPP dan kontrol SKU kosong |
| [Piutang dan utang](CHECKPOINT_2026-12-20_PIUTANG_UTANG_AWAL_DEV.md) | 19.0.1.3.0 | Faktur terbuka dan pelunasan |
| [Kas dan bank](CHECKPOINT_2026-12-20_KAS_BANK_AWAL_DEV.md) | 19.0.1.4.0 | Pencocokan fisik dan mutasi |
| [DP customer dan supplier](CHECKPOINT_2026-12-20_DP_AWAL_DEV.md) | 19.0.1.5.0 | Pemakaian, pelunasan dan pembatalan |
| [Aset tetap](CHECKPOINT_2026-12-20_ASET_AWAL_DEV.md) | 19.0.1.6.0 | Profil OCA, akumulasi, penyusutan garis lurus |
| [Marketplace](CHECKPOINT_2026-12-20_MARKETPLACE_AWAL_DEV.md) | 19.0.1.7.0 | Dompet, settlement, pencairan dan rekonsiliasi |
| [Dokumen terbuka](CHECKPOINT_2026-12-21_DOKUMEN_TERBUKA_DEV.md) | 19.0.1.8.0 | 14 jenis, tautan dan draft terbatas, rollback |
| [Rekonsiliasi dan kesiapan](CHECKPOINT_2026-12-21_REKONSILIASI_AKHIR_DEV.md) | 19.0.1.9.0 | Perbandingan per akun, jurnal ganda, 17 butir prapeluncuran dan evaluasi hari pertama |

## Verifikasi paket 21 Desember

Pemeriksaan baca saja di DEV `uat-03-data` port 8083. Service odoo-uat03 aktif. Kedua addon terpasang pada versi di bawah. Daftar file dan SHA-256 identik antara source lokal dan /opt/odoo-dev/extra-addons. Hash gabungan dihitung dari direktori induk addon, memakai path relatif termasuk nama addon, urutan byte LC_ALL=C, keluaran sha256sum per file lalu sha256sum atas daftar tersebut. Cache Python dikecualikan.

| Addon | Versi DEV | File | SHA-256 daftar |
|---|---|---:|---|
| [ya_so_picking_list](../addons/ya_so_picking_list/) | 19.0.1.0.0 | 7 | `489a5a326591c50c960fc08f92b3cf5f895cbbdc4bf1cb18cae90565a4b0cba0` |
| [ya_initial_balance](../addons/ya_initial_balance/) | 19.0.1.9.0 | 25 | `d02edacad986a8752eaef8510c4d34935951efc57999723386a4364937fbb47b` |

- Picking SO memakai ya_sale_production_capacity 19.0.1.23.0, reportlab dan xlsxwriter. Perakitan berdasarkan komposisi saat konfirmasi. Periksa hasil paket dan pemisahan pengiriman parsial di GUI.
- Saldo awal memakai account, stock_account, account_asset_management 19.0.1.0.5, ya_ready_stock 19.0.1.3.0, purchase_stock dan openpyxl. Tiga workbook di data/ adalah template dan contoh. Unduh template aktif dari GUI agar kolom M akun beban penyusutan ikut tersedia.
- Pemeriksaan statis mencakup 29 Python termasuk 11 skrip uji, 9 XML, 2 CSV akses, manifest dan 3 XLSX. Hasil sebelumnya tercatat pada tiap tahap. Empat uji lokal [Picking](../script/test_ya_so_picking_list.py) dan sepuluh uji [saldo awal](../script/test_ya_initial_balance.py). Sembilan skrip test_ya_opening_*_dev.py untuk Odoo shell memeriksa host dan DB serta melakukan rollback. Fixture bergantung pada isi DEV saat uji. Tidak mengulang transaksi saat perapian.
- Bukti browser mencakup simulasi awal, pratinjau Dokumen Terbuka dan akses menu rekonsiliasi. Penerimaan GUI lengkap masih menunggu owner. Belum ada pembukaan aktif dan masih ada satu sesi POS terbuka. Belum ada hasil rekonsiliasi terhadap Excel final. Skenario contoh dengan selisih 10 akun dijelaskan di checkpoint rekonsiliasi.

## Tindak lanjut

Tinjau hasil GUI DEV dan keputusan Finance tentang akun, dokumen terbuka serta cut-off. Pertahankan pengaman DEV di models.py dan skrip uji. Sebelum transport, tinjau pengaman per lingkungan, dependency, bukti persetujuan dan baseline bersama owner. Belum ada transport dari paket ini. Staging dan production tidak diakses saat pemeriksaan ini.
