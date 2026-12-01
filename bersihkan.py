"""Hapus teks 'Show more' / '...more' di ujung deskripsi ulasan pada data.db.

Taruh file ini di folder yang SAMA dengan data.db, lalu jalankan (tombol Run).
Sebelum mengubah apa pun, data.db disalin dulu ke data_backup.db.
"""
from pathlib import Path
import re
import shutil
import sqlite3

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data.db"
BACKUP_PATH = BASE_DIR / "data_backup.db"

PATTERN = re.compile(r"\s*(Show more|\.\.\.more)\s*$", re.I)


def bersih(teks: str) -> str:
    # diulang supaya kombinasi seperti "...more Show more" ikut terhapus
    while True:
        baru = PATTERN.sub("", teks).strip()
        if baru == teks:
            return baru
        teks = baru


def main() -> None:
    if not DB_PATH.exists():
        raise SystemExit(f"data.db tidak ditemukan di {DB_PATH}")

    if not BACKUP_PATH.exists():
        shutil.copy2(DB_PATH, BACKUP_PATH)
        print(f"Cadangan dibuat: {BACKUP_PATH}")
    else:
        print(f"Cadangan sudah ada, tidak ditimpa: {BACKUP_PATH}")

    conn = sqlite3.connect(DB_PATH)
    diubah = 0
    for i, d in conn.execute("SELECT id, description FROM scraped_items").fetchall():
        d = d or ""
        baru = bersih(d)
        if baru != d:
            conn.execute("UPDATE scraped_items SET description=? WHERE id=?", (baru, i))
            diubah += 1
    conn.commit()
    conn.close()
    print(f"Selesai: {diubah} deskripsi dibersihkan.")


if __name__ == "__main__":
    main()
