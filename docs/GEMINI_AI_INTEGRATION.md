# SplitWise AI — Gemini & AI Service Integration

This document details the server-side AI architecture implemented in [ai_service.py](../ai_service.py), [config.py](../config.py), and [app.py](../app.py).

---

## 1. Environment Configuration & Model Resolution

### Credential Loading (`config.py`)
- At startup, `load_env_file()` reads key/value pairs from `.env` (if present) into `os.environ` without overwriting variables already provided by the host OS or Render Environment settings.
- API keys are read **only** on the Python backend inside [ai_service.py](../ai_service.py) and are never passed to Jinja templates, frontend JavaScript, or API JSON responses.

### Provider Selection (`get_ai_config_status()`)
Reads `AI_PROVIDER`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, and `AI_MODEL` from `os.environ`:

| Setting | Behavior |
| :--- | :--- |
| `AI_PROVIDER` unset | Uses `gemini` if `GEMINI_API_KEY` is non-empty; otherwise falls back to `openai` if `OPENAI_API_KEY` is non-empty |
| `AI_PROVIDER=gemini` | Requires non-empty `GEMINI_API_KEY`; returns `configured: False` with descriptive `missing_message` if absent |
| `AI_PROVIDER=openai` | Requires non-empty `OPENAI_API_KEY`; returns `configured: False` with descriptive `missing_message` if absent |
| Unsupported `AI_PROVIDER` | Returns `configured: False` prompting for `'gemini'` or `'openai'` |
| `AI_MODEL` | Optional override; `normalize_model_name()` strips whitespace and any leading `models/` prefix (preventing `models/models/...` URL bugs) |
| **Default Models** | `DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"` / `DEFAULT_OPENAI_MODEL = "gpt-4o-mini"` |

---

## 2. Backend Transport & Request Format

All AI requests use Python's standard library `urllib.request` in `_default_post_json(..., timeout=25)` (tests may inject `app.config["AI_REQUEST_FN"]` to mock transport without altering production code).

### Google Gemini (`provider == "gemini"`)
- **Endpoint:**
  `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`
- **Headers:**
  - `Content-Type: application/json`
  - `x-goog-api-key: <GEMINI_API_KEY>` *(sent in HTTP header, never in URL query strings)*
- **Request Payload:**
```json
{
  "system_instruction": { "parts": [{ "text": "<SYSTEM_PROMPT + VERIFIED_LEDGER_JSON>" }] },
  "contents": [
    { "role": "user", "parts": [{ "text": "..." }] }
  ],
  "generationConfig": { "temperature": 0.3, "maxOutputTokens": 650 }
}
```
In multi-turn history inside `contents`, user messages use `"role": "user"` and previous assistant turns use `"role": "model"`.

### OpenAI Fallback (`provider == "openai"`)
- **Endpoint:** `https://api.openai.com/v1/chat/completions`
- **Headers:** `Authorization: Bearer <OPENAI_API_KEY>`
- **Prompt Framing & Settings:** Sends `SYSTEM_PROMPT` and `VERIFIED_LEDGER_JSON` in an initial `{"role": "system", "content": "..."}` message (instead of Gemini's `system_instruction` field), using `temperature: 0.3` and `max_tokens: 650`.

---

## 3. Read-Only SQLite Grounding (`build_user_ai_context()`)

Before calling Gemini or OpenAI, [app.py](../app.py) builds a read-only snapshot strictly scoped to `g.user["id"]` via `INNER JOIN group_members`:

```json
{
  "currency": "INR",
  "currency_symbol": "₹",
  "user_name": "<current user name>",
  "current_month": "YYYY-MM",
  "month_label": "December 2026",
  "monthly_summary": { "expense_count": 0, "user_share": "₹0.00", "user_paid": "₹0.00", "group_volume": "₹0.00" },
  "monthly_trend": [{ "month": "YYYY-MM", "expense_count": 0, "group_volume": "₹0.00", "user_share": "₹0.00" }],
  "balances": {
    "net_cents": 0,
    "net_balance": "₹0.00",
    "you_are_owed": "₹0.00",
    "you_owe": "₹0.00",
    "who_owes_me": [],
    "whom_i_owe": [],
    "all_transfers": []
  },
  "groups": [],
  "highest_expense_group": null,
  "categories": [],
  "total_user_spend": "₹0.00",
  "recent_expenses": [],
  "recent_settlements": []
}
```

- **Prompt Guardrails (`SYSTEM_PROMPT`):** Instructs the model to answer concisely using exact INR (`₹`) figures and names from `VERIFIED_LEDGER_JSON`, never invent numbers, never expose fields outside `VERIFIED_LEDGER_JSON`, and clearly state it is read-only (cannot create/edit/delete expenses).
- **Private Data Isolation:** Queries filter solely through `group_members` for the signed-in `user_id`; email addresses and password hashes are omitted from `VERIFIED_LEDGER_JSON`.

---

## 4. Conversation State, Error Handling & Key Redaction

- **Session Chat History:**
  - Stored in the signed Flask session (`session["ai_chat_history"]`) bound to `session["ai_chat_user_id"]` so switching accounts resets history cleanly.
  - Each `generate_ai_chat_reply()` call sends the last **10** historical turns plus the new question; [app.py](../app.py) keeps the most recent **16** entries in the cookie.
- **UI Data Separation:** [ai_assistant.html](../templates/ai_assistant.html) clearly separates **Verified SQLite Data** cards (`pill-db`) from **AI Commentary** (`pill-ai`) and chat responses.
- **Error Handling & Redaction (`_extract_provider_error()`):**
  - Missing configuration returns HTTP `503` without pretending AI responses work.
  - Empty provider responses (e.g., `candidates` containing no text parts) return HTTP `502` (`"The AI provider returned an empty response. Please try again."`).
  - Upstream `HTTPError` responses extract `.error.message` / `.message`, redact any literal `GEMINI_API_KEY` or `OPENAI_API_KEY`, apply regex scrubbing (`AIza[0-9A-Za-z\-_]{10,}` and `sk-[0-9A-Za-z\-_]{10,}`), collapse whitespace, truncate to 220 characters, and return HTTP `502`.
  - Network/JSON errors (`URLError`, `TimeoutError`, `JSONDecodeError`, `ValueError`) return HTTP `502` with a safe generic network error message.
