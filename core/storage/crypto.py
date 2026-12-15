"""Small-object adapter. Authenticate the full payload before returning any bytes."""
import base64
import hashlib
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings


class Damaged(Exception):
    pass


class KeyUnavailable(Exception):
    pass


def _cipher(blob, writing=False):
    if not settings.STORAGE_KEY:
        raise KeyUnavailable
    try:
        key = base64.b64decode(settings.STORAGE_KEY, altchars=b"-_", validate=True)
    except ValueError:
        raise KeyUnavailable from None
    if len(key) != 32:
        raise KeyUnavailable
    key_id = hashlib.sha256(key).hexdigest()[:32]
    if writing:
        blob.key_id = key_id
    elif key_id != blob.key_id:
        raise KeyUnavailable
    return AESGCM(key)


def _aad(blob):
    return json.dumps(["blob.v1", str(blob.pk), str(blob.organization_id), str(blob.team_id),
                       str(blob.uploader_id), blob.name, blob.size, blob.sha256],
                      separators=(",", ":")).encode()


def encrypt(blob, content):
    nonce = os.urandom(12)
    return nonce + _cipher(blob, writing=True).encrypt(nonce, content, _aad(blob))


def decrypt(blob):
    payload = bytes(blob.ciphertext)
    if len(payload) != blob.size + 28:
        raise Damaged
    try:
        data = _cipher(blob).decrypt(payload[:12], payload[12:], _aad(blob))
    except InvalidTag:
        raise Damaged from None
    if len(data) != blob.size or hashlib.sha256(data).hexdigest() != blob.sha256:
        raise Damaged
    return data
