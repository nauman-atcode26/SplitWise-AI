# SplitWise AI — Database Schema (SQLite & PostgreSQL)

This document describes the dual-backend database schema (PostgreSQL when `DATABASE_URL` is configured, SQLite locally), connection settings, monetary precision rules, and idempotent migrations defined in [database.py](../database.py), [config.py](../config.py), and [finance.py](../finance.py).

---

## 1. Backend Selection, Storage & Connection Settings

- **PostgreSQL (`DATABASE_URL` configured):**
  - Connects using **psycopg 3** (`psycopg[binary]`, `row_factory=dict_row`, `connect_timeout=10`), normalizing legacy `postgres://` URLs to `postgresql://`.
  - Uses `SERIAL PRIMARY KEY` auto-increment IDs (`RETURNING id` via `insert_and_get_id()`), `BIGINT` for `amount_cents`/`share_cents`, `SELECT ... FOR UPDATE` row locking (`begin_group_write_lock()`), and row value normalization (`datetime` -> `YYYY-MM-DD HH:MM:SS`, integral `Decimal` -> `int`).
- **SQLite Fallback (`DATABASE_URL` unset):**
  - **Default Local Path:** `instance/splitwise.db` (resolved via `_resolve_storage_paths()` in [config.py](../config.py)).
  - **Environment Overrides:** `DATABASE_PATH` (parent dir derived automatically when `INSTANCE_DIR` is omitted) or `INSTANCE_DIR`.
  - **Connection Settings:** `sqlite3.connect(Config.DATABASE_PATH, timeout=15.0)`, `conn.row_factory = sqlite3.Row`, `PRAGMA foreign_keys = ON;`, `PRAGMA busy_timeout = 5000;`, and `PRAGMA journal_mode = WAL;` in `init_db()`.

---

## 2. Entity Relationship Overview

```mermaid
erDiagram
    users ||--o{ groups : "creates (created_by)"
    users ||--o{ group_members : "joins"
    groups ||--o{ group_members : "has"
    groups ||--o{ expenses : "tracks"
    users ||--o{ expenses : "pays (paid_by) / creates (created_by)"
    expenses ||--o{ expense_splits : "splits into"
    users ||--o{ expense_splits : "owes share"
    groups ||--o{ settlements : "records"
    users ||--o{ settlements : "payer / receiver / creator"
```

All foreign keys enforce `ON DELETE CASCADE`.

---

## 3. Tables Reference

### `users`
Stores registered accounts, salted password hashes, editable profile details, and session invalidation state.

| Column | Type | Constraints / Default | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Unique user identifier |
| `name` | `TEXT` | `NOT NULL` | Display name (2–80 chars) |
| `email` | `TEXT` | `NOT NULL UNIQUE` | Login email (stored lowercase) |
| `password_hash` | `TEXT` | `NOT NULL` | Salted `werkzeug.security` hash |
| `phone` | `TEXT` | `NOT NULL DEFAULT ''` | Optional contact number |
| `bio` | `TEXT` | `NOT NULL DEFAULT ''` | Optional short bio (<= 240 chars) |
| `last_login_at` | `TIMESTAMP` | Nullable | Last sign-in timestamp |
| `updated_at` | `TIMESTAMP` | Nullable | Last profile/password update timestamp |
| `session_version` | `INTEGER` | `NOT NULL DEFAULT 1` | Incremented on password change to invalidate older cookies |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | Registration timestamp |

**Indexes:**
- `idx_users_email_lower` — `CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (LOWER(email))`

---

### `groups`
Stores expense-sharing groups created by users.

| Column | Type | Constraints / Default | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Unique group identifier |
| `name` | `TEXT` | `NOT NULL` | Group title (2–100 chars) |
| `description` | `TEXT` | `NOT NULL DEFAULT ''` | Optional description (<= 250 chars) |
| `created_by` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | Group creator |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | Creation timestamp |

---

### `group_members`
Many-to-many membership join table linking users to groups and tracking admin/member roles.

