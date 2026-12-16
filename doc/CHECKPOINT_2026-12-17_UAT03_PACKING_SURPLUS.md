# Packing Surplus UAT-03 · 17 Desember 2026 WIB

Feri melaporkan instalasi ya_packing_surplus 19.0.1.0.0 dari e4bc84f melalui installer 157a0ba --apply-all di erp-19632 / uat-03-data. Source khusus /opt/ya03.d1Tauajf/extra-addons. Percobaan awal terhenti karena koneksi lain, lalu PID 0 ketika service lain dihentikan sebelum pemeriksaan. Versi 157a0ba memeriksa ketiga service saat hidup sebelum menghentikannya.

Bukti terminal mencakup 12 tes OK, checksum OK, UAT03_PACKING_SURPLUS_PREFLIGHT_OK, BACKUP_TOC_OK di /root/ya03-surplus.5xqzOemX, SURPLUS_PROBE_OK after, ketiga service active dan UAT03_PACKING_SURPLUS_INSTALLED. Restore backup belum diuji. Jangan ulang instalasi.

Tujuh batch DO reguler. Review 31 Des S2 (1 SKU), 25 Des S1 (2), 30 Nov S1 (1) karena stok lintas jadwal #2361. Pending 29 Des S1, 15 Des S1, 1 Des S1. Done 20 Des S1. NO_ELIGIBLE_SURPLUS_FOR_PREVIEW. Preview dan transfer belum terbukti.

Berikutnya jalankan bash script/audit_uat03_surplus.sh sebagai root di erp-19632. Cocokkan ID produk UAT, saldo yang dilindungi setiap batch termasuk yang belum punya DO, quant yang masuk perhitungan dan mutasi selesai. Jangan mengubah transaksi atau melonggarkan validasi tanpa rekonsiliasi. Dokumen ini pada branch UAT, belum disatukan dengan main.
