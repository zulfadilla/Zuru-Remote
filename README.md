# RemotePC

Kawal PC dari jauh melalui pelayar web (telefon / komputer riba lain). Ejen Python dijalankan pada PC sasaran; tiada apa-apa perlu dipasang di sebelah pengawal.

**Ciri:** skrin langsung (berbilang monitor, laras kualiti/FPS) · tetikus & papan kekunci · sentuhan telefon (ketik = klik, tekan lama = klik kanan, 2 jari = skrol, mod Seret) · pintasan (Alt+Tab, Win, Ctrl+C …) · hantar teks/papan keratan · terminal · pengurus fail (muat turun/muat naik) · maklumat sistem · kunci/tidur/mula semula/matikan.

## Cara paling mudah (untuk pemula)

1. Pasang **Python 3** ([python.org/downloads](https://www.python.org/downloads/)). Di Windows, **tick "Add python.exe to PATH"**.
2. Muat turun repo ini (butang hijau **Code → Download ZIP**) dan extract.
3. **Klik dua kali**:
   - Windows: `Mula.bat`
   - Mac: `Mula.command` (kali pertama: klik kanan → Open)
   - Linux: `./mula.sh`
4. Pelayar akan terbuka dengan halaman **Persediaan**: imbas **kod QR** dengan telefon (WiFi sama), masukkan **kata laluan** yang dipaparkan — siap.

Halaman Persediaan juga ada togol (lihat sahaja, matikan terminal/fail/kuasa), butang tukar kata laluan dan butang henti server. Halaman ini **hanya boleh dibuka pada PC itu sendiri**.

## Cara manual (untuk yang biasa dengan terminal)

```bash
pip install -r requirements.txt
python server.py
```

Alamat (cth. `http://192.168.1.10:8765`) dan kata laluan akan dipaparkan (dijana secara automatik, disimpan di `~/.remote-pc/password`). Buka alamat itu dari peranti lain dan log masuk.

Pilihan: `--port`, `--password`, `--view-only`, `--no-shell`, `--no-files`, `--no-power`, `--no-browser`, `--files-root FOLDER`, `--cert/--key` (HTTPS).

## Akses dari luar rumah (internet)

Jangan dedahkan port terus ke internet melalui HTTP. Pilih salah satu:

1. **Tailscale** (paling mudah & selamat): pasang pada PC dan telefon, kemudian buka `http://<ip-tailscale-pc>:8765`.
2. **Cloudflare Tunnel / ngrok**: terowong ke `localhost:8765` (HTTPS automatik).
3. **HTTPS sendiri**: `openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 365 -subj /CN=pc` kemudian `python server.py --cert cert.pem --key key.pem`.

## Keselamatan

- Log masuk dengan kata laluan diwajibkan; 5 kali salah → disekat sementara; kuki `HttpOnly` + `SameSite=Strict`; origin disemak (anti CSRF / rampasan WebSocket).
- Aplikasi ini memberi kawalan penuh ke atas PC — guna kata laluan yang panjang dan jalankan hanya pada PC milik sendiri.

## Nota platform

- **Windows / macOS**: boleh terus guna. macOS memerlukan kebenaran *Screen Recording* & *Accessibility* untuk Terminal/Python.
- **Linux**: mesti sesi **X11** (Wayland tidak disokong oleh pyautogui/mss); perlukan `python3-xlib`.
- Tidak boleh menghantar Ctrl+Alt+Del / skrin log masuk Windows (had OS bagi proses pengguna biasa).
