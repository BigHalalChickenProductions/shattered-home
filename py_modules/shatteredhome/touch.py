"""Native touch for web apps: the Deck's screen sends real touches to Chrome instead of a mouse.

In Game Mode, gamescope turns the touchscreen into a mouse for the focused app unless the root window's
STEAM_TOUCH_CLICK_MODE says "passthrough" (Steam sets that for games whose controller layout has the
"Touchscreen Native Support" command). While a web app has the focus (GAMESCOPE_FOCUSED_APP is one of its app ids),
this keeps the mode at passthrough. Steam sets its own mode again when another app gets the focus.

Talks to gamescope's X server (:0) through libX11 with ctypes; does nothing where that is not available.
"""
from __future__ import annotations

import ctypes
import glob
import os
from typing import Callable, Optional

TOUCH_PASSTHROUGH = 4  # gamescope's TouchClickMode: hover 0, left 1, right 2, middle 3, passthrough 4
XA_CARDINAL = 6
PROP_MODE_REPLACE = 0


class _X:
    def __init__(self, display: bytes = b":0") -> None:
        self.lib = ctypes.cdll.LoadLibrary("libX11.so.6")
        lib = self.lib
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XInternAtom.restype = ctypes.c_ulong
        lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
                                           ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                           ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
                                           ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
        lib.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        lib.XFree.argtypes = [ctypes.c_void_p]
        lib.XFlush.argtypes = [ctypes.c_void_p]
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.dpy = None
        for auth in [os.environ.get("XAUTHORITY")] + sorted(glob.glob("/run/user/*/xauth_*")) + [None]:
            if auth:
                os.environ["XAUTHORITY"] = auth
            self.dpy = lib.XOpenDisplay(display)
            if self.dpy:
                break
        if not self.dpy:
            raise OSError("gamescope's X server (:0) could not be opened")
        self.root = lib.XDefaultRootWindow(self.dpy)
        self.focused_atom = lib.XInternAtom(self.dpy, b"GAMESCOPE_FOCUSED_APP", 0)
        self.touch_atom = lib.XInternAtom(self.dpy, b"STEAM_TOUCH_CLICK_MODE", 0)

    def get(self, atom: int) -> Optional[int]:
        kind, fmt, count, after = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.c_void_p()
        status = self.lib.XGetWindowProperty(self.dpy, self.root, atom, 0, 1, 0, XA_CARDINAL, ctypes.byref(kind),
                                             ctypes.byref(fmt), ctypes.byref(count), ctypes.byref(after),
                                             ctypes.byref(data))
        try:
            if status != 0 or not data.value or count.value < 1 or fmt.value != 32:
                return None
            return int(ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))[0]) & 0xFFFFFFFF
        finally:
            if data.value:
                self.lib.XFree(data)

    def set(self, atom: int, value: int) -> None:
        val = (ctypes.c_ulong * 1)(value)
        self.lib.XChangeProperty(self.dpy, self.root, atom, XA_CARDINAL, 32, PROP_MODE_REPLACE, val, 1)
        self.lib.XFlush(self.dpy)

    def close(self) -> None:
        if self.dpy:
            self.lib.XCloseDisplay(self.dpy)
            self.dpy = None


class TouchKeeper:
    """While a web app has the focus, keeps gamescope passing the screen's touches through to it."""

    def __init__(self, web_app_ids: Callable[[], list[int]], log: Callable[[str], None]) -> None:
        self.web_app_ids, self.log = web_app_ids, log
        self.x: Optional[_X] = None
        self.ids: set[int] = set()
        self.ids_at = 0.0
        self.failed = False
        self.on_for: Optional[int] = None

    def tick(self, now: float) -> None:
        if self.failed:
            return
        if self.x is None:
            try:
                self.x = _X()
            except OSError as error:
                self.failed = True
                self.log(f"touch: native touch not available ({error})")
                return
        if now - self.ids_at > 10:
            try:
                self.ids = {i & 0xFFFFFFFF for i in self.web_app_ids()}
            except Exception:
                self.ids = set()
            self.ids_at = now
        focused = self.x.get(self.x.focused_atom)
        if focused is None or focused not in self.ids:
            self.on_for = None
            return
        if self.x.get(self.x.touch_atom) != TOUCH_PASSTHROUGH:
            self.x.set(self.x.touch_atom, TOUCH_PASSTHROUGH)
            if self.on_for != focused:
                self.log(f"touch: native touch on for web app {focused}")
        self.on_for = focused

    def close(self) -> None:
        if self.x:
            self.x.close()
            self.x = None
