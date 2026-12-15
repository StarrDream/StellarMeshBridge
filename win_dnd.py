"""
Native Windows Drag-and-Drop (WM_DROPFILES) support for Tkinter via ctypes.
Zero third-party dependencies, x64-safe, Unicode/CJK path safe, UIPI-aware.

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
from typing import Callable, Optional

WM_DESTROY = 0x0002
WM_COPYGLOBALDATA = 0x0049
WM_COPYDATA = 0x004A
WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
MSGFLT_ALLOW = 1

IS_64BIT = ctypes.sizeof(ctypes.c_void_p) == 8
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t

WNDPROCTYPE = ctypes.WINFUNCTYPE(
    LRESULT,
    wintypes.HWND,
    wintypes.UINT,
    WPARAM,
    LPARAM,
)


def _setup_win32_apis():
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32

    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND

    if IS_64BIT:
        set_wnd_proc = user32.SetWindowLongPtrW
        set_wnd_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_wnd_proc.restype = ctypes.c_void_p
    else:
        set_wnd_proc = user32.SetWindowLongW
        set_wnd_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        set_wnd_proc.restype = ctypes.c_long

    user32.CallWindowProcW.argtypes = [
        ctypes.c_void_p,
        wintypes.HWND,
        wintypes.UINT,
        WPARAM,
        LPARAM,
    ]
    user32.CallWindowProcW.restype = LRESULT

    shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    shell32.DragAcceptFiles.restype = None

    shell32.DragQueryFileW.argtypes = [
        ctypes.c_void_p,
        wintypes.UINT,
        wintypes.LPWSTR,
        wintypes.UINT,
    ]
    shell32.DragQueryFileW.restype = wintypes.UINT

    shell32.DragFinish.argtypes = [ctypes.c_void_p]
    shell32.DragFinish.restype = None

    if hasattr(user32, "ChangeWindowMessageFilterEx"):
        user32.ChangeWindowMessageFilterEx.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        user32.ChangeWindowMessageFilterEx.restype = wintypes.BOOL

    return user32, shell32, set_wnd_proc


def extract_dropped_paths(hdrop: int) -> list[Path]:
    """Read all Unicode file/directory paths from a Win32 HDROP handle."""
    _, shell32, _ = _setup_win32_apis()
    hdrop_ptr = ctypes.c_void_p(hdrop)
    count = shell32.DragQueryFileW(hdrop_ptr, 0xFFFFFFFF, None, 0)
    paths: list[Path] = []
    for idx in range(count):
        length = shell32.DragQueryFileW(hdrop_ptr, idx, None, 0)
        if length <= 0:
            continue
        buf = ctypes.create_unicode_buffer(length + 1)
        shell32.DragQueryFileW(hdrop_ptr, idx, buf, length + 1)
        if buf.value:
            paths.append(Path(buf.value))
    return paths


class WinDropTarget:
    """
    Attach native Windows Explorer file/folder drag-and-drop to a Tkinter root window.
    Keep a reference to this object for the lifetime of the window.
    """

    def __init__(self, root, on_drop: Callable[[list[Path]], None]) -> None:
        self._root = root
        self._on_drop = on_drop
        self._hwnd: Optional[int] = None
        self._orig_wndproc: Optional[int] = None
        self._new_wndproc_ref = None
        self._enabled = False

        if os.name != "nt":
            return

        self._user32, self._shell32, self._set_wnd_proc = _setup_win32_apis()
        self._attach()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def hwnd(self) -> Optional[int]:
        return self._hwnd

    def _attach(self) -> None:
        self._root.update_idletasks()
        inner_hwnd = self._root.winfo_id()
        top_hwnd = self._user32.GetParent(inner_hwnd)
        target_hwnd = int(top_hwnd) if top_hwnd else int(inner_hwnd)
        if not target_hwnd:
            return

        self._hwnd = target_hwnd
        self._shell32.DragAcceptFiles(target_hwnd, True)

        # Allow WM_DROPFILES even when elevated (Admin) while Explorer is normal user
        if hasattr(self._user32, "ChangeWindowMessageFilterEx"):
            for msg in (WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA):
                try:
                    self._user32.ChangeWindowMessageFilterEx(target_hwnd, msg, MSGFLT_ALLOW, None)
                except Exception:
                    pass

        def _wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_DROPFILES:
                paths: list[Path] = []
                try:
                    paths = extract_dropped_paths(wparam)
                finally:
                    self._shell32.DragFinish(ctypes.c_void_p(wparam))
                if paths:
                    try:
                        self._root.after(0, lambda p=paths: self._on_drop(p))
                    except Exception:
                        pass
                return 0

            if msg == WM_DESTROY:
                orig = self._orig_wndproc
                self.detach()
                if orig:
                    return self._user32.CallWindowProcW(
                        ctypes.c_void_p(orig),
                        hwnd,
                        msg,
                        wparam,
                        lparam,
                    )
                return 0

            if self._orig_wndproc:
                return self._user32.CallWindowProcW(
                    ctypes.c_void_p(self._orig_wndproc),
                    hwnd,
                    msg,
                    wparam,
                    lparam,
                )
            return 0

        self._new_wndproc_ref = WNDPROCTYPE(_wnd_proc)
        new_ptr = ctypes.cast(self._new_wndproc_ref, ctypes.c_void_p).value
        orig = self._set_wnd_proc(target_hwnd, GWLP_WNDPROC, new_ptr)
        if orig:
            self._orig_wndproc = int(orig)
            self._enabled = True

    def detach(self) -> None:
        if not self._hwnd or not self._orig_wndproc:
            return
        try:
            self._set_wnd_proc(self._hwnd, GWLP_WNDPROC, self._orig_wndproc)
        except Exception:
            pass
        try:
            self._shell32.DragAcceptFiles(self._hwnd, False)
        except Exception:
            pass
        self._orig_wndproc = None
        self._enabled = False
