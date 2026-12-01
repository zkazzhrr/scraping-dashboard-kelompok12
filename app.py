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


import threading
import sqlite3
from functools import wraps
from flask import (
    Flask, flash, redirect, render_template_string,
    request, session, url_for
)
from scraper import DB_PATH, init_db, run as run_scraper

app = Flask(__name__)
app.secret_key = "ganti-dengan-secret-key-kelompok"

VALID_USERNAME = "admin"
VALID_PASSWORD = "password123"





LOGIN_HTML = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DataInsight | Welcome</title>

<style>
* { box-sizing: border-box; }

body {
    margin: 0;
    min-height: 100vh;
    display: flex;
    justify-content: center;
    align-items: center;
    padding: 25px;
    font-family: 'Segoe UI', sans-serif;
    background: #e9efff;
    color: #26365c;
}

.login-container {
    width: 100%;
    max-width: 1100px;
    min-height: 620px;
    display: grid;
    grid-template-columns: 1.05fr 0.95fr;
    background: white;
    border-radius: 30px;
    overflow: hidden;
    box-shadow: 0 20px 55px rgba(65, 78, 130, .16);
}

/* BAGIAN ILUSTRASI */
.welcome {
    position: relative;
    overflow: hidden;
    padding: 55px 45px;
    background: #f1f7ff;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    text-align: center;
}

.welcome::before {
    content: "";
    position: absolute;
    width: 390px;
    height: 390px;
    border-radius: 50%;
    background: #dceaff;
    top: 130px;
    left: -100px;
}

.welcome::after {
    content: "";
    position: absolute;
    width: 220px;
    height: 220px;
    border-radius: 50%;
    background: #e7ddff;
    right: -100px;
    bottom: -50px;
}

.welcome h1 {
    z-index: 1;
    letter-spacing: 9px;
    font-size: 31px;
    color: #355987;
    margin-bottom: 12px;
}

.illustration {
    z-index: 1;
    width: 100%;
    max-width: 370px;
    margin: 15px 0;
}

.welcome h2 {
    z-index: 1;
    font-size: 25px;
    color: #405b91;
    margin: 15px 0 8px;
}

.welcome p {
    z-index: 1;
    max-width: 340px;
    line-height: 1.8;
    color: #7286a7;
    font-size: 15px;
}

.decor {
    position: absolute;
    z-index: 2;
    font-size: 27px;
}

.star-one { top: 90px; left: 75px; }
.star-two { top: 170px; right: 65px; }
.star-three { bottom: 90px; left: 65px; }

/* BAGIAN LOGIN */
.login-form {
    background: #293b65;
    padding: 65px 58px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    color: white;
}

.hello {
    color: #b8d9ff;
    font-size: 15px;
    font-weight: 600;
}

.login-form h2 {
    font-size: 31px;
    margin: 10px 0;
}

.subtitle {
    color: #c0cce3;
    line-height: 1.7;
    margin-bottom: 30px;
    font-size: 14px;
}

label {
    display: block;
    color: #dce8ff;
    font-size: 14px;
    margin: 17px 0 9px;
}

input {
    width: 100%;
    padding: 15px 19px;
    border: 1.5px solid #8297bc;
    border-radius: 30px;
    background: #1e2d50;
    color: white;
    outline: none;
    font-size: 14px;
}

