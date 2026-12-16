# ALL-AI untuk Armbian 24 ARM64

Gunakan checkout lengkap cabang `ai/armbian-optimization`. File asli `AI` tetap file, sehingga modul ditempatkan di `AI.d`. Jangan jalankan lewat pipe dari internet. Tinjau checkout dan gunakan salinan tepercaya yang tidak dapat ditulis pengguna lain sebelum menjalankan sebagai root. Rilis ini untuk uji perangkat, lihat [laporan](REPORT.md).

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

`--dry-run` menyimulasikan APT dan menyusun rencana file, tanpa menulis konfigurasi atau mengaktifkan layanan. Beberapa prasyarat baru tersedia setelah prepare. `--prepare` hanya memasang paket yang belum ada, tanpa upgrade atau penghapusan yang terdeteksi di simulasi. Skrip pemelihara paket bisa membuat akun layanan, mengaktifkan unit dan membuka listener bawaan. Periksa firewall dan ruang APT sebelum tahap ini. Ambang 2 GiB hanya batas minimum. `--apply` menolak dependensi yang belum ada, memvalidasi konfigurasi dan memuat ulang definisi unit bila perlu. Layanan lama tidak di-restart otomatis. Pengecualian untuk operasi vendor dijelaskan di bawah.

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
| `refresh` | Jalankan sendiri. Periksa simulasi sebelum membersihkan hanya cache .deb usang di filesystem root. Tidak membuat cron, tidak menyentuh folder pengguna, Docker, statistik DNS atau database. |

Nginx dan NES memakai loopback secara default. Tambahkan `--bind IP_LAN` hanya bila akses LAN diperlukan. Pastikan nginx.conf menyertakan conf.d/*.conf, lalu `sudo nginx -t && sudo systemctl reload nginx` saat siap. Jangan membuka AriaNg ke internet. Port yang dipakai konfigurasi lama tidak diambil alih.

## DNS dan DHCP

Pasang dan terapkan `unbound` lebih dahulu. Paket baru memerlukan port default 53 bebas saat pemasangan. Bila ada resolver aktif, jangan mematikannya lewat SSH. Rencanakan migrasi lokal. Periksa konflik fragmen, `sudo unbound-checkconf` dan status. Aktifkan Unbound atau restart sekali saat pemeliharaan untuk menerapkan port baru. Uji `dig @127.0.0.1 -p 5335 example.org A`. DoT memerlukan jam akurat dan akses keluar TCP 853.

Untuk AdGuard Home baru gunakan `adguard --archive AdGuardHome_linux_arm64.tar.gz --sha256 HASH` dengan arsip rilis resmi AdguardTeam/AdGuardHome. Cocokkan semua hash arsip dengan sumber rilis tepercaya secara independen. Setelah instalasi binary, jalankan `sudo /opt/AdGuardHome/AdGuardHome -s install` dan wizard lokal pada jaringan terlindungi. Batasi UI, tentukan sandi unik, pilih interface DNS LAN. Pastikan tidak ada DHCP lain sebelum mengaktifkan DHCP. Pertahankan subnet, gateway, lease dan reservasi yang sudah ada. Tidak ada proses pengambilalihan DHCP otomatis.

Untuk YAML yang sudah ada, pastikan cadangan DNS tersedia. Hentikan AdGuardHome sementara, jalankan dry-run dan apply `adguard`, lalu aktifkan kembali dan uji dari klien. Tambahkan `--blocklists` hanya bila ingin menambah 19 sumber asli dan belum memakai daftar gabungan. Periksa konsumsi RAM, jadwal pembaruan, pengecualian dan false positive. Upstream lama menjadi fallback sehingga permintaan dapat keluar lewat penyedia lama bila Unbound gagal. Split DNS dan upstream berbasis file memerlukan tinjauan manual.

## Bot dan downloader

Buat /etc/all-ai sebagai root dengan izin 0700. Buat file baru sebagai root berizin 0600 lewat editor aman. Jangan memakai kredensial lama yang pernah diterbitkan.

* `token` berisi token bot baru dan `owner` berisi ID pengguna Telegram numerik positif, masing-masing satu baris. Gunakan bot berbeda dari armbianbot. Setelah apply, jalankan `sudo systemctl enable --now ai-monitor`. Uji /status melalui chat pribadi pemilik dan pastikan akun lain diabaikan. Pendamping hanya membaca load dan ruang root.
* `aria.conf` berisi satu baris rpc-secret= diikuti nilai acak minimal 32 karakter alfanumerik. Untuk membuatnya sekali tanpa menampilkan nilai gunakan perintah di bawah. Pastikan direktori /mnt/External/Downloads/IDM sudah tersedia pada USB atau mount jaringan dan dapat ditulis oleh USER. Gunakan akun khusus tanpa sudo, jangan beri pengguna lain hak menulis di direktori tersebut.
* Setelah apply, uji `ai-download check` sebagai USER lalu `sudo systemctl enable --now ai-aria2`. Pakai `ai-download file URL`, `ai-download video URL`, `ai-download mp3 URL` atau `ai-download m4a URL`. Untuk UI dari komputer lain, teruskan kedua port lewat SSH dan gunakan koneksi WebSocket RPC localhost di AriaNg dengan rahasia lokal. Lindungi profil browser. Ambang ruang diperiksa saat mulai, bukan kuota berkelanjutan. Pantau kapasitas disk eksternal dan versi yt-dlp.

```bash
sudo /usr/bin/python3 -I - <<'PY'
import os, secrets
os.umask(0o077)
with open('/etc/all-ai/aria.conf', 'x') as f:
    f.write('rpc-secret=' + secrets.token_hex(32) + '\n')
PY
```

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
