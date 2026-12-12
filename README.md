# SplitWise AI

SplitWise AI is a full-stack, dark-themed expense-sharing web application built with **Python (Flask)**, **SQLite**, and **vanilla HTML/CSS/JavaScript**, featuring Indian Rupee (`₹` / `en-IN`) formatting, interactive **Chart.js** analytics, a **Smart Settlement** ledger, and a read-only **AI Expense Assistant** powered by Google Gemini (with optional OpenAI support).

---

## Key Features

- **User Authentication & Profile Management:** Registration and login with salted password hashing (`werkzeug.security`), persistent session options, `session_version` invalidation across devices on password changes, editable profile details (`name`, `email`, `phone`, `bio`), and `/profile` account activity stats.
- **Groups & Member Access Control:** Create expense-sharing groups, invite registered users by email, and isolate all group, expense, and balance views to authorized group members.
- **Equal & Custom Expense Splitting (`₹` / `en-IN`):** Track expenses with payer and participant selection, exact two-decimal integer minor-unit arithmetic (`en-IN` grouping, e.g., `₹1,25,000.50`), live client-side split previews, and group transaction history.
- **Automatic Balance Calculation & Smart Settlements:** Compute simplified "who owes whom" transfers across members, record `pending` or `paid` settlements, mark pending payments as paid, prevent duplicate or over-settlements, and recalculate net balances automatically.
- **Analytics Dashboard:** View total expenses, monthly spending series, category breakdowns, group comparisons, member statistics, and recent activity with `Last 7 Days`, `This Month`, `This Year`, `All Time`, and `Custom` date filters rendered with locally bundled **Chart.js v4.4.7** for offline reliability.
- **AI Financial Assistant:** Chat with a server-side AI assistant (Google Gemini default `gemini-3.5-flash-lite`) grounded strictly in verified, read-only SQLite data for the signed-in user, with suggested prompts, clear chat controls, and graceful errors when API credentials are not configured.
- **Security Controls:** Per-session CSRF protection on state-changing requests, HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control: no-store` on authenticated/API responses), open-redirect guards, and environment-based secret loading.

---

## Technology Stack

- **Backend:** Python 3, Flask 3.1.3, Werkzeug 3.1.9, Jinja2 3.1.6, Gunicorn 23.0.0 (Linux/Render WSGI server)
- **Database:** PostgreSQL (`psycopg 3`, configured via `DATABASE_URL` in production) with local SQLite fallback (`sqlite3`)
- **Frontend:** HTML5, CSS3 (Dark Charcoal + Emerald theme), Vanilla JavaScript, Chart.js v4.4.7 (vendored in `static/js/`)
- **AI Integration:** Server-side HTTPS calls to Google Gemini (`generativelanguage.googleapis.com`) or OpenAI via Python `urllib.request`

---

## Installation & Setup

### 1. Clone the Repository

```bash
git clone https://github.com/nauman-atcode26/SplitWise-AI.git
cd SplitWise-AI
```

### 2. Create and Activate a Virtual Environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables (`.env`)

Copy `.env.example` to a local `.env` file (never commit `.env` to Git):

**Windows (PowerShell):**

```powershell
Copy-Item .env.example .env
```

**macOS / Linux:**

```bash
cp .env.example .env
```

Open `.env` and fill in your values using placeholders as a guide:

```dotenv
# AI provider: "gemini" or "openai"
AI_PROVIDER=gemini

# Google Gemini API key
GEMINI_API_KEY=your-gemini-api-key-here

# Optional OpenAI API key
OPENAI_API_KEY=

# Optional model override (default: gemini-3.5-flash-lite for Gemini)
AI_MODEL=

# Strong random Flask session secret key
SECRET_KEY=replace-with-a-random-secret-key
```

> **Note:** If `SECRET_KEY` is omitted or left as a placeholder, `config.py` automatically generates a random runtime session key. For persistent login sessions across server restarts, generate a strong random key (for example: `python -c "import secrets; print(secrets.token_hex(32))"`).

---

## Gemini API Setup Instructions

1. Visit **Google AI Studio** (`https://aistudio.google.com/apikey`) and create an API key.
2. Open your local `.env` file and paste the key into `GEMINI_API_KEY=...` with `AI_PROVIDER=gemini`.
3. Never hardcode your API key in source files, HTML templates, or client-side JavaScript, and never commit `.env` to version control (`.env` is excluded in `.gitignore`).
4. All Gemini requests are executed exclusively by the Flask backend (`ai_service.py`) using the `x-goog-api-key` request header. If no key is configured, SplitWise AI safely displays a configuration notice while all non-AI features remain usable.

---

## Running the Application

Start the Flask server with your virtual environment activated:

```bash
python app.py
```

On startup, `init_db()` automatically initializes `instance/splitwise.db` if it does not exist yet (and applies non-destructive schema migrations to existing databases).

Open your browser and go to:

```text
http://127.0.0.1:5000
```

Register an account to create groups, split expenses in INR (`₹`), record settlements, explore analytics, and chat with the AI Assistant.

---

## Deploying to Render

SplitWise AI is configured for production deployment on **Render** using **Gunicorn**:

