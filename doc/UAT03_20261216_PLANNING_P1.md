# UAT-03 · Production Planning setelah P1 ditutup

Key user melaporkan bahwa planning dapur tambahan pada jadwal yang sudah ditutup dapat menghambat transfer ke Packing. Belum ada bukti deadlock PostgreSQL. Perbaikan ini mencegah perubahan cakupan dapur setelah P1 ditutup.

Di DEV, gunakan status ro_closed yang juga dipakai Antrean P1 ke MO1. Status ini memperhitungkan closing manual, cutoff terjadwal, dan batch yang sudah terbentuk. Kunci transaksi memakai tanggal kirim dan slot, berlaku lintas dapur. Preview hanya membaca status. Simpan dan Publish memeriksa kembali status di bawah kunci yang sama dengan Closing. Revisi resmi planning published, SO, P2, P3 dan transfer tidak diubah.

## Status

Sembilan uji lokal dengan simulasi ORM lulus. Instalasi dan uji transaksi DEV belum dilakukan. UAT-02 dan UAT-03 belum diubah. Data lama perlu ditinjau terpisah.

## Uji DEV sebelum promosi

1. Di odoo19c jalankan bash script/dev_planning_p1.sh --check. Periksa CLOSED_WITH_DRAFT. Skrip hanya menerima database erp-yussyakmal-mrp-test-RO_SO.
2. Untuk pemasangan di DEV jalankan bash script/dev_planning_p1.sh --apply. Layanan odoo19 berhenti sementara. Skrip menguji lima jalur pada slot tertutup dan membatalkan transaksi uji.
3. Gunakan jadwal baru yang masih terbuka. Publish dapur A, simpan draft B dan siapkan preview C. Tutup P1 dari sesi lain. Pastikan publikasi B, simpan C dan upload baru ditolak, termasuk sebelum MO1 diterbitkan.
4. Ulangi dengan cutoff terjadwal. Uji upload dan Publish dengan slot lain yang terbuka pada hari yang sama, serta slot sama pada tanggal lain yang masih terbuka.
5. Jalankan produksi A hingga transfer ke Packing. Cocokkan jumlah dan pastikan B dan C tidak masuk. Catat pesan atau traceback jika transfer masih gagal.