| Column | Type | Constraints / Default | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Membership row ID |
| `group_id` | `INTEGER` | `NOT NULL`, FK -> `groups(id)` `ON DELETE CASCADE` | Referenced group |
| `user_id` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | Member user |
| `role` | `TEXT` | `NOT NULL DEFAULT 'member'` | `'admin'` (creator) or `'member'` |
| `joined_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | Membership timestamp |

**Constraints:** `UNIQUE (group_id, user_id)` prevents duplicate group membership. Allowed `role` values (`'admin'` or `'member'`) are enforced in application logic rather than by a SQL `CHECK` constraint.

---

### `expenses`
Stores shared group expenses in integer minor units (paise/cents).

| Column | Type | Constraints / Default | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Expense ID |
| `group_id` | `INTEGER` | `NOT NULL`, FK -> `groups(id)` `ON DELETE CASCADE` | Owning group |
| `paid_by` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | Member who paid upfront |
| `created_by` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | Member who logged the record |
| `title` | `TEXT` | `NOT NULL` | Expense description (2–120 chars) |
| `amount_cents` | `INTEGER` | `NOT NULL CHECK (amount_cents > 0)` | Expense total in integer minor units (`₹100.00` = `10000`) |
| `expense_date` | `TEXT` | `NOT NULL` | ISO `YYYY-MM-DD` date string |
| `category` | `TEXT` | `NOT NULL DEFAULT 'Other'` | One of `EXPENSE_CATEGORIES` |
| `split_type` | `TEXT` | `NOT NULL CHECK (split_type IN ('equal', 'custom'))` | Splitting strategy |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | Creation timestamp |

---

### `expense_splits`
Stores each participating member's exact share of an expense.

| Column | Type | Constraints / Default | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Split row ID |
| `expense_id` | `INTEGER` | `NOT NULL`, FK -> `expenses(id)` `ON DELETE CASCADE` | Parent expense |
| `user_id` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | Participating group member |
| `share_cents` | `INTEGER` | `NOT NULL CHECK (share_cents >= 0)` | Member's share in integer minor units |

**Constraints:** `UNIQUE (expense_id, user_id)`. For any expense, the sum of `share_cents` across its splits always equals `expenses.amount_cents`.

---

### `settlements`
Stores pending and completed member-to-member repayments within a group.

| Column | Type | Constraints / Default | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Settlement ID |
| `group_id` | `INTEGER` | `NOT NULL`, FK -> `groups(id)` `ON DELETE CASCADE` | Owning group |
| `payer_id` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | Member sending payment |
| `receiver_id` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | Member receiving payment |
| `created_by` | `INTEGER` | `NOT NULL`, FK -> `users(id)` `ON DELETE CASCADE` | User who created the record |
| `amount_cents` | `INTEGER` | `NOT NULL CHECK (amount_cents > 0)` | Settlement amount in minor units |
| `settlement_date` | `TEXT` | `NOT NULL` | ISO `YYYY-MM-DD` date string |
| `payment_method` | `TEXT` | `NOT NULL DEFAULT 'Cash'` | One of `SETTLEMENT_METHODS` |
| `note` | `TEXT` | `NOT NULL DEFAULT ''` | Optional note (<= 160 chars) |
| `status` | `TEXT` | `NOT NULL DEFAULT 'paid' CHECK (status IN ('pending', 'paid'))` | Payment confirmation state |
| `idempotency_key` | `TEXT` | `UNIQUE` | Deduplication key (`NULL` or unique token, <= 64 chars) |
| `paid_at` | `TIMESTAMP` | Nullable | Timestamp when marked paid |
| `created_at` | `TIMESTAMP` | `DEFAULT CURRENT_TIMESTAMP` | Creation timestamp |

**Constraints:** `CHECK (payer_id != receiver_id)` forbids self-settlements. Application validation enforces `<= 160` chars on `note` and `<= 64` chars on `idempotency_key`.

---

## 4. Monetary Precision, INR Formatting & Balances

- **Minor-Unit Storage:** All monetary amounts are parsed via `Decimal` (`ROUND_HALF_UP`, max 2 decimals) and stored as integers (`amount_cents`, `share_cents`), eliminating binary floating-point rounding drift.
- **Equal Split Remainder Distribution:** `calculate_equal_splits()` divides `total_cents // n` and assigns `total_cents % n` leftover units one unit at a time to the first selected participants.
- **Display Currency:** `format_currency()` (aliased as `format_cents()`) in [finance.py](../finance.py) formats amounts in Indian Rupees (`₹`) using `en-IN` grouping (e.g. `₹1,25,000.50`, `+₹56.66`, `-₹63.33`).
- **Balance Impact:** In `calculate_group_balances()`:
  - Expenses add `amount_cents` to `paid_by` and subtract each `share_cents` from its participant.
  - Only `status = 'paid'` settlements adjust net balances (adding `amount_cents` to `payer_id` and subtracting from `receiver_id`); `pending` settlements are tracked against remaining unsettled caps via `validate_settlement_against_balances()` without prematurely altering net balances.

---

## 5. Non-Destructive Schema Migrations

On every startup, `init_db()` runs idempotent migrations tailored to the active backend:
- **PostgreSQL (`_init_postgres_schema()`):** Executes `CREATE TABLE IF NOT EXISTS` statements, `ALTER TABLE users ADD COLUMN IF NOT EXISTS ...` for Milestone 7 profile/session columns (`phone`, `bio`, `last_login_at`, `updated_at`, `session_version`), and `CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower` with clean `rollback()` protection on integrity errors.
- **SQLite (`_init_sqlite_schema()` / `ensure_user_columns()`):** Checks `PRAGMA table_info(users)` and runs `ALTER TABLE users ADD COLUMN ...` only for missing columns, preserving all existing local accounts, groups, expenses, splits, and settlements.