- **Build Command:** `pip install -r requirements.txt`
- **Start Command:**
  ```bash
  gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 60
  ```
- **Health Check Path:** `/api/health`
- **Recommended Environment Variables on Render:**
  - `DATABASE_URL` — Render PostgreSQL Internal Database URL (persists user accounts, groups, expenses, and settlements permanently across restarts and redeploys)
  - `SECRET_KEY` — Strong random secret string (required so sessions remain valid across restarts)
  - `AI_PROVIDER` — `gemini` (or `openai`)
  - `GEMINI_API_KEY` — Your Google AI Studio API key
  - `SESSION_COOKIE_SECURE` — `1` (Render serves HTTPS behind its reverse proxy, handled via `ProxyFix`)
  - `FLASK_DEBUG` — `0`
  - `DATABASE_PATH` / `INSTANCE_DIR` — Optional local SQLite overrides when `DATABASE_URL` is unset
  - `PORT` — Injected automatically by Render (`app.py` also honors `PORT` if run directly)
- **Database Persistence Note:**
  - Setting `DATABASE_URL` switches SplitWise AI automatically to **PostgreSQL** (`psycopg 3`), preserving all accounts, groups, expenses, and settlements across deployments and container restarts.
  - When `DATABASE_URL` is unset, SplitWise AI defaults to local SQLite (`instance/splitwise.db`). Render Free Web Services without `DATABASE_URL` use an ephemeral filesystem that resets on spin-down or redeploy.

---

## Documentation

Detailed technical documentation is available in [`docs/`](docs/):

- **[API & Route Reference](docs/API.md)** — All 26 Flask routes, JSON API endpoints, request parameters, response payloads, authentication, and CSRF rules.
- **[Database Schema (SQLite & PostgreSQL)](docs/DATABASE_SCHEMA.md)** — Dual-backend schema (`DATABASE_URL` PostgreSQL + local SQLite), foreign-key relationships, minor-unit INR precision rules, and idempotent migrations.
- **[Gemini AI Integration](docs/GEMINI_AI_INTEGRATION.md)** — Backend-only credential handling, model resolution, read-only SQLite ledger context (`VERIFIED_LEDGER_JSON`), session history, and error redaction.
- **[Third-Party Notices](THIRD_PARTY_NOTICES.md)** — Bundled Chart.js v4.4.7 MIT license attribution.

---

## Project Structure

```text
Splitwise AI/
├── app.py                     # Main Flask application, auth/session/CSRF guards, and routes
├── config.py                  # Environment loading (.env) and Flask session configuration
├── database.py                # SQLite connection helper, schema setup, and safe migrations
├── finance.py                 # Exact minor-unit splits, balances, settlements, and en-IN formatting
├── analytics_service.py       # Real-data SQLite analytics queries and date-range filters
├── ai_service.py              # Read-only ledger context builder and backend Gemini/OpenAI calls
├── requirements.txt           # Python package dependencies
├── .env.example               # Environment variable template (placeholders only)
├── .gitignore                 # Excludes .env, instance/*.db, .venv/, __pycache__/, and logs
├── README.md                  # Project overview, setup, and Render deployment guide
├── THIRD_PARTY_NOTICES.md     # Third-party license notices (Chart.js MIT attribution)
├── docs/
│   ├── API.md                 # Flask routes and JSON API specification
│   ├── DATABASE_SCHEMA.md     # SQLite tables, ER diagram, constraints, and migrations
│   └── GEMINI_AI_INTEGRATION.md # Gemini/OpenAI provider architecture and security details
├── static/
│   ├── css/
│   │   └── style.css          # Dark + emerald responsive SaaS styling
│   └── js/
│       ├── chart.umd.min.js   # Bundled Chart.js v4.4.7 for offline analytics charts
│       └── main.js            # UI interactions, INR split preview, Chart.js, CSRF helpers
└── templates/
    ├── ai_assistant.html      # AI chat workspace and verified SQLite metrics panel
    ├── analytics.html         # Interactive Analytics Dashboard and date-range controls
    ├── base.html              # Shared sidebar shell, CSRF meta tag, and flash notifications
    ├── dashboard.html         # Overview KPIs, spending charts, recent activity, balances
    ├── error.html             # Themed 403 / 404 / 405 / 500 error page
    ├── expenses.html          # Cross-group filterable expense ledger
    ├── group_detail.html      # Group balances, Add Expense form, Settle Up, and history
    ├── groups.html            # Group listing and group creation form
    ├── login.html             # Sign-in page
    ├── register.html          # Account registration page
    ├── settings.html          # Editable profile details and password security page
    ├── settlements.html       # Pending & completed settlements overview
    └── transactions.html      # Combined transaction and repayment history
```

*(Local runtime files such as `.env`, `.venv/`, `__pycache__/`, and `instance/splitwise.db` are intentionally ignored by `.gitignore`.)*

---

## Third-Party Attribution

SplitWise AI bundles **Chart.js v4.4.7** (`static/js/chart.umd.min.js`, Copyright (c) 2024 Chart.js Contributors) under the **MIT License**. Full attribution and license details are documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
