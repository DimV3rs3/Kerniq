"""Low-level Win32 bindings via ctypes (stdlib only, zero new dependencies).

This module owns: library loading, DPI awareness, struct layouts, constants
and the virtual-key table. Higher executors (mouse, keyboard, windows,
clipboard, screenshot) build on top of it.

Coordinate contract: all coordinates are physical screen pixels (process is
made DPI-aware at load). The mouse executor converts to the SendInput
normalized 0..65535 space internally.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
from ctypes import (POINTER, Structure, Union, byref, c_char_p, c_int, c_long,
                    c_ulonglong, c_uint, c_ushort, c_void_p, windll)

if sys.platform != "win32":
    raise OSError("CIE Win32 execution layer is Windows-only")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# --- DPI awareness -------------------------------------------------------
# Physical pixel coordinates everywhere. Must run before any HWND/DC usage.
try:
    user32.SetProcessDPIAware()
except Exception:  # pragma: no cover — very old systems
    pass

# --- structures -----------------------------------------------------------


class POINT(Structure):
    _fields_ = [("x", c_long), ("y", c_long)]


class RECT(Structure):
    _fields_ = [("left", c_long), ("top", c_long), ("right", c_long), ("bottom", c_long)]


class MOUSEINPUT(Structure):
    _fields_ = [
        ("dx", c_long),
        ("dy", c_long),
        ("mouseData", c_uint),
        ("dwFlags", c_uint),
        ("time", c_uint),
        ("dwExtraInfo", c_void_p),
    ]


class KEYBDINPUT(Structure):
    _fields_ = [
        ("wVk", c_ushort),
        ("wScan", c_ushort),
        ("dwFlags", c_uint),
        ("time", c_uint),
        ("dwExtraInfo", c_void_p),
    ]


class HARDWAREINPUT(Structure):
    _fields_ = [("uMsg", c_uint), ("wParamL", c_ushort), ("wParamH", c_ushort)]


class _INPUT_UNION(Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(Structure):
    _fields_ = [("type", c_uint), ("union", _INPUT_UNION)]


class MONITORINFOEXW(Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wt.DWORD),
        ("szDevice", wt.WCHAR * 32),
    ]


class BITMAPINFOHEADER(Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", c_long),
        ("biHeight", c_long),
        ("biPlanes", c_ushort),
        ("biBitCount", c_ushort),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", c_long),
        ("biYPelsPerMeter", c_long),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class PROCESSENTRY32W(Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", c_void_p),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", c_long),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * 260),
    ]


# --- constants ----------------------------------------------------------------

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

#: Callback signature for EnumWindows/EnumChildWindows.
BOOL_ENUM_PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCODE = 0x0008

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9

SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_XVIRTUALSCREEN = 71
SM_YVIRTUALSCREEN = 72

BI_RGB = 0
DIB_RGB_COLORS = 0
SRCCOPY = 0x00CC0020

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

TH32CS_SNAPPROCESS = 0x00000002

WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000

GWL_EXSTYLE = -20

# --- function prototypes ------------------------------------------------------

user32.SendInput.restype = wt.UINT
user32.SendInput.argtypes = [wt.UINT, POINTER(INPUT), ctypes.c_int]
user32.GetSystemMetrics.restype = c_int
user32.GetSystemMetrics.argtypes = [c_int]
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowTextLengthW.restype = c_int
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.restype = c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, c_int]
user32.IsWindowVisible.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.IsWindow.argtypes = [wt.HWND]
user32.AttachThreadInput.restype = wt.BOOL
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.GetCurrentThreadId.argtypes = []
user32.IsIconic.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.GetWindowRect.restype = wt.BOOL
user32.GetWindowRect.argtypes = [wt.HWND, POINTER(RECT)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, POINTER(wt.DWORD)]
user32.SetForegroundWindow.restype = wt.BOOL
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.ShowWindow.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, c_int]
user32.MoveWindow.restype = wt.BOOL
user32.MoveWindow.argtypes = [wt.HWND, c_int, c_int, c_int, c_int, wt.BOOL]
user32.PostMessageW.restype = wt.BOOL
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.OpenClipboard.restype = wt.BOOL
user32.OpenClipboard.argtypes = [wt.HWND]
user32.CloseClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.IsClipboardFormatAvailable.restype = wt.BOOL
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.GetClipboardData.restype = c_void_p
user32.GetClipboardData.argtypes = [wt.UINT]
user32.SetClipboardData.restype = c_void_p
user32.SetClipboardData.argtypes = [wt.UINT, c_void_p]
user32.EnumWindows.restype = wt.BOOL
user32.EnumWindows.argtypes = [BOOL_ENUM_PROC, wt.LPARAM]
user32.EnumChildWindows.restype = wt.BOOL
user32.EnumChildWindows.argtypes = [wt.HWND, BOOL_ENUM_PROC, wt.LPARAM]
user32.GetClassNameW.restype = c_int
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, c_int]
user32.GetWindowLongW.restype = c_long
user32.GetWindowLongW.argtypes = [wt.HWND, c_int]
user32.SetWindowPos.restype = wt.BOOL
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, c_int, c_int, c_int, c_int, wt.UINT]
user32.GetCursorPos.restype = wt.BOOL
user32.GetCursorPos.argtypes = [POINTER(POINT)]

kernel32.GlobalAlloc.restype = c_void_p
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = c_void_p
kernel32.GlobalLock.argtypes = [c_void_p]
kernel32.GlobalUnlock.restype = wt.BOOL
kernel32.GlobalUnlock.argtypes = [c_void_p]
kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
kernel32.Process32FirstW.restype = wt.BOOL
kernel32.Process32FirstW.argtypes = [wt.HANDLE, POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wt.BOOL
kernel32.Process32NextW.argtypes = [wt.HANDLE, POINTER(PROCESSENTRY32W)]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.CloseHandle.argtypes = [wt.HANDLE]

def _first(libs, name):
    """Resolve a Win32 function from the first library that exports it.

    Some Windows builds forward GetDC/ReleaseDC through user32 instead of
    gdi32; resolving by availability keeps the layer portable across builds.
    """
    for lib in libs:
        try:
            return getattr(lib, name)
        except (AttributeError, OSError):
            continue
    raise AttributeError(f"No loaded library exports {name!r}")


GetDC = _first((gdi32, user32), "GetDC")
ReleaseDC = _first((gdi32, user32), "ReleaseDC")
GetDC.restype = wt.HDC
GetDC.argtypes = [wt.HWND]
ReleaseDC.restype = c_int
ReleaseDC.argtypes = [wt.HDC, wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, c_int, c_int]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.BitBlt.restype = wt.BOOL
gdi32.BitBlt.argtypes = [wt.HDC, c_int, c_int, c_int, c_int, wt.HDC, c_int, c_int, wt.DWORD]
gdi32.GetDIBits.restype = c_int
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, c_void_p, POINTER(BITMAPINFO), wt.UINT]
gdi32.DeleteDC.restype = wt.BOOL
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.DeleteObject.restype = wt.BOOL
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]

# --- virtual key table ---------------------------------------------------------

_SPECIAL_KEYS: dict[str, int] = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
    "shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12,
    "capslock": 0x14, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "select": 0x29, "print": 0x2A, "execute": 0x2B, "snapshot": 0x2C,
    "insert": 0x2D, "delete": 0x2E, "help": 0x2F,
    "lwin": 0x5B, "rwin": 0x5C, "apps": 0x5D, "sleep": 0x5F,
    "numpad0": 0x60, "numpad1": 0x61, "numpad2": 0x62, "numpad3": 0x63,
    "numpad4": 0x64, "numpad5": 0x65, "numpad6": 0x66, "numpad7": 0x67,
    "numpad8": 0x68, "numpad9": 0x69,
    "multiply": 0x6A, "add": 0x6B, "separator": 0x6C, "subtract": 0x6D,
    "decimal": 0x6E, "divide": 0x6F,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74,
    "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79,
    "f11": 0x7A, "f12": 0x7B, "f13": 0x7C, "f14": 0x7D, "f15": 0x7E,
    "f16": 0x7F, "f17": 0x80, "f18": 0x81, "f19": 0x82, "f20": 0x83,
    "f21": 0x84, "f22": 0x85, "f23": 0x86, "f24": 0x87,
    "numlock": 0x90, "scrolllock": 0x91,
    "lshift": 0xA0, "rshift": 0xA1, "lctrl": 0xA2, "rctrl": 0xA3,
    "lalt": 0xA4, "ralt": 0xA5,
    "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
    "media_next_track": 0xB0, "media_prev_track": 0xB1, "media_stop": 0xB2,
    "media_play_pause": 0xB3,
    "launch_mail": 0xB4, "launch_media": 0xB5,
    "oem_plus": 0xBB, "oem_comma": 0xBC, "oem_minus": 0xBD,
    "oem_period": 0xBE, "oem_2": 0xBF, "oem_3": 0xC0,
    "oem_4": 0xDB, "oem_5": 0xDC, "oem_6": 0xDD,
    "oem_open_bracket": 0xDD, "oem_pipe": 0xDC, "oem_close_bracket": 0xDD,
    "oem_semicolon": 0xBA, "oem_quote": 0xDE,
    "vk_oem_clear": 0xFE,
}

# Extended keys that need KEYEVENTF_EXTENDEDKEY (nav cluster etc.)
_EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E,
    0x5B, 0x5C, 0x5D, 0x6A, 0x6B, 0x6D, 0x6E, 0x6F,
    0x90, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0xB0, 0xB1, 0xB2, 0xB3,
}


def vk_for(name: str) -> int:
    """Resolve a key name to a virtual-key code.

    Accepts: single character ("a", "5"), special names ("enter", "f5",
    "left", "ctrl"), or raw hex ("0x41").
    """
    name = name.strip()
    if not name:
        raise ValueError("Empty key name")
    if len(name) == 1:
        ch = name.lower()
        if "a" <= ch <= "z":
            return ord(ch.upper())
        if "0" <= ch <= "9":
            return ord(ch)  # VK 0x30..0x39
    lower = name.lower()
    if lower in _SPECIAL_KEYS:
        return _SPECIAL_KEYS[lower]
    if lower.startswith("0x"):
        try:
            return int(lower, 16) & 0xFF
        except ValueError as exc:
            raise ValueError(f"Invalid hex VK: {name}") from exc
    raise ValueError(f"Unknown key name: {name!r}")


def is_extended(vk: int) -> bool:
    return vk in _EXTENDED_VKS


def last_error() -> int:
    return ctypes.get_last_error()


def check_bool(result: int, what: str) -> bool:
    """Raise OSError with last-error info when a BOOL API returns 0."""
    if not result:
        err = last_error()
        raise OSError(f"{what} failed (Win32 error {err})")
    return True


# --- input primitives ---------------------------------------------------------


def send_input(*inputs: INPUT) -> None:
    """Dispatch INPUT events. Raises OSError on failure."""
    if not inputs:
        return
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise OSError(f"SendInput sent {sent}/{len(inputs)} events (Win32 error {last_error()})")


def mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi = MOUSEINPUT(dx, dy, data, flags, 0, None)
    return inp


def key_input(vk: int, flags: int = 0, unicode_char: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    if unicode_char:
        inp.union.ki = KEYBDINPUT(0, unicode_char, flags | KEYEVENTF_UNICODE, 0, None)
    else:
        ext = KEYEVENTF_EXTENDEDKEY if is_extended(vk) else 0
        inp.union.ki = KEYBDINPUT(vk, 0, flags | ext, 0, None)
    return inp


def virtual_screen_rect() -> RECT:
    r = RECT()
    r.left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    r.top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    r.right = r.left + user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    r.bottom = r.top + user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return r


def get_cursor_pos() -> POINT:
    p = POINT()
    check_bool(user32.GetCursorPos(byref(p)), "GetCursorPos")
    return p


# --- resource monitoring (stage 14) -----------------------------------------


class FILETIME(Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


class MEMORYSTATUSEX(Structure):
    _fields_ = [
        ("dwLength", wt.DWORD),
        ("dwMemoryLoad", wt.DWORD),
        ("ullTotalPhys", c_ulonglong),
        ("ullAvailPhys", c_ulonglong),
        ("ullTotalPageFile", c_ulonglong),
        ("ullAvailPageFile", c_ulonglong),
        ("ullTotalVirtual", c_ulonglong),
        ("ullAvailVirtual", c_ulonglong),
        ("ullAvailExtendedVirtual", c_ulonglong),
    ]


class PROCESS_MEMORY_COUNTERS(Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


#: Access right sufficient for GetProcessTimes/GetProcessMemoryInfo on our own
#: and most user processes; protected/system processes may refuse (handled).
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

psapi = ctypes.WinDLL("psapi", use_last_error=True)

kernel32.GlobalMemoryStatusEx.restype = wt.BOOL
kernel32.GlobalMemoryStatusEx.argtypes = [POINTER(MEMORYSTATUSEX)]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.GetProcessTimes.restype = wt.BOOL
kernel32.GetProcessTimes.argtypes = [
    wt.HANDLE, POINTER(FILETIME), POINTER(FILETIME), POINTER(FILETIME), POINTER(FILETIME),
]
psapi.GetProcessMemoryInfo.restype = wt.BOOL
psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, POINTER(PROCESS_MEMORY_COUNTERS), wt.DWORD]


def filetime_to_100ns(ft: FILETIME) -> int:
    """Combine a FILETIME into a single 100-nanosecond counter value."""
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def system_memory() -> dict:
    """GlobalMemoryStatusEx snapshot (bytes + load percent)."""
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not kernel32.GlobalMemoryStatusEx(byref(status)):
        raise OSError(f"GlobalMemoryStatusEx failed (Win32 error {last_error()})")
    return {
        "memory_load_percent": int(status.dwMemoryLoad),
        "total_phys": int(status.ullTotalPhys),
        "avail_phys": int(status.ullAvailPhys),
        "total_pagefile": int(status.ullTotalPageFile),
        "avail_pagefile": int(status.ullAvailPageFile),
        "total_virtual": int(status.ullTotalVirtual),
        "avail_virtual": int(status.ullAvailVirtual),
    }


def process_times(pid: int) -> dict | None:
    """Return kernel/user/creation times in 100ns units, or None when the
    process cannot be opened (protected, exited, or access denied)."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        creation, exit_, kernel, user = (FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(handle, byref(creation), byref(exit_),
                                        byref(kernel), byref(user)):
            return None
        return {
            "creation_100ns": filetime_to_100ns(creation),
            "exit_100ns": filetime_to_100ns(exit_),
            "kernel_100ns": filetime_to_100ns(kernel),
            "user_100ns": filetime_to_100ns(user),
        }
    finally:
        kernel32.CloseHandle(handle)


def process_memory(pid: int) -> dict | None:
    """Working-set / pagefile usage via GetProcessMemoryInfo, or None."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        if not psapi.GetProcessMemoryInfo(handle, byref(counters), ctypes.sizeof(counters)):
            return None
        return {
            "page_fault_count": int(counters.PageFaultCount),
            "peak_working_set": int(counters.PeakWorkingSetSize),
            "working_set": int(counters.WorkingSetSize),
            "pagefile_usage": int(counters.PagefileUsage),
            "peak_pagefile_usage": int(counters.PeakPagefileUsage),
        }
    finally:
        kernel32.CloseHandle(handle)