"""Web apps: websites opened full screen in Google Chrome (Flatpak) as Steam shortcuts, with controller navigation.

Chrome runs each web app with its own profile (shared by all web apps, so sign-ins are kept) and a DevTools port on
localhost. The injector below attaches to every page of that Chrome, adds the controller script (webapp_nav.js) to
each page load, and turns the script's requests into real key presses (Input.dispatchKeyEvent).
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shlex
import socket
import struct
import subprocess
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

CHROME_ID = "com.google.Chrome"
DEBUG_PORT = 9333
# YouTube's TV interface is only served to TVs and consoles. An old Samsung TV (Tizen 6.5) got the "This device no
# longer fully supports YouTube" notice; the Xbox Series X is a fully supported device.
TV_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Xbox; Xbox Series X) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/114.0.0.0 Safari/537.36 Edg/114.0.0.0"
)
NAV_SCRIPT_PATH = os.path.join(os.path.dirname(__file__), "webapp_nav.js")
PROFILE_NAME = "shattered-home-webapps"
# Chrome's "Can't update Chrome / Reinstall Chrome" bubble: the Flatpak is updated by Discover, not by Chrome, so the
# warning is wrong here. This flag moves the date Chrome counts as outdated far ahead, which keeps the bubble away.
NO_OUTDATED_FLAG = "--simulate-outdated-no-au=Tue, 31 Dec 2099 23:59:59 GMT"
# Touch events on (taps, swipes, pinch zoom) when the Deck's screen sends real touches (see touch.py).
TOUCH_FLAG = "--touch-events=enabled"


def _run(args: list[str], timeout: float = 20) -> tuple[int, str]:
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return done.returncode, (done.stdout or "") + (done.stderr or "")
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)


def chrome_installed() -> bool:
    """Google Chrome from Flathub, installed for this user or system-wide."""
    for scope in ("--user", "--system"):
        code, _ = _run(["flatpak", "info", scope, CHROME_ID], timeout=10)
        if code == 0:
            return True
    return False


def prepare_chrome() -> bool:
    """Let Chrome see controllers (the Flatpak sandbox hides /run/udev, so the Gamepad API finds none otherwise)."""
    code, _ = _run(["flatpak", "override", "--user", "--filesystem=/run/udev:ro", CHROME_ID])
    return code == 0


def profile_dir(home: str) -> str:
    return os.path.join(home, ".var", "app", CHROME_ID, "data", PROFILE_NAME)


def is_web_url(url: str) -> bool:
    try:
        parts = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    return url


def launch(url: str, tv: bool, home: str, kiosk: bool = True) -> dict[str, str]:
    """The shortcut: Flatpak runs Chrome on the web-app profile with the DevTools port; a web app in kiosk mode (no
    tabs or bars), the Browser as Chrome itself (tabs and address bar), maximized."""
    args = [
        "run", CHROME_ID,
        f"--user-data-dir={profile_dir(home)}",
        f"--remote-debugging-port={DEBUG_PORT}",
        "--remote-allow-origins=http://127.0.0.1",
        *(["--kiosk", "--start-fullscreen"] if kiosk else ["--start-maximized"]),
        "--no-first-run", "--noerrdialogs",
        "--disable-session-crashed-bubble", "--disable-infobars", "--hide-crash-restore-bubble",
        "--autoplay-policy=no-user-gesture-required",
        NO_OUTDATED_FLAG,
        TOUCH_FLAG,
    ]
    if tv:
        args.append(f"--user-agent={TV_USER_AGENT}")
    args.append(url)
    return {"exe": "/usr/bin/flatpak", "start_dir": home, "options": " ".join(shlex.quote(a) for a in args)}


def read_shortcuts_vdf(data: bytes) -> list[dict[str, Any]]:
    """The shortcuts in Steam's binary shortcuts.vdf: each entry's string and int fields (keys lower-cased)."""
    pos = 0

    def cstr() -> str:
        nonlocal pos
        end = data.index(b"\x00", pos)
        text = data[pos:end].decode("utf-8", errors="replace")
        pos = end + 1
        return text

    def read_map() -> dict[str, Any]:
        nonlocal pos
        out: dict[str, Any] = {}
        while pos < len(data):
            kind = data[pos]
            pos += 1
            if kind == 0x08:
                return out
            key = cstr().lower()
            if kind == 0x00:
                out[key] = read_map()
            elif kind == 0x01:
                out[key] = cstr()
            elif kind == 0x02:
                out[key] = struct.unpack("<i", data[pos:pos + 4])[0]
                pos += 4
            else:
                raise ValueError(f"unknown field type {kind}")
        return out

    root = read_map()
    shortcuts = root.get("shortcuts", {})
    return [v for v in shortcuts.values() if isinstance(v, dict)] if isinstance(shortcuts, dict) else []


def web_apps_to_update(home: str) -> list[dict[str, Any]]:
    """Web apps made by an older version (a launch flag missing, older TV identity): app ids and their launch line now."""
    out: list[dict[str, Any]] = []
    base = os.path.join(home, ".local", "share", "Steam", "userdata")
    try:
        users = os.listdir(base)
    except OSError:
        return out
    for user in users:
        path = os.path.join(base, user, "config", "shortcuts.vdf")
        try:
            with open(path, "rb") as f:
                entries = read_shortcuts_vdf(f.read())
        except (OSError, ValueError, IndexError, struct.error):
            continue
        for e in entries:
            options = str(e.get("launchoptions", ""))
            appid = e.get("appid")
            if PROFILE_NAME not in options or not isinstance(appid, int):
                continue
            args = shlex.split(options)
            changed = False
            if not any(a.startswith("--simulate-outdated-no-au") for a in args):
                # the flag goes before the address (the last argument)
                args.insert(len(args) - 1 if args and is_web_url(args[-1]) else len(args), NO_OUTDATED_FLAG)
                changed = True
            if TOUCH_FLAG not in args:
                args.insert(len(args) - 1 if args and is_web_url(args[-1]) else len(args), TOUCH_FLAG)
                changed = True
            for i, a in enumerate(args):
                if a.startswith("--user-agent=") and a != f"--user-agent={TV_USER_AGENT}":
                    args[i] = f"--user-agent={TV_USER_AGENT}"
                    changed = True
            if not changed:
                continue
            out.append({"appid": appid & 0xFFFFFFFF, "options": " ".join(shlex.quote(a) for a in args)})
    return out


def web_app_ids(home: str) -> list[int]:
    """The app ids of the web apps (shortcuts that open the web-app Chrome profile)."""
    ids: list[int] = []
    base = os.path.join(home, ".local", "share", "Steam", "userdata")
    try:
        users = os.listdir(base)
    except OSError:
        return ids
    for user in users:
        try:
            with open(os.path.join(base, user, "config", "shortcuts.vdf"), "rb") as f:
                entries = read_shortcuts_vdf(f.read())
        except (OSError, ValueError, IndexError, struct.error):
            continue
        ids += [e["appid"] & 0xFFFFFFFF for e in entries if isinstance(e.get("appid"), int) and PROFILE_NAME in str(e.get("launchoptions", ""))]
    return ids


def site_icon(url: str) -> Optional[str]:
    """The site's icon as base64 PNG (Google's favicon service, 256 px when the site has it), or None."""
    host = urllib.parse.urlparse(url).netloc
    if not host:
        return None
    query = urllib.parse.urlencode({"domain": host, "sz": 256})
    try:
        with urllib.request.urlopen(f"https://www.google.com/s2/favicons?{query}", timeout=8) as response:
            data = response.read(2_000_000)
    except Exception:
        return None
    return base64.b64encode(data).decode("ascii") if data else None


# ---- the injector: Chrome DevTools Protocol over a small WebSocket client ----

KEYS = {
    "ArrowUp": ("ArrowUp", 38), "ArrowDown": ("ArrowDown", 40), "ArrowLeft": ("ArrowLeft", 37),
    "ArrowRight": ("ArrowRight", 39), "Enter": ("Enter", 13), "Escape": ("Escape", 27), "Backspace": ("Backspace", 8),
}


class WebSocket:
    """Just enough of RFC 6455 for DevTools: text frames, masked when sent, unfragmented."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer

    @classmethod
    async def connect(cls, url: str) -> "WebSocket":
        parts = urllib.parse.urlparse(url)
        reader, writer = await asyncio.wait_for(asyncio.open_connection(parts.hostname, parts.port), 5)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {parts.path} HTTP/1.1\r\nHost: {parts.hostname}:{parts.port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
            f"Origin: http://127.0.0.1\r\n\r\n"
        )
        writer.write(request.encode())
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            writer.close()
            raise ConnectionError(head.split(b"\r\n", 1)[0].decode(errors="replace"))
        return cls(reader, writer)

    async def send(self, text: str) -> None:
        data = text.encode()
        mask = os.urandom(4)
        head = bytes([0x81])
        n = len(data)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.writer.write(head + mask + masked)
        await self.writer.drain()

    async def recv(self) -> Optional[str]:
        """The next text message (control frames are answered or skipped); None when the connection closes."""
        message = b""
        while True:
            b1, b2 = await self.reader.readexactly(2)
            opcode, final = b1 & 0x0F, b1 & 0x80
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", await self.reader.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", await self.reader.readexactly(8))[0]
            mask = await self.reader.readexactly(4) if b2 & 0x80 else None
            payload = await self.reader.readexactly(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                return None
            if opcode == 0x9:  # ping
                continue
            if opcode in (0x1, 0x0):
                message += payload
                if final:
                    return message.decode(errors="replace")

    def close(self) -> None:
        try:
            self.writer.close()
        except Exception:
            pass


async def http_json(path: str, port: int = DEBUG_PORT) -> Any:
    reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 2)
    try:
        writer.write(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode())
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1].strip() or 0)
        # Chrome keeps the connection open, so read exactly the body it announced.
        body = await asyncio.wait_for(reader.readexactly(length), 5) if length else b""
    finally:
        writer.close()
    return json.loads(body.decode() or "null")


