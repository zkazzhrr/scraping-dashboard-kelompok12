# DataInsight — Book Review Scraping & Dashboard

Aplikasi web berbasis **Flask** untuk menyaring katalog buku, menjalankan proses scraping ulasan, memantau status serta riwayat sesi scraping, dan mengeksplorasi data ulasan melalui dashboard interaktif.

## Fitur Utama & Alur Halaman
1. **Autentikasi (`/login`, `/register`, `/logout`)**: Registrasi akun baru dan login pengguna menggunakan penyimpanan terpisah (`users.db`) serta *password hashing*.
2. **Tools Scraping (`/`)**: Filter buku berdasarkan kategori/genre, periode 5 tahunan, rating minimum, dan kata kunci pencarian, lalu pilih buku yang ingin di-scrape.
3. **Dashboard Ulasan (`/dashboard`)**: Menampilkan ringkasan metrik, filter data ulasan, fitur tampilkan semua/fokus buku terpilih, serta ekspor data ke format CSV (`/export-csv`).
4. **Katalog & Log (`/katalog`)**: Menampilkan status proses scraping, buku terakhir dipilih, timestamp dan riwayat sesi pemilihan, serta tabel inventaris buku dari database dengan penanda buku yang baru di-scrape.

## Struktur Proyek
* `app.py` — Aplikasi utama Flask, rute halaman, logika filter, ekspor CSV, dan manajemen sesi.
* `scraper.py` — Modul scraping dan inisialisasi database (`data.db`).
* `data.db` — Database SQLite untuk data ulasan dan metadata buku.
* `users.db` — Database SQLite terpisah untuk data akun pengguna.
* `requirements.txt` — Daftar dependensi Python yang dibutuhkan.

## Cara Menjalankan
1. Masuk ke folder proyek: `cd scraping-dashboard-kelompok12`
2. Install dependensi: `pip install -r requirements.txt`
3. Jalankan aplikasi Flask: `python app.py`
4. Buka browser dan akses `http://127.0.0.1:5000`

## Anggota Kelompok 12
* Zakia Fitriana Azzahra — 2404010032
* Refa Julia Pangestika — 2504010023 
* Suci Nurul Hidayah — 2504010007 
* Widya Kezia Syafitri Pardosi — 2504010008 

Note:
Good ;)
