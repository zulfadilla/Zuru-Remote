#!/usr/bin/env python3
"""RemotePC - kawal PC dari jauh melalui pelayar web.

Jalankan pada PC yang mahu dikawal:  python server.py
Kemudian buka alamat yang dipaparkan dari telefon / komputer riba lain dan log masuk dengan kata laluan.
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import os
import platform
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import webbrowser
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import WSMsgType, web

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
BASE = Path(__file__).parent
CONFIG_DIR = Path.home() / ".remote-pc"
COOKIE = "rpc_session"
SESSION_TTL = 12 * 3600

if IS_WIN:  # supaya koordinat mss & pyautogui sama (piksel fizikal)
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

try:
    import types
    # pyautogui -> mouseinfo memanggil sys.exit() jika tkinter tiada; kita tidak perlukan MouseInfo.
    sys.modules.setdefault("mouseinfo", types.ModuleType("mouseinfo"))
    import pyautogui
    pyautogui.PAUSE = 0
    pyautogui.FAILSAFE = False
    pyautogui.MINIMUM_DURATION = 0
    INPUT_OK = True
except Exception as e:  # tiada paparan / kebenaran
    pyautogui = None
    INPUT_OK = False
    print(f"[!] Kawalan input tidak tersedia: {e}")

import mss
from PIL import Image

try:
    import psutil
except Exception:
    psutil = None
try:
    import pyperclip
except Exception:
    pyperclip = None
try:
    import qrcode
except Exception:
    qrcode = None

ARGS = None
PASS_HASH = b""
PASSWORD = ""
SESSIONS: dict[str, float] = {}
FAILS: dict[str, tuple[int, float]] = {}
INPUT_POOL = ThreadPoolExecutor(1)

KEYMAP = {
    "Control": "ctrl", "Shift": "shift", "Alt": "alt", "AltGraph": "alt",
    "Meta": "command" if IS_MAC else "winleft",
    "ArrowUp": "up", "ArrowDown": "down", "ArrowLeft": "left", "ArrowRight": "right",
    "Enter": "enter", "Backspace": "backspace", "Delete": "delete", "Escape": "esc",
    "Tab": "tab", " ": "space", "Home": "home", "End": "end", "PageUp": "pageup",
    "PageDown": "pagedown", "Insert": "insert", "CapsLock": "capslock",
    **{f"F{i}": f"f{i}" for i in range(1, 13)},
}
MODKEYS = {"ctrl", "shift", "alt", "winleft", "command"}


# ------------------------------------------------------------------ capture
class Grabber:
    """Satu thread khas bagi setiap klien (mss tidak thread-safe pada semua OS)."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(1)
        self._sct = None

    def _sct_get(self):
        if self._sct is None:
            self._sct = mss.mss()
        return self._sct

    def monitors(self):
        return [dict(m) for m in self._sct_get().monitors[1:]]

    def frame(self, monitor: int, scale: float, quality: int):
        import io
        sct = self._sct_get()
        mons = sct.monitors
        mon = mons[monitor] if 1 <= monitor < len(mons) else mons[1]
        shot = sct.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        if scale < 1:
            img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.BILINEAR)
        raw = img.tobytes()
        digest = zlib.adler32(raw)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        geom = {"left": mon["left"], "top": mon["top"], "width": mon["width"], "height": mon["height"]}
        return geom, buf.getvalue(), digest


class Client:
    def __init__(self):
        self.monitor = 1
        self.fps = 10
        self.quality = 60
        self.scale = 1.0
        self.geom = None
        self.force = True
        self.held: set[str] = set()


# ------------------------------------------------------------------ input
def _scroll_amount(notches: int) -> int:
    return notches * 120 if IS_WIN else notches


def _pos(c: Client, x: float, y: float):
    x = min(max(float(x), 0.0), 1.0)
    y = min(max(float(y), 0.0), 1.0)
    g = c.geom
    if not g:
        w, h = pyautogui.size()
        return int(x * (w - 1)), int(y * (h - 1))
    return int(g["left"] + x * (g["width"] - 1)), int(g["top"] + y * (g["height"] - 1))


