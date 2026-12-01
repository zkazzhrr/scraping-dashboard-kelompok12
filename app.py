import threading
from functools import wraps
import sqlite3
from flask import Flask, flash, redirect, render_template_string, request, session, url_for
from scraper import DB_PATH, init_db, run as run_scraper

app = Flask(__name__)
app.secret_key = "ganti-dengan-secret-key-kelompok"

VALID_USERNAME = "admin"
VALID_PASSWORD = "password123"

LOGIN_HTML = """
<!doctype html>
<html lang="id">
<head>
  <meta charset="utf-8">
  <title>Login - Scraping Dashboard</title>
  <style>
    body { font-family: Arial, sans-serif; background: #f4f6f9; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }
    .card { background: #fff; padding: 28px; border-radius: 10px; box-shadow: 0 4px 14px rgba(0,0,0,0.08); width: 340px; }
    h2 { margin-top: 0; font-size: 20px; }
    input { width: 100%; padding: 10px; margin: 8px 0 14px; border: 1px solid #ccc; border-radius: 6px; box-sizing: border-box; }
    button { width: 100%; padding: 10px; background: #1f6feb; color: #fff; border: none; border-radius: 6px; cursor: pointer; font-weight: bold; }
    .msg { color: #c92a2a; font-size: 13px; margin-bottom: 10px; }
  </style>
</head>
<body>
  <div class="card">
    <h2>Login Dashboard</h2>
    {% with messages = get_flashed_messages() %}
      {% if messages %}
        <div class="msg">{{ messages[0] }}</div>
      {% endif %}
    {% endwith %}
    <form method="post">
      <label>Username</label>
      <input type="text" name="username" required>
      <label>Password</label>
      <input type="password" name="password" required>
      <button type="submit">Masuk</button>
    </form>
  </div>
</body>
</html>
"""

DASHBOARD_HTML = """
<!doctype html>
<html lang="id">
<head>
  <meta charset="utf-8">
  <title>Dashboard Hasil Scraping</title>
  <style>
    body { font-family: Arial, sans-serif; background: #f4f6f9; margin: 0; padding: 24px; }
    .topbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
    .btn { padding: 8px 14px; border-radius: 6px; text-decoration: none; border: none; cursor: pointer; font-size: 14px; }
    .btn-primary { background: #1f6feb; color: #fff; }
    .btn-danger { background: #d9480f; color: #fff; }
    .summary { background: #fff; padding: 16px 20px; border-radius: 8px; margin-bottom: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.05); }
    table { width: 100%; table-layout: fixed; border-collapse: collapse; background: #fff; border-radius: 8px; overflow: hidden; box-shadow: 0 2px 8px rgba(0,0,0,0.05); }
    th, td { padding: 12px; border-bottom: 1px solid #eee; text-align: left; font-size: 13px; vertical-align: top; word-break: break-word; }
    th { background: #eef2f7; }
    th:nth-child(1) { width: 60px; }
    th:nth-child(2) { width: 110px; }
    th:nth-child(3) { width: 170px; }
    th:nth-child(5) { width: 105px; }
    th:nth-child(6) { width: 70px; }
    .flash { background: #e7f5ff; color: #1864ab; padding: 10px 14px; border-radius: 6px; margin-bottom: 14px; }
  </style>
</head>
<body>
  <div class="topbar">
    <h2>Dashboard Data Scraping</h2>
    <div>
      <form method="post" action="{{ url_for('trigger_scrape') }}" style="display:inline;">
        <button type="submit" class="btn btn-primary">Jalankan Scraping</button>
      </form>
      <a href="{{ url_for('logout') }}" class="btn btn-danger">Logout</a>
    </div>
  </div>

  {% with messages = get_flashed_messages() %}
    {% if messages %}
      <div class="flash">{{ messages[0] }}</div>
    {% endif %}
  {% endwith %}

  <div class="summary">
    <strong>Total Data Tersimpan:</strong> {{ rows|length }} baris
  </div>

  <table>
    <thead>
      <tr>
        <th>ID</th>
        <th>User ID</th>
        <th>Buku</th>
        <th>Deskripsi / Konten</th>
        <th>Tanggal</th>
        <th>Link</th>
      </tr>
    </thead>
    <tbody>
      {% for r in rows %}
      <tr>
        <td>{{ r[0] }}</td>
        <td>{{ r[1] }}</td>
        <td>{{ r[2] }}</td>
        <td>{{ r[3] }}</td>
        <td>{{ r[4] }}</td>
        <td><a href="{{ r[5] }}" target="_blank">Lihat</a></td>
      </tr>
      {% else %}
      <tr><td colspan="6">Belum ada data di database. Klik "Jalankan Scraping".</td></tr>
      {% endfor %}
    </tbody>
  </table>
</body>
</html>
"""


def login_required(func):
  @wraps(func)
  def wrapper(*args, **kwargs):
    if not session.get("logged_in"):
      return redirect(url_for("login"))
    return func(*args, **kwargs)

  return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
  if request.method == "POST":
    uname = request.form.get("username", "")
    pwd = request.form.get("password", "")
    if uname == VALID_USERNAME and pwd == VALID_PASSWORD:
      session["logged_in"] = True
      return redirect(url_for("dashboard"))
    flash("Username atau password salah.")
  return render_template_string(LOGIN_HTML)


@app.route("/logout")
def logout():
  session.clear()
  return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
  init_db()
  conn = sqlite3.connect(DB_PATH)
  cursor = conn.cursor()
  cursor.execute(
      "SELECT id, user_id, book_title, description, review_date, review_url"
      " FROM scraped_items ORDER BY id DESC"
  )
  rows = cursor.fetchall()
  conn.close()
  return render_template_string(DASHBOARD_HTML, rows=rows)


scrape_thread = None


@app.route("/scrape", methods=["POST"])
@login_required
def trigger_scrape():
  global scrape_thread
  if scrape_thread and scrape_thread.is_alive():
    flash("Scraping masih berjalan, tunggu sampai selesai.")
  else:
    scrape_thread = threading.Thread(target=run_scraper, daemon=True)
    scrape_thread.start()
    flash("Scraping dimulai di latar belakang (sekitar 20-30 menit). Refresh halaman ini nanti untuk melihat data terbaru.")
  return redirect(url_for("dashboard"))


if __name__ == "__main__":
  init_db()
  app.run(debug=True, port=5000)