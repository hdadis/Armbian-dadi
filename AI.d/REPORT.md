# Audit dan hasil pengujian

Basis 3d1a37bd3a90d7518e0e8a7e648da30fbbb9fb9c. Lingkup tinjauan manual adalah rantai ALL serta alternatif relevan. Pemeriksaan sintaks juga mencakup berkas lain di root. Tidak ada installer asli yang dijalankan. Hanya ALL-AI dan direktori baru AI.d masuk diff. Aplikasi lama, termasuk LibreOffice, tidak dijadwalkan untuk dihapus.

## Regresi inventaris timer HG680P dan sandi AdGuard

Pada `eda7bfa`, wizard memanggil inventaris sebelum perulangan modul. Satu `TimeoutExpired` keluar dari wizard ke penanganan kegagalan global. Akibatnya semua modul yang belum diproses menerima alasan penundaan yang sama. Panggilan inventaris tambahan terjadi saat validasi dan aktivasi jadwal REFRESH. Penyebab lambatnya systemd pada perangkat belum diukur.

* Batas tiap perintah `list-units` dan `list-unit-files` untuk timer naik dari 5 menjadi 30 detik. Wizard memeriksa jadwal hanya bila REFRESH dipilih. Jika inventaris gagal, berkas untuk pemakaian manual tetap disiapkan dan aktivasi jadwal ditunda. Modul lain melanjutkan pemeriksaan masing-masing.
* Setelah APT, pemeriksaan sebelum aktivasi memakai satu inventaris baru. Hasilnya dipakai kembali sampai ada perubahan jadwal. Setelah migrasi dan setelah aktivasi, pemeriksaan diulang. Kesalahan setelah perubahan memicu rollback. Saat inventaris gagal dalam siklus REFRESH, pemeriksaan layanan tetap berjalan tanpa pembersihan, rotasi atau pemulihan otomatis.
* Aturan sandi AdGuard tetap 12–72 byte UTF-8. Sebelumnya wizard menyimpan kesalahan untuk dilaporkan saat giliran modul. Kini wizard langsung meminta perbaikan panjang atau konfirmasi, sebelum APT. Enter dapat melewati isian.
* **183 tes lulus per lingkungan** di Debian x86_64 dan Python 3.10 Jammy ARM64 melalui QEMU user. Sembilan tes tambahan mencakup inventaris lambat, kegagalan parsial, isolasi modul, penggunaan ulang hasil, rollback, mode pantau dan validasi sandi. Pemeriksaan Bash, ShellCheck, wizard pseudo-terminal, unit systemd mode user, Nginx, Unbound, audio virtual, logrotate dan simulasi APT juga lulus.
* Dengan proses `systemctl` tiruan yang tidur 6 detik, versi lama berhenti setelah 5,01 detik. Revisi ini mengenali `clean-stb.timer` setelah 6,01 detik. Pada penundaan 35 detik, simulasi instalasi berakhir setelah 30,04 detik. Modul base dan printer selesai, aktivasi REFRESH ditunda. Tidak ada paket atau timer sistem yang diubah pada uji ini.
* Uji ulang pada HG680P fisik dengan `sudo bash ALL-AI --install`. Periksa ringkasan modul, masukkan ulang sandi yang tidak valid di wizard, dan pastikan tidak ada jadwal pemeliharaan ganda. Deteksi LAN dan profil RAM tidak diubah.

## Instalasi otomatis dan pergantian HDD

