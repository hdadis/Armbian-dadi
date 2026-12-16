# Audit dan hasil pengujian

Basis 3d1a37bd3a90d7518e0e8a7e648da30fbbb9fb9c. Lingkup tinjauan manual adalah rantai ALL serta alternatif relevan. Pemeriksaan sintaks juga mencakup berkas lain di root. Tidak ada installer asli yang dijalankan. Hanya ALL-AI dan direktori baru AI.d masuk diff. Aplikasi lama, termasuk LibreOffice, tidak dijadwalkan untuk dihapus.

## Temuan dan perubahan

| Area | Temuan pada jalur lama | Implementasi dan batas |
|---|---|---|
| ALL, Drive, Samba2 | Skrip main dieksekusi langsung. Drive memakai sda1 dan UUID tetap, Samba2 memilih USB pertama dan menerapkan 777 rekursif. | Pemilihan eksplisit, alias perangkat dan konflik target diperiksa. Share tambahan memerlukan mount dan akun valid. Tidak memperbaiki permission lama secara otomatis. |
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

## REFRESH adaptif dan kompatibilitas Jammy ARM64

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

32 tes dalam test_deploy.py lulus. Urutan instalasi diuji dengan modul dan systemd tiruan. Cakupan mencakup migrasi bot, rollback saat gagal, paket audio, rute aktif, SSHFS, lima menu, penolakan perintah lama dan argumen bebas, tombol kedaluwarsa atau dipakai ulang, pembatasan pemilik, konflik polling, komunikasi berkas dengan worker, pemanggilan dua layanan secara terpisah dan kunci bersama REFRESH. Verifikasi ai-actions.path, ai-actions.service, ai-refresh.service dan ai-refresh.timer dengan systemd-analyze mode user berhasil.

### Revisi Telegram

* Bot tidak memakai renderer Denah, OSM, Gemini, shell bebas, thread gambar atau pemantauan perangkat latar belakang. Hanya peringatan REFRESH opsional yang dibaca berkala. Status dan daftar perangkat dihitung saat diminta. Perintah IP publik masih perlu akses jaringan ke ipwho.is.
* Pada revisi Telegram eeeb368 sebelum penambahan logrotate dan iproute2 untuk REFRESH, simulasi paket pada indeks dan kondisi awal yang sama turun dari 683 menjadi 594 paket untuk profil lengkap. Untuk REFRESH dan Telegram saja, APT merencanakan 45 paket termasuk dependensi dan tidak memasukkan Matplotlib, Pillow, font DejaVu, MOCP, FFmpeg maupun LibreOffice. Profil lengkap masih menarik Pillow dan font melalui aplikasi lain. Tidak ada paket yang dihapus. Angka ini tidak mengukur RAM atau CPU.
* Simulasi migrasi terpisah memakai keluaran installer c23b3ea dan berkas tiruan. Dua file Denah yang dikenali masuk rencana pensiun, pengulangan tidak menjadwalkan penulisan ulang. Tes rollback menggunakan direktori sementara. Uji PATH menjalankan bantuan dan penolakan argumen dari direktori / pada salinan sementara. Pemanggilan biasa dan --dry-run juga diperiksa dengan mengganti exec dalam shell uji. Eksekusi REFRESH diuji dengan fungsi pemeriksaan tiruan tanpa pemeliharaan sistem host.
* Uji fisik yang masih diperlukan mencakup izin DynamicUser dan LoadCredential, systemd.path, sudo dari akun biasa, reboot, putus-sambung jaringan, bot Telegram nyata, akun kedua, sumber lease aktual, sensor, hasil restart Samba/CUPS, dry-run dan pembersihan dengan data uji serta pengukuran CPU, RAM dan penulisan eMMC selama operasi 24/7. Tidak ada token produksi, restart layanan host atau pengiriman Telegram nyata dalam pengujian ini.

Arsip resmi AdGuard Home ARM64 v1.0.2 dan AriaNg AllInOne 1.3.15 diunduh dan hash-nya dicocokkan dengan metadata rilis. Jalur penyusunan rencana membaca ELF ARM64 serta index.html dari arsip asli tanpa memasang binary ke host. Simulasi APT terbaru mencakup profil PipeWire non-SSHFS dengan status paket awal kosong. Jumlah tersebut bukan kebutuhan tambahan pada STB yang sudah berisi aplikasi.

Perbedaan yang disengaja dijelaskan di README. Bot tidak mengizinkan perintah shell bebas dan tidak menghapus semua unduhan. Perangkat dilihat dari catatan DHCP lokal yang didukung dan cache ARP. Konfigurasi LAN, DHCP, login vendor, izin cetak, SSHFS, rute, kredensial dan penggunaan installer resmi memerlukan keputusan lokal. Tidak ada jaminan kesetaraan runtime sebelum uji hardware. Tidak ada pengukuran stabilitas 24/7 pada tahap pengembangan ini.
