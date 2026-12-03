from datetime import datetime
from pathlib import Path
import csv
import random
import re
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ============================ KONFIGURASI ============================
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = str(BASE_DIR / "data.db")
CSV_PATH = str(BASE_DIR / "goodreads_reviews.csv")
PROFILE_DIR = str(BASE_DIR / "browser_profile")  # profil browser (login tersimpan di sini)

REVIEWS_PER_BOOK = 300
JUMLAH_BUKU = 30
_SCRAPE_LOCK = threading.Lock()

TARGET_BOOKS = [
    "https://www.goodreads.com/book/show/170448.Animal_Farm",
    "https://www.goodreads.com/book/show/157993.The_Little_Prince",
    "https://www.goodreads.com/book/show/13335037-divergent",
    "https://www.goodreads.com/book/show/2767052-the-hunger-games",
    "https://www.goodreads.com/book/show/42844155-harry-potter-and-the-philosopher-s-stone",
    "https://www.goodreads.com/book/show/5139.The_Devil_Wears_Prada",
    "https://www.goodreads.com/book/show/57390604-as-long-as-the-lemon-trees-grow",
    "https://www.goodreads.com/book/show/39939417-five-feet-apart",
    "https://www.goodreads.com/book/show/32307358-origin",
    "https://www.goodreads.com/book/show/18667307-tokyo-ghoul-tome-1",
    "https://www.goodreads.com/book/show/1381.The_Odyssey",
    "https://www.goodreads.com/book/show/5907.The_Hobbit_or_There_and_Back_Again",
    "https://www.goodreads.com/book/show/62627512-it-ends-with-us",
    "https://www.goodreads.com/book/show/60556912-the-housemaid",
    "https://www.goodreads.com/book/show/33.The_Lord_of_the_Rings",
    "https://www.goodreads.com/book/show/61439040-1984",
    "https://www.goodreads.com/book/show/18144590-the-alchemist",
    "https://www.goodreads.com/book/show/16299.And_Then_There_Were_None",
    "https://www.goodreads.com/book/show/19288043-gone-girl",
    "https://www.goodreads.com/book/show/2429135.The_Girl_With_the_Dragon_Tattoo",
    "https://www.goodreads.com/book/show/40121378-atomic-habits",
    "https://www.goodreads.com/book/show/69571.Rich_Dad_Poor_Dad",
    "https://www.goodreads.com/book/show/36809135-where-the-crawdads-sing",
    "https://www.goodreads.com/book/show/194020321-home-is-where-the-bodies-are",
    "https://www.goodreads.com/book/show/61431922-fourth-wing",
    "https://www.goodreads.com/book/show/31125554-the-fourth-monkey",
    "https://www.goodreads.com/book/show/21853621-the-nightingale",
    "https://www.goodreads.com/book/show/41865.Twilight",
    "https://www.goodreads.com/book/show/129915654-pride-and-prejudice",
    "https://www.goodreads.com/book/show/6867.Atonement",
]


