# ALL-AI untuk Armbian 24 ARM64

Gunakan checkout lengkap cabang `ai/armbian-optimization`. File asli `AI` tetap file, sehingga modul ditempatkan di `AI.d`. Jangan jalankan lewat pipe dari internet. Tinjau checkout dan gunakan salinan tepercaya yang tidak dapat ditulis pengguna lain sebelum menjalankan sebagai root. Rilis ini untuk uji perangkat, lihat [laporan](REPORT.md).

Jalankan **`sudo bash ALL-AI --install`** dari checkout ini untuk memasang atau melanjutkan profil lengkap. Satu wizard di awal mengumpulkan isian yang belum tersedia. Untuk mengubah nilai tersimpan, gunakan [pusat kredensial](#pusat-kredensial) dengan `sudo bash ALL-AI --credentials`.

## AriaNg langsung terhubung

Jalankan `sudo bash ALL-AI --install --independent-tailscale` dari terminal pribadi. Setelah ringkasan instalasi, installer otomatis memeriksa UI dan RPC bila tahap AriaNg berhasil. Modul lain yang tertunda tidak menghalangi tautan. Tautan pribadi muncul hanya pada terminal interaktif, tidak saat output diarahkan ke file atau pipe. Klik tautan yang dihasilkan di browser LAN tepercaya. Jika diminta, setujui pengaturan dan muat ulang. AriaNg menyimpan pengaturan di profil browser itu. Selanjutnya gunakan alamat biasa di port 6880. Untuk menampilkan ulang tautan pada browser baru atau setelah rotasi token, tersedia perintah opsional `sudo bash ALL-AI --ariang-link`.

Perintah memeriksa alamat lokal, template Nginx, hash UI dan jawaban aria2.getVersion sebelum membuat tautan [Command API](https://ariang.mayswind.net/command-api.html). Backend tetap di loopback. Untuk bind 127.0.0.1 gunakan browser lokal atau tunnel SSH port 6880.

Tautan memuat token dalam fragmen Base64 yang bisa dibaca kembali dan dipakai ulang. Jangan bagikan tautan atau screenshot, jangan masukkan ke log atau bookmark. Hapus tautan dari riwayat browser. HTTP LAN tidak mengenkripsi permintaan RPC. Jika tautan bocor, rotasi lewat `--credentials` menu 2 dan mulai ulang ai-aria2 saat aman. Token tidak disisipkan ke halaman publik atau ringkasan instalasi.

## Instalasi dan pembaruan STB

Untuk instalasi baru, salin `AI.d/preflight.sh` dari commit yang sama ke STB lewat komputer atau media lokal. Di direktori tujuan yang belum berisi Armbian-dadi, jalankan `sudo bash preflight.sh --fresh SHA_LENGKAP`. Pemeriksaan rute, DNS dan waktu berjalan sebelum APT dan clone. Jalur --fresh menjalankan semua 17 modul dengan --independent-tailscale dan tautan AriaNg otomatis jika RPC siap. Git mengambil cabang ai/armbian-optimization dan memeriksa asal commit. Sesi instalasi menggunakan checkout terpisah dari ujung cabang. Koneksi HTTPS tetap memakai pemeriksaan sertifikat.

Untuk STB yang sudah memiliki checkout, jalankan dari direktori Armbian-dadi sebagai root. Ganti SHA_LENGKAP dengan 40 digit heksadesimal commit rilis. Perintah berhenti jika ada perubahan lokal atau commit tidak berada di cabang ini.

```bash
(
set -e
rev=SHA_LENGKAP
[[ $rev =~ ^[0-9a-f]{40}$ && -z $(git status --porcelain) ]]
git fetch origin refs/heads/ai/armbian-optimization
git merge-base --is-ancestor "$rev" FETCH_HEAD
git checkout --detach "$rev"
bash ALL-AI --install drive printer samba nes downloader adguard cloudflared
)
```

* Jika STB belum bisa mengakses GitHub, jalankan salinan lokal `sudo bash preflight.sh` lebih dahulu. Pemeriksaan memerlukan penyedia NTP yang dikenali systemd. Zona waktu Asia/Jakarta dan NTP berlaku juga sesudah boot. Waktu yang belum sinkron setelah sekitar 90 detik menghentikan instalasi.
* DNS sehat dipertahankan. Saat resolusi gagal, pemasang mencadangkan konfigurasi ke /etc/.all-ai-dns.* dan mencoba 8.8.8.8 sebagai satu-satunya cadangan baru. Pemulihan berlaku untuk file hilang, kosong, tautan putus dan resolver statis publik. Resolver lokal dan tautan terkelola yang masih valid memerlukan pemeriksaan manual. Uji kembali sesudah reboot karena pengelola jaringan dapat membangun ulang resolv.conf.
* Untuk dadi, wizard meminta satu sandi dan satu konfirmasi tersembunyi untuk Linux, Samba, CUPS dan admin AdGuard baru saat modul tersebut dipilih bersama. Panjang 3–12 byte UTF-8. Pilih 12 byte acak. Jika bocor, semua akun terkait berisiko. Enter mempertahankan nilai lama dan menunda layanan baru yang memerlukan sandi. Akun AdGuard lama tetap dipertahankan. Tiap layanan menyimpan kredensial sendiri. Perubahan login Linux dan Samba berada di luar rollback file.
* CUPS memakai nilai sandi yang sama untuk dadi melalui aturan PAM khusus CUPS. Hanya aturan PAM CUPS standar yang dikenali diubah. Modul pam_pwdfile memeriksa hash bcrypt milik root, pamtester memeriksa autentikasi dan status akun sebelum melanjutkan. Kegagalan uji memulihkan file transaksi PAM. Akses administrasi memerlukan persetujuan lpadmin. Periksa akses dari LAN tepercaya. Sandi AdGuard lama bisa diganti melalui menu 6 saat pemeliharaan.
* Ketika AdGuard menulis YAML saat dihentikan, pemasang membaca keadaan akhir lalu memeriksa perubahan bersamaan. Perubahan saat rollback dilindungi. Jika perlu, periksa catatan layanan dan ID backup sebelum mencoba kembali. Dua binary Cloudflared boleh tetap ada. Unit ALL-AI menggunakan /usr/bin/cloudflared dan tidak mengambil alih tunnel vendor.
* Jalankan `--install drive` dengan USB yang sudah terpasang untuk menyetujui UUID tambahan, termasuk UUID baru setelah format. Verifikasi ukuran, filesystem dan UUID dahulu. Jangan percayai media sistem. UUID NTFS lama yang telah diformat tidak ditambahkan sebagai bawaan. Lepas USB secara aman. Pada kedatangan USB baru, pemasang hanya mencoba umount biasa untuk partisi lama yang sudah hilang dari /dev dan sysfs. Mount sibuk tetap utuh. NTFS dirty perlu diperiksa secara terpisah, tanpa format atau mount paksa.
* Kode keluar 2 pada ringkasan menunjukkan modul tertunda tanpa kegagalan lain. Kode 1 menunjukkan kesalahan. Gunakan daftar modul yang dicetak untuk melanjutkan. Dependensi seperti Unbound dan AriaNg tetap diperiksa. Paket penyimpanan lokal menunggu USB tepercaya agar data tidak masuk ke eMMC. Pengaman kamera dan RAM Shinobi tetap berlaku. Bila sengaja ingin memasang Tailscale secara independen, pilih `--install tailscale` atau tambahkan `--independent-tailscale` ke instalasi gabungan. Default mempertahankan urutan lama untuk HG680P.


## Rekonstruksi setelah audit 94dc7bc

Versi ini dibangun ulang dari temuan audit. Hasil 260 tes versi lama tidak berlaku. Uji lokal memakai Python 3.13 pada x86-64. Pengujian ARM64, reboot, rekaman Shinobi, pemulihan MariaDB, pemakaian RAM dan ketahanan listrik masih diperlukan. Jangan gunakan satu-satunya HDD berisi rekaman untuk uji instalasi. Samba tetap memberi akun terpilih akses tulis ke seluruh volume terdaftar. Gunakan media uji kosong. Tanpa media, modul yang memerlukannya akan tertunda.

Jalankan tes offline dari direktori AI.d dengan `python3 -B -m unittest test_staged test_ariang_link test_stb test test_adaptive test_apt test_credentials test_deploy test_dns test_hg680p test_refresh test_resume test_rebuild`. Tes audio memerlukan ALSA dan dijalankan terpisah. Hasil pengujian lama di REPORT.md bersifat historis.

## Profil FiberHome HG680P

Ada dua unit uji S905X empat inti Cortex-A53 dengan Armbian 24 Jammy ARM64. Unit 1 GB melaporkan 803 MiB RAM dan root tersisa 4263 MiB. Unit 2 GB melaporkan 1,8 GiB RAM, root ext4 6,8 GiB dengan sisa 2,7 GiB dan HDD NTFS di /mnt/External. Lihat [anggaran per aplikasi dan batas uji](REPORT.md#fiberhome-hg680p). Tidak ada perubahan kernel, DTB, bootloader, governor atau ukuran ZRAM.

Pada mesin ini, mulai dengan audit dan simulasi dari checkout baru. Periksa kembali sesudah setiap tahap. Jangan menjalankan seluruh profil sekaligus tanpa membaca anggaran Shinobi terpisah.

```bash
sudo bash ALL-AI --audit
sudo bash ALL-AI --install --dry-run
sudo bash ALL-AI --install refresh
sudo nano /etc/all-ai/refresh.conf
refresh --dry-run
```

* Installer menghitung ukuran arsip dan ukuran terpasang dari kandidat APT. Cadangan root 768 MiB, ruang kerja 256 MiB dan anggaran binary tambahan diperiksa sebelum pemasangan paket. Batas awal APT pada profil 1 GB adalah 320 MiB RAM tersedia. Profil lebih besar tetap 384 MiB. Angka ini perlu diuji pada perangkat. Swap tidak dihitung sebagai RAM bebas. Pada simulasi, peringatan kapasitas tetap ditampilkan. Jalur vendor memiliki kebutuhan tambahan.
* Jalankan `sudo bash ALL-AI --audit` ketika beban nyata sedang berlangsung. Catat memori cgroup saat ini dan puncak bila kernel mendukungnya. Tanda tanya berarti penghitung tidak tersedia. VmHWM adalah puncak RSS satu proses yang masih hidup. Jangan menjumlahkan puncak berbeda sebagai beban serentak.
* Aria2 memakai satu tugas RPC dan satu koneksi per server. Sesi privat tetap di /var/lib/ai-aria2 dengan interval simpan 30 menit. Satu pekerjaan CLI atau latar belakang dapat berjalan bersama RPC. yt-dlp memakai satu fragmen dan prioritas rendah, FFmpeg pascaproses diminta memakai satu thread. Hindari konversi audio saat beban kamera tinggi. Jalur media dan file sementara unduhan tetap pada tujuan yang sudah diperiksa, dengan syarat minimal 2 GiB bebas saat mulai.
* Gunakan folder khusus yang tidak dapat dimodifikasi pengguna lain. Jangan mengubah tujuan melalui klien RPC. Periksa izin NTFS sesuai UID akun unduhan. Installer tidak melakukan chmod rekursif ataupun memformat HDD. Saat mengganti drive, periksa mount dan UUID dulu.

### Profil RAM otomatis

`--audit` dan instalasi terpandu menampilkan profil berdasarkan `MemTotal` di `/proc/meminfo`. Beban sesaat dan swap ZRAM tidak mengubah profil. `MemAvailable` digunakan terpisah untuk memutuskan apakah tahap aman dijalankan.

| Pengaturan ALL-AI | 1 GB, sampai 1024 MiB | 2 GB, di atas 1024 sampai 2048 MiB |
|---|---:|---:|
| Cache pesan dan RRset Unbound | 1 dan 2 MiB | 2 dan 4 MiB |
| Kueri per thread dan outgoing-range | 64 dan 128 | 128 dan 256 |
| Cache awal AdGuard Home | 1 MiB | 2 MiB |
| Worker Nginx jika semula `auto` | 1 | 2 |
| Koneksi Samba pada share External-AI | 2 | 4 |
| Cache disk Aria2 | 2 MiB | 4 MiB |
| Paket per pembacaan metadata APT | 48 | 128 |

Di atas 2048 MiB, nilai Nginx dipertahankan dan batas aplikasi lain mengikuti kolom 2 GB. Nilai worker numerik, termasuk nilai 2 yang pernah diterapkan versi lama, tetap dipertahankan. Cache AdGuard mengikuti profil bila belum diatur. Nilai eksplisit pengguna dipertahankan, termasuk nol. File Unbound, Samba dan downloader yang dikenali sebagai keluaran ALL-AI dapat dimigrasikan melalui transaksi file. Perubahan lokal yang tidak dikenali menghentikan penimpaan.

REFRESH tetap memperingatkan pada 15% RAM tersedia, sekitar 120 MiB dari 803 MiB dan 276 MiB dari 1843 MiB. Pengaman APT sesuai profil, Shinobi 640 MiB, cadangan eMMC, urutan Shinobi sebelum Tailscale dan konfigurasi ZRAM tetap berlaku pada kedua profil. Angka cache tidak membatasi seluruh memori proses.

### Melanjutkan setelah penolakan APT

Jika commit `83c04d0` menampilkan `APT akan mengubah paket lama`, lanjutkan dari checkout lengkap cabang `ai/armbian-optimization`. Tidak perlu memasang ulang OS atau menghapus repositori vendor yang sudah aktif. Periksa perubahan lokal sebelum menarik revisi baru.

```bash
git switch ai/armbian-optimization
git pull --ff-only
sudo bash ALL-AI --install --dry-run
```

Periksa profil, anggaran, daftar dependensi dan versi lama → baru. Jika sudah sesuai dan tersedia image cadangan, jalankan `sudo bash ALL-AI --install` di terminal lokal. Untuk tahap tertentu, misalnya `sudo bash ALL-AI --install base`. Simulasi membaca indeks yang ada. Instalasi terpandu menyegarkan indeks sehingga rencana saat pemasangan bisa berbeda.

* `--install` dan `--prepare` hanya meminta paket yang belum terpasang. Tidak ada `apt upgrade` atau `full-upgrade`. Pembaruan paket lama harus terkait dengan kebutuhan versi dependensi tahap itu dan berasal dari Jammy Updates atau Security. Sumber vendor tetap bisa menyediakan aplikasi baru. Paket lama dari sumber lain atau relasi yang tidak bisa dibuktikan memerlukan peninjauan manual.
* `--install` menjalankan pemasangan otomatis, termasuk pembaruan dependensi yang lulus pemeriksaan. Daftar versi lama → baru tetap dicetak. Tinjau dahulu dengan `--install --dry-run`. Mode terpisah `--prepare` tetap meminta persetujuan bila ada pembaruan dependensi.
* Penghapusan, downgrade, penimpaan paket yang ditahan serta perubahan kernel, DTB, bootloader, firmware dan paket inti Armbian diblokir. Jangan melepas proteksi untuk memaksa pemasangan. Periksa sumber APT dan ketergantungan paket bila rencana ditolak.
* Sebelum eksekusi, installer mengulang simulasi dan memeriksa kembali RAM serta ruang root. Anggaran mencakup ukuran penuh versi baru beserta arsipnya tanpa mengurangi ukuran versi lama. Pemeriksaan sementara di `/run` membandingkan transaksi APT dengan versi hasil validasi sebelum dpkg. Bila rencana berubah atau pemeriksaan tidak bisa dijalankan, ulangi dry-run dan periksa penyebabnya. Tidak ada pengaturan APT permanen yang dipasang untuk pemeriksaan ini.
* `--rollback` memulihkan file konfigurasi yang dicadangkan. Perubahan paket dan efek skrip vendor memerlukan pemulihan tersendiri dari image. Instalasi resmi Shinobi tetap berjalan di luar kebijakan transaksi paket ALL-AI. Tinjau sebelum menyetujuinya.

### Rekaman Shinobi di HDD

Pengaman ini hanya mencakup `/home/Shinobi/videos` pada instalasi standar. Hentikan kamera dan penulis rekaman sebelum konfigurasi. Periksa tujuan setiap monitor dan penyimpanan tambahan secara terpisah. Jika ada rekaman lama, lokasi kustom, symlink atau mount lain, installer tidak memindahkan rekaman. Pertahankan cadangan dan lakukan migrasi terencana.

1. Pastikan HDD USB lokal terpasang di /mnt/External, UUID terdaftar di `drives.conf`, dan sedikitnya 4 GiB bebas. Jalankan `sudo bash ALL-AI --install shinobi` saat siap. Instalasi lama yang dikenali melewati installer vendor. Untuk instalasi baru, pemeriksaan awal membutuhkan 2 GiB root bebas dan 640 MiB RAM tersedia. Kebutuhan nyata dari npm dan MariaDB bisa lebih tinggi.
2. Di wizard awal, setujui pengaman hanya sesudah mencadangkan sistem dan memastikan kamera berhenti. Ikuti dialog installer resmi Shinobi. Tunda autostart kamera. Pengaman memerlukan direktori rekaman standar kosong untuk pemasangan bind pertama. ALL-AI memakai `chattr +i` pada direktori kosong yang mendasari mount di ext4. Atribut ini menolak pembuatan rekaman di eMMC ketika bind mount tidak ada. Hanya direktori itu yang diberi atribut.
3. Layanan `ai-cctv.service` memeriksa ulang UUID aktif terhadap daftar tepercaya saat automount terpasang, lalu memeriksa, perangkat USB, mount dan ruang sebelum melakukan bind dari `/mnt/External/Shinobi/videos`. Periksa hasilnya sebelum mulai merekam.

```bash
systemctl status ai-cctv.service --no-pager
findmnt -M /mnt/External
findmnt -M /home/Shinobi/videos
df -h / /mnt/External /home/Shinobi/videos
```

Jika pengaman gagal, dibatalkan atau belum terverifikasi, jangan mulai rekaman. Pastikan kedua jalur media menunjuk HDD yang benar. Periksa pemulihan sesudah reboot. Setelah HDD dipasang kembali, saat kamera berhenti, periksa mount yang ada lalu gunakan `sudo systemctl restart ai-cctv.service` bila bind hilang. Layanan tidak melepas media aktif. Tidak ada pemindahan DB, perubahan installer resmi, penghapusan rekaman, atau penetapan retensi otomatis. Verifikasi izin tulis akun kamera di NTFS.

Untuk rollback, hentikan kamera, pastikan semua penulis berhenti dan periksa mount. Jalankan `sudo systemctl disable --now ai-cctv.service`. Hanya bila mount tersebut memang bind buatan ALL-AI, lepaskan dengan `sudo umount /home/Shinobi/videos`. Jangan paksa bila sibuk. Kembalikan transaksi file. Biarkan pengaman tetap ada jika rekaman belum dialihkan. Hanya bila atribut dipasang oleh ALL-AI dan direktori kosong di ext4 sudah terlihat kembali tanpa mount, gunakan `sudo chattr -i /home/Shinobi/videos` untuk mengembalikan izin semula. Jangan menjalankannya pada HDD atau direktori berisi data.

## Instalasi utama

Gunakan checkout lengkap dan tepercaya. Jalankan dari konsol lokal pada salinan Armbian 24 ARM64 dengan systemd. Tidak perlu menjalankan `ALL`, `Telegram`, `REFRESH`, atau installer lama. `ALL-AI` membaca HTML game dari file NES dengan hash yang sudah ditetapkan. Blok shell NES tidak dieksekusi.

```bash
git clone --branch ai/armbian-optimization --single-branch https://github.com/hdadis/Armbian-dadi.git
cd Armbian-dadi
bash ALL-AI --audit
sudo bash ALL-AI --install --dry-run
sudo bash ALL-AI --install
```

Periksa kode, buat image cadangan dan siapkan akses konsol sebelum menjalankan perintah terakhir. Profil lengkap mengunduh paket dan dapat mengaktifkan layanan. Siapkan ruang root, jaringan terlindungi, media eksternal, akun Linux biasa, akses DNS cadangan dan kredensial vendor. Simulasi paket mencakup Debian Bookworm dan Ubuntu 22.04 Jammy ARM64. Jangan menganggap hasil simulasi sebagai bukti stabilitas perangkat.

* Di luar target, `--install --dry-run` menampilkan urutan dan dependensi dasar saja. Di target, perintah itu juga membaca inventaris dan menyimulasikan APT sejauh indeks tersedia. Gunakan dry-run per modul untuk memeriksa rencana file setelah prasyarat siap.
* Tanpa nama modul, pemasangan mencakup seluruh profil. Untuk sebagian saja, misalnya `sudo bash ALL-AI --install telegram`. Ini juga menyiapkan REFRESH. AdGuard menarik Unbound dan downloader menarik AriaNg. Aplikasi web berbagi satu Nginx. Jangan menjalankan dua installer sekaligus.
* Profil dan --user yang sudah ditetapkan dihormati. Default akun baru adalah dadi. Akun baru dibuat tanpa sudo dan login terkunci hingga sandi Linux diatur.
* Token Telegram, ID pemilik, token tunnel dan rahasia RPC tetap menggunakan aturan lama. Sandi baru diatur sesuai bagian instalasi STB.
* IP LAN IPv4 privat dipilih dari antarmuka aktif. Alamat profil yang masih valid diutamakan, lalu metrik rute bawaan. Tunnel, loopback dan antarmuka virtual umum dikecualikan. Jika tidak ada LAN yang cocok, bind memakai `127.0.0.1`. Pakai `--bind 127.0.0.1` untuk memaksa lokal. Periksa firewall sebelum membuka situs web, NES atau DNS di LAN. RPC Aria2 tetap di loopback port 6800; AriaNg dapat diakses pada LAN terpilih melalui Nginx port 6880 dengan proxy JSON-RPC.
* Konfigurasi standar, integrasi, cache awal dan timer yang aman berjalan otomatis. Wizard memisahkan keputusan yang berdampak pada akses, data atau layanan lama, termasuk pengalihan bot, migrasi jadwal, konflik wildcard DNS, pengaman kamera dan login atau rute node baru. Dialog vendor Shinobi dan autentikasi eksternal tetap berlaku.
* Urutan hasil mencantumkan modul selesai, ditunda, atau gagal. Ringkasan memuat alasan, RAM, ruang bebas root/eMMC, IP LAN, bind, UUID dan filesystem aktif. Modul yang independen dapat berlanjut. Jika ada tahap yang ditunda atau gagal, perintah keluar dengan status gagal. Perbaiki prasyarat lalu ulangi tahap itu dengan `--install NAMA`. Selesai berarti langkah installer selesai, bukan verifikasi perangkat atau login klien.
* Ketika berkas konfigurasi sudah identik, penulisan dilewati. Layanan yang sedang aktif hanya dimuat ulang bila diperlukan. Aktivasi mengubah status systemd. Simpan ID transaksi dan status layanan lama. Rollback berkas berlaku per tahap, bukan transaksi atomik untuk semua paket dan layanan.

### Automount USB dan melanjutkan instalasi

Untuk perangkat yang sudah terpasang sebagian, cadangkan sistem dan periksa `lsblk -o NAME,TRAN,FSTYPE,FSVER,UUID,MOUNTPOINTS`. Jalankan kembali profil lengkap atau tahap yang tertunda. Contoh untuk memeriksa penyimpanan dan memasang integrasinya saja dengan akun biasa yang akan memakai HDD.

```bash
sudo bash ALL-AI --install --dry-run drive
sudo bash ALL-AI --install drive --user NAMA_AKUN
sudo cat /etc/all-ai/drives.conf
findmnt -M /mnt/External
sudo journalctl -b -u 'ai-drives@*' --no-pager
```

`--install drive` menyimpan daftar di `/etc/all-ai/drives.conf` milik root dengan mode 0600. Tambahkan satu UUID per baris lewat `sudo nano /etc/all-ai/drives.conf` atau gunakan `--install drive --uuid UUID_USB`. Verifikasi pemilik media lebih dahulu. UUID dapat disalin, jadi batasi akses fisik USB. Pembaruan mempertahankan komentar dan UUID tambahan. Saat target kosong, urutan prioritas bawaan ialah

```text
5E5E85795E854AAB
EAFE72BDFE72819D
1E4C64934C64678B
104A4F424A4F23B6
6CFC6F3FFC6F02A6
DA4F-2BD3
CEC6AE70C6AE590B
78EC-E70F
E8E3E5A9-0B26-4473-9B70-98F94EFCDD36
```

UUID tambahan mengikuti urutan file. Installer menjalankan `ai-drives@boot.service`, yang juga aktif saat boot. Aturan udev `90-all-ai-drives.rules` memicu unit sekali jalan per perangkat USB saat terhubung. Kunci di `/run` mencegah balapan antarunit. Urutan berlaku untuk media yang sudah terdeteksi saat pemilihan. Media yang datang belakangan tidak menggantikan mount aktif. Tanpa HDD, unit selesai tanpa menunggu perangkat. Installer melaporkan tahap yang masih menunggu media.

* Hanya USB terdaftar boleh dipasang ke `/mnt/External`. UUID ganda, direktori berisi data, symlink, driver tidak tersedia dan mount yang tidak sesuai ditolak. Disk yang digunakan di tempat lain dilewati. Jalur otomatis tidak menambahkan entri fstab. Hanya satu baris lama dengan pola ALL-AI yang dikenali dan UUID terdaftar dapat dimigrasikan melalui transaksi cadangan. Tinjau konflik lain secara manual. Jangan mencampur dengan mode statis `--apply drive`.
* EXT2, EXT3, EXT4, XFS dan Btrfs mempertahankan izin POSIX. EXT2/3 dapat memakai driver ext4 bila perlu. NTFS memakai ntfs3 atau ntfs-3g tanpa recovery otomatis. exFAT memakai kernel atau exfat-fuse bila tersedia. FAT32 memerlukan vfat dan identifikasi FAT32. Ketiganya memakai UID/GID akun serta mask saat mount. Tanpa akun, pemilik mount adalah root. Tidak ada chmod/chown rekursif, perbaikan paksa atau format.
* Tanpa mount terverifikasi, modul media lokal ditunda. Pengaman unduhan tetap memeriksa tujuan, asal USB dan ruang bebas. Pada FAT32 batas satu file 4.294.967.295 byte. Downloader membatasi proses hingga 4.294.966.272 byte dan yt-dlp melewati berkas yang diketahui lebih besar. Konversi atau unduhan tanpa informasi ukuran bisa gagal. CCTV ditunda pada FAT32. SSHFS eksplisit hanya untuk tujuan IDM.
* Untuk mengganti media, hentikan kamera, unduhan dan akses klien terlebih dahulu. Periksa kedua mount dengan `findmnt`. Lepaskan bind ALL-AI di `/home/Shinobi/videos` lebih dahulu lalu mount HDD dengan umount biasa jika aman. Jangan cabut paksa. Sambungkan pengganti atau jalankan `sudo systemctl start ai-drives@boot.service` untuk memilih ulang. Unit mencoba menyiapkan direktori aplikasi terpasang dan memulai kembali layanan ALL-AI yang enabled. Periksa `findmnt`, `systemctl status ai-aria2` dan jurnal CCTV sebelum mulai merekam. Unit CCTV sekali jalan boleh kembali inactive setelah sukses. Tidak ada penyalinan data antar-HDD.
* Ulangi `sudo bash ALL-AI --install` untuk modul yang belum pernah selesai. Binary, paket dan konfigurasi yang sudah sesuai dipakai kembali. Unit CCTV lama dengan UUID tetap hanya dimigrasikan bila cocok dengan keluaran ALL-AI yang dikenali. Perubahan lokal yang tidak dikenali memerlukan tinjauan manual.
* Untuk membatalkan pemasangan automount baru, hentikan akses, nonaktifkan `sudo systemctl disable ai-drives@boot.service`, pulihkan transaksi terkait dalam urutan terbalik lewat `sudo bash ALL-AI --rollback tx-ID`, lalu jalankan `sudo udevadm control --reload-rules`. Periksa fstab sebelum reboot. Menonaktifkan unit boot saja tidak menonaktifkan aturan hotplug. Rollback tidak melepas mount, menghapus akun atau membatalkan paket.

### Instalasi lengkap dua tahap untuk HG680P

Jalankan `sudo bash ALL-AI --install --independent-tailscale` untuk semua 17 modul. Jalur `preflight.sh --fresh` menjalankan perintah yang sama. Profil lengkap memakai dua tahap pada RAM 1 dan 2 GB. Instalasi modul tertentu tetap mengikuti alur langsung.

1. **Paket dan penyimpanan.** Base dan drive disiapkan dahulu. APT berjalan per modul dan installer mengambil arsip sebelum aktivasi. Pengaman sementara policy-rc.d membatasi permintaan start dari transaksi ini untuk layanan baru yang dikenali (Unbound, Nginx, Samba, CUPS, Avahi, p910nd dan Tailscale). Kebijakan administrator yang sudah ada dipertahankan. Paket yang memulai layanan secara langsung, aktivasi socket dan installer pihak ketiga bisa berjalan lebih awal. Layanan lama tidak dihentikan untuk membebaskan RAM. DNS sistem, SSH dan drive tetap dibutuhkan.
2. **Konfigurasi dan aktivasi.** Setelah seluruh tahap paket dicoba, modul siap dikonfigurasi dan diaktifkan satu per satu. Unbound diuji sebelum AdGuard. Nginx dapat dijalankan untuk filter lokal dan dimuat ulang setelah situs siap. REFRESH dan Telegram diaktifkan di akhir. Kegagalan satu modul tidak menghalangi layanan independen. Tahap akhir memeriksa unit persisten, DNS, RAM, beban sistem dan ruang root. Uji kamera, login, pemindaian dan cetak tetap memerlukan perangkat.

Installer resmi Shinobi berjalan dalam tahap pertama sebelum paket Tailscale dan sebelum aktivasi AdGuard baru. Database atau komponen yang dimulai vendor tidak dihentikan paksa. Ambang RAM vendor tetap 640 MiB. Dengan `--independent-tailscale`, penundaan Shinobi tidak memblokir Tailscale. Tanpa opsi tersebut, aturan tunggu tetap berlaku bila keduanya dipilih.

Status ringkas disimpan di `/var/backups/all-ai/install-progress.json` dengan izin 0600 tanpa kredensial. Status siap berarti tahap paket selesai dan aktivasi masih menunggu. Bila terputus, ulangi perintah lengkap dari checkout yang sama. Installer memeriksa keadaan nyata dan menggunakan kembali paket yang sudah ada. Jangan menjalankan fresh clone lagi. Instalasi vendor parsial memerlukan pemeriksaan tersendiri. Pengaman sementara dilepas melalui finally pada akhir transaksi atau interupsi biasa. Sesudah pemadaman mendadak periksa status dpkg dan policy-rc.d. Pengaman yang tertinggal tidak memblokir sesi lain.

### Pilihan per komponen

| Komponen | Perilaku instalasi terpandu |
|---|---|
| Drive | [Automount USB](#automount-usb-dan-melanjutkan-instalasi) memakai daftar UUID dan mempertahankan mount aktif. |
| Unbound dan AdGuard | Unbound lokal diuji lebih dahulu. AdGuard Home ARM64 v1.0.2 memakai rilis resmi dan SHA-256 tetap. Instalasi baru memakai akun wizard awal, panel pada IP bind port 3000, DNS port 53 dan DHCP nonaktif. Pertahankan DHCP lama. Instalasi baru memakai filter gabungan. Saat migrasi, pertahankan kebijakan lama secara default. Filter dan pengecualian tambahan melalui `--blocklists` dan `--exceptions`. Tinjau AI.d/allowlist.txt. |
| Samba | Akun pilihan wizard dan direktori Bersama di HDD. Izin pohon data lama tetap. |
| MOCP | Jika PulseAudio tersedia, pertahankan. Bila tidak ada penyedia Pulse, sertakan PipeWire-Pulse dan WirePlumber. Buka sesi pengguna baru, pilih sink tanpa filter pitch, hentikan pemutar lama saat aman dan jalankan `mocp` atau `moc432`. Wrapper lokal hanya dibuat jika nama kosong. `/usr/bin/mocp` tetap tersedia. |
| Printer | CUPS dan Avahi diaktifkan. Instalasi otomatis mengaktifkan administrasi dan sharing printer pada jaringan lokal dengan `cupsctl --remote-admin --share-printers --no-remote-any`, mencadangkan cupsd.conf, serta menambahkan akun Linux terpilih ke lpadmin hanya dengan opsi --lpadmin. Gunakan `--user NAMA_AKUN` untuk memilih akun dan `--jetdirect` untuk USB yang tidak dikuasai CUPS. Batasi port 631 ke LAN tepercaya dengan firewall; jangan teruskan ke internet. Untuk scanner LAN, contoh `--install printer --bind 192.168.18.2 --saned-lan 192.168.18.0/24` jika sesuai jaringan. Periksa firewall dan driver lokal. |
| Nginx dan NES | Situs pertama mendapat halaman awal bila /var/www/website belum ada. Jika memakai `--webroot /home/USER/website`, periksa akses www-data. Untuk NES sediakan ROM dan BIOS sendiri. Daftar 58 permainan tidak menyertakan file game. |
| Downloader | Aria2 RPC lokal menyimpan sesi privat di /var/lib/ai-aria2. AriaNg AllInOne 1.3.15 memakai hash rilis tetap. Perintah yt, ytmp3, ytm4a dan ytlog dipasang jika nama tersedia. Log tugas latar belakang ada di disk tujuan. |
| Speedtest | Gunakan paket vendor, lalu pilih sendiri apakah ingin menjalankan pengukuran dan membaca lisensi. |
| Cloudflared | Gunakan satu konektor. Instalasi manual atau tunnel vendor yang telah ada tidak digandakan. |
| Shinobi | Dijalankan sebelum Tailscale secara interaktif dengan launcher resmi tanpa perubahan. Hindari mode touchless. Aktivasi pada mesin yang sudah mempunyai DB atau konflik port dibatasi. |
| Tailscale | Node baru dapat mengaktifkan SSH dan mengiklankan subnet lokal dengan konfirmasi forwarding. Node yang sudah online dipertahankan. Setujui rute dan kebijakan akses di konsol admin. |
| REFRESH dan Telegram | Satu proses polling dan satu sumber logika pemeliharaan. Lihat menu dan prosedur migrasi di bawah. Timer diaktifkan setelah validasi dan pemeriksaan jadwal. |

Bila IDM berada di server lain, contoh `sudo bash ALL-AI --install downloader --user USER --sshfs pengguna@server:/data/IDM`. Gunakan akun server non-root dengan autentikasi SSH noninteraktif yang sudah disiapkan administrator dan host key yang sudah diverifikasi. Jangan kirim password di argumen. Tujuan harus kosong dan tidak memiliki entri mount lain. Tidak ada key yang dibuat atau disalin otomatis. SSHFS ini khusus IDM. Samba dan NES masih memerlukan media di /mnt/External.

### Satu bot dan menu Telegram

Gunakan token dari BotFather milik bot yang ingin dipertahankan. Rotasi jika token pernah masuk repository. `--install telegram` menyiapkan REFRESH, meminta token dan ID yang belum ada, lalu menawarkan migrasi jika armbianbot lama terdeteksi. Jika disetujui, armbianbot dihentikan dan dinonaktifkan. File lama tetap ada. ai-monitor.service menangani satu sesi polling. ai-actions.path memicu tugas sekali jalan saat dibutuhkan, tanpa bot atau token kedua.

| Perintah | Fungsi |
|---|---|
| `/ipaddress` | IP lokal dan detail IP publik, wilayah, zona waktu, ISP dan AS lewat HTTPS ke ipwho.is saat diminta. IP lokal tetap ditampilkan jika koneksi gagal. |
| `/status` | Uptime, suhu jika tersedia, beban, RAM dan ruang disk root. |
| `/devices` | IP, nama dan MAC dari lease DHCP lokal yang didukung dan cache ARP. Daftar pasif dapat berisi perangkat yang sudah offline atau melewatkan perangkat tanpa catatan. |
| `/clean` | Menjalankan REFRESH dan pembersihan manual arsip APT, cache build Node, log kueri, statistik dan cache DNS AdGuard bila API lokal disetel. Memulai ulang DNS. Indeks APT dipertahankan. |
| `/restartservices` | Mulai ulang smbd dan cups saja, termasuk jika sedang berhenti. Pastikan tidak ada transfer atau pekerjaan cetak. Hasil dilaporkan per layanan. |

Hanya pesan langsung di chat pribadi dengan ID pengirim dan ID chat yang sama dengan ID pemilik diterima. Gunakan perintah persis seperti di atas tanpa argumen. Pesan terusan, grup, alias lama dan pesan berumur lebih dari dua menit diabaikan. **Perintah langsung tanpa konfirmasi.** Tombol lama diabaikan. Saat jadwal bentrok atau pemeriksaan jadwal gagal, /clean hanya memantau dan tidak memulai ulang DNS.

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

`--dry-run` menyimulasikan APT dan menyusun rencana file, tanpa menulis konfigurasi atau mengaktifkan layanan. Beberapa prasyarat baru tersedia setelah prepare. `--prepare` mengikuti [kebijakan APT per tahap](#melanjutkan-setelah-penolakan-apt) dan dapat menyiapkan file REFRESH atau pengaman Unbound sebelum APT. Skrip pemelihara paket bisa membuat akun layanan, mengaktifkan unit dan membuka listener bawaan. Periksa firewall dan ruang APT sebelum tahap ini. Periksa anggaran ruang paket, cadangan dan RAM sesuai profil HG680P. `--apply` menolak dependensi yang belum ada, memvalidasi konfigurasi dan memuat ulang definisi unit bila perlu. Layanan lama tidak di-restart otomatis. Pengecualian untuk operasi vendor dijelaskan di bawah.

## Konfigurasi dan aktivasi

Gunakan argumen di kolom pertama setelah `--dry-run` dan `--apply`. Untuk `--prepare` cukup nama modul. Ganti nilai huruf besar dengan nilai lokal.

| Modul dan argumen | Langkah dan validasi |
|---|---|
| `drive --uuid UUID_USB` | Mode statis lanjutan tanpa automount ALL-AI. Gunakan UUID dari lsblk. Siapkan /mnt/External kosong atau sudah terpasang pada USB yang sama. Periksa fstab lalu jalankan `sudo mount /mnt/External` hanya jika belum terpasang. Periksa `findmnt -M /mnt/External`. Tidak memformat atau memperbaiki filesystem. |
| `samba --user USER` | Mount lebih dahulu. Share External-AI memakai akun biasa yang sudah punya hak filesystem dan Samba. Periksa `testparm -s`, lalu `sudo smbcontrol all reload-config` untuk Samba aktif. Uji akses akun dan penolakan tamu. Izin NTFS harus diatur di opsi mount pemilik. |
| `moc` | Jalankan `moc432` dari sesi pengguna dengan server PulseAudio **atau** PipeWire-Pulse yang sudah bekerja. Pilih sink biasa tanpa filter pitch. Memakai direktori ~/.moc atau ~/.moc432 lama bila hanya itu yang tersedia. Tidak mengonversi musik. |
| `printer` | Periksa `lpstat -t`, `scanimage -L`, cetak dan scan. Driver Canon khusus yang sudah ada dipertahankan. Untuk instalasi baru dengan /dev/usb/lp0, gunakan `printer --jetdirect --bind IP_LAN` lalu `sudo systemctl enable --now p910nd` jika tidak ada JetDirect lain. Pastikan CUPS tidak menguasai perangkat yang sama. Batasi TCP 9100 ke LAN tepercaya karena tanpa autentikasi. |
| `nginx --webroot /home/USER/website` | Siapkan folder website berisi konten publik statis saja. Beri www-data hak baca dan traversal minimum. Port 8282. |
| `nes` | ROM dan BIOS milik pengguna di /mnt/External/Dokumen/Software/GAMES/STB. Port 8085. Loader dan core EmulatorJS masih membutuhkan akses CDN. |
| `ariang --archive FILE.zip --sha256 HASH` | Pakai arsip AllInOne resmi mayswind/AriaNg dengan index.html di root. UI port 6880, loopback atau LAN terpilih. |
| `telegram`, `downloader --user USER` | Siapkan kredensial dan penyimpanan seperti di bawah. |
| `refresh` | Jalankan terpisah. Lihat [REFRESH adaptif](#refresh-adaptif) untuk pemasangan, jadwal dan ambang pembersihan. |

Pada jalur manual, Nginx dan NES memakai loopback secara default; tambahkan `--bind IP_LAN` bila akses LAN diperlukan. Pada jalur `--install`, alamat LAN dipilih otomatis atau melalui `--bind`. Pastikan nginx.conf menyertakan conf.d/*.conf, lalu `sudo nginx -t && sudo systemctl reload nginx` saat siap. Jangan membuka AriaNg ke internet. Port yang dipakai konfigurasi lama tidak diambil alih.

**Akses website Nginx:** gunakan `http://IP_LAN:8282/` (HTTP, bukan HTTPS). Port 8282 tidak menyediakan TLS secara bawaan. Jika browser menampilkan `ERR_SSL_PROTOCOL_ERROR`, periksa apakah browser menaikkan koneksi menjadi HTTPS. Uji `curl -I http://IP_LAN:8282/` dari STB dan, bila perlu, dari komputer klien (`curl.exe` pada Windows). Respons `200 OK` dan hasil `nginx -t` yang sukses tidak memerlukan pemasangan ulang atau perubahan konfigurasi Nginx. Untuk akses HTTPS, siapkan terminasi TLS terpisah; jangan mengirim informasi sensitif melalui HTTP.

## DNS dan DHCP

### Melanjutkan instalasi HG680P 1 GB

Jika pemasangan berhenti dengan `Port default unbound terpakai` setelah penambahan repositori vendor, **tidak perlu memasang ulang Armbian**. Jalankan dari checkout lengkap. Pastikan `git branch --show-current` menampilkan `ai/armbian-optimization` sebelum memperbarui cabang. Jangan menimpa perubahan lokal. Sumber APT dengan kandidat yang sudah tersedia dipakai kembali.

```bash
git branch --show-current
git pull --ff-only
ip -brief -4 addr
sudo ss -Hlnutp 'sport = :53 or sport = :5335 or sport = :3000'
getent ahostsv4 example.org
```

`--install adguard` menyiapkan Unbound lebih dahulu. Alamat LAN terdeteksi otomatis. Contoh ini memakai `--bind` untuk memilih satu alamat secara eksplisit. Ganti `192.168.1.40` dengan alamat yang benar. Batasi akses panel pada jaringan tepercaya. Jika wizard vendor sudah aktif dari instalasi lama, selesaikan dahulu dengan alamat spesifik tanpa mematikan stub sistem.

```bash
IP_LAN=192.168.1.40
sudo bash ALL-AI --install --dry-run adguard --bind "$IP_LAN"
sudo bash ALL-AI --install adguard --bind "$IP_LAN"
```

Sesudah kedua modul selesai, periksa hasil berikut dan uji ulang dari klien LAN sebelum mengarahkan klien ke AdGuard. Harapkan jawaban A melalui UDP dan TCP. Pastikan pengelola jaringan dan resolver host tetap berfungsi.

```bash
systemctl is-active systemd-resolved unbound AdGuardHome
sudo unbound-checkconf
sudo ss -Hlnutp 'sport = :53 or sport = :5335'
dig @127.0.0.1 -p 5335 example.org A +short
dig @127.0.0.1 -p 5335 example.org A +tcp +short
dig @"$IP_LAN" example.org A +short
dig @"$IP_LAN" example.org A +tcp +short
getent ahostsv4 example.org
```

Lanjutkan dengan `sudo bash ALL-AI --install` atau pilih modul yang tersisa. Pengaman kapasitas tetap berlaku. Pada pengukuran awal 576 MiB RAM tersedia, batas profil 320 MiB terpenuhi. Shinobi baru memerlukan sedikitnya 640 MiB tersedia saat tahap tersebut dijalankan. Tunda Tailscale bila Shinobi belum selesai.

### Cara menjaga DNS dan melakukan rollback

* Stub `systemd-resolved` di `127.0.0.53:53` dapat tetap aktif. ALL-AI tidak menulis `/etc/resolv.conf`, tidak mengubah NetworkManager, dan tidak mematikan stub. File biasa dengan `nameserver 8.8.8.8` boleh dibiarkan seperti semula. ALL-AI tidak menjadikan AdGuard resolver host secara otomatis.
* `--prepare unbound` dan instalasi terpandu memasang fragmen `/etc/unbound/unbound.conf.d/all-ai.conf` **sebelum** pemasangan paket baru. Pengaman systemd di `/etc/systemd/system/unbound.service.d/all-ai.conf` mewajibkan fragmen dan memeriksa hasil efektif `127.0.0.1:5335`. `RESOLVCONF=false` di `/etc/default/unbound` mencegah helper Jammy mengiklankan loopback port 53. Opsi kustom yang tidak sesuai atau helper lama yang aktif tanpa pengaman memerlukan tinjauan lokal. DNS melalui TLS memerlukan waktu sistem benar dan akses keluar TCP 853 ke Quad9.
* Periksa alamat, protokol dan pemilik bila ada konflik. Alamat wildcard IPv6 dianggap berpotensi melayani IPv4. Jika `dns.bind_hosts` AdGuard lama memakai wildcard yang bentrok, instalasi terpandu menawarkan penggantian dengan IP LAN yang tervalidasi. Tinjau dampak pada IPv6, localhost, VPN dan antarmuka lain. Alamat eksplisit lain tetap dipertahankan. Menolak akan menunda tahap itu. Bila wizard menolak wildcard sebelum menyimpan YAML, pilih IP LAN di wizard dan lanjutkan. `--apply` manual tidak mengubah wildcard secara otomatis.
* Siapkan DNS cadangan untuk host dan klien sebelum menjalankan installer karena migrasi bisa menghentikan AdGuard sebentar atau memuat ulang Unbound. Bila pemeriksaan Unbound gagal, AdGuard ditunda. Bila pemeriksaan konfigurasi atau aktivasi gagal, perubahan file tahap tersebut dipulihkan selama hash masih sesuai. Layanan lama yang dihentikan oleh installer untuk migrasi dijalankan kembali. Jika berkas berubah di luar transaksi, tinjau salinan dan izin sebelum pemulihan manual. Wizard vendor, paket dan repositori tidak dihapus.
* Simpan ID transaksi yang tercetak. Saat pemasangan paket baru, pengaman systemd dan `RESOLVCONF=false` berada di transaksi tersendiri dan sengaja tetap ada bila pemasangan terputus agar reboot tidak membuka port 53. Untuk membatalkan konfigurasi secara manual, pastikan resolver alternatif bekerja, hentikan layanan terkait saat pemeliharaan dan gunakan `sudo bash ALL-AI --rollback tx-ID` untuk transaksi konfigurasi yang tepat, mulai dari yang terbaru. Jangan lepaskan transaksi pengaman selama paket masih dapat mulai dengan konfigurasi default. Periksa layanan dan uji DNS lagi. Untuk mencoba kembali, cukup ulangi `--install adguard` dengan IP LAN yang benar.

### Jalur manual

Untuk AdGuard Home baru gunakan `adguard --archive AdGuardHome_linux_arm64.tar.gz --sha256 HASH` dengan arsip rilis resmi AdguardTeam/AdGuardHome. Cocokkan semua hash arsip dengan sumber rilis tepercaya secara independen. Setelah instalasi binary, jalankan `sudo /opt/AdGuardHome/AdGuardHome -s install` dan wizard lokal pada jaringan terlindungi. Batasi UI, tentukan sandi unik, pilih interface DNS LAN. Pastikan tidak ada DHCP lain sebelum mengaktifkan DHCP. Pertahankan subnet, gateway, lease dan reservasi yang sudah ada. Tidak ada proses pengambilalihan DHCP otomatis.

Untuk YAML yang sudah ada, pastikan cadangan DNS tersedia. Hentikan AdGuardHome sementara, jalankan dry-run dan apply `adguard`, lalu aktifkan kembali dan uji dari klien. Tambahkan `--blocklists` hanya bila ingin menambah 19 sumber asli dan belum memakai daftar gabungan. Periksa konsumsi RAM, jadwal pembaruan, pengecualian dan false positive. Upstream lama menjadi fallback sehingga permintaan dapat keluar lewat penyedia lama bila Unbound gagal. Split DNS dan upstream berbasis file memerlukan tinjauan manual.

## REFRESH adaptif

Untuk Armbian 24 ARM64, gunakan checkout yang sudah ditinjau. Ambil cadangan dan pastikan tidak ada pemeliharaan lama yang sedang berjalan. Periksa jadwal dan simulasikan dulu.

```bash
sudo crontab -l
systemctl list-timers --all
sudo bash ALL-AI --install --dry-run refresh
sudo bash ALL-AI --dry-run refresh
sudo bash ALL-AI --install refresh
```

Instalasi terpandu melengkapi iproute2 dan logrotate, mempertahankan konfigurasi kustom, memperbarui template lama yang hash-nya masih cocok, memvalidasi unit dan mengaktifkan timer otomatis bila jadwal aman. Migrasi jadwal lama tetap memerlukan persetujuan di wizard awal. Memilih Telegram juga menyertakan tahap ini. Gunakan `sudo bash ALL-AI --prepare refresh` bila hanya ingin menyiapkan file dan unit tanpa mengaktifkan timer baru. Jika logrotate belum tersedia, rotasi dilewati. Tidak ada cron baru.

### Jadwal dan perintah manual

| Pemicu | Yang dilakukan |
|---|---|
| `ai-health.timer` | Sekitar 2 menit setelah aktivasi, lalu tiap 15 menit dengan toleransi 30 detik. Cek CPU, suhu, throttling, memori, ruang root, layanan, jadwal dan mount. Tanpa APT, logrotate atau pemeriksaan disk eksternal. Batas waktu 60 detik. |
| `ai-refresh.timer` | Sekitar 9 menit setelah aktivasi, lalu tiap 6 jam dengan toleransi satu menit. Pemeriksaan lengkap termasuk disk, log dan cache paket. Batas waktu 180 detik. |
| `ai-full-clean.timer` | Setiap hari 02.31 WIB, tanpa susulan bila terlewat. Selain pemeriksaan adaptif, FULL membersihkan arsip paket .deb di eMMC. Indeks dan cache Node tetap ada. |
| `refresh` atau Telegram `/clean` | Pemeriksaan lengkap segera dengan perlindungan yang sama. Tidak menggeser jadwal otomatis. Telegram juga menjalankan pembersihan manual di atas tanpa konfirmasi. |
| `refresh --dry-run` | Pemeriksaan dan simulasi tanpa start layanan, rotasi atau pembersihan. Dapat mengirim kueri DNS lokal dan pemeriksaan layanan baca saja. |

Sesudah pemasangan, `refresh` tersedia di `/usr/local/bin` dari direktori mana pun jika direktori tersebut ada di PATH. Akun biasa memerlukan sudo. Perintah `sudo bash ALL-AI --apply refresh` memakai versi kode dalam checkout. Terminal, bot dan timer menjalankan fungsi `inspect` di `refresh.py`. Kunci nonblokir `/run/all-ai.lock` mencegah operasi paralel. Timer yang bertabrakan melewati siklus itu. Kedua unit memakai Nice 15 dan kelas I/O idle. Tidak ada reboot, upgrade paket, drop_caches atau restart rutin.

```bash
sudo nano /etc/all-ai/refresh.conf
refresh --dry-run
systemctl list-timers --all ai-health.timer ai-refresh.timer ai-full-clean.timer
sudo journalctl -u ai-health.service -u ai-refresh.service -u ai-full-clean.service -n 30 --no-pager
sudo cat /run/all-ai-health.json /run/all-ai-maintenance.json
```

Laporan terakhir disimpan di RAM sesudah siklus pertama. Waktu menggunakan detik monoton sejak boot. Status volatil hilang saat reboot. Perubahan konfigurasi dibaca pada siklus berikutnya. Khusus perubahan `interval_hours` (1–168 jam), jalankan kembali `sudo bash ALL-AI --prepare refresh` agar interval unit juga berubah. Periksa jadwal sesudahnya.

### Ambang dan perlindungan

* `ram_pct=15` memperingatkan bila MemAvailable di bawah 15% RAM, dengan batas bawah `min_ram_mib=96` MiB dan batas atas 20% total. Swap diperingatkan mulai 90% penggunaan. CPU tinggi memerlukan sampel pemakaian sedikitnya 95% dan load 15 menit setidaknya sejumlah CPU logis.
* `disk_pct=10` memberi peringatan di bawah 10% kapasitas, dibatasi 16 GiB. Ruang eksternal diperiksa hanya pada HDD lokal yang dikenali di `/mnt/External`, termasuk ntfs, ntfs3 dan fuseblk. Saat idle atau bila status tidak diketahui, pembacaan kapasitas dan suhu HDD dilewati. Data tulis berasal dari statistik kernel. Kode umur eMMC 9–11 atau pre-EOL 2–3, suhu awal `temp_warn_c=75`, suhu tinggi `temp_high_c=80` dan HDD aktif 55 °C memicu peringatan bila tersedia. Periksa spesifikasi papan. Indikator cpufreq cooling dan penghitung throttling bergantung driver. Tidak ada uji tulis atau pemaksaan SMART.
* `autoclean=yes` hanya membersihkan paket usang setelah simulasi APT menemukan kandidat, root di bawah `min_free_mib=2048` MiB dan cache mencapai `min_cache_mib=128` MiB. Lewati bila cache berada di mount terpisah, ada symlink, indeks tidak tersedia atau APT sudah punya jadwal pembersihan. Tidak menghapus unduhan, ROM, rekaman, playlist atau basis data.
* Logrotate hanya menangani `/var/log/all-ai/maintenance.log` milik ALL-AI dengan aturan privat, ukuran 256 KiB dan empat arsip. Hanya tindakan tertentu pada pemeliharaan lengkap yang ditulis. Direktori tanpa penanda kepemilikan, symlink dan mount terpisah dilewati atau ditolak. Rotasi privat dilewati pada ZRAM. Peringatan saat ruang bebas 20% atau kurang, hentikan penulisan log privat di bawah 5 MiB. Log Nginx hanya memicu peringatan pada 5 MiB di ZRAM atau `nginx_log_mib=64` MiB di root. Rotasi aplikasi tetap mengikuti kebijakan distro.
* `dns_check=yes` memeriksa jawaban DNS lokal pada 53 dan 5335 bila aktif. Pemeriksaan lain sesuai layanan dan alat yang tersedia mencakup status backend Tailscale, respons HEAD situs loopback Nginx ALL-AI, scheduler CUPS lokal, ping internal smbd dan kecocokan PID siap bot. Tes yang gagal tidak menyebabkan restart layanan aktif.
* `recover=` kosong secara bawaan. Contoh `recover=nginx,unbound`. Pilihan lain hanya AdGuardHome, ai-monitor dan ai-cloudflared. Kedua siklus dan mode manual hanya dapat memulai unit enabled yang masih failed sesudah pemeriksaan ulang. Maksimal satu percobaan per siklus, jeda satu jam, dua percobaan per unit dalam jendela 24 jam selama boot yang sama. Percobaan gagal juga dihitung. Batas systemd dan konflik bot berstatus 78 dihormati. Riwayat tersimpan di /run/all-ai-recovery.json.
* `telegram=no` dapat diubah menjadi yes untuk mengirim perubahan peringatan kepada pemilik. Bot yang sudah aktif memeriksa laporan tiap lima menit. Lima menu tetap sama.

### Migrasi dan pemulihan jadwal

Setiap perintah inventaris timer systemd memiliki batas 30 detik. Jika inventaris gagal saat wizard, installer tetap memproses modul lain dan menyiapkan berkas REFRESH untuk terminal serta Telegram. Aktivasi jadwal ditunda dan hasil keseluruhan tetap melaporkan tahap yang tertunda. Jika pemeriksaan saat pemeliharaan gagal, REFRESH hanya memantau. Pembersihan, rotasi dan pemulihan layanan menunggu pemeriksaan yang berhasil. Setelah systemd merespons kembali, ulangi `sudo bash ALL-AI --install refresh` jika hanya tahap tersebut yang tertunda.

Pemeriksaan mencakup crontab root, /etc/crontab, direktori cron standar dan nama timer aktif atau enabled yang dikenali. Dengan persetujuan, installer memberi tanda komentar pada baris asli `0 */5 * * * /bin/bash /root/cleanup.sh --auto >> /var/log/cleanup-stb.log 2>&1` dan menonaktifkan timer lama yang disetujui. Nama yang didukung ialah clean-stb.timer, cleanup-stb.timer, all-ai-refresh.timer dan refresh.timer. Periksa fungsi timer sebelum menyetujui. Skrip asli dan baris lain dipertahankan. Penolakan mempertahankan status lama. Konflik yang dikenali tetapi tidak dapat dimigrasikan menghentikan aktivasi. Tugas tersembunyi dalam wrapper, penjadwal lain dan nama khusus tetap perlu ditinjau. Selama konflik terdeteksi, REFRESH hanya memantau.

Cadangan jadwal disimpan di `/var/backups/all-ai/schedule-…` dengan izin privat. Bila aktivasi gagal, installer mencoba memulihkan status timer dan crontab tanpa menimpa edit bersamaan. Periksa pesan kegagalan dan cadangan. Untuk membatalkan secara manual, hentikan kedua timer baru dan tunggu layanan yang berjalan selesai.

```bash
sudo systemctl disable --now ai-health.timer ai-refresh.timer ai-full-clean.timer
systemctl is-active ai-health.service ai-refresh.service ai-full-clean.service
```

Pulihkan transaksi file lewat `sudo bash ALL-AI --rollback tx-ID` sesuai urutan terbalik. Periksa `timers.txt` dan pulihkan hanya status sebelumnya. Bila crontab dimigrasikan, bandingkan `root.crontab` dengan `sudo crontab -l`. Gunakan `sudo crontab -e` untuk mengembalikan hanya baris yang disetujui. Jangan aktifkan jadwal lama dan baru bersamaan. Rollback file tidak memulihkan cache usang, arsip log, perubahan crontab atau status runtime.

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
| 2 Aria2 RPC | Sebelum aktivasi ai-aria2. Pilih y untuk nilai acak 256 bit. AriaNg dapat memakai token acak dari aria.conf melalui tautan pribadi sesudah layanan dimulai ulang. |
| 3 Cloudflare Tunnel | Gunakan token untuk tunnel yang dikelola dari dashboard. Simpan sebelum `--apply cloudflared`. File tunnel dibaca ai-cloudflared melalui LoadCredential dan --token-file. Setelah apply, jalankan `sudo systemctl enable --now ai-cloudflared`. Unit cloudflared lama memblokir setup kedua, gunakan pengelolaan resmi untuk tunnel lama. |
| 4 Akun dan jaringan | Sebelum apply, tinjau IP/prefix dan gateway terdeteksi. Simpan nama akun Linux biasa yang sudah ada untuk Samba/downloader dan IP bind aplikasi web, NES serta opsi JetDirect. File profile.json. Pilihan --user dan --bind manual lebih diutamakan. Default profil hanya untuk konfigurasi baru. Tidak mengubah akun Linux, alamat interface, DHCP, unit yang sudah ditulis atau rute. |
| 5 Samba | Setelah paket Samba dipasang, pilih akun Linux biasa. Setelah konfirmasi, smbpasswd -a meminta password langsung, membuat atau mengubah akun Samba saja. Tidak ada salinan password di ALL-AI. |
| 6 AdGuard Home | Akun pertama melalui wizard awal `--install adguard` atau wizard vendor pada jalur manual. Untuk ganti sandi akun lama, siapkan DNS alternatif dan hentikan AdGuardHome saat pemeliharaan. Pilih nama akun dan masukkan 12–72 byte. Perlu python3-bcrypt dan python3-yaml dari `--prepare adguard`. Hanya hash bcrypt akun tersebut yang diganti di YAML milik root berizin privat. Nyalakan kembali setelah selesai, termasuk bila batal, lalu cek login dan DNS. |
| 7 Tailscale | Memanggil tailscale login setelah persetujuan. Ikuti autentikasi vendor di browser. Pastikan jalur konsol cadangan tersedia dan cek kembali SSH serta rute. |
| 8 Shinobi dan database | Panduan menuju installer dan panel resmi. Akun tetap dikelola di Shinobi dan oleh administrator database. Wizard tidak mengubah installer atau menyimpan sandi database. |

Wizard membuat /etc/all-ai berizin 0700 dan file lokal root 0600. Nilai lokal disimpan sebagai teks yang hanya dapat dibaca root, bukan dienkripsi saat tersimpan. File symlink, file dengan beberapa hard link, format yang tidak dikenal atau izin longgar harus diperiksa pemilik terlebih dahulu. Jangan gunakan folder ini untuk file publik.

Jika unit terkait aktif, wizard menawarkan restart hanya pada unit tersebut. Tunda bila unduhan atau koneksi sedang digunakan. Perubahan berlaku saat unit mulai ulang. Jika login gagal, gunakan ID transaksi untuk memulihkan file lalu muat ulang unit terkait. Backup privat di /var/backups/all-ai dapat berisi nilai lama. Rollback file tidak bisa mengembalikan token yang sudah dicabut penyedia, akun Samba atau sesi Tailscale. Rotasi token di penyedia lalu masukkan token baru di wizard.

## Aktivasi bot dan downloader

* Setelah `--apply telegram`, jalankan `sudo systemctl enable --now ai-monitor`. Uji /status melalui chat pribadi pemilik dan pastikan akun lain diabaikan. Pastikan bot lama sudah berhenti. Untuk migrasi gunakan --install telegram.
* Sebelum `--apply downloader`, pastikan /mnt/External/Downloads/IDM tersedia pada USB atau mount jaringan dan dapat ditulis oleh akun yang dipilih. Gunakan akun khusus tanpa sudo, jangan beri pengguna lain hak menulis di direktori tersebut.
* Setelah apply, uji `ai-download check` sebagai USER lalu `sudo systemctl enable --now ai-aria2`. Pakai `ai-download file URL`, `ai-download video URL`, `ai-download mp3 URL` atau `ai-download m4a URL`. Untuk konfigurasi manual dari komputer LAN, buka `http://IP_LAN:6880/`. Pada AriaNg Settings → RPC, isi RPC Address dengan IP STB, **kolom port aktual 6880** (bukan sekadar Alias), interface `jsonrpc`, protocol Http, method POST, dan Request Headers kosong. Secret Token hanya nilai setelah `rpc-secret=` (tanpa awalan tersebut). Simpan/refresh halaman dan pastikan status Connected. Alias hanya nama tampilan. Port backend 6800 tetap lokal. Respons `Unauthorized` pada tes JSON-RPC tanpa token menunjukkan proxy mencapai backend, bukan autentikasi berhasil. Gunakan LAN tepercaya; HTTP tidak mengenkripsi token. Jangan membuka port ini ke internet atau membagikan token. Lindungi profil browser. Ambang ruang diperiksa saat mulai, bukan kuota berkelanjutan. Pantau kapasitas disk eksternal dan versi yt-dlp.

## Vendor dan Shinobi

Untuk sumber APT yang belum tersedia, pilih nama vendor yang diperlukan. Jika sudah dikonfigurasi, lewati dua baris pertama. Sistem memeriksa kunci berdasarkan SHA-256 sebelum menulis sumber per vendor. Bila kunci berubah, verifikasi penerbit sebelum memperbarui kode.

```bash
sudo bash ALL-AI --dry-run --sources speedtest cloudflared tailscale
sudo bash ALL-AI --apply --sources speedtest cloudflared tailscale
sudo bash ALL-AI --install speedtest cloudflared shinobi tailscale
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
