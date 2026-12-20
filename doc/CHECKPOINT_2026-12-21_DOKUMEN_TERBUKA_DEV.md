# Dokumen terbuka saat go live, 21 Desember 2026 WIB

Lanjutan [marketplace](CHECKPOINT_2026-12-20_MARKETPLACE_AWAL_DEV.md), [posting](CHECKPOINT_2026-12-20_POSTING_SALDO_DEV.md) dan [piutang dan utang](CHECKPOINT_2026-12-20_PIUTANG_UTANG_AWAL_DEV.md). Branch uat03/packing-surplus-e4bc84f. ya_initial_balance 19.0.1.8.0, purchase_stock sudah terpasang. Hanya DEV uat-03-data. Backup source dan database /root/dev-opendocs.i8pCgLG5, daftar dan pembacaan pg_restore lengkap lulus. 23 file cocok SHA256. Service odoo-uat03 aktif, login 8083 HTTP 200. Tidak menyentuh staging atau production.

## Alur GUI

Accounting Manager → Accounting → Initial Balance & Go Live → Upload dan Simulasi (719) → Coba Dokumen Terbuka atau isi sheet Mulai dan Dokumen pada template lengkap. Isi nomor lama, partner atau unit, SKU, asal, tujuan, jumlah sisa saja, satuan dasar, tanggal dan jadwal, status, referensi DP atau faktur bila ada, tindakan dan PIC. Satu kelompok per perusahaan, jenis dan nomor lama. Beberapa SKU boleh masuk satu kelompok. Simpan Simulasi langsung membuat daftar tindak lanjut untuk file khusus Dokumen tanpa neraca, jurnal atau mutasi. File gabungan memasukkan daftar saat posting saldo awal, tanpa menambah baris jurnal dari Dokumen.

Dokumen Terbuka (726) → Tautkan Transaksi → Buka Transaksi. Jenis RO, SO, BD, BT, MO1–MO3, PO, DO, Transfer, Retur, Refund, Settlement, Lainnya. Kuantitas dalam daftar adalah sisa saat cut-off, tidak otomatis mengikuti transaksi. Periksa manual tahap produksi, rute, jadwal, kuantitas dan identitas sebelum menautkan. Tutup Tindak Lanjut hanya mengubah status register. Buka DP / Faktur Awal mencari nomor pada partner yang sama di pembukaan aktif.

Buat Draft Sisa hanya untuk sisa yang belum ditagih dan belum dipenuhi tanpa referensi keuangan. Partner menggunakan kode unik, nama unik atau ID:nomor. SO asal T_RSD khusus B2B. SO asal PRODUKSI memerlukan tanggal dan slot S1–S3. PO memakai kode gudang tujuan. Transfer internal dari Stock ke Stock memakai kode gudang. Periksa harga, pajak, tanggal, rute dan jumlah sebelum konfirmasi. Dokumen lain dilanjutkan melalui tautan ke transaksi yang sesuai. Tidak ada pembuatan otomatis MO, invoice, refund atau pembayaran.

Riwayat Simulasi → Rollback Dokumen untuk file mandiri, Rollback Saldo Awal untuk file gabungan. Membatalkan draft hasil impor dan mempertahankan dokumen lama yang ditautkan. Rollback ditolak jika tindak lanjut sudah ditutup atau draft hasil impor telah diproses. Periksa transaksi terkait melalui alur normal. Riwayat pembatalan tetap ada.

## Bukti

9 tes lokal script/test_ya_initial_balance.py termasuk pembacaan 14 jenis. Browser DEV membuka menu dan pratinjau 5 baris tanpa kesalahan, tanpa menyimpan impor. script/test_ya_opening_docs_dev.py Odoo Form dan ORM Administrator lulus untuk lima dokumen, empat draft, guard konfirmasi SO produksi S1, reservasi B2B, blok duplikat, rollback draft dan penolakan setelah konfirmasi, tautan SO 295 tetap utuh, serta file gabungan satu MISC lima baris dan akses faktur DEV-AR-1. Rollback akhir 12 jurnal, 42 baris, 4753 stock.move, 2086 quant, 5 rekonsiliasi parsial, 5 pembayaran, 47 SO, 6 PO, 164 picking, 115 MO. Nol run dan rincian dokumen uji. Sequence dapat terpakai. Belum menguji seluruh jenis tautan di runtime, dua sesi serentak atau seluruh alur klik browser. Menunggu uji GUI owner.
