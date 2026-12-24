"""Private local adapter. No public URL and no client-controlled storage paths."""
import hashlib
import re
import stat
import subprocess
import zipfile
from io import BytesIO
from pathlib import Path
from unicodedata import category

from django.conf import settings
from PIL import Image
from rest_framework.exceptions import APIException, UnsupportedMediaType, ValidationError


class Unavailable(APIException):
    status_code = 503
    default_code = "file_unavailable"
    default_detail = "Private file storage is unavailable."


class TooLarge(APIException):
    status_code = 413
    default_code = "file_too_large"
    default_detail = "Upload one file of at most 10 MiB."


TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "txt": "text/plain",
         "csv": "text/csv", "pdf": "application/pdf", "zip": "application/zip"}


def safe_name(name):
    return (0 < len(name) <= 255 and name == name.strip() and not name.startswith(".")
            and not any(c in '<>:"/\\|?*' or category(c).startswith("C") for c in name))


def valid_archive(data):
    # Inspect metadata only. Never extract, execute or recursively open entries.
    if not data.startswith(b"PK\x03\x04") or data.count(b"PK\x01\x02") > 200:
        return False
    with zipfile.ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if not 1 <= len(entries) <= 200 or sum(e.file_size for e in entries) > 50 * 1024**2:
            return False
        for entry in entries:
            if (entry.flag_bits & 1 or entry.file_size > 100 * max(entry.compress_size, 1)
                    or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or not all(safe_name(p) for p in entry.orig_filename.rstrip("/").split("/"))
                    or not entry.is_dir() and Path(entry.filename).suffix.lower()[1:] not in TYPES.keys() - {"zip"}):
                return False
            with archive.open(entry):
                pass  # Check local header consistency without expanding the file.
        return any(not e.is_dir() for e in entries)


def valid_structure(mime, data):
    if mime.startswith("text/"):
        text = data.decode("utf-8-sig")
        return (bool(text.strip()) and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text)
                and not re.search(r"<\s*(?:!doctype|/?[a-z]|\?xml)|^\s*(?:#!|MZ)", text, re.I))
    if mime == "application/zip":
        return valid_archive(data)
    if mime == "application/pdf":
        return (re.match(rb"%PDF-(?:1\.[0-7]|2\.0)\s", data) and data.rstrip().endswith(b"%%EOF")
                and b"startxref" in data and b"/Catalog" in data and b"/Encrypt" not in data
                and not re.search(rb"/(JavaScript|JS|Launch|EmbeddedFile)\b", data))
    fmt = "PNG" if mime == "image/png" else "JPEG"
    with Image.open(BytesIO(data), formats=[fmt]) as image:
        if image.width * image.height > 16000000 or getattr(image, "is_animated", False):
            return False
        image.verify()
    with Image.open(BytesIO(data), formats=[fmt]) as image:
        image.load()
    return data.endswith(b"IEND\xaeB\x60\x82" if fmt == "PNG" else b"\xff\xd9")


def inspect_file(file):
    if not safe_name(file.name):
        raise ValidationError({"file": ["Invalid filename."]})
    mime = TYPES.get(Path(file.name).suffix.lower()[1:])
    if not mime or file.content_type != mime:
        raise UnsupportedMediaType("unsupported file or MIME mismatch")
    digest = hashlib.sha256()
    size = 0
    for chunk in file.chunks():
        size += len(chunk)
        if size > settings.MAX_FILE_BYTES:
            raise TooLarge()
        digest.update(chunk)
    file.seek(0)
    try:
        valid = size and valid_structure(mime, file.read(settings.MAX_FILE_BYTES + 1))
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError, zipfile.BadZipFile,
            RuntimeError, EOFError, OverflowError):
        valid = False
    if not valid:
        raise ValidationError({"file": ["Invalid or unsupported file content."]})
    return dict(original_name=file.name, size_bytes=size, content_type=mime, sha256=digest.hexdigest())


def root():
    if settings.PRIVATE_FILE_ROOT is None:
        raise Unavailable()
    return settings.PRIVATE_FILE_ROOT


def path(row):
    if not re.fullmatch("[a-f0-9]{32}", row.storage_key):
        raise Unavailable()
    return root() / row.storage_key


def store(row, file):
    root().mkdir(mode=0o700, parents=True, exist_ok=True)
    # Exclusive creation prevents a retry from overwriting a historical version.
    with path(row).open("xb") as target:
        for chunk in file.chunks():
            target.write(chunk)


def verified(row):
    with path(row).open("rb") as source:
        data = source.read(settings.MAX_FILE_BYTES + 1)
    if len(data) != row.size_bytes or hashlib.sha256(data).hexdigest() != row.sha256:
        raise OSError("File integrity check failed")
    return data


def accept_local(row):
    data = verified(row)
    if not valid_structure(row.content_type, data):
        return False
    if settings.CLAMDSCAN is None:
        return True  # Development/test. Production requires a scanner to enable storage.
    # Pass verified bytes, never a user-controlled path. Only a clean exit releases a file.
    try:
        result = subprocess.run(
            [str(settings.CLAMDSCAN), "--stream", "--no-summary", "-"],
            input=data, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise Unavailable() from exc
    if result.returncode != 0:
        raise Unavailable()
    return True
