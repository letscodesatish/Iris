"""Reading the screen on request: the window the owner is working in, as text.

capture -> Windows' built-in OCR (Windows.Media.Ocr through a resident PowerShell worker) -> text.
Nothing is kept: the image goes to a temp file only for the OCR call and is deleted straight away; the text
is used for one answer and not stored. Iris's own windows are skipped, and windows of password managers are
never read. Everything read here is UNTRUSTED (a page can contain text aimed at the assistant).
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .config import DATA_DIR

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
psapi = ctypes.WinDLL("psapi")

GW_HWNDNEXT, GWL_EXSTYLE = 2, -20
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000
DWMWA_CLOAKED, DWMWA_EXTENDED_FRAME_BOUNDS = 14, 9
PW_RENDERFULLCONTENT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

for fn, res, args in [
    ("GetForegroundWindow", wt.HWND, []), ("GetTopWindow", wt.HWND, [wt.HWND]),
    ("GetWindow", wt.HWND, [wt.HWND, wt.UINT]), ("IsWindowVisible", wt.BOOL, [wt.HWND]),
    ("IsIconic", wt.BOOL, [wt.HWND]), ("GetWindowLongW", wt.LONG, [wt.HWND, ctypes.c_int]),
    ("GetWindowTextW", ctypes.c_int, [wt.HWND, wt.LPWSTR, ctypes.c_int]),
    ("GetWindowTextLengthW", ctypes.c_int, [wt.HWND]),
    ("GetWindowThreadProcessId", wt.DWORD, [wt.HWND, ctypes.POINTER(wt.DWORD)]),
    ("GetWindowRect", wt.BOOL, [wt.HWND, ctypes.POINTER(wt.RECT)]),
    ("GetDC", wt.HDC, [wt.HWND]), ("ReleaseDC", ctypes.c_int, [wt.HWND, wt.HDC]),
    ("PrintWindow", wt.BOOL, [wt.HWND, wt.HDC, wt.UINT]),
]:
    getattr(user32, fn).restype, getattr(user32, fn).argtypes = res, args
gdi32.CreateCompatibleDC.restype, gdi32.CreateCompatibleDC.argtypes = wt.HDC, [wt.HDC]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.SelectObject.restype, gdi32.SelectObject.argtypes = wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes, gdi32.DeleteDC.argtypes = [wt.HGDIOBJ], [wt.HDC]
gdi32.SetStretchBltMode.argtypes = [wt.HDC, ctypes.c_int]
gdi32.StretchBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.DWORD]
HALFTONE, SRCCOPY = 4, 0x00CC0020
kernel32.OpenProcess.restype, kernel32.OpenProcess.argtypes = wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]

# Never read these, even when asked: they show passwords and secrets.
PRIVATE_APPS = {"keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "dashlane.exe", "lastpass.exe",
                "enpass.exe", "nordpass.exe", "proton pass.exe", "credentialuibroker.exe", "consent.exe"}
# Here "this" means what is visible right now (the end of a terminal, the code in view): read by OCR, not the
# whole buffer through accessibility.
VISIBLE_ONLY_APPS = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "code.exe",
                     "devenv.exe", "pycharm64.exe", "idea64.exe", "sublime_text.exe", "notepad++.exe"}
SHELL_WINDOWS = {"Program Manager", "Windows Input Experience", "Microsoft Text Input Application"}


class ScreenError(Exception):
    pass


@dataclass
class Window:
    hwnd: int
    title: str
    exe: str          # full path of the program
    rect: tuple[int, int, int, int]

    @property
    def app(self) -> str:
        return os.path.basename(self.exe)


def _title(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _exe(hwnd) -> str:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
        return buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(h)


def _cloaked(hwnd) -> bool:
    val = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return bool(val.value)


def _is_iris(exe: str) -> bool:
    e = exe.lower().replace("\\", "/")
    return "demo_agent" in e and ("electron" in e or "python" in e) or e.endswith("/iris.exe")


def candidate(hwnd) -> Window | None:
    if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or _cloaked(hwnd):
        return None
    if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE):
        return None
    title = _title(hwnd)
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    if not title or title in SHELL_WINDOWS or r.right - r.left < 200 or r.bottom - r.top < 120:
        return None
    exe = _exe(hwnd)
    if _is_iris(exe):
        return None
    return Window(int(hwnd), title, exe, (r.left, r.top, r.right, r.bottom))


def target_window() -> Window:
    """The window the owner is working in: the foreground window, or (when Iris's chat has focus) the next real
    window below it."""
    hwnd = user32.GetForegroundWindow()
    w = candidate(hwnd)
    if w:
        return w
    h = user32.GetTopWindow(None)
    while h:
        w = candidate(h)
        if w:
            return w
        h = user32.GetWindow(h, GW_HWNDNEXT)
    raise ScreenError("no window to read")


def capture(w: Window, scale: int = 0) -> tuple[int, int, bytes]:
    """Window pixels (BGRA, top-down) via PrintWindow, so it works even when Iris's chat covers part of it.
    scale 0 = automatic: 2x unless that would pass 4000 px."""
    left, top, right, bottom = w.rect
    width, height = right - left, bottom - top
    if scale <= 0:
        scale = 2 if max(width, height) * 2 <= 4000 else 1
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bits = ctypes.c_void_p()
    bmi = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    hbmp = gdi32.CreateDIBSection(screen, bmi, 0, ctypes.byref(bits), None, 0)
    try:
        if not hbmp:
            raise ScreenError("couldn't allocate the capture")
        old = gdi32.SelectObject(mem, hbmp)
        ok = user32.PrintWindow(w.hwnd, mem, PW_RENDERFULLCONTENT)
        if ok and scale > 1:
            # Windows OCR misreads small UI text ("TypeEcro_r"); reading a 2x enlargement fixes most of it.
            big = gdi32.CreateCompatibleDC(screen)
            big_bits = ctypes.c_void_p()
            big_bmi = struct.pack("<IiiHHIIiiII", 40, width * scale, -height * scale, 1, 32, 0, 0, 0, 0, 0, 0)
            big_bmp = gdi32.CreateDIBSection(screen, big_bmi, 0, ctypes.byref(big_bits), None, 0)
            try:
                old_big = gdi32.SelectObject(big, big_bmp)
                gdi32.SetStretchBltMode(big, HALFTONE)
                gdi32.StretchBlt(big, 0, 0, width * scale, height * scale, mem, 0, 0, width, height, SRCCOPY)
                gdi32.SelectObject(big, old_big)
                gdi32.SelectObject(mem, old)
                data = ctypes.string_at(big_bits, width * height * scale * scale * 4)
            finally:
                gdi32.DeleteObject(big_bmp)
                gdi32.DeleteDC(big)
            width, height = width * scale, height * scale
        else:
            gdi32.SelectObject(mem, old)
            if not ok:
                raise ScreenError(f"Windows wouldn't let me capture {w.app}")
            data = ctypes.string_at(bits, width * height * 4)
    finally:
        if hbmp:
            gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
    if not data.strip(b"\x00"):
        raise ScreenError(f"{w.app} drew nothing I could capture")
    return width, height, data


def _bmp(width: int, height: int, bgra: bytes) -> bytes:
    header = struct.pack("<2sIHHI", b"BM", 54 + len(bgra), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, len(bgra), 2835, 2835, 0, 0)
    return header + info + bgra


# ------------------------------------------------------------------------------------------------- OCR
_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
[Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US')) }
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$AE = [System.Windows.Automation.AutomationElement]; $TS = [System.Windows.Automation.TreeScope]
function Kind($name) { New-Object System.Windows.Automation.PropertyCondition($AE::LocalizedControlTypeProperty, $name) }
# The whole text of a window through Windows accessibility (what screen readers use): includes the parts
# scrolled out of view. Web pages: the <article> if there is one, else <main>, else the whole document.
function PageText([IntPtr]$hwnd, [int]$max) {
  $root = $AE::FromHandle($hwnd)
  $docCond = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)
  $doc = $null
  for ($i = 0; $i -lt 6 -and -not $doc; $i++) {     # browsers build their tree on the first request
    $doc = $root.FindFirst($TS::Descendants, $docCond); if (-not $doc) { Start-Sleep -Milliseconds 250 } }
  if (-not $doc) { return @{ kind = 'none'; text = '' } }
  $tp = $null
  try { $tp = $doc.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern) } catch { }
  if (-not $tp) { return @{ kind = 'none'; text = '' } }
  $arts = $doc.FindAll($TS::Descendants, (Kind 'article'))
  $mains = $doc.FindAll($TS::Descendants, (Kind 'main'))
  $pick = $null; $kind = 'document'
  if ($arts.Count -eq 1) { $pick = $arts[0]; $kind = 'article' }
  elseif ($mains.Count -ge 1) { $pick = $mains[0]; $kind = 'main' }
  elseif ($arts.Count -gt 1) {                       # several articles and no <main>: the longest one
    $best = 0; foreach ($a in $arts) { $n = $tp.RangeFromChild($a).GetText(20000).Length; if ($n -gt $best) { $best = $n; $pick = $a } }
    $kind = 'article' }
  $text = if ($pick) { $tp.RangeFromChild($pick).GetText($max) } else { $tp.DocumentRange.GetText($max) }
  return @{ kind = $kind; text = $text }
}
# ---- acting through accessibility: find a control by its name and use it (iris/hands.py) ----
$CT = [System.Windows.Automation.ControlType]
$clickable = New-Object System.Windows.Automation.OrCondition(@(
  @($CT::Button, $CT::Hyperlink, $CT::MenuItem, $CT::ListItem, $CT::TabItem, $CT::CheckBox, $CT::RadioButton,
    $CT::ComboBox, $CT::Edit, $CT::TreeItem, $CT::SplitButton, $CT::DataItem) | ForEach-Object {
    New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $_) }))
function Act($req) {
  if ($req.op -eq 'focus') {
    $f = $AE::FocusedElement; if (-not $f) { return @{} }
    $c = $f.Current
    return @{ name = [string]$c.Name; type = [string]$c.LocalizedControlType; password = [bool]$c.IsPassword
              cls = [string]$c.ClassName; pid = [int]$c.ProcessId } }
  $root = $AE::FromHandle([IntPtr][long]$req.hwnd)
  if ($req.op -eq 'list') {        # what can be clicked (names only), for diagnostics
    $out = New-Object System.Collections.ArrayList
    $docCond = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $CT::Document)
    for ($i = 0; $i -lt 10; $i++) { $doc = $root.FindFirst($TS::Descendants, $docCond)
      if (-not $doc -or $doc.FindFirst($TS::Descendants, $clickable)) { break }; Start-Sleep -Milliseconds 300 }
    foreach ($e in $root.FindAll($TS::Descendants, $clickable)) {
      try { $c = $e.Current } catch { continue }
      if ($c.Name -and ($req.all -or -not $c.IsOffscreen)) { [void]$out.Add(@{ n = [string]$c.Name; t = [string]$c.LocalizedControlType; off = [bool]$c.IsOffscreen }) }
      if ($out.Count -ge [Math]::Max(80, [int]$req.limit)) { break } }
    return @{ items = $out; total = $out.Count } }
  if ($req.op -ne 'click') { throw "unknown op $($req.op)" }
  $q = ([string]$req.name).ToLower().Trim()
  $words = @($q -split '\W+' | Where-Object { $_.Length -gt 1 })
  $video = ($req.kind -eq 'video')
  $found = New-Object System.Collections.ArrayList
  # browsers build their accessibility tree only once someone asks: wake it and wait for the page
  $docCond = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $CT::Document)
  $doc = $null
  for ($i = 0; $i -lt 10; $i++) {
    $doc = $root.FindFirst($TS::Descendants, $docCond)
    if (-not $doc) { if ($i -ge 2) { break } }                      # not a browser-like app
    elseif ($doc.FindFirst($TS::Descendants, $clickable)) { break }   # the page's controls are there
    Start-Sleep -Milliseconds 300 }
  $all = $root.FindAll($TS::Descendants, $clickable)
  foreach ($e in $all) {
    try { $c = $e.Current } catch { continue }
    if ((-not $video -and $c.IsOffscreen) -or -not $c.IsEnabled) { continue }
    $name = ([string]$c.Name).ToLower().Trim()
    if (-not $name) { continue }
    # a video result: a link whose name carries its length ("3 minutes, 20 seconds"); channels/mixes don't
    if ($video -and ($c.ControlType -ne $CT::Hyperlink -or $name -notmatch '\d+\s+(second|minute|hour)s?\b')) { continue }
    $s = 0
    if ($name -eq $q) { $s = 100 } elseif ($name.StartsWith($q)) { $s = 80 } elseif ($name.Contains($q)) { $s = 60 }
    elseif ($words.Count) {
      $hit = @($words | Where-Object { $name.Contains($_) }).Count
      if ($hit -eq $words.Count) { $s = 40 } elseif ($video -and $hit -ge [Math]::Ceiling($words.Count / 2)) { $s = 20 + $hit }
      elseif ($video) { $s = 1 } }      # any video, as a last resort (the best match wins below)
    if ($s -gt 0) { [void]$found.Add(@{ e = $e; s = $s - [Math]::Min(15, $name.Length / 20) }) }
  }
  if ($found.Count -eq 0) { return @{ found = $false; candidates = 0 } }
  # a video: the first good result in page order (YouTube's top result); otherwise the best-named control
  $pick = if ($video) { ($found | Where-Object { $_.s -ge 20 } | Select-Object -First 1) } else { ($found | Sort-Object { -$_.s })[ [Math]::Max(0, [int]$req.nth - 1) ] }
  if (-not $pick) { $pick = $found[0] }
  $best = $pick.e; $c = $best.Current; $r = $c.BoundingRectangle
  $out = @{ found = $true; name = [string]$c.Name; type = [string]$c.LocalizedControlType; candidates = $found.Count
            rect = @([int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height) }
  $p = $null
  if ($best.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$p)) { $p.Invoke(); $out.how = 'invoke'; return $out }
  if ($best.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$p)) { $p.Toggle(); $out.how = 'toggle'; return $out }
  if ($best.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p)) { $p.Select(); $out.how = 'select'; return $out }
  if ($best.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$p)) { $p.Expand(); $out.how = 'expand'; return $out }
  if ($c.ControlType -eq $CT::Edit) { $best.SetFocus(); $out.how = 'focus'; return $out }
  $out.how = 'point'; return $out
}
[Console]::Out.WriteLine('READY'); [Console]::Out.Flush()
while ($true) {
  $path = [Console]::In.ReadLine()
  if ($path -eq $null -or $path -eq 'EXIT') { break }
  if ($path.StartsWith('ACT ')) {
    try {
      $req = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($path.Substring(4))) | ConvertFrom-Json
      $json = ConvertTo-Json -Compress -Depth 4 (Act $req)
      $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$json))
      [Console]::Out.WriteLine((ConvertTo-Json -Compress @{ ok = $true; text = $b64 }))
    } catch {
      [Console]::Out.WriteLine((ConvertTo-Json -Compress @{ ok = $false; error = $_.Exception.Message }))
    }
    [Console]::Out.Flush()
    continue
  }
  if ($path.StartsWith('UIA ')) {
    try {
      $parts = $path.Split(' ')
      $res = PageText ([IntPtr][long]$parts[1]) ([int]$parts[2])
      $json = ConvertTo-Json -Compress @{ kind = $res.kind; text = [string]$res.text }
      $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
      [Console]::Out.WriteLine((ConvertTo-Json -Compress @{ ok = $true; text = $b64 }))
    } catch {
      [Console]::Out.WriteLine((ConvertTo-Json -Compress @{ ok = $false; error = $_.Exception.Message }))
    }
    [Console]::Out.Flush()
    continue
  }
  try {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    # one entry per line: text + bounding box (from its words), so the main text can be told from menus
    $lines = @($result.Lines | ForEach-Object {
      $r = $_.Words | ForEach-Object { $_.BoundingRect }
      $x = ($r | Measure-Object X -Minimum).Minimum; $y = ($r | Measure-Object Y -Minimum).Minimum
      $x2 = ($r | ForEach-Object { $_.X + $_.Width } | Measure-Object -Maximum).Maximum
      $y2 = ($r | ForEach-Object { $_.Y + $_.Height } | Measure-Object -Maximum).Maximum
      @{ t = $_.Text; x = [int]$x; y = [int]$y; w = [int]($x2 - $x); h = [int]($y2 - $y) } })
    $stream.Dispose(); $bitmap.Dispose()
    # base64: PowerShell 5.1's ConvertTo-Json leaves some control characters unescaped
    $json = if ($lines.Count -eq 0) { '[]' } else { ConvertTo-Json -Compress -InputObject $lines }
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$json))
    [Console]::Out.WriteLine((ConvertTo-Json -Compress @{ ok = $true; text = $b64 }))
  } catch {
    [Console]::Out.WriteLine((ConvertTo-Json -Compress @{ ok = $false; error = $_.Exception.Message }))
  }
  [Console]::Out.Flush()
}
"""


class Ocr:
    """A resident PowerShell process running Windows OCR: starting PowerShell and loading WinRT costs about
    a second, so it's done once and reused."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def _start(self):
        script = DATA_DIR / "tmp" / "ocr.ps1"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(_OCR_SCRIPT, encoding="utf-8")
        self.proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if self.proc.stdout.readline().strip() != "READY":
            self.close()
            raise ScreenError("Windows OCR didn't start")

    def read(self, image: Path, timeout: float = 15) -> list[dict]:
        """OCR lines: [{"t": text, "x", "y", "w", "h"}] in image pixels, top to bottom."""
        lines = self._ask(str(image), timeout, "Windows OCR")
        return [lines] if isinstance(lines, dict) else lines

    def page_text(self, hwnd: int, max_chars: int, timeout: float = 12) -> dict:
        """{"kind": "article" | "main" | "document" | "none", "text": ...} through Windows accessibility."""
        return self._ask(f"UIA {int(hwnd)} {int(max_chars)}", timeout, "Reading the page")

    def act(self, req: dict, timeout: float = 10) -> dict:
        """Find / use a control through accessibility: {"op": "click", "hwnd": .., "name": ..} or {"op": "focus"}."""
        b64 = base64.b64encode(json.dumps(req).encode("utf-8")).decode("ascii")
        return self._ask(f"ACT {b64}", timeout, "Finding that on screen") or {}

    def _ask(self, line: str, timeout: float, what: str):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
            out: list[str] = []
            t = threading.Thread(target=lambda: out.append(self.proc.stdout.readline()), daemon=True)
            t.start()
            t.join(timeout)
            if not out:
                self.close()
                raise ScreenError(f"{what} took too long")
        try:
            res = json.loads(out[0])
        except ValueError as e:
            raise ScreenError(f"{what} gave an unreadable answer") from e
        if not res.get("ok"):
            raise ScreenError(f"{what} failed: {res.get('error')}")
        return json.loads(base64.b64decode(res.get("text") or "W10=").decode("utf-8", "replace"))

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.write("EXIT\n")
                self.proc.stdin.flush()
                self.proc.wait(2)
            except Exception:
                self.proc.kill()
            self.proc = None


_ocr = Ocr()


def main_text(lines: list[dict], height: int = 0) -> str:
    """The body of a window as readable paragraphs: drops menus, tabs, toolbars, sidebars and status bars and
    re-joins lines that wrap. Works from where the lines are: body text is long lines in one column; whatever is
    far outside that column, or above/below it, is window furniture."""
    lines = [l for l in lines if l.get("t", "").strip()]
    if height:   # short lines in the top/bottom edge bands are title bars, tabs, toolbars and status bars
        lines = [l for l in lines if len(l["t"].split()) >= 8
                 or (l["y"] > height * 0.06 and l["y"] + l["h"] < height * 0.95)]
    if not lines:
        return ""
    body = [l for l in lines if len(l["t"].split()) >= 4 or len(l["t"]) >= 28]
    if not body:
        return "\n".join(l["t"] for l in lines)
    hs = sorted(l["h"] for l in body)
    h = max(1, hs[len(hs) // 2])
    # the column: the left edge shared by the most body text (bins a few characters wide)
    bins: dict[int, int] = {}
    for l in body:
        bins[l["x"] // (h * 3)] = bins.get(l["x"] // (h * 3), 0) + len(l["t"])
    col = max(bins, key=bins.get)
    lefts = sorted(l["x"] for l in body if abs(l["x"] // (h * 3) - col) <= 1)
    col_left = lefts[len(lefts) // 2]
    in_col = [l for l in body if abs(l["x"] - col_left) <= h * 1.2]
    left = min(l["x"] for l in in_col) - h * 3
    right = max(l["x"] + l["w"] for l in in_col) + h
    top = min(l["y"] for l in in_col) - h * 4          # room for a heading just above the first paragraph
    bottom = max(l["y"] + l["h"] for l in in_col) + h * 2
    kept = sorted((l for l in lines if left <= l["x"] and l["x"] + l["w"] <= right + h * 2
                   and top <= l["y"] and l["y"] + l["h"] <= bottom), key=lambda l: (l["y"], l["x"]))
    right_edge = max(l["x"] + l["w"] for l in kept) - left
    paras: list[str] = []
    prev = None
    for l in kept:
        t = l["t"].strip()
        new_para = prev is None or l["y"] - (prev["y"] + prev["h"]) > h * 0.9 or l["h"] > h * 1.4 or prev["h"] > h * 1.4
        if new_para:
            if paras and paras[-1][-1:] not in ".!?:;\"')":
                paras[-1] += "."            # a heading or list item: a full stop makes the voice pause
            paras.append(t)
        elif paras[-1].endswith("-") and t[:1].islower():
            paras[-1] = paras[-1][:-1] + t  # word split across lines
        elif prev["x"] + prev["w"] - left < right_edge * 0.7:
            paras[-1] += "\n" + t          # the line ended early on purpose (code, poetry, a list): keep the break
        else:
            paras[-1] += " " + t            # wrapped line: same sentence continues
        prev = l
    return "\n\n".join(paras)


def tidy_page(text: str, kind: str = "article") -> str:
    """Accessibility text -> paragraphs for reading: one block per line, a full stop after headings and
    bylines so the voice pauses, embedded-object marks removed. For a whole document (no <article>/<main>),
    leading and trailing runs of very short lines (menus, footers) are dropped."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufffc", " ")
    lines = [re.sub(r"[ \t\u00a0]+", " ", l).strip() for l in text.split("\n")]
    lines = [l for l in lines if l]
    if kind == "document":
        short = lambda l: len(l.split()) <= 3
        while lines and short(lines[0]):
            lines.pop(0)
        while lines and short(lines[-1]):
            lines.pop()
    out = []
    for l in lines:
        if l[-1:] not in ".!?:;\"')\u201d\u2019" and len(l.split()) <= 14:
            l += "."
        out.append(l)
    return "\n\n".join(out)


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind("\n\n", 0, limit)
    return text[: cut if cut > limit // 2 else limit] + "\n[…the rest of the window was cut off]"


def read_screen(limit: int = 3000, main_only: bool = False, whole_page: bool = False) -> dict:
    """Text of the window the owner is working in: {"app", "title", "text", "ms", "source"}. Raises ScreenError.
    main_only: just the body text (for reading aloud), without menus, tabs, sidebars and status bars.
    whole_page: the whole article/document through Windows accessibility, including what's scrolled out of view
    (falls back to OCR of the visible window when the app doesn't expose its text)."""
    t0 = time.perf_counter()
    w = target_window()
    if w.app.lower() in PRIVATE_APPS:
        raise ScreenError(f"{w.app} is a password or security window, so I won't read it")
    if whole_page and w.app.lower() not in VISIBLE_ONLY_APPS:
        try:
            page = _ocr.page_text(w.hwnd, limit + 2000)
        except ScreenError:
            page = {"kind": "none", "text": ""}
        text = tidy_page(page.get("text") or "", page.get("kind", "document"))
        if len(text) >= 150:
            return {"app": w.app, "title": w.title, "text": _cut(text, limit), "source": "page:" + page["kind"],
                    "ms": round((time.perf_counter() - t0) * 1000)}
    width, height, bgra = capture(w)
    tmp = DATA_DIR / "tmp" / f"screen-{os.getpid()}-{int(time.time() * 1000)}.bmp"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp.write_bytes(_bmp(width, height, bgra))
        lines = _ocr.read(tmp)
    finally:
        tmp.unlink(missing_ok=True)
    text = main_text(lines, height) if main_only else "\n".join(l["t"].strip() for l in lines if l["t"].strip())
    return {"app": w.app, "title": w.title, "text": _cut(text, limit), "source": "visible",
            "ms": round((time.perf_counter() - t0) * 1000)}


def ui_action(op: str, hwnd: int = 0, timeout: float = 10, **kw) -> dict:
    """Shared entry for iris/hands.py: accessibility find/click/focus through the resident worker."""
    return _ocr.act({"op": op, "hwnd": int(hwnd), **kw}, timeout)
