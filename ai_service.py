"""Server-side AI integration and verified SQLite financial context builder."""

import json
import os
import re
import urllib.error
import urllib.request
from datetime import date

from finance import calculate_group_balances, format_cents

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


def normalize_model_name(model_name):
    """Strip whitespace and any accidental leading 'models/' prefix."""
    cleaned = (model_name or "").strip()
    if cleaned.lower().startswith("models/"):
        cleaned = cleaned[len("models/") :].strip()
    return cleaned

SYSTEM_PROMPT = (
    "You are SplitWise AI, a helpful, concise, read-only financial assistant for an expense-sharing app. "
    "Answer the user's question strictly using the VERIFIED_LEDGER_JSON provided below for the signed-in user. "
    "Rules:\n"
    "1. Never invent, guess, or alter numbers. Quote exact INR (₹) figures and names from VERIFIED_LEDGER_JSON.\n"
    "2. Never expose private fields that are not in VERIFIED_LEDGER_JSON.\n"
    "3. You cannot create, edit, or delete expenses—if asked to modify data, explain how to use the group page.\n"
    "4. Clearly separate factual numbers from your brief commentary or suggestions.\n"
    "5. Keep replies clear, structured, and concise."
)


def get_ai_config_status():
    """Inspect environment variables to check whether an AI provider is configured.

    Never returns raw API key values.
    """
    provider_pref = os.environ.get("AI_PROVIDER", "").strip().lower()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    model_override = os.environ.get("AI_MODEL", "").strip()

    if provider_pref and provider_pref not in ("gemini", "openai"):
        return {
            "configured": False,
            "provider": None,
            "model": None,
            "missing_message": (
                f"Unsupported AI_PROVIDER '{provider_pref}'. Set AI_PROVIDER to 'gemini' or 'openai' "
                "and provide GEMINI_API_KEY or OPENAI_API_KEY."
            ),
        }

    selected_provider = None
    if provider_pref == "gemini":
        if gemini_key:
            selected_provider = "gemini"
        else:
            return {
                "configured": False,
                "provider": None,
                "model": None,
                "missing_message": "AI_PROVIDER is set to 'gemini', but GEMINI_API_KEY is missing.",
            }
    elif provider_pref == "openai":
        if openai_key:
            selected_provider = "openai"
        else:
            return {
                "configured": False,
                "provider": None,
                "model": None,
                "missing_message": "AI_PROVIDER is set to 'openai', but OPENAI_API_KEY is missing.",
            }
    else:
        if gemini_key:
            selected_provider = "gemini"
        elif openai_key:
            selected_provider = "openai"

    if selected_provider is None:
        return {
            "configured": False,
            "provider": None,
            "model": None,
            "missing_message": (
                "No AI API key is configured. Set GEMINI_API_KEY (or OPENAI_API_KEY) in your "
                "environment variables or a local .env file to enable live AI responses."
            ),
        }

    default_model = (
        DEFAULT_GEMINI_MODEL if selected_provider == "gemini" else DEFAULT_OPENAI_MODEL
    )
    resolved_model = normalize_model_name(model_override) or default_model
    return {
        "configured": True,
        "provider": selected_provider,
        "provider_label": "Google Gemini" if selected_provider == "gemini" else "OpenAI",
        "model": resolved_model,
        "missing_message": "",
    }


