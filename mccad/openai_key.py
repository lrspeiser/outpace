"""Explicit, device-only OpenAI API billing for desktop Codex sessions."""

import base64
import ctypes as ct
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import httpx


class KeyProblem(ValueError):
    """Only fixed, safe messages may cross the desktop bridge."""


def directory():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "Outpace" / "OpenAI"
    return Path.home() / "Library/Application Support/McCAD/OpenAI"


def active():
    return (directory() / "credential").is_file()


def _keychain(action, secret=b""):
    # Use Security.framework directly. The security command would expose the
    # password in process arguments. Never print OS diagnostics or key bytes.
    lib = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    service, account = b"is.outpace.desktop.openai", b"OpenAI API"
    args = (None, len(service), service, len(account), account)
    length, data, item = ct.c_uint32(), ct.c_void_p(), ct.c_void_p()
    status = lib.SecKeychainFindGenericPassword(
        *args, ct.byref(length), ct.byref(data), ct.byref(item)
    )
    try:
        if status == -25300:  # errSecItemNotFound
            if action == "remove":
                return
            if action == "save":
                status = lib.SecKeychainAddGenericPassword(*args, len(secret), secret, None)
        elif status == 0:
            if action == "load":
                return ct.string_at(data, length.value)
            if action == "remove":
                status = lib.SecKeychainItemDelete(item)
            else:
                status = lib.SecKeychainItemModifyAttributesAndData(item, None, len(secret), secret)
        if status:
            raise KeyProblem("Unlock your Mac login keychain and allow Outpace access, then retry.")
    finally:
        if data:
            lib.SecKeychainItemFreeContent(None, data)
        if item:
            ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation").CFRelease(
                item
            )


def _vault(action, value=b""):
    if sys.platform == "darwin":
        return _keychain(action, value)
    if os.name == "nt":
        from grotto_sdk.windows_storage import protect

        if action != "remove":
            return protect(value, read=action == "load")
        return None
    raise KeyProblem("OpenAI key storage requires macOS or Windows.")


def _parse(value):
    key = value.strip() if isinstance(value, str) else ""
    if not re.fullmatch(r"sk-[A-Za-z0-9_-]{20,500}", key) or key.startswith("sk-admin-"):
        raise KeyProblem("Paste a complete OpenAI project API key starting with sk-.")
    return key


MODELS = {
    "sol": "gpt-6.2-sol",
    "terra": "gpt-6.1-terra",
    "luna": "gpt-6-luna",
    "astra": "gpt-6.3-astra",
}


def settings():
    try:
        info = json.loads((directory() / "credential").read_bytes())
        if info["model"] in MODELS:
            return info
    except (ValueError, KeyError, TypeError, OSError):
        pass
    raise KeyProblem("Reconnect or remove your OpenAI key in AI setup.")


def validate(value, model):
    key = _parse(value)
    if not isinstance(model, str) or model not in MODELS:
        raise KeyProblem("Select an OpenAI model.")
    try:
        response = httpx.get(
            "https://api.openai.com/v1/models",
            headers={"Authorization": "Bearer " + key},
            follow_redirects=False,
            trust_env=False,
            timeout=12,
        )
    except httpx.HTTPError:
        raise KeyProblem("Couldn’t reach OpenAI. Check your connection and retry.") from None
    if response.status_code == 401:
        raise KeyProblem("OpenAI rejected this key. Check the key or create a replacement.")
    if response.status_code == 403:
        raise KeyProblem("Allow model listing and Responses access for this project key.")
    if response.status_code == 429:
        raise KeyProblem("OpenAI reported a limit. Check API billing and limits, then retry.")
    try:
        if response.status_code == 200:
            models = {m["id"] for m in response.json()["data"]}
            if MODELS[model] not in models:
                raise KeyProblem(
                    "This key cannot use that model. Choose another or check project permissions."
                )
            return key
    except KeyProblem:
        raise
    except (TypeError, ValueError, KeyError):
        pass
    raise KeyProblem("Couldn’t verify model access with OpenAI. Try again later.")


def activate(value, model):
    key = validate(value, model)
    folder = directory()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        tmp = Path(f.name)
        try:
            # Only a presence marker on Mac, current-user DPAPI ciphertext on Windows.
            protected = _vault("save", key.encode()) or b""
            f.write(
                json.dumps(
                    {"model": model, "protected": base64.b64encode(protected).decode()}
                ).encode()
            )
            f.close()
            tmp.replace(folder / "credential")
        finally:
            tmp.unlink(missing_ok=True)


def remove():
    if active():
        _vault("remove")
        (directory() / "credential").unlink(missing_ok=True)


def load():
    if not active():
        return None
    try:
        data = base64.b64decode(settings()["protected"], validate=True)
        return _parse(_vault("load", data).decode("ascii"))
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        raise KeyProblem(
            "Couldn’t open your saved API key. Reconnect or remove it in AI setup."
        ) from None


def environment(env, key):
    # Separate thread store for each key, away from the user's ChatGPT login,
    # custom endpoints, hooks and MCP services. Never change the parent process.
    binding = hashlib.sha256(("Outpace API v1|" + key).encode()).hexdigest()
    home = directory() / binding
    home.mkdir(mode=0o700, exist_ok=True, parents=True)
    return {
        **{k: v for k, v in env.items() if not k.startswith(("CODEX_", "OPENAI_"))},
        "CODEX_HOME": str(home),
        "CODEX_API_KEY": key,
    }


async def login(server, key):
    # The app-server must have ephemeral credential storage before this call.
    try:
        await server.call("account/login/start", type="apiKey", apiKey=key)
        account = await server.call("account/read", refreshToken=False)
        if (account.get("account") or {}).get("type") == "apiKey":
            return
    except (ValueError, OSError, RuntimeError):
        pass
    raise KeyProblem("Codex could not use API billing. Update Codex and reconnect your key.")


def failure(message):
    text = str(message).lower()
    if any(x in text for x in ("quota", "429", "limit", "billing")):
        return KeyProblem("OpenAI API limit reached. Check the key’s billing and usage limits.")
    if any(x in text for x in ("401", "403", "invalid_api_key", "unauthorized")):
        return KeyProblem("OpenAI denied access. Check your key and model permissions in AI setup.")
    return KeyProblem("OpenAI API request failed. Check your key, connection and API billing.")
