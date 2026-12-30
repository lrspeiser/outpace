"""Protect the local device key using current-user Windows Data Protection."""

import ctypes
from ctypes import wintypes


class Blob(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("data", ctypes.c_void_p)]


def protect(data, *, read=False):
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    source = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.addressof(source))
    result = Blob()
    fn = api.CryptUnprotectData if read else api.CryptProtectData
    # No machine scope and no unattended credential prompts.
    if not fn(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(result)):
        raise ValueError(
            "Windows could not access this device key. Use the original Windows account."
        )
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        kernel.LocalFree(ctypes.c_void_p(result.data))