def _paste(text: str):
    if pyperclip is None:
        return
    pyperclip.copy(text)
    pyautogui.hotkey("command" if IS_MAC else "ctrl", "v")


def do_input(c: Client, d: dict):
    t = d.get("t")
    if t == "move":
        pyautogui.moveTo(*_pos(c, d["x"], d["y"]), _pause=False)
    elif t in ("down", "up"):
        x, y = _pos(c, d["x"], d["y"])
        btn = d.get("b", "left")
        if btn not in ("left", "right", "middle"):
            return
        pyautogui.moveTo(x, y, _pause=False)
        (pyautogui.mouseDown if t == "down" else pyautogui.mouseUp)(button=btn, _pause=False)
    elif t == "click":
        x, y = _pos(c, d["x"], d["y"])
        btn = d.get("b", "left")
        if btn in ("left", "right", "middle"):
            pyautogui.click(x, y, clicks=int(d.get("n", 1)), button=btn, _pause=False)
    elif t == "scroll":
        n = int(d.get("dy", 0))
        if n:
            pyautogui.scroll(_scroll_amount(n), _pause=False)
        h = int(d.get("dx", 0))
        if h:
            try:
                pyautogui.hscroll(_scroll_amount(h), _pause=False)
            except Exception:
                pass
    elif t == "key":
        k = str(d.get("k", ""))
        down = bool(d.get("down"))
        name = KEYMAP.get(k)
        if name:
            if down:
                c.held.add(name)
                pyautogui.keyDown(name, _pause=False)
            else:
                c.held.discard(name)
                pyautogui.keyUp(name, _pause=False)
        elif len(k) == 1 and down:
            if c.held & {"ctrl", "alt", "winleft", "command"}:
                pyautogui.press(k.lower(), _pause=False)
            elif k.isascii():
                pyautogui.write(k, interval=0)
            else:
                _paste(k)
    elif t == "hotkey":
        keys = [KEYMAP.get(k, k.lower()) for k in d.get("keys", [])][:5]
        if keys:
            pyautogui.hotkey(*keys, interval=0.02)
    elif t == "text":
        s = str(d.get("s", ""))[:5000]
        if not s:
            return
        if s.isascii() and s.isprintable():
            pyautogui.write(s, interval=0)
        else:
            _paste(s)


def release_all(c: Client):
    if not INPUT_OK:
        return
    for k in list(c.held):
        try:
            pyautogui.keyUp(k, _pause=False)
        except Exception:
            pass
    c.held.clear()


# ------------------------------------------------------------------ auth
def valid_session(request) -> bool:
    tok = request.cookies.get(COOKIE)
    exp = SESSIONS.get(tok or "")
    if not exp:
        return False
    if exp < time.time():
        SESSIONS.pop(tok, None)
        return False
    return True


PROXY_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP", "X-Forwarded-Host")


def is_local(request: web.Request) -> bool:
    """Benar hanya jika sambungan terus dari PC ini (bukan melalui terowong/proksi)."""
    host = request.headers.get("Host", "").rsplit(":", 1)[0].strip("[]")
    if host not in ("localhost", "127.0.0.1", "::1"):
        return False
    if any(h in request.headers for h in PROXY_HEADERS):
        return False
    return request.remote in ("127.0.0.1", "::1")


@web.middleware
async def guard(request: web.Request, handler):
    # Tolak permintaan merentas-origin (CSRF / cross-site websocket hijacking)
    origin = request.headers.get("Origin")
    if origin and (request.method != "GET" or request.path == "/ws"):
        if origin.split("://", 1)[-1] != request.headers.get("Host", ""):
            return web.json_response({"error": "bad origin"}, status=403)
    if request.path.startswith("/setup") or request.path.startswith("/api/setup"):
        if not is_local(request):
            return web.json_response({"error": "Halaman ini hanya boleh dibuka pada PC ini (localhost)."}, status=403)
        return await handler(request)
    if request.path in ("/", "/login") or request.path.startswith("/static/"):
        return await handler(request)
    if not valid_session(request):
        return web.json_response({"error": "unauthorized"}, status=401)
    return await handler(request)


