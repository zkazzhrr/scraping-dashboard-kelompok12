import csv
import io
import os
import re
import sqlite3

from collections import Counter
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import Flask, flash, make_response, redirect, render_template_string, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from deteksi_bahasa import detect_language
from scraper import DB_PATH, init_db, run as run_scraper

BASE_DIR = Path(__file__).resolve().parent
USERS_DB_PATH = str(BASE_DIR / "users.db")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")

PER_PAGE = 50
TOP_GENRES_LIMIT = 15
NON_GENRE_LABELS = {
    "adult",
    "audiobook",
    "book club",
    "novels",
    "read for school",
}

LANGUAGE_LABELS = {
    "en": "English (EN)",
    "id": "Indonesia (ID)",
    "es": "Spanish (ES)",
    "fr": "French (FR)",
    "de": "German (DE)",
    "pt": "Portuguese (PT)",
    "it": "Italian (IT)",
    "nl": "Dutch (NL)",
    "ar": "Arabic (AR)",
    "ja": "Japanese (JA)",
    "ko": "Korean (KO)",
    "zh-cn": "Chinese (ZH-CN)",
    "zh-tw": "Chinese (ZH-TW)",
    "fa": "Persian (FA)",
    "und": "Tidak Terdeteksi (UND)",
}

FALLBACK_COVER = (
    "data:image/svg+xml;utf8,"
    "<svg xmlns='http://www.w3.org/2000/svg' width='300' height='400' viewBox='0 0 300 400'>"
    "<rect width='300' height='400' fill='%23121c33'/>"
    "<rect x='24' y='24' width='252' height='352' rx='14' fill='%231a2744' stroke='%232e416b' stroke-width='2'/>"
    "<text x='150' y='190' fill='%23a98aff' font-family='Segoe UI,Arial' font-size='20' font-weight='700' text-anchor='middle'>GOODREADS</text>"
    "<text x='150' y='220' fill='%238ea4c9' font-family='Segoe UI,Arial' font-size='13' text-anchor='middle'>No Cover Available</text>"
    "</svg>"
)

STARTER_BOOKS = [
    {
        "id": "starter-1",
        "title": "1984",
        "author": "George Orwell",
        "pub_year": "1949",
        "first_published": "June 8, 1949",
        "genres_raw": "Classics | Fiction | Dystopia | Science Fiction",
        "avg_rating": "4.20",
        "ratings_count": 0,
        "reviews_count": 0,
        "cover_url": "",
    },
    {
        "id": "starter-2",
        "title": "The Little Prince",
        "author": "Antoine de Saint-Exupéry",
        "pub_year": "1943",
        "first_published": "April 6, 1943",
        "genres_raw": "Classics | Fiction | Fantasy | Philosophy",
        "avg_rating": "4.33",
        "ratings_count": 0,
        "reviews_count": 0,
        "cover_url": "",
    },
    {
        "id": "starter-3",
        "title": "The Midnight Library",
        "author": "Matt Haig",
        "pub_year": "2020",
        "first_published": "August 13, 2020",
        "genres_raw": "Fiction | Fantasy | Contemporary | Mystery",
        "avg_rating": "3.98",
        "ratings_count": 0,
        "reviews_count": 0,
        "cover_url": "",
    },
    {
        "id": "starter-4",
        "title": "Beach Read",
        "author": "Emily Henry",
        "pub_year": "2020",
        "first_published": "May 19, 2020",
        "genres_raw": "Romance | Contemporary | Chick Lit | Fiction",
        "avg_rating": "4.01",
        "ratings_count": 0,
        "reviews_count": 0,
        "cover_url": "",
    },
]

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "ganti-dengan-secret-key-kelompok")

# State disimpan di memori server agar tidak melebihi batas ukuran cookie browser (4KB)
last_selected_books: list[str] = []
last_scrape_timestamp: str | None = None
scrape_history_log: list[dict] = []
scraping_completed: bool = False


def get_active_books() -> list[str]:
    if not scraping_completed:
        return []
    return [b.strip() for b in last_selected_books if b and b.strip()]


def scrape_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not scraping_completed or not get_active_books():
            flash("Kamu wajib melakukan scraping buku terlebih dahulu sebelum membuka Dashboard, Statistik Data, atau Katalog & Log.")
            return redirect(url_for("scraping_page"))
        return func(*args, **kwargs)
    return wrapper


def format_lang_label(code: str | None) -> str:
    clean = (code or "").strip().lower()
    if not clean:
        return "Tidak Terdeteksi (UND)"
    return LANGUAGE_LABELS.get(clean, f"{clean.upper()}")


def safe_detect_language(text: str | None) -> str:
    try:
        code = (detect_language(text or "") or "").strip().lower()
        return code if code else "und"
    except Exception:
        return "und"


def ensure_metadata_columns() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(scraped_items)").fetchall()}
        for col_name, col_type in [
            ("author", "TEXT"),
            ("pub_year", "TEXT"),
            ("first_published", "TEXT"),
            ("genres_raw", "TEXT"),
            ("avg_rating", "REAL"),
            ("ratings_count", "INTEGER"),
            ("reviews_count", "INTEGER"),
            ("cover_url", "TEXT"),
            ("language", "TEXT"),
        ]:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE scraped_items ADD COLUMN {col_name} {col_type}")

        missing_lang_rows = conn.execute(
            "SELECT id, description FROM scraped_items WHERE language IS NULL OR TRIM(language) = ''"
        ).fetchall()
        if missing_lang_rows:
            for row_id, desc in missing_lang_rows:
                lang_code = safe_detect_language(desc)
                conn.execute(
                    "UPDATE scraped_items SET language = ? WHERE id = ?",
                    (lang_code, row_id),
                )
        conn.commit()
    finally:
        conn.close()


