#!/bin/bash
set -euo pipefail
if (( EUID )); then exec sudo bash "$(realpath "$0")"; fi
file=/etc/network/interfaces
if [[ -L $file || ( -e $file && ! -f $file ) ]]; then
  echo "Periksa jalur $file" >&2
  exit 1
fi
mkdir -p /etc/network
tmp=$(mktemp /etc/network/.interfaces.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp" <<'NETWORK'
# Network is managed by Network manager
auto eth0
iface eth0 inet static

hwaddress ether 74:51:BA:0F:2E:E1
iface lo inet loopback
NETWORK
chmod 644 "$tmp"
if [[ -f $file ]] && cmp -s "$tmp" "$file"; then
  echo "Isi sudah sama."
  exit 0
fi
if [[ -f $file ]]; then
  backup=$(mktemp /etc/network/interfaces.bak.XXXXXXXX)
  cp -p -- "$file" "$backup"
  echo "Cadangan: $backup"
fi
mv -fT -- "$tmp" "$file"
cat "$file"
echo "Jaringan tidak di-restart. IP statis belum ditulis di file ini."