async def login(request: web.Request):
    ip = request.remote or "?"
    now = time.time()
    count, lock = FAILS.get(ip, (0, 0.0))
    if lock > now:
        return web.json_response({"error": f"Terlalu banyak cubaan. Tunggu {int(lock - now)} saat."}, status=429)
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "bad request"}, status=400)
    pw = str(data.get("password", "")).encode()
    if not hmac.compare_digest(hashlib.sha256(pw).digest(), PASS_HASH):
        count += 1
        FAILS[ip] = (count, now + min(300, 15 * 2 ** (count - 5)) if count >= 5 else 0.0)
        await asyncio.sleep(1)
        return web.json_response({"error": "Kata laluan salah"}, status=401)
    FAILS.pop(ip, None)
    tok = secrets.token_urlsafe(32)
    SESSIONS[tok] = now + SESSION_TTL
    secure = bool(ARGS.cert) or request.headers.get("X-Forwarded-Proto") == "https"
    resp = web.json_response({"ok": True})
    resp.set_cookie(COOKIE, tok, httponly=True, samesite="Strict", secure=secure, max_age=SESSION_TTL)
    return resp


async def logout(request: web.Request):
    SESSIONS.pop(request.cookies.get(COOKIE, ""), None)
    resp = web.json_response({"ok": True})
    resp.del_cookie(COOKIE)
    return resp


# ------------------------------------------------------------------ websocket
async def stream(ws: web.WebSocketResponse, c: Client, g: Grabber):
    loop = asyncio.get_running_loop()
    last = None
    sent_geom = None
    while not ws.closed:
        t0 = time.monotonic()
        try:
            geom, jpeg, digest = await loop.run_in_executor(g.pool, g.frame, c.monitor, c.scale, c.quality)
        except Exception as e:
            await ws.send_json({"t": "error", "msg": f"tangkapan skrin gagal: {e}"})
            await asyncio.sleep(2)
            continue
        c.geom = geom
        if geom != sent_geom:
            await ws.send_json({"t": "meta", **geom})
            sent_geom = geom
        if c.force or digest != last:
            await ws.send_bytes(jpeg)
            last = digest
            c.force = False
        await asyncio.sleep(max(0.0, 1.0 / c.fps - (time.monotonic() - t0)))


async def ws_handler(request: web.Request):
    ws = web.WebSocketResponse(max_msg_size=1 << 20, heartbeat=20)
    await ws.prepare(request)
    loop = asyncio.get_running_loop()
    c = Client()
    g = Grabber()
    try:
        mons = await loop.run_in_executor(g.pool, g.monitors)
    except Exception as e:
        await ws.send_json({"t": "error", "msg": f"Tidak dapat menangkap skrin: {e}"})
        await ws.close()
        return ws
    await ws.send_json({
        "t": "hello", "monitors": len(mons), "view_only": ARGS.view_only or not INPUT_OK,
        "os": platform.system(), "host": socket.gethostname(),
        "features": {"shell": not ARGS.no_shell, "files": not ARGS.no_files, "power": not ARGS.no_power},
    })
    task = asyncio.create_task(stream(ws, c, g))
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                d = json.loads(msg.data)
            except ValueError:
                continue
            if d.get("t") == "cfg":
                c.fps = min(max(int(d.get("fps", c.fps)), 1), 30)
                c.quality = min(max(int(d.get("quality", c.quality)), 10), 95)
                c.scale = min(max(float(d.get("scale", c.scale)), 0.25), 1.0)
                c.monitor = int(d.get("monitor", c.monitor))
                c.force = True
            elif INPUT_OK and not ARGS.view_only:
                try:
                    await loop.run_in_executor(INPUT_POOL, do_input, c, d)
                except Exception as e:
                    print("input error:", e)
    finally:
        task.cancel()
        await loop.run_in_executor(INPUT_POOL, release_all, c)
        g.pool.shutdown(wait=False)
    return ws


# ------------------------------------------------------------------ REST
def fmt_uptime(sec):
    d, r = divmod(int(sec), 86400)
    h, r = divmod(r, 3600)
    return f"{d}h {h}j {r // 60}m"


