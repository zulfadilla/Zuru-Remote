# RemotePC

Kontrol PC dari jauh lewat browser (HP / laptop lain). Agent Python di PC target, tanpa instal apa pun di sisi pengontrol.

**Fitur:** layar live (multi-monitor, atur kualitas/FPS) · mouse & keyboard · sentuhan HP (tap = klik, tahan = klik kanan, 2 jari = scroll, mode Drag) · tombol pintas (Alt+Tab, Win, Ctrl+C …) · kirim teks/clipboard · terminal · file manager (download/upload) · info sistem · kunci/sleep/restart/shutdown.

## Menjalankan (di PC yang mau dikontrol)

```bash
pip install -r requirements.txt
python server.py
```

Akan tercetak alamat (mis. `http://192.168.1.10:8765`) dan password (dibuat otomatis, disimpan di `~/.remote-pc/password`). Buka alamat itu dari perangkat lain dan login.

Opsi: `--port`, `--password`, `--view-only`, `--no-shell`, `--no-files`, `--no-power`, `--files-root FOLDER`, `--cert/--key` (HTTPS).

## Akses dari luar rumah (internet)

Jangan buka port langsung ke internet lewat HTTP. Pilih salah satu:

1. **Tailscale** (paling mudah & aman): pasang di PC dan HP, buka `http://<ip-tailscale-pc>:8765`.
2. **Cloudflare Tunnel / ngrok**: tunnel ke `localhost:8765` (otomatis HTTPS).
3. **HTTPS sendiri**: `openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 365 -subj /CN=pc` lalu `python server.py --cert cert.pem --key key.pem`.

## Keamanan

- Wajib login password; 5x salah → diblokir sementara; cookie `HttpOnly` + `SameSite=Strict`; origin dicek (anti CSRF/WebSocket hijack).
- Aplikasi ini memberi kendali penuh atas PC — pakai password panjang, dan hanya jalankan di PC milik sendiri.

## Catatan platform

- **Windows / macOS**: jalan langsung. macOS perlu izin *Screen Recording* & *Accessibility* untuk Terminal/Python.
- **Linux**: harus sesi **X11** (Wayland tidak didukung pyautogui/mss); perlu `python3-xlib`.
- Tidak bisa mengirim Ctrl+Alt+Del / layar login Windows (batasan OS untuk proses user biasa).