def get_five_year_bucket(year_str: str | None) -> str:
    if not year_str:
        return ""
    match = re.search(r"\b(18\d\d|19\d\d|20\d\d)\b", str(year_str))
    if not match:
        return ""
    year_int = int(match.group(1))
    start = (year_int // 5) * 5
    end = start + 4
    return f"{start}-{end}"


def extract_review_year(date_str: str | None) -> str:
    if not date_str:
        return ""
    match = re.search(r"\b(19\d\d|20\d\d)\b", str(date_str))
    return match.group(1) if match else ""


def parse_date_sort_key(date_str: str | None) -> int:
    text = (date_str or "").strip()
    if not text:
        return 0
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return int(datetime.strptime(text[:25], fmt).timestamp())
        except ValueError:
            continue
    iso_match = re.search(r"\b(20\d\d|19\d\d)-(\d{1,2})-(\d{1,2})\b", text)
    if iso_match:
        y, m, d = map(int, iso_match.groups())
        try:
            return int(datetime(y, m, d).timestamp())
        except ValueError:
            pass
    yr_match = re.search(r"\b(20\d\d|19\d\d)\b", text)
    if yr_match:
        return int(datetime(int(yr_match.group(1)), 1, 1).timestamp())
    return 0


def parse_star_rating(val) -> int | None:
    if val is None:
        return None
    text = str(val).strip()
    if not text:
        return None
    match = re.search(r"([0-5](?:\.\d+)?)", text)
    if not match:
        return None
    try:
        num = float(match.group(1))
        if num <= 0:
            return None
        star = int(round(num))
        return max(1, min(5, star))
    except ValueError:
        return None


def format_rating_display(val) -> str:
    if val is None or str(val).strip() == "":
        return "-"
    try:
        num = float(val)
        return f"{num:.2f}"
    except (TypeError, ValueError):
        return str(val).strip()


def build_genre_ranking(raw_rows: list[tuple]) -> tuple[list[str], set[str], list[list[str]]]:
    genre_counts: dict[str, int] = {}
    parsed_genres_per_row: list[list[str]] = []

    for r in raw_rows:
        genres_raw = (r[9] if len(r) > 9 else "") or ""
        row_genres: list[str] = []
        for part in genres_raw.split("|"):
            cleaned = part.strip()
            if not cleaned:
                continue
            row_genres.append(cleaned)
            if cleaned.lower() not in NON_GENRE_LABELS:
                genre_counts[cleaned] = genre_counts.get(cleaned, 0) + 1
        parsed_genres_per_row.append(row_genres)

    top_genres = [
        g
        for g, _ in sorted(
            genre_counts.items(), key=lambda item: (-item[1], item[0].lower())
        )[:TOP_GENRES_LIMIT]
    ]
    top_genres_lower = {g.lower() for g in top_genres}
    return top_genres, top_genres_lower, parsed_genres_per_row


def build_catalog_from_db(raw_rows: list[tuple], top_genres_lower: set[str]) -> list[dict]:
    books_map: dict[str, dict] = {}
    book_lang_counters: dict[str, Counter] = {}

    for r in raw_rows:
        title = (r[2] or "").strip()
        if not title:
            continue
        author = (r[6] or "").strip() or "Unknown Author"
        first_pub = (r[7] or "").strip()
        pub_year = (r[8] or "").strip()
        genres_raw = (r[9] or "").strip()
        avg_rating_raw = r[10] if len(r) > 10 else None
        ratings_count_raw = r[11] if len(r) > 11 else None
        reviews_count_raw = r[12] if len(r) > 12 else None
        cover_url = ((r[13] if len(r) > 13 else "") or "").strip()
        lang_code = ((r[14] if len(r) > 14 else "") or "").strip().lower() or safe_detect_language(r[3])

        key = title.lower()
        book_lang_counters.setdefault(key, Counter())[lang_code] += 1

        if key not in books_map:
            parts = [p.strip() for p in genres_raw.split("|") if p.strip()]
            primary_genre = parts[0] if parts else "Others"
            has_others = any(p.lower() not in top_genres_lower for p in parts) if parts else True
            year_bucket = get_five_year_bucket(pub_year or first_pub)
            books_map[key] = {
                "id": title,
                "title": title,
                "author": author,
                "pub_year": pub_year,
                "first_published": first_pub,
                "genres_raw": genres_raw,
                "primary_genre": primary_genre,
                "has_others": has_others,
                "year_bucket": year_bucket,
                "avg_rating": format_rating_display(avg_rating_raw),
                "ratings_count": ratings_count_raw or 0,
                "reviews_count": reviews_count_raw or 0,
                "cover_url": cover_url,
                "review_count": 1,
                "top_lang_label": "-",
            }
        else:
            books_map[key]["review_count"] += 1
            if books_map[key]["avg_rating"] == "-" and avg_rating_raw is not None:
                books_map[key]["avg_rating"] = format_rating_display(avg_rating_raw)
            if not books_map[key]["cover_url"] and cover_url:
                books_map[key]["cover_url"] = cover_url
            if not books_map[key]["ratings_count"] and ratings_count_raw:
                books_map[key]["ratings_count"] = ratings_count_raw
            if not books_map[key]["reviews_count"] and reviews_count_raw:
                books_map[key]["reviews_count"] = reviews_count_raw

    for key, item in books_map.items():
        counter = book_lang_counters.get(key)
        if counter:
            top_code = counter.most_common(1)[0][0]
            item["top_lang_label"] = format_lang_label(top_code)

    if books_map:
        return list(books_map.values())

    fallback_list = []
    for item in STARTER_BOOKS:
        parts = [p.strip() for p in item["genres_raw"].split("|") if p.strip()]
        fallback_list.append({
            **item,
            "primary_genre": parts[0] if parts else "Others",
            "has_others": any(p.lower() not in top_genres_lower for p in parts) if parts else True,
            "year_bucket": get_five_year_bucket(item["pub_year"] or item["first_published"]),
            "review_count": 0,
            "top_lang_label": "-",
        })
    return fallback_list


# =========================
# TEMPLATE LOGIN + DAFTAR
# =========================
AUTH_HTML = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DataInsight | {{ 'Daftar' if mode == 'register' else 'Login' }}</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; display: flex; justify-content: center; align-items: center; padding: 25px; font-family: 'Segoe UI', sans-serif; background: #e9efff; color: #26365c; }
.login-container { width: 100%; max-width: 1100px; min-height: 620px; display: grid; grid-template-columns: 1.05fr 0.95fr; background: white; border-radius: 30px; overflow: hidden; box-shadow: 0 20px 55px rgba(65, 78, 130, .16); }
.welcome { position: relative; overflow: hidden; padding: 55px 45px; background: #f1f7ff; display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center; }
.welcome::before { content: ""; position: absolute; width: 390px; height: 390px; border-radius: 50%; background: #dceaff; top: 130px; left: -100px; }
.welcome::after { content: ""; position: absolute; width: 220px; height: 220px; border-radius: 50%; background: #e7ddff; right: -100px; bottom: -50px; }
.welcome h1 { z-index: 1; letter-spacing: 9px; font-size: 31px; color: #355987; margin-bottom: 12px; }
.illustration { z-index: 1; width: 100%; max-width: 370px; margin: 15px 0; }
.welcome h2 { z-index: 1; font-size: 25px; color: #405b91; margin: 15px 0 8px; }
.welcome p { z-index: 1; max-width: 340px; line-height: 1.8; color: #7286a7; font-size: 15px; }
.decor { position: absolute; z-index: 2; font-size: 27px; }
.star-one { top: 90px; left: 75px; }
.star-two { top: 170px; right: 65px; }
.star-three { bottom: 90px; left: 65px; }
.login-form { background: linear-gradient(180deg, #E9DDFF, #DCEBFF); padding: 55px 58px; display: flex; flex-direction: column; justify-content: center; color: #493D70; }
.hello { color: #8060D8; font-size: 15px; font-weight: 600; }
.login-form h2 { font-size: 31px; margin: 10px 0; color: #493D70; }
.subtitle { color: #8276A8; line-height: 1.7; margin-bottom: 20px; font-size: 14px; }
label { display: block; color: #62558C; font-size: 14px; margin: 15px 0 8px; }
input { width: 100%; padding: 15px 19px; border: 1.5px solid #D8C8F5; border-radius: 30px; background: #FAF8FF; color: #493D70; outline: none; font-size: 14px; }
input::placeholder { color: #9B91B5; }
input:focus { border-color: #A98AFF; box-shadow: 0 0 0 3px rgba(169,138,255,.18); }
button { width: 100%; margin-top: 28px; padding: 15px; border: none; border-radius: 30px; background: #A98AFF; color: #FFFFFF; font-weight: bold; font-size: 16px; cursor: pointer; transition: .2s; }
button:hover { background: #9577EA; transform: translateY(-2px); }
.msg { font-size: 13px; margin-bottom: 10px; padding: 9px 14px; border-radius: 14px; }
.msg.error { color: #9E2A4B; background: rgba(255,185,197,.35); }
.msg.ok { color: #2D6A66; background: rgba(184,231,230,.45); }
.alt { text-align: center; color: #8276A8; font-size: 14px; margin: 22px 0 0; }
.alt a { color: #8060D8; font-weight: 600; text-decoration: none; }
.alt a:hover { text-decoration: underline; }
.footer { text-align: center; color: #8276A8; font-size: 12px; margin-top: 22px; }
@media(max-width: 750px) { .login-container { grid-template-columns: 1fr; } .welcome { padding: 35px 25px; } .illustration { max-width: 260px; } .login-form { padding: 40px 28px; } }
</style>
</head>
<body>
<div class="login-container">
    <section class="welcome">
        <span class="decor star-one">✦</span>
        <span class="decor star-two">✧</span>
        <span class="decor star-three">✿</span>
        <h1>WELCOME</h1>
        <svg class="illustration" viewBox="0 0 400 290" xmlns="http://www.w3.org/2000/svg">
            <ellipse cx="200" cy="255" rx="165" ry="15" fill="#c7d9ed"/>
            <path d="M55 230 Q45 170 65 130 M60 185 Q25 160 30 140 M60 170 Q95 140 90 120" fill="none" stroke="#6caa9c" stroke-width="5"/>
            <ellipse cx="30" cy="138" rx="15" ry="8" fill="#8bc5ae" transform="rotate(25 30 138)"/>
            <ellipse cx="91" cy="120" rx="15" ry="8" fill="#8bc5ae" transform="rotate(-25 91 120)"/>
            <path d="M40 225 L80 225 L74 255 L46 255 Z" fill="#e7a6a1"/>
            <rect x="105" y="203" width="165" height="30" rx="5" fill="#8e9fe0"/>
            <rect x="112" y="190" width="155" height="26" rx="5" fill="#fff0d5"/>
            <rect x="120" y="158" width="145" height="32" rx="5" fill="#e99b9e"/>
            <path d="M120 168 H265" stroke="#fff3df" stroke-width="4"/>
            <path d="M105 198 Q155 180 200 205 Q245 180 295 198 L295 260 Q245 240 200 263 Q155 240 105 260 Z" fill="#fff8e9" stroke="#d8bca0" stroke-width="3"/>
            <path d="M200 205 V263" stroke="#d8bca0" stroke-width="3"/>
            <path d="M125 215 Q155 205 180 218 M125 228 Q155 218 180 231 M220 218 Q245 205 275 215 M220 231 Q245 218 275 228" fill="none" stroke="#c8b6a1" stroke-width="2"/>
            <path d="M320 105 L320 220" stroke="#758ba8" stroke-width="5"/>
            <path d="M290 110 Q320 55 350 110 Z" fill="#f6c88c"/>
            <ellipse cx="320" cy="110" rx="30" ry="7" fill="#f8d9a8"/>
            <path d="M180 55 L186 70 L202 72 L190 83 L193 99 L180 91 L167 99 L170 83 L158 72 L174 70 Z" fill="#f2bd82"/>
            <path d="M270 45 L274 55 L285 58 L276 65 L278 76 L270 70 L261 76 L264 65 L255 58 L266 55 Z" fill="#9eb9e9"/>
        </svg>
        <h2>DataInsight</h2>
        <p class="tagline">Discover. Explore. Understand.</p>
        <p>Tempat untuk menjelajahi dan memahami data dengan lebih mudah. Akses, kelola, dan temukan insight dari hasil scraping dalam satu platform yang praktis dan terorganisir.</p>
    </section>

    <section class="login-form">
        <div class="hello">{{ 'JOIN US! ♡' if mode == 'register' else 'HELLO THERE! ♡' }}</div>
        <h2>{{ 'Buat Akun Baru' if mode == 'register' else 'Welcome Back!' }}</h2>
        <p class="subtitle">
            {% if mode == 'register' %}
            Daftar untuk mulai menjelajahi data di DataInsight.
            {% else %}
            Senang melihatmu kembali. Masuk untuk melanjutkan ke dashboard DataInsight.
            {% endif %}
        </p>

        {% for category, message in get_flashed_messages(with_categories=true) %}
        <div class="msg {{ category }}">{{ message }}</div>
        {% endfor %}

        <form method="post">
            <label>Username</label>
            <input type="text" name="username" placeholder="Masukkan username" required>

            <label>Password</label>
            <input type="password" name="password" placeholder="Masukkan password" required {% if mode == 'register' %}minlength="6"{% endif %}>

            {% if mode == 'register' %}
            <label>Ulangi Password</label>
            <input type="password" name="confirm" placeholder="Ketik ulang password" required minlength="6">
            <button type="submit">Daftar ♡</button>
            {% else %}
            <button type="submit">Sign In ♡</button>
            {% endif %}
        </form>

        <p class="alt">
            {% if mode == 'register' %}
            Sudah punya akun? <a href="{{ url_for('login') }}">Login</a>
            {% else %}
            Belum punya akun? <a href="{{ url_for('register') }}">Daftar</a>
            {% endif %}
        </p>
        <div class="footer">DataInsight · Scraping Dashboard Project</div>
    </section>
</div>
</body>
</html>
"""


# =========================
# TEMPLATE TOOLS SCRAPING
# =========================
SCRAPING_HTML = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DataInsight - Tools Scraping</title>
<style>
* { box-sizing: border-box; }

body {
    margin: 0;
    font-family: 'Segoe UI', Arial, sans-serif;
    background: linear-gradient(135deg, #F5F0FF 0%, #EEF5FF 50%, #FFFFFF 100%);
    color: #493D70;
}

.sidebar {
    position: fixed;
    top: 0;
    left: 0;
    width: 260px;
    height: 100vh;
    padding: 34px 24px;
    background: linear-gradient(180deg, #E9DDFF 0%, #DCEBFF 100%);
    color: #49456B;
    border-right: 1px solid #DED7F3;
    display: flex;
    flex-direction: column;
}

.logo { font-size: 26px; font-weight: 800; letter-spacing: 1px; color: #62558C; margin-bottom: 48px; }
.menu-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-bottom: 14px; }
.menu { display: block; padding: 14px 16px; margin-bottom: 10px; border-radius: 12px; color: #493D70; text-decoration: none; }
.menu:hover, .menu.active { background: #D8C8F5; color: #493D70; font-weight: 600; }
.menu.locked { opacity: 0.5; }

.account-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-top: 28px; margin-bottom: 12px; }
.whoami { padding: 0 16px 12px; color: #62558C; font-size: 13px; line-height: 1.5; }
.whoami b { color: #493D70; font-size: 15px; }
.logout { color: #B34A70; }
.sidebar-footer { margin-top: auto; padding-top: 20px; border-top: 1px solid #DED7F3; color: #756B9A; font-size: 13px; line-height: 1.7; }

.main { margin-left: 260px; padding: 36px 40px; min-height: 100vh; }
.topbar { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 22px; }
.topbar h1 { margin: 0; font-size: 28px; font-weight: 800; color: #493D70; }
.topbar p { margin: 6px 0 0; color: #8276A8; font-size: 14px; }

.btn { padding: 11px 16px; border: none; border-radius: 10px; font-size: 13px; font-weight: 600; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; }
.btn-primary { background: #8060d8; color: #fff; }
.btn-primary:hover { background: #9577ea; }
.btn-ghost {
    background: #F0E8FF;
    color: #654A9B;
    border: 1px solid #D8C8F5;
    border-radius: 10px;
    padding: 11px 16px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
}
.btn-ghost:hover { background: #E5D8FF; color: #493D70; border-color: #B99AFF; }

.flash { padding: 13px 18px; margin-bottom: 18px; background: #EFE8FF; border: 1px solid #D5C4FA; color: #493D70; border-radius: 10px; font-weight: 500; }

.category-bar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 18px; }
.pill {
    padding: 8px 16px;
    border-radius: 999px;
    border: 1px solid #D8C8F5;
    background: #E9DDFF;
    color: #493D70;
    font-weight: 600;
    cursor: pointer;
    transition: .15s;
}
.pill:hover { background: #D8C8F5; color: #493D70; }
.pill.active { background: #8060D8; color: #FFFFFF; border-color: #8060D8; }
.pill-clear {
    display: none;
    align-items: center;
    gap: 5px;
    padding: 8px 14px;
    border-radius: 999px;
    border: 1px dashed #B99AFF;
    background: #FFFFFF;
    color: #7655B5;
    font-size: 12px;
    font-weight: 700;
    line-height: 1;
    cursor: pointer;
}
.pill-clear:hover { background: #F5F0FF; }

.toolbar {
    background: #FFFFFF;
    border: 1px solid #E3D7F5;
    border-radius: 14px;
    padding: 20px 24px;
    margin-bottom: 20px;
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    box-shadow: 0 4px 15px rgba(73, 61, 112, 0.06);
}
.filters { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; flex: 1; }
.input-ctrl, .select-ctrl {
    padding: 12px 14px;
    border-radius: 10px;
    border: 1px solid #D8C8F5;
    background: #FAF8FF;
    color: #493D70;
    font-size: 14px;
}
.input-ctrl::placeholder { color: #9B91B5; }
.input-ctrl { min-width: 220px; }
.input-ctrl:focus, .select-ctrl:focus { outline: none; border-color: #a98aff; }
.selection-actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.selected-count { font-size: 13px; color: #7655B5; font-weight: 700; }

.book-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(185px, 1fr));
    gap: 18px;
}

.book-card {
    position: relative;
    background: #FFFFFF;
    border: 1px solid #E3D7F5;
    border-radius: 14px;
    overflow: hidden;
    color: #493D70;
    box-shadow: 0 4px 12px rgba(73, 61, 112, 0.06);
    display: flex;
    flex-direction: column;
}
.book-card:hover { transform: translateY(-3px); border-color: #B99AFF; }
.book-card.selected { border-color: #A98AFF; box-shadow: 0 0 0 2px rgba(169, 138, 255, 0.28); }

.cover-wrap { position: relative; aspect-ratio: 3 / 4; background: #F3EEFF; overflow: hidden; }
.cover-wrap img { width: 100%; height: 100%; object-fit: cover; display: block; }
.check-box { position: absolute; top: 10px; right: 10px; z-index: 2; width: 20px; height: 20px; accent-color: #A98AFF; }
.rating-tag { position: absolute; left: 10px; bottom: 10px; background: #F0E8FF; color: #7655B5; font-weight: 700; padding: 6px 10px; border-radius: 8px; }

.book-body { padding: 12px 13px 14px; display: flex; flex-direction: column; gap: 5px; flex: 1; background: #FFFFFF; }
.book-title { font-size: 14px; font-weight: 700; color: #493D70; line-height: 1.35; }
.book-author { font-size: 12px; color: #766B91; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.book-meta { font-size: 11px; color: #8276A8; }
.book-genre { margin-top: auto; padding-top: 4px; font-size: 11px; color: #8B68D1; }

.empty-filter-box {
    display: none;
    text-align: center;
    padding: 46px 24px;
    background: #FFFFFF;
    border: 1.5px dashed #D8C8F5;
    border-radius: 16px;
    color: #5D5182;
    margin-top: 8px;
}
.empty-filter-box h3 {
    margin: 0 0 8px;
    font-size: 18px;
    color: #493D70;
}
.empty-filter-box p {
    margin: 0 0 16px;
    font-size: 14px;
    color: #8276A8;
}

@media (max-width: 850px) {
  .sidebar { position: relative; width: 100%; height: auto; }
  .main { margin-left: 0; padding: 24px 18px; }
}
</style>
</head>
<body>

<aside class="sidebar">
  <div class="logo">DATAINSIGHT</div>
  <div class="menu-title">MENU UTAMA</div>
  <a href="{{ url_for('scraping_page') }}" class="menu active">⚡ &nbsp; Scraping</a>
  <a href="{{ url_for('dashboard') }}" class="menu {% if not has_scraped %}locked{% endif %}">📊 &nbsp; Dashboard</a>
  <a href="{{ url_for('statistik_page') }}" class="menu {% if not has_scraped %}locked{% endif %}">📈 &nbsp; Statistik Data</a>
  <a href="{{ url_for('katalog_page') }}" class="menu {% if not has_scraped %}locked{% endif %}">🕒 &nbsp; Katalog &amp; Log</a>

  <div class="account-title">AKUN</div>
  <div class="whoami">Masuk sebagai<br><b>{{ session.get('username', 'User') }}</b></div>
  <a href="{{ url_for('logout') }}" class="menu logout">↪ &nbsp; Logout</a>

  <div class="sidebar-footer">
    DataInsight<br>
    Scraping Dashboard<br>
    Project Kelompok 12
  </div>
</aside>

<main class="main">
  <div class="topbar">
    <div>
      <h1>Tools Scraping Buku</h1>
      <p>Wajib pilih buku lalu klik <b>Scrape Terpilih</b> terlebih dahulu sebelum membuka Dashboard, Statistik Data, atau Katalog &amp; Log.</p>
    </div>
  </div>

  {% with messages = get_flashed_messages() %}
    {% if messages %}
      <div class="flash">{{ messages[0] }}</div>
    {% endif %}
  {% endwith %}

  <div class="category-bar" id="categoryBar">
    {% for g in categories %}
    <button type="button" class="pill" data-category="{{ g|lower }}" onclick="toggleCategory(this)">{{ g }}</button>
    {% endfor %}
    {% if has_others %}
    <button type="button" class="pill" data-category="__others__" onclick="toggleCategory(this)">Others</button>
    {% endif %}
    <button type="button" class="pill-clear" id="clearGenreBtn" onclick="clearCategories()">✕ Reset Genre <span id="activeGenreCount">0</span></button>
  </div>

  <form method="post" action="{{ url_for('trigger_scrape') }}" id="scrapeForm">
    <div class="toolbar">
      <div class="filters">
        <input type="text" id="bookSearch" class="input-ctrl" placeholder="Cari judul atau author..." oninput="filterBooks()">
        <select id="periodFilter" class="select-ctrl" onchange="filterBooks()">
          <option value="">Semua Periode Terbit (5 Thn)</option>
          {% for yr in year_ranges %}
          <option value="{{ yr }}">{{ yr }}</option>
          {% endfor %}
        </select>
        <select id="ratingFilter" class="select-ctrl" onchange="filterBooks()">
          <option value="0">Semua Rating</option>
          <option value="0.5">Rating 0.5+</option>
          <option value="1.0">Rating 1.0+</option>
          <option value="1.5">Rating 1.5+</option>
          <option value="2.0">Rating 2.0+</option>
          <option value="2.5">Rating 2.5+</option>
          <option value="3.0">Rating 3.0+</option>
          <option value="3.5">Rating 3.5+</option>
          <option value="4.0">Rating 4.0+</option>
          <option value="4.5">Rating 4.5+</option>
        </select>
      </div>

      <div class="selection-actions">
        <span class="selected-count" id="selectedCount">0 buku dipilih</span>
        <button type="button" class="btn btn-ghost" onclick="toggleVisibleSelection(true)">Pilih Semua</button>
        <button type="button" class="btn btn-ghost" onclick="clearAllSelection()">Reset</button>
        <button type="submit" class="btn btn-primary">↻ Scrape Terpilih</button>
      </div>
    </div>

    <div class="book-grid" id="bookGrid">
      {% for b in books %}
      <label
        class="book-card"
        data-title="{{ (b.title or '')|lower }}"
        data-author="{{ (b.author or '')|lower }}"
        data-genres="{{ (b.genres_raw or '')|lower }}"
        data-others="{{ '1' if b.has_others else '0' }}"
        data-period="{{ b.year_bucket or '' }}"
        data-rating="{{ b.avg_rating if b.avg_rating != '-' else 0 }}"
      >
        <div class="cover-wrap">
          <input type="checkbox" name="selected_books" value="{{ b.title }}" class="check-box" onchange="syncCardState(this)">
          <img
            src="{{ b.cover_url or fallback_cover }}"
            alt="{{ b.title }}"
            onerror="this.onerror=null;this.src='{{ fallback_cover }}';"
          >
          <span class="rating-tag">★ {{ b.avg_rating or '-' }}</span>
        </div>
        <div class="book-body">
          <div class="book-title" title="{{ b.title }}">{{ b.title }}</div>
          <div class="book-author" title="{{ b.author }}">{{ b.author or 'Unknown Author' }}</div>
          <div class="book-meta">{{ b.pub_year or b.first_published or '-' }}</div>
          <div class="book-genre">{{ b.primary_genre or 'Others' }}</div>
        </div>
      </label>
      {% endfor %}
    </div>

    <div class="empty-filter-box" id="emptyFilterBox">
      <h3>Buku tidak ditemukan</h3>
      <p>Silakan pilih kombinasi genre atau filter yang valid.</p>
      <button type="button" class="btn btn-ghost" onclick="resetAllFilters()">Reset Semua Filter</button>
    </div>
  </form>
</main>

<script>
const selectedCategories = new Set();

function updateGenreIndicator() {
  const btn = document.getElementById("clearGenreBtn");
  const countSpan = document.getElementById("activeGenreCount");
  if (!btn || !countSpan) return;
  if (selectedCategories.size > 0) {
    countSpan.textContent = selectedCategories.size;
    btn.style.display = "inline-flex";
  } else {
    btn.style.display = "none";
  }
}

function toggleCategory(btn) {
  const cat = btn.getAttribute("data-category");
  if (!cat) return;
  if (selectedCategories.has(cat)) {
    selectedCategories.delete(cat);
    btn.classList.remove("active");
  } else {
    selectedCategories.add(cat);
    btn.classList.add("active");
  }
  updateGenreIndicator();
  filterBooks();
}

function clearCategories() {
  selectedCategories.clear();
  document.querySelectorAll("#categoryBar .pill.active").forEach(p => p.classList.remove("active"));
  updateGenreIndicator();
  filterBooks();
}

function resetAllFilters() {
  document.getElementById("bookSearch").value = "";
  document.getElementById("periodFilter").value = "";
  document.getElementById("ratingFilter").value = "0";
  clearCategories();
}

function filterBooks() {
  const q = document.getElementById("bookSearch").value.toLowerCase().trim();
  const period = document.getElementById("periodFilter").value;
  const minRating = parseFloat(document.getElementById("ratingFilter").value || "0");
  let visibleCount = 0;

  document.querySelectorAll("#bookGrid .book-card").forEach(card => {
    const title = card.getAttribute("data-title") || "";
    const author = card.getAttribute("data-author") || "";
    const genresRaw = card.getAttribute("data-genres") || "";
    const genreTokens = genresRaw.split("|").map(g => g.trim()).filter(Boolean);
    const isOthers = card.getAttribute("data-others") === "1";
    const cardPeriod = card.getAttribute("data-period") || "";
    const rating = parseFloat(card.getAttribute("data-rating") || "0");

    let matchCat = true;
    if (selectedCategories.size > 0) {
      matchCat = Array.from(selectedCategories).every(cat => {
        if (cat === "__others__") return isOthers;
        return genreTokens.includes(cat);
      });
    }

    const matchText = !q || title.includes(q) || author.includes(q) || genresRaw.includes(q);
    const matchPeriod = !period || cardPeriod === period;
    const matchRating = rating >= minRating;

    const isVisible = matchCat && matchText && matchPeriod && matchRating;
    card.style.display = isVisible ? "" : "none";
    if (isVisible) visibleCount++;
  });

  const emptyBox = document.getElementById("emptyFilterBox");
  if (emptyBox) {
    emptyBox.style.display = visibleCount === 0 ? "block" : "none";
  }
}

function syncCardState(checkbox) {
  const card = checkbox.closest(".book-card");
  if (card) card.classList.toggle("selected", checkbox.checked);
  updateSelectedCount();
}

function toggleVisibleSelection(checked) {
  document.querySelectorAll("#bookGrid .book-card").forEach(card => {
    if (card.style.display !== "none") {
      const cb = card.querySelector(".check-box");
      if (cb) {
        cb.checked = checked;
        card.classList.toggle("selected", checked);
      }
    }
  });
  updateSelectedCount();
}

function clearAllSelection() {
  document.querySelectorAll("#bookGrid .check-box").forEach(cb => {
    cb.checked = false;
    const card = cb.closest(".book-card");
    if (card) card.classList.remove("selected");
  });
  updateSelectedCount();
}

function updateSelectedCount() {
  const count = document.querySelectorAll("#bookGrid .check-box:checked").length;
  document.getElementById("selectedCount").textContent = `${count} buku dipilih`;
}
</script>
</body>
</html>
"""


# =========================
# TEMPLATE DASHBOARD
# =========================
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DataInsight - Dashboard</title>
<style>
* { box-sizing: border-box; }

body {
    margin: 0;
    font-family: 'Segoe UI', Arial, sans-serif;
    background: linear-gradient(180deg, #F5F0FF 0%, #EEF5FF 100%);
    color: #49456B;
}

.sidebar {
    position: fixed;
    top: 0;
    left: 0;
    width: 260px;
    height: 100vh;
    padding: 34px 24px;
    background: linear-gradient(180deg, #E9DDFF 0%, #DCEBFF 100%);
    color: #49456B;
    border-right: 1px solid #DED7F3;
    display: flex;
    flex-direction: column;
}
.logo { font-size: 26px; font-weight: 800; letter-spacing: 1px; color: #62558C; margin-bottom: 48px; }
.menu-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-bottom: 14px; }
.menu { display: block; padding: 14px 16px; margin-bottom: 10px; border-radius: 12px; color: #514875; text-decoration: none; font-size: 15px; transition: .2s; }
.menu:hover, .menu.active { background: #D8C8F5; color: #493D70; font-weight: 600; }

.account-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-top: 28px; margin-bottom: 12px; }
.whoami { padding: 0 16px 12px; color: #62558C; font-size: 13px; line-height: 1.5; }
.whoami b { color: #493D70; font-size: 15px; }
.logout { color: #B34A70; }
.sidebar-footer { margin-top: auto; padding-top: 20px; border-top: 1px solid #D8CDEB; color: #756B9A; font-size: 13px; line-height: 1.7; }

.main { margin-left: 260px; padding: 36px 40px; min-height: 100vh; }
.topbar { display: flex; justify-content: space-between; align-items: center; gap: 20px; margin-bottom: 26px; flex-wrap: wrap; }
.heading h1 { font-size: 28px; margin: 0; color: #493D70; }
.heading p { color: #8276A8; margin: 8px 0 0; font-size: 14px; }

.btn { padding: 10px 16px; border: none; border-radius: 10px; text-decoration: none; font-size: 13px; font-weight: 600; cursor: pointer; display: inline-block; }
.btn-primary { background: #8060d8; color: white; }
.btn-primary:hover { background: #9678ec; }
.btn-export { background: #8b6ce3; color: white; }
.btn-export:hover { background: #7959d4; }
.btn-reset { background: #F0E8FF; color: #62558C; border: 1px solid #D8C8F5; }
.btn-reset:hover { background: #E4D5FF; }

.flash { padding: 13px 18px; margin-bottom: 18px; background: #EFE8FF; border: 1px solid #D5C4FA; color: #493D70; border-radius: 12px; font-size: 14px; }
.scope-note { padding: 12px 16px; margin-bottom: 20px; background: #FFFFFF; border: 1px solid #DED2F5; border-radius: 12px; color: #5D5182; font-size: 13px; }

.stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-bottom: 26px; }
.stat-card {
    padding: 24px;
    background: linear-gradient(135deg, #F0E9FF, #FFFFFF);
    border: 1px solid #DED2F5;
    border-radius: 20px;
    box-shadow: 0 5px 15px rgba(120, 95, 160, 0.08);
}
.stat-card .number { font-size: 32px; font-weight: 800; color: #62558C; margin-bottom: 6px; }
.stat-card .label { color: #8276A8; font-size: 14px; }

.data-card {
    background: #FFFFFF;
    border: 1px solid #DED2F5;
    border-radius: 16px;
    overflow: hidden;
    box-shadow: 0 5px 15px rgba(120, 95, 160, 0.08);
}
.data-header { padding: 20px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px; border-bottom: 1px solid #EDE6F7; }
.data-header h2 { font-size: 20px; margin: 0; color: #493D70; }
.filter-controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.filter-select {
    padding: 10px 14px;
    border-radius: 10px;
    border: 1px solid #DED2F5;
    background: #FAF8FF;
    color: #493D70;
    font-size: 13px;
    min-width: 145px;
}
.filter-select:focus { outline: none; border-color: #a98aff; }

.meta-sub { font-size: 12px; color: #766B91; margin-top: 4px; }
.badge-row { margin-top: 6px; display: flex; flex-wrap: wrap; gap: 6px; }
.genre-badge {
    display: inline-block;
    padding: 3px 8px;
    border-radius: 6px;
    background: #E9DDFF;
    color: #62558C;
    border: 1px solid #D8C8F5;
    font-size: 11px;
    font-weight: 600;
}
.lang-badge {
    display: inline-block;
    padding: 3px 8px;
    border-radius: 6px;
    background: #E3F0FF;
    color: #355987;
    border: 1px solid #C8DDF8;
    font-size: 11px;
    font-weight: 700;
}

.table-wrapper { width: 100%; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 900px; table-layout: fixed; }
th { background: #E9DDFF; color: #493D70; font-size: 13px; font-weight: 700; text-align: left; padding: 15px 16px; }
td { padding: 15px 16px; border-bottom: 1px solid #EDE6F7; color: #5D5182; font-size: 14px; vertical-align: top; }
tbody tr:hover { background: #F8F4FF; }
th:nth-child(1) { width: 65px; }
th:nth-child(2) { width: 105px; }
th:nth-child(3) { width: 240px; }
th:nth-child(4) { width: auto; }
th:nth-child(5) { width: 130px; }
th:nth-child(6) { width: 70px; }

.description { color: #5D5182; line-height: 1.7; overflow-wrap: anywhere; }
.description details { margin-top: 8px; }
.description summary { display: inline-block; cursor: pointer; color: #8060D8; font-size: 13px; font-weight: 600; }
.description summary::-webkit-details-marker { display: none; }
.description details[open] summary { margin-bottom: 8px; }
.full-text { white-space: pre-wrap; overflow-wrap: anywhere; color: #5D5182; }

.link { color: #8060D8; font-weight: 600; text-decoration: none; }
.link:hover { color: #493D70; text-decoration: underline; }
.empty { text-align: center; padding: 35px; color: #8276A8; }

.pagination-bar {
    padding: 16px 24px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    background: #FAF8FF;
    border-top: 1px solid #EDE6F7;
    font-size: 13px;
    color: #62558C;
}
.page-links { display: flex; gap: 8px; align-items: center; }
.page-btn {
    padding: 7px 13px;
    border-radius: 8px;
    border: 1px solid #D8C8F5;
    background: #FFFFFF;
    color: #493D70;
    text-decoration: none;
    font-weight: 600;
}
.page-btn:hover { background: #E9DDFF; }
.page-btn.disabled { opacity: 0.45; pointer-events: none; }

@media (max-width: 900px) {
    .sidebar { position: relative; width: 100%; height: auto; }
    .main { margin-left: 0; padding: 24px 18px; }
    .stats { grid-template-columns: 1fr; }
    .data-header { align-items: flex-start; flex-direction: column; }
    .filter-select { width: 100%; }
}
</style>
</head>
<body>

<aside class="sidebar">
    <div class="logo">DATAINSIGHT</div>
    <div class="menu-title">MENU UTAMA</div>
    <a href="{{ url_for('scraping_page') }}" class="menu">⚡ &nbsp; Scraping</a>
    <a href="{{ url_for('dashboard') }}" class="menu active">📊 &nbsp; Dashboard</a>
    <a href="{{ url_for('statistik_page') }}" class="menu">📈 &nbsp; Statistik Data</a>
    <a href="{{ url_for('katalog_page') }}" class="menu">🕒 &nbsp; Katalog &amp; Log</a>

    <div class="account-title">AKUN</div>
    <div class="whoami">Masuk sebagai<br><b>{{ session.get('username') }}</b></div>
    <a href="{{ url_for('logout') }}" class="menu logout">↪ &nbsp; Logout</a>

    <div class="sidebar-footer">
        DataInsight<br>
        Scraping Dashboard<br>
        Project Kelompok 12
    </div>
</aside>

<main class="main">
    <div class="topbar">
        <div class="heading">
            <h1>Dashboard Ulasan</h1>
            <p>Jelajahi ulasan buku dan bahasa ulasan yang sudah terdeteksi.</p>
        </div>
        <a href="{{ url_for('scraping_page') }}" class="btn btn-primary">+ Pilih Buku Scrape</a>
    </div>

    {% with messages = get_flashed_messages() %}
        {% if messages %}
            <div class="flash">{{ messages[0] }}</div>
        {% endif %}
    {% endwith %}

    {% if focused_books %}
    <div class="scope-note">
        Cakupan aktif: <b>{{ focused_books|length }} buku dipilih</b>
        {% if focused_books|length <= 5 %}({{ focused_books|join(', ') }}){% endif %}
    </div>
    {% endif %}

    <section class="stats">
        <div class="stat-card">
            <div class="number">{{ total }}</div>
            <div class="label">Jumlah Seluruh Ulasan</div>
        </div>
        <div class="stat-card">
            <div class="number">{{ unique_books }}</div>
            <div class="label">Judul Buku Unik dalam Data</div>
        </div>
        <div class="stat-card">
            <div class="number">{{ unique_users }}</div>
            <div class="label">User ID Unik dalam Data</div>
        </div>
    </section>

    <section class="data-card">
        <div class="data-header">
            <h2>Data Hasil Scraping ({{ filtered_total }} ulasan)</h2>
            <form method="get" action="{{ url_for('dashboard') }}" class="filter-controls" id="filterForm">
                <a href="{{ url_for('export_csv_dashboard', lang=selected_lang, genre=selected_genre, year=selected_year, sort=selected_sort) }}" class="btn btn-export">↓ Export CSV</a>

                <select class="filter-select" name="lang" onchange="this.form.submit()">
                    <option value="">Semua Bahasa</option>
                    {% for code, label in available_languages %}
                    <option value="{{ code }}" {% if selected_lang == code %}selected{% endif %}>{{ label }}</option>
                    {% endfor %}
                </select>

                <select class="filter-select" name="genre" onchange="this.form.submit()">
                    <option value="">Semua Genre</option>
                    {% for g in genres %}
                    <option value="{{ g|lower }}" {% if selected_genre == g|lower %}selected{% endif %}>{{ g }}</option>
                    {% endfor %}
                    {% if has_others %}
                    <option value="__others__" {% if selected_genre == '__others__' %}selected{% endif %}>Others</option>
                    {% endif %}
                </select>

                <select class="filter-select" name="year" onchange="this.form.submit()">
                    <option value="">Tahun Ulasan</option>
                    {% for yr in review_years %}
                    <option value="{{ yr }}" {% if selected_year == yr %}selected{% endif %}>{{ yr }}</option>
                    {% endfor %}
                </select>

                <select class="filter-select" name="sort" onchange="this.form.submit()">
                    <option value="default" {% if selected_sort == 'default' %}selected{% endif %}>Urutan Default</option>
                    <option value="newest" {% if selected_sort == 'newest' %}selected{% endif %}>Tanggal Terbaru</option>
                    <option value="oldest" {% if selected_sort == 'oldest' %}selected{% endif %}>Tanggal Terlama</option>
                </select>

                {% if selected_lang or selected_genre or selected_year or selected_sort != 'default' %}
                <a href="{{ url_for('dashboard') }}" class="btn btn-reset">Reset Filter</a>
                {% endif %}
            </form>
        </div>

        <div class="table-wrapper">
            <table id="dataTable">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>User ID</th>
                        <th>Buku &amp; Metadata</th>
                        <th>Deskripsi / Konten</th>
                        <th>Tanggal</th>
                        <th>Link</th>
                    </tr>
                </thead>
                <tbody>
                    {% for r in rows %}
                    {% set author_val = r[6] if r[6] else '-' %}
                    {% set first_pub_val = r[7] if r[7] else '' %}
                    {% set pub_year_val = r[8] if r[8] else '-' %}
                    {% set genres_val = r[9] if r[9] else '' %}
                    {% set avg_rating_val = r[10] if r[10] is not none else '-' %}
                    {% set ratings_cnt_val = r[11] if r[11] is not none else 0 %}
                    {% set reviews_cnt_val = r[12] if r[12] is not none else 0 %}
                    {% set lang_label_val = r[15] if r[15] else 'Tidak Terdeteksi (UND)' %}
                    <tr>
                        <td>{{ r[0] }}</td>
                        <td>{{ r[1] }}</td>
                        <td>
                            <div><b>{{ r[2] }}</b></div>
                            <div class="meta-sub">Author: {{ author_val }}</div>
                            <div class="meta-sub">
                                First Pub: {{ first_pub_val if first_pub_val else pub_year_val }}
                                {% if pub_year_val != '-' %}({{ pub_year_val }}){% endif %}
                            </div>
                            {% if avg_rating_val != '-' or ratings_cnt_val or reviews_cnt_val %}
                            <div class="meta-sub">
                                ★ {{ avg_rating_val }} · {{ ratings_cnt_val }} ratings · {{ reviews_cnt_val }} reviews
                            </div>
                            {% endif %}
                            <div class="badge-row">
                                <span class="lang-badge">{{ lang_label_val }}</span>
                                {% if genres_val %}
                                <span class="genre-badge">{{ genres_val }}</span>
                                {% endif %}
                            </div>
                        </td>
                        <td>
                            <div class="description">
                                {% if r[3] %}
                                    {{ r[3][:180] }}
                                    {% if r[3]|length > 180 %}
                                    <details>
                                        <summary>Lihat selengkapnya ↓</summary>
                                        <div class="full-text">{{ r[3] }}</div>
                                    </details>
                                    {% endif %}
                                {% else %}
                                    Tidak ada deskripsi.
                                {% endif %}
                            </div>
                        </td>
                        <td>{{ r[4] }}</td>
                        <td><a href="{{ r[5] }}" target="_blank" rel="noopener noreferrer" class="link">Lihat</a></td>
                    </tr>
                    {% else %}
                    <tr><td colspan="6" class="empty">Tidak ada ulasan yang cocok dengan filter saat ini.</td></tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>

        {% if total_pages > 1 %}
        <div class="pagination-bar">
            <div>Menampilkan halaman <b>{{ page }}</b> dari <b>{{ total_pages }}</b> ({{ filtered_total }} ulasan)</div>
            <div class="page-links">
                <a class="page-btn {% if page <= 1 %}disabled{% endif %}" href="{{ url_for('dashboard', page=page-1, lang=selected_lang, genre=selected_genre, year=selected_year, sort=selected_sort) }}">← Sebelumnya</a>
                <a class="page-btn {% if page >= total_pages %}disabled{% endif %}" href="{{ url_for('dashboard', page=page+1, lang=selected_lang, genre=selected_genre, year=selected_year, sort=selected_sort) }}">Berikutnya →</a>
            </div>
        </div>
        {% endif %}
    </section>
</main>

</body>
</html>
"""


# =========================
# TEMPLATE KATALOG & LOG
# =========================
KATALOG_HTML = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DataInsight - Katalog &amp; Log</title>
<style>
* { box-sizing: border-box; }

body {
    margin: 0;
    font-family: 'Segoe UI', Arial, sans-serif;
    background: linear-gradient(135deg, #F5F0FF 0%, #EEF5FF 55%, #FFFFFF 100%);
    color: #493D70;
}

.sidebar {
    position: fixed;
    top: 0;
    left: 0;
    width: 260px;
    height: 100vh;
    padding: 34px 24px;
    background: linear-gradient(180deg, #E9DDFF 0%, #DCEBFF 100%);
    color: #49456B;
    border-right: 1px solid #DED7F3;
    display: flex;
    flex-direction: column;
}

.logo { font-size: 26px; font-weight: 800; letter-spacing: 1px; color: #8060D8; margin-bottom: 48px; }
.menu-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-bottom: 14px; }
.menu { display: block; padding: 14px 16px; margin-bottom: 10px; border-radius: 12px; color: #493D70; text-decoration: none; }
.menu:hover, .menu.active { background: #D8C8F5; color: #493D70; font-weight: 600; }

.account-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-top: 28px; margin-bottom: 12px; }
.whoami { padding: 0 16px 12px; color: #62558C; font-size: 13px; line-height: 1.5; }
.whoami b { color: #493D70; font-size: 15px; }
.logout { color: #B34A70; }
.sidebar-footer { margin-top: auto; padding-top: 20px; border-top: 1px solid #D8C8F5; color: #756B9A; font-size: 13px; line-height: 1.7; }

.main { margin-left: 260px; padding: 36px 40px; min-height: 100vh; }
.topbar h1 { margin: 0; font-size: 28px; font-weight: 800; color: #493D70; }
.topbar p { margin: 8px 0 24px; color: #8276A8; font-size: 14px; }

.status-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; margin-bottom: 20px; }
.mini-card {
    background: #FFFFFF;
    border: 1px solid #DED7F3;
    border-radius: 16px;
    padding: 18px 20px;
    box-shadow: 0 4px 14px rgba(120, 95, 160, 0.06);
}
.mini-label { font-size: 12px; font-weight: 700; color: #8276A8; text-transform: uppercase; letter-spacing: 0.6px; margin-bottom: 6px; }
.mini-val { font-size: 15px; font-weight: 700; color: #493D70; line-height: 1.45; }

.card {
    background: #FFFFFF;
    border: 1px solid #DED7F3;
    border-radius: 16px;
    padding: 22px 24px;
    margin-bottom: 20px;
    box-shadow: 0 4px 14px rgba(120, 95, 160, 0.06);
}
.card h2 { margin: 0 0 12px; font-size: 19px; color: #493D70; }

.history-list { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 10px; }
.history-item { padding: 12px 14px; border-radius: 12px; background: #FAF8FF; border: 1px solid #EAE2F8; font-size: 13px; line-height: 1.55; }
.history-time { font-weight: 700; color: #62558C; }
.history-books { color: #756B9A; margin-top: 3px; }

.badge-active {
    display: inline-block;
    margin-left: 6px;
    padding: 2px 8px;
    border-radius: 999px;
    background: #E9DDFF;
    color: #654A9B;
    font-size: 11px;
    font-weight: 700;
}
.lang-pill {
    display: inline-block;
    padding: 3px 9px;
    border-radius: 999px;
    background: #E3F0FF;
    color: #355987;
    font-size: 11px;
    font-weight: 700;
}

.table-wrap { width: 100%; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; margin-top: 8px; background: #FFFFFF; min-width: 780px; }
th, td { text-align: left; padding: 13px 12px; border-bottom: 1px solid #E7E0F5; font-size: 14px; color: #493D70; }
th { color: #493D70; background: #E9DDFF; font-weight: 700; }
tbody tr:hover { background: #F8F4FF; }

@media (max-width: 900px) {
  .sidebar { position: relative; width: 100%; height: auto; }
  .main { margin-left: 0; padding: 24px 18px; }
  .status-grid { grid-template-columns: 1fr; }
}
</style>
</head>
<body>

<aside class="sidebar">
  <div class="logo">DATAINSIGHT</div>
  <div class="menu-title">MENU UTAMA</div>
  <a href="{{ url_for('scraping_page') }}" class="menu">⚡ &nbsp; Scraping</a>
  <a href="{{ url_for('dashboard') }}" class="menu">📊 &nbsp; Dashboard</a>
  <a href="{{ url_for('statistik_page') }}" class="menu">📈 &nbsp; Statistik Data</a>
  <a href="{{ url_for('katalog_page') }}" class="menu active">🕒 &nbsp; Katalog &amp; Log</a>

  <div class="account-title">AKUN</div>
  <div class="whoami">Masuk sebagai<br><b>{{ session.get('username') }}</b></div>
  <a href="{{ url_for('logout') }}" class="menu logout">↪ &nbsp; Logout</a>

  <div class="sidebar-footer">
    DataInsight<br>
    Scraping Dashboard<br>
    Project Kelompok 12
  </div>
</aside>

<main class="main">
  <div class="topbar">
    <h1>Katalog Buku &amp; Log Proses</h1>
    <p>Ringkasan status scraping, riwayat sesi, serta inventaris katalog buku dan bahasa ulasan.</p>
  </div>

  <div class="status-grid">
    <div class="mini-card">
      <div class="mini-label">Status Proses</div>
      <div class="mini-val">{{ 'Siap di Dashboard' if last_selected_books else 'Idle' }}</div>
    </div>
    <div class="mini-card">
      <div class="mini-label">Waktu Scraping Terakhir</div>
      <div class="mini-val">{{ last_scrape_time if last_scrape_time else '-' }}</div>
    </div>
    <div class="mini-card">
      <div class="mini-label">Buku Terakhir Dipilih</div>
      <div class="mini-val">
        {% if last_selected_books %}
          {{ last_selected_books|length }} buku ({{ last_selected_books[:3]|join(', ') }}{% if last_selected_books|length > 3 %}, ...{% endif %})
        {% else %}
          -
        {% endif %}
      </div>
    </div>
  </div>

  <div class="card">
    <h2>Riwayat Log Sesi Scraping</h2>
    {% if scrape_history %}
    <ul class="history-list">
      {% for item in scrape_history %}
      <li class="history-item">
        <div class="history-time">{{ item.timestamp }} — {{ item.status }}</div>
        <div class="history-books">Buku ({{ item.books|length }}): {{ item.books|join(', ') }}</div>
      </li>
      {% endfor %}
    </ul>
    {% else %}
    <div class="history-books">Belum ada riwayat sesi scraping pada sesi ini.</div>
    {% endif %}
  </div>

  <div class="card">
    <h2>Daftar Buku di Katalog ({{ books|length }})</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Judul Buku</th>
            <th>Author</th>
            <th>Rating</th>
            <th>Periode Terbit</th>
            <th>Bahasa Dominan</th>
            <th>Genre</th>
            <th>Ulasan</th>
          </tr>
        </thead>
        <tbody>
          {% for b in books %}
          <tr>
            <td>
              <b>{{ b.title }}</b>
              {% if b.title|lower in active_books_lower %}
              <span class="badge-active">Baru di-scrape</span>
              {% endif %}
            </td>
            <td>{{ b.author }}</td>
            <td>★ {{ b.avg_rating }}</td>
            <td>{{ b.year_bucket or '-' }}</td>
            <td><span class="lang-pill">{{ b.top_lang_label }}</span></td>
            <td>{{ b.genres_raw or 'Others' }}</td>
            <td>{{ b.review_count }}</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
  </div>
</main>
</body>
</html>
"""


# =========================
# TEMPLATE STATISTIK DATA
# =========================
STATISTIK_HTML = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DataInsight - Statistik Data</title>
<style>
* { box-sizing: border-box; }

body {
    margin: 0;
    font-family: 'Segoe UI', Arial, sans-serif;
    background: linear-gradient(135deg, #F5F0FF 0%, #EEF5FF 55%, #FFFFFF 100%);
    color: #493D70;
}

.sidebar {
    position: fixed;
    top: 0;
    left: 0;
    width: 260px;
    height: 100vh;
    padding: 34px 24px;
    background: linear-gradient(180deg, #E9DDFF 0%, #DCEBFF 100%);
    color: #49456B;
    border-right: 1px solid #DED7F3;
    display: flex;
    flex-direction: column;
}

.logo { font-size: 26px; font-weight: 800; letter-spacing: 1px; color: #8060D8; margin-bottom: 48px; }
.menu-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-bottom: 14px; }
.menu { display: block; padding: 14px 16px; margin-bottom: 10px; border-radius: 12px; color: #493D70; text-decoration: none; font-size: 15px; transition: .2s; }
.menu:hover, .menu.active { background: #D8C8F5; color: #493D70; font-weight: 600; }

.account-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-top: 28px; margin-bottom: 12px; }
.whoami { padding: 0 16px 12px; color: #62558C; font-size: 13px; line-height: 1.5; }
.whoami b { color: #493D70; font-size: 15px; }
.logout { color: #B34A70; }
.sidebar-footer { margin-top: auto; padding-top: 20px; border-top: 1px solid #D8C8F5; color: #756B9A; font-size: 13px; line-height: 1.7; }

.main { margin-left: 260px; padding: 36px 40px; min-height: 100vh; }
.topbar h1 { margin: 0; font-size: 30px; font-weight: 800; color: #493D70; }
.topbar p { margin: 8px 0 22px; color: #8276A8; font-size: 14px; }

.scope-bar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 24px; }
.scope-label { font-size: 13px; font-weight: 700; color: #62558C; }
.scope-select {
    padding: 11px 16px;
    border-radius: 10px;
    border: 1px solid #D8C8F5;
    background: #FFFFFF;
    color: #493D70;
    font-size: 14px;
    font-weight: 600;
    min-width: 240px;
    box-shadow: 0 4px 12px rgba(120, 95, 160, 0.06);
}

.kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 18px;
    margin-bottom: 26px;
}
.kpi-card {
    background: #FFFFFF;
    border: 1px solid #E3D7F5;
    border-radius: 18px;
    padding: 20px 22px;
    box-shadow: 0 6px 18px rgba(120, 95, 160, 0.07);
}
.kpi-value { font-size: 26px; font-weight: 800; color: #8060D8; line-height: 1.25; margin-bottom: 6px; overflow-wrap: anywhere; }
.kpi-label { font-size: 13px; font-weight: 600; color: #5D5182; }

.charts-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 22px;
}
.chart-card {
    background: #FFFFFF;
    border: 1px solid #E3D7F5;
    border-radius: 18px;
    padding: 22px 24px;
    box-shadow: 0 6px 18px rgba(120, 95, 160, 0.07);
}
.chart-card.full-span { grid-column: 1 / -1; }
.chart-card h2 { margin: 0 0 6px; font-size: 16px; font-weight: 700; color: #493D70; text-align: center; }
.chart-sub { margin: 0 0 14px; font-size: 12px; color: #8276A8; text-align: center; }
.chart-canvas-wrap { position: relative; height: 295px; }

@media (max-width: 1120px) {
    .kpi-grid { grid-template-columns: repeat(2, 1fr); }
}
@media (max-width: 960px) {
    .sidebar { position: relative; width: 100%; height: auto; }
    .main { margin-left: 0; padding: 24px 18px; }
    .kpi-grid, .charts-grid { grid-template-columns: 1fr; }
    .chart-card.full-span { grid-column: auto; }
}
</style>
</head>
<body>

<aside class="sidebar">
  <div class="logo">DATAINSIGHT</div>
  <div class="menu-title">MENU UTAMA</div>
  <a href="{{ url_for('scraping_page') }}" class="menu">⚡ &nbsp; Scraping</a>
  <a href="{{ url_for('dashboard') }}" class="menu">📊 &nbsp; Dashboard</a>
  <a href="{{ url_for('statistik_page') }}" class="menu active">📈 &nbsp; Statistik Data</a>
  <a href="{{ url_for('katalog_page') }}" class="menu">🕒 &nbsp; Katalog &amp; Log</a>

  <div class="account-title">AKUN</div>
  <div class="whoami">Masuk sebagai<br><b>{{ session.get('username') or 'None' }}</b></div>
  <a href="{{ url_for('logout') }}" class="menu logout">↪ &nbsp; Logout</a>

  <div class="sidebar-footer">
    DataInsight<br>
    Scraping Dashboard<br>
    Project Kelompok 12
  </div>
</aside>

<main class="main">
  <div class="topbar">
    <h1>Statistik &amp; Analitik Data</h1>
    <p>Ringkasan metrik, rating bintang, bahasa ulasan, dan visualisasi data buku pilihan hasil scraping.</p>
  </div>

  <form method="get" class="scope-bar">
    <label for="scopeSelect" class="scope-label">Cakupan Buku Pilihan:</label>
    <select id="scopeSelect" name="scope" class="scope-select" onchange="this.form.submit()">
      <option value="__selected__" {% if scope == '__selected__' %}selected{% endif %}>Semua Buku Terpilih</option>
      {% for title in book_options %}
      <option value="{{ title }}" {% if scope == title %}selected{% endif %}>{{ title }}</option>
      {% endfor %}
    </select>
  </form>

  <section class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-value">{{ avg_rating_stat }}</div>
      <div class="kpi-label">Rata-rata Rating</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-value">{{ avg_review_words }}</div>
      <div class="kpi-label">Rata-rata Panjang Ulasan (Kata)</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-value">{{ dominant_genre }}</div>
      <div class="kpi-label">Genre Teratas · {{ dominant_genre_note }}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-value">{{ dominant_lang }}</div>
      <div class="kpi-label">Bahasa Dominan ({{ dominant_lang_pct }}%)</div>
    </div>
  </section>

  <section class="charts-grid">
    <div class="chart-card">
      <h2>Jumlah Ulasan per Buku (Top 10)</h2>
      <p class="chart-sub">Total ulasan yang berhasil ditarik untuk tiap buku</p>
      <div class="chart-canvas-wrap">
        <canvas id="reviewsPerBookChart"></canvas>
      </div>
    </div>

    <div class="chart-card">
      <h2>Distribusi Rating Bintang</h2>
      <p class="chart-sub">{{ rating_dist_subtitle }}</p>
      <div class="chart-canvas-wrap">
        <canvas id="ratingStarChart"></canvas>
      </div>
    </div>

    <div class="chart-card">
      <h2>Distribusi Top Genre</h2>
      <p class="chart-sub">Frekuensi kemunculan genre pada ulasan terpilih</p>
      <div class="chart-canvas-wrap">
        <canvas id="topGenreChart"></canvas>
      </div>
    </div>

    <div class="chart-card">
      <h2>Distribusi Bahasa Ulasan</h2>
      <p class="chart-sub">Hasil deteksi otomatis menggunakan langdetect</p>
      <div class="chart-canvas-wrap">
        <canvas id="languageDistChart"></canvas>
      </div>
    </div>

    <div class="chart-card full-span">
      <h2>Distribusi Panjang Ulasan</h2>
      <p class="chart-sub">Perbandingan proporsi ulasan singkat dan ulasan panjang</p>
      <div class="chart-canvas-wrap">
        <canvas id="reviewLengthChart"></canvas>
      </div>
    </div>
  </section>
</main>

<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<script>
(function() {
    const bookLabelsRaw = {{ book_labels|tojson }};
    const bookValues = {{ book_values|tojson }};
    const starLabels = {{ star_labels|tojson }};
    const starValues = {{ star_values|tojson }};
    const genreLabels = {{ genre_labels|tojson }};
    const genreValues = {{ genre_values|tojson }};
    const langLabels = {{ lang_labels|tojson }};
    const langValues = {{ lang_values|tojson }};
    const lengthCounts = {{ length_counts|tojson }};

    function wrapTwoLines(label, maxChars = 22) {
        if (typeof label !== "string" || label.length <= maxChars) return label;
        const words = label.split(/\s+/);
        let line1 = "";
        let idx = 0;

        for (; idx < words.length; idx++) {
            const candidate = line1 ? `${line1} ${words[idx]}` : words[idx];
            if (candidate.length <= maxChars || !line1) {
                line1 = candidate;
            } else {
                break;
            }
        }

        let line2 = words.slice(idx).join(" ");
        if (!line2) return line1;
        if (line2.length > maxChars + 4) {
            line2 = line2.slice(0, maxChars + 1).trimEnd() + "...";
        }
        return [line1, line2];
    }

    const wrappedBookLabels = bookLabelsRaw.map(lbl => wrapTwoLines(lbl, 22));
    const palette = ["#8060D8", "#6C8AE4", "#9E8CE8", "#5BB5C9", "#B47AEA", "#7DA3F2", "#A994E8", "#69A9C8"];
    const starColors = ["#E57399", "#F29D7E", "#F4C96B", "#7DA3F2", "#8060D8"];
    const tickColor = "#5D5182";
    const gridColor = "#EDE6F8";

    new Chart(document.getElementById("reviewsPerBookChart"), {
        type: "bar",
        data: {
            labels: wrappedBookLabels,
            datasets: [{
                label: "Ulasan Terambil",
                data: bookValues,
                backgroundColor: "#8060D8",
                borderColor: "#6847C4",
                borderWidth: 1,
                borderRadius: 8,
                maxBarThickness: 48
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: {
                    backgroundColor: "#3D3161",
                    padding: 10,
                    cornerRadius: 8,
                    callbacks: {
                        title: (items) => bookLabelsRaw[items[0].dataIndex] || "",
                        label: (ctx) => ` ${ctx.parsed.y} ulasan`
                    }
                }
            },
            scales: {
                x: { ticks: { color: tickColor, maxRotation: 0, minRotation: 0, autoSkip: false }, grid: { display: false } },
                y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } }
            }
        }
    });

    new Chart(document.getElementById("ratingStarChart"), {
        type: "bar",
        data: {
            labels: starLabels,
            datasets: [{
                label: "Jumlah",
                data: starValues,
                backgroundColor: starColors,
                borderRadius: 8,
                maxBarThickness: 46
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: {
                    backgroundColor: "#3D3161",
                    padding: 10,
                    cornerRadius: 8,
                    callbacks: {
                        label: (ctx) => ` ${ctx.parsed.y} data`
                    }
                }
            },
            scales: {
                x: { ticks: { color: tickColor }, grid: { display: false } },
                y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } }
            }
        }
    });

    new Chart(document.getElementById("topGenreChart"), {
        type: "bar",
        data: {
            labels: genreLabels,
            datasets: [{
                label: "Kemunculan Genre",
                data: genreValues,
                backgroundColor: "#6C8AE4",
                borderColor: "#5372D1",
                borderWidth: 1,
                borderRadius: 8,
                maxBarThickness: 28
            }]
        },
        options: {
            indexAxis: "y",
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: { backgroundColor: "#3D3161", padding: 10, cornerRadius: 8 }
            },
            scales: {
                x: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
                y: { ticks: { color: tickColor }, grid: { display: false } }
            }
        }
    });

    new Chart(document.getElementById("languageDistChart"), {
        type: "bar",
        data: {
            labels: langLabels,
            datasets: [{
                label: "Jumlah Ulasan",
                data: langValues,
                backgroundColor: palette,
                borderRadius: 8,
                maxBarThickness: 42
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: { backgroundColor: "#3D3161", padding: 10, cornerRadius: 8 }
            },
            scales: {
                x: { ticks: { color: tickColor, maxRotation: 20, minRotation: 0 }, grid: { display: false } },
                y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } }
            }
        }
    });

    new Chart(document.getElementById("reviewLengthChart"), {
        type: "doughnut",
        data: {
            labels: ["Ulasan Singkat (<50 kata)", "Ulasan Panjang (≥50 kata)"],
            datasets: [{
                data: lengthCounts,
                backgroundColor: ["#9E8CE8", "#6C8AE4"],
                borderColor: "#FFFFFF",
                borderWidth: 2,
                hoverOffset: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: "60%",
            plugins: {
                legend: { position: "bottom", labels: { color: tickColor, padding: 14, usePointStyle: true } },
                tooltip: { backgroundColor: "#3D3161", padding: 10, cornerRadius: 8 }
            }
        }
    });
})();
</script>
</body>
</html>
"""


# =========================
# AKUN PENGGUNA
# =========================
def init_users() -> None:
    conn = sqlite3.connect(USERS_DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE COLLATE NOCASE,
            password_hash TEXT,
            created_at TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login"))
        return func(*args, **kwargs)
    return wrapper


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if not USERNAME_RE.match(username):
            flash("Username 3-30 karakter: huruf, angka, titik, garis bawah, atau strip.", "error")
        elif len(password) < 6:
            flash("Password minimal 6 karakter.", "error")
        elif password != confirm:
            flash("Konfirmasi password tidak sama.", "error")
        else:
            conn = sqlite3.connect(USERS_DB_PATH)
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password),
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                )
                conn.commit()
                flash("Akun berhasil dibuat. Silakan login.", "ok")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("Username sudah dipakai.", "error")
            finally:
                conn.close()
    return render_template_string(AUTH_HTML, mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        uname = request.form.get("username", "").strip()
        pwd = request.form.get("password", "")
        conn = sqlite3.connect(USERS_DB_PATH)
        row = conn.execute(
            "SELECT username, password_hash FROM users WHERE username = ?", (uname,)
        ).fetchone()
        conn.close()
        if row and check_password_hash(row[1], pwd):
            session["logged_in"] = True
            session["username"] = row[0]
            return redirect(url_for("scraping_page"))
        flash("Username atau password salah.", "error")
    return render_template_string(AUTH_HTML, mode="login")


@app.route("/logout")
def logout():
    global scraping_completed, last_selected_books
    scraping_completed = False
    last_selected_books = []
    session.clear()
    return redirect(url_for("login"))


def fetch_raw_scraped_rows() -> list[tuple]:
    init_db()
    ensure_metadata_columns()
    conn = sqlite3.connect(DB_PATH)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(scraped_items)").fetchall()}
        review_rating_col = next(
            (c for c in ("user_rating", "review_rating", "rating", "stars") if c in cols),
            None,
        )
        rating_expr = review_rating_col if review_rating_col else "NULL"

        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, user_id, book_title, description, review_date, review_url, "
            "author, first_published, pub_year, genres_raw, "
            f"avg_rating, ratings_count, reviews_count, cover_url, language, {rating_expr} "
            "FROM scraped_items ORDER BY id DESC"
        )
        return cursor.fetchall()
    finally:
        conn.close()


def get_filtered_dashboard_rows(
    focused_lower: set[str],
    selected_lang: str = "",
    selected_genre: str = "",
    selected_year: str = "",
    selected_sort: str = "default",
):
    raw_rows = fetch_raw_scraped_rows()
    top_genres, top_genres_lower, parsed_genres_per_row = build_genre_ranking(raw_rows)

    scope_rows = []
    review_year_set: set[str] = set()
    lang_codes_seen: set[str] = set()
    has_others = False

    for r, row_genres in zip(raw_rows, parsed_genres_per_row):
        book_title_val = (r[2] or "").strip()
        if not focused_lower or book_title_val.lower() not in focused_lower:
            continue

        lang_code = ((r[14] if len(r) > 14 else "") or "").strip().lower() or "und"
        lang_label = format_lang_label(lang_code)
        lang_codes_seen.add(lang_code)

        review_year = extract_review_year(r[4] or "")
        if review_year:
            review_year_set.add(review_year)

        has_other_genre = 1 if any(g.lower() not in top_genres_lower for g in row_genres) else 0
        if has_other_genre:
            has_others = True

        date_ts = parse_date_sort_key(r[4] or "")
        scope_rows.append((*r[:14], lang_code, lang_label, review_year, has_other_genre, date_ts))

    total = len(scope_rows)
    unique_books = len({r[2] for r in scope_rows if r[2]})
    unique_users = len({r[1] for r in scope_rows if r[1]})

    filtered_rows = []
    for row in scope_rows:
        if selected_lang and row[14].lower() != selected_lang.lower():
            continue
        if selected_genre == "__others__":
            if row[17] != 1:
                continue
        elif selected_genre:
            if selected_genre.lower() not in (row[9] or "").lower():
                continue
        if selected_year and row[16] != selected_year:
            continue
        filtered_rows.append(row)

    if selected_sort == "newest":
        filtered_rows.sort(key=lambda item: (item[18], item[0]), reverse=True)
    elif selected_sort == "oldest":
        filtered_rows.sort(key=lambda item: (item[18], -item[0]))

    review_years = sorted(review_year_set, reverse=True)
    available_languages = sorted(
        [(code, format_lang_label(code)) for code in lang_codes_seen],
        key=lambda item: item[1],
    )

    return {
        "filtered_rows": filtered_rows,
        "total": total,
        "unique_books": unique_books,
        "unique_users": unique_users,
        "genres": top_genres,
        "has_others": has_others,
        "review_years": review_years,
        "available_languages": available_languages,
    }


# =========================
# HALAMAN TOOLS SCRAPING
# =========================
@app.route("/")
@login_required
def scraping_page():
    raw_rows = fetch_raw_scraped_rows()
    top_genres, top_genres_lower, _ = build_genre_ranking(raw_rows)
    books = build_catalog_from_db(raw_rows, top_genres_lower)

    year_range_set = {b["year_bucket"] for b in books if b.get("year_bucket")}
    year_ranges = sorted(
        year_range_set,
        key=lambda bucket: int(bucket.split("-")[0]),
        reverse=True,
    )
    has_others = any(b.get("has_others") for b in books)

    return render_template_string(
        SCRAPING_HTML,
        books=books,
        categories=top_genres,
        has_others=has_others,
        year_ranges=year_ranges,
        fallback_cover=FALLBACK_COVER,
        has_scraped=bool(get_active_books()),
    )


# =========================
# DASHBOARD ULASAN
# =========================
@app.route("/dashboard")
@login_required
@scrape_required
def dashboard():
    focused_books = get_active_books()
    focused_lower = {b.lower() for b in focused_books}

    selected_lang = (request.args.get("lang") or "").strip().lower()
    selected_genre = (request.args.get("genre") or "").strip().lower()
    selected_year = (request.args.get("year") or "").strip()
    selected_sort = (request.args.get("sort") or "default").strip().lower()
    if selected_sort not in ("default", "newest", "oldest"):
        selected_sort = "default"

    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1

    data = get_filtered_dashboard_rows(
        focused_lower=focused_lower,
        selected_lang=selected_lang,
        selected_genre=selected_genre,
        selected_year=selected_year,
        selected_sort=selected_sort,
    )

    filtered_rows = data["filtered_rows"]
    filtered_total = len(filtered_rows)
    total_pages = max(1, (filtered_total + PER_PAGE - 1) // PER_PAGE)
    if page > total_pages:
        page = total_pages

    start_idx = (page - 1) * PER_PAGE
    page_rows = filtered_rows[start_idx : start_idx + PER_PAGE]

    return render_template_string(
        DASHBOARD_HTML,
        rows=page_rows,
        total=data["total"],
        filtered_total=filtered_total,
        unique_books=data["unique_books"],
        unique_users=data["unique_users"],
        genres=data["genres"],
        has_others=data["has_others"],
        review_years=data["review_years"],
        available_languages=data["available_languages"],
        focused_books=focused_books,
        selected_lang=selected_lang,
        selected_genre=selected_genre,
        selected_year=selected_year,
        selected_sort=selected_sort,
        page=page,
        total_pages=total_pages,
    )


@app.route("/export-csv")
@login_required
@scrape_required
def export_csv_dashboard():
    focused_lower = {b.lower() for b in get_active_books()}
    data = get_filtered_dashboard_rows(
        focused_lower=focused_lower,
        selected_lang=(request.args.get("lang") or "").strip().lower(),
        selected_genre=(request.args.get("genre") or "").strip().lower(),
        selected_year=(request.args.get("year") or "").strip(),
        selected_sort=(request.args.get("sort") or "default").strip().lower(),
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID", "User ID", "Judul Buku",
        "Deskripsi", "Tanggal Ulasan", "Link Goodreads", "Bahasa"
    ])

    for r in data["filtered_rows"]:
        writer.writerow([r[0], r[1], r[2], r[3], r[4], r[5], r[14]])

    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Disposition"] = "attachment; filename=datainsight_ulasan.csv"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response


# =========================
# KATALOG & LOG
# =========================
@app.route("/katalog")
@login_required
@scrape_required
def katalog_page():
    raw_rows = fetch_raw_scraped_rows()
    _, top_genres_lower, _ = build_genre_ranking(raw_rows)
    all_books = build_catalog_from_db(raw_rows, top_genres_lower)

    active_books = get_active_books()
    active_books_lower = {b.lower() for b in active_books}
    books = [b for b in all_books if (b.get("title") or "").strip().lower() in active_books_lower]

    return render_template_string(
        KATALOG_HTML,
        books=books,
        last_selected_books=active_books,
        last_scrape_time=last_scrape_timestamp,
        scrape_history=scrape_history_log,
        active_books_lower=active_books_lower,
    )


# =========================
# STATISTIK DATA
# =========================
@app.route("/statistik")
@login_required
@scrape_required
def statistik_page():
    raw_rows = fetch_raw_scraped_rows()
    _, _, parsed_genres_per_row = build_genre_ranking(raw_rows)

    focused_books = get_active_books()
    focused_lower = {b.lower() for b in focused_books}

    scope_book_options = focused_books

    raw_scope = (request.args.get("scope") or "").strip()
    if raw_scope and raw_scope != "all" and raw_scope.lower() in focused_lower:
        selected_scope = raw_scope
    else:
        selected_scope = "__selected__"

    if selected_scope == "__selected__":
        filtered_pairs = [
            (r, g)
            for r, g in zip(raw_rows, parsed_genres_per_row)
            if (r[2] or "").strip().lower() in focused_lower
        ]
    else:
        scope_lower = selected_scope.lower()
        filtered_pairs = [
            (r, g)
            for r, g in zip(raw_rows, parsed_genres_per_row)
            if (r[2] or "").strip().lower() == scope_lower
        ]

    star_counts = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    has_review_level_rating = any(
        (len(r) > 15 and parse_star_rating(r[15]) is not None)
        for r, _ in filtered_pairs
    )

    book_ratings_map: dict[str, float] = {}
    row_ratings: list[float] = []

    if has_review_level_rating:
        rating_dist_subtitle = "Sebaran jumlah ulasan berdasarkan rating bintang (1★ – 5★)"
        for r, _ in filtered_pairs:
            raw_val = r[15] if len(r) > 15 else None
            star = parse_star_rating(raw_val)
            if star is not None:
                star_counts[star] += 1
                try:
                    row_ratings.append(float(re.search(r"([0-5](?:\.\d+)?)", str(raw_val)).group(1)))
                except Exception:
                    pass
    else:
        rating_dist_subtitle = "Sebaran jumlah ulasan menurut kategori bintang rating buku (1★ – 5★)"
        for r, _ in filtered_pairs:
            if r[10] is not None and str(r[10]).strip() != "":
                try:
                    val = float(r[10])
                    row_ratings.append(val)
                    b_key = (r[2] or "").strip().lower()
                    if b_key and b_key not in book_ratings_map:
                        book_ratings_map[b_key] = val
                    star = parse_star_rating(val)
                    if star is not None:
                        star_counts[star] += 1
                except (TypeError, ValueError):
                    pass

    if has_review_level_rating and row_ratings:
        avg_rating_stat = round(sum(row_ratings) / len(row_ratings), 2)
    elif book_ratings_map:
        avg_rating_stat = round(sum(book_ratings_map.values()) / len(book_ratings_map), 2)
    elif row_ratings:
        avg_rating_stat = round(sum(row_ratings) / len(row_ratings), 2)
    else:
        avg_rating_stat = 0.0

    star_labels = ["1 ★", "2 ★", "3 ★", "4 ★", "5 ★"]
    star_values = [star_counts[1], star_counts[2], star_counts[3], star_counts[4], star_counts[5]]

    word_counts: list[int] = []
    short_reviews = 0
    long_reviews = 0
    lang_counts: Counter = Counter()

    for r, _ in filtered_pairs:
        desc_text = str(r[3] or "").strip()
        wc = len(desc_text.split()) if desc_text else 0
        word_counts.append(wc)
        if wc < 50:
            short_reviews += 1
        else:
            long_reviews += 1

        lang_code = ((r[14] if len(r) > 14 else "") or "").strip().lower() or "und"
        lang_counts[lang_code] += 1

    avg_review_words = round(sum(word_counts) / len(word_counts), 1) if word_counts else 0.0

    total_lang_mentions = sum(lang_counts.values())
    sorted_lang_items = sorted(lang_counts.items(), key=lambda item: (-item[1], item[0]))
    if sorted_lang_items and total_lang_mentions > 0:
        dominant_lang = sorted_lang_items[0][0].upper()
        dominant_lang_pct = round((sorted_lang_items[0][1] / total_lang_mentions) * 100, 1)
    else:
        dominant_lang = "-"
        dominant_lang_pct = 0.0

    lang_labels = [format_lang_label(code) for code, _ in sorted_lang_items[:8]]
    lang_values = [cnt for _, cnt in sorted_lang_items[:8]]

    genre_counts: dict[str, int] = {}
    for _, row_genres in filtered_pairs:
        for g in row_genres:
            if g.lower() not in NON_GENRE_LABELS:
                genre_counts[g] = genre_counts.get(g, 0) + 1

    sorted_genre_items = sorted(genre_counts.items(), key=lambda item: (-item[1], item[0].lower()))
    if sorted_genre_items:
        dominant_genre = sorted_genre_items[0][0]
        unique_genre_counts = {cnt for _, cnt in sorted_genre_items}
        if len(unique_genre_counts) == 1:
            dominant_genre_note = "Proporsi setara (1:1)"
        else:
            total_g = sum(genre_counts.values())
            pct = round((sorted_genre_items[0][1] / total_g) * 100, 1) if total_g else 0.0
            dominant_genre_note = f"{pct}% total kemunculan"
    else:
        dominant_genre = "-"
        dominant_genre_note = "Belum ada data genre"

    top_genre_slice = sorted_genre_items[:8]
    genre_labels = [item[0] for item in top_genre_slice]
    genre_values = [item[1] for item in top_genre_slice]

    review_per_book: dict[str, int] = {}
    for r, _ in filtered_pairs:
        title = (r[2] or "").strip()
        if title:
            review_per_book[title] = review_per_book.get(title, 0) + 1

    sorted_books = sorted(review_per_book.items(), key=lambda item: (-item[1], item[0].lower()))[:10]
    book_labels = [item[0] for item in sorted_books]
    book_values = [item[1] for item in sorted_books]

    return render_template_string(
        STATISTIK_HTML,
        scope=selected_scope,
        focused_books=focused_books,
        book_options=scope_book_options,
        avg_rating_stat=avg_rating_stat,
        avg_review_words=avg_review_words,
        dominant_genre=dominant_genre,
        dominant_genre_note=dominant_genre_note,
        dominant_lang=dominant_lang,
        dominant_lang_pct=dominant_lang_pct,
        rating_dist_subtitle=rating_dist_subtitle,
        star_labels=star_labels,
        star_values=star_values,
        book_labels=book_labels,
        book_values=book_values,
        genre_labels=genre_labels,
        genre_values=genre_values,
        lang_labels=lang_labels,
        lang_values=lang_values,
        length_counts=[short_reviews, long_reviews],
    )


# =========================
# MENJALANKAN SCRAPING
# =========================
@app.route("/scrape", methods=["POST"])
@login_required
def trigger_scrape():
    global last_selected_books, last_scrape_timestamp, scrape_history_log, scraping_completed

    selected = [
        s.strip()
        for s in request.form.getlist("selected_books")
        if s.strip()
    ]

    if not selected:
        last_selected_books = []
        scraping_completed = False
        flash("Pilih minimal satu buku terlebih dahulu.")
        return redirect(url_for("scraping_page"))

    last_selected_books = selected
    scraping_completed = True
    now_str = datetime.now().strftime("%d %b %Y, %H:%M:%S")

    try:
        run_scraper(selected)
        ensure_metadata_columns()
        last_scrape_timestamp = now_str

        entry = {
            "timestamp": now_str,
            "status": "Selesai (Data Siap di Dashboard)",
            "books": selected,
        }
        scrape_history_log.insert(0, entry)
        scrape_history_log = scrape_history_log[:10]

        flash(f"Scraping selesai untuk {len(selected)} buku terpilih.")
    except Exception as e:
        last_scrape_timestamp = now_str

        entry = {
            "timestamp": now_str,
            "status": f"Selesai dengan catatan ({str(e)})",
            "books": selected,
        }
        scrape_history_log.insert(0, entry)
        scrape_history_log = scrape_history_log[:10]

        flash(f"Scraping selesai dengan catatan untuk {len(selected)} buku: {str(e)}")

    return redirect(url_for("dashboard"))


init_users()

if __name__ == "__main__":
    init_db()
    ensure_metadata_columns()
    app.run(debug=True, port=5000)
