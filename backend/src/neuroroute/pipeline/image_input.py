"""Image cleaner (T-04.01, SPEC-04 story 9): base64 -> small, private image.

- Type check by the bytes (Pillow), not the caller's word: JPEG / PNG / WebP only.
- Size cap (`limits.image_mb`) checked on the base64 text before decoding.
- EXIF orientation applied, then the pixels are copied into a fresh image, so
  EXIF (GPS, camera), XMP and text chunks are never sent to a model.
- Long side shrunk to MAX_SIDE; photos -> JPEG q85, the rest -> PNG (keeps text sharp).
- `image_kind`: cheap guess (photo / screenshot / diagram) from colour count and
  aspect ratio. No model call.
"""

import base64
import binascii
import io
import re
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from neuroroute.pipeline.errors import InputError
from neuroroute.pipeline.types import ImageKind, ImageMeta
from neuroroute.pipeline.upload_data import too_large

ALLOWED = {"JPEG", "PNG", "WEBP"}
MAX_SIDE = 1536  # long side in px after resize; enough detail for text in screenshots
MAX_PIXELS = 40_000_000  # refuse "decompression bombs" (tiny file, huge canvas)
JPEG_QUALITY = 85
PHOTO_MIN_COLOURS = 1024  # distinct colours in a 64x64 sample above this = photo
_DATA_URL = re.compile(r"^data:[\w/+.-]*;base64,", re.IGNORECASE)


@dataclass(frozen=True)
class CleanImage:
    data: bytes  # what the vision model receives
    mime_type: str
    meta: ImageMeta  # what the trace shows


def clean_image(b64: str, *, max_mb: float) -> CleanImage:
    b64 = _DATA_URL.sub("", b64.strip(), count=1)
    max_bytes = int(max_mb * 1024 * 1024)
    if len(b64) > max_bytes * 4 // 3 + 4:  # base64 is 4/3 the size of the bytes
        raise too_large("image", len(b64) * 3 // 4, max_mb)
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise InputError("image is not valid base64") from None
    if not raw:
        raise InputError("image is empty")
    if len(raw) > max_bytes:
        raise too_large("image", len(raw), max_mb)

    img = _open(raw)
    size_in, format_in = img.size, img.format or "?"
    had_exif = bool(img.getexif()) or "exif" in img.info
    img = ImageOps.exif_transpose(img)
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    kind = guess_kind(img)

    has_alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
    mode = "RGBA" if has_alpha else "RGB"
    img = img.convert(mode)
    # Fresh image from raw pixels: no EXIF, XMP, ICC or text chunks carried over.
    fresh = Image.frombytes(mode, img.size, img.tobytes())
    buf = io.BytesIO()
    if kind == "photo" and not has_alpha:
        fresh.save(buf, "JPEG", quality=JPEG_QUALITY, optimize=True)
        mime = "image/jpeg"
    else:
        fresh.save(buf, "PNG", optimize=True)
        mime = "image/png"
    data = buf.getvalue()
    return CleanImage(
        data=data,
        mime_type=mime,
        meta=ImageMeta(
            kind=kind,
            format_in=format_in,
            mime_type=mime,
            bytes_in=len(raw),
            bytes_out=len(data),
            size_in=size_in,
            size_out=fresh.size,
            exif_removed=had_exif,
        ),
    )


def _open(raw: bytes) -> Image.Image:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            img = Image.open(io.BytesIO(raw))
            if img.format not in ALLOWED:
                raise InputError(f"image type {img.format} not allowed (use JPEG, PNG or WebP)")
            if img.width * img.height > MAX_PIXELS:
                raise InputError("image has too many pixels", status_code=413)
            img.load()  # fully decode now: a broken file fails here, not later
        except InputError:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise InputError("image has too many pixels", status_code=413) from None
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
            raise InputError("image could not be read (use JPEG, PNG or WebP)") from None
    return img


def guess_kind(img: Image.Image) -> ImageKind:
    """Many colours = photo. Few colours: screen-shaped = screenshot, else diagram."""
    sample = img.convert("RGB").resize((64, 64), Image.Resampling.NEAREST)
    colours = sample.getcolors(64 * 64) or []
    if len(colours) > PHOTO_MIN_COLOURS:
        return "photo"
    ratio = max(img.size) / max(1, min(img.size))
    return "screenshot" if 1.5 <= ratio <= 2.4 else "diagram"
