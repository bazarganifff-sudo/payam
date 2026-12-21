# -*- coding: utf-8 -*-
"""Send exactly one clearly labeled Nahj video test to the configured Eitaa channel."""
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import bot
from daily_wisdom import send_video

ROOT = Path(__file__).resolve().parent
START = date(2026, 12, 19)
TZ = ZoneInfo("Asia/Tehran")


def main():
    bank = json.loads((ROOT / "daily_wisdom_bank.json").read_text(encoding="utf-8"))
    index = max(0, (datetime.now(TZ).date() - START).days)
    items = bank["nahj"]
    if index >= len(items):
        raise RuntimeError(f"برای روز {index + 1} بانک نهج‌البلاغه مطلبی وجود ندارد.")
    item = items[index]
    video = ROOT / "nahj_test_sample.mp4"

    subprocess.run([
        sys.executable, str(ROOT / "nahj_video.py"),
        "--title", item["title"],
        "--body", item["body"],
        "--source", item["source"],
        "--output", str(video),
    ], check=True, timeout=180)

    cfg = bot.load_config()
    caption = (
        "🧪 نمونه آزمایشی کلیپ نهج‌البلاغه\n\n"
        f"🌱 {item['title']}\n\n{item['body']}\n\n"
        f"📚 منبع: {item['source']}\n"
        "این پیام فقط برای بررسی ظاهر ویدئو و امکان ارسال در ایتا است."
    )
    ok, result = send_video(cfg, video, caption)
    if not ok:
        print("ارسال نمونه ناموفق بود:", result)
        return 1
    print("نمونه آزمایشی کلیپ با موفقیت به کانال ارسال شد.")
    print("حجم فایل:", video.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
