# YA Production Capacity — Buffer Dapur, produksi bertahap dan late SO

**Checkpoint desain, 15 Desember 2026 WIB.** Acuan kode [main saat tinjauan](https://github.com/yussyakmal-dotcom/odoofromzero/tree/12af2a4324d4355ffa3f702730ff43705df3a9bc). Keputusan bisnis di bawah menggantikan aturan lama hanya untuk rancangan siklus baru. Status implementasi per fungsi ada di §10. DEV dan UAT-02 masih mengikuti implementasi sebelumnya.

## 1. Tujuan dan batas keputusan

SO Confirmed adalah komitmen kepada customer. RO dan Buffer Dapur (BD) berisiko tidak terjual. Prioritaskan SO sambil memperlihatkan dampak terhadap toko dan potensi surplus **sebelum Sales menekan Confirm**. Definisi ini untuk pemenuhan pesanan, bukan aturan pengakuan pendapatan akuntansi.

Pertahankan satu YA Production Capacity. Rekomendasi teknis untuk ditinjau adalah addon kecil khusus dokumen BD dan perubahan terarah pada integrasi yang ada. Tidak ada alasan menggandakan seluruh aplikasi, menu, master atau persediaan. Nama addon dan struktur internal belum ditetapkan.

## 2. Dari Planning sampai pengiriman

H adalah tanggal kirim. Setiap perhitungan mengikuti perusahaan, tanggal kirim, slot, dapur pembuat, SKU dan satuan dasar. Pertahankan Qty bulat, BoM yang valid, serta pemisahan slot. Jam berikut dalam WIB. Jam kebiasaan operator tidak otomatis menjadi batas sistem.

| Waktu | Tindakan | Hasil dan batas |
|---|---|---|
| Sebelum PP1 | Upload Planning Excel, periksa kelipatan resep dan Publish per dapur. Masukkan RO Toko, RO Paket, SO dan BD. | Draft belum dihitung. Revisi Planning mengikuti aturan yang sudah berlaku sebelum dikunci. |
| H-2 sekitar 08.00 | Admin Produksi melakukan Closing PP1 secara manual, lalu Review dan Produksi OK 1. | Kunci RO dan BD. Simpan data sumber dan MO1. SO tetap dibuka. Jangan menggeser batas pengguna lain secara diam-diam. |
| Setelah MO1 | Terbitkan MR1 dan lakukan transfer bahan. | Metode awal Full. Persiapan dan keputusan transfer yang sudah terbit tetap dilindungi. |
| H-1 mulai sekitar 08.00 | Produksi MO1 dapat berjalan dan selesai saat PP2 masih terbuka bila bahan siap. | Catat hasil dan Scrap aktual. SO berikutnya tidak mengubah MO1. |
| H-1 biasanya 08.00–10.00, sebelum 19.00 | Admin Produksi menutup PP2 secara manual. Konsolidasikan tambahan produksi yang diputuskan saat Confirm SO. | Finalisasi PP2 walaupun tambahan nol. Buat MO2 hanya jika diperlukan, kemudian MR2 dengan default Shortage. Tidak ada jeda wajib. |
| Sesudah PP2 hingga sebelum 20.00 H-1 | Late SO tetap dilayani per SKU. Kasus ini jarang. | Gunakan cadangan, pertimbangkan MO3 atau kurangi bagian RO. Tidak perlu mengulang PP1/PP2 seluruh produk. |
| Mulai 20.00 H-1 | Tutup penerimaan SO reguler dan keputusan tambahan produksi baru. | MO yang sudah terbit dapat diselesaikan. Pesanan khusus dilayani terpisah melalui proses standar Odoo jika diputuskan, tanpa membuka kembali YA. |
| H sekitar 02.00–04.00 | Setelah seluruh MO terkait Done, pindahkan hasil bersih ke PCK. | Periksa stok dan reservasi. Sisa BD ikut dipindahkan. |
| Sebelum kirim | Post Produksi, Auto Allocation, Review, Release Final, rakit Paket bila perlu. | Terbitkan DO Customer dan DO Toko melalui Buat / Buka DO Pelanggan dan Toko. |
| Pengiriman | PCK ke customer atau PCK ke Transit kemudian receipt toko. | Pertahankan pengiriman SO penuh, Qty aktual kirim dan terima, pelacakan selisih dan pencegahan validasi ganda. |

Pukul 08.00 PP1 adalah acuan kerja dengan pilihan manual oleh owner. H-1 pukul 19.00 adalah batas kerja PP2, bukan persetujuan untuk menerbitkan MO otomatis. Waktu transfer dini hari mengikuti contoh S1. Jam kirim S1 05.00, S2 09.00 dan S3 11.00 tidak diubah oleh dokumen ini.

## 3. Buffer Dapur dan keputusan PP1

- Admin Produksi memakai template Excel per dapur dan SKU berdasarkan Planning Published. Usulan identitas dokumen mengikuti tanggal dan slot. Simpan Qty diminta dan Qty yang masuk rencana secara terpisah. Cegah upload berulang menggandakan kebutuhan.
- BD berupa cadangan produk jadi dalam rencana MO1. BD tidak mempunyai toko tujuan, DO sendiri, mutasi stok saat Confirm, ataupun gudang khusus. Tidak mengubah WIP atau Premix.
- Prioritas kapasitas per SKU adalah SO langsung dan komponen SO Paket, RO Paket, RO Toko reguler, terakhir BD. Uraikan komponen buatan dapur satu kali. Komponen yang bersumber di PCK tetap ditangani di PCK.
- Total SO yang melebihi Max tidak boleh dikonfirmasi. Jumlah rencana MO1 + MO2 + MO3 tidak boleh melebihi Max. Tidak ada override dalam simulasi baru. Hasil aktual lebih tetap dicatat sesuai fisik.
- Hitung ruang BD sebagai maksimum antara nol dan Max dikurangi SO, RO Paket dan RO biasa. BD yang masuk rencana adalah nilai lebih kecil antara Qty BD diminta dan ruang tersebut. Bulatkan total kebutuhan ke atas sesuai resep dengan batas Max yang sudah valid. Pertahankan riwayat permintaan RO walau pemenuhan turun.
- Contoh Max 1.000, SO 250, RO 700, BD 200. BD masuk rencana 50. Rencana MO1 1.000. Sisa permintaan BD 150 tidak memicu MO2.
- Sisa BD yang tidak terpakai mengikuti prorata surplus ke toko pemesan SKU yang sama. Hindari penerima fiktif dan DO kosong. Konversi menjadi WIP ditunda.

## 4. Simulasi Sales sebelum Confirm

Perlihatkan per SKU jumlah SO sebelumnya, tambahan SO, sisa Max untuk SO, sisa kapasitas resep, cadangan yang dapat dipakai, stok bebas lain yang sah, kekurangan, ukuran resep, tambahan produksi, surplus dan pengurangan RO. Pisahkan stok fisik dari hasil yang masih direncanakan. Simulasi hanya membaca. Bila fakta berubah sebelum Confirm, hitung ulang.

| Kondisi | Tindakan |
|---|---|
| SO kumulatif akan melebihi Max atau waktu sudah mencapai batas akhir | Tolak Confirm reguler. Tidak ada komitmen, MO atau DO baru. |
| Surplus resep, sisa BD atau stok bebas yang sah mencukupi | Gunakan cadangan sekali. Tidak perlu tambahan produksi. |
| Ada kekurangan dan kapasitas resep masih tersedia | Sales berkoordinasi dengan Produksi dan Gudang. Bandingkan membuat resep tambahan dengan mengurangi bagian RO, termasuk potensi scrap. Tidak ada tambahan jenjang persetujuan yang disepakati. |
| Tambahan produksi tidak memungkinkan atau tidak layak | RO biasa boleh dikurangi juga setelah PP2 hingga batas akhir. Pertahankan prioritas RO Paket di atas RO biasa. Jangan kurangi SO yang sudah dikonfirmasi. |
| Alternatif komersial | Ubah jumlah, jadwal atau SKU pada Quotation, lalu simulasi ulang. Arem-arem supplier adalah SKU berbeda meskipun sejenis. Tidak ada substitusi otomatis. Modul konsinyasi masih terpisah. |

Contoh MO1 1.000, SO 400, RO 500 dan BD 100. SO tambahan 120 menyisakan kekurangan 20 setelah memakai BD. Dengan resep 250 dan ruang Max cukup, tampilkan dua pilihan. Tambahan satu resep menyisakan 230 di atas permintaan, atau tanpa produksi tambahan RO menerima 480. Sales memutuskan sebelum Confirm. Jangan selalu membuat satu resep atau selalu mengurangi RO.

### Cara mencegah hitung ganda — usulan implementasi

1. Simpan keputusan bersama SO yang berhasil dikonfirmasi. SO tambahan 120 pada contoh di atas dapat menghasilkan komitmen satu resep. Sales berikutnya harus melihat sisa 230 sebelum MO2 diterbitkan.
2. Gunakan satu representasi untuk setiap sumber. Ketika komitmen menjadi MO, ganti proyeksi dengan MO yang tertaut. Setelah Done, gantikan rencana dengan hasil aktual bersih. Jangan menambahkan stok fisik yang sama ke hasil MO, BD dan surplus. Scrap yang sudah tercermin di saldo tidak dipotong lagi.
3. Hitung kebutuhan SO kumulatif sekali tanpa mengurangi kapasitas atau stok dua kali. Pisahkan reservasi pihak lain, slot lain, dan stok dapur yang memang belum terikat. Kunci dan validasi kembali saat Confirm agar dua Sales tidak mengambil sisa yang sama.
4. Pisahkan dua angka. Sisa kapasitas produksi = Max dikurangi MO terbit dan komitmen tambahan yang belum menjadi MO. Sisa batas SO = Max dikurangi SO kumulatif. Sisa kapasitas produksi nol masih memungkinkan SO dari porsi RO yang dapat dialihkan.
5. Rekam perubahan proyeksi RO tanpa menulis ulang permintaan asli. Bila hasil kurang atau Scrap membuat komitmen SO tidak bisa dipenuhi, tampilkan kekurangan untuk ditangani. Jangan memalsukan ketersediaan.
6. Simpan PP1 dan PP2 sebagai riwayat tetap. Final Packing memakai seluruh SO sah sampai penutupan akhir, termasuk late SO, tanpa mengubah snapshot PP2.

## 5. DO Customer, DO Toko dan pesanan khusus

**Keputusan owner 15 Desember 2026, menggantikan usulan DO awal.** Confirm SO YA mengikat kapasitas dan komitmen pemenuhan penuh sejak pesanan dikonfirmasi. Pertahankan alur yang ada tanpa membuat DO native atau reservasi stok pengiriman saat Confirm. Jika keadaan luar biasa menghalangi pemenuhan, tangani sebagai pengecualian. Jangan otomatis mengurangi Qty SO atau mengizinkan pengiriman parsial.

Setelah Release Final dan MO Paket yang diperlukan Done, gunakan Buat / Buka DO Pelanggan dan Toko untuk menerbitkan DO Customer sesuai SO dan DO Toko sesuai alokasi. Simpan Review saja belum menerbitkan DO. Membuka ulang tidak boleh membuat dokumen ganda. Validasi pengiriman customer tetap memerlukan Qty penuh dan barang siap di PCK.

Bila Sales memerlukan cetakan lebih awal, gunakan rancangan laporan persiapan pengiriman dari SO Confirmed dengan referensi nomor SO. Cetakan ini opsional, tidak memindahkan stok dan tidak menjadi bukti pengiriman. Belum ada implementasi laporan baru atau perubahan kebijakan invoice dan piutang.

DO Toko tetap terbit sesudah alokasi final. Simpan RO asli, alokasi, pengiriman dan penerimaan aktual. Terapkan prorata ke toko pemesan untuk surplus maupun kekurangan termasuk setelah late SO. Jika suatu SKU tersisa tanpa toko pemesan, jangan membagi ke toko lain secara otomatis.

Setelah batas akhir, jalur standar SO, MO, kebutuhan atau transfer bahan dan DO berdiri sendiri. Tidak ikut konsolidasi, Max dan alokasi YA. Pastikan pemisahan dengan reservasi native dan rute stok yang tepat. Otomatisasi rangkaian standar belum dibuktikan pada konfigurasi ini.

## 6. Simulasi rujukan untuk pengujian berikutnya

Contoh Sosis Lampung, ASN, kirim 18 Desember 2026 S1. Max 1.500 pcs, resep 250, stok awal nol. RO biasa 500 (Kedaton 250, Unila 150, Bandara 100), komponen RO Paket 100, BD 100. Tidak ada perubahan pada database.

| Kejadian | SO kumulatif | Rencana termasuk komitmen | Cadangan setelah RO | Ruang produksi |
|---|---:|---:|---:|---:|
| PP1 pada H-2, kebutuhan 970 dibulatkan | 270 | 1.000 | 130 | 500 |
| H-1 08.15, tambah 100 | 370 | 1.000 | 30 | 500 |
| 08.45, tambah 240, putuskan tambah satu resep | 610 | 1.250 | 40 | 250 |
| 09.00, tambah 30 memakai sisa komitmen | 640 | 1.250 | 10 | 250 |
| 09.30, PP2 menerbitkan MO2 250 sekali | 640 | 1.250 | 10 | 250 |
| 14.00, tambah 200 dengan MO3 250 | 840 | 1.500 | 60 | 0 |
| 16.00, usulan tambah 700 ditolak karena 1.540 melampaui Max | 840 | 1.500 | 60 | 0 |
| 20.00, tutup reguler | 840 | 1.500 | 60 | 0 |

Hasil MO1/MO2/MO3 masing-masing 1.010, 250, 250. Scrap 5, 3, 2. Hasil bersih 1.500 = SO 840 + konsumsi Paket 100 + RO reguler 560. Prorata akhir 280, 168, 112. Jika Kedaton terima 278, total terima reguler 558 dan 2 tersisa di Transit. Tujuh SO Confirmed menghasilkan tujuh DO Customer setelah Final Packing, termasuk pesanan yang masuk setelah PP2.

**Cabang alternatif terpisah pada 19.00.** Dari SO 840, cadangan 60 dan ruang produksi nol, terima late SO 200. SO menjadi 1.040, RO Paket tetap 100 dan RO reguler menjadi 360. RO asli 500 tetap tersimpan. Tidak ada MO baru. Total 1.500. Uji ulang transaksi sama tepat 20.00 harus ditolak di YA.

## 7. Dampak terhadap addon dan hasil yang dilindungi

Tinjauan statis terarah pada kode main, bukan bukti eksekusi. Nama file tanpa path di bawah berada di [model kapasitas](../addons/ya_sale_production_capacity/models/). Sebagian besar aturan lintas tahap ada pada ekstensi di addon ini. Jangan mengganti seluruh modul dasar hanya karena nama menunya terkait.

| Area | Temuan dan tindakan yang diperlukan |
|---|---|
| ya_production_planning, ya_store_ro, ya_package_store_ro | Pertahankan upload, Publish, Max, revisi dan jejak RO. Gunakan sumber baru BD pada pp1_native_sources.py, pp1_design_b_rules.py dan pp1_snapshot.py. Periksa antrean berbasis demand di consolidation_timer_queue.py termasuk kasus hanya BD. Uraikan Paket sekali. |
| ya_workflow_navigation dan akses | Pertahankan satu aplikasi. Tambah pintu masuk BD, gunakan Review yang ada. closing_lifecycle.py memakai Packing Admin dan default Scheduled PP1. Petakan kebutuhan Admin Produksi tersendiri tanpa memperluas hak semua orang. Review akses per akun UAT tetap ditunda. |
| ya_sale_production_capacity, Sales dan Closing | consolidation_cutoff_gate.py menganggap finalisasi PP2 sebagai penutupan SO. capacity_booking.py juga menolak booking setelah finalisasi. sales_impact_preview.py memakai pp2_native_sources.py yang menolak PP2 final. Pisahkan waktu admission SO dari release PP2 di seluruh jalur, termasuk validasi saat Confirm. |
| MO1 lebih awal, hasil dan Scrap | closing_lifecycle.py memblokir posting sebelum PP2. ya_mo_component_consumption/models/consumption.py memanggil pemeriksaan tersebut. pp2_native_sources.py meminta hasil Done sama dengan rencana. mo_scrap_guard.py dan ya_mo_scrap_navigation/models/scrap_navigation.py perlu menangani MO1 sebelum PP2 dan MO3. Pertahankan dasar konsumsi tiap komponen, biaya native, hasil lebih dan pengurangan Scrap sekali. |
| PP2 dan produksi tambahan | pp2_release_core.py masih menghitung tambahan khusus kekurangan SO. Gunakan keputusan sebelum Confirm, lindungi dari duplikasi dan jangan mengganti snapshot historis. mo2_release.py, mo_production_navigation.py dan tampilan tahap perlu mengenali late SO serta MO3. |
| ya_material_requirement | Pertahankan Full/Shortage, transfer antar dapur, keputusan nol dan proteksi penerbitan. mr_stage_policy.py dan mr_stage_register.py hanya mengenali MR1/MR2. mo2_material_wave.py terikat ke baris MO2. Gunakan kembali mekanisme material untuk MO3 yang benar-benar ada. |
| ya_finished_packing_transfer | finished_packing_integration.py dan tampilan FG menghimpun MO1/MO2. Sertakan semua MO terkait, cegah handoff selama keputusan tambahan belum selesai. Periksa hasil dan stok native tanpa menggandakan transfer. |
| SO dan Post Produksi | Pertahankan pengaman tanpa picking pada Confirm di sale_order.py dan capacity_booking.py serta pencegahan DO ganda di final_packing_delivery_bridge.py. final_packing_demand.py memeriksa kesamaan ledger PP2. Sesuaikan pembacaan permintaan agar mencakup late SO sampai penutupan akhir tanpa mengubah riwayat PP2. Pertahankan penerbitan lewat final_packing_distribution.py dan navigasi DO yang ada. |
| ya_packing_store_delivery | Pertahankan prorata, validasi, alasan Qty nol, penerimaan setelah dispatch, stok Transit dan riwayat selisih. Jangan membuat DO toko dari BD. |
| ya_capacity_reporting | inventory_report.py dan production_report.py membatasi tahap ke dua pilihan. Perlu cakupan MR3 dan MO3. Pertahankan asal RO pada store_receipt_report.py, satuan, nol vs belum diketahui dan total tanpa duplikasi. Tidak menambah laporan baru pada tahap desain. |
| ya_integer_quantity, WIP, Premix, purchasing dan accounting | Pertahankan kontrol kuantitas, siklus WIP/Premix, pembelian dan transaksi native. Tidak mengubah BoM, stok, akun atau konfigurasi. Uji bahwa pengaman untuk MO YA tidak menjangkau MO standar atau WIP. |

## 8. Urutan kerja yang disarankan dan batas QA

1. Uji aturan hitung per SKU tanpa menulis transaksi. Gunakan contoh bagian 3, 4 dan 6, Max persis dan terlampaui, RO nol, Paket dan dua Sales yang mencoba memakai cadangan sama. Pisahkan komitmen dengan stok aktual.
2. Buat BD per dapur dan penggabungan PP1. Periksa upload ulang, koreksi sebelum closing, BD terpotong sebagian atau nol, serta skenario tanpa BD. Jaga dokumen yang sudah dikunci.
3. Integrasikan closing, MO1 lebih awal, keputusan SO dan PP2. Uji hasil aktual lebih/kurang dan Scrap sebelum PP2. Tangani SO masuk di antara Closing dan Produksi OK. Uji PP2 tanpa MO2 dan PP2 dengan komitmen berulang.
4. Tambahkan late SO, MO3 dan MR terkait, transfer, tampilan serta laporan. Uji pukul 19.59 dan 20.00 WIB, SKU tanpa MO3, selisih antar slot dan pengulangan klik. Jangan menjalankan cut-off hanya lewat cron karena layanan khusus UAT memakai cron 0 pada konfigurasi terakhir.
5. Uji batas integrasi yang berubah. Pastikan late SO dihitung sekali di Final Packing dan tidak memiliki DO sebelum penerbitan. Setelah Release Final dan perakitan Paket yang diperlukan, pastikan DO Customer sesuai seluruh SO, DO Toko mengikuti alokasi akhir dan membuka ulang tidak menduplikasi pengiriman. Pertahankan receipt toko.
6. Aktifkan kelak hanya pada siklus baru yang disepakati. Siklus lama tetap memakai bukti dan aturan asal. Tidak ada migrasi ulang transaksi, instalasi atau penulisan UAT pada tahap ini.

## 9. Pertanyaan terbuka sebelum bagian terkait dibangun

- Setelah PP2, apakah MO3 dibuat langsung saat Confirm yang memerlukan tambahan atau diterbitkan Admin Produksi dari komitmen per SKU? Usulan untuk kejadian langka adalah aksi per SKU tanpa antrean PP3 baru. Tentukan perlakuan bila ada pesanan berikutnya setelah MO3 terbit.
- Jika PP2 belum ditutup sebelum 19.00, bagaimana penanganan operator? Hindari release otomatis tanpa keputusan. Pastikan jadwal S2/S3 dan prioritas Special Cutoff terhadap jam akhir yang disepakati.
- Jika SKU hanya memiliki BD dan tidak ada toko pemesan, siapa menentukan tujuan sisa? Usulan sementara adalah meminta keputusan di Review, tanpa alokasi otomatis. Pastikan apakah stok bebas dari hari sebelumnya mengurangi BD saat PP1 atau hanya tersedia dalam simulasi SO.
- Konfirmasi perlakuan bila hasil berubah di antara Confirm dan PP2. Usulan mempertahankan janji SO dan menampilkan selisih sebelum release. Periksa pula SKU late SO yang belum memiliki MO1 pada siklus itu.

**Baseline desain:** status implementasi terbaru di bawah. [Status proyek](MASTER_PROJECT_STATUS.md) dan [checkpoint UAT-02](CHECKPOINT_2026-12-14_UAT02_MASTER_ONLY.md) menyimpan baseline implementasi dan batas uji sebelumnya.

## 10. Checkpoint implementasi BD dan PP1 — 15 Desember 2026 WIB

**SOURCE READY, DEV dan GUI pending.** [Source 6af5067](https://github.com/yussyakmal-dotcom/odoofromzero/commit/6af50679ddfdfdcdb61e19b9aa0d942931fe1ace). Satu fungsi baru di aplikasi yang sama. Tidak ada instalasi, perubahan database atau restart di sesi ini.

- ya_kitchen_buffer 19.0.1.0.0 menambah Sebelum Produksi → Buffer Dapur. Mengikuti akses Manufacturing Manager yang sudah digunakan untuk Upload Planning. Belum ada perubahan anggota grup atau hak Closing. Dokumen per Planning Published di perusahaan aktif, tanggal kirim, slot, dapur. Judul mengikuti tanggal, slot dan kode dapur.
- Unduh XLSX dari Draft. Isi hanya Qty BD. Baris kosong atau nol dilewati, Qty negatif, pecahan, formula, SKU ganda, template tidak cocok dan seluruhnya nol ditolak. Muat ulang mengganti baris Draft setelah validasi. Confirm mengunci dokumen. Pengguna tidak mengubah baris langsung. BD mengikuti batas penerimaan RO yang sedang berlaku. Versi ini belum menyediakan koreksi BD Confirmed.
- Lima integrasi Python dalam ya_sale_production_capacity. Hanya BD Confirmed ikut antrean, pembacaan sumber PP1, perhitungan Max, simulasi Sales sebelum PP1 dan Review. Snapshot PP1 memuat bukti permintaan dan hasil. BD tidak membuat RO atau penerima baru. Sisa sudah mencakup BD dan surplus pembulatan. Tidak otomatis memotong BD dengan stok lama. SKU tanpa penerima toko perlu review sebelum penerbitan bila surplus tidak dapat dibagikan.
- Tidak mengubah default Closing, syarat MO1 menunggu PP2, admission setelah PP2, MO3, MR, DO, WIP, Premix, atau UAT-02. Ini bagian pertama. Keputusan tahap berikutnya di atas masih desain. Gunakan pilihan Manual yang sudah ada bila diperlukan untuk slot baru sebelum Closing RO.
- Bukti lokal: script/test_bd_pp1_ya.py lulus 1.488 kombinasi dan validasi XLSX. Perbandingan 24.024 kasus tanpa BD dengan perhitungan di 94dc96c identik. Simulasi objek pengganti Odoo berhasil dari sumber hingga usulan MO1, termasuk penolakan digest lama. Compile Python, XML dan XPath Review, bash -n, serta percobaan lima patch pada salinan sumber DEV lama lolos. Belum ada Odoo runtime di workspace.
- Target tunggal odoo19c, erp-yussyakmal-mrp-test-RO_SO, odoo19.service port 8069. Setelah git pull --ff-only jalankan bash script/install_bd_pp1_dev_ya.sh --apply, spool stdout dan stderr ke ~/bd_pp1_dev.txt. Gunakan prosedur backup GUI yang ada. Installer memeriksa sumber DEV lama, menyimpan salinan lima file, mempertahankan cara aktivasi Design B setempat, memasang hanya addon BD, lalu memulai kembali service dan menjalankan script/qa_bd_pp1_dev_ya.py. Jika sumber berbeda, periksa log sebelum melanjutkan. Jangan menimpa seluruh addon kapasitas dari main. Bila instalasi belum commit dan modul masih uninstalled, script mencoba mengembalikan source. Setelah install berhasil, jangan ulang install untuk kegagalan QA. Pemulihan setelah commit perlu pasangan ZIP GUI dan source sesuai baseline.
- Harapkan DEV_BD_PP1_INSTALLED, BD_VIEWS_PASS, BD_DRAFT_CONFIRM_REVIEW_MO1_PROPOSAL_PASS dan BD_PP1_DEV_ROLLBACK_PASS. Uji QA sementara menggunakan satu baris Planning lama sebagai referensi untuk tanggal kosong di masa depan, tanpa menerbitkan MO. Jika tidak tersedia, BD_QA_PENDING_NO_PUBLISHED_SAMPLE. Rollback hanya untuk data QA.
- GUI terarah berikutnya: pada slot baru terbuka pilih Planning Published. Coba upload dua kali di Draft, cek satu baris per SKU dan nama produk, Confirm lalu Refresh Review PP1. Bila Max 1.000, SO 250, RO reguler 700 dan BD 200, periksa BD Diminta 200, BD Masuk MO1 50, MO1 1.000, Sisa 50. Jangan mengulang Produksi OK historis. Tunggu penerimaan fungsi ini sebelum pekerjaan Closing berikutnya.

### 10.1. DEV 7cb4ac9 — instalasi berhasil, uji PP1 tertunda

Feri melaporkan odoo19c, odoo19 active, DEV_BD_PP1_INSTALLED dan BD_VIEWS_PASS. Salinan sumber /home/feri/backup-bd-pp1-source.JS4iV13o. QA mencapai prepare_mo1_proposals lalu berhenti karena pengguna shell tidak memenuhi pemeriksaan Packing Admin. Jalur finally memanggil rollback. Belum ada bukti penanda akhir BD_PP1_DEV_ROLLBACK_PASS.

Perbaikan terbatas pada script/qa_bd_pp1_dev_ya.py. Persiapan data sementara tetap memakai shell. View konsolidasi, pembacaan final, proposal MO1 dan wizard PP1 memakai pengguna internal aktif yang sudah memiliki grup Packing Admin di perusahaan terkait, tanpa sudo untuk menjalankan aksi tersebut. Jika tidak tersedia pengujian berhenti sebelum membuat data. Tidak mengubah hak, addon, kebijakan maupun layanan. Kompilasi dan simulasi pemilihan pengguna lokal lulus. Jalankan hanya QA shell ulang setelah git pull, jangan ulang installer. Verifikasi BD_DRAFT_CONFIRM_REVIEW_MO1_PROPOSAL_PASS dan BD_PP1_DEV_ROLLBACK_PASS sebelum GUI. Tidak menerbitkan MO.

### 10.2. DEV 43471f3 — QA BD dan Review PP1 PASS, GUI pending

15 Desember 2026 WIB. Feri menjalankan script/qa_bd_pp1_dev_ya.py melalui Odoo shell pada odoo19c / erp-yussyakmal-mrp-test-RO_SO setelah pull 43471f3. Ketiga penanda terminal diterima.

- BD_VIEWS_PASS — definisi tampilan dapat dimuat oleh Odoo.
- BD_DRAFT_CONFIRM_REVIEW_MO1_PROPOSAL_PASS — satu SKU sementara, upload ulang mengganti baris Draft, Draft belum mengubah perhitungan, Confirm mengunci dokumen. Permintaan Max + 1 dibatasi menjadi Max di Review PP1 dan usulan MO1. Pemeriksaan Packing Admin berhasil tanpa mengubah grup.
- BD_PP1_DEV_ROLLBACK_PASS — setelah rollback, dokumen BD dan Planning sementara tidak ditemukan. Tidak ada penerbitan MO atau transfer.

Menutup kendala §10.1. Jangan ulang installer atau QA tersebut. Berikutnya verifikasi GUI DEV pada Planning Published dengan slot uji terbuka. Periksa template, SKU dan Qty bulat, Confirm BD serta kolom BD Diminta, BD Masuk MO1, MO1 dan Sisa di Review PP1. Tidak perlu Closing atau Produksi OK 1 untuk review. Confirm GUI tersimpan sehingga gunakan siklus uji khusus. Penanda backend belum membuktikan tampilan browser, transaksi campuran SO/RO/BD di DEV, atau penerbitan MO aktual.

### 10.3. DEV — GUI BD diterima owner, uji RO Toko berlanjut

15 Desember 2026 WIB. Owner menyatakan BD sudah lolos dan sedang mencoba RO Toko. Pertahankan fungsi BD yang diterima. Pesan validasi format Planning muncul saat file RO dimasukkan ke import Planning. Gunakan RO Toko → Upload RO Baru. Hasil Confirm RO dan angka gabungan RO dengan BD di Review PP1 untuk siklus ini belum dilaporkan. Tidak perlu mengulang BD, melakukan Closing atau menerbitkan MO untuk memeriksa review.

### 10.4. Quotation sebelum PP1 — proyeksi BD, source siap, DEV pending

Owner melaporkan upload RO berhasil dari menu yang sesuai. Pada ASN 2026-Dec-25 S1, SKU 10040, owner menunjukkan BD Confirmed 100 pcs dan Max 250. Layar Sales menunjukkan SO Confirmed 20, RO biasa 45, RO Paket 0 dan SO ini 1. Tampilan Draft menghitung ulang plan_pp1 tanpa bd_qty meskipun sumber PP1 dan simulasi saat konfirmasi sudah memakainya.

Koreksi hanya pada sales_capacity_display.py. Proyeksi sebelum PP1 menggunakan bd_requested dari sumber yang sama dan memperlihatkan BD masuk MO1 serta surplus pembulatan dalam total cadangan. Setelah PP1 tampilkan kontribusi BD historis tanpa menambahkannya lagi pada MO1. Tidak mengubah batas SO, Confirm, reservasi, Closing, DO atau alur tanpa BD.

Uji lokal fungsi tampilan dengan data pengganti ORM, aturan aktual dan MarkupSafe pada main dan salinan DEV berhasil. Harapan untuk contoh jika BoM 250 dan data tetap sama adalah BD 100 → 100, surplus resep 85 → 84, cadangan 185 → 184, Tersedia SO 230 dan Sisa SO Setelah 229. Uji pembeda Max 500, resep 250, BD 185 dengan SO dan RO yang sama menghasilkan produksi 250 → 500. Uji juga BD terpotong, baris campuran, slot tutup, melebihi Max, sesudah PP1 dan hasil identik tanpa BD. Uji shell syntax dan penerapan patch pada salinan sumber DEV lulus. Belum diuji di Odoo langsung.

Jalankan script/update_bd_sales_display_dev_ya.sh --apply hanya di odoo19c. Salinan sumber otomatis dan restart odoo19, tanpa upgrade modul. Setelah DEV_BD_SALES_DISPLAY_UPDATED, muat ulang quotation Draft, periksa rincian tanpa melakukan Confirm untuk tes ini. Tidak perlu mengulang BD atau RO.

### 10.5. DEV 1ec5028 — pembaruan Sales berhasil, GUI Quotation pending

Feri menjalankan script/update_bd_sales_display_dev_ya.sh --apply di odoo19c. Empat bagian patch berhasil dengan offset satu baris. Hash hasil cocok, DEV_BD_SALES_RULES_PASS dan DEV_BD_SALES_DISPLAY_UPDATED dilaporkan. Service odoo19 aktif setelah restart. Salinan sumber /home/feri/backup-bd-sales-display.oEne4766.

Uji rumus menggunakan input contoh §10.4. Verifikasi browser masih terbuka. Muat ulang Quotation Draft yang sama, ASN 2026-Dec-25 S1, SKU 10040 Qty 1. Bila input tetap, periksa BD masuk MO1 100 → 100, surplus resep 85 → 84, total cadangan 185 → 184 dan kapasitas SO 230 → 229. Tidak perlu Confirm, mengulang BD/RO atau memasang ulang patch.

### 10.6. DEV — GUI Quotation Qty 50 sesuai proyeksi

Owner menunjukkan Quotation Draft ASN 2026-Dec-25 S1, SKU 10040 dengan Qty 50, berbeda dari contoh Qty 1 di §10.5. Max dan produksi 250 pcs, SO Confirmed 20, RO biasa 45, RO Paket 0. BD masuk MO1 tetap 100, surplus resep 85 → 35, total cadangan 185 → 135. Tersedia SO 230 → 180 termasuk 45 jatah RO. Status Tanpa tambah produksi sesuai. Ini proyeksi sebelum PP1, belum ada bukti Confirm SO atau perubahan stok.

Bila perlu menguji batas BD dengan data yang sama, ganti Qty Draft menjadi 100 tanpa Confirm. Harapan surplus resep 0, BD masuk MO1 85, proyeksi RO tetap 45, sisa SO 130. Tidak perlu mengulang instalasi atau kasus Qty 50.

### 10.7. DEV — GUI Quotation Qty 100 sesuai, penyerapan BD PASS

Owner menunjukkan Qty Draft 100 pcs untuk SKU 10040 pada skenario §10.6. SO Confirmed tetap 20. Produksi 250 → 250, RO Paket 0, jatah RO Toko 45 → 45, surplus resep 85 → 0, BD masuk MO1 100 → 85, total cadangan 185 → 85. Sisa SO 130 terdiri dari cadangan 85 dan jatah RO Toko 45. Status Tanpa tambah produksi sesuai. Hanya proyeksi Draft sebelum PP1, tidak membuktikan Confirm atau mutasi stok. Jangan mengulang kedua kasus.

Batas berikutnya bila data tetap sama — Qty Draft 200 menghabiskan cadangan 185 lalu mengurangi jatah RO sebesar 15 menjadi 30. Permintaan asli RO tetap 45. Hasil tercatat di §10.8.

### 10.8. DEV — GUI Quotation Qty 200 PASS

15 Des 2026, odoo19c, erp-yussyakmal-mrp-test-RO_SO, tampilan 1ec5028. Owner menunjukkan proyeksi Draft SKU 10040 untuk 2026-Dec-25 S1 ASN. RO masih terbuka. SO Confirmed 20 ditambah Draft 200 menghasilkan proyeksi SO 220. Surplus resep 85 dan BD 100 habis. Sisa 15 diambil dari jatah RO Toko 45 → 30, permintaan asli tetap 45. RO Paket 0. Produksi tetap 250, status Tanpa tambah produksi. Seluruh sisa SO 30 berasal dari jatah toko. Belum menguji Confirm atau mutasi stok.

Berikutnya uji Draft 231 pada data yang sama tanpa Confirm. Total 251 melampaui Max 250 sebesar 1 pcs. Harapan status Melebihi Max.

### 10.9. DEV — GUI Quotation Qty 231 PASS untuk tampilan batas Max

15 Des 2026, odoo19c, erp-yussyakmal-mrp-test-RO_SO, tampilan 1ec5028. Skenario §10.8, RO masih terbuka. Owner menunjukkan SO Confirmed 20, Tersedia SO 230, Draft 231, total proyeksi 251 terhadap Max 250. Sisa SO Setelah −1, status Melebihi Max. Kolom sesudah menampilkan tanda — karena usulan melampaui kapasitas.

Berikutnya periksa penolakan Confirm pada Draft 231 yang sama di DEV. Hasil yang diharapkan adalah quotation tetap Draft dan SO Confirmed tetap 20. Belum ada bukti Confirm untuk kasus ini.
