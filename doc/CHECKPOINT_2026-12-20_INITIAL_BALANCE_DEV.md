# Initial Balance & Go Live di DEV, 20 Desember 2026 WIB

Branch uat03/packing-surplus-e4bc84f. Lanjutan [Picking SO](CHECKPOINT_2026-12-20_PICKING_SO_DEV.md) dan [handover DEV](CHECKPOINT_2026-12-20_DEV_BT_RSD_CHECKLIST.md). Addon ya_initial_balance 19.0.1.0.0 hanya di uat-03-data, service odoo-uat03 port 8083. Cadangan database /root/dev-opening.P9CRE8kO/dev.dump diperiksa dengan pg_restore daftar isi dan pembacaan ke /dev/null. Tidak mengakses staging atau production.

## Penggunaan

Accounting → Initial Balance & Go Live → Upload dan Simulasi. Accounting Manager, perusahaan aktif IDR. Contoh Tuna Pastry dan template 13 sheet ada di data/. Isi Mulai C5 sampai C8. File maksimum 6 MB. Masukkan nilai langsung, gunakan kode partner, ID:nomor atau nama unik. Hasil formula Excel dihitung ulang dari angka sumber. Rincian menggantikan baris neraca kelompok terkait pada simulasi. Akun Lainnya memakai saldo langsung. Periksa Checklist, Kontrol, kebijakan akun dan dokumen berjalan secara manual.

Simpan Simulasi hanya merekam hasil, satu simulasi aktif per perusahaan dan tanggal cut-off. Untuk revisi gunakan Riwayat Simulasi lalu Batalkan Simulasi. Riwayat disimpan. Pengaman ini berlaku dalam addon, tidak memeriksa semua transaksi lama atau impor dari jalur lain. Tidak ada posting jurnal, pembuatan faktur atau penyesuaian stok. Belum ada izin migrasi riil.

## Bukti

- script/test_ya_initial_balance.py lulus tiga uji lokal termasuk kelompok saldo, duplikat dan selisih. Delapan file cocok SHA256 antara source dan DEV.
- Odoo Form Administrator, menu terlihat, aksi 719. Riwayat, duplikat beda nama, larangan edit langsung, pembatalan serta revisi lulus dengan rollback. Constraint ya_opening_run_one_day terkonfirmasi. Jumlah jurnal 12, baris 42, stock move 4753, quant 2086 tetap. SKU dan akun fiktif serta kombinasi gudang dan lokasi yang salah ditolak.
- HTTP login 200. GUI contoh dan unggah ulang XLSX melalui Edit lalu Validasi dan Simulasi Jurnal berhasil. SKU 12379, PCK 120.000 dan T_RSD 40.000 debit 1130017, kredit 31100020 sebesar 160.000. Data fiktif untuk uji. Preview sementara ditinggalkan untuk owner tanpa menyimpan riwayat. Unduhan browser belum diuji. Menunggu penerimaan owner.