async def info(request: web.Request):
    d = {"host": socket.gethostname(), "os": f"{platform.system()} {platform.release()}",
         "python": platform.python_version(), "user": os.environ.get("USER") or os.environ.get("USERNAME", "")}
    if psutil:
        vm = psutil.virtual_memory()
        du = shutil.disk_usage(Path.home().anchor or "/")
        d.update({
            "cpu": psutil.cpu_percent(interval=0.2), "cores": psutil.cpu_count(),
            "ram": {"used": vm.used, "total": vm.total, "pct": vm.percent},
            "disk": {"used": du.used, "total": du.total},
            "uptime": fmt_uptime(time.time() - psutil.boot_time()),
        })
        try:
            b = psutil.sensors_battery()
            if b:
                d["battery"] = {"pct": round(b.percent), "plugged": b.power_plugged}
        except Exception:
            pass
    return web.json_response(d)


async def run_cmd(request: web.Request):
    if ARGS.no_shell:
        return web.json_response({"error": "shell dilumpuhkan"}, status=403)
    data = await request.json()
    cmd = str(data.get("cmd", "")).strip()
    cwd = Path(str(data.get("cwd") or Path.home())).expanduser()
    if not cwd.is_dir():
        cwd = Path.home()
    if cmd.startswith("cd ") or cmd == "cd":
        target = (cwd / (cmd[3:].strip().strip('"') or "~")).expanduser()
        target = target.resolve()
        if target.is_dir():
            return web.json_response({"out": "", "code": 0, "cwd": str(target)})
        return web.json_response({"out": "folder tidak dijumpai\n", "code": 1, "cwd": str(cwd)})
    proc = await asyncio.create_subprocess_shell(
        cmd, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
        timeout = False
    except asyncio.TimeoutError:
        proc.kill()
        out, timeout = b"", True
    text = out.decode(errors="replace")[-20000:]
    if timeout:
        text += "\n[dihentikan: melebihi 30 saat]"
    return web.json_response({"out": text, "code": proc.returncode, "cwd": str(cwd)})


def _files_root() -> Path | None:
    return Path(ARGS.files_root).resolve() if ARGS.files_root else None


def _safe(path: str) -> Path:
    p = Path(path or str(Path.home())).expanduser().resolve()
    root = _files_root()
    if root and not (p == root or root in p.parents):
        raise web.HTTPForbidden(text="di luar folder yang dibenarkan")
    return p


async def files_list(request: web.Request):
    if ARGS.no_files:
        raise web.HTTPForbidden(text="pengurus fail dilumpuhkan")
    p = _safe(request.query.get("path", ""))
    if not p.is_dir():
        raise web.HTTPNotFound(text="bukan folder")
    entries = []
    try:
        for e in os.scandir(p):
            try:
                st = e.stat()
                entries.append({"name": e.name, "dir": e.is_dir(), "size": st.st_size, "mtime": st.st_mtime})
            except OSError:
                pass
    except PermissionError:
        raise web.HTTPForbidden(text="akses ditolak")
    entries.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    parent = str(p.parent) if p.parent != p else None
    root = _files_root()
    if root and (p == root):
        parent = None
    return web.json_response({"path": str(p), "parent": parent, "entries": entries[:3000]})


async def files_download(request: web.Request):
    if ARGS.no_files:
        raise web.HTTPForbidden(text="pengurus fail dilumpuhkan")
    p = _safe(request.query.get("path", ""))
    if not p.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(p, headers={"Content-Disposition": f'attachment; filename="{p.name}"'})


async def files_upload(request: web.Request):
    if ARGS.no_files:
        raise web.HTTPForbidden(text="pengurus fail dilumpuhkan")
    dest = _safe(request.query.get("path", ""))
    if not dest.is_dir():
        raise web.HTTPNotFound(text="bukan folder")
    reader = await request.multipart()
    saved = []
    async for part in reader:
        if part.filename:
            name = Path(part.filename).name
            target = dest / name
            with open(target, "wb") as f:
                while chunk := await part.read_chunk(1 << 20):
                    f.write(chunk)
            saved.append(name)
    return web.json_response({"saved": saved})


POWER_CMDS = {
    "win": {"lock": "rundll32.exe user32.dll,LockWorkStation", "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
            "logoff": "shutdown /l", "restart": "shutdown /r /t 5", "shutdown": "shutdown /s /t 5"},
    "mac": {"lock": "pmset displaysleepnow", "sleep": "pmset sleepnow", "logoff": "osascript -e 'tell app \"System Events\" to log out'",
            "restart": "osascript -e 'tell app \"System Events\" to restart'", "shutdown": "osascript -e 'tell app \"System Events\" to shut down'"},
    "linux": {"lock": "loginctl lock-session", "sleep": "systemctl suspend", "logoff": "loginctl terminate-user $USER",
              "restart": "systemctl reboot", "shutdown": "systemctl poweroff"},
}


async def power(request: web.Request):
    if ARGS.no_power:
        return web.json_response({"error": "kawalan kuasa dilumpuhkan"}, status=403)
    action = (await request.json()).get("action")
    table = POWER_CMDS["win" if IS_WIN else "mac" if IS_MAC else "linux"]
    if action not in table:
        return web.json_response({"error": "tindakan tidak dikenali"}, status=400)
    subprocess.Popen(table[action], shell=True)
    return web.json_response({"ok": True})


def addresses():
    """Senarai alamat PC ini: [{label, ip}]."""
    out = []
    if psutil:
        try:
            for name, addrs in psutil.net_if_addrs().items():
                for a in addrs:
                    if a.family != socket.AF_INET:
                        continue
                    ip = a.address
                    if ip.startswith(("127.", "169.254.")):
                        continue
                    ts = ip.startswith("100.") and 64 <= int(ip.split(".")[1]) <= 127
                    out.append({"label": "Tailscale (dari luar rumah)" if ts else f"WiFi / LAN ({name})", "ip": ip, "ts": ts})
        except Exception:
            pass
    if not out:
        out = [{"label": "WiFi / LAN", "ip": ip, "ts": False} for ip in lan_ips() if ip != "127.0.0.1"]
    out.sort(key=lambda a: a["ts"])
    return out


def base_scheme():
    return "https" if ARGS.cert else "http"


async def setup_page(request: web.Request):
    return web.FileResponse(BASE / "static" / "setup.html")


async def setup_state(request: web.Request):
    sch = base_scheme()
    addrs = [{"label": a["label"], "url": f"{sch}://{a['ip']}:{ARGS.port}"} for a in addresses()]
    return web.json_response({
        "addrs": addrs, "local": f"{sch}://localhost:{ARGS.port}", "password": PASSWORD,
        "https": sch == "https", "qr": qrcode is not None, "input_ok": INPUT_OK,
        "options": {"view_only": ARGS.view_only, "shell": not ARGS.no_shell, "files": not ARGS.no_files, "power": not ARGS.no_power},
    })


async def setup_options(request: web.Request):
    d = await request.json()
    ARGS.view_only = bool(d.get("view_only"))
    ARGS.no_shell = not d.get("shell", True)
    ARGS.no_files = not d.get("files", True)
    ARGS.no_power = not d.get("power", True)
    return web.json_response({"ok": True})


async def setup_password(request: web.Request):
    global PASSWORD, PASS_HASH
    PASSWORD = secrets.token_urlsafe(9)
    PASS_HASH = hashlib.sha256(PASSWORD.encode()).digest()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    f = CONFIG_DIR / "password"
    f.write_text(PASSWORD)
    try:
        f.chmod(0o600)
    except Exception:
        pass
    SESSIONS.clear()  # semua peranti yang sedang log masuk akan terkeluar
    return web.json_response({"password": PASSWORD})


async def setup_qr(request: web.Request):
    if qrcode is None:
        raise web.HTTPNotFound()
    text = request.query.get("text", "")[:300]
    q = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(text)
    q.make(fit=True)
    m = q.get_matrix()
    n = len(m)
    rects = "".join(f'<rect x="{x}" y="{y}" width="1" height="1"/>' for y, row in enumerate(m) for x, v in enumerate(row) if v)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
           f'<rect width="{n}" height="{n}" fill="#fff"/><g fill="#000">{rects}</g></svg>')
    return web.Response(text=svg, content_type="image/svg+xml")