Revisi lanjutan dari `a84684b` di `ai/armbian-optimization`. [Panduan pemasangan, resume dan rollback](README.md#instalasi-utama). Skrip asli dan launcher resmi Shinobi tetap utuh. Belum ada pengujian fisik revisi ini.

**Bagian yang dipakai kembali.** Validator dan penyimpanan privat pusat kredensial, transaksi `Plan` dan rollback berbasis hash, simulasi dan hook APT, profil RAM, pengaman DNS, pemeriksaan tujuan unduhan, pengaman bind CCTV dan pemeriksaan jadwal REFRESH. Algoritme MOCP, lima menu Telegram dan urutan aplikasi tetap.

**Perubahan.** Satu wizard di awal `--install` memakai kembali nilai valid, menawarkan pembuatan akun biasa terkunci, menangani isian yang belum tersedia dan mengumpulkan keputusan berisiko sebelum pemasangan. IP LAN dipilih dari IPv4 privat aktif. AdGuard baru memakai hash bcrypt dan bind spesifik. Konfigurasi standar, dependensi yang lulus validasi dan timer tanpa konflik dijalankan otomatis. Jika Shinobi tidak selesai saat kedua modul dipilih, Tailscale ditunda tanpa pilihan untuk melewati pengaman. Ringkasan memuat hasil per modul, alasan, RAM, ruang bebas root/eMMC, IP LAN, UUID dan filesystem.

**Media.** Daftar lima UUID dan nilai tambahan pengguna disimpan di `/etc/all-ai/drives.conf`. Unit systemd sekali jalan menangani pemasangan, boot dan event udev dengan satu kunci. Mount aktif dipertahankan. Urutan prioritas berlaku di antara disk yang telah terdeteksi. Sistem tidak menunggu disk yang belum muncul. Identitas, duplikasi, sumber USB, konflik fstab dan mount diperiksa. Direktori baru dibuat menggunakan deskriptor terbuka pada HDD. Pengaman CCTV lama yang dikenal diganti melalui transaksi agar memeriksa UUID tepercaya saat ini. EXT2, EXT3 dan FAT32 ditambahkan. Pada FAT32, CCTV ditunda dan ukuran tiap file unduhan dibatasi di bawah 4 GiB.

### Hasil regresi revisi ini

| Pemeriksaan | Hasil dan batas bukti |
|---|---|
| Python host dan Jammy ARM64 | **174 tes lulus di tiap lingkungan**. Debian x86_64 serta Python 3.10 ARM64 melalui QEMU user. Jumlah per suite `test`, `test_credentials`, `test_refresh`, `test_deploy`, `test_adaptive`, `test_hg680p`, `test_dns`, `test_apt`, `test_resume` masing-masing 15, 9, 13, 38, 25, 19, 17, 16 dan 22. |
| Delta | 22 tes baru di `test_resume.py`, satu tes APT dan satu tes aktivasi timer. Skenario lama downloader diperluas dan dua ekspektasi bypass Tailscale diubah. Termasuk profil rusak, penggunaan ulang rahasia, pembuatan akun, LAN, dry-run, admin AdGuard, hak printer, konflik modul, UUID ganda, dua disk, penggantian media, fstab kustom, migrasi CCTV, pemasangan ulang, kegagalan aktivasi dan penolakan membuat direktori tanpa mount. Perangkat, layanan dan pembuatan akun disimulasikan. |
| Sintaks dan konfigurasi | `bash -n`, ShellCheck ALL-AI, audit, wizard pseudo-terminal, `nginx -t`, `unbound-checkconf`, audio virtual, logrotate dan simulasi autoclean terisolasi lulus. `udevadm verify` versi 257 menerima aturan. `systemd-analyze --user verify` menerima template Drive, unit CCTV dinamis, unit aksi dan timer. Tidak ada boot systemd sistem nyata. |
| AdGuard Home ARM64 | Binary v1.0.2 melalui QEMU menerima YAML yang dihasilkan wizard dengan `--check-config`. Pengaturan log eksplisit menghilangkan diagnostik konfigurasi log kosong. Belum menguji login dan permintaan DNS dari klien fisik. |
| Simulasi APT | Indeks Jammy ARM64 dan tiga vendor dengan 68 paket lama. APT ARM64 melalui QEMU menghasilkan 520 paket baru, 17 pembaruan, 0 penghapusan. Jalur installer di host dengan tambahan fallback exfat-fuse menghasilkan 522 paket baru, 17 pembaruan, 0 penghapusan dan anggaran root 2402 MiB dari 4263 MiB. Simulasi terpisah dari status kosong menghasilkan 588 paket di Jammy dan 597 di Bookworm. Tidak ada eksekusi pemasangan paket pada STB. |

**Berkas delta di AI.d.** `deploy.py`, `credentials.py`, `installer.py`, `schedules.py`, `drives.py`, `ai-drives@.service`, `90-all-ai-drives.rules`, `cctv.py`, `download`, `telemetry.py`, `test.py`, `test_adaptive.py`, `test_apt.py`, `test_deploy.py`, `test_resume.py`, `README.md`, `REPORT.md`.

### Pengujian fisik yang belum dilakukan

1. Di salinan HG680P 1 GB dan 2 GB, ulangi instalasi sebagian dua kali, periksa kredensial, akun, paket, konfigurasi dan rollback. Uji LAN kabel dan Wi-Fi, DHCP, DNS, izin Samba, sesi Tailscale dan dialog resmi Shinobi. Pastikan Tailscale tetap ditunda ketika RAM bebas di bawah batas Shinobi.
2. Uji boot tanpa USB dan dengan beberapa USB, hotplug, urutan kedatangan terbalik, UUID tak dikenal atau ganda, mount lama, fstab kustom, driver NTFS/exFAT serta EXT2/3 dan vfat pada kernel 5.15.141-ophub. Periksa waktu boot, jurnal, kepemilikan dan akses ROM.
3. Hentikan penulis sebelum mengganti HDD. Verifikasi kembali volume rekaman dan tujuan IDM, termasuk ketika HDD absen, media hanya-baca atau penuh. Uji batas FAT32 dengan berkas uji. Pastikan tidak ada media atau berkas sementara unduhan yang jatuh ke root. Jangan memulai kamera sebelum memeriksa bind. UUID bisa dikloning dan tidak membuktikan identitas fisik.
4. Ukur beban 24/7, suhu, RAM puncak, ZRAM, ruang root dan I/O nyata. Rollback transaksi file tidak memulihkan akun, status semua layanan, data aplikasi atau paket. Siapkan image dan cadangan DB.

## FiberHome HG680P

Profil perangkat dari revisi 3816321 dengan koreksi urutan pemasangan. Profil yang diberikan adalah Amlogic S905X, empat Cortex-A53 1,512 GHz, ARM64, DT Meson GXL P212, Armbian-unofficial 24.2.0-trunk, Ubuntu 22.04.3 Jammy, kernel 5.15.141-ophub. RAM usable 1,8 GiB, ZRAM swap 904,9 MiB, /var/log ZRAM 50 MiB, eMMC 7,3 GiB, root ext4 6,8 GiB dengan sisa 2,7 GiB, HDD NTFS 931,5 GiB. Spesifikasi berasal dari pemilik. Perangkat tidak terhubung ke lingkungan uji.

**Keputusan pemasangan.** Paket profil lengkap hasil simulasi muat dalam anggaran awal, dengan margin sekitar 333 MiB di luar cadangan dan ruang kerja. Instalasi vendor Shinobi dan puncak RAM saat seluruh aplikasi berjalan bersamaan belum dapat dipastikan. Pada STB ini, tinjau tahap Shinobi secara terpisah sebelum menjalankannya. [Langkah pemasangan dan rollback](README.md#profil-fiberhome-hg680p).

### Regresi APT dan profil RAM

Pemilik mengonfirmasi bahwa uji fisik commit `83c04d0` melewati konflik port DNS sebelumnya. Dry-run berhenti pada pemeriksaan yang menolak setiap baris `Inst nama [versi lama]`. Perubahan berikut diuji di lingkungan terisolasi. [Petunjuk melanjutkan instalasi](README.md#melanjutkan-setelah-penolakan-apt).

**Kebijakan transaksi.** Target eksplisit `apt-get install` tetap dibatasi pada paket modul yang belum ada. Simulasi mengenali versi lama, kandidat dan asal pembaruan. Perbandingan versi memakai `dpkg --compare-versions`, termasuk epoch dan tanda tilde. Pemeriksaan metadata menelusuri Depends, Pre-Depends, Breaks, Conflicts serta ketergantungan balik dengan versi persis, misalnya pustaka GCC. Kandidat pembaruan harus terkait dengan modul yang diminta dan berasal dari Ubuntu Jammy Updates/Security. Relasi yang tidak terurai dapat mengakibatkan penolakan konservatif. Penghapusan, downgrade, paket boot, kernel, DTB, firmware, keluarga Armbian dan LibreOffice tetap diblokir.

Versi lama dan baru ditampilkan per tahap. `--install` menerapkan dependensi yang lulus pemeriksaan otomatis. `--prepare` tetap meminta persetujuan. Sebelum eksekusi, simulasi diulang dan dibandingkan, kemudian kapasitas diperiksa lagi. Hook sementara `DPkg::Pre-Install-Pkgs` protokol 2 memeriksa transaksi final. Tidak ada upgrade sistem menyeluruh atau downgrade untuk rollback. Installer resmi Shinobi tetap utuh dan menggunakan mekanisme vendor sendiri.

**Simulasi tambahan Jammy.** Database dpkg tiruan berisi 68 paket dari rilis awal Jammy ARM64, termasuk Python 3.10.4, libexpat1, GCC 12, libstdc++6, libx11-6 dan libcairo2. Indeks Jammy, Updates dan Security menggunakan main dan universe. Profil lengkap juga memakai indeks Cloudflare, Ookla dan Tailscale. Daftar awal ini merupakan rekonstruksi untuk pengujian, sehingga jumlah aktual di STB dapat berbeda.

| Pemeriksaan | Hasil |
|---|---|
| APT host dengan indeks ARM64, tanpa vendor | 21 pembaruan pada simulasi pembanding. Dengan pembaruan otomatis paket satu sumber dibatasi, 17 pembaruan dan 512 paket baru. Simulasi terpisah 14 modul nonvendor terhadap basis yang sama diterima. |
| APT 2.4.15 ARM64 melalui QEMU dengan tiga vendor | 520 paket baru, 17 pembaruan, 0 penghapusan, 24 paket tidak diperbarui. Contoh python3.10 `3.10.4-3` → `3.10.12-1~22.04.19` dan libcairo2 `1.16.0-5ubuntu2` → `1.16.0-5ubuntu2.1`. |
| Anggaran kedua profil pada rencana lengkap tersebut | Arsip 288,4 MiB dan ukuran terpasang 976,8 MiB. Termasuk tambahan 112 MiB, ruang kerja 256 MiB dan cadangan 768 MiB, total 2402 MiB. Sisa di luar anggaran 1861 MiB dari 4263 MiB atau 362 MiB dari 2764 MiB. Di luar kebutuhan tambahan installer vendor Shinobi. |
| Pengaman sebelum dpkg | APT host terisolasi dengan tiga paket baru dan satu pembaruan libssl3. Rencana cocok mencapai pengganti dpkg `/bin/false` yang sengaja menghentikan eksekusi. Versi yang diubah ditolak hook sebelum langkah itu. Tidak ada instalasi sistem. |

**Profil perangkat.** MemTotal 803 MiB memilih profil 1 GB. MemTotal 1843 MiB memilih profil 2 GB. [Tabel konfigurasi](README.md#profil-ram-otomatis) mencakup Unbound, AdGuard, Nginx, Samba, Aria2 dan jumlah paket per pembacaan metadata. Cache AdGuard yang sudah ditentukan dipertahankan. Ambang RAM, eMMC dan Shinobi tetap berlaku. Pada 576 MiB tersedia, syarat awal APT terpenuhi tetapi Shinobi baru masih di bawah ambang 640 MiB. Uji konfigurasi Unbound profil 1 GB melalui QEMU ARM64 menerima kueri UDP dan TCP lokal pada 5335 dengan record statis. Skrip downloader hasil profil 1 GB lulus bash -n dan ShellCheck.

**Batas verifikasi.** Belum ada pemasangan dpkg nyata, pengujian beban 24/7 atau pengukuran puncak RAM kedua profil pada perangkat. Uji kembali dry-run dan satu tahap terpilih, penolakan izin, pemeriksaan hook di /run, perilaku layanan setelah pembaruan, DNS eksternal, reboot dan kondisi RAM rendah pada salinan sistem yang dapat dipulihkan. Simpan image sebelumnya. Pemulihan file tidak membatalkan perubahan paket.

### Regresi DNS pada HG680P 1 GB

Pemilik melaporkan instalasi berhenti setelah penambahan sumber vendor. Pada unit ini RAM total 803 MiB, tersedia 576 MiB dan root tersisa 4263 MiB. NetworkManager mengelola file biasa `/etc/resolv.conf` dengan `nameserver 8.8.8.8`. `systemd-resolved` memakai TCP dan UDP `127.0.0.53:53`. Profil ini terpisah dari unit 1,8 GiB di atas.

Pemeriksaan lama menolak semua pemakai port 53. Pemeriksaan baru membaca alamat termasuk scope, protokol dan nama proses dari `ss -Hlnutp`. Unbound memerlukan TCP dan UDP `127.0.0.1:5335`. AdGuard memeriksa TCP 3000 untuk wizard dan bind DNS sesuai YAML. Jika wildcard berpotensi menimpa stub, penggantian dengan IP LAN memerlukan persetujuan. Pemilik tak terbaca pada socket yang bertumpang tindih tidak dianggap aman. [Panduan mengulang instalasi](README.md#melanjutkan-instalasi-hg680p-1-gb).

* Paket Jammy ARM64 `unbound 1.13.1-1ubuntu5` diperiksa dari arsip Ubuntu. `postinst` bisa me-restart unit. Konfigurasi induk memuat `unbound.conf.d/*.conf`, helper dapat mendaftarkan loopback tanpa nomor port, dan kunci DNSSEC disiapkan saat layanan dimulai. ALL-AI menyiapkan pengaman systemd, `RESOLVCONF=false` dan fragmen 5335 sebelum APT. Pengaman tetap ada selama pemulihan konfigurasi instalasi baru. Tidak ada perubahan pada resolver host.
* 17 tes di `test_dns.py` mencakup kondisi RAM, root, stub, resolver biasa, vendor yang sudah tersedia, dry-run, konflik TCP/UDP termasuk wildcard dan pemilik tidak diketahui, izin penggantian bind, konfigurasi kustom, kegagalan APT, kegagalan validasi, rollback dan pengulangan. Pengujian menggunakan file sementara serta tiruan APT, systemd, socket dan hasil kueri.
* Simulasi APT khusus paket Unbound dan dependensi AdGuard pada indeks Jammy ARM64 dengan status dpkg kosong menghasilkan 94 paket, 0 upgrade dan 0 penghapusan. Rangkaian penuh tetap 588 paket. Pengujian tidak memasang paket ke STB.
* Di QEMU, binary Jammy ARM64 `unbound-checkconf` menerima konfigurasi uji. Ekspresi pengaman menolak port default dan menerima 5335. Unbound 1.13.1 merespons dua kueri lokal ke `127.0.0.1:5335` lewat UDP dan TCP menggunakan record statis `192.0.2.1`. Uji memakai direktori sementara, kunci root uji dari paket dns-root-data, kontrol jarak jauh nonaktif dan identitas pengguna uji. Koneksi TLS keluar ditolak di lingkungan ini. Validasi Quad9 dan DNSSEC eksternal masih terbuka. Binary resmi AdGuard Home v1.0.2 ARM64 menerima contoh YAML hasil migrasi melalui `--check-config`. Contoh tanpa akun hanya dipakai untuk validasi dan tidak dijalankan sebagai layanan.
* `systemd-analyze --user verify` menerima drop-in pada salinan unit Jammy dengan executable paket diganti untuk verifikasi sintaks di host. Belum ada boot atau transaksi dpkg nyata di Armbian. Pada perangkat, periksa stub dan DNS sistem selama pemasangan, kueri LAN, wizard, akses TCP 853, restart sesudah reboot, kegagalan terkontrol dan pengulangan. Jangan menyimpulkan stabilitas fisik dari simulasi.

### Regresi urutan Shinobi dan Tailscale

Pemilik melaporkan installer resmi Shinobi pernah gagal pada HG680P yang sudah dipasangi Tailscale. Skrip ALL asli juga menempatkan Shinobi lebih dahulu. Penyebab kegagalan belum dikonfirmasi di perangkat. Enam tahap terakhir ALL-AI kini **Speedtest → Cloudflared → Shinobi → Tailscale → REFRESH → Telegram**. Installer resmi Shinobi tetap utuh.

* Persiapan sumber APT dan simulasi kebutuhan ruang gabungan tetap tersedia. Pemasangan gabungan lewat `--prepare shinobi tailscale` ditolak. Instalasi modul lain dibatalkan sebelum APT menulis bila simulasi merencanakan pemasangan atau konfigurasi Tailscale.
* Tes `test_deploy.py` mencakup urutan paket dan tahap, kegagalan APT atau installer, penundaan Shinobi, Tailscale mandiri, pemisahan simulasi dan pemasangan gabungan, serta dependensi tak langsung. Persetujuan awal maupun input tambahan tidak dapat meloloskan Tailscale setelah kegagalan atau penundaan Shinobi. REFRESH dan Telegram tetap diproses.
* Simulasi APT terisolasi Jammy ARM64 dari daftar modul awal hingga dan termasuk prasyarat Shinobi menghasilkan 580 paket tanpa tindakan Inst atau Conf untuk Tailscale, 0 upgrade dan 0 penghapusan. Simulasi ini memakai status dpkg kosong dan profil PipeWire. Uji urutan memakai layanan dan installer tiruan. Jalankan uji fisik dari image bersih sebelum merge, termasuk skenario menolak Tailscale lalu mencoba Shinobi kembali. Tailscale yang sudah ada tidak dicopot atau dihentikan.

### Ruang dan sumber beban RAM pada profil 2 GB

Simulasi APT Jammy ARM64 tanpa rekomendasi, metadata rilis dasar dan tiga vendor, database dpkg kosong. Setiap baris dihitung sendiri dari Size dan Installed-Size untuk versi persis yang dipilih. Jangan menjumlahkan baris karena banyak dependensi dipakai bersama. Nilai dalam MiB. Kolom terakhir menunjukkan beban yang harus diukur untuk mendapatkan puncak RAM pada perangkat.

| Modul | Arsip | Terpasang | Beban saat pengukuran |
|---|---:|---:|---|
| Base | 127,45 | 402,55 | APT, unpack, Python, FFmpeg dan sesi audio |
| Drive | 16,99 | 58,79 | ntfs-3g bila FUSE, salin file besar dan banyak file kecil |
| Unbound | 34,68 | 124,37 | Cache hangat dan kueri bersamaan. Cache pesan 2 MiB dan RRset 4 MiB, 128 kueri per thread. |
| AdGuard | 31,37 | 113,07 | Dependensi saja. Ukur saat memuat ulang filter, kueri dan DHCP. Cache bawaan ALL-AI 2 MiB bila belum disetel. |
| Samba | 49,43 | 199,26 | Hingga empat koneksi External-AI, transfer bersamaan dengan CCTV. Flush sinkron tetap dihormati. |
| MOCP dan PipeWire | 126,20 | 413,91 | Decode, DSP stereo 48 kHz, audio Bluetooth jika digunakan |
| Printer dan scanner | 148,12 | 538,82 | Rasterisasi PDF, spool CUPS dan scan resolusi tinggi. Awasi ruang /var/spool. |
| Nginx | 28,59 | 98,57 | Dua worker untuk auto pada RAM paling banyak 2 GiB, beberapa klien dan aset besar |
| NES | 28,59 | 98,57 | Nginx bersama, emulator berjalan di browser klien. ROM dan BIOS di luar paket. |
| Downloader | 124,08 | 395,33 | Satu RPC dan satu tugas manual bersamaan, FFmpeg terpisah, cache Aria2 4 MiB |
| AriaNg | 28,59 | 98,57 | Nginx bersama, UI di browser, HTML rilis terpisah |
| Speedtest | 10,57 | 37,63 | Lonjakan CPU dan bandwidth selama uji manual |
| Cloudflared | 17,51 | 36,09 | Tunnel aktif dan rekoneksi |
| Tailscale | 39,48 | 83,86 | Transfer melalui subnet dan koneksi relay |
| REFRESH | 13,12 | 47,36 | Pemeriksaan ringan, pemeliharaan dan simulasi APT secara terpisah |
| Telegram | 18,08 | 64,91 | Long polling, aksi sementara dan respons daftar perangkat |
| Shinobi | 26,43 | 117,08 | Hanya paket awal. Ukur Node, PM2, MariaDB, FFmpeg per kamera dan pemasangan npm. |
| **Profil gabungan, 588 paket** | **295,09** | **1.000,20** | Tidak termasuk tahap dinamis vendor, basis data, rekaman, backup dan unduhan pengguna |

Perhitungan installer memakai kandidat APT pada perangkat. Pada simulasi gabungan, arsip dan paket sekitar 1.296 MiB dibulatkan ke atas, ditambah 112 MiB anggaran AdGuard dan AriaNg, 256 MiB ruang kerja dan 768 MiB cadangan. Total 2.432 MiB dari sekitar 2.765 MiB tersedia. Indeks APT, perbedaan versi, filesystem, skrip pascapemasangan dan backup dapat mengubah hasil. APT tanpa paket baru tidak mengukur kebutuhan installer pihak ketiga. Guard tambahan sebelum installer Shinobi baru memerlukan sedikitnya 2 GiB bebas dan 640 MiB MemAvailable. Jika tidak terpenuhi, tahap itu ditunda. Tidak ada upgrade atau penghapusan paket dalam simulasi.

**Peak RAM.** Tidak ada pembacaan RAM fisik STB. Nilai cache hanya sebagian memori aplikasi. Ambang 15% menyisakan sekitar 276 MiB MemAvailable dari 1,8 GiB. Jangan menghitung swap ZRAM sebagai tambahan RAM fisik. Jalankan `sudo bash ALL-AI --audit` pada idle, lalu saat beban pada tabel aktif dan kondisi gabungan. Audit membaca cgroup v2 memory.current dan memory.peak, atau v1 usage dan max_usage bila tersedia, serta VmHWM proses yang masih hidup. Kernel 5.15 dapat tidak menyediakan memory.peak. Puncak per proses bukan total serentak. Proses yang sudah keluar dapat terlewat. Catat MemAvailable minimum, swap, OOM, suhu dan throttling selama uji beban. Jika puncak belum dapat dibaca, tandai belum terukur.

### Audio dan CCTV

Uji tambahan memakai QEMU user dengan model cortex-a53, aplay Jammy ARM64 1.2.6 dan Rubber Band LADSPA 2.0.0 ARM64. Sinyal sintetis stereo 48 kHz delapan detik, A440 dimodulasi 120 BPM, terukur 432 Hz dan 120 BPM di kedua kanal. Keluaran memakai file virtual. Pengukuran proses anak termasuk emulator sekitar 10,75 detik CPU dan 32,8 MiB puncak RSS. Angka ini tidak mewakili performa native, latensi, beban decoder MOCP atau kemampuan real-time S905X. Uji playback nyata dengan dan tanpa efek, pantau underrun dan suhu saat transfer Samba serta rekaman berjalan.

Untuk Shinobi, mulai pengujian dengan satu kamera dan stream yang dapat direkam tanpa transcode. Contoh 2 Mbit/detik kontinu memakai sekitar 21,6 GB per hari sebelum overhead. Ukur bitrate nyata dan pertumbuhan DB. Tambahkan kamera satu per satu. Uji deteksi gerak dan transcode secara terpisah karena menambah beban. Jangan mengasumsikan akselerasi perangkat keras tersedia. Jangan menjalankan konversi audio, Speedtest dan pengujian kamera pertama sekaligus.

### Hasil revisi HG680P sebelumnya

* Delapan rangkaian berjumlah **150 tes** (15 + 9 + 13 + 38 + 24 + 19 + 17 + 15) lulus di Debian x86_64 dan lulus ulang pada Python 3.10 ARM64 Jammy melalui QEMU. Termasuk skenario NTFS, ntfs3, fuseblk, HDD idle, ZRAM, suhu, RAM, kapasitas APT, sumber media salah, penolakan dan pemulihan pengaman CCTV. Pengujian mount, atribut dan data perangkat menggunakan tiruan.
* bash -n, ShellCheck untuk skrip ALL-AI, audit, wizard pseudo-terminal, nginx -t, unbound-checkconf, testparm Samba 4.17.12 dengan direktori uji, audio virtual, rotasi dan autoclean terisolasi lulus. Verifikasi systemd mode user mencakup enam unit sebelumnya dan ai-cctv.service dengan UUID uji. Opsi findmnt dan mount dikonfirmasi tersedia pada util-linux Jammy ARM64. Tidak ada aktivasi kamera atau bind mount sungguhan.
* REFRESH memeriksa kapasitas dan suhu HDD hanya pada I/O aktif yang terdeteksi dan status daya aktif. Pembacaan dapat dilewati pada USB bridge yang tidak mengekspos indikator ini. Pastikan perilaku sleep melalui pengamatan fisik. Log pada ZRAM terverifikasi mendapat ambang rendah 20% dan jeda tulis privat di bawah 5 MiB. Tidak ada perubahan ZRAM, hardware, kernel, DTB, bootloader, governor, installer Shinobi atau menu Telegram.
* Sebelum menerima untuk produksi, uji reboot dengan HDD terpasang dan tanpa HDD pada sistem uji. Konfirmasi folder rekaman dasar kosong dan terkunci ketika bind tidak tersedia. Uji izin NTFS, UUID salah, ruang menipis, pemulihan mount, tujuan kamera kustom dan penyimpanan tambahan. Hanya jalur standar yang ditangani guard. Pastikan unduhan tidak jatuh ke root. Periksa I/O eMMC, antrean cetak, log, data dan stabilitas selama minimal 24 jam. Hasil ini belum memvalidasi operasi 24/7.

## Temuan dan perubahan

| Area | Temuan pada jalur lama | Implementasi dan batas |
|---|---|---|
| ALL, Drive, Samba2 | Skrip main dieksekusi langsung. Drive memakai sda1 dan UUID tetap, Samba2 memilih USB pertama dan menerapkan 777 rekursif. | Daftar UUID tepercaya, alias perangkat dan konflik target diperiksa. Share tambahan memerlukan mount dan akun valid. Tidak memperbaiki permission lama secara otomatis. |
| Unbound, Adguard | Penghapusan fragmen, bind luas, perubahan resolved dan upstream yang melewati Unbound. | Fragmen loopback 5335 DoT Quad9, cache terbatas, tes DNS sebelum integrasi, sumber filter native opsional. DHCP, aturan pengguna dan filter lama dipertahankan. Layanan lama pada 8181 dan cron lama tidak dimatikan. |
| MOCP Original, MOCP, 432 Hz dan 432 Hz - 1 | Paket server audio tumpang tindih. MPD dan konversi file terpisah tidak menerapkan filter ke keluaran MOCP. | moc432 memakai ALSA LADSPA stereo Rubber Band, sekitar −31,77 cent, tanpa konversi file. Diasumsikan sumber A440. DSP punya latensi dan biaya CPU. |
| Printer | Dua listener 9100, beberapa restart dan killall, paket lintas distro. | CUPS/SANE dan driver distro, p910nd opsional terikat satu IP. Tidak mengubah akun, kebijakan CUPS remote atau driver OEM. |
| Nginx-Lite, NES | Perubahan mode home dan rekursif, penggantian default dan penghapusan direktori roms. | Virtual host terpisah, cache aset satu hari, akses log lokal dimatikan, alias ROM tanpa modifikasi. Seluruh 58 opsi dan logika pemilihan core/BIOS diambil dari HTML asli. |
| Telegram | Token di kode, bot lama menjalankan shell sebagai root. | Satu polling milik ai-monitor, lima menu khusus pemilik, IP, status, catatan DHCP/ARP, REFRESH dan restart smbd serta cups dengan konfirmasi. Migrasi opsional. Tidak ada shell root bebas, pemindaian LAN atau penghapusan unduhan. |
| Cloudflared, Speedtest, TailScale | Binary latest, skrip jaringan dan rute tetap. | Sumber APT signed-by per vendor dan pin hash kunci, paket ARM64, validasi versi, drop-in cloudflared. Tidak melakukan login atau mengubah forwarding dan rute yang sedang aktif. |
| Downloader | Aria2 RPC semua interface, SSHFS dan alamat remote spesifik, unduhan latest. | RPC loopback dengan rahasia lokal, unit non-root, AriaNg AllInOne dengan hash. CLI memeriksa device, transport dan ruang sebelum Aria2 atau yt-dlp. Mount jaringan yang sudah tersedia didukung. SSHFS disediakan melalui opsi eksplisit dengan autentikasi yang sudah disiapkan. Guard hanya berlaku di jalur baru. Folder tujuan harus tepercaya, tanpa symlink yang mengarah ke eMMC. |
| Shinobi, REFRESH | Installer bertahap, cleanup luas termasuk cache pengguna, cron dan restart DNS. | Installer resmi ALL saja dengan hash tahap pertama, pemeriksaan DB dan penanda instalasi. REFRESH memantau unit yang terdeteksi dan membatasi pembersihan pada autoclean bersyarat. Jadwal lama tetap harus ditinjau terpisah. |

### Pemeriksaan eksternal

Sampel diambil dari URL installer saat peninjauan. Tidak menyertakan isi skrip atau rahasia. Hash kunci vendor dan launcher Shinobi disimpan di installer. Hash hasil pengambilan awal tetap perlu dibandingkan dengan penerbit secara independen.

* hdadis/Script main, file Telegram, Saned, Jetdirect, Jetdirect_Service dan p910nd. Saned mengaktifkan daemon, netcat meneruskan port 9100 ke lp0, p910nd juga aktif untuk perangkat itu. Hindari menjalankan keduanya bersamaan.
* AdguardTeam/AdGuardHome master scripts/install.sh mengambil arsip. Jalur baru hanya membaca binary bernama tepat dari arsip terverifikasi. Daftar gabungan lama memakai 18 filter registry dan satu ABP tambahan. Konten setiap filter dapat berubah.
* tailscale.com/install.sh dan packagecloud.io/install/repositories/ookla/speedtest-cli/script.deb.sh mengatur repo dan kunci berdasarkan distro. Jalur baru memakai metadata APT bertanda tangan. Tidak ada eksekusi shell dari kedua sumber tersebut.
* cdn.shinobi.video/installers/shinobi-install.sh melakukan clone GitLab dan memanggil INSTALL/start.sh, kemudian now.sh. Jalur ubuntu.sh dan ubuntu-touchless.sh melibatkan MariaDB, SQL, npm, PM2 dan permission. Jalur otomatis menetapkan sandi DB kosong dalam skrip. Hindari pada mesin produksi. Hash bootstrap tidak mengunci cabang GitLab atau paket transitif.
* Loader stable EmulatorJS diperiksa sintaksnya. Core dinamis, binary BIOS, isi seluruh daftar, dependensi npm, layanan cloud, binary rilis dan seluruh versi masa depan tidak diaudit menyeluruh.

## Bukti uji di Debian 13 x86_64

| Uji | Hasil |
|---|---|
| bash -n untuk 48 file basis, ShellCheck 0.10.0 -s bash | Tidak ada kegagalan parsing. 38 diagnostik ShellCheck, termasuk 14 warning. File pemilik tidak diperbaiki. Ini tidak menguji bahasa lain di dalam heredoc. |
| Sembilan skrip eksternal (Jetdirect, AdGuard, Tailscale, Ookla, bootstrap Shinobi, start, now dan dua jalur Ubuntu) | bash -n lulus, ShellCheck mode Bash 44 diagnostik. AST Python Telegram dan node --check untuk loader lulus. |
| ALL-AI, moc432, download, refresh | bash -n dan ShellCheck lulus tanpa diagnostik. Audit CLI berjalan dan mendeteksi 8085 terpakai. Dry-run native ditolak sesuai penjagaan OS. |
| AI.d/test.py | 15 tes lulus. Termasuk mock dry-run ARM64, konflik port, UUID, fallback dan split DNS, hak akses, daftar game, simulasi downloader, penolakan mutasi paket dan rollback dengan kegagalan yang disengaja. |
| APT -s terisolasi, status dpkg kosong, metadata Debian Bookworm arm64 dan tiga vendor | 597 paket baru pada profil PipeWire terbaru termasuk dependensi, 0 upgrade, 0 penghapusan. Tidak memasang paket ke host. Hasil Armbian dengan paket yang sudah ada dapat berbeda. Lihat hasil Jammy di bawah. |
| AI.d/test_audio.py | aplay virtual 48 kHz, Rubber Band 3.1.2 stereo, keluaran file menggantikan Pulse. Nada 440 Hz dengan modulasi 120 BPM terukur 432 Hz dan 120 BPM kedua kanal. Uji bagian tengah enam detik, bukan latensi akhir. |
| nginx -t dan unbound-checkconf | Lulus untuk vhost web dan NES dalam konfigurasi minimal dengan lokasi sementara serta fragmen resolver dengan direktori dan user uji. |
| systemd, MOCP | Verifikasi systemd sistem terblokir /run/systemd read-only. Mode user tidak mendukung DynamicUser. Binary mocp menampilkan versi, sesi pemutaran belum berhasil karena plugin decoder tidak ditemukan pada lokasi ekstraksi lokal. |

Ulangi dari checkout dengan ShellCheck, python3-bcrypt, python3-yaml, NumPy, alsa-utils, libasound2-plugins dan rubberband-ladspa.

```bash
for f in ALL-AI AI.d/moc432 AI.d/download AI.d/refresh; do bash -n "$f" || exit 1; done
shellcheck ALL-AI AI.d/moc432 AI.d/download AI.d/refresh
/usr/bin/python3 -B AI.d/test.py
/usr/bin/python3 -B AI.d/test_credentials.py
/usr/bin/python3 -B AI.d/test_refresh.py
/usr/bin/python3 -B AI.d/test_deploy.py
/usr/bin/python3 -B AI.d/test_adaptive.py
/usr/bin/python3 -B AI.d/test_hg680p.py
/usr/bin/python3 -B AI.d/test_dns.py
/usr/bin/python3 -B AI.d/test_apt.py
/usr/bin/python3 -B AI.d/test_audio.py
bash ALL-AI --audit
```

## Syarat sebelum penggunaan 24/7

1. Pada salinan Armbian 24 ARM64, jalankan setiap tahap dua kali. Bandingkan paket, fstab, DHCP, akun, izin, rute, SSH, crontab, data dan hash konfigurasi. Uji rollback, reboot tanpa USB, disk ganda, kegagalan DNS dan jaringan putus. Pastikan tidak ada file unduhan di root.
2. Jalankan verifikasi unit sebagai root. Uji pemulihan bot, tunnel dan Aria2, otorisasi, reload Nginx, Samba, filter AdGuard, DHCP dari klien, DNSSEC dan DoT. Periksa akses dari LAN dan Tailscale secara terpisah.
3. Uji printer dan scanner fisik, USB dan Bluetooth, kedua jenis server audio secara terpisah, playlist, game per core, AriaNg, MP3/M4A dan installer resmi Shinobi pada mesin uji terisolasi. Cek rekaman setelah reboot.
4. Ukur CPU, RAM, suhu, jaringan, I/O eMMC, underrun audio, throughput SMB dan pertumbuhan log selama sekurangnya 24 jam dengan beban representatif. Belum ada bukti penghematan atau stabilitas produksi.

Lihat [petunjuk instalasi dan rollback](README.md). Jangan mengandalkan rollback file sebagai pengganti image dan backup aplikasi.

## Pembaruan pusat kredensial

Menu `--credentials` dan `--credentials --dry-run` menggunakan transaksi file yang sama dengan installer. Integrasi AdGuard menambahkan python3-bcrypt pada simulasi APT terbaru. Unit opsional ai-cloudflared memerlukan dukungan --token-file. Layanan lama dipertahankan.

Sembilan tes di test_credentials.py lulus di direktori sementara. Cakupan meliputi rotasi Telegram, rollback, pembatalan, simulasi, format input, izin, symlink, rahasia Aria2, profil, pemanggilan alat resmi, penolakan tunnel ganda dan penggantian hash bcrypt AdGuard. Uji pseudo-terminal terpisah dengan data sementara memeriksa input tersembunyi dan penyimpanan dua file Telegram tanpa kebocoran nilai ke keluaran terminal. Pemeriksaan systemd, hak root, proses vendor dan validasi binary AdGuard pada tes ini disimulasikan.

Belum ada autentikasi sungguhan, pemakaian token produksi atau pengujian pada perangkat. Uji manual masih diperlukan untuk restart dan rollback unit, koneksi tunnel, RPC, login dari klien, izin pada filesystem target dan pemulihan DNS.

## Hasil sebelumnya untuk REFRESH adaptif dan Jammy ARM64

Revisi berdasarkan eeeb368. Perubahan terbatas pada AI.d. Lima menu Telegram, launcher terminal, skrip pemilik dan installer Shinobi tidak diubah. [Panduan aktivasi, ambang dan rollback](README.md#refresh-adaptif).

| Uji ulang | Hasil |
|---|---|
| Lima rangkaian Python | 93 tes lulus di host Debian x86_64 dan 93 tes yang sama lulus dengan Python 3.10.4 ARM64 dari Ubuntu Jammy melalui QEMU user 7.2.22. Jumlah per file adalah 15, 9, 13, 32 dan 24. |
| Jammy | Indeks jammy ARM64 bertanda tangan dari ports.ubuntu.com dengan main, universe, restricted, multiverse dan tiga sumber vendor. Simulasi APT profil PipeWire lengkap 588 paket, Telegram dan REFRESH 75, tanpa upgrade atau penghapusan. Kandidat systemd 249.11 dan logrotate 3.19.0. Tidak mencakup seluruh pembaruan distro, kernel atau overlay Armbian. |
| Debian Bookworm ARM64 | Simulasi dengan indeks terisolasi dan status dpkg kosong, 597 paket lengkap, 81 untuk Telegram dan REFRESH. Tidak ada upgrade, penghapusan atau penambahan LibreOffice. Jumlah paket pada perangkat akan berbeda. |
| Pemeriksaan jadwal | Unit ai-health, ai-refresh beserta timer dan ai-actions.service/path lolos systemd-analyze verify mode user pada host. Uji integrasi dengan systemctl dan crontab tiruan mencakup persetujuan, penolakan, edit bersamaan, pemulihan sesudah kegagalan, pemicu ganda dan instalasi berulang. |
| Kesehatan dan pemulihan | Data kernel sintetis memeriksa CPU, RAM, swap, suhu, throttling, umur eMMC dan statistik HDD. Respons Nginx, CUPS, Samba, DNS dan kegagalan layanan diuji dengan tiruan. Termasuk batas cooldown, batas per siklus, kegagalan start, status 78 dan start-limit-hit. |
| Logrotate | Aturan lolos mode debug pada binary Jammy ARM64. Enam rotasi log 280000 byte dilakukan di direktori sementara dengan target jalur uji. Empat arsip tersisa dan berkas kontrol tetap utuh. Tidak ada log produksi disentuh. |
| Penyimpanan | Uji APT autoclean terisolasi mempertahankan paket uji 2 MiB pada dry-run, membersihkan paket usang saat eksekusi dan melewati eksekusi berikutnya. File kontrol utuh. Kondisi mount dan ruang disimulasikan. |
| Regresi | bash -n, ShellCheck pada skrip ALL-AI, audit, uji pseudo-terminal wizard, nginx -t, unbound-checkconf dan audio ALSA virtual 432 Hz 120 BPM lulus di host. Pemutaran fisik dan MOCP penuh belum diuji. |

QEMU menjalankan binary ARM64 di atas kernel host. Uji ini belum membuktikan fungsi systemd sebagai PID 1, hak akses di perangkat, aktivasi cron nyata atau stabilitas 24/7. Tidak ada timer atau bot yang diaktifkan di mesin pengguna.

### Uji perangkat sebelum merge

1. Pada salinan Armbian 24 Jammy ARM64, periksa sumber APT dan cadangan. Uji migrasi jadwal, penolakan, rollback dan reboot. Catat waktu dua siklus pemeliharaan serta interval 15 menit. Pastikan tidak ada pembersihan ganda.
2. Bandingkan nilai sensor dan ruang dengan kernel perangkat. Periksa eMMC dan HDD saat idle, sleep dan dilepas. Penghitung tulis sejak boot bukan estimasi umur absolut. Dukungan kesehatan media berbeda menurut driver. Tidak ada perintah SMART yang membangunkan drive.
3. Uji kegagalan terkontrol pada layanan uji yang dipilih, termasuk saat sistem sedang sibuk. Pastikan layanan nonaktif dan sistem yang mencapai batas start tetap dibiarkan. Cek konektivitas DNS, akses klien, cetak, transfer, tunnel dan rekaman secara terpisah.
4. Uji Telegram dengan akun pemilik dan akun kedua, terminal tanpa dan dengan sudo, serta kondisi jaringan terputus. Bandingkan konsumsi CPU, RAM dan jumlah tulisan eMMC minimal 24 jam dengan baseline. Belum ada pengukuran hardware.

## Instalasi terpandu dan kesetaraan fungsi

38 tes dalam test_deploy.py lulus. Urutan instalasi diuji dengan modul dan systemd tiruan. Cakupan mencakup migrasi bot, rollback saat gagal, paket audio, rute aktif, SSHFS, lima menu, penolakan perintah lama dan argumen bebas, tombol kedaluwarsa atau dipakai ulang, pembatasan pemilik, konflik polling, komunikasi berkas dengan worker, pemanggilan dua layanan secara terpisah dan kunci bersama REFRESH. Verifikasi ai-actions.path, ai-actions.service, ai-refresh.service dan ai-refresh.timer dengan systemd-analyze mode user berhasil.

### Revisi Telegram

* Bot tidak memakai renderer Denah, OSM, Gemini, shell bebas, thread gambar atau pemantauan perangkat latar belakang. Hanya peringatan REFRESH opsional yang dibaca berkala. Status dan daftar perangkat dihitung saat diminta. Perintah IP publik masih perlu akses jaringan ke ipwho.is.
* Pada revisi Telegram eeeb368 sebelum penambahan logrotate dan iproute2 untuk REFRESH, simulasi paket pada indeks dan kondisi awal yang sama turun dari 683 menjadi 594 paket untuk profil lengkap. Untuk REFRESH dan Telegram saja, APT merencanakan 45 paket termasuk dependensi dan tidak memasukkan Matplotlib, Pillow, font DejaVu, MOCP, FFmpeg maupun LibreOffice. Profil lengkap masih menarik Pillow dan font melalui aplikasi lain. Tidak ada paket yang dihapus. Angka ini tidak mengukur RAM atau CPU.
* Simulasi migrasi terpisah memakai keluaran installer c23b3ea dan berkas tiruan. Dua file Denah yang dikenali masuk rencana pensiun, pengulangan tidak menjadwalkan penulisan ulang. Tes rollback menggunakan direktori sementara. Uji PATH menjalankan bantuan dan penolakan argumen dari direktori / pada salinan sementara. Pemanggilan biasa dan --dry-run juga diperiksa dengan mengganti exec dalam shell uji. Eksekusi REFRESH diuji dengan fungsi pemeriksaan tiruan tanpa pemeliharaan sistem host.
* Uji fisik yang masih diperlukan mencakup izin DynamicUser dan LoadCredential, systemd.path, sudo dari akun biasa, reboot, putus-sambung jaringan, bot Telegram nyata, akun kedua, sumber lease aktual, sensor, hasil restart Samba/CUPS, dry-run dan pembersihan dengan data uji serta pengukuran CPU, RAM dan penulisan eMMC selama operasi 24/7. Tidak ada token produksi, restart layanan host atau pengiriman Telegram nyata dalam pengujian ini.

Arsip resmi AdGuard Home ARM64 v1.0.2 dan AriaNg AllInOne 1.3.15 diunduh dan hash-nya dicocokkan dengan metadata rilis. Jalur penyusunan rencana membaca ELF ARM64 serta index.html dari arsip asli tanpa memasang binary ke host. Simulasi APT terbaru mencakup profil PipeWire non-SSHFS dengan status paket awal kosong. Jumlah tersebut bukan kebutuhan tambahan pada STB yang sudah berisi aplikasi.

Perbedaan yang disengaja dijelaskan di README. Bot tidak mengizinkan perintah shell bebas dan tidak menghapus semua unduhan. Perangkat dilihat dari catatan DHCP lokal yang didukung dan cache ARP. Perubahan DHCP, login vendor, izin cetak, SSHFS, rute, kredensial dan penggunaan installer resmi memerlukan keputusan lokal. Tidak ada jaminan kesetaraan runtime sebelum uji hardware. Tidak ada pengukuran stabilitas 24/7 pada tahap pengembangan ini.