input::placeholder { color: #a6b5d0; }

input:focus {
    border-color: #b9a5ff;
    box-shadow: 0 0 0 3px rgba(185,165,255,.15);
}

button {
    width: 100%;
    margin-top: 30px;
    padding: 15px;
    border: none;
    border-radius: 30px;
    background: #b8e7e6;
    color: #293b65;
    font-weight: bold;
    font-size: 16px;
    cursor: pointer;
    transition: .2s;
}

button:hover {
    background: #d0f3ef;
    transform: translateY(-2px);
}

.msg {
    color: #ffb9c5;
    font-size: 13px;
    margin-bottom: 10px;
}

.footer {
    text-align: center;
    color: #aebdd8;
    font-size: 12px;
    margin-top: 28px;
}

@media(max-width: 750px) {
    .login-container { grid-template-columns: 1fr; }
    .welcome { padding: 35px 25px; }
    .illustration { max-width: 260px; }
    .login-form { padding: 40px 28px; }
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

        <svg class="illustration" viewBox="0 0 400 290"
             xmlns="http://www.w3.org/2000/svg">
            <!-- meja -->
            <ellipse cx="200" cy="255" rx="165" ry="15"
                     fill="#c7d9ed"/>

            <!-- tanaman -->
            <path d="M55 230 Q45 170 65 130 M60 185 Q25 160 30 140
                     M60 170 Q95 140 90 120"
                  fill="none" stroke="#6caa9c" stroke-width="5"/>
            <ellipse cx="30" cy="138" rx="15" ry="8"
                     fill="#8bc5ae" transform="rotate(25 30 138)"/>
            <ellipse cx="91" cy="120" rx="15" ry="8"
                     fill="#8bc5ae" transform="rotate(-25 91 120)"/>
            <path d="M40 225 L80 225 L74 255 L46 255 Z"
                  fill="#e7a6a1"/>

            <!-- buku tumpuk -->
            <rect x="105" y="203" width="165" height="30"
                  rx="5" fill="#8e9fe0"/>
            <rect x="112" y="190" width="155" height="26"
                  rx="5" fill="#fff0d5"/>
            <rect x="120" y="158" width="145" height="32"
                  rx="5" fill="#e99b9e"/>
            <path d="M120 168 H265" stroke="#fff3df" stroke-width="4"/>

            <!-- buku terbuka -->
            <path d="M105 198 Q155 180 200 205
                     Q245 180 295 198 L295 260
                     Q245 240 200 263 Q155 240 105 260 Z"
                  fill="#fff8e9" stroke="#d8bca0" stroke-width="3"/>
            <path d="M200 205 V263" stroke="#d8bca0" stroke-width="3"/>
            <path d="M125 215 Q155 205 180 218 M125 228 Q155 218 180 231
                     M220 218 Q245 205 275 215 M220 231 Q245 218 275 228"
                  fill="none" stroke="#c8b6a1" stroke-width="2"/>

            <!-- lamp -->
            <path d="M320 105 L320 220" stroke="#758ba8" stroke-width="5"/>
            <path d="M290 110 Q320 55 350 110 Z" fill="#f6c88c"/>
            <ellipse cx="320" cy="110" rx="30" ry="7" fill="#f8d9a8"/>

            <!-- bintang -->
            <path d="M180 55 L186 70 L202 72 L190 83 L193 99
                     L180 91 L167 99 L170 83 L158 72 L174 70 Z"
                  fill="#f2bd82"/>
            <path d="M270 45 L274 55 L285 58 L276 65 L278 76
                     L270 70 L261 76 L264 65 L255 58 L266 55 Z"
                  fill="#9eb9e9"/>
        </svg>

        <h2>DataInsight</h2>
<p class="tagline">Discover. Explore. Understand.</p>
<p>
    Tempat untuk menjelajahi dan memahami data dengan lebih mudah.
    Akses, kelola, dan temukan insight dari hasil scraping
    dalam satu platform yang praktis dan terorganisir.
</p>
    </section>

    <section class="login-form">
        <div class="hello">HELLO THERE! ♡</div>
        <h2>Welcome Back!</h2>
        <p class="subtitle">
            Senang melihatmu kembali.
            Masuk untuk melanjutkan ke dashboard DataInsight.
        </p>

        {% with messages = get_flashed_messages() %}
          {% if messages %}
            <div class="msg">{{ messages[0] }}</div>
          {% endif %}
        {% endwith %}

        <form method="post">
            <label>Username</label>
            <input type="text" name="username"
                   placeholder="Masukkan username" required>

            <label>Password</label>
            <input type="password" name="password"
                   placeholder="Masukkan password" required>

            <button type="submit">Sign In ♡</button>
        </form>

        <div class="footer">
            DataInsight · Scraping Dashboard Project
        </div>
    </section>

</div>
</body>
</html>
"""





DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DataInsight - Dashboard</title>

<style>
* {
    box-sizing: border-box;
}

body {
    margin: 0;
    font-family: 'Segoe UI', Arial, sans-serif;
    background: #0b1020;
    color: #f1f3f9;
}

/* SIDEBAR */
.sidebar {
    position: fixed;
    top: 0;
    left: 0;
    width: 280px;
    height: 100vh;
    padding: 38px 28px;
    background: #111b32;
    border-right: 1px solid #293653;
    display: flex;
    flex-direction: column;
}

.logo {
    font-size: 28px;
    font-weight: 800;
    letter-spacing: 1px;
    color: #a98aff;
    margin-bottom: 65px;
}

.menu-title {
    color: #8297bd;
    font-size: 13px;
    letter-spacing: 3px;
    margin-bottom: 20px;
}

.menu {
    display: block;
    padding: 17px 18px;
    margin-bottom: 12px;
    border-radius: 13px;
    color: #c4d3ed;
    text-decoration: none;
    font-size: 17px;
    transition: .2s;
}

.menu:hover,
.menu.active {
    background: #30274f;
    color: #c5aaff;
}

.account-title {
    color: #8297bd;
    font-size: 13px;
    letter-spacing: 3px;
    margin-top: 38px;
    margin-bottom: 15px;
}

.logout {
    color: #ff9caa;
}

.sidebar-footer {
    margin-top: auto;
    padding-top: 25px;
    border-top: 1px solid #293653;
    color: #91a9d1;
    line-height: 1.8;
    font-size: 14px;
}

/* MAIN CONTENT */
.main {
    margin-left: 280px;
    padding: 42px 45px;
    min-height: 100vh;
}

.topbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 20px;
    margin-bottom: 35px;
}

.heading h1 {
    font-size: 29px;
    margin: 0;
    color: #ffffff;
}

.heading p {
    color: #91a1bf;
    margin: 9px 0 0;
    font-size: 14px;
}

.actions {
    display: flex;
    gap: 12px;
    align-items: center;
}

.btn {
    padding: 13px 20px;
    border: none;
    border-radius: 9px;
    text-decoration: none;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    display: inline-block;
}

.btn-primary {
    background: #8060d8;
    color: white;
}

.btn-primary:hover {
    background: #9678ec;
}

.btn-danger {
    background: #a94461;
    color: white;
}

/* NOTIFICATION */
.flash {
    padding: 14px 18px;
    margin-bottom: 20px;
    background: #202d49;
    border: 1px solid #39496b;
    color: #c9baff;
    border-radius: 10px;
}

/* STATISTIC CARDS */
.stats {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 22px;
    margin-bottom: 30px;
}

.stat-card {
    padding: 26px;
    background: #19233a;
    border: 1px solid #2d3a57;
    border-radius: 18px;
}

.stat-card .number {
    font-size: 34px;
    font-weight: 750;
    color: #ffffff;
    margin-bottom: 8px;
}

.stat-card .label {
    color: #b49bff;
    font-size: 14px;
}

/* DATA TABLE */
.data-card {
    background: #19233a;
    border: 1px solid #2d3a57;
    border-radius: 16px;
    overflow: hidden;
}

.data-header {
    padding: 24px 28px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 20px;
    border-bottom: 1px solid #2d3a57;
}

.data-header h2 {
    font-size: 21px;
    margin: 0;
    color: #ffffff;
}

.search {
    width: 340px;
    max-width: 100%;
    padding: 14px 17px;
    border-radius: 10px;
    border: 1px solid #39496b;
    background: #101a30;
    color: white;
    outline: none;
    font-size: 14px;
}

.search:focus {
    border-color: #a98aff;
}

.table-wrapper {
    width: 100%;
    overflow-x: auto;
}

table {
    width: 100%;
    border-collapse: collapse;
    min-width: 750px;
    table-layout: fixed;
}

th {
    background: #222d46;
    color: #c3aaff;
    font-size: 14px;
    font-weight: 650;
    text-align: left;
    padding: 20px 18px;
}

td {
    padding: 19px 18px;
    border-bottom: 1px solid #2d3a57;
    color: #bdc9df;
    font-size: 14px;
    vertical-align: top;
    line-height: 1.7;
    overflow-wrap: anywhere;
}

tbody tr:hover {
    background: #202c45;
}

th:nth-child(1) { width: 75px; }
th:nth-child(2) { width: 115px; }
th:nth-child(3) { width: 190px; }
th:nth-child(4) { width: auto; }
th:nth-child(5) { width: 115px; }
th:nth-child(6) { width: 75px; }

/* DESKRIPSI */
.description {
    color: #bdc9df;
    line-height: 1.7;
    overflow-wrap: anywhere;
}

.description details {
    margin-top: 8px;
}

.description summary {
    display: inline-block;
    cursor: pointer;
    color: #b49aff;
    font-size: 13px;
    font-weight: 650;
    list-style: none;
}

.description summary::-webkit-details-marker {
    display: none;
}

.description summary:hover {
    color: #d7c9ff;
}

.description details[open] summary {
    margin-bottom: 8px;
}

.full-text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    color: #d1daec;
}

.link {
    color: #b69aff;
    font-weight: 600;
    text-decoration: none;
}

.link:hover {
    color: #e0d4ff;
    text-decoration: underline;
}

.empty {
    text-align: center;
    padding: 35px;
    color: #9baac5;
}

/* RESPONSIVE */
@media (max-width: 900px) {
    .sidebar {
        width: 210px;
        padding: 28px 18px;
    }

    .main {
        margin-left: 210px;
        padding: 30px 22px;
    }

    .stats {
        grid-template-columns: 1fr;
    }

    .data-header {
        align-items: flex-start;
        flex-direction: column;
    }

    .search {
        width: 100%;
    }
}

@media (max-width: 600px) {
    .sidebar {
        position: relative;
        width: 100%;
        height: auto;
    }

    .main {
        margin-left: 0;
    }

    .topbar {
        align-items: flex-start;
        flex-direction: column;
    }
}
</style>
</head>

<body>

<!-- SIDEBAR -->
<aside class="sidebar">
    <div class="logo">DATAINSIGHT</div>

    <div class="menu-title">MENU UTAMA</div>

    <a href="/" class="menu active">▦ &nbsp; Dashboard</a>
    <a href="/#statistik" class="menu">▤ &nbsp; Statistik Data</a>
    <a href="/#ulasan" class="menu">▣ &nbsp; Data Ulasan</a>

    <div class="account-title">AKUN</div>
    <a href="{{ url_for('logout') }}" class="menu logout">
        ↪ &nbsp; Logout
    </a>

    <div class="sidebar-footer">
        DataInsight<br>
        Scraping Dashboard<br>
        Project Kelompok 12
    </div>
</aside>

<!-- MAIN -->
<main class="main">

    <div class="topbar">
        <div class="heading">
            <h1>Dashboard Scraping</h1>
            <p>Kelola dan jelajahi seluruh data hasil scraping.</p>
        </div>

        <div class="actions">
            <form method="post"
                  action="{{ url_for('trigger_scrape') }}">
                <button type="submit" class="btn btn-primary">
                    ↻ Jalankan Scraping
                </button>
            </form>

            <a href="{{ url_for('logout') }}"
               class="btn btn-danger">
                Logout
            </a>
        </div>
    </div>

    {% with messages = get_flashed_messages() %}
        {% if messages %}
            <div class="flash">{{ messages[0] }}</div>
        {% endif %}
    {% endwith %}

    <!-- STATISTIK -->
    <section class="stats" id="statistik">
        <div class="stat-card">
            <div class="number">{{ rows|length }}</div>
            <div class="label">Jumlah Seluruh Ulasan</div>
        </div>

        <div class="stat-card">
            <div class="number">{{ rows|map(attribute=2)|unique|list|length }}</div>
            <div class="label">Judul Buku Unik dalam Data</div>
        </div>

        <div class="stat-card">
            <div class="number">{{ rows|map(attribute=1)|unique|list|length }}</div>
            <div class="label">User ID Unik dalam Data</div>
        </div>
    </section>

    <!-- TABEL DATA -->
    <section class="data-card" id="ulasan">

        <div class="data-header">
            <h2>Data Hasil Scraping</h2>

            <input
                type="text"
                class="search"
                id="searchInput"
                placeholder="Cari buku, user, atau ulasan..."
                onkeyup="searchTable()"
            >
        </div>

        <div class="table-wrapper">
            <table id="dataTable">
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

                        <td>
                            <div class="description">
                                {% if r[3] %}
                                    {{ r[3][:180] }}

                                    {% if r[3]|length > 180 %}
                                    <details>
                                        <summary>
                                            Lihat selengkapnya ↓
                                        </summary>

                                        <div class="full-text">
                                            {{ r[3] }}
                                        </div>
                                    </details>
                                    {% endif %}
                                {% else %}
                                    Tidak ada deskripsi.
                                {% endif %}
                            </div>
                        </td>

                        <td>{{ r[4] }}</td>

                        <td>
                            <a href="{{ r[5] }}"
                               target="_blank"
                               rel="noopener noreferrer"
                               class="link">
                                Lihat
                            </a>
                        </td>
                    </tr>

                    {% else %}
                    <tr>
                        <td colspan="6" class="empty">
                            Belum ada data di database.
                        </td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </section>

</main>

<script>
function searchTable() {
    const input = document.getElementById("searchInput");
    const filter = input.value.toLowerCase();
    const table = document.getElementById("dataTable");
    const rows = table.getElementsByTagName("tr");

    for (let i = 1; i < rows.length; i++) {
        const text = rows[i].innerText.toLowerCase();

        rows[i].style.display =
            text.includes(filter) ? "" : "none";
    }
}
</script>

</body>
</html>
"""



# =========================
# SISTEM LOGIN
# =========================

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
        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if username == VALID_USERNAME and password == VALID_PASSWORD:
            session["logged_in"] = True
            return redirect(url_for("dashboard"))

        flash("Username atau password salah.")

    return render_template_string(LOGIN_HTML)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# =========================
# DASHBOARD DAN DATABASE
# =========================

@app.route("/")
@login_required
def dashboard():
    init_db()

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, user_id, book_title, description, review_date, review_url
        FROM scraped_items
        ORDER BY id DESC
    """)
    rows = cursor.fetchall()

    cursor.execute("SELECT COUNT(*) FROM scraped_items")
    total = cursor.fetchone()[0]

    cursor.execute("""
        SELECT COUNT(DISTINCT book_title)
        FROM scraped_items
    """)
    unique_books = cursor.fetchone()[0]

    cursor.execute("""
        SELECT COUNT(DISTINCT user_id)
        FROM scraped_items
    """)
    unique_users = cursor.fetchone()[0]

    cursor.execute("""
        SELECT book_title, COUNT(*)
        FROM scraped_items
        GROUP BY book_title
        ORDER BY COUNT(*) DESC
    """)
    book_stats = cursor.fetchall()

    conn.close()

    return render_template_string(
        DASHBOARD_HTML,
        rows=rows,
        total=total,
        unique_books=unique_books,
        unique_users=unique_users,
        book_stats=book_stats
    )


# =========================
# MENJALANKAN SCRAPING
# =========================

scrape_thread = None


@app.route("/scrape", methods=["POST"])
@login_required
def trigger_scrape():
    global scrape_thread

    if scrape_thread and scrape_thread.is_alive():
        flash("Scraping masih berjalan. Silakan tunggu.")
    else:
        scrape_thread = threading.Thread(
            target=run_scraper,
            daemon=True
        )
        scrape_thread.start()
        flash("Proses scraping berhasil dimulai.")

    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=5000)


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