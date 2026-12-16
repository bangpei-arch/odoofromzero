# Packing Surplus UAT-03 · 17 Desember 2026 WIB

Feri melaporkan instalasi ya_packing_surplus 19.0.1.0.0 dari e4bc84f melalui installer 157a0ba --apply-all di erp-19632 / uat-03-data. Source khusus /opt/ya03.d1Tauajf/extra-addons. Percobaan awal terhenti karena koneksi lain, lalu PID 0 ketika service lain dihentikan sebelum pemeriksaan. Versi 157a0ba memeriksa ketiga service saat hidup sebelum menghentikannya.

Bukti terminal mencakup 12 tes OK, checksum OK, UAT03_PACKING_SURPLUS_PREFLIGHT_OK, BACKUP_TOC_OK di /root/ya03-surplus.5xqzOemX, SURPLUS_PROBE_OK after, ketiga service active dan UAT03_PACKING_SURPLUS_INSTALLED. Restore backup belum diuji. Jangan ulang instalasi.

Tujuh batch DO reguler. Review 31 Des S2 (1 SKU), 25 Des S1 (2), 30 Nov S1 (1) karena stok lintas jadwal #2361. Pending 29 Des S1, 15 Des S1, 1 Des S1. Done 20 Des S1. NO_ELIGIBLE_SURPLUS_FOR_PREVIEW. Preview dan transfer belum terbukti.

Berikutnya jalankan bash script/audit_uat03_surplus.sh sebagai root di erp-19632. Cocokkan ID produk UAT, saldo yang dilindungi setiap batch termasuk yang belum punya DO, quant yang masuk perhitungan dan mutasi selesai. Jangan mengubah transaksi atau melonggarkan validasi tanpa rekonsiliasi. Dokumen ini pada branch UAT, belum disatukan dengan main.

## Sinkronisasi P1 dengan DEV · 17 Des 2026 WIB

Feri menjalankan staging 0cb3f4b dari odoo19c / erp-yussyakmal-mrp-test-RO_SO. Dari 25 addon YA, hanya ya_sale_production_capacity 19.0.1.23.0 yang berbeda meskipun versi sama. Rencana 00a94b2040357e0d4d165e52dd2c866bd434c53e84ec5d4a5b686c943ae3f763. Script 5b127ad memasang models/planning_p1_guard.py dan memperbarui models/__init__.py di erp-19632 / uat-03-data. Hanya odoo-uat03 yang direstart, tanpa upgrade modul.

Bukti terminal dari Feri menunjukkan BACKUP /root/ya03-p1-83de5wp3, BACKUP_TOC_OK, P1_REGISTRY_AND_MOCK_CLOCK_OK. Dua koneksi awal ditolak sebelum UAT03_LOGIN_OK 8083 dan UAT03_YA_BASELINE_MATCH 25 DB_GUARDS 7. Tidak perlu mengulang deployment. Kesesuaian mencakup source 25 addon YA terhadap snapshot DEV setelah penyesuaian tujuh pengaman database. Tidak mencakup seluruh OCA, data transaksi, atau uji restore.

P1 diuji dengan simulasi jam buka/tutup. Publish aktual via GUI belum terverifikasi. Perubahan ini tidak merekonsiliasi mutasi historis. Lanjut audit baca-saja #2361, lalu verifikasi preview jika memenuhi syarat.
