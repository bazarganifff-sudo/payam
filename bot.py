#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bafq News Bot
=============
جمع‌آوری اخبار کانال‌های بافق در ایتا و انتشار خودکار در کانال مقصد.

بدون هیچ کتابخانه‌ی بیرونی کار می‌کند (فقط پایتون ۳.۸+).

دستورها:
    python bot.py --dry-run            # فقط نمایش؛ چیزی ارسال نمی‌شود
    python bot.py --once               # یک بار بررسی و انتشار (برای زمان‌بندی)
    python bot.py --loop               # اجرای دائمی با فاصله‌ی مشخص
    python bot.py --test-send          # ارسال یک پیام آزمایشی به کانال
    python bot.py --dry-run --backfill-hours 24   # نمایش اخبار ۲۴ ساعت گذشته

تنظیمات در config.json (یا متغیرهای محیطی EITAA_TOKEN / EITAA_CHAT_ID).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import mimetypes
import os
import re
import sys
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
STATE_PATH = BASE_DIR / "state.json"
LOG_PATH = BASE_DIR / "bot.log"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

# امکان تغییر برای تست محلی
API_BASE = os.environ.get("EITAA_API_BASE", "https://eitaayar.ir/api").rstrip("/")

VOID_TAGS = {
    "br", "img", "hr", "meta", "link", "input", "area", "base",
    "col", "embed", "param", "source", "track", "wbr",
}

DEFAULT_CONFIG = {
    "token": "",
    "target_chat_id": "",
    "own_channel": "",
    "sources": [
        {"id": "marsous_bm", "title": "مرصوص", "type": "eitaa"},
        {"id": "khamenei_irNews", "title": "اخبار منتخب", "type": "telegram", "important_only": True},
    ],
    "telegram_important_keywords": [
        "بیانات", "سخنرانی", "پیام", "دیدار", "بیانیه", "فرمان", "نامه",
        "مناسبت", "سالگرد", "ولادت", "شهادت", "تسلیت", "تبریک",
        "تحولات مهم", "مسائل روز", "مواضع", "تأکید", "تاکید", "هشدار",
        "جنگ", "مذاکرات", "اقتصاد", "امنیت", "انتخابات", "فلسطین", "غزه",
    ],
    "poll_interval_minutes": 10,
    "first_run_hours": 3,
    "max_age_hours": 72,
    "max_posts_per_run": 25,
    "max_message_chars": 3900,
    "dedupe_days": 7,
    "min_text_chars": 20,
    "include_photos": True,
    "blocked_keywords": [],
    "strip_patterns": [],
    "message_template": "**{source}**\n\n{text}",
}

log = logging.getLogger("bafq")


# --------------------------------------------------------------------------
# ابزارهای عمومی
# --------------------------------------------------------------------------
def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    log.setLevel(level)
    log.handlers.clear()

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.addHandler(sh)

    try:
        fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except OSError:
        pass


def load_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError) as exc:
        log.error("خواندن %s ممکن نشد: %s", path.name, exc)
        return default


