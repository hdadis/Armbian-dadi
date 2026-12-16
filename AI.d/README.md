# ALL-AI untuk Armbian 24 ARM64

Gunakan checkout lengkap cabang `ai/armbian-optimization`. File asli `AI` tetap file, sehingga modul ditempatkan di `AI.d`. Jangan jalankan lewat pipe dari internet. Tinjau checkout dan gunakan salinan tepercaya yang tidak dapat ditulis pengguna lain sebelum menjalankan sebagai root. Rilis ini untuk uji perangkat, lihat [laporan](REPORT.md).

Untuk mengisi atau mengubah akun, jalankan **`sudo bash ALL-AI --credentials`**. Lihat [Pusat kredensial](#pusat-kredensial).

## Instalasi utama

Gunakan checkout lengkap dan tepercaya. Jalankan dari konsol lokal pada salinan Armbian 24 ARM64 dengan systemd. Tidak perlu menjalankan `ALL`, `Telegram`, `REFRESH`, atau installer lama. `ALL-AI` membaca HTML game dari file NES dengan hash yang sudah ditetapkan. Blok shell NES tidak dieksekusi.

```bash
git clone --branch ai/armbian-optimization --single-branch https://github.com/hdadis/Armbian-dadi.git
cd Armbian-dadi
bash ALL-AI --audit
sudo bash ALL-AI --install --dry-run
sudo bash ALL-AI --install
```

Periksa kode, buat image cadangan dan siapkan akses konsol sebelum menjalankan perintah terakhir. Profil lengkap mengunduh paket dan dapat mengaktifkan layanan. Siapkan ruang root, jaringan terlindungi, media eksternal, akun Linux biasa, akses DNS cadangan dan kredensial vendor. Armbian berbasis Debian Bookworm adalah target simulasi. Jangan menganggap hasil simulasi sebagai bukti stabilitas perangkat.

* Di luar target, `--install --dry-run` menampilkan urutan dan dependensi dasar saja. Di target, perintah itu juga membaca inventaris dan menyimulasikan APT sejauh indeks tersedia. Gunakan dry-run per modul untuk memeriksa rencana file setelah prasyarat siap.
* Tanpa nama modul, pemasangan mencakup seluruh profil. Untuk sebagian saja, misalnya `sudo bash ALL-AI --install telegram`. Ini juga menyiapkan REFRESH. AdGuard menarik Unbound dan downloader menarik AriaNg. Aplikasi web berbagi satu Nginx. Jangan menjalankan dua installer sekaligus.
* Ikuti prompt UUID, akun, alamat LAN, integrasi aplikasi dan kredensial. Enter menolak konfirmasi opsional. Kredensial yang valid secara format tetap dipakai. Wizard terpisah tersedia lewat `sudo bash ALL-AI --credentials`. Installer tidak mengimpor token yang pernah disimpan di kode lama.
* Urutan hasil mencantumkan modul selesai, ditunda, atau gagal. Modul yang independen dapat berlanjut. Jika ada tahap yang ditunda atau gagal, perintah keluar dengan status gagal. Perbaiki prasyarat lalu ulangi tahap itu dengan `--install NAMA`. Selesai berarti langkah installer selesai, bukan verifikasi perangkat atau login klien.
* Ketika berkas konfigurasi sudah identik, penulisan dilewati. Layanan yang sedang aktif hanya dimuat ulang bila diperlukan. Aktivasi mengubah status systemd. Simpan ID transaksi dan status layanan lama. Rollback berkas berlaku per tahap, bukan transaksi atomik untuk semua paket dan layanan.

### Pilihan per komponen

| Komponen | Perilaku instalasi terpandu |
|---|---|
| Drive | Mount yang sudah aktif dipertahankan bila UUID tidak dipilih. Untuk disk baru, tentukan UUID USB. Hanya /mnt/External yang dipasang. NTFS dan exFAT baru memakai UID/GID pengguna bila diberikan. |
| Unbound dan AdGuard | Unbound lokal diuji sebelum integrasi. AdGuard Home ARM64 v1.0.2 diambil dari rilis resmi dengan SHA-256 tetap. Selesaikan wizard vendor untuk akun pertama, interface dan DHCP. Jangan mengaktifkan server DHCP kedua. Entri DHCP lama dipertahankan. Filter dan daftar pengecualian lama merupakan dua pilihan terpisah. Tinjau AI.d/allowlist.txt sebelum mengaktifkan `--exceptions`. |
| Samba | Gunakan akun yang sudah ada. Bila root media tidak dapat ditulis pengguna, installer mencoba membuat folder baru Bersama. Tidak mengubah permission pohon data lama. |
| MOCP | Jika PulseAudio tersedia, pertahankan. Bila tidak ada penyedia Pulse, sertakan PipeWire-Pulse dan WirePlumber. Buka sesi pengguna baru, pilih sink tanpa filter pitch, hentikan pemutar lama saat aman dan jalankan `mocp` atau `moc432`. Wrapper lokal hanya dibuat jika nama kosong. `/usr/bin/mocp` tetap tersedia. |
| Printer | CUPS dan Avahi diaktifkan. Hak lpadmin serta JetDirect memerlukan pilihan. Untuk scanner LAN, contoh `--install printer --bind 192.168.18.2 --saned-lan 192.168.18.0/24` jika sesuai jaringan. Periksa firewall dan driver lokal. |
| Nginx dan NES | Situs pertama mendapat halaman awal bila /var/www/website belum ada. Jika memakai webroot lama, periksa akses www-data. Untuk NES sediakan ROM dan BIOS sendiri. Daftar 58 permainan tidak menyertakan file game. |
| Telegram dan REFRESH | Satu proses polling dan satu sumber logika pemeliharaan. Lihat menu dan prosedur migrasi di bawah. Timer tetap opt-in. |
| Cloudflared | Gunakan satu konektor. Instalasi manual atau tunnel vendor yang telah ada tidak digandakan. |
| Downloader | Aria2 RPC lokal menyimpan sesi privat di /var/lib/ai-aria2. AriaNg AllInOne 1.3.15 memakai hash rilis tetap. Perintah yt, ytmp3, ytm4a dan ytlog dipasang jika nama tersedia. Log tugas latar belakang ada di disk tujuan. |
| Speedtest | Gunakan paket vendor, lalu pilih sendiri apakah ingin menjalankan pengukuran dan membaca lisensi. |
| Tailscale | Node baru dapat mengaktifkan SSH dan mengiklankan subnet lokal dengan konfirmasi forwarding. Node yang sudah online dipertahankan. Setujui rute dan kebijakan akses di konsol admin. |
| Shinobi | Tetap terakhir dan interaktif dengan launcher resmi tanpa perubahan. Hindari mode touchless. Aktivasi pada mesin yang sudah mempunyai DB atau konflik port dibatasi. |

Bila IDM berada di server lain, contoh `sudo bash ALL-AI --install downloader --user USER --sshfs pengguna@server:/data/IDM`. Gunakan akun server non-root dengan autentikasi SSH noninteraktif yang sudah disiapkan administrator dan host key yang sudah diverifikasi. Jangan kirim password di argumen. Tujuan harus kosong dan tidak memiliki entri mount lain. Tidak ada key yang dibuat atau disalin otomatis. SSHFS ini khusus IDM. Samba dan NES masih memerlukan media di /mnt/External.

### Satu bot dan menu Telegram

Gunakan token dari BotFather milik bot yang ingin dipertahankan. Rotasi jika token pernah masuk repository. `--install telegram` menyiapkan REFRESH, meminta token dan ID yang belum ada, lalu menawarkan migrasi jika armbianbot lama terdeteksi. Jika disetujui, armbianbot dihentikan dan dinonaktifkan. File lama tetap ada. ai-monitor.service menangani satu sesi polling. ai-actions.path memicu tugas sekali jalan saat dibutuhkan, tanpa bot atau token kedua.

| Perintah | Fungsi |
|---|---|
| `/ipaddress` | IP lokal dan detail IP publik, wilayah, zona waktu, ISP dan AS lewat HTTPS ke ipwho.is saat diminta. IP lokal tetap ditampilkan jika koneksi gagal. |
| `/status` | Uptime, suhu jika tersedia, beban, RAM dan ruang disk root. |
| `/devices` | IP, nama dan MAC dari lease DHCP lokal yang didukung dan cache ARP. Daftar pasif dapat berisi perangkat yang sudah offline atau melewatkan perangkat tanpa catatan. |
| `/clean` | Jalankan REFRESH adaptif segera dengan ambang dan perlindungan yang sama seperti timer. Baca bagian REFRESH untuk batas pembersihan. |
| `/restartservices` | Mulai ulang smbd dan cups saja, termasuk jika sedang berhenti. Pastikan tidak ada transfer atau pekerjaan cetak. Hasil dilaporkan per layanan. |

Hanya pesan langsung di chat pribadi dengan ID pengirim dan ID chat yang sama dengan ID pemilik diterima. Gunakan perintah persis seperti di atas tanpa argumen. Pesan terusan, grup, alias lama dan pesan berumur lebih dari dua menit diabaikan. Untuk pembersihan atau restart, ketuk **Jalankan** atau **Batal** dalam 60 detik. Permintaan baru menggantikan konfirmasi sebelumnya. Tombol terikat ke pesan dan hanya berlaku sekali.

Untuk memperbarui versi pratinjau, jalankan dari checkout baru yang sudah ditinjau.

```bash
sudo bash ALL-AI --install --dry-run telegram
sudo bash ALL-AI --install telegram
systemctl is-active ai-monitor.service ai-actions.path
refresh --dry-run
```

ALL-AI memeriksa hash sebelum memperbarui file lama. Hanya renderer dan drop-in layanan Denah yang identik dengan keluaran pratinjau ALL-AI yang dipensiunkan setelah dicadangkan. Perubahan lokal menghentikan pembaruan agar bisa diperiksa. Kunci lama, paket terpasang dan skrip asli tetap utuh. Bot memakai pustaka standar Python. Menu global lama dihapus saat registrasi dan lima perintah didaftarkan untuk chat pemilik. Rollback file lokal tidak mengembalikan pengaturan menu di Telegram.

Saat startup, bot memeriksa layanan lama, mengambil kunci eksklusif dan menunggu respons pertama getUpdates sebelum menandai siap. Jika layanan lama aktif atau Telegram melaporkan konflik polling/webhook (status keluar 78), periksa pemakai token lain. Setelah konflik diselesaikan, jalankan `sudo systemctl restart ai-monitor`. Uji kelima perintah dengan pemilik dan pastikan akun lain diabaikan. Cek status layanan dan data sebelum serta sesudah tindakan.

Bila migrasi perlu dibatalkan, hentikan ai-monitor dan ai-actions.path sebelum mengembalikan konfigurasi. Aktifkan lagi armbianbot hanya bila sebelumnya aktif dan token lamanya masih sah. Jangan menjalankan dua proses polling bersamaan. Rahasia aplikasi tidak diubah oleh rollback file installer kecuali Anda juga memulihkan transaksi wizard yang bersangkutan.


## Mode lanjutan per modul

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
| `moc` | Jalankan `moc432` dari sesi pengguna dengan server PulseAudio **atau** PipeWire-Pulse yang sudah bekerja. Pilih sink biasa tanpa filter pitch. Memakai direktori ~/.moc atau ~/.moc432 lama bila hanya itu yang tersedia. Tidak mengonversi musik. |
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
refresh --dry-run
```

Periksa daftar unit, ruang root, RAM dan peringatan jadwal lain. Sesudah pemasangan, jalankan **`refresh`** dari direktori mana pun dengan `/usr/local/bin` di PATH. Untuk akun biasa, perintah meminta izin lewat sudo. Untuk melihat bantuan gunakan `refresh --help`. Jalur lengkapnya `/usr/local/bin/refresh`. Jika nama file sudah dipakai program lain, instalasi berhenti tanpa menimpanya.

Terminal, `/clean` dan timer memanggil fungsi pemeriksaan yang sama di `/usr/local/share/all-ai/refresh.py`, membaca `/etc/all-ai/refresh.conf` dan memakai kunci eksklusif `/run/all-ai.lock`. Mode manual tidak menunggu atau menggeser jadwal otomatis. `sudo bash ALL-AI --apply refresh` tetap tersedia dari checkout dan menjalankan versi kode di checkout. Perbarui salinan yang terpasang lewat `sudo bash ALL-AI --prepare refresh`.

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
| `telegram=no` | Ubah menjadi yes untuk pemberitahuan perubahan peringatan otomatis ke pemilik lewat ai-monitor. Bot memeriksa laporan lokal tiap lima menit. Untuk memperbarui bot, ikuti prosedur migrasi di atas. |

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
| 1 Telegram | Sebelum aktivasi ai-monitor, masukkan token dari BotFather dan ID pengguna pemilik positif. Gunakan satu token untuk satu proses polling. Untuk hanya mengganti ID, tekan Enter pada token. File token dan owner. |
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

* Setelah `--apply telegram`, jalankan `sudo systemctl enable --now ai-monitor`. Uji /status melalui chat pribadi pemilik dan pastikan akun lain diabaikan. Pastikan bot lama sudah berhenti. Untuk migrasi gunakan --install telegram.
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
