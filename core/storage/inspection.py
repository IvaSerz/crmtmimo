import io
import json
import re
import unicodedata
from pathlib import PurePath

from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

IMAGES = {".png": "PNG", ".jpeg": "JPEG", ".jpg": "JPEG"}
TEXT = {".txt", ".csv", ".tsv", ".md", ".json"}


def clean_name(name):
    name = unicodedata.normalize("NFC", name)
    if (not 1 <= len(name) <= 150 or name.startswith(".") or name != name.strip()
            or any(unicodedata.category(c).startswith("C") or c in '/\\:*?"<>|' for c in name)
            or PurePath(name).suffix.lower() not in TEXT | set(IMAGES)):
        raise ValidationError("Unsupported file name or extension")
    return name


def acceptable(name, data):
    suffix = PurePath(name).suffix.lower()
    if suffix in IMAGES:
        try:
            expected = IMAGES[suffix]
            ending = b"IEND\xaeB`\x82" if expected == "PNG" else b"\xff\xd9"
            if not data.endswith(ending):
                return False
            with Image.open(io.BytesIO(data), formats=[expected]) as image:
                if image.width * image.height > 8_000_000 or getattr(image, "n_frames", 1) != 1:
                    return False
                image.verify()
            with Image.open(io.BytesIO(data), formats=[expected]) as image:
                image.load()
            return True
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError,
                SyntaxError, OverflowError):
            return False
    if suffix not in TEXT or data.startswith((b"MZ", b"%PDF", b"PK\x03\x04")):
        return False
    try:
        text = data.decode("utf-8-sig")
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]|<\s*(script|svg|html|iframe|object)\b",
                     text, re.IGNORECASE):
            return False
        if suffix == ".json":
            json.loads(text)
    except (ValueError, RecursionError):
        return False
    return True
