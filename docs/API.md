# SplitWise AI — API & Route Reference

This document describes every HTTP endpoint exposed by SplitWise AI in [app.py](../app.py), verified directly against the current implementation.

---

## 1. Authentication, Session & CSRF Rules

### Authentication (`@login_required`)
- **Browser HTML routes:** Unauthenticated requests receive HTTP `302` redirecting to `/login?next=<path>` (relative local paths validated by `is_safe_next_url()`).
- **API routes (`/api/*` or `Accept: application/json` without HTML):** Unauthenticated requests receive:
  - Status: `401 Unauthorized`
  - Body: `{"error": "Authentication required. Please sign in again."}`
- **Session Revocation (`session_version`):** Before each request (`load_logged_in_user()`), Flask verifies `session["session_version"]` against `users.session_version`. Changing a password increments `session_version`, automatically invalidating older sessions on other devices.

### CSRF Protection (`verify_csrf_token`)
- Enabled on all `POST`, `PUT`, `PATCH`, and `DELETE` requests (bypassed only when `TESTING=True` and `ENFORCE_CSRF_IN_TESTS` is unset).
- Requests must supply the per-session token via either:
  - Form field: `csrf_token`
  - HTTP header: `X-CSRFToken` (embedded in `<meta name="csrf-token">` across pages and sent automatically by [main.js](../static/js/main.js))
- Failed validation returns HTTP `403` JSON (`{"error": "Invalid or missing CSRF security token."}`) for API calls or HTTP `403` rendered with `templates/error.html` for browser requests.

