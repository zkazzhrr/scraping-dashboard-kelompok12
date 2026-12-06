import os
import re
import sqlite3

from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import Flask, flash, redirect, render_template_string, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from scraper import DB_PATH, init_db, run as run_scraper

BASE_DIR = Path(__file__).resolve().parent
USERS_DB_PATH = str(BASE_DIR / "users.db")  # akun pengguna dipisah dari data.db
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")

TOP_GENRES_LIMIT = 15
NON_GENRE_LABELS = {
    "adult",
    "audiobook",
    "book club",
    "novels",
    "read for school",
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
        ]:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE scraped_items ADD COLUMN {col_name} {col_type}")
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

        key = title.lower()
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
.login-form { background: #293b65; padding: 55px 58px; display: flex; flex-direction: column; justify-content: center; color: white; }
.hello { color: #b8d9ff; font-size: 15px; font-weight: 600; }
.login-form h2 { font-size: 31px; margin: 10px 0; }
.subtitle { color: #c0cce3; line-height: 1.7; margin-bottom: 20px; font-size: 14px; }
label { display: block; color: #dce8ff; font-size: 14px; margin: 15px 0 8px; }
input { width: 100%; padding: 15px 19px; border: 1.5px solid #8297bc; border-radius: 30px; background: #1e2d50; color: white; outline: none; font-size: 14px; }
input::placeholder { color: #a6b5d0; }
input:focus { border-color: #b9a5ff; box-shadow: 0 0 0 3px rgba(185,165,255,.15); }
button { width: 100%; margin-top: 28px; padding: 15px; border: none; border-radius: 30px; background: #b8e7e6; color: #293b65; font-weight: bold; font-size: 16px; cursor: pointer; transition: .2s; }
button:hover { background: #d0f3ef; transform: translateY(-2px); }
.msg { font-size: 13px; margin-bottom: 10px; padding: 9px 14px; border-radius: 14px; }
.msg.error { color: #ffb9c5; background: rgba(255,185,197,.1); }
.msg.ok { color: #b8e7e6; background: rgba(184,231,230,.12); }
.alt { text-align: center; color: #c0cce3; font-size: 14px; margin: 22px 0 0; }
.alt a { color: #b8d9ff; font-weight: 600; text-decoration: none; }
.alt a:hover { text-decoration: underline; }
.footer { text-align: center; color: #aebdd8; font-size: 12px; margin-top: 22px; }
@media(max-width: 750px) { .login-container { grid-template-columns: 1fr; } .welcome { padding: 35px 25px; } .illustration { max-width: 260px; } .login-form { padding: 40px 28px; } }

/* PENYESUAIAN WARNA LOGIN AGAR SERAGAM DENGAN DASHBOARD */
.login-form {
    background: linear-gradient(180deg, #E9DDFF, #DCEBFF) !important;
    color: #493D70 !important;
}

.login-form .hello {
    color: #8060D8 !important;
}

.login-form h2 {
    color: #493D70 !important;
}

.login-form .subtitle {
    color: #8276A8 !important;
}

.login-form label {
    color: #62558C !important;
}

.login-form input {
    background: #FAF8FF !important;
    color: #493D70 !important;
    border: 1.5px solid #D8C8F5 !important;
}

.login-form input::placeholder {
    color: #9B91B5 !important;
}

.login-form button {
    background: #A98AFF !important;
    color: #FFFFFF !important;
}

.login-form button:hover {
    background: #9577EA !important;
}

.login-form .alt {
    color: #8276A8 !important;
}

.login-form .alt a {
    color: #8060D8 !important;
}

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
# TEMPLATE TOOLS SCRAPING (WEBTOON STYLE)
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
}

.logo {
    font-size: 26px;
    font-weight: 800;
    letter-spacing: 1px;
    color: #62558C;
    margin-bottom: 48px;
}

.menu-title {
    color: #8276A8;
    font-size: 12px;
    letter-spacing: 2.5px;
    margin-bottom: 14px;
}

.menu {
    display: block;
    padding: 14px 16px;
    margin-bottom: 10px;
    border-radius: 12px;
    color: #493D70;
    text-decoration: none;
}

.menu:hover, .menu.active {
    background: #D8C8F5;
    color: #493D70;
}

.account-title {
    color: #8276A8;
    font-size: 12px;
    letter-spacing: 2.5px;
    margin-top: 28px;
    margin-bottom: 12px;
}

.whoami {
    padding: 0 16px 12px;
    color: #62558C;
    font-size: 13px;
    line-height: 1.5;
}

.whoami b {
    color: #493D70;
    font-size: 15px;
}

.logout {
    color: #B85A78;
}

.sidebar-footer {
    margin-top: auto;
    padding-top: 20px;
    border-top: 1px solid #DED7F3;
    color: #8276A8;
}
.whoami b { color: #c5aaff; font-size: 15px; }
.logout { color: #ff9caa; }
.sidebar-footer { margin-top: auto; padding-top: 20px; border-top: 1px solid #293653; color: #91a9d1; font-size: 13px; line-height: 1.7; }

.main { margin-left: 260px; padding: 36px 40px; min-height: 100vh; }
.topbar { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 22px; }
.topbar h1 {
    margin: 0;
    font-size: 28px;
    font-weight: 800;
    color: #493D70;
}
.topbar p { margin: 6px 0 0; color: #91a1bf; font-size: 14px; }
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

.btn-ghost:hover {
    background: #E5D8FF;
    color: #493D70;
    border-color: #B99AFF;
}
.btn-danger { background: #a94461; color: #fff; }
.flash { padding: 13px 18px; margin-bottom: 18px; background: #202d49; border: 1px solid #39496b; color: #c9baff; border-radius: 10px; }

.category-bar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 18px; }
.pill {
    padding: 8px 16px;
    border-radius: 999px;
    border: 1px solid #D8C8F5;
    background: #E9DDFF;
    color: #493D70;
    font-weight: 600;
    cursor: pointer;
}

.pill:hover {
    background: #D8C8F5;
    color: #493D70;
}

.pill.active {
    background: #A98AFF;
    color: #FFFFFF;
    border-color: #A98AFF;
}

.toolbar {
    background: #FFFFFF;
    border: 1px solid #E3D7F5;
    border-radius: 14px;
    padding: 20px 24px;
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

.input-ctrl::placeholder {
    color: #9B91B5;
}
.input-ctrl { min-width: 220px; }
.input-ctrl:focus, .select-ctrl:focus { border-color: #a98aff; }
.selection-actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.selected-count { font-size: 13px; color: #c5aaff; font-weight: 600; }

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
}

.book-card:hover {
    transform: translateY(-3px);
    border-color: #B99AFF;
}

.book-card.selected {
    border-color: #A98AFF;
    box-shadow: 0 0 0 2px rgba(169, 138, 255, 0.28);
}

.cover-wrap {
    position: relative;
    aspect-ratio: 3 / 4;
    background: #F3EEFF;
    overflow: hidden;
}

.cover-wrap img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
}

.check-box {
    position: absolute;
    top: 10px;
    right: 10px;
    z-index: 2;
    width: 20px;
    height: 20px;
    accent-color: #A98AFF;
}

.rating-tag {
    position: absolute;
    left: 10px;
    bottom: 10px;
    background: #F0E8FF;
    color: #7655B5;
    font-weight: 700;
    padding: 6px 10px;
    border-radius: 8px;
}

.book-body {
    padding: 12px 13px 14px;
    display: flex;
    flex-direction: column;
    gap: 5px;
    flex: 1;
    background: #FFFFFF;
}

.book-title {
    font-size: 14px;
    font-weight: 700;
    color: #493D70;
    line-height: 1.35;
}

.book-author {
    font-size: 12px;
    color: #766B91;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.book-meta {
    font-size: 11px;
    color: #8276A8;
}

.book-genre {
    margin-top: auto;
    padding-top: 4px;
    font-size: 11px;
    color: #8B68D1;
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
  <a href="{{ url_for('dashboard') }}" class="menu">▦ &nbsp; Dashboard</a>
  <a href="{{ url_for('statistik_page') }}" class="menu">▤ &nbsp; Statistik Data</a>
  <a href="{{ url_for('katalog_page') }}" class="menu">▤ &nbsp; Katalog &amp; Log</a>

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
      <p>Pilih kategori, saring katalog buku, lalu centang buku yang ingin ditampilkan hasil ulasannya.</p>
    </div>
    <a href="{{ url_for('logout') }}" class="btn btn-danger">Logout</a>
  </div>

  {% with messages = get_flashed_messages() %}
    {% if messages %}
      <div class="flash">{{ messages[0] }}</div>
    {% endif %}
  {% endwith %}

  <div class="category-bar" id="categoryBar">
    <button type="button" class="pill active" data-category="all" onclick="selectCategory(this)">All</button>
    {% for g in categories %}
    <button type="button" class="pill" data-category="{{ g|lower }}" onclick="selectCategory(this)">{{ g }}</button>
    {% endfor %}
    {% if has_others %}
    <button type="button" class="pill" data-category="__others__" onclick="selectCategory(this)">Others</button>
    {% endif %}
  </div>

  <form method="post" action="{{ url_for('trigger_scrape') }}" id="scrapeForm">
    <div class="toolbar">
      <div class="filters">
        <input type="text" id="bookSearch" class="input-ctrl" placeholder="Cari judul atau author..." oninput="filterBooks()">
        <select id="periodFilter" class="select-ctrl" onchange="filterBooks()">
          <option value="">Semua Periode (5 Thn)</option>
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
  </form>
</main>

<script>
let activeCategory = "all";

function selectCategory(btn) {
  document.querySelectorAll("#categoryBar .pill").forEach(p => p.classList.remove("active"));
  btn.classList.add("active");
  activeCategory = btn.getAttribute("data-category");
  filterBooks();
}

function filterBooks() {
  const q = document.getElementById("bookSearch").value.toLowerCase().trim();
  const period = document.getElementById("periodFilter").value;
  const minRating = parseFloat(document.getElementById("ratingFilter").value || "0");

  document.querySelectorAll("#bookGrid .book-card").forEach(card => {
    const title = card.getAttribute("data-title") || "";
    const author = card.getAttribute("data-author") || "";
    const genres = card.getAttribute("data-genres") || "";
    const isOthers = card.getAttribute("data-others") === "1";
    const cardPeriod = card.getAttribute("data-period") || "";
    const rating = parseFloat(card.getAttribute("data-rating") || "0");

    let matchCat = true;
    if (activeCategory === "__others__") {
      matchCat = isOthers;
    } else if (activeCategory !== "all") {
      matchCat = genres.includes(activeCategory);
    }

    const matchText = !q || title.includes(q) || author.includes(q) || genres.includes(q);
    const matchPeriod = !period || cardPeriod === period;
    const matchRating = rating >= minRating;

    card.style.display = (matchCat && matchText && matchPeriod && matchRating) ? "" : "none";
  });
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
    background: linear-gradient(180deg, #E9DDFF 0%, #DCEBFF 100%);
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
}
.logo { font-size: 26px; font-weight: 800; letter-spacing: 1px; color: #62558C; margin-bottom: 48px; }
.menu-title { color: #8276A8; font-size: 12px; letter-spacing: 2.5px; margin-bottom: 14px; }
.menu { display: block; padding: 14px 16px; margin-bottom: 10px; border-radius: 12px; color: #514875; text-decoration: none; font-size: 15px; transition: .2s; }
.menu:hover, .menu.active {
    background: #D8C8F5;
    color: #493D70;
}

.account-title {
    color: #8276A8;
    font-size: 12px;
    letter-spacing: 2.5px;
    margin-top: 28px;
}

.whoami {
    padding: 0 16px 12px;
    color: #62558C;
    font-size: 13px;
    line-height: 1.5;
}

.whoami b {
    color: #493D70;
    font-size: 15px;
}

.logout {
    color: #B56B91;
}

.sidebar-footer {
    margin-top: auto;
    padding-top: 20px;
    border-top: 1px solid #D8CDEB;
    color: #8276A8;
}

.main { margin-left: 260px; padding: 36px 40px; min-height: 100vh; }
.topbar { display: flex; justify-content: space-between; align-items: center; gap: 20px; margin-bottom: 30px; flex-wrap: wrap; }

.heading h1 {
    font-size: 28px;
    margin: 0;
    color: #493D70;
}

.heading p {
    color: #8276A8;
    margin: 8px 0 0;
    font-size: 14px;
}

.actions { display: flex; gap: 12px; align-items: center; }
.btn { padding: 11px 18px; border: none; border-radius: 9px; text-decoration: none; font-size: 13px; font-weight: 600; cursor: pointer; display: inline-block; }
.btn-primary { background: #8060d8; color: white; }
.btn-primary:hover { background: #9678ec; }
.btn-ghost { background: #19233a; color: #c4d3ed; border: 1px solid #2d3a57; }
.btn-ghost:hover { border-color: #a98aff; color: #fff; }
.btn-danger { background: #a94461; color: white; }
.flash { padding: 14px 18px; margin-bottom: 20px; background: #202d49; border: 1px solid #39496b; color: #c9baff; border-radius: 10px; }
.stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-bottom: 28px; }
.stat-card {
    padding: 24px;
    background: linear-gradient(135deg, #F0E9FF, #FFFFFF);
    border: 1px solid #DED2F5;
    border-radius: 22px;
    box-shadow: 0 5px 15px rgba(120, 95, 160, 0.08);
}

.stat-card .number {
    font-size: 32px;
    font-weight: 750;
    color: #62558C;
    margin-bottom: 6px;
}

.stat-card .label {
    color: #8276A8;
    font-size: 14px;
}
.data-card {
    background: #FFFFFF;
    border: 1px solid #DED2F5;
    border-radius: 16px;
    overflow: hidden;
    box-shadow: 0 5px 15px rgba(120, 95, 160, 0.08);
}
.data-header { padding: 22px 26px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px; border-bottom: 1px solid #2d3a57; }
.data-header h2 {
    font-size: 20px;
    margin: 0;
    color: #493D70;
}
.filter-controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.search, .filter-select {
    padding: 11px 14px;
    border-radius: 10px;
    border: 1px solid #DED2F5;
    background: #FAF8FF;
    color: #493D70;
}
.filter-select { min-width: 155px; }
.search:focus, .filter-select:focus { border-color: #a98aff; }
.meta-sub { font-size: 12px; color: #91a9d1; margin-top: 4px; }
.genre-badge {
    display: inline-block;
    margin-top: 5px;
    padding: 4px 9px;
    border-radius: 6px;
    background: #E9DDFF;
    color: #62558C;
    border: 1px solid #D8C8F5;
    font-size: 12px;
    font-weight: 600;
}
.table-wrapper { width: 100%; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 900px; table-layout: fixed; }
th {
    background: #E9DDFF;
    color: #493D70;
    font-size: 14px;
    font-weight: 650;
    text-align: left;
    padding: 16px;
}

td {
    padding: 16px;
    border-bottom: 1px solid #EDE6F7;
    color: #62558C;
    font-size: 14px;
    vertical-align: top;
}

tbody tr:hover {
    background: #F8F4FF;
}
th:nth-child(1) { width: 65px; }
th:nth-child(2) { width: 105px; }
th:nth-child(3) { width: 220px; }
th:nth-child(4) { width: auto; }
th:nth-child(5) { width: 135px; }
th:nth-child(6) { width: 70px; }

.description {
    color: #62558C;
    line-height: 1.7;
    overflow-wrap: anywhere;
}

.description details {
    margin-top: 8px;
}

.description summary {
    display: inline-block;
    cursor: pointer;
    color: #8060D8;
    font-size: 13px;
    font-weight: 600;
}

.description summary::-webkit-details-marker {
    display: none;
}

.description summary:hover {
    color: #62558C;
}

.description details[open] summary {
    margin-bottom: 8px;
}

.full-text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    color: #62558C;
}

.link {
    color: #8060D8;
    font-weight: 600;
    text-decoration: none;
}

.link:hover {
    color: #62558C;
    text-decoration: underline;
}

.empty { text-align: center; padding: 35px; color: #9baac5; }
@media (max-width: 900px) {
    .sidebar { position: relative; width: 100%; height: auto; }
    .main { margin-left: 0; padding: 24px 18px; }
    .stats { grid-template-columns: 1fr; }
    .data-header { align-items: flex-start; flex-direction: column; }
    .search, .filter-select { width: 100%; }
}
</style>
</head>
<body>

<aside class="sidebar">
    <div class="logo">DATAINSIGHT</div>
    <div class="menu-title">MENU UTAMA</div>
    <a href="{{ url_for('scraping_page') }}" class="menu">⚡ &nbsp; Scraping</a>
    <a href="{{ url_for('dashboard') }}" class="menu active">▦ &nbsp; Dashboard</a>
    <a href="{{ url_for('statistik_page') }}" class="menu">▤ &nbsp; Statistik Data</a>
    <a href="{{ url_for('katalog_page') }}" class="menu">▤ &nbsp; Katalog &amp; Log</a>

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
            <p>Jelajahi ulasan buku yang sudah berhasil di-scrape.</p>
        </div>
        <div class="actions">
            <a href="{{ url_for('scraping_page') }}" class="btn btn-primary">+ Pilih Buku Scrape</a>
            <a href="{{ url_for('logout') }}" class="btn btn-danger">Logout</a>
        </div>
    </div>

    {% with messages = get_flashed_messages() %}
        {% if messages %}
            <div class="flash">{{ messages[0] }}</div>
        {% endif %}
    {% endwith %}

    {% if focused_books %}
    <div class="flash" style="display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap;">
        <span>Menampilkan hasil scraping untuk buku terpilih: <b>{{ focused_books|join(', ') }}</b></span>
        <a href="{{ url_for('dashboard', all=1) }}" class="btn btn-ghost">Tampilkan Semua</a>
    </div>
    {% endif %}

    <section class="stats" id="statistik">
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

    <section class="data-card" id="ulasan">
        {% if focused_books %}
<div style="background:#eee8ff; border:1px solid #d8c9ff; color:#49357c; padding:14px 18px; border-radius:12px; margin-bottom:18px; display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap;">
    <div>
        <strong>Filter Buku Aktif</strong>
        <div style="font-size:13px; margin-top:5px;">
            Menampilkan hasil untuk {{ focused_books|length }} buku terpilih.
        </div>
    </div>
    <a href="{{ url_for('dashboard', all=1) }}"
       style="background:#805ad5; color:white; padding:9px 15px; border-radius:8px; text-decoration:none; font-weight:600;">
        Tampilkan Semua
    </a>
</div>
{% endif %}
        <div class="data-header">
            <h2>Data Hasil Scraping</h2>
            <a href="{{ url_for('export_csv_dashboard') }}"
   style="display:inline-block; padding:10px 18px; background:#8b6ce3; color:white; text-decoration:none; border-radius:10px; font-weight:600; margin:10px 0;">
    ↓ Export CSV
</a>
            <div class="filter-controls">
                <select class="filter-select" id="genreFilter" onchange="filterTable()">
                    <option value="">Semua Genre</option>
                    {% for g in genres %}
                    <option value="{{ g|lower }}">{{ g }}</option>
                    {% endfor %}
                    {% if has_others %}
                    <option value="__others__">Others</option>
                    {% endif %}
                </select>
                <select class="filter-select" id="yearFilter" onchange="filterTable()">
                    <option value="">Periode</option>
                    {% for yr in year_ranges %}
                    <option value="{{ yr }}">{{ yr }}</option>
                    {% endfor %}
                </select>
                <input type="text" class="search" id="searchInput" placeholder="Cari buku, author, genre, atau ulasan..." onkeyup="filterTable()">
            </div>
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
                    {% set year_bucket_val = r[14] if r[14] else '' %}
                    {% set has_other_genre = r[15] if r[15] else 0 %}
                    <tr data-genres="{{ genres_val|lower }}" data-year-range="{{ year_bucket_val }}" data-has-others="{{ has_other_genre }}">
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
                            {% if genres_val %}
                            <div class="genre-badge">{{ genres_val }}</div>
                            {% endif %}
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
                    <tr><td colspan="6" class="empty">Belum ada data ulasan untuk buku terpilih di database.</td></tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </section>
</main>

<script>
function filterTable() {
    const query = document.getElementById("searchInput").value.toLowerCase().trim();
    const selectedGenre = document.getElementById("genreFilter").value.toLowerCase();
    const selectedYearRange = document.getElementById("yearFilter").value;
    const rows = document.querySelectorAll("#dataTable tbody tr");

    rows.forEach((row) => {
        if (row.querySelector(".empty")) return;
        const rowText = row.innerText.toLowerCase();
        const rowGenres = (row.getAttribute("data-genres") || "").toLowerCase();
        const rowYearRange = row.getAttribute("data-year-range") || "";
        const hasOthers = row.getAttribute("data-has-others") === "1";

        const matchText = !query || rowText.includes(query);
        let matchGenre = true;
        if (selectedGenre === "__others__") {
            matchGenre = hasOthers;
        } else if (selectedGenre) {
            matchGenre = rowGenres.includes(selectedGenre);
        }
        const matchYearRange = !selectedYearRange || rowYearRange === selectedYearRange;

        row.style.display = (matchText && matchGenre && matchYearRange) ? "" : "none";
    });
}
</script>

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
    background: #F5F0FF;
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
    color: #493D70;
    border-right: 1px solid #DED7F3;
}

.logo {
    font-size: 26px;
    font-weight: 800;
    letter-spacing: 1px;
    color: #8060D8;
    margin-bottom: 48px;
}

.menu-title {
    color: #8276A8;
    font-size: 12px;
    letter-spacing: 2.5px;
    margin-bottom: 14px;
}

.menu {
    display: block;
    padding: 14px 16px;
    margin-bottom: 10px;
    border-radius: 12px;
    color: #493D70;
    text-decoration: none;
}

.menu:hover, .menu.active {
    background: #D8C8F5;
    color: #493D70;
}

.account-title {
    color: #8276A8;
    font-size: 12px;
    letter-spacing: 2.5px;
    margin-top: 28px;
    margin-bottom: 12px;
}

.whoami {
    padding: 0 16px 12px;
    color: #62558C;
    font-size: 13px;
    line-height: 1.5;
}

.whoami b {
    color: #493D70;
    font-size: 15px;
}

.logout {
    color: #B34A70;
}

.sidebar-footer {
    margin-top: auto;
    padding-top: 20px;
    border-top: 1px solid #D8C8F5;
    color: #756B9A;
    font-size: 13px;
}

.main {
    margin-left: 260px;
    padding: 36px 40px;
    min-height: 100vh;
}

.topbar h1 {
    margin: 0;
    font-size: 28px;
    color: #493D70;
}

.topbar p {
    margin: 8px 0 24px;
    color: #8276A8;
    font-size: 14px;
}

.card {
    background: #FFFFFF;
    border: 1px solid #DED7F3;
    border-radius: 16px;
    padding: 22px 24px;
    margin-bottom: 20px;
}

.card h2 {
    margin: 0 0 10px;
    font-size: 19px;
    color: #493D70;
}

.muted {
    color: #756B9A;
    font-size: 14px;
    line-height: 1.65;
}

table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 12px;
    background: #FFFFFF;
}

th, td {
    text-align: left;
    padding: 13px 12px;
    border-bottom: 1px solid #E7E0F5;
    font-size: 14px;
    color: #493D70;
}

th {
    color: #493D70;
    background: #E9DDFF;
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
  <a href="{{ url_for('scraping_page') }}" class="menu">⚡ &nbsp; Scraping</a>
  <a href="{{ url_for('dashboard') }}" class="menu">▦ &nbsp; Dashboard</a>
  <a href="{{ url_for('statistik_page') }}" class="menu">▤ &nbsp; Statistik Data</a>
  <a href="{{ url_for('katalog_page') }}" class="menu active">▤ &nbsp; Katalog &amp; Log</a>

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
    <h1>Katalog Buku &amp; Status Proses</h1>
    <p>Ringkasan buku terdaftar dan status pemilihan scraping terakhir.</p>
  </div>

  <div class="card">
    <h2>Status Proses Scraping</h2>
    <div class="muted">
      Status saat ini: <b>{{ 'Selesai (Data Siap di Dashboard)' if last_selected_books else 'Idle' }}</b><br>
      Buku terakhir dipilih: <b>{{ last_selected_books|join(', ') if last_selected_books else '-' }}</b>
    </div>
  </div>

  <div class="card">
    <h2>Daftar Buku di Katalog ({{ books|length }})</h2>
    <table>
      <thead>
        <tr>
          <th>Judul Buku</th>
          <th>Author</th>
          <th>Rating</th>
          <th>Periode (5 Thn)</th>
          <th>Genre</th>
          <th>Jumlah Ulasan</th>
        </tr>
      </thead>
      <tbody>
        {% for b in books %}
        <tr>
          <td><b>{{ b.title }}</b></td>
          <td>{{ b.author }}</td>
          <td>★ {{ b.avg_rating }}</td>
          <td>{{ b.year_bucket or '-' }}</td>
          <td>{{ b.genres_raw or 'Others' }}</td>
          <td>{{ b.review_count }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>
</main>
</body>
</html>
"""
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

.logo {
    font-size: 26px;
    font-weight: 800;
    letter-spacing: 1px;
    color: #8060D8;
    margin-bottom: 48px;
}

.menu-title {
    color: #8276A8;
    font-size: 12px;
    letter-spacing: 2.5px;
    margin-bottom: 14px;
}

.menu {
    display: block;
    padding: 14px 16px;
    margin-bottom: 10px;
    border-radius: 12px;
    color: #493D70;
    text-decoration: none;
    font-size: 15px;
    transition: .2s;
}

.menu:hover, .menu.active {
    background: #D8C8F5;
    color: #493D70;
    font-weight: 600;
}

.account-title {
    color: #8276A8;
    font-size: 12px;
    letter-spacing: 2.5px;
    margin-top: 28px;
    margin-bottom: 12px;
}

.whoami {
    padding: 0 16px 12px;
    color: #62558C;
    font-size: 13px;
    line-height: 1.5;
}

.whoami b {
    color: #493D70;
    font-size: 15px;
}

.logout {
    color: #B34A70;
}

.sidebar-footer {
    margin-top: auto;
    padding-top: 20px;
    border-top: 1px solid #D8C8F5;
    color: #756B9A;
    font-size: 13px;
    line-height: 1.7;
}

.main {
    margin-left: 260px;
    padding: 36px 40px;
    min-height: 100vh;
}

.topbar h1 {
    margin: 0;
    font-size: 30px;
    font-weight: 800;
    color: #493D70;
}

.topbar p {
    margin: 8px 0 22px;
    color: #8276A8;
    font-size: 14px;
}

.scope-bar {
    margin-bottom: 24px;
}

.scope-select {
    padding: 11px 16px;
    border-radius: 10px;
    border: 1px solid #D8C8F5;
    background: #FFFFFF;
    color: #493D70;
    font-size: 14px;
    font-weight: 600;
    min-width: 220px;
    box-shadow: 0 4px 12px rgba(120, 95, 160, 0.06);
}

.kpi-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 22px;
    margin-bottom: 26px;
}

.kpi-card {
    background: #FFFFFF;
    border: 1px solid #E3D7F5;
    border-radius: 18px;
    padding: 24px 26px;
    box-shadow: 0 6px 18px rgba(120, 95, 160, 0.07);
}

.kpi-value {
    font-size: 34px;
    font-weight: 800;
    color: #8060D8;
    line-height: 1.2;
    margin-bottom: 8px;
}

.kpi-label {
    font-size: 14px;
    font-weight: 600;
    color: #5D5182;
}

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

.chart-card h2 {
    margin: 0 0 16px;
    font-size: 17px;
    font-weight: 700;
    color: #493D70;
    text-align: center;
}

.chart-canvas-wrap {
    position: relative;
    height: 290px;
}

@media (max-width: 960px) {
    .sidebar { position: relative; width: 100%; height: auto; }
    .main { margin-left: 0; padding: 24px 18px; }
    .kpi-grid, .charts-grid { grid-template-columns: 1fr; }
}
</style>
</head>
<body>

<aside class="sidebar">
  <div class="logo">DATAINSIGHT</div>
  <div class="menu-title">MENU UTAMA</div>
  <a href="{{ url_for('scraping_page') }}" class="menu">⚡ &nbsp; Scraping</a>
  <a href="{{ url_for('dashboard') }}" class="menu">▦ &nbsp; Dashboard</a>
  <a href="{{ url_for('statistik_page') }}" class="menu active">▤ &nbsp; Statistik Data</a>
  <a href="{{ url_for('katalog_page') }}" class="menu">▤ &nbsp; Katalog &amp; Log</a>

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
    <p>Ringkasan analitik dan visualisasi hasil scraping Goodreads.</p>
  </div>
  
  {% if focused_books %}
  <div style="background:#eee8ff; border:1px solid #d8c9ff; color:#49357c; padding:12px 16px; border-radius:12px; margin-bottom:16px; display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; font-size:13px;">
    <div>Menampilkan statistik untuk buku hasil scrape: <b>{{ focused_books|join(', ') }}</b></div>
    <a href="{{ url_for('statistik_page', all=1) }}" style="background:#805ad5; color:white; padding:7px 13px; border-radius:8px; text-decoration:none; font-weight:600;">Tampilkan Semua</a>
  </div>
  {% endif %}

  <form method="get" class="scope-bar">
    <select name="scope" class="scope-select" onchange="this.form.submit()">
      <option value="all" {% if scope == 'all' %}selected{% endif %}>Seluruh Data</option>
      <option value="all" {% if scope == 'all' %}selected{% endif %}>Seluruh Data</option>
      <option value="__selected__" {% if scope == '__selected__' %}selected{% endif %}>Buku Terpilih</option>
      {% for title in book_options %}
      <option value="{{ title }}" {% if scope == title %}selected{% endif %}>{{ title }}</option>
      {% endfor %}
    </select>
  </form>

  <section class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-value">{{ avg_rating_stat }}</div>
      <div class="kpi-label">Rata-rata Rating Buku</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-value">{{ avg_review_words }}</div>
      <div class="kpi-label">Rata-rata Panjang Ulasan (Kata)</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-value">{{ dominant_genre }}</div>
      <div class="kpi-label">Genre Dominan ({{ dominant_genre_pct }}%)</div>
    </div>
  </section>

  <section class="charts-grid">
    <div class="chart-card">
      <h2>Jumlah Ulasan per Buku</h2>
      <div class="chart-canvas-wrap">
        <canvas id="reviewsPerBookChart"></canvas>
      </div>
    </div>

    <div class="chart-card">
      <h2>Distribusi Top Genre</h2>
      <div class="chart-canvas-wrap">
        <canvas id="topGenreChart"></canvas>
      </div>
    </div>

    <div class="chart-card">
      <h2>Periode Tahun Terbit (5 Tahun)</h2>
      <div class="chart-canvas-wrap">
        <canvas id="period5YrChart"></canvas>
      </div>
    </div>

    <div class="chart-card">
      <h2>Distribusi Panjang Ulasan</h2>
      <div class="chart-canvas-wrap">
        <canvas id="reviewLengthChart"></canvas>
      </div>
    </div>
  </section>
</main>

<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<script>
(function() {
    const bookLabels = {{ book_labels|tojson }};
    const bookValues = {{ book_values|tojson }};
    const genreLabels = {{ genre_labels|tojson }};
    const genreValues = {{ genre_values|tojson }};
    const periodLabels = {{ period_labels|tojson }};
    const periodValues = {{ period_values|tojson }};
    const lengthCounts = {{ length_counts|tojson }};

    const lilacBar = "#9E8CE8";
    const lilacBorder = "#8060D8";

    new Chart(document.getElementById("reviewsPerBookChart"), {
        type: "bar",
        data: {
            labels: bookLabels,
            datasets: [{
                label: "Jumlah Ulasan",
                data: bookValues,
                backgroundColor: lilacBar,
                borderColor: lilacBorder,
                borderRadius: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: "top", labels: { color: "#8E82B0", boxWidth: 18 } } },
            scales: {
                x: { ticks: { color: "#8E82B0", maxRotation: 25, minRotation: 0 }, grid: { display: false } },
                y: { beginAtZero: true, ticks: { precision: 0, color: "#8E82B0" }, grid: { color: "#EFEAF8" } }
            }
        }
    });

    new Chart(document.getElementById("topGenreChart"), {
        type: "bar",
        data: {
            labels: genreLabels,
            datasets: [{
                label: "Jumlah Genre",
                data: genreValues,
                backgroundColor: lilacBar,
                borderColor: lilacBorder,
                borderRadius: 6
            }]
        },
        options: {
            indexAxis: "y",
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: "top", labels: { color: "#8E82B0", boxWidth: 18 } } },
            scales: {
                x: { beginAtZero: true, ticks: { color: "#8E82B0" }, grid: { color: "#EFEAF8" } },
                y: { ticks: { color: "#8E82B0" }, grid: { display: false } }
            }
        }
    });

    new Chart(document.getElementById("period5YrChart"), {
        type: "bar",
        data: {
            labels: periodLabels,
            datasets: [{
                label: "Jumlah Buku",
                data: periodValues,
                backgroundColor: lilacBar,
                borderColor: lilacBorder,
                borderRadius: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: "top", labels: { color: "#8E82B0", boxWidth: 18 } } },
            scales: {
                x: { ticks: { color: "#8E82B0", maxRotation: 45, minRotation: 45 }, grid: { display: false } },
                y: { beginAtZero: true, ticks: { precision: 0, color: "#8E82B0" }, grid: { color: "#EFEAF8" } }
            }
        }
    });

    new Chart(document.getElementById("reviewLengthChart"), {
        type: "doughnut",
        data: {
            labels: ["Ulasan Singkat", "Ulasan Panjang"],
            datasets: [{
                data: lengthCounts,
                backgroundColor: ["#9E8CE8", "#6C8AE4"],
                borderWidth: 0,
                cutout: "58%"
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { position: "top", labels: { color: "#8E82B0", boxWidth: 18 } }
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
    session.clear()
    return redirect(url_for("login"))


def fetch_raw_scraped_rows() -> list[tuple]:
    init_db()
    ensure_metadata_columns()
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, user_id, book_title, description, review_date, review_url, "
            "author, first_published, pub_year, genres_raw, "
            "avg_rating, ratings_count, reviews_count, cover_url "
            "FROM scraped_items ORDER BY id DESC"
        )
        return cursor.fetchall()
    finally:
        conn.close()


# =========================
# HALAMAN TOOLS SCRAPING (UTAMA SETELAH LOGIN)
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
    )


# =========================
# DASHBOARD ULASAN
# =========================
@app.route("/dashboard")
@login_required

def dashboard():
    show_all = request.args.get("all") == "1"
    if show_all:
        session.pop("active_scrape_books", None)

    focused_books = [] if show_all else (session.get("active_scrape_books") or [])
    focused_lower = {b.lower() for b in focused_books}

    raw_rows = fetch_raw_scraped_rows()

    top_genres, top_genres_lower, parsed_genres_per_row = build_genre_ranking(raw_rows)
    year_range_set: set[str] = set()
    rows = []
    has_others = False

    for r, row_genres in zip(raw_rows, parsed_genres_per_row):
        book_title_val = (r[2] or "").strip()
        if focused_lower and book_title_val.lower() not in focused_lower:
            continue

        year_bucket = get_five_year_bucket(r[8] or r[7] or "")
        if year_bucket:
            year_range_set.add(year_bucket)

        has_other_genre = 1 if any(g.lower() not in top_genres_lower for g in row_genres) else 0
        if has_other_genre:
            has_others = True

        rows.append((*r, year_bucket, has_other_genre))

    # Statistik berdasarkan data yang sedang ditampilkan
    total = len(rows)
    unique_books = len({r[2] for r in rows if r[2]})
    unique_users = len({r[1] for r in rows if r[1]})

    year_ranges = sorted(
        year_range_set,
        key=lambda b: int(b.split("-")[0]),
        reverse=True,
    )

    # KPI Statistik
    ratings = [
        float(r[10])
        for r in rows
        if r[10] is not None and str(r[10]).strip() != ""
    ]

    avg_rating = round(sum(ratings) / len(ratings), 2) if ratings else 0

    review_lengths = [
        len(str(r[3] or "").split())
        for r in rows
    ]

    avg_review_length = (
        round(sum(review_lengths) / len(review_lengths), 1)
        if review_lengths else 0
    )

    return render_template_string(
        DASHBOARD_HTML,
        rows=rows,
        total=total,
        unique_books=unique_books,
        unique_users=unique_users,
        avg_rating=avg_rating,
        avg_review_length=avg_review_length,
        genres=top_genres,
        has_others=has_others,
        year_ranges=year_ranges,
        focused_books=focused_books,
    )



@app.route("/export-csv")
@login_required
def export_csv_dashboard():
    import csv
    import io
    from flask import make_response

    rows = fetch_raw_scraped_rows()
    selected_books = session.get("active_scrape_books") or []
    selected_lower = {b.lower() for b in selected_books}

    if selected_lower:
        rows = [
            r for r in rows
            if (r[2] or "").strip().lower() in selected_lower
        ]

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "ID", "User ID", "Judul Buku",
        "Deskripsi", "Tanggal Ulasan", "Link Goodreads"
    ])

    for r in rows:
        writer.writerow([
            r[0], r[1], r[2], r[3], r[7], r[9]
        ])

    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Disposition"] = "attachment; filename=datainsight_ulasan.csv"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"

    return response

# =========================
# KATALOG & LOG
# =========================
@app.route("/katalog")
@login_required
def katalog_page():
    raw_rows = fetch_raw_scraped_rows()
    _, top_genres_lower, _ = build_genre_ranking(raw_rows)
    books = build_catalog_from_db(raw_rows, top_genres_lower)
    return render_template_string(
        KATALOG_HTML,
        books=books,
        last_selected_books=last_selected_books,
    )

@app.route("/statistik")
@login_required
def statistik_page():
    raw_rows = fetch_raw_scraped_rows()
    _, _, parsed_genres_per_row = build_genre_ranking(raw_rows)

    book_options = sorted(
        {(r[2] or "").strip() for r in raw_rows if (r[2] or "").strip()},
        key=str.lower,
    )
    show_all = request.args.get("all") == "1"
    if show_all:
        session.pop("active_scrape_books", None)

    focused_books = [] if show_all else [
    b.strip()
    for b in (session.get("active_scrape_books") or last_selected_books or [])
    if b.strip()
    ]
    focused_lower = {b.lower() for b in focused_books}

    picked_books = [b.strip() for b in request.args.getlist("books") if b.strip()]
    picked_lower = {b.lower() for b in picked_books}

    raw_scope = request.args.get("scope")
    if raw_scope:
        selected_scope = raw_scope.strip()
    elif picked_lower:
        selected_scope = "__custom__"
    elif focused_lower:
        selected_scope = "__selected__"
    else:
        selected_scope = "all"

    if selected_scope == "__selected__" and focused_lower:
        filtered_pairs = [
            (r, g)
            for r, g in zip(raw_rows, parsed_genres_per_row)
            if (r[2] or "").strip().lower() in focused_lower
        ]
    elif selected_scope == "__custom__" and picked_lower:
        filtered_pairs = [
            (r, g)
            for r, g in zip(raw_rows, parsed_genres_per_row)
            if (r[2] or "").strip().lower() in picked_lower
        ]
    elif selected_scope == "all":
        filtered_pairs = list(zip(raw_rows, parsed_genres_per_row))
    else:
        scope_lower = selected_scope.lower()
        filtered_pairs = [
            (r, g)
            for r, g in zip(raw_rows, parsed_genres_per_row)
            if (r[2] or "").strip().lower() == scope_lower
        ]

    book_ratings_map: dict[str, float] = {}
    row_ratings: list[float] = []
    for r, _ in filtered_pairs:
        if r[10] is not None and str(r[10]).strip() != "":
            try:
                val = float(r[10])
                row_ratings.append(val)
                b_key = (r[2] or "").strip().lower()
                if b_key and b_key not in book_ratings_map:
                    book_ratings_map[b_key] = val
            except (TypeError, ValueError):
                pass

    if book_ratings_map:
        avg_rating_stat = round(sum(book_ratings_map.values()) / len(book_ratings_map), 2)
    elif row_ratings:
        avg_rating_stat = round(sum(row_ratings) / len(row_ratings), 2)
    else:
        avg_rating_stat = 0.0

    word_counts: list[int] = []
    short_reviews = 0
    long_reviews = 0
    for r, _ in filtered_pairs:
        desc_text = str(r[3] or "").strip()
        wc = len(desc_text.split()) if desc_text else 0
        word_counts.append(wc)
        if wc < 50:
            short_reviews += 1
        else:
            long_reviews += 1

    avg_review_words = round(sum(word_counts) / len(word_counts), 2) if word_counts else 0.0

    genre_counts: dict[str, int] = {}
    for _, row_genres in filtered_pairs:
        for g in row_genres:
            if g.lower() not in NON_GENRE_LABELS:
                genre_counts[g] = genre_counts.get(g, 0) + 1

    total_genre_mentions = sum(genre_counts.values())
    sorted_genre_items = sorted(genre_counts.items(), key=lambda item: (-item[1], item[0].lower()))

    if sorted_genre_items and total_genre_mentions > 0:
        dominant_genre = sorted_genre_items[0][0]
        dominant_genre_pct = round((sorted_genre_items[0][1] / total_genre_mentions) * 100, 2)
    else:
        dominant_genre = "-"
        dominant_genre_pct = 0.0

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

    seen_books_period: set[str] = set()
    period_counts: dict[str, int] = {}
    for r, _ in filtered_pairs:
        title_key = (r[2] or "").strip().lower()
        bucket = get_five_year_bucket(r[8] or r[7] or "")
        if bucket and title_key and title_key not in seen_books_period:
            seen_books_period.add(title_key)
            period_counts[bucket] = period_counts.get(bucket, 0) + 1

    sorted_periods = sorted(period_counts.items(), key=lambda item: int(item[0].split("-")[0]))
    period_labels = [item[0] for item in sorted_periods]
    period_values = [item[1] for item in sorted_periods]

    return render_template_string(
        STATISTIK_HTML,
        scope=selected_scope,
        focused_books=focused_books,
        picked_books=picked_books,
        book_options=book_options,
        avg_rating_stat=avg_rating_stat,
        avg_review_words=avg_review_words,
        dominant_genre=dominant_genre,
        dominant_genre_pct=dominant_genre_pct,
        book_labels=book_labels,
        book_values=book_values,
        genre_labels=genre_labels,
        genre_values=genre_values,
        period_labels=period_labels,
        period_values=period_values,
        length_counts=[short_reviews, long_reviews],
    )

# =========================
# MENJALANKAN SCRAPING (ALUR KE DASHBOARD)
# =========================
last_selected_books: list[str] = []



@app.route("/scrape", methods=["POST"])
@login_required
def trigger_scrape():
    global last_selected_books

    selected = [
        s.strip()
        for s in request.form.getlist("selected_books")
        if s.strip()
    ]

    if not selected:
        session.pop("active_scrape_books", None)
        flash("Pilih minimal satu buku terlebih dahulu.")
        return redirect(url_for("scraping_page"))

    last_selected_books = selected
    session["active_scrape_books"] = selected

    try:
        run_scraper(selected)
        flash(f"Scraping selesai untuk {len(selected)} buku terpilih.")
    except Exception as e:
        flash(f"Scraping selesai dengan catatan untuk {len(selected)} buku: {str(e)}")

    return redirect(url_for("dashboard"))


init_users()

if __name__ == "__main__":
    init_db()
    ensure_metadata_columns()
    app.run(debug=True, port=5000)