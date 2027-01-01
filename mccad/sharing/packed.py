"""Large snapshots use private temporary files with the same Outpace v1 wire format."""

import io
import mmap
import os
from tempfile import TemporaryFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from . import crypto

MEMORY = 32 * 1024**2
BLOCK = 4 * 1024**2


class Archive(mmap.mmap):
    """A read-only buffer that zipfile can seek without materializing a second copy."""

    def seekable(self):
        return True

    def seek(self, *args):
        super().seek(*args)
        return self.tell()


def finish(file):
    size = file.tell()
    if size <= MEMORY:
        file.seek(0)
        return file.read()
    file.flush()
    return Archive(file.fileno(), 0, access=mmap.ACCESS_READ)


def reader(data):
    return data if isinstance(data, Archive) else io.BytesIO(data)


def encrypt(key, data, context):
    if len(data) <= MEMORY:
        return crypto.encrypt(key, data, context)
    nonce = os.urandom(12)
    writer = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    writer.authenticate_additional_data(crypto.encode(context))
    with TemporaryFile() as file:
        file.write(nonce)
        for offset in range(0, len(data), BLOCK):
            file.write(writer.update(data[offset : offset + BLOCK]))
        file.write(writer.finalize())
        file.write(writer.tag)
        return finish(file)


def decrypt(key, data, context):
    if len(data) <= MEMORY:
        return crypto.decrypt(key, data, context)
    reader = Cipher(algorithms.AES(key), modes.GCM(data[:12], data[-16:])).decryptor()
    reader.authenticate_additional_data(crypto.encode(context))
    end = len(data) - 16
    # Do not return, parse or install any plaintext until the whole message authenticates.
    with TemporaryFile() as file:
        for offset in range(12, end, BLOCK):
            file.write(reader.update(data[offset : min(end, offset + BLOCK)]))
        try:
            file.write(reader.finalize())
        except InvalidTag as error:
            raise ValueError("Outpace snapshot authentication failed") from error
        return finish(file)
