"""HANDS: Iris's keyboard, mouse and window control on the owner's own desktop (Windows, stdlib only).

Every function here does one small, observable thing and reports what it saw afterwards; deciding
WHETHER to do it is the agent's and the guardian's job (iris/agent.py, iris/guardian.py).

Boundaries kept on purpose:
- Input goes through SendInput, the same path as a real keyboard. Windows itself stops it from reaching
  the secure desktop (UAC prompts, the lock screen) and windows running as administrator; we detect the
  latter and say so instead of pretending.
- Nothing here types into a password field (checked through accessibility before typing).
- Windows are closed politely (WM_CLOSE: the app can ask to save); nothing is force-killed.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import difflib
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

from . import screen

user32 = screen.user32
kernel32 = screen.kernel32
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)


class HandsError(RuntimeError):
    pass


def _guard() -> None:
    """IRIS_NO_HANDS=1 (set by the test suite) turns every real keyboard/mouse/launch action off."""
    if os.environ.get("IRIS_NO_HANDS") == "1":
        raise HandsError("desktop control is disabled (IRIS_NO_HANDS=1)")


# ---------------------------------------------------------------- SendInput
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
kernel32.GetCurrentThreadId.restype = wt.DWORD

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_WHEEL = 0x2, 0x4, 0x800
SW_RESTORE, SW_MINIMIZE, SW_MAXIMIZE = 9, 6, 3
WM_CLOSE = 0x0010

VK = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "space": 0x20, "spacebar": 0x20,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "page up": 0x21, "page down": 0x22,
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "capslock": 0x14, "printscreen": 0x2C,
    "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
    "media_next": 0xB0, "media_previous": 0xB1, "media_stop": 0xB2, "media_play_pause": 0xB3,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}
_EXTENDED = {0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x2D, 0x2E, 0x5B, 0xAD, 0xAE, 0xAF,
             0xB0, 0xB1, 0xB2, 0xB3}


def _send(inputs: list[INPUT]) -> None:
    _guard()
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise HandsError("Windows blocked the input (the window may be running as administrator, or a "
                         "secure screen such as a permission prompt is showing)")


def _key(vk: int, up: bool) -> INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0)
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags)))


def _vk_of(name: str) -> int:
    n = name.strip().lower()
    if n in VK:
        return VK[n]
    if len(n) == 1 and (n.isalnum()):
        return ord(n.upper())
    raise HandsError(f"I don't know the key {name!r}")


def parse_keys(spec: str) -> list[list[int]]:
    """"ctrl+shift+t" -> [[ctrl, shift, T]]; "enter" -> [[enter]]; "ctrl+l, enter" -> two combos."""
    combos = []
    for part in re.split(r"\s*,\s*|\s+then\s+", spec.strip()):
        if part:
            combos.append([_vk_of(k) for k in re.split(r"\s*\+\s*", part) if k])
    if not combos:
        raise HandsError("no keys given")
    return combos


def press(spec: str) -> None:
    for combo in parse_keys(spec):
        _send([_key(vk, False) for vk in combo] + [_key(vk, True) for vk in reversed(combo)])
        time.sleep(0.05)


def type_text(text: str, cancelled=lambda: False, cps: float = 60.0) -> int:
    """Type text as Unicode key events (any language). Newlines become Enter. Returns characters typed."""
    delay = 1.0 / cps if cps else 0
    n = 0
    for ch in text:
        if cancelled():
            break
        if ch == "\n":
            _send([_key(0x0D, False), _key(0x0D, True)])
        elif ch == "\r":
            continue
        else:
            units = ch.encode("utf-16-le")
            ins = []
            for i in range(0, len(units), 2):
                code = int.from_bytes(units[i:i + 2], "little")
                for up in (False, True):
                    ins.append(INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(
                        wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)))))
            _send(ins)
        n += 1
        if delay:
            time.sleep(delay)
    return n


def scroll(direction: str = "down", notches: int = 5) -> None:
    amount = 120 * max(1, min(int(notches), 30)) * (-1 if direction.lower().startswith("d") else 1)
    _send([INPUT(type=INPUT_MOUSE, u=_INPUTUNION(mi=MOUSEINPUT(mouseData=amount & 0xFFFFFFFF,
                                                              dwFlags=MOUSEEVENTF_WHEEL)))])


def click_at(x: int, y: int) -> None:
    """Left click at physical screen coordinates."""
    prev = None
    try:   # coordinates from accessibility are physical pixels; make this thread speak the same units
        prev = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        pass
    try:
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.03)
        _send([INPUT(type=INPUT_MOUSE, u=_INPUTUNION(mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN))),
               INPUT(type=INPUT_MOUSE, u=_INPUTUNION(mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP)))])
    finally:
        if prev:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(prev))


# ---------------------------------------------------------------- windows
def _pid(hwnd: int) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def is_elevated(hwnd: int) -> bool:
    """Is the window's program running as administrator? (Our input can't reach it then.)"""
    h = kernel32.OpenProcess(screen.PROCESS_QUERY_LIMITED_INFORMATION, False, _pid(hwnd))
    if not h:
        return True       # can't even look: treat as protected
    try:
        tok = wt.HANDLE()
        if not advapi32.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):    # TOKEN_QUERY
            return True
        try:
            elev, size = wt.DWORD(), wt.DWORD()
            advapi32.GetTokenInformation(tok, 20, ctypes.byref(elev), 4, ctypes.byref(size))  # TokenElevation
            return bool(elev.value)
        finally:
            kernel32.CloseHandle(tok)
    finally:
        kernel32.CloseHandle(h)


def windows() -> list[screen.Window]:
    """Real top-level windows, front to back (Iris's own windows excluded)."""
    out, h = [], user32.GetTopWindow(None)
    while h:
        w = screen.candidate(h)
        if w:
            out.append(w)
        h = user32.GetWindow(h, screen.GW_HWNDNEXT)
    return out


def find_window(name: str) -> screen.Window | None:
    """The front-most window whose title or program name matches (fuzzy)."""
    q = name.lower().strip()
    if not q:
        return None
    best, score = None, 0.0
    for i, w in enumerate(windows()):
        title, app = w.title.lower(), os.path.splitext(w.app.lower())[0]
        s = 0.0
        if q == app or q in title.split(" - ")[-1].strip():
            s = 3
        elif q in title or q in app:
            s = 2
        else:
            s = difflib.SequenceMatcher(None, q, app).ratio() * 1.5
        s -= i * 0.01                      # prefer windows nearer the front
        if s > score:
            best, score = w, s
    return best if score >= 1.2 else None


def focus(hwnd: int, timeout: float = 2.0) -> bool:
    """Bring a window to the front. Windows only lets the foreground app hand focus over, so we press and
    release Alt first (which grants it) and fall back to sharing input with the current foreground thread."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if user32.GetForegroundWindow() == hwnd:
            return True
        _send([_key(0x12, False), _key(0x12, True)])          # Alt tap: lets SetForegroundWindow work
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        if user32.GetForegroundWindow() != hwnd:
            fg = user32.GetForegroundWindow()
            ft = user32.GetWindowThreadProcessId(fg, None)
            me = kernel32.GetCurrentThreadId()
            if ft and ft != me:
                user32.AttachThreadInput(me, ft, True)
                user32.SetForegroundWindow(hwnd)
                user32.AttachThreadInput(me, ft, False)
        time.sleep(0.12)
    return user32.GetForegroundWindow() == hwnd


def target() -> screen.Window:
    """The window the owner is working in (never Iris's own chat or orb)."""
    return screen.target_window()


def focus_target() -> screen.Window:
    w = target()
    if is_elevated(w.hwnd) and not _self_elevated():
        raise HandsError(f"{w.app} is running as administrator, so Windows won't let me type into it")
    if not focus(w.hwnd):
        raise HandsError(f"I couldn't bring {w.title!r} to the front")
    return w


def _self_elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def window_op(op: str, w: screen.Window) -> None:
    _guard()
    if op == "minimize":
        user32.ShowWindow(w.hwnd, SW_MINIMIZE)
    elif op == "maximize":
        focus(w.hwnd)
        user32.ShowWindow(w.hwnd, SW_MAXIMIZE)
    elif op == "restore":
        user32.ShowWindow(w.hwnd, SW_RESTORE)
    elif op == "close":                      # polite: the app may ask to save; never force-killed
        user32.PostMessageW(w.hwnd, WM_CLOSE, 0, 0)
    else:
        raise HandsError(f"unknown window operation {op!r}")


def wait_for_window(pred, timeout: float = 8.0, cancelled=lambda: False) -> screen.Window | None:
    t0 = time.time()
    while time.time() - t0 < timeout and not cancelled():
        for w in windows():
            if pred(w):
                return w
        time.sleep(0.2)
    return None


# ---------------------------------------------------------------- accessibility (UI Automation)
def ui(op: str, hwnd: int = 0, timeout: float = 10, **kw) -> dict:
    """Ask the resident accessibility worker (shared with screen reading) to find / click / inspect."""
    return screen.ui_action(op, hwnd, timeout=timeout, **kw)


def focused_element() -> dict:
    try:
        return ui("focus", 0, timeout=4)
    except screen.ScreenError:
        return {}


def click(name: str, w: screen.Window | None = None, nth: int = 1) -> dict:
    """Click the button / link / menu item / tab whose accessible name matches, in the given window
    (default: the owner's window). Uses the control's own action when it has one, else a mouse click."""
    _guard()
    w = w or target()
    res = ui("click", w.hwnd, name=name, nth=nth, timeout=15)
    if not res.get("found"):
        raise HandsError(f"I couldn't find {name!r} in {w.title!r}")
    if res.get("how") == "point":
        x, y, ww, hh = res["rect"]
        focus(w.hwnd)
        click_at(x + ww // 2, y + hh // 2)
        res["how"] = "mouse"
    return res


# ---------------------------------------------------------------- apps
_APPS: dict[str, str] = {}          # lower-case name -> launch target (.lnk path or shell:AppsFolder id)
_APPS_LOCK = threading.Lock()
_APPS_AT = 0.0
APP_ALIASES = {
    "chrome": "google chrome", "browser": "google chrome", "google": "google chrome",
    "vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code",
    "word": "word", "excel": "excel", "powerpoint": "powerpoint", "ppt": "powerpoint",
    "calc": "calculator", "files": "file explorer", "explorer": "file explorer", "file manager": "file explorer",
    "settings": "settings", "edge": "microsoft edge", "store": "microsoft store", "whatsapp": "whatsapp",
    "terminal": "terminal", "cmd": "command prompt", "camera": "camera", "spotify": "spotify",
    "photos": "photos", "clock": "clock", "alarm": "clock", "notes": "sticky notes", "paint": "paint",
}
BUILTIN = {"notepad": "notepad.exe", "calculator": "calc.exe", "file explorer": "explorer.exe",
           "paint": "mspaint.exe", "command prompt": "cmd.exe", "task manager": "taskmgr.exe"}


def _index_apps() -> dict[str, str]:
    """Start-menu shortcuts plus Store apps (Get-StartApps), refreshed at most every 10 minutes."""
    global _APPS_AT
    with _APPS_LOCK:
        if _APPS and time.time() - _APPS_AT < 600:
            return _APPS
        found: dict[str, str] = {}
        for base in (os.environ.get("PROGRAMDATA", ""), os.environ.get("APPDATA", "")):
            root = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            if base and root.exists():
                for p in root.rglob("*.lnk"):
                    n = p.stem.lower()
                    if not re.search(r"uninstall|readme|help|website|documentation|release notes", n):
                        found.setdefault(n, str(p))
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "Get-StartApps | ForEach-Object { $_.Name + \"`t\" + $_.AppID }"],
                                 capture_output=True, text=True, timeout=20,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            for line in out.splitlines():
                if "\t" in line:
                    n, aid = line.split("\t", 1)
                    found.setdefault(n.strip().lower(), "shell:AppsFolder\\" + aid.strip())
        except (OSError, subprocess.SubprocessError):
            pass
        _APPS.clear()
        _APPS.update(found)
        _APPS_AT = time.time()
        return _APPS


def find_app(name: str) -> tuple[str, str] | None:
    """(display name, launch target) for a spoken app name, or None."""
    q = re.sub(r"^(the|my)\s+|\s+(app|application)$", "", name.lower().strip(" .!"))
    q = APP_ALIASES.get(q, q)
    if q in BUILTIN:
        return q, BUILTIN[q]
    apps = _index_apps()
    if q in apps:
        return q, apps[q]
    starts = sorted((n for n in apps if n.startswith(q + " ") or n.startswith(q)), key=len)
    if starts:
        return starts[0], apps[starts[0]]
    words = [n for n in apps if all(wd in n.split() for wd in q.split())]
    if words:
        n = min(words, key=len)
        return n, apps[n]
    close = difflib.get_close_matches(q, list(apps), n=1, cutoff=0.8)
    return (close[0], apps[close[0]]) if close else None


def launch(target_: str, args: list[str] | None = None) -> None:
    _guard()
    if target_.startswith("shell:AppsFolder\\"):
        subprocess.Popen(["explorer.exe", target_], close_fds=True)
    elif target_.lower().endswith(".lnk") and not args:
        os.startfile(target_)          # noqa: S606 - a Start-menu shortcut the owner has installed
    else:
        exe = target_ if os.path.isabs(target_) else (screen_which(target_) or target_)
        subprocess.Popen([exe, *(args or [])], close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))


def screen_which(cmd: str) -> str | None:
    import shutil
    return shutil.which(cmd)


def open_app(name: str, timeout: float = 10, cancelled=lambda: False) -> screen.Window:
    hit = find_app(name)
    if not hit:
        raise HandsError(f"I couldn't find an app called {name!r} on this laptop")
    display, tgt = hit
    before = {w.hwnd for w in windows()}
    launch(tgt)
    key = display.split()[0]
    w = wait_for_window(lambda w: w.hwnd not in before or (key in w.title.lower() and
                        user32.GetForegroundWindow() == w.hwnd), timeout, cancelled)
    if not w:
        w = find_window(display) or find_window(key)
    if not w:
        raise HandsError(f"I started {display}, but no window appeared")
    focus(w.hwnd)
    return w


# ---------------------------------------------------------------- browser
def chrome_path() -> str | None:
    from .control import resolve
    return resolve("chrome.exe")


def browser_args() -> list[str]:
    """Extra Chrome arguments (tests point Chrome at a throwaway profile; normal use passes none)."""
    extra = os.environ.get("IRIS_BROWSER_ARGS", "")
    return extra.split("\x1f") if extra else []


def is_browser(w: screen.Window) -> bool:
    return w.app.lower() in {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"}


def safe_url(url: str) -> str:
    u = url.strip()
    if not re.match(r"^[a-z][a-z0-9+.-]*://", u, re.I):
        u = "https://" + u
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise HandsError(f"I only open web addresses (http/https), not {url!r}")
    return u


def open_url(url: str, timeout: float = 10, cancelled=lambda: False) -> screen.Window:
    u = safe_url(url)
    _guard()
    chrome = chrome_path()
    before = {w.hwnd: w.title for w in windows()}
    if chrome:
        subprocess.Popen([chrome, *browser_args(), u], close_fds=True)
    else:
        os.startfile(u)                 # noqa: S606 - default browser
    host = urllib.parse.urlparse(u).netloc.split(":")[0].removeprefix("www.").split(".")[0]

    def ready(w):
        return is_browser(w) and (w.hwnd not in before or before[w.hwnd] != w.title)
    w = wait_for_window(ready, timeout, cancelled) or next((x for x in windows() if is_browser(x)), None)
    if not w:
        raise HandsError("the browser didn't open")
    focus(w.hwnd)
    return w


def browser_window(timeout: float = 10, cancelled=lambda: False) -> screen.Window:
    """The front-most browser window, opening Chrome if none is open."""
    _guard()
    w = next((x for x in windows() if is_browser(x)), None)
    if w and not browser_args():
        focus(w.hwnd)
        return w
    chrome = chrome_path()
    if not chrome:
        raise HandsError("Chrome isn't installed")
    before = {x.hwnd for x in windows()}
    subprocess.Popen([chrome, *browser_args(), "--new-window"], close_fds=True)
    w = wait_for_window(lambda x: is_browser(x) and x.hwnd not in before, timeout, cancelled) or \
        next((x for x in windows() if is_browser(x)), None)
    if not w:
        raise HandsError("Chrome didn't open")
    focus(w.hwnd)
    return w


SEARCH_URLS = {
    "google": "https://www.google.com/search?q={}",
    "youtube": "https://www.youtube.com/results?search_query={}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "amazon": "https://www.amazon.in/s?k={}",
    "flipkart": "https://www.flipkart.com/search?q={}",
    "github": "https://github.com/search?q={}",
    "maps": "https://www.google.com/maps/search/{}",
    "images": "https://www.google.com/search?tbm=isch&q={}",
    "linkedin": "https://www.linkedin.com/search/results/all/?keywords={}",
    "stackoverflow": "https://stackoverflow.com/search?q={}",
}


def type_in_address_bar(text: str, cancelled=lambda: False) -> screen.Window:
    """Open a new tab in the browser, type into the address bar and press Enter, like a person would."""
    w = browser_window(cancelled=cancelled)
    press("ctrl+t")
    time.sleep(0.35)
    press("ctrl+l")
    time.sleep(0.1)
    type_text(text, cancelled)
    if cancelled():
        return w
    time.sleep(0.1)
    press("enter")
    return w


def wait_title(w: screen.Window, pred, timeout: float = 8.0, cancelled=lambda: False) -> str:
    t0, title = time.time(), ""
    while time.time() - t0 < timeout and not cancelled():
        title = screen._title(w.hwnd)
        if pred(title):
            return title
        time.sleep(0.2)
    return title


def search(query: str, site: str = "google", cancelled=lambda: False) -> dict:
    """Search the web in the browser. Google: typed into the address bar (visible, like a person); other
    sites: their own search page. Verified by the tab's title."""
    site = (site or "google").lower()
    words = [x for x in re.findall(r"\w+", query.lower()) if len(x) > 2][:3]
    if site == "google":
        w = type_in_address_bar(query, cancelled)
    else:
        url = SEARCH_URLS.get(site, SEARCH_URLS["google"]).format(urllib.parse.quote_plus(query))
        w = open_url(url, cancelled=cancelled)
    title = wait_title(w, lambda t: any(x in t.lower() for x in words) or "search" in t.lower(),
                       cancelled=cancelled)
    return {"window": w.title, "title": title, "verified": any(x in title.lower() for x in words)}


def play_youtube(query: str, cancelled=lambda: False) -> dict:
    """Search YouTube and open the best-matching video from the results."""
    url = SEARCH_URLS["youtube"].format(urllib.parse.quote_plus(query))
    w = open_url(url, cancelled=cancelled)
    wait_title(w, lambda t: "youtube" in t.lower(), cancelled=cancelled)
    res = {}
    for _ in range(3):                    # the results load after the title
        if cancelled():
            return {"played": False}
        try:
            res = ui("click", w.hwnd, name=query, kind="video", timeout=20)
            if res.get("found"):
                break
        except screen.ScreenError:
            pass
        time.sleep(1.2)
    if not res.get("found"):
        return {"played": False, "title": screen._title(w.hwnd)}
    title = wait_title(w, lambda t: "youtube" in t.lower() and "results" not in t.lower()
                       and query.lower()[:10] not in t.lower()[:3], 6, cancelled)
    return {"played": True, "video": res.get("name"), "title": title}


# ---------------------------------------------------------------- media keys
def volume(op: str, steps: int = 5) -> None:
    key = {"up": "volume_up", "down": "volume_down", "mute": "volume_mute", "unmute": "volume_mute"}[op]
    for _ in range(1 if key == "volume_mute" else max(1, min(int(steps), 25))):
        press(key)


def media(op: str) -> None:
    press({"play_pause": "media_play_pause", "pause": "media_play_pause", "play": "media_play_pause",
           "next": "media_next", "previous": "media_previous", "stop": "media_stop"}[op])


def describe(w: screen.Window | None) -> str:
    return f"{w.title} ({w.app})" if w else "no window"


__all__ = ["HandsError", "press", "type_text", "scroll", "click", "click_at", "focus", "focus_target",
           "target", "windows", "find_window", "window_op", "open_app", "find_app", "open_url", "search",
           "play_youtube", "volume", "media", "focused_element", "is_elevated", "json"]