def build_user_ai_context(db, user_id, today=None):
    """Build a strictly user-scoped, read-only financial summary from SQLite."""
    ref_date = today or date.today()
    current_month = ref_date.strftime("%Y-%m")
    month_label = ref_date.strftime("%B %Y")

    user_row = db.execute(
        "SELECT id, name FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    user_name = user_row["name"] if user_row else "User"

    group_rows = db.execute(
        """
        SELECT
            grp.id,
            grp.name,
            gm_self.role AS user_role,
            (
                SELECT COUNT(*)
                FROM group_members gm_all
                WHERE gm_all.group_id = grp.id
            ) AS member_count
        FROM groups grp
        INNER JOIN group_members gm_self
            ON gm_self.group_id = grp.id AND gm_self.user_id = ?
        ORDER BY grp.created_at DESC, grp.id DESC
        """,
        (user_id,),
    ).fetchall()

    groups_summary = []
    who_owes_me = []
    whom_i_owe = []
    all_transfers = []
    you_are_owed_cents = 0
    you_owe_cents = 0

    for grp in group_rows:
        members = db.execute(
            """
            SELECT u.id, u.name
            FROM group_members gm
            INNER JOIN users u ON u.id = gm.user_id
            WHERE gm.group_id = ?
            """,
            (grp["id"],),
        ).fetchall()
        member_dicts = [
            {"id": m["id"], "name": m["name"], "is_current_user": m["id"] == user_id}
            for m in members
        ]

        expense_rows = db.execute(
            """
            SELECT id, paid_by, amount_cents
            FROM expenses
            WHERE group_id = ?
            """,
            (grp["id"],),
        ).fetchall()

        split_rows = db.execute(
            """
            SELECT es.user_id, es.share_cents
            FROM expense_splits es
            INNER JOIN expenses e ON e.id = es.expense_id
            WHERE e.group_id = ?
            """,
            (grp["id"],),
        ).fetchall()

        settlement_rows = db.execute(
            """
            SELECT payer_id, receiver_id, amount_cents, status
            FROM settlements
            WHERE group_id = ? AND status = 'paid'
            """,
            (grp["id"],),
        ).fetchall()

        balances = calculate_group_balances(
            member_dicts, expense_rows, split_rows, settlements=settlement_rows
        )
        net_cents = balances["net_cents"].get(user_id, 0)

        if net_cents > 0:
            you_are_owed_cents += net_cents
        elif net_cents < 0:
            you_owe_cents += abs(net_cents)

        user_share_in_group_cents = sum(
            s["share_cents"] for s in split_rows if s["user_id"] == user_id
        )

        for t in balances["transfers"]:
            transfer_entry = {
                "group": grp["name"],
                "from_name": t["from_name"],
                "to_name": t["to_name"],
                "amount": t["amount"],
                "amount_cents": t["amount_cents"],
            }
            all_transfers.append(transfer_entry)
            if t["to_id"] == user_id:
                who_owes_me.append(
                    {
                        "name": t["from_name"],
                        "group": grp["name"],
                        "amount": t["amount"],
                        "amount_cents": t["amount_cents"],
                    }
                )
            elif t["from_id"] == user_id:
                whom_i_owe.append(
                    {
                        "name": t["to_name"],
                        "group": grp["name"],
                        "amount": t["amount"],
                        "amount_cents": t["amount_cents"],
                    }
                )

        groups_summary.append(
            {
                "id": grp["id"],
                "name": grp["name"],
                "member_count": grp["member_count"],
                "expenses_count": len(expense_rows),
                "total_group_spend_cents": balances["total_spend_cents"],
                "total_group_spend": balances["total_spend"],
                "your_share_total": format_cents(user_share_in_group_cents),
                "your_net_cents": net_cents,
                "your_net_balance": (
                    format_cents(net_cents, show_plus=True) if net_cents != 0 else format_cents(0)
                ),
            }
        )

    net_balance_cents = you_are_owed_cents - you_owe_cents
    highest_expense_group = None
    non_zero_groups = [g for g in groups_summary if g["total_group_spend_cents"] > 0]
    if non_zero_groups:
        highest_expense_group = max(
            non_zero_groups, key=lambda g: g["total_group_spend_cents"]
        )

    # Monthly summary for current calendar month
    month_rows = db.execute(
        """
        SELECT
            e.id,
            e.paid_by,
            e.amount_cents,
            COALESCE(es_user.share_cents, 0) AS user_share_cents
        FROM expenses e
        INNER JOIN group_members gm
            ON gm.group_id = e.group_id AND gm.user_id = ?
        LEFT JOIN expense_splits es_user
            ON es_user.expense_id = e.id AND es_user.user_id = ?
        WHERE substr(e.expense_date, 1, 7) = ?
        """,
        (user_id, user_id, current_month),
    ).fetchall()

    month_user_share_cents = sum(r["user_share_cents"] for r in month_rows)
    month_user_paid_cents = sum(
        r["amount_cents"] for r in month_rows if r["paid_by"] == user_id
    )
    month_group_volume_cents = sum(r["amount_cents"] for r in month_rows)

    # Multi-month spending trend (up to last 6 active months)
    monthly_trend_rows = db.execute(
        """
        SELECT
            substr(e.expense_date, 1, 7) AS ym,
            COUNT(e.id) AS expense_count,
            SUM(e.amount_cents) AS group_volume_cents,
            SUM(COALESCE(es_user.share_cents, 0)) AS user_share_cents
        FROM expenses e
        INNER JOIN group_members gm
            ON gm.group_id = e.group_id AND gm.user_id = ?
        LEFT JOIN expense_splits es_user
            ON es_user.expense_id = e.id AND es_user.user_id = ?
        GROUP BY ym
        ORDER BY ym DESC
        LIMIT 6
        """,
        (user_id, user_id),
    ).fetchall()

    monthly_trend = [
        {
            "month": row["ym"],
            "expense_count": row["expense_count"],
            "group_volume": format_cents(row["group_volume_cents"]),
            "user_share": format_cents(row["user_share_cents"]),
        }
        for row in reversed(monthly_trend_rows)
    ]

    # Category breakdown for user's split shares
    cat_rows = db.execute(
        """
        SELECT
            e.category,
            COUNT(e.id) AS expense_count,
            SUM(es.share_cents) AS total_cents
        FROM expense_splits es
        INNER JOIN expenses e ON e.id = es.expense_id
        INNER JOIN group_members gm ON gm.group_id = e.group_id AND gm.user_id = ?
        WHERE es.user_id = ? AND es.share_cents > 0
        GROUP BY e.category
        ORDER BY total_cents DESC
        """,
        (user_id, user_id),
    ).fetchall()

    total_user_share_cents = sum(r["total_cents"] for r in cat_rows)
    categories = [
        {
            "category": r["category"],
            "expense_count": r["expense_count"],
            "cents": r["total_cents"],
            "amount": format_cents(r["total_cents"]),
            "percent": (
                round((r["total_cents"] / total_user_share_cents) * 100, 1)
                if total_user_share_cents > 0
                else 0.0
            ),
        }
        for r in cat_rows
    ]

    # Recent 10 expenses across user's groups
    recent_rows = db.execute(
        """
        SELECT
            e.expense_date,
            e.title,
            e.category,
            e.split_type,
            e.amount_cents,
            e.paid_by,
            payer.name AS payer_name,
            grp.name AS group_name,
            COALESCE(es_user.share_cents, 0) AS user_share_cents
        FROM expenses e
        INNER JOIN group_members gm
            ON gm.group_id = e.group_id AND gm.user_id = ?
        INNER JOIN groups grp
            ON grp.id = e.group_id
        INNER JOIN users payer
            ON payer.id = e.paid_by
        LEFT JOIN expense_splits es_user
            ON es_user.expense_id = e.id AND es_user.user_id = ?
        ORDER BY e.expense_date DESC, e.id DESC
        LIMIT 10
        """,
        (user_id, user_id),
    ).fetchall()

    recent_expenses = [
        {
            "date": r["expense_date"],
            "title": r["title"],
            "group": r["group_name"],
            "category": r["category"],
            "split_type": r["split_type"].capitalize(),
            "payer": "You" if r["paid_by"] == user_id else r["payer_name"],
            "total_amount": format_cents(r["amount_cents"]),
            "your_share": format_cents(r["user_share_cents"]),
        }
        for r in recent_rows
    ]

    settlement_history_rows = db.execute(
        """
        SELECT
            s.settlement_date,
            s.amount_cents,
            s.payment_method,
            s.status,
            s.payer_id,
            s.receiver_id,
            payer.name AS payer_name,
            receiver.name AS receiver_name,
            grp.name AS group_name
        FROM settlements s
        INNER JOIN group_members gm
            ON gm.group_id = s.group_id AND gm.user_id = ?
        INNER JOIN groups grp ON grp.id = s.group_id
        INNER JOIN users payer ON payer.id = s.payer_id
        INNER JOIN users receiver ON receiver.id = s.receiver_id
        ORDER BY s.settlement_date DESC, s.id DESC
        LIMIT 10
        """,
        (user_id,),
    ).fetchall()

    recent_settlements = [
        {
            "date": s["settlement_date"],
            "group": s["group_name"],
            "payer": "You" if s["payer_id"] == user_id else s["payer_name"],
            "receiver": "You" if s["receiver_id"] == user_id else s["receiver_name"],
            "amount": format_cents(s["amount_cents"]),
            "method": s["payment_method"],
            "status": s["status"],
        }
        for s in settlement_history_rows
    ]

    return {
        "currency": "INR",
        "currency_symbol": "₹",
        "user_name": user_name,
        "current_month": current_month,
        "month_label": month_label,
        "monthly_summary": {
            "expense_count": len(month_rows),
            "user_share": format_cents(month_user_share_cents),
            "user_paid": format_cents(month_user_paid_cents),
            "group_volume": format_cents(month_group_volume_cents),
        },
        "monthly_trend": monthly_trend,
        "balances": {
            "net_cents": net_balance_cents,
            "net_balance": (
                format_cents(net_balance_cents, show_plus=True)
                if net_balance_cents != 0
                else format_cents(0)
            ),
            "you_are_owed": format_cents(you_are_owed_cents),
            "you_owe": format_cents(you_owe_cents),
            "who_owes_me": who_owes_me,
            "whom_i_owe": whom_i_owe,
            "all_transfers": all_transfers,
        },
        "groups": groups_summary,
        "highest_expense_group": highest_expense_group,
        "categories": categories,
        "total_user_spend": format_cents(total_user_share_cents),
        "recent_expenses": recent_expenses,
        "recent_settlements": recent_settlements,
    }


def _default_post_json(url, headers, payload, timeout=25):
    """Send an HTTP POST JSON request via standard library urllib."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw)


def _extract_provider_error(exc, secrets_to_redact=()):
    """Safely read and sanitize an HTTPError JSON/text message without leaking keys."""
    detail = ""
    try:
        raw_bytes = exc.read()
        if raw_bytes:
            raw_text = raw_bytes.decode("utf-8", errors="replace").strip()
            try:
                parsed = json.loads(raw_text)
                err_obj = parsed.get("error") if isinstance(parsed, dict) else None
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = str(err_obj["message"]).strip()
                elif isinstance(parsed, dict) and parsed.get("message"):
                    detail = str(parsed["message"]).strip()
            except (json.JSONDecodeError, TypeError, AttributeError):
                detail = raw_text
    except Exception:
        detail = ""

    for secret in secrets_to_redact:
        if secret and secret in detail:
            detail = detail.replace(secret, "[REDACTED]")

    # Defense-in-depth redaction for common provider key formats
    detail = re.sub(r"AIza[0-9A-Za-z\-_]{10,}", "[REDACTED]", detail)
    detail = re.sub(r"sk-[0-9A-Za-z\-_]{10,}", "[REDACTED]", detail)

    detail = " ".join(detail.split())
    if len(detail) > 220:
        detail = detail[:217] + "..."
    return detail


def _call_ai_provider(messages, system_instruction, request_fn=None):
    """Call the configured AI provider (Gemini or OpenAI) on the server side."""
    status = get_ai_config_status()
    if not status["configured"]:
        return {"ok": False, "status_code": 503, "error": status["missing_message"], "configured": False}

    post_json = request_fn or _default_post_json
    provider = status["provider"]
    model = status["model"]

    try:
        if provider == "gemini":
            api_key = os.environ.get("GEMINI_API_KEY", "").strip()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }
            contents = [
                {
                    "role": "model" if msg["role"] == "assistant" else "user",
                    "parts": [{"text": msg["content"]}],
                }
                for msg in messages
            ]
            payload = {
                "system_instruction": {"parts": [{"text": system_instruction}]},
                "contents": contents,
                "generationConfig": {"temperature": 0.3, "maxOutputTokens": 650},
            }
            data = post_json(url, headers, payload)
            candidates = data.get("candidates") or []
            parts = (
                candidates[0].get("content", {}).get("parts", [])
                if candidates
                else []
            )
            reply_text = "".join(p.get("text", "") for p in parts).strip()
        else:
            api_key = os.environ.get("OPENAI_API_KEY", "").strip()
            url = "https://api.openai.com/v1/chat/completions"
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            }
            openai_messages = [{"role": "system", "content": system_instruction}]
            for msg in messages:
                role = "assistant" if msg["role"] == "assistant" else "user"
                openai_messages.append({"role": role, "content": msg["content"]})

            payload = {
                "model": model,
                "messages": openai_messages,
                "temperature": 0.3,
                "max_tokens": 650,
            }
            data = post_json(url, headers, payload)
            choices = data.get("choices") or []
            reply_text = (
                choices[0].get("message", {}).get("content", "").strip()
                if choices
                else ""
            )

        if not reply_text:
            return {
                "ok": False,
                "status_code": 502,
                "configured": True,
                "error": "The AI provider returned an empty response. Please try again.",
            }

        return {
            "ok": True,
            "configured": True,
            "provider": provider,
            "provider_label": status["provider_label"],
            "model": model,
            "text": reply_text,
        }

    except urllib.error.HTTPError as exc:
        secrets = (
            os.environ.get("GEMINI_API_KEY", "").strip(),
            os.environ.get("OPENAI_API_KEY", "").strip(),
        )
        detail = _extract_provider_error(exc, secrets_to_redact=secrets)

        if exc.code in (401, 403):
            msg = "AI provider authentication failed. Check that your API key is valid."
            if detail:
                msg = f"{msg} ({detail})"
        elif exc.code == 429:
            msg = "AI provider rate limit reached. Please wait a moment and try again."
            if detail:
                msg = f"{msg} ({detail})"
        elif exc.code == 404:
            msg = (
                f"AI provider returned HTTP 404: {detail}"
                if detail
                else "AI provider returned HTTP 404 (model or endpoint not found). Check AI_MODEL."
            )
        else:
            msg = (
                f"AI provider returned HTTP {exc.code}: {detail}"
                if detail
                else f"AI provider returned HTTP {exc.code}. Please try again shortly."
            )
        return {"ok": False, "status_code": 502, "configured": True, "error": msg}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return {
            "ok": False,
            "status_code": 502,
            "configured": True,
            "error": "Could not reach the AI provider. Check your network connection and try again.",
        }


def generate_ai_chat_reply(question, history, user_context, request_fn=None):
    """Send the user's question and verified ledger context to the AI provider."""
    context_json = json.dumps(user_context, separators=(",", ":"))
    system_instruction = f"{SYSTEM_PROMPT}\n\nVERIFIED_LEDGER_JSON={context_json}"

    trimmed_history = []
    for item in (history or [])[-10:]:
        role = item.get("role")
        content = str(item.get("content", "")).strip()
        if role in ("user", "assistant") and content:
            trimmed_history.append({"role": role, "content": content})

    trimmed_history.append({"role": "user", "content": question.strip()})
    return _call_ai_provider(trimmed_history, system_instruction, request_fn=request_fn)


def generate_ai_smart_commentary(user_context, request_fn=None):
    """Generate concise AI-authored commentary from the user's verified SQLite context."""
    context_json = json.dumps(user_context, separators=(",", ":"))
    system_instruction = f"{SYSTEM_PROMPT}\n\nVERIFIED_LEDGER_JSON={context_json}"
    prompt = (
        "Provide 3 brief bullet-point observations about the user's verified ledger: "
        "(1) monthly spending summary, (2) group-wise comparison, and (3) practical settlement or budgeting tip. "
        "Quote exact figures from VERIFIED_LEDGER_JSON and keep it under 120 words."
    )
    return _call_ai_provider(
        [{"role": "user", "content": prompt}],
        system_instruction,
        request_fn=request_fn,
    )
