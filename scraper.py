from datetime import datetime
import sqlite3
from typing import Any
import requests
from bs4 import BeautifulSoup

DB_PATH = "data.db"


def init_db(db_path: str = DB_PATH) -> None:
  conn = sqlite3.connect(db_path)
  cursor = conn.cursor()
  cursor.execute("""
        CREATE TABLE IF NOT EXISTS scraped_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            description TEXT,
            url TEXT,
            scraped_date TEXT,
            source TEXT
        )
    """)
  conn.commit()
  conn.close()


def get_sample_records(source_name: str = "Demo Dataset") -> list[dict[str, Any]]:
  now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
  return [
      {
          "user_id": "usr_101",
          "description": "Contoh data pertama hasil scraping.",
          "url": "https://example.com/post/101",
          "scraped_date": now_str,
          "source": source_name,
      },
      {
          "user_id": "usr_102",
          "description": "Contoh data kedua hasil scraping.",
          "url": "https://example.com/post/102",
          "scraped_date": now_str,
          "source": source_name,
      },
      {
          "user_id": "usr_103",
          "description": "Contoh data ketiga hasil scraping.",
          "url": "https://example.com/post/103",
          "scraped_date": now_str,
          "source": source_name,
      },
  ]


def save_records(
    records: list[dict[str, Any]], db_path: str = DB_PATH
) -> int:
  conn = sqlite3.connect(db_path)
  cursor = conn.cursor()
  for item in records:
    cursor.execute(
        """
            INSERT INTO scraped_items (user_id, description, url, scraped_date, source)
            VALUES (?, ?, ?, ?, ?)
            """,
        (
            item["user_id"],
            item["description"],
            item["url"],
            item["scraped_date"],
            item["source"],
        ),
    )
  conn.commit()
  conn.close()
  return len(records)


def run_scraper() -> None:
  init_db()
  data = get_sample_records()
  count = save_records(data)
  print(f"[Sukses] {count} data tersimpan ke {DB_PATH}.")


if __name__ == "__main__":
  run_scraper()