def save_json(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    user = load_json(CONFIG_PATH, {})
    if not isinstance(user, dict):
        user = {}
    cfg.update(user)

    # متغیرهای محیطی بر فایل اولویت دارند (برای GitHub Actions)
    if os.environ.get("EITAA_TOKEN"):
        cfg["token"] = os.environ["EITAA_TOKEN"].strip()
    if os.environ.get("EITAA_CHAT_ID"):
        cfg["target_chat_id"] = os.environ["EITAA_CHAT_ID"].strip()
    return cfg


# --------------------------------------------------------------------------
# شبکه
# --------------------------------------------------------------------------
def http_get(url: str, timeout: int = 30, retries: int = 3) -> str:
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < retries - 1:
                time.sleep(2 + 2 * attempt)
    raise RuntimeError(f"دریافت {url} ناموفق بود: {last_error}")


def http_get_binary(url: str, timeout: int = 60, max_bytes: int = 50 * 1024 * 1024):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "image/*,video/*,*/*;q=0.8"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise RuntimeError("حجم فایل رسانه بیش از ۵۰ مگابایت است")
        content_type = resp.headers.get_content_type()
    if not (content_type.startswith("image/") or content_type.startswith("video/")):
        raise RuntimeError(f"نشانی، تصویر یا ویدئو نیست: {content_type}")
    return data, content_type


def http_post_multipart(
    url: str, fields: dict, file_field: str, filename: str,
    file_data: bytes, content_type: str, timeout: int = 60
):
    boundary = uuid.uuid4().hex
    chunks = []
    for key, value in fields.items():
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
        + file_data + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(
        url,
        data=b"".join(chunks),
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": True, "raw": raw}


def http_post_json(url: str, payload: dict, timeout: int = 60, retries: int = 2):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    return {"ok": True, "raw": raw}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            last_error = RuntimeError(f"HTTP {exc.code}: {detail}")
            if 400 <= exc.code < 500:
                break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
        if attempt < retries - 1:
            time.sleep(3)
    raise RuntimeError(f"ارسال به {url} ناموفق بود: {last_error}")


# --------------------------------------------------------------------------
# استخراج پست‌ها از صفحه‌ی عمومی کانال
# --------------------------------------------------------------------------
class ChannelPageParser(HTMLParser):
    """صفحه‌ی eitaa.com/<channel> ساختاری شبیه پیش‌نمایش وب تلگرام دارد."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.posts: list[dict] = []
        self._cur: dict | None = None
        self._cur_depth = 0
        self._text_depth = 0

    # -- internals ------------------------------------------------------
    def _finalize(self) -> None:
        cur = self._cur
        self._cur = None
        self._cur_depth = 0
        self._text_depth = 0
        if not cur:
            return

        text = "".join(cur["text"])
        text = text.replace("\r", "")
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()

        href = cur["href"] or ""
        if href.startswith("/"):
            href = "https://eitaa.com" + href

        post_id = None
        match = re.search(r"/(\d+)(?:\?.*)?$", href)
        if match:
            post_id = int(match.group(1))

        dt = None
        if cur["dt"]:
            try:
                dt = datetime.fromisoformat(cur["dt"].replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                dt = dt.astimezone(timezone.utc)
            except ValueError:
                dt = None

        if post_id is None or not text and not cur["photos"] and not cur["videos"]:
            return

        self.posts.append(
            {
                "id": post_id,
                "href": href,
                "dt": dt,
                "text": text,
                "photos": list(dict.fromkeys(cur["photos"])),
                "videos": list(dict.fromkeys(cur["videos"])),
            }
        )

    # -- HTMLParser API -------------------------------------------------
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attributes = {k: (v or "") for k, v in attrs}
        cls = attributes.get("class", "")

        if tag not in VOID_TAGS:
            self.stack.append(tag)

        if tag == "div" and "js-widget_message_wrap" in cls and self._cur is None:
            self._cur = {"text": [], "photos": [], "videos": [], "href": None, "dt": None}
            self._cur_depth = len(self.stack)
            return

        if self._cur is None:
            return

        if tag == "div" and "js-message_text" in cls and self._text_depth == 0:
            self._text_depth = len(self.stack)
        elif tag == "br" and self._text_depth:
            self._cur["text"].append("\n")
        elif tag == "a":
            if "etme_widget_message_date" in cls and not self._cur["href"]:
                self._cur["href"] = attributes.get("href")
            elif "etme_widget_message_photo_wrap" in cls:
                self._cur["photos"].append(urllib.parse.urljoin("https://eitaa.com", attributes.get("href", "")))
            elif "video" in cls.lower() and attributes.get("href"):
                self._cur["videos"].append(urllib.parse.urljoin("https://eitaa.com", attributes["href"]))
        elif tag in ("video", "source"):
            media_url = attributes.get("src") or attributes.get("data-src")
            if media_url:
                self._cur["videos"].append(urllib.parse.urljoin("https://eitaa.com", media_url))
        elif tag == "time" and not self._cur["dt"]:
            self._cur["dt"] = attributes.get("datetime")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._cur is not None:
            depth = len(self.stack)
            if self._text_depth and depth == self._text_depth and tag == "div":
                self._text_depth = 0
            if self._cur_depth and depth == self._cur_depth and tag == "div":
                self._finalize()
        if tag not in VOID_TAGS and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self._cur is not None and self._text_depth:
            self._cur["text"].append(data)


def parse_channel_page(html_text: str) -> list[dict]:
    parser = ChannelPageParser()
    parser.feed(html_text)
    parser.close()
    posts = [p for p in parser.posts if p.get("dt")]
    posts.sort(key=lambda p: (p["dt"], p["id"]))
    return posts


class TelegramChannelParser(HTMLParser):
    """استخراج متن، تاریخ، شناسه و تصویر از پیش‌نمایش عمومی تلگرام."""

    def __init__(self, channel: str) -> None:
        super().__init__(convert_charrefs=True)
        self.channel = channel
        self.stack: list[str] = []
        self.posts: list[dict] = []
        self._cur: dict | None = None
        self._cur_depth = 0
        self._text_depth = 0

    def _finalize(self) -> None:
        cur = self._cur
        self._cur = None
        self._cur_depth = 0
        self._text_depth = 0
        if not cur:
            return
        text = "".join(cur["text"]).replace("\r", "")
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        match = re.search(r"/(\d+)$", cur.get("data_post", ""))
        if not match:
            return
        post_id = int(match.group(1))
        dt = None
        if cur.get("dt"):
            try:
                dt = datetime.fromisoformat(cur["dt"].replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                dt = dt.astimezone(timezone.utc)
            except ValueError:
                pass
        if dt is None or (not text and not cur["photos"] and not cur["videos"]):
            return
        self.posts.append({
            "id": post_id,
            "href": f"https://t.me/{self.channel}/{post_id}",
            "dt": dt,
            "text": text,
            "photos": list(dict.fromkeys(cur["photos"])),
            "videos": list(dict.fromkeys(cur["videos"])),
        })

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = {k: (v or "") for k, v in attrs}
        cls = a.get("class", "")
        if tag not in VOID_TAGS:
            self.stack.append(tag)

        if tag == "div" and "js-widget_message_wrap" in cls and self._cur is None:
            self._cur = {"text": [], "photos": [], "videos": [], "dt": None, "data_post": ""}
            self._cur_depth = len(self.stack)
            return
        if self._cur is None:
            return

        if tag == "div" and a.get("data-post"):
            self._cur["data_post"] = a["data-post"]
        if tag == "div" and "tgme_widget_message_text" in cls:
            self._text_depth = len(self.stack)
        elif tag == "br" and self._text_depth:
            self._cur["text"].append("\n")
        elif tag == "time" and not self._cur["dt"]:
            self._cur["dt"] = a.get("datetime")

        if tag == "a" and "tgme_widget_message_photo_wrap" in cls:
            style = a.get("style", "")
            photo = re.search(r"url\(['\"]?(.*?)['\"]?\)", style)
            url = photo.group(1) if photo else a.get("href", "")
            if url:
                self._cur["photos"].append(urllib.parse.urljoin("https://t.me", url))
        elif tag in ("video", "source"):
            media_url = a.get("src") or a.get("data-src")
            if media_url:
                self._cur["videos"].append(urllib.parse.urljoin("https://t.me", media_url))

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._cur is not None:
            depth = len(self.stack)
            if self._text_depth and depth == self._text_depth and tag == "div":
                self._text_depth = 0
            if self._cur_depth and depth == self._cur_depth and tag == "div":
                self._finalize()
        if tag not in VOID_TAGS and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self._cur is not None and self._text_depth:
            self._cur["text"].append(data)


def parse_telegram_page(html_text: str, channel: str) -> list[dict]:
    parser = TelegramChannelParser(channel)
    parser.feed(html_text)
    parser.close()
    posts = [p for p in parser.posts if p.get("dt")]
    posts.sort(key=lambda p: (p["dt"], p["id"]))
    return posts


# --------------------------------------------------------------------------
# متن، هش و تشخیص تکرار
# --------------------------------------------------------------------------
URL_RE = re.compile(r"https?://\S+")


def normalize_text(text: str) -> str:
    text = URL_RE.sub(" ", text)
    for ch in ("\u200c", "\u200d", "\u200e", "\u200f", "\ufeff"):
        text = text.replace(ch, "")
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text.lower(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def content_hash(text: str) -> str:
    return hashlib.sha1(normalize_text(text).encode("utf-8")).hexdigest()[:16]


def prefix_key(text: str, size: int = 70) -> str:
    return normalize_text(text)[:size]


# --------------------------------------------------------------------------
# ساخت و ارسال پیام
# --------------------------------------------------------------------------
def compose_message(post: dict, source_title: str, cfg: dict) -> str:
    limit = int(cfg.get("max_message_chars", 3900))
    link = post["href"]
    text = post["text"].strip()

    # برای مرصوص فقط متن خبر منتشر شود و عبارت «مرصوص» در انتهای آن بیاید.
    if post.get("source_id") == "marsous_bm":
        footer = "\\n\\n«مرصوص»"
        room = max(100, limit - len(footer))
        if len(text) > room:
            text = text[: room - 20].rstrip() + " …"
        return text + footer

    template = cfg.get("message_template") or DEFAULT_CONFIG["message_template"]
    overhead = len(template.format(source=source_title, text="", link=link))
    room = max(200, limit - overhead)

    if len(text) > room:
        text = text[: room - 20].rstrip() + " …"

    return template.format(source=source_title, text=text, link=link)


def send_file_to_channel(cfg: dict, media_url: str, caption: str) -> tuple[bool, dict | str]:
    token = (cfg.get("token") or "").strip()
    chat_id = (cfg.get("target_chat_id") or "").strip()
    if not token or not chat_id:
        return False, "توکن یا آیدی کانال تنظیم نشده است"
    try:
        data, content_type = http_get_binary(media_url)
        filename = Path(urllib.parse.urlparse(media_url).path).name or "news-media"
        if "." not in filename:
            filename += mimetypes.guess_extension(content_type) or (
                ".mp4" if content_type.startswith("video/") else ".jpg"
            )
        url = f"{API_BASE}/{token}/sendFile"
        result = http_post_multipart(
            url, {"chat_id": chat_id, "caption": caption},
            "file", filename, data, content_type
        )
        ok = bool(result.get("ok")) or str(result.get("result", "")).lower() == "success"
        return ok, result
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def send_post_to_channel(cfg: dict, post: dict, text: str) -> tuple[bool, dict | str]:
    media = []
    media.extend(("photo", url) for url in (post.get("photos") or []))
    media.extend(("video", url) for url in (post.get("videos") or []))
    if not media:
        return send_to_channel(cfg, text)

    # همه رسانه‌های پست ارسال می‌شوند؛ کپشن فقط روی اولین فایل قرار می‌گیرد.
    for index, (_, media_url) in enumerate(media):
        ok, result = send_file_to_channel(cfg, media_url, text if index == 0 else "")
        if not ok:
            return False, result
    return True, {"ok": True, "media_count": len(media)}


# --------------------------------------------------------------------------
# منطق اصلی
# --------------------------------------------------------------------------


def clean_text(text: str, cfg: dict) -> str:
    text = text.replace("\ufeff", "").replace("\u200b", "")

    # حذف الگوهای تعریف‌شده در config
    for pattern in cfg.get("strip_patterns") or []:
        try:
            text = re.sub(pattern, "", text, flags=re.MULTILINE)
        except re.error as exc:
            log.warning("الگوی نامعتبر %r: %s", pattern, exc)

    # حذف امضاها و شناسه‌های تبلیغاتی کانال‌ها
    remove_patterns = [
        r"^\s*✅?\s*با بافق آنلاین به‌روز باشید.*$",
        r"^\s*💠?\s*@Bafghonline\s*$",
        r"^\s*#کانال_خبری_افق_بافق\s*$",
        r"^\s*🆔?\s*@ofoghbafgh\s*$",
        r"^\s*🆔?\s*@ofogh_bafgh\s*$",
        r"^\s*@marsous_bm\s*$",
        r"^\s*ارتباط با ادمین\s*$",
        r"^\s*@yazdiribnews\s*$",

        # تبلیغات و معرفی کانال بقچه صوت
        r"^\s*🔹?\s*صوت[‌\s]*های[‌\s]*نهج[‌\s\-]*البلاغه[‌\s]*ای.*$",
        r"^\s*@boqche_sout\s*$",
        r"^\s*📚?\s*بقچه صوت\s*🎙?\s*$",

        # معرفی کانال اخبار رسمی استان یزد
        r"^\s*📣?\s*کانال اخبار رسمی استان یزد.*$",
    ]

    for pattern in remove_patterns:
        text = re.sub(
            pattern,
            "",
            text,
            flags=re.MULTILINE | re.IGNORECASE
        )

    # حذف امضای روابط عمومی پادآزما از انتهای خبر
    company_signature = re.search(
        r"^\s*روابط عمومی\s*\r?\n\s*شرکت پایشگران دقیق به آزما چغارت",
        text,
        flags=re.MULTILINE | re.IGNORECASE
    )

    if company_signature:
        text = text[:company_signature.start()]
    # حذف امضای روابط عمومی شرکت صنایع معدنی نوظهور کویر بافق
    text = re.sub(
        r'^\s*روابط عمومی شرکت صنایع معدنی نوظهور کویر بافق\s*$',
        '',
        text,
        flags=re.MULTILINE | re.IGNORECASE
    )
    # حذف بخش‌های تبلیغاتی انتهای پیام
    ad_markers = [
        r"^\s*لینک کانال درپیام رسان ایتا\s*:",
        r"^\s*به خانواده بزرگ قانون طلایی ماه",
        r"^\s*📻 بقچه صوت همراهت باشه",
    ]

    for pattern in ad_markers:
        match = re.search(pattern, text, flags=re.MULTILINE | re.IGNORECASE)
        if match:
            text = text[:match.start()]
            break

    # مرتب‌سازی فاصله‌ها و خطوط خالی
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def should_skip_post(text: str) -> bool:
    """حذف پیام‌های تبلیغاتی و سرگرمیِ غیرخبری."""

    t = text.strip().lower()

    # تبلیغات و محتوای سرگرمی مشخص
    reject_patterns = [
        r"باران و دلتنگی",
        r"آهنگ زیبای بارون",
        r"یک آهنگ زیبا، یک حس ناب",
        r"ضدیخ خالص‌تر داخل رادیاتور",
    ]

    for pattern in reject_patterns:
        if re.search(pattern, t):
            return True

    # تبلیغ مرکز خرید نگین سبز؛ فقط پیام تبلیغاتی آن حذف شود
    if (
        "مرکز خرید نگین سبز" in t
        and ("روابط عمومی و امور فرهنگی" in t or "joinchat" in t)
    ):
        return True

    return False


def should_skip_telegram_post(text: str) -> bool:
    """حذف فراخوان‌ها و محتوای صرفاً تبلیغاتی/رسانه‌ای از منبع تلگرام."""

    t = text.strip().lower()
    reject_patterns = [
        r"منتظر روایت.{0,30}(عکس|ولاگ|فیلم|تولیدات)",
        r"(روایت|عکس|ولاگ|فیلم).{0,30}با ما به اشتراک بگذارید",
        r"رسانه.{0,20}را دنبال کنید",
        r"نسخه چاپ و استوری",
        r"پوستر ویژه",
        r"نماهنگی از رویداد",
        r"ویژه؛? ببینید",
        r"انتشار به مناسبت برگزاری رویداد",
        r"تلگرام\s*[|｜]\s*ایتا\s*[|｜]\s*بله",
        r"@reyhaneh_(contact_ir|khamenei_ir)",
    ]
    return any(re.search(pattern, t, flags=re.IGNORECASE) for pattern in reject_patterns)


def collect_new_posts(
    cfg: dict, state: dict, now: datetime, window_hours: float | None = None
) -> tuple[list[dict], dict]:
    """پست‌های تازه را برمی‌گرداند؛ state را تغییر نمی‌دهد.

    خروجی: (فهرست پست‌ها، بیشترین شناسه‌ی دیده‌شده به ازای هر کانال)
    """
    sources = cfg.get("sources") or []
    max_age = timedelta(hours=float(cfg.get("max_age_hours", 72)))
    first_run = timedelta(hours=float(cfg.get("first_run_hours", 3)))
    window = timedelta(hours=window_hours) if window_hours is not None else None
    blocked = [k for k in (cfg.get("blocked_keywords") or []) if k]
    required = [k for k in (cfg.get("require_keywords") or []) if k]
    min_chars = int(cfg.get("min_text_chars", 0))

    last_seen = state.get("last_seen") or {}
    collected: list[dict] = []
    channel_max: dict[str, int] = {}

    for source in sources:
        channel = str(source.get("id") or "").strip().lstrip("@")
        if not channel:
            continue
        title = source.get("title") or channel

        try:
            source_type = str(source.get("type") or "eitaa").lower()
            if source_type == "telegram":
                page = http_get(f"https://t.me/s/{channel}")
                posts = parse_telegram_page(page, channel)
            elif source_type == "eitaa":
                page = http_get(f"https://eitaa.com/{channel}")
                posts = parse_channel_page(page)
            else:
                log.warning("نوع منبع %s پشتیبانی نمی‌شود: %s", channel, source_type)
                continue
        except Exception as exc:  # noqa: BLE001
            log.error("کانال %s خوانده نشد: %s", channel, exc)
            continue

        if not posts:
            log.warning("کانال %s: هیچ پستی پیدا نشد (تغییر ساختار صفحه؟)", channel)
            continue

        channel_max[channel] = max(p["id"] for p in posts)
        known_id = int(last_seen.get(channel, 0) or 0)

        if window is not None:
            fresh = [p for p in posts if p["dt"] and p["dt"] >= now - window]
        elif known_id:
            fresh = [p for p in posts if p["id"] > known_id]
        else:
            fresh = [p for p in posts if p["dt"] and p["dt"] >= now - first_run]

        for post in fresh:
            if post["dt"] and now - post["dt"] > max_age:
                continue
            post["text"] = clean_text(post["text"], cfg)
            # از کانال مرصوص همه پیام‌های دارای دونقطه دریافت شود؛ تصویر اختیاری است
            if channel == "marsous_bm":
                if not any(mark in post["text"] for mark in (":", "：", "﹕")):
                    continue
                # فقط لینک انتهایی خبر حذف شود؛ متن و لینک‌های میانی دست‌نخورده بمانند
                post["text"] = re.sub(
                    r"(?:[ \t]*\n[ \t]*|[ \t]+)https?://\S+[ \t]*$",
                    "",
                    post["text"],
                ).rstrip()

            # از تلگرام فقط مطالب منتخب و مهم عبور داده شود
            if source_type == "telegram" and source.get("important_only", True):
                if should_skip_telegram_post(post["text"]):
                    log.debug("مطلب تبلیغاتی/رسانه‌ای تلگرام حذف شد: %s", post["href"])
                    continue
                important = [k for k in (cfg.get("telegram_important_keywords") or []) if k]
                if not important or not any(k in post["text"] for k in important):
                    continue
            if not post["text"]:
                continue

            if should_skip_post(post["text"]):
                log.debug("پیام تبلیغاتی یا غیرخبری حذف شد: %s", post.get("link", ""))
                continue

            if blocked and any(k in post["text"] for k in blocked):
                continue
            if required and not any(k in post["text"] for k in required):
                continue
            if len(post["text"]) < min_chars and not (
                cfg.get("include_photos") and (post["photos"] or post["videos"])
            ):
                continue
            post["source_id"] = channel
            post["source_type"] = source_type
            post["source_title"] = title
            collected.append(post)

    collected.sort(key=lambda p: (p["dt"], p["source_id"], p["id"]))
    return collected, channel_max


def dedupe(posts: list[dict], state: dict, cfg: dict) -> list[dict]:
    days = float(cfg.get("dedupe_days", 7))
    cutoff = time.time() - days * 86400
    history = [h for h in state.get("posted", []) if float(h.get("t", 0)) >= cutoff]

    seen_hashes = {h["h"] for h in history}
    seen_prefixes = {h.get("p", "") for h in history if h.get("p")}

    result = []
    for post in posts:
        digest = content_hash(post["text"])
        key = prefix_key(post["text"])
        if digest in seen_hashes or (key and key in seen_prefixes):
            log.debug("تکراری رد شد: %s", post["href"])
            continue
        seen_hashes.add(digest)
        if key:
            seen_prefixes.add(key)
        post["_hash"] = digest
        post["_prefix"] = key
        result.append(post)

    state["posted"] = history
    return result


def remember(state: dict, post: dict) -> None:
    state.setdefault("posted", []).append(
        {"h": post["_hash"], "p": post.get("_prefix", ""), "t": int(time.time()), "u": post["href"]}
    )


def run_once(cfg: dict, dry_run: bool = False, backfill_hours: float | None = None) -> int:
    state = load_json(STATE_PATH, {})
    if not isinstance(state, dict):
        state = {}
    state.setdefault("last_seen", {})
    state.setdefault("posted", [])

    if not dry_run and not (
        (cfg.get("token") or "").strip() and (cfg.get("target_chat_id") or "").strip()
    ):
        log.error("توکن ربات یا آیدی کانال تنظیم نشده است؛ ابتدا config.json را کامل کنید.")
        return 0

    now = datetime.now(timezone.utc)
    posts, channel_max = collect_new_posts(cfg, state, now, window_hours=backfill_hours)
    posts = dedupe(posts, state, cfg)

    cap = int(cfg.get("max_posts_per_run", 25))
    if len(posts) > cap:
        log.warning("%d خبر جدید بود؛ فعلاً %d مورد اول پردازش می‌شود.", len(posts), cap)
        posts = posts[:cap]

    if not posts:
        log.info("خبر جدیدی نیست.")
        if not dry_run:
            for channel, post_id in channel_max.items():
                state["last_seen"][channel] = post_id
            save_json(STATE_PATH, state)
        return 0

    log.info("%d خبر جدید پیدا شد.", len(posts))
    sent = 0
    posted_ids: dict[str, int] = {}

    for post in posts:
        message = compose_message(post, post["source_title"], cfg)
        if dry_run:
            print("\n" + "=" * 70)
            print(message)
            print("رسانه همراه خبر:", f"{len(post.get('photos') or [])} تصویر، {len(post.get('videos') or [])} ویدئو")
            print("=" * 70)
            sent += 1
            continue

        ok, result = send_post_to_channel(cfg, post, message)
        if ok:
            sent += 1
            remember(state, post)
            posted_ids[post["source_id"]] = max(
                posted_ids.get(post["source_id"], 0), post["id"]
            )
            state["last_seen"][post["source_id"]] = posted_ids[post["source_id"]]
            save_json(STATE_PATH, state)
            log.info("ارسال شد: %s (%s)", post["href"], post["source_title"])
        else:
            log.error("ارسال ناموفق %s → %s", post["href"], result)
            if "توکن" in str(result) or "401" in str(result) or "403" in str(result):
                log.error("مشکل توکن/دسترسی؛ این اجرا متوقف شد.")
                break

    if dry_run:
        log.info("حالت آزمایشی: %d خبر نمایش داده شد (چیزی ارسال نشد).", sent)
        return sent

    # برای کانال‌هایی که خبری برایشان ارسال نشد، نشانگر را جلو می‌بریم
    for channel, post_id in channel_max.items():
        if channel not in posted_ids:
            state["last_seen"][channel] = max(int(state["last_seen"].get(channel, 0)), post_id)

    save_json(STATE_PATH, state)
    log.info("پایان: %d از %d خبر ارسال شد.", sent, len(posts))
    return sent


def main() -> int:
    parser = argparse.ArgumentParser(description="جمع‌آور اخبار بافق برای کانال ایتا")
    parser.add_argument("--once", action="store_true", help="یک بار اجرا (مناسب زمان‌بندی)")
    parser.add_argument("--loop", action="store_true", help="اجرای دائمی")
    parser.add_argument("--dry-run", action="store_true", help="فقط نمایش، بدون ارسال")
    parser.add_argument("--test-send", action="store_true", help="ارسال پیام آزمایشی")
    parser.add_argument("--backfill-hours", type=float, default=None, help="نمایش خبرهای N ساعت گذشته")
    parser.add_argument("--verbose", action="store_true", help="لاگ کامل")
    args = parser.parse_args()

    setup_logging(args.verbose)
    cfg = load_config()

    if args.test_send:
        text = "✅ اتصال ربات به کانال برقرار است.\nاین یک پیام آزمایشی از جمع‌آور اخبار بافق است."
        ok, result = send_to_channel(cfg, text)
        print("نتیجه:", result)
        return 0 if ok else 1

    if args.dry_run or args.backfill_hours is not None:
        run_once(cfg, dry_run=True, backfill_hours=args.backfill_hours)
        return 0

    if args.loop:
        interval = max(1, int(cfg.get("poll_interval_minutes", 10)))
        log.info("شروع حلقه؛ هر %d دقیقه.", interval)
        while True:
            try:
                run_once(cfg)
            except Exception as exc:  # noqa: BLE001
                log.exception("خطای غیرمنتظره: %s", exc)
            time.sleep(interval * 60)

    run_once(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