async def setup_stop(request: web.Request):
    asyncio.get_running_loop().call_later(0.5, os._exit, 0)
    return web.json_response({"ok": True})


async def index(request: web.Request):
    return web.FileResponse(BASE / "static" / "index.html")


def make_app():
    app = web.Application(middlewares=[guard], client_max_size=1 << 20)
    app.add_routes([
        web.get("/", index), web.get("/setup", setup_page), web.get("/api/setup/state", setup_state),
        web.post("/api/setup/options", setup_options), web.post("/api/setup/password", setup_password),
        web.get("/api/setup/qr", setup_qr), web.post("/api/setup/stop", setup_stop), web.post("/login", login), web.post("/logout", logout),
        web.get("/ws", ws_handler), web.get("/api/info", info), web.post("/api/exec", run_cmd),
        web.get("/api/files", files_list), web.get("/api/files/download", files_download),
        web.post("/api/files/upload", files_upload), web.post("/api/power", power),
        web.static("/static", BASE / "static"),
    ])
    return app


# ------------------------------------------------------------------ main
def load_password(cli_pw):
    pw = cli_pw or os.environ.get("REMOTE_PC_PASSWORD")
    if pw:
        return pw, False
    f = CONFIG_DIR / "password"
    if f.exists():
        return f.read_text().strip(), False
    pw = secrets.token_urlsafe(9)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(pw)
    try:
        f.chmod(0o600)
    except Exception:
        pass
    return pw, True


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    return sorted(ips) or ["127.0.0.1"]


