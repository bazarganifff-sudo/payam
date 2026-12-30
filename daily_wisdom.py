# -*- coding: utf-8 -*-
"""Daily short, paraphrased reflections for the Bafq news channel."""
import json
import base64
import time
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



HORDE_API = "https://aihorde.net/api"
HORDE_KEY = "0000000000"  # استفاده ناشناس؛ بدون نیاز به حساب یا کلید شخصی


def generate_nahj_image(item):
    """ساخت تصویر در سرویس ابری AI Horde؛ بدون نیاز به روشن بودن رایانه کاربر."""
    title = item.get("title", "")
    body = item.get("body", "")
    prompt = (
        "Photorealistic contemporary documentary photograph, set in an ordinary middle-class "
        "Iranian family living room in the year 2026. Show exactly three ordinary family members: "
        "an Iranian father around 45 years old wearing a normal modern button-up shirt, "
        "his teenage son around 16 wearing casual everyday clothes, and their mother wearing "
        "a modest everyday Iranian headscarf and ordinary modern clothing. They are sitting "
        "together around a coffee table, calmly discussing a book. The father and son are "
        "clearly civilians, NOT religious leaders. Absolutely no turban, no clerical robe, "
        "no abaya, no cassock, no monk, no priest, no imam, no mullah, no historical costume. "
        "Natural realistic Iranian faces, anatomically correct hands, candid family interaction, "
        "bright soft daylight, contemporary Iranian apartment, tasteful Persian rug and furniture, "
        "subtle authentic Iranian details, high-end editorial photography, sharp focus, "
        "natural skin texture, balanced warm colors. A closed or open book may suggest wisdom; "
        "do not render readable writing or calligraphy. No extra people, no duplicated people, "
        "no distorted faces, no deformed hands, no fantasy, no medieval setting, no mosque interior, "
        "no dark brown monochrome look, no text, no logo, no watermark. "
        "The emotional theme to express subtly is: "
        + title + ". " + body
    )
    payload = {
        "prompt": prompt,
        "models": ["stable_diffusion"],
        "allow_downgrade": True,
        "params": {"width": 512, "height": 512, "steps": 20, "n": 1},
    }
    headers = {
        "apikey": HORDE_KEY,
        "Client-Agent": "bafq-nahj-bot:1.0:github-actions",
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(
        f"{HORDE_API}/v2/generate/async",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            submitted = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        detail = ""
        if hasattr(exc, "read"):
            try:
                detail = exc.read().decode("utf-8", "replace")
            except Exception:
                detail = ""
        raise RuntimeError(f"AI Horde submit failed: {exc}; response: {detail}") from exc
    request_id = submitted.get("id")
    if not request_id:
        raise RuntimeError(f"AI Horde درخواست را نپذیرفت: {submitted}")

    status_url = f"{HORDE_API}/v2/generate/status/{request_id}"
    for _ in range(36):  # حداکثر حدود ۶ دقیقه انتظار
        time.sleep(10)
        status_req = urllib.request.Request(
            status_url,
            headers={"apikey": HORDE_KEY, "Client-Agent": "bafq-nahj-bot:1.0:github-actions"},
        )
        with urllib.request.urlopen(status_req, timeout=45) as response:
            status = json.loads(response.read().decode("utf-8"))
        if status.get("faulted"):
            raise RuntimeError(f"تولید تصویر با خطا متوقف شد: {status}")
        if status.get("done"):
            generations = status.get("generations") or []
            if not generations or not generations[0].get("img"):
                raise RuntimeError("AI Horde تصویری برنگرداند.")
            encoded = generations[0]["img"]
            if encoded.startswith("data:") and "," in encoded:
                encoded = encoded.split(",", 1)[1]
            return base64.b64decode(encoded)
    raise TimeoutError("ساخت تصویر در AI Horde بیش از ۶ دقیقه طول کشید.")



def fetch_selected_saturday_family_photo():
    """دریافت تصویر خانواده انتخاب‌شده برای پیام شنبه از منبع اصلی."""
    image_url = "https://awkafonline.gov.eg/web/image/blog.post/10212/image_content_thumbnail"
    request = urllib.request.Request(
        image_url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; BafqNewsBot/1.0)"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        image_data = response.read()
        content_type = response.headers.get("Content-Type", "").lower()
    if not image_data or not content_type.startswith("image/"):
        raise RuntimeError(
            f"منبع تصویر انتخاب‌شده پاسخ تصویری نداد (Content-Type: {content_type})."
        )
    return image_data


def extract_family_counseling_photo():
    """استخراج عکس جلسه مشاوره از صفحه ۳۸ فایل آموزشی ایرانی."""
    import fitz

    pdf_url = "https://hheydari.ir/pdf/9/920.pdf"
    request = urllib.request.Request(
        pdf_url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; BafqNewsBot/1.0)"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        pdf_data = response.read()

    document = fitz.open(stream=pdf_data, filetype="pdf")
    try:
        page = document[37]  # صفحه ۳۸ فایل PDF
        candidates = []
        for image_info in page.get_images(full=True):
            xref = image_info[0]
            pixmap = fitz.Pixmap(document, xref)
            if pixmap.width < 300 or pixmap.height < 180:
                continue
            ratio = pixmap.width / pixmap.height
            if 1.2 <= ratio <= 2.2:
                candidates.append((pixmap.width * pixmap.height, pixmap))
        if not candidates:
            raise RuntimeError("عکس جلسه مشاوره در صفحه ۳۸ PDF پیدا نشد.")
        _, selected = max(candidates, key=lambda item: item[0])
        if selected.n - selected.alpha > 3:
            selected = fitz.Pixmap(fitz.csRGB, selected)
        return selected.tobytes("png")
    finally:
        document.close()

def send_image_bytes(cfg, image_data, caption):
    token = (cfg.get("token") or "").strip()
    chat_id = (cfg.get("target_chat_id") or "").strip()
    if not token or not chat_id:
        return False, "توکن یا شناسه کانال ایتا تنظیم نشده است"
    result = bot.http_post_multipart(
        f"{bot.API_BASE}/{token}/sendFile",
        {"chat_id": chat_id, "caption": caption},
        "file", "nahj-albalagha.png", image_data, "image/png",
    )
    ok = bool(result.get("ok")) or str(result.get("result", "")).lower() == "success"
    return ok, result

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

        sent_with_image = False
        if key == "nahj":
            try:
                # روز سیزدهم از تصویر واقعی آپلودشده در مخزن استفاده می‌کند.
                # نام فایل در مخزن فعلاً UUID است و در ریشه پروژه قرار دارد.
                if index == 12:
                    fixed_image = ROOT / "739e0394-2f08-4126-854e-3ee6eceddcb6.png"
                    if not fixed_image.is_file():
                        raise FileNotFoundError(f"تصویر روز سیزدهم پیدا نشد: {fixed_image}")
                    image_data = fixed_image.read_bytes()
                elif index == 13:
                    image_data = extract_family_counseling_photo()
                elif index == 14:
                    image_data = fetch_selected_saturday_family_photo()
                else:
                    image_data = generate_nahj_image(item)

                ok, result = send_image_bytes(cfg, image_data, message)
                if ok:
                    sent_with_image = True
                    print("تصویر نهج‌البلاغه همراه متن در ایتا ارسال شد.")
                else:
                    print(f"ارسال تصویر ناموفق بود؛ متن به‌تنهایی ارسال می‌شود: {result}")
                    ok, result = send_text(cfg, message)
            except Exception as exc:
                print(f"ارسال تصویر انجام نشد؛ متن به‌تنهایی ارسال می‌شود: {exc}")
                ok, result = send_text(cfg, message)
        else:
            ok, result = send_text(cfg, message)

        if not ok:
            print(f"ارسال ناموفق {source}: {result}")
            return 1
        state[key] = today
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        kind = "تصویری همراه متن" if sent_with_image else "متنی"
        print(f"منتشر شد: {source} ({kind}) در {now.strftime('%H:%M')} به وقت تهران")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
