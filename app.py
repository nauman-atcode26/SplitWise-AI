"""Main Flask application entry point for SplitWise AI."""

import hmac
import os
import re
import secrets
import uuid
from datetime import date, datetime
from functools import wraps
from urllib.parse import urlparse
from flask import (
    Flask,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from ai_service import (
    build_user_ai_context,
    generate_ai_chat_reply,
    generate_ai_smart_commentary,
    get_ai_config_status,
)
from analytics_service import build_analytics_dashboard_data, resolve_date_range
from config import Config
from database import (
    DB_INTEGRITY_ERRORS,
    begin_group_write_lock,
    get_db_connection,
    init_db,
    insert_and_get_id,
)
from finance import (
    CURRENCY_CODE,
    CURRENCY_SYMBOL,
    EXPENSE_CATEGORIES,
    SETTLEMENT_METHODS,
    calculate_equal_splits,
    calculate_group_balances,
    format_cents,
    parse_amount_to_cents,
    validate_custom_splits,
    validate_settlement_against_balances,
)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_REGEX = re.compile(r"^[+\d\s().-]{6,25}$")


def get_user_initials(name):
    """Return 1 or 2 uppercase initials from a user's full name."""
    parts = [part for part in (name or "").strip().split() if part]
    if not parts:
        return "U"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def is_safe_next_url(target):
    """Allow only local relative paths for post-login redirects."""
    return bool(target) and target.startswith("/") and not target.startswith("//")


def get_csrf_token():
    """Return the per-session CSRF token, creating one lazily if needed."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def get_safe_referrer(fallback_url):
    """Return a safe relative path from Referer only if it matches the request host."""
    ref = request.referrer
    if not ref:
        return fallback_url
    parsed = urlparse(ref)
    if parsed.netloc and parsed.netloc != request.host:
        return fallback_url
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return path if is_safe_next_url(path) else fallback_url


def get_db():
    """Return a per-request database connection (SQLite or PostgreSQL)."""
    if "db" not in g:
        g.db = get_db_connection()
    return g.db


def get_group_for_member(db, group_id, user_id):
    """Return group details if the user is a member, otherwise None."""
    return db.execute(
        """
        SELECT
            grp.id,
            grp.name,
            grp.description,
            grp.created_by,
            grp.created_at,
            creator.name AS creator_name,
            gm_self.role AS user_role
        FROM groups grp
        INNER JOIN group_members gm_self
            ON gm_self.group_id = grp.id AND gm_self.user_id = ?
        INNER JOIN users creator
            ON creator.id = grp.created_by
        WHERE grp.id = ?
        """,
        (user_id, group_id),
    ).fetchone()


def get_group_members_list(db, group_id, current_user_id):
    """Return formatted members of a group ordered with admins first."""
    rows = db.execute(
        """
        SELECT u.id, u.name, u.email, gm.role, gm.joined_at
        FROM group_members gm
        INNER JOIN users u ON u.id = gm.user_id
        WHERE gm.group_id = ?
        ORDER BY CASE WHEN gm.role = 'admin' THEN 0 ELSE 1 END, gm.joined_at ASC
        """,
        (group_id,),
    ).fetchall()

    return [
        {
            "id": m["id"],
            "name": m["name"],
            "email": m["email"],
            "role": m["role"],
            "initials": get_user_initials(m["name"]),
            "is_current_user": m["id"] == current_user_id,
        }
        for m in rows
    ]


def get_group_financials(db, group_id, members, current_user_id, group_role):
    """Load expenses & splits for one group and compute balances and transfers."""
    expense_rows = db.execute(
        """
        SELECT
            e.id,
            e.group_id,
            e.paid_by,
            e.created_by,
            e.title,
            e.amount_cents,
            e.expense_date,
            e.category,
            e.split_type,
            e.created_at,
            payer.name AS payer_name
        FROM expenses e
        INNER JOIN users payer ON payer.id = e.paid_by
        WHERE e.group_id = ?
        ORDER BY e.expense_date DESC, e.id DESC
        """,
        (group_id,),
    ).fetchall()

    split_rows = db.execute(
        """
        SELECT
            es.expense_id,
            es.user_id,
            es.share_cents,
            u.name AS user_name
        FROM expense_splits es
        INNER JOIN expenses e ON e.id = es.expense_id
        INNER JOIN users u ON u.id = es.user_id
        WHERE e.group_id = ?
        ORDER BY u.name ASC
        """,
        (group_id,),
    ).fetchall()

    settlement_rows = db.execute(
        """
        SELECT
            s.id,
            s.group_id,
            s.payer_id,
            s.receiver_id,
            s.created_by,
            s.amount_cents,
            s.settlement_date,
            s.payment_method,
            s.note,
            s.status,
            s.paid_at,
            s.created_at,
            payer.name AS payer_name,
            receiver.name AS receiver_name
        FROM settlements s
        INNER JOIN users payer ON payer.id = s.payer_id
        INNER JOIN users receiver ON receiver.id = s.receiver_id
        WHERE s.group_id = ?
        ORDER BY s.settlement_date DESC, s.id DESC
        """,
        (group_id,),
    ).fetchall()

    balances = calculate_group_balances(
        members, expense_rows, split_rows, settlements=settlement_rows
    )

    formatted_settlements = [
        {
            "id": s["id"],
            "group_id": s["group_id"],
            "payer_id": s["payer_id"],
            "receiver_id": s["receiver_id"],
            "payer_name": "You" if s["payer_id"] == current_user_id else s["payer_name"],
            "receiver_name": "You" if s["receiver_id"] == current_user_id else s["receiver_name"],
            "amount_cents": s["amount_cents"],
            "amount": format_cents(s["amount_cents"]),
            "date": s["settlement_date"],
            "payment_method": s["payment_method"],
            "note": s["note"],
            "status": s["status"],
            "can_mark_paid": (
                s["status"] == "pending"
                and (
                    current_user_id in (s["payer_id"], s["receiver_id"])
                    or group_role == "admin"
                )
            ),
            "can_delete": (s["created_by"] == current_user_id or group_role == "admin"),
        }
        for s in settlement_rows
    ]
    balances["settlements"] = formatted_settlements

    splits_by_expense = {}
    for s in split_rows:
        splits_by_expense.setdefault(s["expense_id"], []).append(
            {
                "user_id": s["user_id"],
                "name": "You" if s["user_id"] == current_user_id else s["user_name"],
                "share_cents": s["share_cents"],
                "share": format_cents(s["share_cents"]),
            }
        )

    formatted_expenses = []
    for e in expense_rows:
        exp_splits = splits_by_expense.get(e["id"], [])
        user_share_cents = next(
            (s["share_cents"] for s in exp_splits if s["user_id"] == current_user_id),
            0,
        )
        paid_by_user = e["paid_by"] == current_user_id

        if paid_by_user:
            impact_cents = e["amount_cents"] - user_share_cents
            direction = "lent" if impact_cents > 0 else "settled"
        elif user_share_cents > 0:
            impact_cents = -user_share_cents
            direction = "borrowed"
        else:
            impact_cents = 0
            direction = "settled"

        formatted_expenses.append(
            {
                "id": e["id"],
                "title": e["title"],
                "amount_cents": e["amount_cents"],
                "amount": format_cents(e["amount_cents"]),
                "date": e["expense_date"],
                "category": e["category"],
                "split_type": e["split_type"].capitalize(),
                "paid_by": e["paid_by"],
                "payer_name": "You" if paid_by_user else e["payer_name"],
                "can_delete": (e["created_by"] == current_user_id or group_role == "admin"),
                "splits": exp_splits,
                "direction": direction,
                "impact": format_cents(impact_cents, show_plus=True),
            }
        )

    user_net_cents = balances["net_cents"].get(current_user_id, 0)
    balances["user_net_cents"] = user_net_cents
    balances["user_net_formatted"] = format_cents(user_net_cents, show_plus=True)
    balances["user_net_status"] = (
        "owed" if user_net_cents > 0 else ("owe" if user_net_cents < 0 else "settled")
    )
    return balances, formatted_expenses


def get_user_groups(db, user_id):
    """Fetch all groups the given user belongs to, along with real balances."""
    rows = db.execute(
        """
        SELECT
            grp.id,
            grp.name,
            grp.description,
            grp.created_at,
            gm_self.role AS user_role,
            (
                SELECT COUNT(*)
                FROM group_members gm_all
                WHERE gm_all.group_id = grp.id
            ) AS member_count
        FROM groups grp
        INNER JOIN group_members gm_self
            ON gm_self.group_id = grp.id
        WHERE gm_self.user_id = ?
        ORDER BY grp.created_at DESC, grp.id DESC
        """,
        (user_id,),
    ).fetchall()

    groups_list = []
    max_abs_balance = 0

    for row in rows:
        members = get_group_members_list(db, row["id"], user_id)
        balances, _ = get_group_financials(db, row["id"], members, user_id, row["user_role"])
        net_cents = balances["user_net_cents"]
        max_abs_balance = max(max_abs_balance, abs(net_cents))

        groups_list.append(
            {
                "id": row["id"],
                "name": row["name"],
                "description": row["description"],
                "created_at": row["created_at"],
                "role": row["user_role"],
                "members": row["member_count"],
                "net_cents": net_cents,
                "balance": format_cents(net_cents, show_plus=True) if net_cents != 0 else format_cents(0),
                "status": balances["user_net_status"],
                "progress": 0,
            }
        )

    if max_abs_balance > 0:
        for grp in groups_list:
            grp["progress"] = int(round((abs(grp["net_cents"]) / max_abs_balance) * 100))

    return groups_list


def get_recent_user_expenses(db, user_id, limit=8, start_date=None, end_date=None):
    """Return expenses across all groups the user belongs to (ordered newest first)."""
    where_clauses = []
    params = [user_id, user_id]
    if start_date:
        where_clauses.append("e.expense_date >= ?")
        params.append(start_date)
    if end_date:
        where_clauses.append("e.expense_date <= ?")
        params.append(end_date)

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    limit_clause = "LIMIT ?" if limit is not None else ""
    if limit is not None:
        params.append(limit)

    rows = db.execute(
        f"""
        SELECT
            e.id,
            e.group_id,
            e.title,
            e.amount_cents,
            e.expense_date,
            e.category,
            e.split_type,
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
        {where_sql}
        ORDER BY e.expense_date DESC, e.id DESC
        {limit_clause}
        """,
        params,
    ).fetchall()

    recent = []
    for row in rows:
        paid_by_user = row["paid_by"] == user_id
        user_share = row["user_share_cents"]

        if paid_by_user:
            impact_cents = row["amount_cents"] - user_share
            direction = "lent" if impact_cents > 0 else "settled"
        elif user_share > 0:
            impact_cents = -user_share
            direction = "borrowed"
        else:
            impact_cents = 0
            direction = "settled"

        recent.append(
            {
                "id": row["id"],
                "group_id": row["group_id"],
                "title": row["title"],
                "group": row["group_name"],
                "payer": "You" if paid_by_user else row["payer_name"],
                "date": row["expense_date"],
                "category": row["category"],
                "split_type": row["split_type"].capitalize(),
                "amount": format_cents(row["amount_cents"]),
                "amount_cents": row["amount_cents"],
                "share": format_cents(impact_cents, show_plus=True) if impact_cents != 0 else format_cents(0),
                "direction": direction,
            }
        )
    return recent


def get_user_settlements(db, user_id, limit=50):
    """Return settlement history across all groups the user belongs to."""
    rows = db.execute(
        """
        SELECT
            s.id,
            s.group_id,
            s.payer_id,
            s.receiver_id,
            s.created_by,
            s.amount_cents,
            s.settlement_date,
            s.payment_method,
            s.note,
            s.status,
            grp.name AS group_name,
            gm.role AS user_role,
            payer.name AS payer_name,
            receiver.name AS receiver_name
        FROM settlements s
        INNER JOIN group_members gm
            ON gm.group_id = s.group_id AND gm.user_id = ?
        INNER JOIN groups grp ON grp.id = s.group_id
        INNER JOIN users payer ON payer.id = s.payer_id
        INNER JOIN users receiver ON receiver.id = s.receiver_id
        ORDER BY s.settlement_date DESC, s.id DESC
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()

    return [
        {
            "id": r["id"],
            "group_id": r["group_id"],
            "group_name": r["group_name"],
            "payer_name": "You" if r["payer_id"] == user_id else r["payer_name"],
            "receiver_name": "You" if r["receiver_id"] == user_id else r["receiver_name"],
            "amount": format_cents(r["amount_cents"]),
            "date": r["settlement_date"],
            "payment_method": r["payment_method"],
            "note": r["note"],
            "status": r["status"],
            "can_mark_paid": (
                r["status"] == "pending"
                and (
                    user_id in (r["payer_id"], r["receiver_id"])
                    or r["user_role"] == "admin"
                )
            ),
        }
        for r in rows
    ]


def build_ai_insights_summary(db, user_id):
    """Generate real-data financial insights and settlement summaries from SQLite."""
    groups_list = get_user_groups(db, user_id)
    analytics = get_dashboard_analytics(db, user_id)
    all_expenses = get_recent_user_expenses(db, user_id, limit=None)

    you_are_owed_cents = sum(grp["net_cents"] for grp in groups_list if grp["net_cents"] > 0)
    you_owe_cents = sum(abs(grp["net_cents"]) for grp in groups_list if grp["net_cents"] < 0)
    net_cents = you_are_owed_cents - you_owe_cents

    all_transfers = []
    for grp in groups_list:
        members = get_group_members_list(db, grp["id"], user_id)
        balances, _ = get_group_financials(db, grp["id"], members, user_id, grp["role"])
        for t in balances["transfers"]:
            all_transfers.append(
                {
                    "group_id": grp["id"],
                    "group_name": grp["name"],
                    "from_id": t["from_id"],
                    "from_name": t["from_name"],
                    "to_id": t["to_id"],
                    "to_name": t["to_name"],
                    "amount": t["amount"],
                    "amount_cents": t["amount_cents"],
                }
            )

    top_category = analytics["categories"][0] if analytics["categories"] else None
    insights = []

    if not groups_list:
        insights.append(
            {
                "title": "No groups created yet",
                "detail": "Create your first group under My Groups to start tracking shared expenses and balances.",
                "tone": "neutral",
            }
        )
    else:
        if net_cents > 0:
            insights.append(
                {
                    "title": f"Net positive balance: {format_cents(net_cents, show_plus=True)}",
                    "detail": f"Across {len(groups_list)} active group(s), others owe you {format_cents(you_are_owed_cents)} while you owe {format_cents(you_owe_cents)}.",
                    "tone": "positive",
                }
            )
        elif net_cents < 0:
            insights.append(
                {
                    "title": f"Net balance owed: {format_cents(net_cents, show_plus=True)}",
                    "detail": f"You owe {format_cents(you_owe_cents)} and are owed {format_cents(you_are_owed_cents)} across {len(groups_list)} group(s).",
                    "tone": "negative",
                }
            )
        else:
            insights.append(
                {
                    "title": "All balances are settled",
                    "detail": f"Your net balance across {len(groups_list)} active group(s) is {format_cents(0)}.",
                    "tone": "neutral",
                }
            )

    if top_category:
        insights.append(
            {
                "title": f"Top category: {top_category['category']}",
                "detail": f"Your split share in {top_category['category']} is {top_category['amount']} ({top_category['percent']}% of your {analytics['total_user_spend']} total share).",
                "tone": "info",
            }
        )

    if all_transfers:
        insights.append(
            {
                "title": f"{len(all_transfers)} simplified settlement transfer(s) pending",
                "detail": f"Largest suggested transfer: {all_transfers[0]['from_name']} pays {all_transfers[0]['to_name']} {all_transfers[0]['amount']} ({all_transfers[0]['group_name']}).",
                "tone": "positive",
            }
        )

    return {
        "groups": groups_list,
        "analytics": analytics,
        "expenses_count": len(all_expenses),
        "net_balance": format_cents(net_cents, show_plus=True) if net_cents != 0 else format_cents(0),
        "net_cents": net_cents,
        "you_are_owed": format_cents(you_are_owed_cents),
        "you_owe": format_cents(you_owe_cents),
        "top_category": top_category,
        "transfers": all_transfers,
        "insights": insights,
    }


def answer_ai_question(question, summary):
    """Answer a user's question accurately using their real SQLite summary data."""
    q = (question or "").strip().lower()
    if not q:
        return "Ask a question about your balances, groups, spending categories, or pending settlements."

    if any(word in q for word in ("balance", "net", "total", "summary", "status")):
        return (
            f"Your current net balance is {summary['net_balance']} across {len(summary['groups'])} group(s). "
            f"You are owed {summary['you_are_owed']} and you owe {summary['you_owe']}."
        )

    if any(word in q for word in ("owe", "owed", "settle", "settlement", "transfer", "pay")):
        if not summary["transfers"]:
            return "Everyone is settled up right now — there are no pending transfers across your groups."
        lines = [
            f"{t['from_name']} owes {t['to_name']} {t['amount']} ({t['group_name']})"
            for t in summary["transfers"][:5]
        ]
        return "Pending simplified transfers: " + "; ".join(lines) + "."

    if any(word in q for word in ("category", "spend", "spending", "most", "top", "expense")):
        if summary["expenses_count"] == 0:
            return "You do not have any recorded expenses yet. Add an expense inside a group to see spending insights."
        top = summary["top_category"]
        top_text = (
            f"Your top category is {top['category']} at {top['amount']} ({top['percent']}% of your total share)."
            if top
            else "No category shares recorded yet."
        )
        return (
            f"You have {summary['expenses_count']} recorded expense(s) totaling {summary['analytics']['total_group_spend']} in group spend "
            f"(your split share: {summary['analytics']['total_user_spend']}). {top_text}"
        )

    if any(word in q for word in ("group", "groups", "member")):
        if not summary["groups"]:
            return "You do not belong to any groups yet. Visit My Groups to create one."
        grp_summary = "; ".join(
            f"{g_item['name']} ({g_item['members']} member(s), balance {g_item['balance']})"
            for g_item in summary["groups"][:6]
        )
        return f"Your active groups: {grp_summary}."

    return (
        f"Snapshot from your database: Net balance {summary['net_balance']} "
        f"(owed {summary['you_are_owed']}, owe {summary['you_owe']}) across {len(summary['groups'])} group(s) "
        f"and {summary['expenses_count']} expense(s). Try asking about balances, categories, groups, or who owes whom."
    )


def get_dashboard_analytics(db, user_id):
    """Build real SQLite chart datasets for the dashboard (category & daily trend)."""
    chart_colors = [
        "#10b981",  # Emerald
        "#38bdf8",  # Sky
        "#a78bfa",  # Violet
        "#f59e0b",  # Amber
        "#fb7185",  # Rose
        "#2dd4bf",  # Teal
        "#94a3b8",  # Slate
    ]

    # 1. User's personal share across expense categories
    cat_rows = db.execute(
        """
        SELECT
            e.category,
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

    total_user_spend_cents = sum(r["total_cents"] for r in cat_rows)
    category_breakdown = []

    for idx, row in enumerate(cat_rows):
        cents = row["total_cents"]
        pct = round((cents / total_user_spend_cents) * 100, 1) if total_user_spend_cents > 0 else 0
        category_breakdown.append(
            {
                "category": row["category"],
                "cents": cents,
                "amount": format_cents(cents),
                "percent": pct,
                "color": chart_colors[idx % len(chart_colors)],
            }
        )

    # Compute SVG donut stroke-dasharray segments (circumference = 2 * pi * 40 ≈ 251.327)
    circumference = 251.327
    offset = 0.0
    for item in category_breakdown:
        length = (item["percent"] / 100.0) * circumference if total_user_spend_cents > 0 else 0.0
        item["dash_length"] = round(length, 2)
        item["dash_gap"] = round(max(0.0, circumference - length), 2)
        item["dash_offset"] = round(-offset, 2)
        offset += length

    # 2. Group spending trend across the last 7 active expense dates
    trend_rows = db.execute(
        """
        SELECT
            e.expense_date,
            SUM(e.amount_cents) AS total_cents,
            COUNT(e.id) AS expense_count
        FROM expenses e
        INNER JOIN group_members gm ON gm.group_id = e.group_id AND gm.user_id = ?
        GROUP BY e.expense_date
        ORDER BY e.expense_date DESC
        LIMIT 7
        """,
        (user_id,),
    ).fetchall()

    trend_rows = list(reversed(trend_rows))
    max_trend_cents = max((r["total_cents"] for r in trend_rows), default=0)
    spending_trend = []

    for row in trend_rows:
        cents = row["total_cents"]
        height_pct = max(14, int(round((cents / max_trend_cents) * 100))) if max_trend_cents > 0 else 0
        # Format YYYY-MM-DD as MM/DD for compact bar labels
        parts = row["expense_date"].split("-")
        short_label = f"{parts[1]}/{parts[2]}" if len(parts) == 3 else row["expense_date"]
        spending_trend.append(
            {
                "date": row["expense_date"],
                "label": short_label,
                "cents": cents,
                "amount": format_cents(cents),
                "count": row["expense_count"],
                "height_pct": height_pct,
            }
        )

    total_group_spend_row = db.execute(
        """
        SELECT COALESCE(SUM(e.amount_cents), 0) AS total_cents
        FROM expenses e
        INNER JOIN group_members gm ON gm.group_id = e.group_id AND gm.user_id = ?
        """,
        (user_id,),
    ).fetchone()

    return {
        "total_user_spend": format_cents(total_user_spend_cents),
        "total_user_spend_cents": total_user_spend_cents,
        "total_group_spend": format_cents(total_group_spend_row["total_cents"]),
        "categories": category_breakdown,
        "trend": spending_trend,
    }


def login_required(view):
    """Protect routes so only signed-in users can access them."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            wants_json = request.path.startswith("/api/") or (
                request.accept_mimetypes.accept_json
                and not request.accept_mimetypes.accept_html
            )
            if wants_json:
                return (
                    jsonify({"error": "Authentication required. Please sign in again."}),
                    401,
                )
            flash("Please sign in to access SplitWise AI.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def get_user_profile_stats(db, user_id):
    """Fetch summary activity metrics for the signed-in user's profile page."""
    groups_row = db.execute(
        "SELECT COUNT(*) AS cnt FROM group_members WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    expenses_row = db.execute(
        """
        SELECT COUNT(*) AS cnt, COALESCE(SUM(amount_cents), 0) AS total_cents
        FROM expenses
        WHERE paid_by = ?
        """,
        (user_id,),
    ).fetchone()
    settlements_row = db.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM settlements
        WHERE status = 'paid' AND (payer_id = ? OR receiver_id = ?)
        """,
        (user_id, user_id),
    ).fetchone()

    return {
        "groups_count": groups_row["cnt"] if groups_row else 0,
        "expenses_paid_count": expenses_row["cnt"] if expenses_row else 0,
        "expenses_total_paid": format_cents(expenses_row["total_cents"] if expenses_row else 0),
        "settlements_count": settlements_row["cnt"] if settlements_row else 0,
    }


def create_app():
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(Config)
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=1,
        x_proto=1,
        x_host=1,
        x_prefix=1,
    )

    # Create database tables & run idempotent migrations if needed
    init_db()

    @app.teardown_appcontext
    def close_db(exception=None):
        """Roll back on unhandled errors and close the database connection."""
        db = g.pop("db", None)
        if db is not None:
            if exception is not None:
                try:
                    db.rollback()
                except Exception:
                    pass
            db.close()

    @app.before_request
    def load_logged_in_user():
        """Load the current user from the session cookie before every request."""
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
            return

        db = get_db()
        user = db.execute(
            """
            SELECT id, name, email, phone, bio, created_at, last_login_at, updated_at, session_version
            FROM users
            WHERE id = ?
            """,
            (user_id,),
        ).fetchone()

        if user is None:
            session.clear()
            g.user = None
            return

        db_ver = user["session_version"] if user["session_version"] is not None else 1
        token_ver = session.get("session_version")
        if token_ver != db_ver:
            session.clear()
            g.user = None
        else:
            g.user = user

    @app.context_processor
    def inject_user_context():
        """Make current user details and quick group links available in all templates."""
        sidebar_groups = []
        if g.user is not None:
            db = get_db()
            sidebar_groups = db.execute(
                """
                SELECT grp.id, grp.name
                FROM groups grp
                INNER JOIN group_members gm ON gm.group_id = grp.id
                WHERE gm.user_id = ?
                ORDER BY grp.created_at DESC, grp.id DESC
                LIMIT 6
                """,
                (g.user["id"],),
            ).fetchall()

        return {
            "current_user": g.user,
            "user_initials": get_user_initials(g.user["name"]) if g.user else "",
            "sidebar_groups": sidebar_groups,
            "csrf_token": get_csrf_token,
            "currency_code": CURRENCY_CODE,
            "currency_symbol": CURRENCY_SYMBOL,
        }

    @app.before_request
    def verify_csrf_token():
        """Enforce same-session CSRF tokens on state-changing requests."""
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        if app.config.get("TESTING") and not app.config.get("ENFORCE_CSRF_IN_TESTS"):
            return None

        session_token = session.get("csrf_token") or ""
        submitted_token = (
            request.form.get("csrf_token")
            or request.headers.get("X-CSRFToken")
            or ""
        )
        if not session_token or not submitted_token or not hmac.compare_digest(session_token, submitted_token):
            if request.path.startswith("/api/") or (
                request.accept_mimetypes.accept_json
                and not request.accept_mimetypes.accept_html
            ):
                return jsonify({"error": "Invalid or missing CSRF security token."}), 403
            return (
                render_template(
                    "error.html",
                    code=403,
                    title="Security Check Failed",
                    message="Your form session expired or lacked a valid security token. Please go back, refresh the page, and submit again.",
                ),
                403,
            )
        return None

    @app.after_request
    def apply_security_headers(response):
        """Attach defensive browser security headers to every response."""
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.path.startswith("/api/") or g.get("user") is not None:
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # ----------------------------------------------------------------------
    # Authentication Routes
    # ----------------------------------------------------------------------
    @app.route("/register", methods=["GET", "POST"])
    def register():
        """Register a new user account with securely hashed password."""
        if g.user is not None:
            return redirect(url_for("dashboard"))

        next_url = request.args.get("next", "") or request.form.get("next", "")
        if not is_safe_next_url(next_url):
            next_url = ""

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            error = None
            if len(name) < 2 or len(name) > 80:
                error = "Full name must be between 2 and 80 characters."
            elif not EMAIL_REGEX.match(email) or len(email) > 120:
                error = "Please enter a valid email address."
            elif len(password) < 6 or len(password) > 128:
                error = "Password must be between 6 and 128 characters long."
            elif password != confirm_password:
                error = "Passwords do not match."

            if error is None:
                db = get_db()
                existing_user = db.execute(
                    "SELECT id FROM users WHERE LOWER(email) = ?",
                    (email,),
                ).fetchone()

                if existing_user is not None:
                    error = "An account with that email already exists."
                else:
                    password_hash = generate_password_hash(password)
                    try:
                        new_user_id = insert_and_get_id(
                            db,
                            """
                            INSERT INTO users (name, email, password_hash, last_login_at, session_version)
                            VALUES (?, ?, ?, CURRENT_TIMESTAMP, 1)
                            """,
                            (name, email, password_hash),
                        )
                        db.commit()
                    except DB_INTEGRITY_ERRORS:
                        db.rollback()
                        error = "An account with that email already exists."
                    else:
                        session.clear()
                        session["user_id"] = new_user_id
                        session["session_version"] = 1
                        flash(f"Welcome to SplitWise AI, {name}! Your account is ready.", "success")
                        return redirect(next_url or url_for("dashboard"))

            return (
                render_template(
                    "register.html",
                    error=error,
                    name=name,
                    email=email,
                    next_url=next_url,
                ),
                400,
            )

        return render_template("register.html", next_url=next_url)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        """Authenticate an existing user and create a session."""
        if g.user is not None:
            return redirect(url_for("dashboard"))

        next_url = request.args.get("next", "") or request.form.get("next", "")
        if not is_safe_next_url(next_url):
            next_url = ""

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            remember = request.form.get("remember") == "on"

            error = None
            if not email or not password:
                error = "Please enter both your email and password."
            else:
                db = get_db()
                user = db.execute(
                    """
                    SELECT id, name, email, password_hash, session_version
                    FROM users
                    WHERE LOWER(email) = ?
                    """,
                    (email,),
                ).fetchone()

                if user is None or not check_password_hash(user["password_hash"], password):
                    error = "Invalid email or password."
                else:
                    db.execute(
                        "UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (user["id"],),
                    )
                    db.commit()

                    session.clear()
                    session.permanent = remember
                    session["user_id"] = user["id"]
                    session["session_version"] = (
                        user["session_version"] if user["session_version"] is not None else 1
                    )
                    flash(f"Welcome back, {user['name']}!", "success")
                    return redirect(next_url or url_for("dashboard"))

            return (
                render_template(
                    "login.html",
                    error=error,
                    email=email,
                    next_url=next_url,
                    remember=remember,
                ),
                401,
            )

        return render_template("login.html", next_url=next_url)

    @app.route("/logout", methods=["POST"])
    def logout():
        """Sign out the current user by clearing their session."""
        session.clear()
        flash("You have been signed out.", "info")
        return redirect(url_for("login"))

    # ----------------------------------------------------------------------
    # Dashboard Route
    # ----------------------------------------------------------------------
    @app.route("/")
    @login_required
    def dashboard():
        """Render the SplitWise AI dashboard using real SQLite database data."""
        db = get_db()
        groups_list = get_user_groups(db, g.user["id"])
        recent_expenses = get_recent_user_expenses(db, g.user["id"])
        analytics = get_dashboard_analytics(db, g.user["id"])
        insights_summary = build_ai_insights_summary(db, g.user["id"])
        transfers = insights_summary["transfers"]

        you_are_owed_cents = sum(
            grp["net_cents"] for grp in groups_list if grp["net_cents"] > 0
        )
        you_owe_cents = sum(
            abs(grp["net_cents"]) for grp in groups_list if grp["net_cents"] < 0
        )
        total_balance_cents = you_are_owed_cents - you_owe_cents

        summary = {
            "total_balance": (
                format_cents(total_balance_cents, show_plus=True)
                if total_balance_cents != 0
                else format_cents(0)
            ),
            "total_balance_cents": total_balance_cents,
            "total_balance_positive": total_balance_cents >= 0,
            "you_are_owed": format_cents(you_are_owed_cents),
            "you_owe": format_cents(you_owe_cents),
            "active_groups": len(groups_list),
        }

        return render_template(
            "dashboard.html",
            summary=summary,
            groups=groups_list,
            recent_expenses=recent_expenses,
            analytics=analytics,
            transfers=transfers,
        )

    # ----------------------------------------------------------------------
    # Group Management Routes
    # ----------------------------------------------------------------------
    @app.route("/groups", methods=["GET", "POST"])
    @login_required
    def groups():
        """List user groups and handle creating a new expense-sharing group."""
        db = get_db()

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            description = request.form.get("description", "").strip()

            error = None
            if len(name) < 2 or len(name) > 100:
                error = "Group name must be between 2 and 100 characters."
            elif len(description) > 250:
                error = "Description must be 250 characters or fewer."

            if error is None:
                group_id = insert_and_get_id(
                    db,
                    "INSERT INTO groups (name, description, created_by) VALUES (?, ?, ?)",
                    (name, description, g.user["id"]),
                )

                # Automatically add the creator as the group's admin member
                db.execute(
                    "INSERT INTO group_members (group_id, user_id, role) VALUES (?, ?, ?)",
                    (group_id, g.user["id"], "admin"),
                )
                db.commit()

                flash(f"Group '{name}' created! Add members below to start sharing.", "success")
                return redirect(url_for("group_detail", group_id=group_id))

            groups_list = get_user_groups(db, g.user["id"])
            return (
                render_template(
                    "groups.html",
                    groups=groups_list,
                    error=error,
                    form_name=name,
                    form_description=description,
                ),
                400,
            )

        groups_list = get_user_groups(db, g.user["id"])
        return render_template("groups.html", groups=groups_list)

    def render_group_detail_page(
        db,
        group,
        expense_error=None,
        expense_form=None,
        settlement_error=None,
        settlement_form=None,
        status_code=200,
    ):
        """Render the group detail page with members, balances, transfers, settlements, and expenses."""
        members = get_group_members_list(db, group["id"], g.user["id"])
        balances, expenses = get_group_financials(
            db, group["id"], members, g.user["id"], group["user_role"]
        )

        default_form = {
            "title": "",
            "amount": "",
            "expense_date": date.today().isoformat(),
            "category": EXPENSE_CATEGORIES[0],
            "paid_by": g.user["id"],
            "split_type": "equal",
            "participants": [m["id"] for m in members],
            "custom_amounts": {},
        }
        if expense_form:
            default_form.update(expense_form)

        first_transfer = balances["transfers"][0] if balances["transfers"] else None
        other_member = next((m for m in members if m["id"] != g.user["id"]), members[0] if members else None)
        default_settlement_form = {
            "payer_id": first_transfer["from_id"] if first_transfer else g.user["id"],
            "receiver_id": first_transfer["to_id"] if first_transfer else (other_member["id"] if other_member else g.user["id"]),
            "amount": f"{first_transfer['amount_cents'] / 100:.2f}" if first_transfer else "",
            "settlement_date": date.today().isoformat(),
            "payment_method": SETTLEMENT_METHODS[0],
            "status": "paid",
            "note": "",
            "idempotency_key": uuid.uuid4().hex,
        }
        if settlement_form:
            default_settlement_form.update(settlement_form)

        return (
            render_template(
                "group_detail.html",
                group=group,
                members=members,
                balances=balances,
                expenses=expenses,
                settlements=balances["settlements"],
                categories=EXPENSE_CATEGORIES,
                settlement_methods=SETTLEMENT_METHODS,
                expense_error=expense_error,
                expense_form=default_form,
                settlement_error=settlement_error,
                settlement_form=default_settlement_form,
            ),
            status_code,
        )

    @app.route("/groups/<int:group_id>")
    @login_required
    def group_detail(group_id):
        """Show a single group's details, members, balances, and expense history."""
        db = get_db()
        group = get_group_for_member(db, group_id, g.user["id"])
        if group is None:
            flash("Group not found or you do not have access to it.", "error")
            return redirect(url_for("groups"))

        return render_group_detail_page(db, group)

    @app.route("/groups/<int:group_id>/members", methods=["POST"])
    @login_required
    def add_group_member(group_id):
        """Add an existing registered user to a group by email address."""
        db = get_db()
        group = get_group_for_member(db, group_id, g.user["id"])
        if group is None:
            flash("Group not found or you do not have access to it.", "error")
            return redirect(url_for("groups"))

        email = request.form.get("email", "").strip().lower()
        if not EMAIL_REGEX.match(email):
            flash("Please enter a valid email address.", "error")
            return redirect(url_for("group_detail", group_id=group_id))

        target_user = db.execute(
            "SELECT id, name, email FROM users WHERE LOWER(email) = ?",
            (email,),
        ).fetchone()

        if target_user is None:
            flash(
                f"No registered user found with '{email}'. Ask them to create an account first.",
                "error",
            )
            return redirect(url_for("group_detail", group_id=group_id))

        existing_member = db.execute(
            "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
            (group_id, target_user["id"]),
        ).fetchone()

        if existing_member is not None:
            flash(f"{target_user['name']} is already a member of this group.", "warning")
            return redirect(url_for("group_detail", group_id=group_id))

        db.execute(
            "INSERT INTO group_members (group_id, user_id, role) VALUES (?, ?, ?)",
            (group_id, target_user["id"], "member"),
        )
        db.commit()

        flash(f"{target_user['name']} was added to '{group['name']}'.", "success")
        return redirect(url_for("group_detail", group_id=group_id))

    # ----------------------------------------------------------------------
    # Group Expense Routes (Milestone 3)
    # ----------------------------------------------------------------------
    @app.route("/groups/<int:group_id>/expenses", methods=["POST"])
    @login_required
    def add_expense(group_id):
        """Validate and save a new group expense and its member splits."""
        db = get_db()
        group = get_group_for_member(db, group_id, g.user["id"])
        if group is None:
            flash("Group not found or you do not have access to modify its expenses.", "error")
            return redirect(url_for("groups"))

        members = get_group_members_list(db, group_id, g.user["id"])
        valid_member_ids = {m["id"] for m in members}

        title = request.form.get("title", "").strip()
        raw_amount = request.form.get("amount", "").strip()
        raw_date = request.form.get("expense_date", "").strip()
        category = request.form.get("category", "").strip()
        raw_paid_by = request.form.get("paid_by", "").strip()
        split_type = request.form.get("split_type", "equal").strip().lower()
        raw_participants = request.form.getlist("participants")

        # Parse participant IDs cleanly (deduplicated while keeping order)
        participant_ids = []
        seen_ids = set()
        participants_valid = True
        for raw_pid in raw_participants:
            try:
                pid = int(raw_pid)
            except (TypeError, ValueError):
                participants_valid = False
                break
            if pid not in valid_member_ids:
                participants_valid = False
                break
            if pid not in seen_ids:
                seen_ids.add(pid)
                participant_ids.append(pid)

        custom_amounts_raw = {
            m["id"]: request.form.get(f"custom_amount_{m['id']}", "").strip()
            for m in members
        }

        try:
            paid_by_id = int(raw_paid_by)
        except (TypeError, ValueError):
            paid_by_id = None

        preserved_form = {
            "title": title,
            "amount": raw_amount,
            "expense_date": raw_date or date.today().isoformat(),
            "category": category or EXPENSE_CATEGORIES[0],
            "paid_by": paid_by_id if paid_by_id in valid_member_ids else g.user["id"],
            "split_type": split_type if split_type in ("equal", "custom") else "equal",
            "participants": participant_ids,
            "custom_amounts": custom_amounts_raw,
        }

        # Validate inputs step by step
        error = None
        amount_cents = None

        if len(title) < 2 or len(title) > 120:
            error = "Expense title must be between 2 and 120 characters."
        else:
            amount_cents, amount_err = parse_amount_to_cents(raw_amount, allow_zero=False)
            if amount_err:
                error = amount_err

        if error is None:
            try:
                date.fromisoformat(raw_date)
            except ValueError:
                error = "Please choose a valid expense date."

        if error is None and category not in EXPENSE_CATEGORIES:
            error = "Please select a valid expense category."

        if error is None and (paid_by_id is None or paid_by_id not in valid_member_ids):
            error = "The selected payer must be a member of this group."

        if error is None and split_type not in ("equal", "custom"):
            error = "Split type must be either Equal or Custom."

        if error is None and (not participants_valid or not participant_ids):
            error = "Please select at least one valid group member to split this expense with."

        splits = None
        if error is None:
            if split_type == "equal":
                splits = calculate_equal_splits(amount_cents, participant_ids)
            else:
                splits, error = validate_custom_splits(
                    amount_cents, participant_ids, custom_amounts_raw
                )

        if error is not None:
            return render_group_detail_page(
                db,
                group,
                expense_error=error,
                expense_form=preserved_form,
                status_code=400,
            )

        try:
            expense_id = insert_and_get_id(
                db,
                """
                INSERT INTO expenses (
                    group_id, paid_by, created_by, title, amount_cents, expense_date, category, split_type
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    group_id,
                    paid_by_id,
                    g.user["id"],
                    title,
                    amount_cents,
                    raw_date,
                    category,
                    split_type,
                ),
            )

            for uid, share_cents in splits.items():
                db.execute(
                    "INSERT INTO expense_splits (expense_id, user_id, share_cents) VALUES (?, ?, ?)",
                    (expense_id, uid, share_cents),
                )

            db.commit()
        except Exception:
            db.rollback()
            raise
        flash(f"Expense '{title}' ({format_cents(amount_cents)}) added to {group['name']}.", "success")
        return redirect(url_for("group_detail", group_id=group_id))

    @app.route("/groups/<int:group_id>/expenses/<int:expense_id>/delete", methods=["POST"])
    @login_required
    def delete_expense(group_id, expense_id):
        """Delete a group expense (allowed only for the creator or group admin)."""
        db = get_db()
        group = get_group_for_member(db, group_id, g.user["id"])
        if group is None:
            flash("Group not found or you do not have access to modify its expenses.", "error")
            return redirect(url_for("groups"))

        expense = db.execute(
            "SELECT id, title, created_by FROM expenses WHERE id = ? AND group_id = ?",
            (expense_id, group_id),
        ).fetchone()

        if expense is None:
            flash("Expense not found in this group.", "error")
            return redirect(url_for("group_detail", group_id=group_id))

        if expense["created_by"] != g.user["id"] and group["user_role"] != "admin":
            flash("Only the expense creator or a group admin can delete this expense.", "error")
            return redirect(url_for("group_detail", group_id=group_id)), 403

        db.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        db.commit()
        flash(f"Expense '{expense['title']}' was deleted.", "info")
        return redirect(url_for("group_detail", group_id=group_id))

    # ----------------------------------------------------------------------
    # Group Settlement Routes (Milestone 5)
    # ----------------------------------------------------------------------
    @app.route("/groups/<int:group_id>/settlements", methods=["POST"])
    @login_required
    def record_settlement(group_id):
        """Record a settlement payment (paid or pending) between two group members."""
        db = get_db()
        group = get_group_for_member(db, group_id, g.user["id"])
        if group is None:
            flash("Group not found or you do not have access to record settlements.", "error")
            return redirect(url_for("groups"))

        members = get_group_members_list(db, group_id, g.user["id"])
        valid_member_ids = {m["id"] for m in members}

        raw_payer = request.form.get("payer_id", "").strip()
        raw_receiver = request.form.get("receiver_id", "").strip()
        raw_amount = request.form.get("amount", "").strip()
        raw_date = request.form.get("settlement_date", "").strip()
        payment_method = request.form.get("payment_method", "Cash").strip()
        status = request.form.get("status", "paid").strip().lower()
        note = request.form.get("note", "").strip()
        idempotency_key = request.form.get("idempotency_key", "").strip()

        try:
            payer_id = int(raw_payer)
        except (TypeError, ValueError):
            payer_id = None

        try:
            receiver_id = int(raw_receiver)
        except (TypeError, ValueError):
            receiver_id = None

        preserved_settlement = {
            "payer_id": payer_id if payer_id in valid_member_ids else g.user["id"],
            "receiver_id": receiver_id if receiver_id in valid_member_ids else g.user["id"],
            "amount": raw_amount,
            "settlement_date": raw_date or date.today().isoformat(),
            "payment_method": payment_method if payment_method in SETTLEMENT_METHODS else SETTLEMENT_METHODS[0],
            "status": status if status in ("paid", "pending") else "paid",
            "note": note,
            "idempotency_key": idempotency_key or uuid.uuid4().hex,
        }

        error = None
        amount_cents = None

        if payer_id is None or payer_id not in valid_member_ids:
            error = "Please select a valid payer from this group."
        elif receiver_id is None or receiver_id not in valid_member_ids:
            error = "Please select a valid receiver from this group."
        elif (
            g.user["id"] not in (payer_id, receiver_id)
            and group["user_role"] != "admin"
        ):
            flash("Only the payer, receiver, or a group admin can record this settlement.", "error")
            return redirect(url_for("group_detail", group_id=group_id)), 403

        if error is None:
            amount_cents, amount_err = parse_amount_to_cents(raw_amount, allow_zero=False)
            if amount_err:
                error = amount_err

        if error is None:
            try:
                date.fromisoformat(raw_date)
            except ValueError:
                error = "Please choose a valid settlement date."

        if error is None and payment_method not in SETTLEMENT_METHODS:
            error = "Please select a valid payment method."

        if error is None and status not in ("paid", "pending"):
            error = "Settlement status must be Paid or Pending."

        if error is None and len(note) > 160:
            error = "Settlement note must be 160 characters or fewer."

        if error is None and len(idempotency_key) > 64:
            error = "Invalid submission token."

        if error is not None:
            return render_group_detail_page(
                db,
                group,
                settlement_error=error,
                settlement_form=preserved_settlement,
                status_code=400,
            )

        # Idempotency check prevents duplicate rows from double-clicks / retries
        if idempotency_key:
            existing_idem = db.execute(
                "SELECT id FROM settlements WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing_idem is not None:
                flash("This settlement was already recorded.", "info")
                return redirect(url_for("group_detail", group_id=group_id))

        # Atomic check & insert to prevent race-condition overpayments
        try:
            begin_group_write_lock(db, group_id)
            balances, _ = get_group_financials(
                db, group_id, members, g.user["id"], group["user_role"]
            )
            pending_row = db.execute(
                """
                SELECT COALESCE(SUM(amount_cents), 0) AS total_pending
                FROM settlements
                WHERE group_id = ? AND payer_id = ? AND receiver_id = ? AND status = 'pending'
                """,
                (group_id, payer_id, receiver_id),
            ).fetchone()
            pending_cents = pending_row["total_pending"] if pending_row else 0

            consistency_error = validate_settlement_against_balances(
                balances["net_cents"],
                payer_id,
                receiver_id,
                amount_cents,
                existing_pending_cents=pending_cents,
            )
            if consistency_error is not None:
                db.rollback()
                return render_group_detail_page(
                    db,
                    group,
                    settlement_error=consistency_error,
                    settlement_form=preserved_settlement,
                    status_code=400,
                )

            paid_at_sql = "CURRENT_TIMESTAMP" if status == "paid" else "NULL"
            db.execute(
                f"""
                INSERT INTO settlements (
                    group_id, payer_id, receiver_id, created_by, amount_cents,
                    settlement_date, payment_method, note, status, idempotency_key, paid_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, {paid_at_sql})
                """,
                (
                    group_id,
                    payer_id,
                    receiver_id,
                    g.user["id"],
                    amount_cents,
                    raw_date,
                    payment_method,
                    note,
                    status,
                    idempotency_key or None,
                ),
            )
            db.commit()
        except DB_INTEGRITY_ERRORS:
            db.rollback()
            flash("This settlement was already recorded.", "info")
            return redirect(url_for("group_detail", group_id=group_id))
        except Exception:
            db.rollback()
            raise

        status_label = "recorded and marked as paid" if status == "paid" else "recorded as pending"
        flash(
            f"Settlement of {format_cents(amount_cents)} {status_label}.",
            "success",
        )
        return redirect(url_for("group_detail", group_id=group_id))

    @app.route("/groups/<int:group_id>/settlements/<int:settlement_id>/mark-paid", methods=["POST"])
    @login_required
    def mark_settlement_paid(group_id, settlement_id):
        """Mark a pending settlement as paid and recalculate balances."""
        db = get_db()
        group = get_group_for_member(db, group_id, g.user["id"])
        if group is None:
            flash("Group not found or you do not have access to update settlements.", "error")
            return redirect(url_for("groups"))

        settlement = db.execute(
            "SELECT * FROM settlements WHERE id = ? AND group_id = ?",
            (settlement_id, group_id),
        ).fetchone()
        if settlement is None:
            flash("Settlement record not found in this group.", "error")
            return redirect(url_for("group_detail", group_id=group_id))

        if (
            g.user["id"] not in (settlement["payer_id"], settlement["receiver_id"])
            and group["user_role"] != "admin"
        ):
            flash("Only the payer, receiver, or a group admin can mark this payment as paid.", "error")
            return redirect(url_for("group_detail", group_id=group_id)), 403

        if settlement["status"] == "paid":
            flash("This settlement is already marked as paid.", "info")
            return redirect(get_safe_referrer(url_for("group_detail", group_id=group_id)))

        members = get_group_members_list(db, group_id, g.user["id"])
        try:
            begin_group_write_lock(db, group_id)
            current_row = db.execute(
                "SELECT * FROM settlements WHERE id = ? AND group_id = ?",
                (settlement_id, group_id),
            ).fetchone()
            if current_row is None or current_row["status"] == "paid":
                db.rollback()
                flash("This settlement is already marked as paid.", "info")
                return redirect(url_for("group_detail", group_id=group_id))

            balances, _ = get_group_financials(
                db, group_id, members, g.user["id"], group["user_role"]
            )
            consistency_error = validate_settlement_against_balances(
                balances["net_cents"],
                current_row["payer_id"],
                current_row["receiver_id"],
                current_row["amount_cents"],
                existing_pending_cents=0,
            )
            if consistency_error is not None:
                db.rollback()
                flash(f"Cannot mark settlement as paid: {consistency_error}", "error")
                return redirect(url_for("group_detail", group_id=group_id)), 400

            db.execute(
                "UPDATE settlements SET status = 'paid', paid_at = CURRENT_TIMESTAMP WHERE id = ?",
                (settlement_id,),
            )
            db.commit()
        except DB_INTEGRITY_ERRORS:
            db.rollback()
            flash("This settlement was already recorded.", "info")
            return redirect(url_for("group_detail", group_id=group_id))
        except Exception:
            db.rollback()
            raise

        flash(
            f"Payment of {format_cents(settlement['amount_cents'])} marked as paid.",
            "success",
        )
        next_target = request.form.get("next", "")
        if is_safe_next_url(next_target):
            return redirect(next_target)
        return redirect(url_for("group_detail", group_id=group_id))

    @app.route("/groups/<int:group_id>/settlements/<int:settlement_id>/delete", methods=["POST"])
    @login_required
    def delete_settlement(group_id, settlement_id):
        """Delete a settlement record (allowed only for creator or group admin)."""
        db = get_db()
        group = get_group_for_member(db, group_id, g.user["id"])
        if group is None:
            flash("Group not found or you do not have access to modify settlements.", "error")
            return redirect(url_for("groups"))

        settlement = db.execute(
            "SELECT id, amount_cents, created_by FROM settlements WHERE id = ? AND group_id = ?",
            (settlement_id, group_id),
        ).fetchone()
        if settlement is None:
            flash("Settlement record not found in this group.", "error")
            return redirect(url_for("group_detail", group_id=group_id))

        if settlement["created_by"] != g.user["id"] and group["user_role"] != "admin":
            flash("Only the settlement creator or a group admin can delete this settlement.", "error")
            return redirect(url_for("group_detail", group_id=group_id)), 403

        db.execute("DELETE FROM settlements WHERE id = ?", (settlement_id,))
        db.commit()
        flash(f"Settlement of {format_cents(settlement['amount_cents'])} was removed.", "info")
        return redirect(url_for("group_detail", group_id=group_id))

    # ----------------------------------------------------------------------
    # Expenses, Transactions, AI Assistant & Settings Routes
    # ----------------------------------------------------------------------
    @app.route("/expenses")
    @login_required
    def expenses_page():
        """Display all expenses across the user's groups with filtering."""
        db = get_db()
        groups_list = get_user_groups(db, g.user["id"])
        all_expenses = get_recent_user_expenses(db, g.user["id"], limit=None)
        analytics = get_dashboard_analytics(db, g.user["id"])

        return render_template(
            "expenses.html",
            expenses=all_expenses,
            groups=groups_list,
            categories=EXPENSE_CATEGORIES,
            analytics=analytics,
        )

    @app.route("/transactions")
    @login_required
    def transactions_page():
        """Display settlement obligations, settlement history, and transaction ledger."""
        db = get_db()
        summary_data = build_ai_insights_summary(db, g.user["id"])
        all_expenses = get_recent_user_expenses(db, g.user["id"], limit=None)
        all_settlements = get_user_settlements(db, g.user["id"])

        return render_template(
            "transactions.html",
            summary=summary_data,
            transfers=summary_data["transfers"],
            expenses=all_expenses,
            settlements=all_settlements,
            groups=summary_data["groups"],
        )

    @app.route("/settlements")
    @login_required
    def settlements_page():
        """Dedicated Smart Settlement System hub across all user groups."""
        db = get_db()
        summary_data = build_ai_insights_summary(db, g.user["id"])
        all_settlements = get_user_settlements(db, g.user["id"])

        return render_template(
            "settlements.html",
            summary=summary_data,
            transfers=summary_data["transfers"],
            settlements=all_settlements,
            groups=summary_data["groups"],
        )

    @app.route("/analytics")
    @login_required
    def analytics_page():
        """Render the Milestone 6 Analytics Dashboard with date-range filtering."""
        range_key = request.args.get("range", "all")
        start_raw = request.args.get("start_date", "")
        end_raw = request.args.get("end_date", "")

        range_info = resolve_date_range(range_key, start_raw, end_raw)
        analytics_error = range_info.get("error")
        status_code = 200
        if analytics_error:
            range_info = resolve_date_range("all")
            status_code = 400

        db = get_db()
        report = build_analytics_dashboard_data(
            db, g.user["id"], range_info, get_recent_user_expenses
        )
        return (
            render_template(
                "analytics.html",
                report=report,
                analytics_error=analytics_error,
            ),
            status_code,
        )

    @app.route("/api/analytics")
    @login_required
    def analytics_api():
        """Return filtered real-time SQLite analytics data as JSON."""
        range_key = request.args.get("range", "all")
        start_raw = request.args.get("start_date", "")
        end_raw = request.args.get("end_date", "")

        range_info = resolve_date_range(range_key, start_raw, end_raw)
        if range_info.get("error"):
            return jsonify({"error": range_info["error"]}), 400

        db = get_db()
        report = build_analytics_dashboard_data(
            db, g.user["id"], range_info, get_recent_user_expenses
        )
        return jsonify(report)

    @app.route("/ai-assistant")
    @login_required
    def ai_assistant():
        """Display verified SQLite calculations and server-side AI chat workspace."""
        db = get_db()
        context = build_user_ai_context(db, g.user["id"])
        ai_status = get_ai_config_status()

        if session.get("ai_chat_user_id") != g.user["id"]:
            session["ai_chat_user_id"] = g.user["id"]
            session["ai_chat_history"] = []

        chat_history = session.get("ai_chat_history", [])
        return render_template(
            "ai_assistant.html",
            context=context,
            ai_status=ai_status,
            chat_history=chat_history,
        )

    @app.route("/api/ai/insights", methods=["POST"])
    @login_required
    def ai_insights_api():
        """Answer a user's question using verified SQLite data and a configured AI model."""
        payload = request.get_json(silent=True) or {}
        question = str(payload.get("question", "")).strip()
        if not question:
            return jsonify({"error": "Please enter a question."}), 400
        if len(question) > 600:
            return jsonify({"error": "Question must be 600 characters or fewer."}), 400

        ai_status = get_ai_config_status()
        if not ai_status["configured"]:
            return (
                jsonify(
                    {
                        "configured": False,
                        "error": ai_status["missing_message"],
                    }
                ),
                503,
            )

        if session.get("ai_chat_user_id") != g.user["id"]:
            session["ai_chat_user_id"] = g.user["id"]
            session["ai_chat_history"] = []

        history = session.get("ai_chat_history", [])
        db = get_db()
        user_context = build_user_ai_context(db, g.user["id"])
        request_fn = current_app.config.get("AI_REQUEST_FN")

        result = generate_ai_chat_reply(
            question, history, user_context, request_fn=request_fn
        )
        if not result["ok"]:
            return (
                jsonify(
                    {
                        "configured": result.get("configured", True),
                        "error": result["error"],
                    }
                ),
                result.get("status_code", 502),
            )

        timestamp = datetime.now().strftime("%H:%M")
        updated_history = list(history) + [
            {"role": "user", "content": question, "time": timestamp},
            {
                "role": "assistant",
                "content": result["text"],
                "time": timestamp,
                "meta": f"{result['provider_label']} · {result['model']}",
            },
        ]
        # Keep recent 16 messages in signed session cookie
        session["ai_chat_history"] = updated_history[-16:]
        session.modified = True

        return jsonify(
            {
                "configured": True,
                "provider": result["provider"],
                "provider_label": result["provider_label"],
                "model": result["model"],
                "answer": result["text"],
                "time": timestamp,
            }
        )

    @app.route("/api/ai/commentary", methods=["POST"])
    @login_required
    def ai_commentary_api():
        """Generate AI-authored commentary separately from verified SQLite calculations."""
        ai_status = get_ai_config_status()
        if not ai_status["configured"]:
            return (
                jsonify(
                    {
                        "configured": False,
                        "error": ai_status["missing_message"],
                    }
                ),
                503,
            )

        db = get_db()
        user_context = build_user_ai_context(db, g.user["id"])
        request_fn = current_app.config.get("AI_REQUEST_FN")
        result = generate_ai_smart_commentary(user_context, request_fn=request_fn)

        if not result["ok"]:
            return (
                jsonify(
                    {
                        "configured": result.get("configured", True),
                        "error": result["error"],
                    }
                ),
                result.get("status_code", 502),
            )

        return jsonify(
            {
                "configured": True,
                "provider_label": result["provider_label"],
                "model": result["model"],
                "commentary": result["text"],
            }
        )

    @app.route("/api/ai/clear", methods=["POST"])
    @login_required
    def ai_clear_chat():
        """Clear the signed-in user's AI conversation history from session."""
        session["ai_chat_user_id"] = g.user["id"]
        session["ai_chat_history"] = []
        session.modified = True
        return jsonify({"cleared": True})

    @app.route("/profile")
    @login_required
    def profile_alias():
        """Redirect /profile cleanly to the canonical Profile & Account Settings page."""
        return redirect(url_for("settings_page"))

    @app.route("/settings")
    @login_required
    def settings_page():
        """Display user profile, activity metadata, and password settings."""
        db = get_db()
        profile_stats = get_user_profile_stats(db, g.user["id"])
        return render_template(
            "settings.html",
            groups_count=profile_stats["groups_count"],
            profile_stats=profile_stats,
        )

    @app.route("/settings/profile", methods=["POST"])
    @login_required
    def update_profile():
        """Update the signed-in user's editable profile details."""
        name = request.form.get("name", "").strip()
        email_submitted = request.form.get("email")
        email = (
            email_submitted.strip().lower()
            if email_submitted is not None
            else g.user["email"].lower()
        )
        phone = (
            request.form.get("phone").strip()
            if "phone" in request.form
            else (g.user["phone"] or "")
        )
        bio = (
            request.form.get("bio").strip()
            if "bio" in request.form
            else (g.user["bio"] or "")
        )
        current_password = request.form.get("current_password", "")

        if len(name) < 2 or len(name) > 80:
            flash("Full name must be between 2 and 80 characters.", "error")
            return redirect(url_for("settings_page"))

        if not EMAIL_REGEX.match(email) or len(email) > 120:
            flash("Please enter a valid email address.", "error")
            return redirect(url_for("settings_page"))

        if phone and not PHONE_REGEX.match(phone):
            flash("Phone number must be 6–25 characters using digits, spaces, +, -, or parentheses.", "error")
            return redirect(url_for("settings_page"))

        if len(bio) > 240:
            flash("Bio must be 240 characters or fewer.", "error")
            return redirect(url_for("settings_page"))

        db = get_db()
        email_changed = email != g.user["email"].lower()
        if email_changed:
            if not current_password:
                flash("Please enter your current password to change your email address.", "error")
                return redirect(url_for("settings_page"))

            auth_row = db.execute(
                "SELECT password_hash FROM users WHERE id = ?",
                (g.user["id"],),
            ).fetchone()
            if auth_row is None or not check_password_hash(auth_row["password_hash"], current_password):
                flash("Current password is incorrect. Email address was not changed.", "error")
                return redirect(url_for("settings_page"))

            dup = db.execute(
                "SELECT id FROM users WHERE LOWER(email) = ? AND id != ?",
                (email, g.user["id"]),
            ).fetchone()
            if dup is not None:
                flash("That email address is already registered to another account.", "error")
                return redirect(url_for("settings_page"))

        try:
            db.execute(
                """
                UPDATE users
                SET name = ?, email = ?, phone = ?, bio = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (name, email, phone, bio, g.user["id"]),
            )
            db.commit()
        except DB_INTEGRITY_ERRORS:
            db.rollback()
            flash("That email address is already registered to another account.", "error")
            return redirect(url_for("settings_page"))

        flash("Your profile details have been updated.", "success")
        return redirect(url_for("settings_page"))

    @app.route("/settings/password", methods=["POST"])
    @login_required
    def update_password():
        """Update the signed-in user's password after verifying the current one."""
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        db = get_db()
        user = db.execute(
            "SELECT id, password_hash, session_version FROM users WHERE id = ?",
            (g.user["id"],),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("settings_page"))

        if len(new_password) < 6 or len(new_password) > 128:
            flash("New password must be between 6 and 128 characters long.", "error")
            return redirect(url_for("settings_page"))

        if new_password != confirm_password:
            flash("New passwords do not match.", "error")
            return redirect(url_for("settings_page"))

        new_version = (user["session_version"] if user["session_version"] is not None else 1) + 1
        db.execute(
            """
            UPDATE users
            SET password_hash = ?, session_version = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (generate_password_hash(new_password), new_version, g.user["id"]),
        )
        db.commit()
        session["session_version"] = new_version
        flash("Your password has been updated securely.", "success")
        return redirect(url_for("settings_page"))

    # ----------------------------------------------------------------------
    # Error Handlers & Health Check Route
    # ----------------------------------------------------------------------
    def render_error_response(code, title, message):
        """Return JSON errors for API calls or clean themed HTML for browser pages."""
        if request.path.startswith("/api/") or (
            request.accept_mimetypes.accept_json
            and not request.accept_mimetypes.accept_html
        ):
            return jsonify({"error": message, "status": code}), code
        return render_template("error.html", code=code, title=title, message=message), code

    @app.errorhandler(403)
    def handle_403(error):
        return render_error_response(403, "Access Denied", "You do not have permission to view or modify this resource.")

    @app.errorhandler(404)
    def handle_404(error):
        return render_error_response(404, "Page Not Found", "The page or resource you requested does not exist.")

    @app.errorhandler(405)
    def handle_405(error):
        return render_error_response(405, "Method Not Allowed", "That HTTP method is not supported on this endpoint.")

    @app.errorhandler(500)
    def handle_500(error):
        return render_error_response(500, "Something Went Wrong", "An unexpected server error occurred. Please try again.")

    @app.route("/api/health")
    def health_check():
        """Simple health check endpoint to verify the backend is running."""
        return jsonify({"status": "ok", "app": "SplitWise AI", "milestone": 8})

    return app


app = create_app()

if __name__ == "__main__":
    raw_port = os.environ.get("PORT", "").strip()
    port = int(raw_port) if raw_port else 5000
    host = "0.0.0.0" if raw_port else "127.0.0.1"
    app.run(host=host, port=port, debug=Config.DEBUG)
