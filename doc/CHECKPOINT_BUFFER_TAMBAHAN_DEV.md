# Buffer Tambahan — DEV uat-03-data · 20 Desember 2026 WIB

Menu Sebelum Produksi → Buffer Tambahan. Pilih planning dapur, isi SKU dan qty, simulasikan, konfirmasi. Pada P2 dokumen mengunci target total minimum hasil simulasi. Pada P3 tambahan menjadi komitmen untuk review MO3. Review slot menerbitkan MO melalui jalur existing. Hak operasi mengikuti Packing Admin. Periksa ACL dengan akun operator di DEV.

Contoh Tuna Pastry memakai angka ilustrasi, bukan transaksi database. Max 300, resep 100, RO 30 dan BD 70 menghasilkan MO1 100. SO terlambat 100. BT 100 menghasilkan proyeksi total 200, RO toko 30, sisa 70. BT 30 dibulatkan ke 100. Tiga tes kalkulasi BT, sepuluh tes source P3, suite PP1 pure, syntax Python/XML lulus.

Audit baca saja 20 Desember mengonfirmasi ya_buffer_tambahan 19.0.1.0.0 installed dan owner telah melihat form. Saat audit tidak ada dokumen BT tersimpan. Belum ada bukti uji owner dari simulasi hingga penerbitan MO2/MO3. Uji pada planning Published sesuai periode, cek perubahan input mewajibkan simulasi ulang, lalu periksa hasil review slot. Hak menu memakai grup Packing Admin.

Source terkait dalam ya_sale_production_capacity/models mencakup bt_rules.py, pp2_native_sources.py, p3.py dan sales_impact_preview.py. Versi kapasitas tetap 19.0.1.23.0. Gunakan [audit source](CHECKPOINT_2026-12-20_DEV_BT_RSD_CHECKLIST.md) untuk identitas file. Tidak ada promosi.
