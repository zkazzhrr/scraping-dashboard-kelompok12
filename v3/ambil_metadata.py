import json
import random
import re
import sqlite3
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = str(BASE_DIR / "data.db")
PROFILE_DIR = str(BASE_DIR / "browser_profile")


def init_columns(conn: sqlite3.Connection) -> None:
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


def clean_text(val: str | None) -> str:
    if not val:
        return ""
    return re.sub(r"\s+", " ", val).strip()


def clean_url(val: str | None) -> str:
    if not val:
        return ""
    u = clean_text(val)
    if u.startswith("http://") or u.startswith("https://"):
        return u
    return ""


def parse_int_metric(raw_str: str | None) -> int | None:
    if not raw_str:
        return None
    s = clean_text(raw_str).lower()
    m_suffix = re.search(r"(\d+(?:[.,]\d+)?)\s*([km])\b", s)
    if m_suffix:
        num = float(m_suffix.group(1).replace(",", "."))
        mult = 1000 if m_suffix.group(2) == "k" else 1_000_000
        return int(round(num * mult))

    digits_only = re.sub(r"[^\d]", "", s)
    if not digits_only:
        return None
    try:
        return int(digits_only)
    except ValueError:
        return None


def parse_rating_float(raw_str: str | None) -> float | None:
    if not raw_str:
        return None
    m = re.search(r"\b([0-5](?:[.,]\d{1,2})?)\b", clean_text(raw_str))
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", "."))
        if 0.0 <= val <= 5.0:
            return round(val, 2)
    except ValueError:
        pass
    return None


def close_popups(page) -> None:
    selectors = [
        'button[aria-label="Close"]',
        ".gr-iconButton--close",
        'button:has-text("Close")',
    ]
    for sel in selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=500):
                btn.click(timeout=1000)
                page.wait_for_timeout(300)
        except Exception:
            pass


def extract_from_json_ld(
    page,
) -> tuple[str, str, float | None, int | None, int | None, str]:
    author = ""
    year = ""
    avg_rating: float | None = None
    ratings_count: int | None = None
    reviews_count: int | None = None
    cover_url = ""

    try:
        scripts = page.locator('script[type="application/ld+json"]').all_text_contents()
        for raw in scripts:
            raw_clean = raw.strip()
            if not raw_clean:
                continue
            data = json.loads(raw_clean)
            items = data if isinstance(data, list) else [data]
            for obj in items:
                if not isinstance(obj, dict):
                    continue
                if not author and "author" in obj:
                    auth_obj = obj["author"]
                    if isinstance(auth_obj, list) and auth_obj:
                        auth_obj = auth_obj[0]
                    if isinstance(auth_obj, dict) and auth_obj.get("name"):
                        author = clean_text(str(auth_obj["name"]))
                    elif isinstance(auth_obj, str):
                        author = clean_text(auth_obj)
                if not year:
                    for key in ("datePublished", "copyrightYear"):
                        val = obj.get(key)
                        if val:
                            m = re.search(r"\b(18\d\d|19\d\d|20\d\d)\b", str(val))
                            if m:
                                year = m.group(1)
                                break

                if not cover_url and obj.get("image"):
                    img_val = obj["image"]
                    if isinstance(img_val, list) and img_val:
                        img_val = img_val[0]
                    if isinstance(img_val, dict):
                        img_val = img_val.get("url") or img_val.get("contentUrl") or ""
                    cover_url = clean_url(str(img_val))

                agg = obj.get("aggregateRating")
                if isinstance(agg, dict):
                    if avg_rating is None and agg.get("ratingValue") is not None:
                        avg_rating = parse_rating_float(str(agg.get("ratingValue")))
                    if ratings_count is None and agg.get("ratingCount") is not None:
                        ratings_count = parse_int_metric(str(agg.get("ratingCount")))
                    if reviews_count is None and agg.get("reviewCount") is not None:
                        reviews_count = parse_int_metric(str(agg.get("reviewCount")))
    except Exception:
        pass

    return author, year, avg_rating, ratings_count, reviews_count, cover_url


