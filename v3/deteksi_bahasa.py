"""Deteksi bahasa tiap ulasan di data.db dan simpan ke kolom 'language'.

Pasang sekali :  pip install langdetect
Jalankan      :  python deteksi_bahasa.py
Aman dijalankan berulang: hanya ulasan yang belum punya bahasa yang diproses.
Taruh di folder yang sama dengan data.db.
"""

from collections import Counter
from pathlib import Path
import sqlite3

from langdetect import DetectorFactory, detect
from langdetect.lang_detect_exception import LangDetectException

DetectorFactory.seed = 0  # hasil konsisten setiap dijalankan
DB_PATH = Path(__file__).resolve().parent / "data.db"
MIN_CHARS = 12  # teks lebih pendek dari ini dicatat "und" (tidak terdeteksi)


def detect_language(text: str) -> str:
    text = (text or "").strip()
    if len(text) < MIN_CHARS:
        return "und"
    try:
        return detect(text[:1500])
    except LangDetectException:
        return "und"


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(scraped_items)")]
    if "language" not in cols:
        conn.execute("ALTER TABLE scraped_items ADD COLUMN language TEXT")

    rows = conn.execute(
        "SELECT id, description FROM scraped_items WHERE language IS NULL"
    ).fetchall()
    print(f"[Bahasa] {len(rows)} ulasan akan diproses...")

    counts: Counter = Counter()
    for n, (row_id, text) in enumerate(rows, start=1):
        code = detect_language(text)
        counts[code] += 1
        conn.execute("UPDATE scraped_items SET language = ? WHERE id = ?", (code, row_id))
        if n % 1000 == 0:
            conn.commit()
            print(f"   ... {n}/{len(rows)}")

    conn.commit()
    conn.close()
    print("[Bahasa] Selesai. Terbanyak:", counts.most_common(6))


if __name__ == "__main__":
    main()