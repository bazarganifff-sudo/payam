# -*- coding: utf-8 -*-
"""Daily short, paraphrased reflections for the Bafq news channel."""
import json
import subprocess
import sys
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo
import bot

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "daily_wisdom_state.json"
TZ = ZoneInfo("Asia/Tehran")
START = date(2026, 12, 19)

BANK_PATH = ROOT / "daily_wisdom_bank.json"
CONTENT = json.loads(BANK_PATH.read_text(encoding="utf-8"))
SOURCES = {
    "nahj": "نهج‌البلاغه",
    "motahhari": "اندیشه‌های شهید مطهری",
    "sahifa": "صحیفه سجادیه",
}


def send_text(cfg, message):
    token = (cfg.get("token") or "").strip()
    chat_id = (cfg.get("target_chat_id") or "").strip()
    if not token or not chat_id:
        return False, "توکن یا شناسه کانال تنظیم نشده است"
    try:
        result = bot.http_post_json(
            f"{bot.API_BASE}/{token}/sendMessage",
            {"chat_id": chat_id, "text": message},
        )
        ok = bool(result.get("ok")) or str(result.get("result", "")).lower() == "success"
        return ok, result
    except Exception as exc:
        return False, str(exc)


def send_video(cfg, video_path, caption):
    token = (cfg.get("token") or "").strip()
    chat_id = (cfg.get("target_chat_id") or "").strip()
    if not token or not chat_id:
        return False, "توکن یا شناسه کانال تنظیم نشده است"
    try:
        video_path = Path(video_path)
        result = bot.http_post_multipart(
            f"{bot.API_BASE}/{token}/sendFile",
            {"chat_id": chat_id, "caption": caption},
            "file",
            video_path.name,
            video_path.read_bytes(),
            "video/mp4",
        )
        ok = bool(result.get("ok")) or str(result.get("result", "")).lower() == "success"
        return ok, result
    except Exception as exc:
        return False, str(exc)


def main():
    now = datetime.now(TZ)
    today = now.date().isoformat()
    slots = {"nahj": (8, 0), "motahhari": (15, 0), "sahifa": (20, 0)}
    try:
        state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    except Exception:
        state = {}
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
        if index < 0 or index >= len(items):
            print(f"بانک {SOURCES[key]} برای روز جاری مطلب ندارد؛ مطلب تکراری ارسال نشد.")
            continue
        item = items[index]
        source = SOURCES[key]
        title, body, ref = item["title"], item["body"], item["source"]
        message = (f"🌱 {source}\n**{title}**\n\n{body}\n\n"
                   f"📚 منبع: {ref}\nبرداشت و بیان کوتاه از متن؛ نه نقل‌قول مستقیم.")

        if key == "nahj":
            video_path = ROOT / "nahj_daily.mp4"
            command = [
                sys.executable, str(ROOT / "nahj_video.py"),
                "--title", title, "--body", body, "--source", ref,
                "--output", str(video_path),
            ]
            try:
                subprocess.run(command, check=True, timeout=180)
            except Exception as exc:
                print(f"ساخت کلیپ نهج‌البلاغه ناموفق بود؛ پیام متنی برای جلوگیری از جاافتادن نوبت ارسال می‌شود: {exc}")
                ok, result = send_text(cfg, message)
            else:
                ok, result = send_video(cfg, video_path, message)
                if not ok:
                    print(f"ارسال کلیپ ناموفق بود؛ تلاش برای ارسال متن: {result}")
                    ok, result = send_text(cfg, message)
        else:
            ok, result = send_text(cfg, message)

        if not ok:
            print(f"ارسال ناموفق {source}: {result}")
            return 1
        state[key] = today
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        kind = "همراه کلیپ" if key == "nahj" and video_path.exists() else "متنی"
        print(f"منتشر شد: {source} ({kind}) در {now.strftime('%H:%M')} به وقت تهران")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
