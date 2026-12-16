# ALL-AI untuk Armbian 24 ARM64

Gunakan checkout lengkap cabang `ai/armbian-optimization`. File asli `AI` tetap file, sehingga modul ditempatkan di `AI.d`. Jangan jalankan lewat pipe dari internet. Tinjau checkout dan gunakan salinan tepercaya yang tidak dapat ditulis pengguna lain sebelum menjalankan sebagai root. Rilis ini untuk uji perangkat, lihat [laporan](REPORT.md).

Untuk mengisi atau mengubah akun, jalankan **`sudo bash ALL-AI --credentials`**. Lihat [Pusat kredensial](#pusat-kredensial).

## Urutan kerja

1. Buat image sistem dan backup database, YAML, kredensial, daftar paket, unit dan status jaringan. Sediakan akses konsol lokal. Hindari memasang semua paket sekaligus di eMMC kecil.
2. Periksa `bash ALL-AI --audit` dan `bash ALL-AI --help`. Audit membaca inventaris lokal, termasuk UUID. Jangan publikasikan output mentah. Butuh Bash, Python sistem 3.10+, util-linux, iproute2, dpkg, apt dan systemd. Untuk membaca YAML AdGuard dibutuhkan python3-yaml. Bila perlu pasang dependensi dasar dengan `sudo apt-get update` lalu `sudo bash ALL-AI --prepare base`.
3. Pilih satu modul. Contoh berikut memakai MOCP. Ulangi tahapan untuk modul berikutnya memakai argumen pada tabel. Beberapa modul boleh digabung bila prasyaratnya sudah siap.

```bash
sudo bash ALL-AI --dry-run moc
sudo bash ALL-AI --prepare moc
sudo bash ALL-AI --dry-run moc
sudo bash ALL-AI --apply moc
moc432
```

`--dry-run` menyimulasikan APT dan menyusun rencana file, tanpa menulis konfigurasi atau mengaktifkan layanan. Beberapa prasyarat baru tersedia setelah prepare. Kecuali untuk modul refresh, `--prepare` hanya memasang paket yang belum ada, tanpa upgrade atau penghapusan yang terdeteksi di simulasi. Skrip pemelihara paket bisa membuat akun layanan, mengaktifkan unit dan membuka listener bawaan. Periksa firewall dan ruang APT sebelum tahap ini. Ambang 2 GiB hanya batas minimum. `--apply` menolak dependensi yang belum ada, memvalidasi konfigurasi dan memuat ulang definisi unit bila perlu. Layanan lama tidak di-restart otomatis. Pengecualian untuk operasi vendor dijelaskan di bawah.

## Konfigurasi dan aktivasi

Gunakan argumen di kolom pertama setelah `--dry-run` dan `--apply`. Untuk `--prepare` cukup nama modul. Ganti nilai huruf besar dengan nilai lokal.

| Modul dan argumen | Langkah dan validasi |
|---|---|
| `drive --uuid UUID_USB` | Gunakan UUID dari lsblk. Siapkan /mnt/External kosong atau sudah terpasang pada USB yang sama. Periksa fstab lalu jalankan `sudo mount /mnt/External` hanya jika belum terpasang. Periksa `findmnt -M /mnt/External`. Tidak memformat atau memperbaiki filesystem. |
| `samba --user USER` | Mount lebih dahulu. Share External-AI memakai akun biasa yang sudah punya hak filesystem dan Samba. Periksa `testparm -s`, lalu `sudo smbcontrol all reload-config` untuk Samba aktif. Uji akses akun dan penolakan tamu. Izin NTFS harus diatur di opsi mount pemilik. |
| `moc` | Jalankan `moc432` dari sesi pengguna dengan server PulseAudio **atau** PipeWire-Pulse yang sudah bekerja. Pilih sink biasa tanpa filter pitch. Direktori ~/.moc432 terpisah. Buka playlist lama dari sana. `moc432 -x` menghentikan server terpisah. `mocp` asli tetap sama. |
| `printer` | Periksa `lpstat -t`, `scanimage -L`, cetak dan scan. Driver Canon khusus yang sudah ada dipertahankan. Untuk instalasi baru dengan /dev/usb/lp0, gunakan `printer --jetdirect --bind IP_LAN` lalu `sudo systemctl enable --now p910nd` jika tidak ada JetDirect lain. Pastikan CUPS tidak menguasai perangkat yang sama. Batasi TCP 9100 ke LAN tepercaya karena tanpa autentikasi. |
| `nginx --webroot /home/USER/website` | Siapkan folder website berisi konten publik statis saja. Beri www-data hak baca dan traversal minimum. Port 8282. |
| `nes` | ROM dan BIOS milik pengguna di /mnt/External/Dokumen/Software/GAMES/STB. Port 8085. Loader dan core EmulatorJS masih membutuhkan akses CDN. |
| `ariang --archive FILE.zip --sha256 HASH` | Pakai arsip AllInOne resmi mayswind/AriaNg dengan index.html di root. UI lokal 6880. |
| `telegram`, `downloader --user USER` | Siapkan kredensial dan penyimpanan seperti di bawah. |
| `refresh` | Jalankan terpisah. Lihat [REFRESH adaptif](#refresh-adaptif) untuk pemasangan, jadwal dan ambang pembersihan. |

Nginx dan NES memakai loopback secara default. Tambahkan `--bind IP_LAN` hanya bila akses LAN diperlukan. Pastikan nginx.conf menyertakan conf.d/*.conf, lalu `sudo nginx -t && sudo systemctl reload nginx` saat siap. Jangan membuka AriaNg ke internet. Port yang dipakai konfigurasi lama tidak diambil alih.

## DNS dan DHCP

Pasang dan terapkan `unbound` lebih dahulu. Paket baru memerlukan port default 53 bebas saat pemasangan. Bila ada resolver aktif, jangan mematikannya lewat SSH. Rencanakan migrasi lokal. Periksa konflik fragmen, `sudo unbound-checkconf` dan status. Aktifkan Unbound atau restart sekali saat pemeliharaan untuk menerapkan port baru. Uji `dig @127.0.0.1 -p 5335 example.org A`. DoT memerlukan jam akurat dan akses keluar TCP 853.

Untuk AdGuard Home baru gunakan `adguard --archive AdGuardHome_linux_arm64.tar.gz --sha256 HASH` dengan arsip rilis resmi AdguardTeam/AdGuardHome. Cocokkan semua hash arsip dengan sumber rilis tepercaya secara independen. Setelah instalasi binary, jalankan `sudo /opt/AdGuardHome/AdGuardHome -s install` dan wizard lokal pada jaringan terlindungi. Batasi UI, tentukan sandi unik, pilih interface DNS LAN. Pastikan tidak ada DHCP lain sebelum mengaktifkan DHCP. Pertahankan subnet, gateway, lease dan reservasi yang sudah ada. Tidak ada proses pengambilalihan DHCP otomatis.

Untuk YAML yang sudah ada, pastikan cadangan DNS tersedia. Hentikan AdGuardHome sementara, jalankan dry-run dan apply `adguard`, lalu aktifkan kembali dan uji dari klien. Tambahkan `--blocklists` hanya bila ingin menambah 19 sumber asli dan belum memakai daftar gabungan. Periksa konsumsi RAM, jadwal pembaruan, pengecualian dan false positive. Upstream lama menjadi fallback sehingga permintaan dapat keluar lewat penyedia lama bila Unbound gagal. Split DNS dan upstream berbasis file memerlukan tinjauan manual.

## REFRESH adaptif

Jalankan dari checkout yang sudah ditinjau pada Armbian 24 ARM64. Untuk REFRESH, `--prepare` memasang skrip, konfigurasi dan unit lokal tanpa mengaktifkan timer. Instalasi berulang mempertahankan refresh.conf. Tidak ada cron baru.

```bash
sudo bash ALL-AI --prepare refresh
sudo nano /etc/all-ai/refresh.conf
sudo bash ALL-AI --dry-run refresh
```

Periksa daftar unit, ruang root, RAM dan peringatan jadwal lain. Untuk satu kali pemeliharaan gunakan `sudo bash ALL-AI --apply refresh`. Mode manual memakai kode dari checkout dan konfigurasi terpasang atau default bila belum dipasang. Mode otomatis memakai salinan terpasang di /usr/local/share/all-ai/refresh.py.

Jika hasil simulasi sesuai dan tidak ada jadwal lain, aktifkan otomatisasi opsional.

```bash
sudo systemctl enable --now ai-refresh.timer
systemctl list-timers ai-refresh.timer
sudo journalctl -u ai-refresh.service -n 20 --no-pager
```

Timer memeriksa jadwal per jam, dimulai sekitar 15–25 menit setelah boot atau segera jika tenggat sudah lewat saat timer diaktifkan. Pemeriksaan lengkap berikutnya mengikuti interval di konfigurasi dengan toleransi timer. Status terakhir disimpan di RAM pada /run/all-ai-refresh.json. Jadwal direset saat reboot. Perubahan konfigurasi dibaca saat pemicu berikutnya. Tidak perlu restart aplikasi.

| Pengaturan bawaan | Efek |
|---|---|
| `interval_hours=6` | 1–168 jam. Jika installer sedang bekerja, lewati pemicu. |
| `min_free_mib=2048`, `min_cache_mib=128`, `autoclean=yes` | Di bawah 2 GiB bebas **dan** cache .deb minimal 128 MiB, simulasikan APT lebih dahulu. Jalankan autoclean hanya bila ada paket usang. Lewati jika ada mount lain, symlink, indeks paket hilang atau pembersihan berkala APT terdeteksi. |
| `min_ram_mib=96`, `nginx_log_mib=64` | Peringatan saat RAM tersedia rendah atau log standar Nginx lokal besar. Rotasi log tetap ditangani logrotate. Tidak mengosongkan RAM atau memotong log. |
| `dns_check=yes` | Uji DNS lokal hanya bila layanan aktif dan port loopback tersedia. Memakai dig ke example.org, termasuk pada dry-run. Cek status backend Tailscale bila aktif. |
| `recover=` | Kosong berarti tidak ada start oleh REFRESH. Opsional misalnya `recover=nginx,ai-monitor`. Hanya menerima nginx, ai-monitor, ai-cloudflared, unbound dan AdGuardHome. Satu percobaan start per siklus untuk unit enabled berstatus failed. Layanan aktif atau inactive tidak di-restart, termasuk ketika tes DNS gagal. |
| `telegram=no` | Ubah menjadi yes untuk pemberitahuan perubahan peringatan otomatis ke pemilik lewat ai-monitor. Bot memeriksa laporan lokal tiap lima menit. Untuk bot ALL-AI versi lama, jalankan kembali `sudo bash ALL-AI --apply telegram` lalu restart ai-monitor sekali saat siap. Bot asli tetap terpisah. |

Jika ditemukan pola cleanup.sh atau clean-stb pada cron root/sistem atau timer lama yang dikenal, mode manual dan otomatis hanya memantau. Cron asli tetap berjalan dengan perilaku lamanya. Periksa `sudo crontab -l` dan `systemctl list-timers --all`. Jadwal yang memakai nama kustom atau bot pihak ketiga tidak selalu terdeteksi. REFRESH tidak menghapus, mematikan atau menulis ulang tugas lama.

Hentikan otomatisasi dengan `sudo systemctl disable --now ai-refresh.timer`. Tunggu jika suatu siklus masih berjalan. Untuk mengembalikan file gunakan ID transaksi prepare sesuai panduan rollback. File cache usang yang sudah dibersihkan tidak dipulihkan oleh rollback. Jika refresh.conf diedit setelah instalasi, rollback akan menolak perubahan tersebut hingga ditinjau manual.

## Pusat kredensial

Dari direktori repo di terminal lokal atau SSH tepercaya pada Armbian 24 ARM64, jalankan sebelum konfigurasi awal atau kapan pun ingin mengubah data. Jalankan dari checkout lengkap yang sudah ditinjau. Jangan kirim token, password, tautan login atau isi backup ke GitHub maupun chat.

```bash
sudo bash ALL-AI --credentials --dry-run
sudo bash ALL-AI --credentials
```

Baris pertama opsional. Simulasi memvalidasi input tanpa menyimpan, memanggil pengubah sandi, login atau restart. Pilih nomor lalu isi kolom yang diperlukan. Saat mengetik rahasia, terminal tidak menampilkan apa pun. Ketik ulang nilai baru untuk konfirmasi. Enter mempertahankan nilai lama. Untuk setiap perubahan file, jawab **y** untuk menyimpan atau Enter untuk batal. Ketik **0** untuk keluar. Setiap penyimpanan terpisah. Status file tersedia tidak menjamin autentikasi berhasil.

| Menu | Kapan dan bagaimana menggunakannya |
|---|---|
| 1 Telegram | Sebelum aktivasi ai-monitor, masukkan token dari BotFather dan ID pengguna pemilik positif. Gunakan bot baru terpisah dari armbianbot. Untuk hanya mengganti ID, tekan Enter pada token. File token dan owner. |
| 2 Aria2 RPC | Sebelum aktivasi ai-aria2. Pilih y untuk nilai acak 256 bit. Bila memakai AriaNg, lebih praktis memilih Enter dan memasukkan rahasia dari pengelola sandi sendiri, 32–256 huruf, angka, tanda minus atau garis bawah. Gunakan nilai sama pada klien. Nilai acak tidak ditampilkan kembali. File aria.conf. |
| 3 Cloudflare Tunnel | Gunakan token untuk tunnel yang dikelola dari dashboard. Simpan sebelum `--apply cloudflared`. File tunnel dibaca ai-cloudflared melalui LoadCredential dan --token-file. Setelah apply, jalankan `sudo systemctl enable --now ai-cloudflared`. Unit cloudflared lama memblokir setup kedua, gunakan pengelolaan resmi untuk tunnel lama. |
| 4 Akun dan jaringan | Sebelum apply, tinjau IP/prefix dan gateway terdeteksi. Simpan nama akun Linux biasa yang sudah ada untuk Samba/downloader dan IP bind aplikasi web, NES serta opsi JetDirect. File profile.json. Pilihan --user dan --bind manual lebih diutamakan. Default profil hanya untuk konfigurasi baru. Tidak mengubah akun Linux, alamat interface, DHCP, unit yang sudah ditulis atau rute. |
| 5 Samba | Setelah paket Samba dipasang, pilih akun Linux biasa. Setelah konfirmasi, smbpasswd -a meminta password langsung, membuat atau mengubah akun Samba saja. Tidak ada salinan password di ALL-AI. |
| 6 AdGuard Home | Akun pertama melalui wizard resmi. Untuk ganti sandi akun lama, siapkan DNS alternatif dan hentikan AdGuardHome saat pemeliharaan. Pilih nama akun dan masukkan 12–72 byte. Perlu python3-bcrypt dan python3-yaml dari `--prepare adguard`. Hanya hash bcrypt akun tersebut yang diganti di YAML milik root berizin privat. Nyalakan kembali setelah selesai, termasuk bila batal, lalu cek login dan DNS. |
| 7 Tailscale | Memanggil tailscale login setelah persetujuan. Ikuti autentikasi vendor di browser. Pastikan jalur konsol cadangan tersedia dan cek kembali SSH serta rute. |
| 8 Shinobi dan database | Panduan menuju installer dan panel resmi. Akun tetap dikelola di Shinobi dan oleh administrator database. Wizard tidak mengubah installer atau menyimpan sandi database. |

Wizard membuat /etc/all-ai berizin 0700 dan file lokal root 0600. Nilai lokal disimpan sebagai teks yang hanya dapat dibaca root, bukan dienkripsi saat tersimpan. File symlink, file dengan beberapa hard link, format yang tidak dikenal atau izin longgar harus diperiksa pemilik terlebih dahulu. Jangan gunakan folder ini untuk file publik.

Jika unit terkait aktif, wizard menawarkan restart hanya pada unit tersebut. Tunda bila unduhan atau koneksi sedang digunakan. Perubahan berlaku saat unit mulai ulang. Jika login gagal, gunakan ID transaksi untuk memulihkan file lalu muat ulang unit terkait. Backup privat di /var/backups/all-ai dapat berisi nilai lama. Rollback file tidak bisa mengembalikan token yang sudah dicabut penyedia, akun Samba atau sesi Tailscale. Rotasi token di penyedia lalu masukkan token baru di wizard.

## Aktivasi bot dan downloader

* Setelah `--apply telegram`, jalankan `sudo systemctl enable --now ai-monitor`. Uji /status melalui chat pribadi pemilik dan pastikan akun lain diabaikan. Pendamping hanya membaca load dan ruang root.
* Sebelum `--apply downloader`, pastikan /mnt/External/Downloads/IDM tersedia pada USB atau mount jaringan dan dapat ditulis oleh akun yang dipilih. Gunakan akun khusus tanpa sudo, jangan beri pengguna lain hak menulis di direktori tersebut.
* Setelah apply, uji `ai-download check` sebagai USER lalu `sudo systemctl enable --now ai-aria2`. Pakai `ai-download file URL`, `ai-download video URL`, `ai-download mp3 URL` atau `ai-download m4a URL`. Untuk UI dari komputer lain, teruskan kedua port lewat SSH dan gunakan koneksi WebSocket RPC localhost di AriaNg dengan rahasia lokal. Lindungi profil browser. Ambang ruang diperiksa saat mulai, bukan kuota berkelanjutan. Pantau kapasitas disk eksternal dan versi yt-dlp.

## Vendor dan Shinobi

Untuk sumber APT yang belum tersedia, pilih nama vendor yang diperlukan. Jika sudah dikonfigurasi, lewati dua baris pertama. Sistem memeriksa kunci berdasarkan SHA-256 sebelum menulis sumber per vendor. Bila kunci berubah, verifikasi penerbit sebelum memperbarui kode.

```bash
sudo bash ALL-AI --dry-run --sources cloudflared tailscale speedtest
sudo bash ALL-AI --apply --sources cloudflared tailscale speedtest
sudo bash ALL-AI --dry-run cloudflared tailscale speedtest
sudo bash ALL-AI --prepare cloudflared tailscale speedtest
sudo bash ALL-AI --apply cloudflared tailscale speedtest
```

* Cloudflared memakai paket ARM64 dan drop-in pemulihan. Registrasi tunnel baru dilakukan lewat prosedur Cloudflare lokal. Unit dan kredensial tunnel lama dipertahankan. Jika sudah memakai binary manual, jangan memasang salinan kedua. Periksa `systemctl is-active cloudflared` dan koneksi eksternal.
* Tailscale mempertahankan sesi, SSH dan rute. Periksa `tailscale status`. Untuk node **baru** saja, aktifkan IP forwarding sesuai panduan Tailscale, jalankan `sudo tailscale up --ssh --advertise-routes=CIDR_LAN` dengan subnet yang benar, lalu setujui rute dan tinjau ACL di konsol admin. Jangan menimpa daftar rute lama.
* Jalankan `speedtest` secara manual untuk membaca lisensi dan mengukur bandwidth.
* Untuk Shinobi baru, siapkan image yang bisa dipulihkan. Jalankan terpisah `sudo bash ALL-AI --prepare shinobi`, `sudo bash ALL-AI --dry-run shinobi`, lalu `sudo bash ALL-AI --apply shinobi` dari terminal lokal. Wrapper mengeksekusi installer resmi CDN tanpa perubahan setelah SHA-256 dan sh -n sesuai. Pilih jalur lanjutan dan tinjau opsi DB. Proses berikutnya mengambil kode dinamis. Jangan jalankan pada sistem berisi database atau rekaman produksi. Verifikasi PM2, kamera, lokasi dan retensi rekaman sendiri.

## Kesehatan dan pemulihan

Contoh `sudo bash ALL-AI --health unbound nginx ai-monitor` melaporkan status dan gagal bila salah satu tidak aktif atau DNS lokal tidak menjawab. Pilih hanya unit yang digunakan. Unit baru mempunyai restart terbatas saat gagal. Periksa journal lokal, jangan bagikan baris berisi rahasia.

Setiap transaksi file mencetak ID tx-… di /var/backups/all-ai. Simpan ID. Bila validasi gagal, installer mencoba mengembalikan isi, mode, UID/GID lama dan menghapus hanya file baru yang hash-nya masih cocok. ACL/xattr pada file yang akan diganti ditolak. Perubahan manual atau vendor dapat menghalangi rollback.

1. Hentikan dan nonaktifkan hanya unit baru yang Anda aktifkan, hentikan penulis YAML, tutup server moc432. Jangan melepas disk yang masih dipakai.
2. Jalankan `sudo bash ALL-AI --rollback tx-ID` dari transaksi terbaru ke terlama. Periksa manifest lokal bila ada konflik. Jangan menimpa perubahan baru. Setelah mati listrik, cek ID terakhir dan kondisi file sebelum melanjutkan.
3. Periksa konfigurasi dan aktifkan kembali hanya layanan terkait sesuai status sebelumnya. Pulihkan image bila perlu. Rollback file tidak membatalkan paket, skrip vendor, registrasi, cache APT, direktori yang dibuat, database atau perubahan runtime. Tidak ada uninstall otomatis.
