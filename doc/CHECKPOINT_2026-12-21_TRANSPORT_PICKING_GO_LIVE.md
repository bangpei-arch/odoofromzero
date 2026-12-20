# Transport Picking List SO dan Initial Balance & Go Live

21 Desember 2026 WIB · branch uat03/packing-surplus-e4bc84f · [kandidat 99504be](https://github.com/bangpei-arch/odoofromzero/commit/99504beabe0cc2c3c0137648e2eee76da75119aa) · [preflight dan dependensi](CHECKPOINT_2026-12-21_KANDIDAT_PICKING_GO_LIVE.md)

Owner menyetujui backup dan upgrade DEV lebih dahulu, dilanjutkan backup dan instalasi staging setelah DEV lulus. [Script transport](../script/transport_picking_opening.py) dijalankan dari /root/ya-picking-QCIJZhiu di erp-19632. Production tidak diakses. Jangan mengulang apply dengan baseline lama.

| Target | Service | Backup sebelum perubahan | Direktori kerja source |
|---|---|---|---|
| uat-03-data | odoo-uat03 · 8083 | /root/uat-03-data-picking-opening-3vbipyay | /opt/odoo-dev/.picking-opening-4k88tavi |
| uat-02 | odoo-uat02 · 8079 | /root/uat-02-picking-opening-zhi195qo | /opt/odoo-uat02/.picking-opening-8setjk2m |

Setiap backup offline mencakup database.dump, filestore database terkait, extra-addons dan SHA256SUMS. Pemeriksaan blob, pembacaan pg_restore, perbandingan tar dan checksum lulus sebelum perubahan. Checksum diperiksa ulang setelah tes. Restore penuh belum disimulasikan. Proses Odoo sekali jalan saat upgrade dan instalasi melaporkan gagal membuat direktori log sehingga output dialihkan ke terminal. Kedua service aktif dan halaman login terverifikasi kembali.

## Hasil teknis

- Kedua target memiliki 130 modul terpasang. Perbandingan byte langsung dan hash terhadap [baseline](../script/picking_opening_baseline.json) cocok untuk ya_so_picking_list 19.0.1.0.1 (7 file) dan ya_initial_balance 19.0.1.9.1 (25 file).
- Sidik isi 109 tabel DEV sebelum upgrade, sesudah upgrade, sesudah tes dan setelah deploy staging sama. Total 21.593 baris. SHA-256 agregat atas ringkasan per tabel dari MD5 baris JSON terurut adalah cc7102de8eb39c1e92624852c259e39a14ad604421250d85141b599b6a66f19f. Staging awal 99 tabel kosong, akhir 109 tabel kosong termasuk 10 tabel saldo awal permanen. Cakupan tidak meliputi nomor urut yang dapat terpakai saat pengujian.
- Odoo Form dan ORM pada kedua target memperlihatkan 11 dari 11 menu untuk Administrator. Picking List DEV dengan tanggal kirim 26 Des 2026, jadwal S1 dan mode lengkap menghasilkan empat bagian dan ekspor PDF serta Excel. Pada staging kosong kedua tombol menolak ekspor tanpa SO sesuai desain. Renderer staging menghasilkan PDF dan Excel untuk empat mode memakai paket contoh di memori.
- Sembilan script `test_ya_opening_*_dev.py` lulus di setiap target dengan rollback. Cakupan meliputi posting, stok dan HPP, piutang dan utang, kas dan bank, DP, aset, marketplace, dokumen terbuka dan rekonsiliasi akhir. Pengujian tidak mengimpor saldo riil.

## Konfirmasi owner dan batas pengujian

Pada 21 Desember 2026 WIB, owner mengonfirmasi berhasil login ke DEV `uat-03-data` dan staging `uat-02` setelah deployment. Pengujian teknis kedua addon selesai. Penerimaan seluruh alur GUI oleh owner dan rekonsiliasi dengan Excel saldo awal riil masih terbuka. Production belum diotorisasi.
