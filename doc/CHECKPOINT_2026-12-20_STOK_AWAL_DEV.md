# Stok awal per lokasi dan HPP masuk, 20 Desember 2026 WIB

Lanjutan [posting jurnal](CHECKPOINT_2026-12-20_POSTING_SALDO_DEV.md). Branch uat03/packing-surplus-e4bc84f, ya_initial_balance 19.0.1.2.0 khusus DEV uat-03-data. Backup database /root/dev-stockopen.6NTJAdgn/dev.dump diperiksa melalui pg_restore daftar isi dan pembacaan ke /dev/null. Sebelas file cocok SHA256. odoo-uat03 aktif, login 8083 HTTP 200. Staging dan production tidak diakses.

## Alur dan batasan

Accounting → Initial Balance & Go Live → Upload dan Simulasi. Perlu Accounting Manager dan Inventory Administrator. Gunakan Coba Stok Dua Lokasi atau XLSX sesuai template, validasi, Simpan Simulasi lalu Posting Stok dan Jurnal. Jika Posting Jurnal Saja sudah dilakukan di simulasi itu, gunakan Posting Stok dari Jurnal Ini. Posting stok menggunakan mutasi inventory waktu aktual, jurnal MISC menggunakan tanggal cut-off. Berkas contoh mengikuti nama perusahaan saat ini. Unggahan eksternal tetap harus cocok dengan perusahaan aktif.

Hanya SKU kosong di seluruh lokasi, tanpa reservasi, opname berjalan dan mutasi terbuka. Akun kategori sesuai Excel. Lokasi dengan akun pemicu jurnal tambahan, valuasi per lot, kolom kedaluwarsa terisi dan nilai masuk nol untuk jumlah positif ditolak. HPP unit Excel menjadi nilai masuk tiap mutasi per lokasi. Metode berikutnya tetap sesuai konfigurasi Odoo per SKU. Standard memerlukan satu biaya. Pembulatan yang tidak dapat dibalik persis diblokir untuk AVCO dan Standard. Rollback Saldo Awal membalik jurnal beserta mutasi dan memulihkan biaya master. Riwayat tetap ada. Perubahan kuantitas, biaya, reservasi, mutasi atau rekonsiliasi dapat memblokir rollback.

## Uji

Tiga uji lokal lulus. script/test_ya_opening_stock_dev.py melalui Odoo shell DEV, Form Administrator, aksi ORM, transaction rollback. SKU 10002 Arem Arem Sultan biaya asal 4632. PCK 30 x 4000 dan T_RSD 10 x 5000, nilai 120000 dan 50000, total 170000, AVCO 4250. Kedua jalur menghasilkan satu jurnal pembukaan dan dua mutasi. Rollback menghasilkan dua mutasi balik serta satu jurnal balik dan mengembalikan biaya ke 4632, kuantitas serta valuasi nol. Duplikat posting dan rollback, perubahan biaya dan reservasi Tuna Pastry ditolak. Kegagalan paksa setelah mutasi masuk dan sebelum pembalikan jurnal tidak menyisakan proses parsial. Sebelum dan sesudah pembatalan transaksi tes 12 jurnal, 42 baris, 4753 mutasi, 2086 quant, nol riwayat, 5 rekonsiliasi parsial. Belum diuji lewat klik browser, metode selain AVCO, lot/seri atau konkurensi dua koneksi. Menunggu owner.