# ============================== DATABASE ==============================
def init_db(db_path: str = DB_PATH) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scraped_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id TEXT UNIQUE,
            book_title TEXT,
            book_url TEXT,
            user_id TEXT,
            user_name TEXT,
            rating INTEGER,
            description TEXT,
            review_date TEXT,
            review_url TEXT,
            scraped_date TEXT,
            source TEXT
        )
    """)
    conn.commit()
    conn.close()


def count_for_book(book_url: str, db_path: str = DB_PATH) -> int:
    conn = sqlite3.connect(db_path)
    n = conn.execute(
        "SELECT COUNT(*) FROM scraped_items WHERE book_url = ?", (book_url,)
    ).fetchone()[0]
    conn.close()
    return int(n)


def save_records(records: list[dict[str, Any]], db_path: str = DB_PATH) -> int:
    conn = sqlite3.connect(db_path)
    inserted = 0
    for r in records:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO scraped_items
            (review_id, book_title, book_url, user_id, user_name, rating,
             description, review_date, review_url, scraped_date, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r["review_id"], r["book_title"], r["book_url"], r["user_id"],
                r["user_name"], r["rating"], r["description"], r["review_date"],
                r["review_url"], r["scraped_date"], r["source"],
            ),
        )
        inserted += cur.rowcount
    conn.commit()
    conn.close()
    return inserted


def export_csv(db_path: str = DB_PATH, csv_path: str = CSV_PATH) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.execute("SELECT * FROM scraped_items ORDER BY book_title, id")
    cols = [c[0] for c in cur.description]
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(cur.fetchall())
    conn.close()
    print(f"[Export] CSV tersimpan di {csv_path}")


# ============================== RESOLVE TARGETS ==============================
def _slug_from_url(url: str) -> str:
    m = re.search(r"/book/show/\d+[.-](.+)$", url.strip())
    if not m:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", m.group(1).lower()).strip()


def resolve_book_urls(selected_items: list[str] | None, db_path: str = DB_PATH) -> list[str]:
    """Mengubah input pilihan dari app.py (bisa berupa judul buku atau URL) menjadi list URL valid."""
    if not selected_items:
        return list(TARGET_BOOKS)

    title_to_url: dict[str, str] = {}
    if Path(db_path).exists():
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                """
                SELECT DISTINCT TRIM(book_title), TRIM(book_url)
                FROM scraped_items
                WHERE book_title IS NOT NULL AND TRIM(book_title) != ''
                  AND book_url IS NOT NULL AND TRIM(book_url) != ''
                """
            ).fetchall()
            for t, u in rows:
                title_to_url[t.lower()] = u
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    resolved: list[str] = []
    seen: set[str] = set()

    for raw in selected_items:
        item = (raw or "").strip()
        if not item:
            continue

        if item.startswith("http://") or item.startswith("https://"):
            if item not in seen:
                seen.add(item)
                resolved.append(item)
            continue

        key = item.lower()
        matched_url = title_to_url.get(key)

        if not matched_url:
            for t_lower, u in title_to_url.items():
                if key in t_lower or t_lower in key:
                    matched_url = u
                    break

        if not matched_url:
            norm_query = re.sub(r"[^a-z0-9]+", " ", key).strip()
            for u in TARGET_BOOKS:
                slug = _slug_from_url(u)
                if norm_query and (norm_query in slug or slug in norm_query):
                    matched_url = u
                    break

        if matched_url and matched_url not in seen:
            seen.add(matched_url)
            resolved.append(matched_url)
        else:
            print(f"[Warning] URL untuk '{item}' tidak ditemukan, dilewati.")

    return resolved


# ============================== PARSING ==============================
def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _parse_date(raw: str) -> str:
    raw = _clean_text(raw)
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return raw


def parse_reviews(
    html: str, book_url: str, limit: int, book_title: str | None = None
) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    scraped_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if not book_title:
        title_el = soup.select_one('h1[data-testid="bookTitle"], h1.Text__title1')
        book_title = _clean_text(title_el.get_text()) if title_el else "Goodreads Book"

    records: list[dict[str, Any]] = []
    seen: set[str] = set()

    for card in soup.select("article.ReviewCard"):
        if len(records) >= limit:
            break

        # --- user ---
        user_a = card.select_one(".ReviewerProfile__name a, [data-testid='name'] a")
        user_name = _clean_text(user_a.get_text()) if user_a else "Unknown"
        user_href = user_a.get("href", "") if user_a else ""
        m = re.search(r"/user/show/(\d+)", user_href)
        user_id = m.group(1) if m else user_name

        # --- tanggal + link ulasan ---
        date_a = card.select_one("a[href*='/review/show/']")
        review_href = urljoin(book_url, date_a.get("href")) if date_a else book_url
        m = re.search(r"/review/show/(\d+)", review_href)
        review_id = m.group(1) if m else f"{user_id}-{len(records)}"
        if review_id in seen:
            continue
        review_date = _parse_date(date_a.get_text()) if date_a else ""

        # --- rating ---
        rating = None
        star = card.select_one("span.RatingStars[aria-label]")
        if star:
            m = re.search(r"(\d)", star.get("aria-label", ""))
            rating = int(m.group(1)) if m else None

        # --- isi ulasan ---
        body = card.select_one(
            '[data-testid="contentContainer"], .ReviewText__content .Formatted, .ReviewText__content'
        )
        text = _clean_text(body.get_text(" ")) if body else ""
        text = re.sub(r"\s*(Show more|\.\.\.more)\s*$", "", text, flags=re.I).strip()
        if len(text) < 5:
            continue

        seen.add(review_id)
        records.append({
            "review_id": review_id,
            "book_title": book_title,
            "book_url": book_url,
            "user_id": user_id,
            "user_name": user_name,
            "rating": rating,
            "description": text,
            "review_date": review_date,
            "review_url": review_href,
            "scraped_date": scraped_at,
            "source": "Goodreads",
        })
    return records


# ============================== BROWSER ==============================
def close_popups(page) -> None:
    """Tutup modal login/popup kalau muncul."""
    try:
        page.keyboard.press("Escape")
        close_btn = page.locator("button[aria-label='Close']")
        if close_btn.count() > 0 and close_btn.first.is_visible():
            close_btn.first.click(timeout=2000)
    except Exception:
        pass


def expand_visible_reviews(page, max_clicks: int = 25) -> None:
    """Klik tombol 'Show more' pada ulasan panjang agar teks tidak terpotong."""
    try:
        buttons = page.locator("article.ReviewCard button").filter(
            has_text=re.compile(r"^\s*(show more|\.\.\.more)\s*$", re.I)
        )
        total = min(buttons.count(), max_clicks)
        for i in range(total):
            btn = buttons.nth(i)
            if btn.is_visible():
                try:
                    btn.click(timeout=1200)
                except Exception:
                    pass
        if total > 0:
            page.wait_for_timeout(400)
    except Exception:
        pass


def _first_review_href(page):
    return page.evaluate(
        """() => {
            const a = document.querySelector('article.ReviewCard a[href*="/review/show/"]');
            return a ? a.getAttribute('href') : null;
        }"""
    )


def open_reviews_page(page, book_url: str) -> str | None:
    """Buka halaman buku, ambil judul, lalu pastikan masuk ke halaman ulasan (30 per halaman)."""
    page.goto(book_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector("article.ReviewCard", timeout=30000)
    close_popups(page)

    title_loc = page.locator('h1[data-testid="bookTitle"]')
    title = _clean_text(title_loc.first.inner_text()) if title_loc.count() else None

    m = re.search(r"/book/show/(\d+)", book_url)
    book_id = m.group(1) if m else None

    page.mouse.wheel(0, 2500)
    page.wait_for_timeout(1500)

    link = page.locator("button, a").filter(
        has_text=re.compile(r"more reviews and ratings", re.I)
    )
    if link.count() > 0:
        try:
            link.first.scroll_into_view_if_needed()
            link.first.click(timeout=5000)
            page.wait_for_url(re.compile(r"/reviews"), timeout=15000)
        except Exception:
            pass

    if "/reviews" not in page.url:
        if not book_id:
            raise RuntimeError("Gagal masuk ke halaman ulasan")
        page.goto(
            f"https://www.goodreads.com/book/show/{book_id}/reviews",
            wait_until="domcontentloaded",
            timeout=60000,
        )

    page.wait_for_selector("article.ReviewCard", timeout=30000)
    try:
        page.wait_for_function(
            "document.querySelectorAll('article.ReviewCard').length >= 25", timeout=20000
        )
    except Exception:
        pass
    return title


def scrape_single_book(page, book_url: str, limit: int) -> list[dict[str, Any]]:
    title = open_reviews_page(page, book_url)
    collected: dict[str, dict[str, Any]] = {}
    page_no = 1

    while len(collected) < limit:
        try:
            page.wait_for_selector("article.ReviewCard", timeout=30000)
            close_popups(page)
            expand_visible_reviews(page)

            rows = parse_reviews(page.content(), book_url, 10**6, book_title=title)
            new = 0
            for r in rows:
                if r["review_id"] not in collected:
                    collected[r["review_id"]] = r
                    new += 1
            print(f"      halaman {page_no}: +{new} baru | total {len(collected)}/{limit}")

            if len(collected) >= limit:
                break

            page.mouse.wheel(0, 8000)
            page.wait_for_timeout(1200)
            btn = page.locator("button, a").filter(
                has_text=re.compile(r"^\s*show more reviews\s*$", re.I)
            )
            if btn.count() == 0:
                print("      tombol 'Show more reviews' habis, berhenti.")
                break

            before_href = _first_review_href(page)
            before_n = page.locator("article.ReviewCard").count()
            btn.last.scroll_into_view_if_needed()
            btn.last.click(timeout=5000)

            page.wait_for_function(
                """([prev, n]) => {
                    const cs = document.querySelectorAll('article.ReviewCard');
                    const a = cs[0] && cs[0].querySelector('a[href*="/review/show/"]');
                    return cs.length > n || (a && a.getAttribute('href') !== prev);
                }""",
                arg=[before_href, before_n],
                timeout=20000,
            )
            page_no += 1
            page.wait_for_timeout(random.randint(1500, 3000))
        except Exception as exc:
            print(f"      [berhenti] {str(exc)[:150]}")
            page.screenshot(path=str(BASE_DIR / "debug.png"))
            break

    return list(collected.values())[:limit]


# ================================ MAIN ================================
def run(book_urls: list[str] | None = None, per_book: int = REVIEWS_PER_BOOK) -> None:
    if not _SCRAPE_LOCK.acquire(blocking=False):
        print("[Info] Proses scraping sudah berjalan.")
        return

    try:
        init_db()
        urls = resolve_book_urls(book_urls)[:JUMLAH_BUKU]
        if not urls:
            print("[Info] Tidak ada buku valid untuk di-scrape.")
            return

        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                user_data_dir=PROFILE_DIR,
                headless=False,
                locale="en-US",
                viewport={"width": 1366, "height": 900},
            )
            page = context.pages[0] if context.pages else context.new_page()

            try:
                for idx, url in enumerate(urls, start=1):
                    have = count_for_book(url)
                    if have >= per_book:
                        print(f"[Buku {idx}/{len(urls)}] sudah {have}/{per_book}, dilewati.")
                        continue

                    print(f"[Buku {idx}/{len(urls)}] {url}")
                    try:
                        rows = scrape_single_book(page, url, limit=per_book)
                        saved = save_records(rows)
                        print(
                            f"   -> Tersimpan {saved} baru | total buku ini: {count_for_book(url)}/{per_book}"
                        )
                    except Exception as exc:
                        print(f"   -> GAGAL: {exc}")

                    if idx < len(urls):
                        delay = random.uniform(8, 15)
                        print(f"   -> Jeda {delay:.1f} detik...")
                        time.sleep(delay)
            finally:
                context.close()

        export_csv()
        print("\n[Selesai] Ringkasan per buku:")
        for u in urls:
            print(f"   {count_for_book(u):>3}/{per_book}  {u}")
    finally:
        _SCRAPE_LOCK.release()


if __name__ == "__main__":
    run()