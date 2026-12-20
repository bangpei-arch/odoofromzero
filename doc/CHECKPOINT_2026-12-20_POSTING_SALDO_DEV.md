# Posting saldo awal di DEV, 20 Desember 2026 WIB

Lanjutan [simulasi](CHECKPOINT_2026-12-20_INITIAL_BALANCE_DEV.md). Branch uat03/packing-surplus-e4bc84f. ya_initial_balance 19.0.1.1.0 hanya di uat-03-data. Dump /root/dev-posting.TfYA1ixc/dev.dump lolos pg_restore -l dan pembacaan ke /dev/null. Sembilan file addon sesuai SHA256. Restart akhir odoo-uat03 sempat menunggu stop, kemudian active running dan login port 8083 HTTP 200. Staging dan production tidak diakses.

## Alur

Accounting → Initial Balance & Go Live → Upload dan Simulasi. Jalankan ulang validasi setelah upgrade, Simpan Simulasi lalu Posting Saldo Awal pada form riwayat. Accounting Manager, IDR. Berkas asli tersimpan di record riwayat. Simulasi lama tanpa file harus diganti. Kode memeriksa ulang data, perusahaan, fingerprint, akun dan total. Jurnal umum MISC tanggal cut-off menambahkan saldo sesuai preview ke buku DEV, termasuk partner dan jatuh tempo piutang dan utang. Tidak menghitung selisih terhadap saldo lama atau memigrasi kuantitas, HPP, faktur, aset dan dokumen operasional. Jangan pakai untuk migrasi final tanpa rekonsiliasi terpisah. DEV sudah berisi transaksi. Contoh Excel adalah data fiktif.

Satu simulasi aktif per tanggal, satu posting aktif per perusahaan lintas tanggal melalui constraint PostgreSQL, lock baris dan savepoint. Menolak jurnal pembukaan bawaan yang terisi. Tidak mendeteksi semua jurnal manual di luar addon. Batalkan Simulasi hanya sebelum posting. Rollback Saldo Awal membuat jurnal pembalik penuh pada tanggal asli, menyimpan riwayat dan membuka kesempatan simulasi baru. Pembalikan ditolak bila rekonsiliasi sudah ada, periode terkunci, jurnal berubah atau sudah dibalik. Hindari mengubah jurnal langsung dari Accounting.

## Bukti

Tiga tes lokal lulus. script/test_ya_opening_post_dev.py via shell Odoo DEV pada cursor bersih dengan rollback. Form Administrator dan aksi ORM lulus. Posting contoh 160.000, debit 1130017 sebesar 120.000 dan 40.000, kredit 31100020 sebesar 160.000. Pembalikan seimbang. Penolakan hash berubah, duplikat dan pembalikan ganda teruji. Simulasi kegagalan sesudah draft tidak meninggalkan jurnal atau kunci aktif. Piutang 160.000 jatuh tempo 10 Januari 2027, pembayaran parsial 80.000 memblokir rollback. Setelah membatalkan uji pembayaran, pembalikan menutup residual. Sebelum dan sesudah rollback transaksi uji terdapat 12 jurnal, 42 baris, 4753 stock move, 2086 quant, 0 riwayat simulasi dan 5 rekonsiliasi parsial. Belum ada uji klik posting browser atau uji konkurensi dua koneksi. Menunggu GUI owner.
