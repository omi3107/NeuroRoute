"""Per-stage tests for the image cleaner (T-04.01): type check, size cap, resize,
EXIF strip, image_kind guess. Fixture images are built in memory with Pillow."""

import base64
import io
import random

import pytest
from PIL import Image

from neuroroute.pipeline.image_input import MAX_SIDE, clean_image
from neuroroute.pipeline.normalizer import InputError

GPS_IFD = 0x8825


def _b64(img: Image.Image, fmt: str, **save) -> str:
    buf = io.BytesIO()
    img.save(buf, fmt, **save)
    return base64.b64encode(buf.getvalue()).decode()


def _photo(w=640, h=480) -> Image.Image:
    rnd = random.Random(1)
    img = Image.new("RGB", (w, h))
    img.putdata(
        [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(w * h)]
    )
    return img


def _photo_with_gps() -> str:
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    exif.get_ifd(GPS_IFD).update({1: "N", 2: (12.0, 58.0, 30.0), 3: "E", 4: (77.0, 35.0, 0.0)})
    return _b64(_photo(), "JPEG", exif=exif.tobytes())


def test_fixture_really_has_gps():
    raw = base64.b64decode(_photo_with_gps())
    assert Image.open(io.BytesIO(raw)).getexif().get_ifd(GPS_IFD)


@pytest.mark.parametrize("prefix", ["", "data:image/jpeg;base64,"])
def test_exif_and_gps_are_removed(prefix):
    out = clean_image(prefix + _photo_with_gps(), max_mb=5)
    img = Image.open(io.BytesIO(out.data))
    assert len(img.getexif()) == 0
    assert "exif" not in img.info
    assert out.meta.exif_removed is True


@pytest.mark.parametrize("fmt", ["PNG", "WEBP", "JPEG"])
def test_allowed_types_pass(fmt):
    out = clean_image(_b64(_photo(64, 64), fmt), max_mb=5)
    assert out.meta.format_in == fmt
    assert out.mime_type in ("image/jpeg", "image/png")


def test_gif_is_refused_with_422():
    with pytest.raises(InputError) as e:
        clean_image(_b64(_photo(32, 32), "GIF"), max_mb=5)
    assert e.value.status_code == 422 and "GIF" in str(e.value)


@pytest.mark.parametrize("data", ["not base64 at all!!", base64.b64encode(b"hello").decode(), ""])
def test_not_an_image_is_422(data):
    with pytest.raises(InputError) as e:
        clean_image(data, max_mb=5)
    assert e.value.status_code == 422


def test_too_big_is_413_before_decoding():
    with pytest.raises(InputError) as e:
        clean_image("A" * (2 * 1024 * 1024), max_mb=1)
    assert e.value.status_code == 413


def test_big_image_is_resized_keeping_aspect():
    out = clean_image(_b64(_photo(3000, 1500), "PNG"), max_mb=50)
    assert max(out.meta.size_out) == MAX_SIDE
    assert out.meta.size_out == (MAX_SIDE, MAX_SIDE // 2)
    assert out.meta.size_in == (3000, 1500)
    assert out.meta.bytes_out < out.meta.bytes_in


def test_exif_rotation_is_applied_before_strip():
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90° clockwise to display
    out = clean_image(_b64(_photo(200, 100), "JPEG", exif=exif.tobytes()), max_mb=5)
    assert out.meta.size_out == (100, 200)


def test_kind_photo():
    assert clean_image(_b64(_photo(400, 300), "PNG"), max_mb=5).meta.kind == "photo"


def test_kind_screenshot():
    img = Image.new("RGB", (1920, 1080), "white")
    for i in range(10):
        img.paste((40, 40, 40), (100, 100 + i * 80, 1200, 130 + i * 80))
    assert clean_image(_b64(img, "PNG"), max_mb=5).meta.kind == "screenshot"


def test_kind_diagram():
    img = Image.new("RGB", (800, 800), "white")
    img.paste((0, 0, 255), (100, 100, 300, 200))
    img.paste((255, 0, 0), (500, 500, 700, 600))
    assert clean_image(_b64(img, "PNG"), max_mb=5).meta.kind == "diagram"
