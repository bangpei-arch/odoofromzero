# Kandidat lokal untuk DEV dan staging

21 Desember 2026 WIB · branch uat03/packing-surplus-e4bc84f · basis Git [68aaee4](https://github.com/bangpei-arch/odoofromzero/commit/68aaee4f55b2ae18a1f445bc0be4fc7333fd0f60)

Baca [handover DEV dan dependensi](CHECKPOINT_2026-12-21_DEV_PICKING_SO_GO_LIVE.md) dan [baseline staging](CHECKPOINT_2026-12-20_UAT02_BT_RSD_CHECKLIST.md). Audit sebelumnya menemukan 128 modul bersama, dua addon hanya di DEV dan 99 tabel transaksi kosong di staging. Tidak ada akses server pada tahap persiapan ini.

| Addon | DEV sebelumnya | Kandidat bersama | File |
|---|---|---|---|
| ya_so_picking_list | 19.0.1.0.0 | 19.0.1.0.1 | 7 |
| ya_initial_balance | 19.0.1.9.0 | 19.0.1.9.1 | 25 |

[Baseline dan SHA-256](../script/picking_opening_baseline.json) mengunci isi dan nama file. Hash lama cocok dengan checkout Git 68aaee4. Hook instalasi dan pemeriksaan saat pemakaian membatasi pasangan uat-03-data / odoo_dev dan uat-02 / odoo_staging. Hak Packing Admin, Accounting Manager, kontrol IDR, perhitungan, posting dan pembalikan tetap berlaku. Label contoh disesuaikan. Tidak ada penyalinan database, transaksi atau filestore antarlingkungan.

## Bukti lokal

Jalankan dari root branch aktif dengan Python 3.12 atau lebih baru.

```bash
python3 -B script/transport_picking_opening.py --source-check
python3 -B script/test_ya_so_picking_list.py
python3 -B script/test_ya_initial_balance.py
python3 -B script/test_transport_picking_opening.py
git diff --check
```

Lulus 4 + 10 + 12 tes. Simulasi penyalinan pada direktori sementara memeriksa kandidat yang sama di kedua tujuan. Perintah service, backup dan Odoo disimulasikan. Kasus negatif mencakup role tertukar, perubahan file, target salah, staging terisi, DEV belum sesuai, backup gagal dan upgrade gagal. Sembilan script test_ya_opening_*_dev.py lulus kompilasi dan pemeriksaan rollback. Fixture staging disiapkan dalam transaksi uji. Belum diuji lewat ORM, GUI, PostgreSQL atau restore aktual.

## Preflight baca saja 21 Desember 2026 WIB

[Commit kandidat 99504be](https://github.com/bangpei-arch/odoofromzero/commit/99504beabe0cc2c3c0137648e2eee76da75119aa) terverifikasi di GitHub. Source diperiksa lokal. Fungsi runtime dan baseline dari script kandidat dijalankan lewat SSH stdin di erp-19632 dengan Python -B tanpa menaruh file kandidat di server. Kueri memakai default_transaction_read_only. Kedua service aktif, konfigurasi, role, dependensi Python, Design B, 128 modul dasar dan status modul sesuai.

- DEV lulus pemeriksaan source versi lama dan 109 tabel. Ada 47 SO, 12 account_move, 164 stock_picking, 2086 stock_quant dan nol ya_opening_run.
- Staging lulus pemeriksaan ketiadaan kedua addon dan tabel lama terkait. Seluruh 99 tabel transaksi yang diperiksa kosong.
- Belum melakukan backup, upgrade, instalasi, restart atau uji GUI kandidat. Production tidak diakses. Tunggu persetujuan owner.

## Urutan berikutnya setelah persetujuan

1. Ulangi pemeriksaan tepat sebelum perubahan. Di erp-19632 jalankan [script](../script/transport_picking_opening.py) dengan --check --target dev lalu --check --target staging. Periksa konfigurasi, baseline modul, jumlah transaksi, role dan lokasi runtime. Hentikan proses jika ada selisih. Mode check hanya membaca target yang dipilih.
2. Saat ada persetujuan deploy gunakan --apply --target dev --confirm uat-03-data. Ini upgrade dua addon. Verifikasi dengan --verify --target dev, lalu uji GUI, ekspor, akses dan script rollback DEV. Pastikan data DEV utuh sebelum lanjut.
3. Setelah DEV lulus dan staging disetujui gunakan --apply --target staging --confirm uat-02. Script memeriksa DEV kembali sebelum instalasi staging. Lanjut --verify --target staging dan uji runtime terpisah. Periksa halaman login dan autentikasi pengguna, 11 menu, PDF, Excel, pembalikan, serta nol transaksi setelah uji. Pemeriksaan jumlah baris tidak membuktikan semua nilai identik.
4. Apply menghentikan satu service target, memeriksa koneksi, membuat dump, arsip filestore dan extra-addons, memvalidasi isi serta checksum sebelum penggantian. Simpan lokasi BACKUP_DIR dan SOURCE_WORK. Jika gagal sebelum Odoo dijalankan, source lama dikembalikan dan service dicoba dinyalakan. Setelah perintah Odoo dimulai, kegagalan menghentikan service target untuk pemulihan manual. Periksa log, cocokkan SHA256SUMS dan pulihkan database, filestore serta source sebagai satu set dengan persetujuan owner sebelum menyalakan kembali. Jangan hanya menurunkan versi source.

Production di luar lingkup dan tidak tersedia sebagai target.
