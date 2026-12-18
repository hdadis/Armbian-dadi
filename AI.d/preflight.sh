#!/bin/bash
# Also usable from local media before cloning. Never change IP addresses or routes.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
resolve() { timeout 8 getent ahostsv4 github.com >/dev/null; }
network_ready() {
    ip -4 route get 8.8.8.8 >/dev/null || { echo 'Rute internet tidak tersedia'; return 1; }
    if ! resolve; then
        sleep 3
        if ! resolve; then repair_dns; fi
    fi
    timedatectl set-timezone Asia/Jakarta
    if [[ $(timedatectl show -p NTP --value) != yes ]]; then
        timedatectl set-ntp true
    fi
    for ((i=0; i<45; i++)); do
        if [[ $(timedatectl show -p NTPSynchronized --value) == yes ]]; then
            echo 'DNS dan waktu siap'
            return
        fi
        sleep 2
    done
    echo 'NTP belum sinkron, periksa koneksi dan layanan waktu. APT dibatalkan.' >&2
    return 1
}
repair_dns() (
    set -e
    file=/etc/resolv.conf
    if [[ -s $file ]]; then
        # Never redirect a managed resolver or an existing local DNS policy.
        if [[ -L $file ]] || grep -Eq '^[[:space:]]*nameserver[[:space:]]+(127\.|::1|10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' "$file" ||
           systemctl is-active --quiet AdGuardHome || systemctl is-active --quiet unbound; then
            echo 'DNS terkonfigurasi gagal. Periksa resolver utama. Konfigurasi dipertahankan.' >&2
            return 1
        fi
    fi
    [[ ! -e $file || ( -f $file && ! -L $file ) ]] || return 1
    tmp=$(mktemp -d /etc/.all-ai-dns.XXXXXXXX)
    echo "Cadangan DNS: $tmp"
    if [[ -e $file || -L $file ]]; then cp -aP "$file" "$tmp/before"; fi
    if [[ -s $file ]]; then
        # Keep a working primary first when the link recovers.
        awk '$1!="nameserver" || ($2!="8.8.8.8" && ++n<=2)' "$file" > "$tmp/new"
    fi
    printf 'nameserver 8.8.8.8\n' >> "$tmp/new"
    chmod 644 "$tmp/new"
    mv -T "$tmp/new" "$file"
    if ! resolve; then
        if [[ -e $tmp/before || -L $tmp/before ]]; then
            mv -T "$tmp/before" "$file"
        else
            rm -f "$file"
        fi
        echo 'DNS cadangan gagal, konfigurasi dipulihkan' >&2
        return 1
    fi
)
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    [[ $EUID -eq 0 ]] || exit 1
    network_ready
    if [[ ${1:-} == --fresh ]]; then
        [[ ${2:-} =~ ^[0-9a-f]{40}$ ]] || { echo "Masukkan SHA lengkap"; exit 1; }
        [[ ! -e Armbian-dadi ]] || { echo "Direktori sudah ada"; exit 1; }
        apt-get -o APT::Update::Error-Mode=any update
        apt-get install --no-remove --no-upgrade -y git ca-certificates
        git clone --single-branch --branch ai/armbian-optimization https://github.com/hdadis/Armbian-dadi.git
        cd Armbian-dadi
        git merge-base --is-ancestor "$2" origin/ai/armbian-optimization
        git checkout --detach "$2"
        exec bash ALL-AI --install --independent-tailscale
    fi
fi