def main():
    global ARGS, PASS_HASH, PASSWORD
    ap = argparse.ArgumentParser(description="RemotePC - kawalan jauh PC melalui pelayar web")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--password", help="kata laluan log masuk (lalai: dijana automatik & disimpan di ~/.remote-pc/password)")
    ap.add_argument("--cert"), ap.add_argument("--key")
    ap.add_argument("--view-only", action="store_true", help="lihat skrin sahaja, tanpa tetikus/papan kekunci")
    ap.add_argument("--no-shell", action="store_true")
    ap.add_argument("--no-files", action="store_true")
    ap.add_argument("--no-power", action="store_true")
    ap.add_argument("--no-browser", action="store_true", help="jangan buka halaman Persediaan secara automatik")
    ap.add_argument("--files-root", help="hadkan pengurus fail kepada folder ini (lalai: seluruh cakera)")
    ARGS = ap.parse_args()
    pw, fresh = load_password(ARGS.password)
    PASSWORD = pw
    PASS_HASH = hashlib.sha256(pw.encode()).digest()

    ssl_ctx = None
    scheme = "http"
    if ARGS.cert and ARGS.key:
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.load_cert_chain(ARGS.cert, ARGS.key)
        scheme = "https"

    print("\n=== RemotePC ===")
    for a in addresses() or [{"ip": ip} for ip in lan_ips()]:
        print(f"Buka dari peranti lain    : {scheme}://{a['ip']}:{ARGS.port}")
    print(f"Kata laluan              : {pw}" + ("  (baru dijana, disimpan di ~/.remote-pc/password)" if fresh else ""))
    if scheme == "http":
        print("[!] HTTP tanpa penyulitan: guna dalam rangkaian sendiri / VPN (Tailscale) atau beri --cert/--key.")
    if ARGS.view_only:
        print("Mod: LIHAT SAHAJA")
    print(f"Halaman Persediaan (kod QR)  : {scheme}://localhost:{ARGS.port}/setup")
    print("JANGAN tutup tetingkap ini selagi mahu kawal PC. Tekan Ctrl+C untuk berhenti.\n")
    if not ARGS.no_browser:
        threading.Timer(1.5, webbrowser.open, [f"{scheme}://localhost:{ARGS.port}/setup"]).start()
    web.run_app(make_app(), host=ARGS.host, port=ARGS.port, ssl_context=ssl_ctx, print=None)


if __name__ == "__main__":
    main()
