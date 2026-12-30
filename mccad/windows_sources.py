"""Read-only access to a folder explicitly granted by the Windows picker."""

import ctypes
import msvcrt
import os
import stat
from contextlib import ExitStack
from ctypes import wintypes
from pathlib import Path

from .project_sources import LIMIT, listing

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
create = kernel.CreateFileW
create.restype = wintypes.HANDLE
create.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
final_path = kernel.GetFinalPathNameByHandleW
final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
final_path.restype = wintypes.DWORD


def hold(stack, path):
    # Open the reparse point itself and keep each ancestor open without sharing delete.
    handle = create(str(path), 0x80000000, 1, None, 3, 0x02200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    stack.callback(os.close, fd)
    buffer = ctypes.create_unicode_buffer(32768)
    length = final_path(handle, buffer, len(buffer), 0)
    if not 0 < length < len(buffer) or buffer.value != "\\\\?\\" + str(path):
        raise ValueError("Select a local folder without redirects.")
    if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Linked files cannot be read through a project connection.")
    return fd


def fetch(grant, segments, query):
    path = Path(grant.root)
    if len(path.drive) != 2 or any(
        ":" in s or s.endswith((" ", ".")) or Path(s).is_reserved() for s in segments
    ):
        raise ValueError("Use a local drive and visible file names.")
    with ExitStack() as stack:
        fd = hold(stack, path)
        info = path.stat()
        if f"{info.st_dev}:{info.st_ino}" != grant.identity:
            raise ValueError("The selected item was replaced. Reconnect it.")
        for part in segments:
            path /= part
            fd = hold(stack, path)
        if query.action == "browse" and path.is_dir():
            with os.scandir(path) as items:
                return listing(
                    (
                        (
                            e.name,
                            e.is_dir(follow_symlinks=False),
                            e.stat(follow_symlinks=False).st_size,
                        )
                        for e in items
                        if not e.name.startswith(".")
                        and not e.stat(follow_symlinks=False).st_file_attributes
                        & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    ),
                    query,
                )
        if not path.is_file() or query.action == "browse":
            raise ValueError("Use browse for folders and read or stage for a file.")
        if os.fstat(fd).st_size > LIMIT:
            raise ValueError("This source exceeds 32 MiB. Open large CAD directly in Outpace.")
        with os.fdopen(os.dup(fd), "rb") as file:
            return file.read(LIMIT + 1)
