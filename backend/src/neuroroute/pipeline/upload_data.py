"""Shared base64 decoding for uploaded files (document, audio)."""

import base64
import binascii
import re

from neuroroute.pipeline.errors import InputError

_DATA_URL = re.compile(r"^data:[\w/+.;=-]*;base64,", re.IGNORECASE)


def decode_upload(data: str, max_mb: float, what: str) -> bytes:
    """base64 (a `data:...;base64,` prefix is allowed) -> bytes. The size is
    checked on the base64 text first, so a huge upload is refused before decoding."""
    if not isinstance(data, str):
        raise InputError(f"{what} must be a base64 string")
    data = _DATA_URL.sub("", data.strip(), count=1)
    max_bytes = int(max_mb * 1024 * 1024)
    if len(data) > max_bytes * 4 // 3 + 4:
        raise InputError(f"{what} too large (max {max_mb:g} MB)", status_code=413)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise InputError(f"{what} is not valid base64") from None
    if not raw:
        raise InputError(f"{what} is empty")
    if len(raw) > max_bytes:
        raise InputError(f"{what} too large (max {max_mb:g} MB)", status_code=413)
    return raw
