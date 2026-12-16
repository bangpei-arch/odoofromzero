# Temuan UAT-03 02 · Distribusi Sisa Packing

Target pertama adalah DEV odoo19c, database erp-yussyakmal-mrp-test-RO_SO. Modul ya_packing_surplus berdiri sendiri. Alokasi reguler, dokumen RO, SO, perhitungan produksi dan laporan pemenuhan RO tetap seperti semula. UAT belum diubah.

## Alur operator

1. Buka Alokasi Packing & Penerbitan DO setelah DO reguler terbit dan tereservasi. Periksa kolom Sisa Packing.
2. Klik Distribusi Sisa Packing. T_KD dan T_SD terpilih otomatis. Tambah atau hapus toko lalu klik Hitung Ulang. Pembagian mengikuti urutan Kedaton, Sudirman, kemudian toko lain menurut kode. Satu unit sisa diberikan bergiliran mulai dari urutan pertama pada setiap SKU.
3. Koreksi Qty Kirim bila perlu. Setiap SKU harus habis terbagi dengan jumlah bulat. Baris nol tidak dikirim. Buat Internal Transfer mereservasi seluruh pembagian dalam satu transaksi.
4. Buka Transfer Sisa. Periksa toko tujuan dan Source Document, misalnya Kelebihan Packing / 2026-Dec-25 / S1. Validasi masing-masing transfer PCK ke transit. Gudang toko menerima melalui Inventory, Receipts. Jika jumlah diterima kurang, sisa di transit perlu ditindaklanjuti.
5. Packing selesai berarti barang sudah keluar dari Packing. Status penerimaan masing-masing toko terlihat di Transfer Sisa.

## Batas perhitungan

Per batch, hitung hasil jadi aktual yang diterima dari MO1 sampai MO3, kurangi scrap terkait dan pemakaian perakitan paket, tambahkan paket yang sudah selesai, lalu kurangi pengiriman aktual dan komitmen terbuka. Transfer surplus yang dibatalkan sebelum pengiriman melepaskan jumlahnya untuk dibagi ulang. Kekurangan pengiriman reguler yang sudah divalidasi dapat membentuk sisa tambahan.

Stok bebas harus cukup dan saldo fisik harus menutup kebutuhan jadwal lain. Stok tanpa bukti penerimaan batch, bahan nonproduk jadi, lot, barang pihak lain atau stok dalam kemasan terpisah tidak boleh otomatis dianggap surplus jadwal ini. Periksa selisih fisik dan dokumen sumber secara terpisah. Transfer ini menggunakan lokasi PCK/Stock dan transit antar gudang.

## Verifikasi

- Pengujian lokal dengan simulasi mencakup SKU SO tanpa RO, dua jadwal, scrap, reservasi, paket, pembatalan, koreksi dan validasi total. Hasil Odoo DEV dan GUI masih menunggu.
- Pada DEV jalankan bash script/dev_packing_surplus.sh --check sebelum pemasangan. Opsi --apply menghentikan sementara layanan DEV, mencadangkan DB, menginstal hanya modul ini dan memeriksa tampilan serta simulasi wizard jika ada sisa.
- Uji dengan 15 pcs masuk dan SO 5 tanpa RO. Harapkan 5 + 5. Tambahkan toko ketiga dan cek 4 + 3 + 3, lalu koreksi manual menjadi 2 + 3 + 5. Pastikan pengiriman customer tetap 5.
- Buat dua wizard untuk batch sama. Pastikan wizard kedua tidak membuat transfer ganda. Uji batal sebelum pengiriman, pengiriman reguler kurang, toko dengan DO reguler sekaligus surplus, pengiriman dan penerimaan per toko. Periksa stok PCK, transit, tujuan, jadwal lain dan laporan RO.
