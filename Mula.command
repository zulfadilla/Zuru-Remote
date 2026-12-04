#!/bin/bash
# Mac: klik dua kali fail ini. Linux: jalankan ./Mula.command
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 belum dipasang. Muat turun di https://www.python.org/downloads/ (Mac) atau: sudo apt install python3 python3-venv (Linux)"
  read -rp "Tekan Enter untuk tutup..."; exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "Menyediakan buat kali pertama, sila tunggu..."
  python3 -m venv .venv || { echo "Gagal mencipta persekitaran Python."; read -rp "Tekan Enter..."; exit 1; }
fi
.venv/bin/python -m pip install -q -r requirements.txt || { echo "Pemasangan gagal. Semak sambungan internet."; read -rp "Tekan Enter..."; exit 1; }
if [ "$(uname)" = "Darwin" ]; then
  echo "Mac: jika diminta, benarkan 'Screen Recording' dan 'Accessibility' untuk Terminal (System Settings > Privacy & Security)."
else
  [ -z "$WAYLAND_DISPLAY" ] || echo "AMARAN: Wayland dikesan. Log keluar dan pilih sesi 'Xorg/X11' supaya kawalan tetikus berfungsi."
fi
.venv/bin/python server.py
read -rp "Tekan Enter untuk tutup..."
