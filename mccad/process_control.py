"""Operations for an owned worker process or its process group."""

import os
import signal


def check_process(pid):
    if os.name != "nt":
        return os.kill(pid, 0)
    # os.kill(pid, 0) terminates a process on Windows.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        code = ctypes.get_last_error()
        if code == 87:
            raise ProcessLookupError(pid)
        raise ctypes.WinError(code)
    handle = wintypes.HANDLE(handle)
    try:
        state = kernel.WaitForSingleObject(handle, 0)
        if state == 0:
            raise ProcessLookupError(pid)
        if state != 258:  # WAIT_TIMEOUT
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)


def stop_worker(child, *, force=False):
    if os.name == "nt":
        import subprocess
        from pathlib import Path

        if child.returncode is not None:
            return
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        result = subprocess.run(
            [str(taskkill), "/PID", str(child.pid), "/T", "/F"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        if result.returncode and child.returncode is None:
            child.kill()
    else:
        os.killpg(child.pid, signal.SIGKILL if force else signal.SIGTERM)