class Injector:
    """Attaches to each page of the web-app Chrome and keeps the controller script in it."""

    def __init__(self, log: Callable[[str], None], port: int = DEBUG_PORT, script_path: str = NAV_SCRIPT_PATH,
                 on_keyboard: Optional[Callable[[], Any]] = None) -> None:
        self.log, self.port, self.script_path = log, port, script_path
        self.on_keyboard = on_keyboard  # A on a text box: open Steam's on-screen keyboard
        self.attached: dict[str, asyncio.Task] = {}
        self.running = False

    def script(self) -> str:
        with open(self.script_path, encoding="utf-8") as f:
            return f.read()

    async def run(self, every: float = 2.0) -> None:
        self.running = True
        while self.running:
            try:
                targets = await http_json("/json/list", self.port)
            except (OSError, asyncio.TimeoutError, ValueError, IndexError):
                targets = None  # no web app open
            for t in targets or []:
                if t.get("type") != "page" or not t.get("webSocketDebuggerUrl"):
                    continue
                tid = t.get("id")
                task = self.attached.get(tid)
                if task is None or task.done():
                    self.attached[tid] = asyncio.create_task(self.attach(t["webSocketDebuggerUrl"]))
            await asyncio.sleep(every)

    def stop(self) -> None:
        self.running = False
        for task in self.attached.values():
            task.cancel()

    async def attach(self, ws_url: str) -> None:
        try:
            ws = await WebSocket.connect(ws_url)
        except Exception as error:
            self.log(f"web app: could not attach ({error})")
            return
        ids = iter(range(1, 1 << 30))

        async def call(method: str, params: Optional[dict] = None) -> None:
            await ws.send(json.dumps({"id": next(ids), "method": method, "params": params or {}}))

        try:
            source = self.script()
            await call("Runtime.enable")
            await call("Runtime.addBinding", {"name": "__shKey"})
            await call("Page.enable")
            await call("Page.addScriptToEvaluateOnNewDocument", {"source": source})
            await call("Runtime.evaluate", {"expression": source})
            while True:
                text = await ws.recv()
                if text is None:
                    break
                try:
                    msg = json.loads(text)
                except ValueError:
                    continue
                if msg.get("method") == "Runtime.bindingCalled" and msg.get("params", {}).get("name") == "__shKey":
                    if msg["params"].get("payload") == "KEYBOARD":
                        if self.on_keyboard:
                            try:
                                result = self.on_keyboard()
                                if asyncio.iscoroutine(result):
                                    await result
                            except Exception as error:
                                self.log(f"web app: keyboard ({error})")
                        continue
                    key = KEYS.get(msg["params"].get("payload", ""))
                    if key:
                        name, code = key
                        for kind in ("rawKeyDown", "keyUp"):
                            params = {"type": kind, "key": name, "code": name, "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code}
                            if name == "Enter" and kind == "rawKeyDown":
                                await call("Input.dispatchKeyEvent", {**params, "type": "keyDown", "text": "\r"})
                            else:
                                await call("Input.dispatchKeyEvent", params)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            ws.close()