def extract_author(page) -> str:
    selectors = [
        '[data-testid="name"]',
        ".ContributorLink__name",
        ".BookPageMetadataSection__contributor .ContributorLink__name",
        "a.authorName span",
        "a.authorName",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            txt = clean_text(loc.inner_text(timeout=1500))
            if txt:
                return txt
        except Exception:
            continue
    return ""


def extract_publish_info(page) -> tuple[str, str]:
    first_published = ""
    pub_year = ""
    chunks: list[str] = []

    selectors = [
        '[data-testid="publicationInfo"]',
        ".FeaturedDetails p",
        "#details .uitext",
    ]
    for sel in selectors:
        try:
            items = page.locator(sel).all_inner_texts()
            for item in items:
                cleaned = clean_text(item)
                if cleaned:
                    chunks.append(cleaned)
        except Exception:
            continue

    combined = " | ".join(chunks)

    m_fp = re.search(
        r"First published\s+([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{4})",
        combined,
        re.I,
    )
    if m_fp:
        first_published = clean_text(m_fp.group(1))
        m_yr = re.search(r"\b(18\d\d|19\d\d|20\d\d)\b", first_published)
        if m_yr:
            pub_year = m_yr.group(1)

    if not pub_year:
        m_yr_any = re.search(
            r"(?:First published|Published)\s+(?:.*?\b)?(18\d\d|19\d\d|20\d\d)\b",
            combined,
            re.I,
        )
        if m_yr_any:
            pub_year = m_yr_any.group(1)
        else:
            m_yr_fb = re.search(r"\b(18\d\d|19\d\d|20\d\d)\b", combined)
            if m_yr_fb:
                pub_year = m_yr_fb.group(1)

    return first_published, pub_year


def extract_rating_and_counts(page) -> tuple[float | None, int | None, int | None]:
    avg_rating: float | None = None
    ratings_count: int | None = None
    reviews_count: int | None = None

    for sel in [
        ".BookPageMetadataSection__ratingStats .RatingStatistics__rating",
        ".RatingStatistics__rating",
    ]:
        try:
            txt = clean_text(page.locator(sel).first.inner_text(timeout=1500))
            parsed = parse_rating_float(txt)
            if parsed is not None:
                avg_rating = parsed
                break
        except Exception:
            continue

    stat_chunks: list[str] = []
    for sel in [
        ".BookPageMetadataSection__ratingStats",
        ".RatingStatistics",
        "#bookMeta",
    ]:
        try:
            items = page.locator(sel).all_inner_texts()
            for item in items:
                cleaned = clean_text(item)
                if cleaned:
                    stat_chunks.append(cleaned)
        except Exception:
            continue

    stat_text = " | ".join(stat_chunks)
    if stat_text:
        if avg_rating is None:
            avg_rating = parse_rating_float(stat_text)

        m_ratings = re.search(r"([\d.,]+\s*[km]?)\s+ratings?\b", stat_text, re.I)
        if m_ratings:
            ratings_count = parse_int_metric(m_ratings.group(1))

        m_reviews = re.search(r"([\d.,]+\s*[km]?)\s+reviews?\b", stat_text, re.I)
        if m_reviews:
            reviews_count = parse_int_metric(m_reviews.group(1))

    if ratings_count is None:
        try:
            txt = clean_text(
                page.locator('[data-testid="ratingsCount"]').first.inner_text(timeout=1200)
            )
            ratings_count = parse_int_metric(txt)
        except Exception:
            pass

    if reviews_count is None:
        try:
            txt = clean_text(
                page.locator('[data-testid="reviewsCount"]').first.inner_text(timeout=1200)
            )
            reviews_count = parse_int_metric(txt)
        except Exception:
            pass

    return avg_rating, ratings_count, reviews_count


def extract_cover_url(page) -> str:
    selectors = [
        ".BookCover__image img",
        ".BookPageMetadataSection__cover img",
        '[data-testid="coverImage"] img',
        "img.ResponsiveImage",
        "#coverImage",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            for attr in ("src", "data-src"):
                raw_val = loc.get_attribute(attr, timeout=1200)
                cleaned = clean_url(raw_val)
                if cleaned and "nophoto" not in cleaned.lower():
                    return cleaned
        except Exception:
            continue
    return ""


def extract_genres(page) -> str:
    more_selectors = [
        '[data-testid="genresList"] button:has-text("more")',
        '.BookPageMetadataSection__genres button:has-text("more")',
        '.elementList a.actionLink:has-text("more")',
        'button:has-text("...more")',
    ]
    for sel in more_selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=500):
                btn.click(timeout=1200)
                page.wait_for_timeout(400)
                break
        except Exception:
            continue

    genre_selectors = [
        '[data-testid="genresList"] a[href*="/genres/"]',
        '.BookPageMetadataSection__genres a[href*="/genres/"]',
        '.elementList a.bookPageGenreLink[href*="/genres/"]',
        'a[href*="/genres/"]',
    ]

    seen: list[str] = []
    seen_set: set[str] = set()

    for sel in genre_selectors:
        try:
            texts = page.locator(sel).all_inner_texts()
            for t in texts:
                g = clean_text(t)
                if not g:
                    continue
                if g.lower() in {"...more", "more", "show more", "genres"}:
                    continue
                key = g.lower()
                if key not in seen_set:
                    seen_set.add(key)
                    seen.append(g)
            if seen:
                break
        except Exception:
            continue

    return " | ".join(seen)


def extract_metadata(
    page,
) -> tuple[str, str, str, str, float | None, int | None, int | None, str]:
    close_popups(page)
    author = extract_author(page)
    first_published, pub_year = extract_publish_info(page)
    genres_raw = extract_genres(page)
    avg_rating, ratings_count, reviews_count = extract_rating_and_counts(page)
    cover_url = extract_cover_url(page)

    if (
        not author
        or not pub_year
        or avg_rating is None
        or ratings_count is None
        or reviews_count is None
        or not cover_url
    ):
        (
            ld_author,
            ld_year,
            ld_rating,
            ld_ratings_cnt,
            ld_reviews_cnt,
            ld_cover,
        ) = extract_from_json_ld(page)
        if not author and ld_author:
            author = ld_author
        if not pub_year and ld_year:
            pub_year = ld_year
        if avg_rating is None and ld_rating is not None:
            avg_rating = ld_rating
        if ratings_count is None and ld_ratings_cnt is not None:
            ratings_count = ld_ratings_cnt
        if reviews_count is None and ld_reviews_cnt is not None:
            reviews_count = ld_reviews_cnt
        if not cover_url and ld_cover:
            cover_url = ld_cover

    return (
        author,
        first_published,
        pub_year,
        genres_raw,
        avg_rating,
        ratings_count,
        reviews_count,
        cover_url,
    )


def main() -> None:
    if not Path(DB_PATH).exists():
        print(f"[ERROR] {DB_PATH} tidak ditemukan.")
        return

    conn = sqlite3.connect(DB_PATH)
    init_columns(conn)

    urls = [
        row[0]
        for row in conn.execute(
            """
            SELECT DISTINCT book_url
            FROM scraped_items
            WHERE book_url IS NOT NULL
              AND TRIM(book_url) != ''
              AND (
                    author IS NULL OR TRIM(author) = ''
                    OR genres_raw IS NULL OR TRIM(genres_raw) = ''
                    OR avg_rating IS NULL
                    OR ratings_count IS NULL
                    OR reviews_count IS NULL
                    OR cover_url IS NULL OR TRIM(cover_url) = ''
                  )
            ORDER BY book_url
            """
        ).fetchall()
    ]

    if not urls:
        print("Semua buku sudah memiliki metadata lengkap.")
        conn.close()
        return

    print(f"Total buku yang akan dicek metadatanya: {len(urls)}")
    ok_count = 0
    fail_count = 0

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            headless=False,
            viewport={"width": 1280, "height": 800},
        )
        page = context.new_page()

        try:
            for idx, url in enumerate(urls, start=1):
                print(f"[{idx}/{len(urls)}] Memproses: {url}")
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1800)

                    (
                        author,
                        first_published,
                        pub_year,
                        genres_raw,
                        avg_rating,
                        ratings_count,
                        reviews_count,
                        cover_url,
                    ) = extract_metadata(page)

                    has_any = any(
                        x is not None and str(x).strip() != ""
                        for x in (
                            author,
                            first_published,
                            pub_year,
                            genres_raw,
                            avg_rating,
                            ratings_count,
                            reviews_count,
                            cover_url,
                        )
                    )

                    if has_any:
                        conn.execute(
                            """
                            UPDATE scraped_items
                            SET author = COALESCE(NULLIF(?, ''), author),
                                first_published = COALESCE(NULLIF(?, ''), first_published),
                                pub_year = COALESCE(NULLIF(?, ''), pub_year),
                                genres_raw = COALESCE(NULLIF(?, ''), genres_raw),
                                avg_rating = COALESCE(?, avg_rating),
                                ratings_count = COALESCE(?, ratings_count),
                                reviews_count = COALESCE(?, reviews_count),
                                cover_url = COALESCE(NULLIF(?, ''), cover_url)
                            WHERE book_url = ?
                            """,
                            (
                                author,
                                first_published,
                                pub_year,
                                genres_raw,
                                avg_rating,
                                ratings_count,
                                reviews_count,
                                cover_url,
                                url,
                            ),
                        )
                        conn.commit()
                        ok_count += 1
                        print(
                            f"   -> OK | rating={avg_rating} | ratings={ratings_count} "
                            f"| reviews={reviews_count} | cover={'ada' if cover_url else 'kosong'}"
                        )
                    else:
                        fail_count += 1
                        debug_file = f"debug_meta_{idx}.html"
                        Path(debug_file).write_text(page.content(), encoding="utf-8")
                        print(f"   -> Gagal ekstrak metadata. HTML disimpan ke {debug_file}")

                except PlaywrightTimeoutError:
                    fail_count += 1
                    print("   -> Timeout saat memuat halaman.")
                except Exception as exc:
                    fail_count += 1
                    print(f"   -> Error: {exc}")

                if idx < len(urls):
                    time.sleep(random.uniform(3.0, 6.5))
                    if idx % 8 == 0:
                        cool_down = random.uniform(12.0, 20.0)
                        print(f"   -> Istirahat sebentar {cool_down:.1f} detik biar aman...")
                        time.sleep(cool_down)
        finally:
            context.close()
            conn.close()

    print(f"Selesai. Berhasil: {ok_count} | Gagal: {fail_count}")


if __name__ == "__main__":
    main()