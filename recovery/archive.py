"""Authenticated streaming archive. Never open the staged SQLite file before finalize()."""
import base64
import hashlib
import json
import os
from pathlib import Path
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MAGIC = b"KAIRO-R1"
BLOCK = 1024 * 1024
MAX_MANIFEST = 16 * BLOCK


def backup_key():
    encoded = os.environ.get("BACKUP_KEY")
    if encoded is None:
        encoded = (Path(__file__).resolve().parents[1] / "private" / "backup.key").read_bytes().strip()
    key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    if len(key) != 32:
        raise ValueError("Invalid backup key")
    return key


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(BLOCK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pack(database, archive, manifest, key):
    metadata = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    if len(metadata) > MAX_MANIFEST:
        raise ValueError("Manifest too large")
    nonce = os.urandom(12)
    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(MAGIC)
    with database.open("rb") as src, archive.open("xb") as dst:
        dst.write(MAGIC + nonce)
        for block in iter(lambda: src.read(BLOCK), b""):
            dst.write(cipher.update(block))
        dst.write(cipher.update(metadata + struct.pack(">I", len(metadata))))
        dst.write(cipher.finalize() + cipher.tag)
        dst.flush()
        os.fsync(dst.fileno())


def unpack(archive, database, key, expected=None):
    digest = hashlib.sha256()
    with archive.open("rb") as src, database.open("xb+") as dst:
        header = src.read(len(MAGIC)+12)
        if not header.startswith(MAGIC):
            raise ValueError("Unknown format")
        digest.update(header)
        cipher = Cipher(algorithms.AES(key), modes.GCM(header[len(MAGIC):])).decryptor()
        cipher.authenticate_additional_data(MAGIC)
        tail = b""
        for block in iter(lambda: src.read(BLOCK), b""):
            digest.update(block)
            data = tail + block
            dst.write(cipher.update(data[:-16]))
            tail = data[-16:]
        dst.write(cipher.finalize_with_tag(tail))
        if expected and digest.hexdigest() != expected.lower():
            raise ValueError("Wrong archive")
        end = dst.tell()
        dst.seek(end-4)
        size, = struct.unpack(">I", dst.read(4))
        if not 0 < size <= min(MAX_MANIFEST, end-4):
            raise ValueError("Invalid metadata")
        dst.seek(end-4-size)
        manifest = json.loads(dst.read(size))
        dst.truncate(end-4-size)
        dst.flush()
        os.fsync(dst.fileno())
    if sha256(database) != manifest["database_sha256"]:
        raise ValueError("Database mismatch")
    return manifest, digest.hexdigest()