### Security Headers (`@app.after_request`)
Every response sets:
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`
- `Cache-Control: no-store` (for `/api/*` and authenticated user responses)

### Global Error Handlers (`403`, `404`, `405`, `500`)
- **API routes (`/api/*` or `Accept: application/json` without HTML):** Return JSON matching:
```json
{
  "error": "<message>",
  "status": 404
}
```
- **Browser HTML routes:** Render `templates/error.html` with the corresponding HTTP status code.

---

## 2. JSON API Endpoints

### `GET /api/health`
Public health check used by local checks and Render's Health Check Path.
- **Auth required:** No
- **Response (`200 OK`):**
```json
{
  "status": "ok",
  "app": "SplitWise AI",
  "milestone": 8
}
```

---

### `GET /api/analytics`
Returns real-time SQLite analytics for the signed-in user across their groups (`build_analytics_dashboard_data()`).
- **Auth required:** Yes (`401` JSON if unauthenticated)
- **Query Parameters:**
  - `range` *(optional, default `"all"`)* — One of `weekly` (last 7 days), `monthly` (current month to date), `yearly` (Jan 1 to today), `all`, or `custom`.
  - `start_date` *(required when `range=custom`)* — ISO date `YYYY-MM-DD`.
  - `end_date` *(required when `range=custom`)* — ISO date `YYYY-MM-DD` (`>= start_date`).
- **Response (`200 OK`):**
```json
{
  "currency": { "code": "INR", "symbol": "₹" },
  "range": {
    "key": "monthly",
    "start_date": "2026-12-01",
    "end_date": "2026-12-12",
    "label": "December 2026"
  },
  "overview": {
    "expense_count": 3,
    "total_group_spend_cents": 15250050,
    "total_group_spend": "₹1,52,500.50",
    "total_user_share_cents": 7600025,
    "total_user_share": "₹76,000.25",
    "total_user_paid_cents": 15000000,
    "total_user_paid": "₹1,50,000.00",
    "average_expense_cents": 5083350,
    "average_expense": "₹50,833.50",
    "active_groups_in_range": 1,
    "total_groups_count": 2
  },
  "monthly_series": [
    {
      "month": "2026-12",
      "expense_count": 3,
      "group_volume_cents": 15250050,
      "group_volume": "₹1,52,500.50",
      "group_volume_dollars": 152500.5,
      "user_paid_cents": 15000000,
      "user_paid": "₹1,50,000.00",
      "user_paid_dollars": 150000.0,
      "user_share_cents": 7600025,
      "user_share": "₹76,000.25",
      "user_share_dollars": 76000.25
    }
  ],
  "categories": [
    {
      "category": "Travel & Transport",
      "expense_count": 1,
      "group_spend_cents": 15000000,
      "group_spend": "₹1,50,000.00",
      "group_spend_dollars": 150000.0,
      "group_percent": 98.4,
      "user_share_cents": 7500000,
      "user_share": "₹75,000.00",
      "user_share_dollars": 75000.0,
      "user_percent": 98.7,
      "color": "#10b981"
    }
  ],
  "groups": [
    {
      "id": 1,
      "name": "Coorg Villa",
      "member_count": 2,
      "expense_count": 2,
      "group_spend_cents": 15250050,
      "group_spend": "₹1,52,500.50",
      "group_spend_dollars": 152500.5,
      "user_paid_cents": 15000000,
      "user_paid": "₹1,50,000.00",
      "user_share_cents": 7600025,
      "user_share": "₹76,000.25",
      "user_share_dollars": 76000.25,
      "net_cents": 4999975,
      "net_balance": "+₹49,999.75",
      "net_status": "owed"
    }
  ],
  "members": [
    {
      "id": 1,
      "name": "Alice",
      "is_current_user": true,
      "paid_count": 1,
      "split_count": 2,
      "total_paid_cents": 15000000,
      "total_paid": "₹1,50,000.00",
      "total_paid_dollars": 150000.0,
      "total_share_cents": 7600025,
      "total_share": "₹76,000.25",
      "total_share_dollars": 76000.25,
      "net_contrib_cents": 7399975,
      "net_contrib": "+₹73,999.75",
      "net_status": "owed"
    }
  ],
  "recent_expenses": [
    {
      "id": 1,
      "group_id": 1,
      "title": "Villa Stay",
      "group": "Coorg Villa",
      "payer": "You",
      "date": "2026-12-12",
      "category": "Travel & Transport",
      "split_type": "Equal",
      "amount": "₹1,50,000.00",
      "amount_cents": 15000000,
      "share": "+₹75,000.00",
      "direction": "lent"
    }
  ]
}
```
> **Note:** Numeric float fields ending in `_dollars` (`group_volume_dollars`, `user_share_dollars`, etc.) retain their JSON key names for Chart.js compatibility and carry exact INR minor-unit divisions (`/ 100.0`).

- **Error (`400 Bad Request`):**
```json
{ "error": "Start date cannot be after end date." }
```

---

### `POST /api/ai/insights`
Answers a read-only user question grounded in `build_user_ai_context(db, user_id)` and the configured AI provider.
- **Auth & CSRF:** Required (`401` / `403` JSON)
- **Request Body (`application/json`):**
```json
{ "question": "Who owes me money?" }
```
- **Validation:** `question` must be non-empty and at most `600` characters (`400` otherwise).
- **Success (`200 OK`):**
```json
{
  "configured": true,
  "provider": "gemini",
  "provider_label": "Google Gemini",
  "model": "gemini-3.5-flash-lite",
  "answer": "Bob owes you ₹37,500.00 in Coorg Villa.",
  "time": "03:30"
}
```
- **Error Responses:**
  - `400 Bad Request` — `{"error": "Please enter a question."}` or length > 600.
  - `503 Service Unavailable` — `{"configured": false, "error": "<missing key instructions>"}`.
  - `502 Bad Gateway` — `{"configured": true, "error": "<sanitized upstream error>"}` (keys redacted).

---

### `POST /api/ai/commentary`
Generates 3 brief ledger observations (monthly summary, group comparison, settlement/budgeting tip) using `generate_ai_smart_commentary()`.
- **Auth & CSRF:** Required (`401` / `403` JSON)
- **Request Body:** None required
- **Success (`200 OK`):**
```json
{
  "configured": true,
  "provider_label": "Google Gemini",
  "model": "gemini-3.5-flash-lite",
  "commentary": "• ..."
}
```
- **Error Responses:**
  - `503 Service Unavailable` (provider/key missing):
    `{"configured": false, "error": "<missing key instructions>"}`
  - `502 Bad Gateway` (upstream HTTP error, empty response, or network failure):
    `{"configured": true, "error": "<sanitized upstream error>"}`

---

### `POST /api/ai/clear`
Clears the current user's server-side session AI conversation history (`session["ai_chat_history"] = []`).
- **Auth & CSRF:** Required (`401` / `403` JSON)
- **Success (`200 OK`):** `{"cleared": true}`

---

## 3. Page & Form Routes (HTML + Redirects)

### Authentication & Profile

| Route | Methods | Auth | Request Inputs / Behavior | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `/register` | `GET`, `POST` | Public (redirects logged-in to `/`) | `name` (2–80), `email` (lowercased, unique), `password` (6–128), `confirm_password`, optional `next` | `200`, `302`, `400` |
| `/login` | `GET`, `POST` | Public (redirects logged-in to `/`) | `email`, `password`, optional `remember` (`"on"` -> 7-day permanent session), optional `next` | `200`, `302`, `401` |
| `/logout` | `POST` | Session + CSRF | Clears Flask session and redirects to `/login` | `302`, `403`, `405` |
| `/profile` | `GET` | `@login_required` | Redirect alias to `/settings` | `302` |
| `/settings` | `GET` | `@login_required` | Renders editable profile, activity stats, and password form | `200`, `302` |
| `/settings/profile` | `POST` | `@login_required` + CSRF | `name` (2–80), optional `email` (<= 120 chars; omission preserves existing email, changing requires `current_password` + uniqueness check), optional `phone` (6–25 chars matching `^[+\d\s().-]{6,25}$`), optional `bio` (<= 240) | `302` |
| `/settings/password` | `POST` | `@login_required` + CSRF | `current_password`, `new_password` (6–128), `confirm_password`; increments `session_version` | `302` |

### Dashboard, Analytics & Workspace Pages

| Route | Methods | Auth | Query / Form Inputs & Behavior | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `/` | `GET` | `@login_required` | Personal dashboard: KPIs, spending trend, category donut, recent expenses, group net balances, settlement plan | `200`, `302` |
| `/groups` | `GET`, `POST` | `@login_required` | `GET` lists user's groups; `POST` creates group (`name` 2–100, optional `description` <= 250) and adds creator as `admin` | `200`, `302`, `400` |
| `/groups/<int:group_id>` | `GET` | `@login_required` + Member | Group detail page: hero totals, Add Expense, Settlement History, Expense History, Transfers, Settle Up, Member Balances | `200`, `302` |
| `/expenses` | `GET` | `@login_required` | Cross-group filterable expense ledger | `200`, `302` |
| `/transactions` | `GET` | `@login_required` | Combined pending transfers, ledger transactions, and settlement history | `200`, `302` |
| `/settlements` | `GET` | `@login_required` | Dedicated Smart Settlement System hub across all user groups | `200`, `302` |
| `/analytics` | `GET` | `@login_required` | Date-filtered Analytics Dashboard (`range`, `start_date`, `end_date`); invalid range renders HTTP `400` with fallback `all` | `200`, `400`, `302` |
| `/ai-assistant` | `GET` | `@login_required` | Verified SQLite financial summary + server-side AI chat interface | `200`, `302` |

### Group Member, Expense & Settlement Actions

All group mutations verify membership via `get_group_for_member(db, group_id, g.user["id"])`. Non-members are flashed an access error and redirected to `/groups`.

| Route | Methods | Authorization | Form Inputs & Validations | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `/groups/<int:group_id>/members` | `POST` | Group member | `email` of an existing registered user; prevents duplicate membership | `302` |
| `/groups/<int:group_id>/expenses` | `POST` | Group member | `title` (2–120), `amount` (> ₹0.00, max 2 decimals), `expense_date` (ISO), `category` (`EXPENSE_CATEGORIES`), `paid_by` (member ID), `split_type` (`equal` or `custom`), `participants` (1+ member IDs), `custom_amount_<id>` (when `custom`, must sum exactly to `amount`) | `302`, `400` |
| `/groups/<int:group_id>/expenses/<int:expense_id>/delete` | `POST` | Creator or group `admin` | Deletes expense (cascades to `expense_splits`) | `302`, `403` |
| `/groups/<int:group_id>/settlements` | `POST` | Payer, receiver, or `admin` | `payer_id`, `receiver_id`, `amount`, `settlement_date`, `payment_method` (`SETTLEMENT_METHODS`), `status` (`paid`/`pending`), `note` (<= 160 chars), `idempotency_key` (<= 64 chars, prevents duplicates); validated inside `BEGIN IMMEDIATE` via `validate_settlement_against_balances()` | `302`, `400`, `403` |
| `/groups/<int:group_id>/settlements/<int:settlement_id>/mark-paid` | `POST` | Payer, receiver, or `admin` | Optional form field `next` (relative redirect path, or falls back to host-validated `Referer`); marks `pending` settlement `paid` after re-checking remaining balances | `302`, `400`, `403` |
| `/groups/<int:group_id>/settlements/<int:settlement_id>/delete` | `POST` | Creator or group `admin` | Removes settlement record | `302`, `403` |

### Allowed Enum Constants ([finance.py](../finance.py))
- **`EXPENSE_CATEGORIES`:** `Food & Dining`, `Rent & Utilities`, `Travel & Transport`, `Groceries`, `Entertainment`, `Shopping`, `Other`
- **`SETTLEMENT_METHODS`:** `Cash`, `UPI`, `Bank Transfer`, `Card`, `Other`
