# -*- coding: utf-8 -*-
"""Create a 20-second vertical Iranian-Islamic visual for a Nahj al-Balagha reflection."""
import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import arabic_reshaper
from bidi.algorithm import get_display

W, H = 540, 960
BG = (15, 43, 48)
GOLD = (211, 174, 103)
CREAM = (247, 239, 218)
TEAL = (26, 78, 78)


def fa(text):
    return get_display(arabic_reshaper.reshape(str(text)))


def font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf" if bold else
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise RuntimeError("فونت فارسی مناسب روی runner پیدا نشد")


def wrap_fa(draw, text, fnt, max_width):
    words = str(text).split()
    lines, line = [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textbbox((0, 0), fa(trial), font=fnt)[2] <= max_width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def draw_scene(title, body, source, output_png):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)

    # معماری نمادین مسجد ایرانی با گنبد، مناره و قوس ورودی
    for y in range(0, H, 54):
        d.line((0, y, W, y), fill=(20, 54, 57), width=1)
    for x in range(0, W, 54):
        d.line((x, 0, x, H), fill=(20, 54, 57), width=1)
    d.rectangle((22, 22, W-22, H-22), outline=GOLD, width=3)
    d.rectangle((32, 32, W-32, H-32), outline=(104, 132, 112), width=1)

    # الگوی هندسی ستاره‌ای ساده در پس‌زمینه
    cx, cy = W//2, 235
    for radius in (72, 96, 120):
        pts = []
        for n in range(16):
            import math
            a = math.pi * n / 8
            r = radius if n % 2 == 0 else radius * 0.48
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        d.line(pts + [pts[0]], fill=(83, 119, 105), width=2)

    # مناره‌ها
    for mx in (92, 448):
        d.rectangle((mx-13, 190, mx+13, 470), fill=TEAL, outline=GOLD, width=2)
        d.polygon([(mx-22, 190), (mx, 142), (mx+22, 190)], fill=GOLD)
        d.ellipse((mx-20, 205, mx+20, 245), outline=GOLD, width=2)
        d.line((mx, 135, mx, 112), fill=GOLD, width=3)
        d.ellipse((mx-5, 104, mx+5, 114), fill=GOLD)

    # گنبد مرکزی
    d.rectangle((160, 360, 380, 540), fill=TEAL, outline=GOLD, width=3)
    d.pieslice((145, 210, 395, 470), 180, 360, fill=(31, 91, 87), outline=GOLD, width=4)
    d.rectangle((145, 340, 395, 390), fill=(31, 91, 87))
    d.arc((145, 210, 395, 470), 180, 360, fill=GOLD, width=4)
    d.line((270, 205, 270, 170), fill=GOLD, width=3)
    d.ellipse((264, 158, 276, 170), fill=GOLD)

    # قوس محراب/ایوان
    d.arc((72, 400, 468, 790), 180, 360, fill=GOLD, width=5)
    d.rectangle((72, 595, 468, 790), fill=BG)
    d.line((72, 595, 72, 790), fill=GOLD, width=4)
    d.line((468, 595, 468, 790), fill=GOLD, width=4)

    # عنوان مجموعه
    f_small = font(27, True)
    label = fa("نهج‌البلاغه")
    d.text((W//2, 80), label, font=f_small, fill=GOLD, anchor="mm", direction="rtl")

    # عنوان نکته
    f_title = font(34, True)
    y = 635
    for line in wrap_fa(d, title, f_title, 390)[:2]:
        d.text((W//2, y), fa(line), font=f_title, fill=CREAM, anchor="mm", direction="rtl")
        y += 52

    # متن کوتاه، با محدودیت طول برای خوانایی در ویدئو
    f_body = font(28)
    body_text = str(body).strip()
    if len(body_text) > 250:
        body_text = body_text[:247].rsplit(" ", 1)[0] + "…"
    y += 22
    for line in wrap_fa(d, body_text, f_body, 410)[:4]:
        d.text((W//2, y), fa(line), font=f_body, fill=CREAM, anchor="mm", direction="rtl")
        y += 48

    # منبع
    f_source = font(20)
    d.line((115, 858, 425, 858), fill=GOLD, width=2)
    d.text((W//2, 890), fa("منبع: " + source), font=f_source, fill=GOLD,
           anchor="mm", direction="rtl")
    d.text((W//2, 925), fa("حکمت برای زندگی"), font=font(18), fill=(185, 196, 173),
           anchor="mm", direction="rtl")

    im.save(output_png, quality=95)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--title", required=True)
    parser.add_argument("--body", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", default="nahj_daily.mp4")
    args = parser.parse_args()

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        poster = Path(tmp) / "poster.png"
        draw_scene(args.title, args.body, args.source, poster)
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-loop", "1", "-i", str(poster),
            "-vf", "zoompan=z='min(zoom+0.0007,1.035)':d=300:s=540x960:fps=15,format=yuv420p",
            "-t", "20", "-an", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "25", "-movflags", "+faststart", str(output),
        ]
        subprocess.run(cmd, check=True)
    if not output.exists() or output.stat().st_size < 10000:
        raise RuntimeError("ساخت فایل ویدئو کامل نشد")
    print(f"ویدئو ساخته شد: {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
