"""Windows distribution only. File locks are released by the OS on close or process exit."""

import ctypes
import msvcrt
from ctypes import wintypes

LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8


class Overlapped(ctypes.Structure):
    _fields_ = [
        ("internal", ctypes.c_size_t),
        ("high", ctypes.c_size_t),
        ("offset", wintypes.DWORD),
        ("upper", wintypes.DWORD),
        ("event", wintypes.HANDLE),
    ]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)


def flock(file, mode):
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(file if isinstance(file, int) else file.fileno()))
    # A single sentinel byte beyond EOF coordinates readers and writers without
    # interfering with a reader's actual file bytes on Windows.
    overlap = Overlapped(upper=0x7FFFFFFF)
    if mode == LOCK_UN:
        ok = kernel.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(overlap))
    else:
        flags = (2 if mode & LOCK_EX else 0) | (1 if mode & LOCK_NB else 0)
        ok = kernel.LockFileEx(handle, flags, 0, 1, 0, ctypes.byref(overlap))
    if not ok:
        code = ctypes.get_last_error()
        if code == 33:
            raise BlockingIOError("Another Outpace process holds this lock")
        raise ctypes.WinError(code)
