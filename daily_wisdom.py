# -*- coding: utf-8 -*-
"""Daily short, paraphrased reflections for the Bafq news channel."""
import json
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo
import bot

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "daily_wisdom_state.json"
TZ = ZoneInfo("Asia/Tehran")
START = date(2026, 12, 19)

# بانک محتوای مستقل؛ متن‌ها بازنویسی‌اند و نقل‌قول مستقیم نیستند.
BANK_PATH = ROOT / "daily_wisdom_bank.json"
CONTENT = json.loads(BANK_PATH.read_text(encoding="utf-8"))
SOURCES = {
    "nahj": "نهج‌البلاغه",
    "motahhari": "اندیشه‌های شهید مطهری",
    "sahifa": "صحیفه سجادیه",
}

def main():
    now = datetime.now(TZ)
    today = now.date().isoformat()
    slots = {"nahj": (8, 0), "motahhari": (15, 0), "sahifa": (20, 0)}
    try:
        state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    except Exception:
        state = {}
    # اگر GitHub اجرای زمان‌بندی‌شده را با تأخیر انجام داد، نوبت‌های
    # عقب‌افتاده امروز نیز به ترتیب ارسال شوند؛ هیچ نوبتی از دست نرود.
    due = [k for k, (h, m) in slots.items()
           if now >= now.replace(hour=h, minute=m, second=0, microsecond=0)
           and state.get(k) != today]
    if not due:
        print("در این اجرا نوبت انتشار روزانه‌ای نیست.")
        return 0
    cfg = bot.load_config()
    if not cfg.get("token") or not cfg.get("target_chat_id"):
        print("تنظیمات دسترسی ایتا موجود نیست.")
        return 1
    index = (now.date() - START).days
    for key in due:
        items = CONTENT[key]
        if index >= len(items):
            print(f"بانک {SOURCES[key]} هنوز کامل نیست؛ برای جلوگیری از تکرار، مطلبی ارسال نشد.")
            continue
        item = items[index]
        source = SOURCES[key]
        title, body, ref = item["title"], item["body"], item["source"]
        message = (f"🌱 {source}\n**{title}**\n\n{body}\n\n"
                   f"📚 منبع: {ref}\nبرداشت و بیان کوتاه از متن؛ نه نقل‌قول مستقیم.")
        ok, result = bot.send_to_channel(cfg, message)
        if not ok:
            print(f"ارسال ناموفق {source}: {result}")
            return 1
        state[key] = today
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"منتشر شد: {source} در {now.strftime('%H:%M')} به وقت تهران")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
