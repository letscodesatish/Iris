"""CONTROL module, first slice: allow-listed application launching with outcome verification (spec 11).

Verification: we never claim success because the launch call returned. We look for a new
top-level window whose owning process matches the launched executable (Windows only).
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes


class LaunchError(RuntimeError):
    pass


def _window_snapshot() -> dict[int, tuple[int, str]]:
    """hwnd -> (pid, title) for visible top-level windows. Empty dict on non-Windows."""
    if sys.platform != "win32":
        return {}
    user32 = ctypes.windll.user32
    out: dict[int, tuple[int, str]] = {}
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if buf.value:
                out[int(hwnd)] = (pid.value, buf.value)
        return True

    user32.EnumWindows(proto(cb), 0)
    return out


def _process_name(pid: int) -> str:
    if sys.platform != "win32":
        return ""
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        k32.CloseHandle(h)


# Some launchers hand off to a different process image (calc.exe -> CalculatorApp.exe).
EXPECTED_IMAGES = {
    "calc.exe": {"calculatorapp.exe", "applicationframehost.exe", "calc.exe"},
    "notepad.exe": {"notepad.exe"},
    "explorer.exe": {"explorer.exe"},
    "mspaint.exe": {"mspaint.exe", "applicationframehost.exe"},
    "chrome.exe": {"chrome.exe"},
    "code": {"code.exe"},
}


def resolve(command: str) -> str | None:
    if os.path.isabs(command) and os.path.exists(command):
        return command
    found = shutil.which(command)
    if found:
        return found
    if command == "chrome.exe":
        for base in (os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""),
                     os.environ.get("LOCALAPPDATA", "")):
            p = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if base and os.path.exists(p):
                return p
    return None


def launch_app(name: str, allowlist: dict, *, timeout_s: float = 8.0, cancelled=lambda: False) -> dict:
    key = name.strip().lower()
    if key not in allowlist:
        raise LaunchError(f"'{name}' is not in the allowed application list")
    command = allowlist[key]
    path = resolve(command)
    if not path:
        raise LaunchError(f"'{name}' ({command}) is not installed or not on PATH")
    before = _window_snapshot()
    t0 = time.perf_counter()
    # Detached, no shell interpretation of arguments.
    subprocess.Popen([path], close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                     if not path.lower().endswith((".cmd", ".bat")) else 0, shell=False)
    expected = EXPECTED_IMAGES.get(command.lower(), {os.path.basename(path).lower()})
    if sys.platform != "win32":
        return {"verified": False, "reason": "window verification unavailable off Windows", "path": path}
    while time.perf_counter() - t0 < timeout_s:
        if cancelled():
            return {"verified": False, "reason": "cancelled", "path": path}
        now = _window_snapshot()
        for hwnd, (pid, title) in now.items():
            if hwnd in before:
                continue
            img = _process_name(pid)
            if img in expected or (key == "calculator" and "calculator" in title.lower()):
                return {"verified": True, "hwnd": hwnd, "title": title, "image": img, "path": path,
                        "latency_ms": round((time.perf_counter() - t0) * 1000)}
        time.sleep(0.15)
    return {"verified": False, "reason": f"no new window for {name} within {timeout_s}s", "path": path}
