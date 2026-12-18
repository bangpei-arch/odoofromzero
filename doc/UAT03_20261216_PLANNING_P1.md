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

## 18 Des 2026 WIB — verifikasi aksi Publish terhadap Closing aktual UAT-03

Setelah sinkronisasi P1 5b127ad pada 17 Des, owner meminta verifikasi Publish setelah P1 to MO1 ditutup. Audit langsung SSH baca saja pada erp-19632 / uat-03-data dengan filter runtime `odoo-uat03`, port 8083, checksum `models/planning_p1_guard.py` `91428117e29d81b8de2eb9b8114d807e21036c1f8a635a390b52287175eeebc6` OK. `P1_GUARD_REGISTRY_OK` memastikan extension Planning dan PlanningImport aktif; Design B enabled.

Menggunakan akun Manufacturing Manager aktif dan `SET TRANSACTION READ ONLY`, seluruh 89 Draft Planning yang tersedia mempunyai `ro_closed=True` menurut jam/catatan Closing aktual. Pemanggilan `action_publish()` pada masing-masing 89 record mengembalikan UserError P1 sudah ditutup, seluruh dapur terkunci, dan state tetap Draft. Contoh batch 85 tanggal 2026-Dec-31 S2 berstatus production_ok dengan 3 MO; Draft ASN ID 226 dan tujuh dapur lain pada slot itu ditolak. `UAT03_P1_PUBLISH_READONLY_PASS`, transaksi rollback. Tidak ada Draft slot terbuka untuk kontrol positif aktual (`NO_OPEN_DRAFT_FOR_CONTROL`); simulasi jam buka/tutup sebelumnya sudah PASS. Belum ada penerimaan browser terpisah atau uji ulang Create/Save Draft/Upload pada sesi ini. Tidak ada perubahan source/service/data. Jangan ulang instalasi atau sinkronisasi P1.

Owner melaporkan "sudah ok" setelah uji GUI Publish pada Draft jadwal P1 tertutup. Terima sebagai GUI owner PASS untuk pemblokiran Publish. Tidak ada alasan mengulang pengujian tersebut. Kontrol positif slot terbuka serta uji konkurensi dan jalur Upload/Save Draft aktual belum dibuktikan pada sesi ini.
