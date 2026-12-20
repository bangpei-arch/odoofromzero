# Picking List Sales Order dan perakitan paket — 20 Des 2026 WIB

DEV uat-03-data, port 8083. Addon baru `addons/ya_so_picking_list` 19.0.1.0.0 pada branch uat03/packing-surplus-e4bc84f, basis deb5fd4. [Handover DEV](CHECKPOINT_2026-12-20_DEV_BT_RSD_CHECKLIST.md) dan [transport sebelumnya](CHECKPOINT_2026-12-20_UAT02_BT_RSD_CHECKLIST.md). Tidak mengakses staging atau production untuk fitur ini.

## Alur

Manufacturing → YA Production Capacity → SESUDAH PRODUKSI → Picking List Sales Order. Akses Packing Admin dengan hak baca SO. Pilih tanggal, jadwal S1/S2/S3, opsional customer dan SO. Laporan lengkap, rekap kebutuhan, checklist perakitan paket atau detail per SO dalam PDF dan XLSX. Ambil barang sekali dari rekap dapur dan PCK, rakit sesuai komposisi, bagikan ke masing-masing SO. Kolom aktual dan cek untuk diisi manual.

Wizard membaca komposisi saat konfirmasi lewat _ya_verified_confirmed_demand dari ya_sale_production_capacity, memeriksa baris dan kebutuhan serta memperingatkan jika resep berubah. Tidak mengubah logika existing atau membuat mutasi stok. SO Ready Stock dikecualikan. SO dengan pengiriman keluar selesai termasuk parsial hanya masuk riwayat dengan jumlah pesanan awal, bukan daftar sisa kirim.

## Bukti

- Empat uji lokal script/test_ya_so_picking_list.py lulus. Dump DEV sebelum instalasi /root/dev-so-pick.IOqQwZV8/dev.dump diperiksa dengan pg_restore. Tujuh file source cocok SHA256 dengan DEV. Login HTTP 200.
- Menu 438 terlihat untuk Administrator. Odoo Form 26/12/2026 S1 mode lengkap menghasilkan empat bagian untuk S00265–S00267 tanpa paket, kedua aksi ekspor menghasilkan URL. Browser meminta login sehingga unduhan GUI belum diverifikasi.
- Uji sementara dua SO berisi 2 dan 3 Hampers EID SET D. Chocochips 5 komponen + 2 satuan = 7 toples, Ring Keju Hampers dan Matcha Cookies masing-masing 5. Empat mode PDF/XLSX dan filter diuji. Transaksi uji di-rollback, jumlah record diperiksa kembali. Nomor urut dapat terpakai.
- Menunggu uji GUI owner. Gunakan SO produksi terkonfirmasi berisi paket untuk menguji perakitan. Belum ada persetujuan transport fitur ini.
