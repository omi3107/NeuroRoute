"""Draw the own image inputs for the eval set (T-06.06) into eval/data/files/.

All images are own work (CC BY 4.0), drawn with Pillow from fixed text, so
re-running gives the same pictures. Products and labels are fictional samples.
Run from backend/: uv run python ../eval/scripts/make_images.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "data" / "files"


def font(size: int) -> ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


def card(name: str, lines: list[tuple[str, int]], bg="white", fg="black", size=(640, 400)):
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    y = 30
    for text, sz in lines:
        d.text((30, y), text, fill=fg, font=font(sz))
        y += int(sz * 1.5)
    img.save(OUT / name)


def apples(name: str, n: int):
    img = Image.new("RGB", (640, 300), "white")
    d = ImageDraw.Draw(img)
    for i in range(n):
        x = 40 + i * 80
        d.ellipse((x, 110, x + 60, 170), fill=(200, 30, 30), outline="black")
        d.line((x + 30, 110, x + 30, 95), fill=(90, 50, 20), width=4)
    img.save(OUT / name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    card("sup_login_error.png", [
        ("BrightPath - Log in", 32), ("", 16), ("Error BP-203", 40),
        ("We could not log you in.", 24), ("Please try again later.", 24),
    ])  # fmt: skip
    card("sup_invoice.png", [
        ("BrightPath INVOICE #1042 (sample)", 28), ("", 12),
        ("BrightPath XR Program  x 2 seats", 24), ("Price per seat: Rs 4,999", 24),
        ("TOTAL: Rs 9,998", 36),
    ])  # fmt: skip
    card("ar_error_screen.png", [("ER-502", 72), ("TRACKING LOST", 40)],
         bg=(20, 20, 40), fg=(255, 200, 0))  # fmt: skip
    card("ar_medicine_label.png", [
        ("PAINRELIEF 500 mg tablets (sample)", 28), ("", 10),
        ("Adults: 1-2 tablets every 6 hours.", 24),
        ("Do not take more than 8 tablets in 24 hours.", 24),
        ("Not for children under 12.", 24),
    ], size=(700, 360))  # fmt: skip
    card("ar_battery.png", [("Headset battery", 36), ("20%", 96)], size=(520, 300))
    apples("tut_count.png", 7)
    card("tut_sum.png", [("Worksheet VX-1020", 28), ("", 10), ("6 + 9 = ?", 96)])
    card("tut_word.png", [("ship", 140)], size=(520, 300))
    print(f"images written to {OUT}")


if __name__ == "__main__":
    main()
