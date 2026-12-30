# -*- coding: utf-8 -*-
"""Daily short, paraphrased reflections for the Bafq news channel."""
import json
import base64
import os
import urllib.error
import urllib.request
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


def generate_nahj_image(title, body, source, output_path):
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("کلید OPENAI_API_KEY در تنظیمات GitHub موجود نیست")

    prompt = (
        "Create one original, photorealistic editorial photograph for a daily "
        "Persian Shi'a Islamic wisdom post. Portrait composition, 2:3 aspect ratio. "
        "The visual must express the meaning of this reflection, not depict written words. "
        "Authentic Iranian cultural setting, cinematic natural light, refined and respectful, "
        "human warmth, realistic people and anatomy, documentary photography quality. "
        "Use culturally appropriate Iranian clothing and architecture when relevant. "
        "No text, no letters, no calligraphy, no captions, no logos, no watermark, "
        "no collage, no illustration, no cartoon, no artificial-looking faces.\n\n"
        f"Topic: {title}.\nReflection: {body}.\nSource: {source}."
    )
    payload = json.dumps({
        "model": "gpt-image-2.6-flare",
        "prompt": prompt,
        "size": "1024x1536",
        "quality": "medium",
        "n": 1,
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://api.openai.com/v1/images/generations",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"OpenAI Images API HTTP {exc.code}: {detail}") from exc

    images = result.get("data") or []
    if not images or not images[0].get("b64_json"):
        raise RuntimeError("پاسخ سرویس تصویر فاقد فایل تصویر بود")
    image_bytes = base64.b64decode(images[0]["b64_json"])
    if not image_bytes:
        raise RuntimeError("فایل تصویر تولیدشده خالی است")
    Path(output_path).write_bytes(image_bytes)
    return Path(output_path)


def send_image(cfg, image_path, caption):
    token = (cfg.get("token") or "").strip()
    chat_id = (cfg.get("target_chat_id") or "").strip()
    if not token or not chat_id:
        return False, "توکن یا شناسه کانال تنظیم نشده است"
    try:
        image_path = Path(image_path)
        result = bot.http_post_multipart(
            f"{bot.API_BASE}/{token}/sendFile",
            {"chat_id": chat_id, "caption": caption},
            "file",
            image_path.name,
            image_path.read_bytes(),
            "image/png",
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
            image_path = ROOT / "nahj_daily.png"
            try:
                generate_nahj_image(title, body, ref, image_path)
            except Exception as exc:
                print(f"ساخت تصویر نهج‌البلاغه ناموفق بود؛ پیام بدون تصویر ارسال نمی‌شود: {exc}")
                return 1
            ok, result = send_image(cfg, image_path, message)
            if not ok:
                print(f"ارسال تصویر نهج‌البلاغه ناموفق بود: {result}")
                return 1
        else:
            ok, result = send_text(cfg, message)

        if not ok:
            print(f"ارسال ناموفق {source}: {result}")
            return 1
        state[key] = today
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        kind = "همراه تصویر اختصاصی" if key == "nahj" else "متنی"
        print(f"منتشر شد: {source} ({kind}) در {now.strftime('%H:%M')} به وقت تهران")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
