"""Real-data SQLite analytics queries and date-range helpers for SplitWise AI."""

from datetime import date, timedelta

from finance import calculate_group_balances, format_cents

CHART_COLORS = [
    "#10b981",  # Emerald
    "#38bdf8",  # Sky
    "#a78bfa",  # Violet
    "#f59e0b",  # Amber
    "#fb7185",  # Rose
    "#2dd4bf",  # Teal
    "#94a3b8",  # Slate
]

VALID_RANGES = ("weekly", "monthly", "yearly", "all", "custom")


def resolve_date_range(range_key=None, start_raw=None, end_raw=None, today=None):
    """Validate and resolve a preset or custom date range filter.

    Returns a dict with keys: range, start_date, end_date, label, error.
    """
    ref_date = today or date.today()
    key = (range_key or "all").strip().lower()

    if key not in VALID_RANGES:
        return {
            "range": "all",
            "start_date": None,
            "end_date": None,
            "label": "All Time",
            "error": "Invalid date range. Choose weekly, monthly, yearly, all, or custom.",
        }

    if key == "weekly":
        start = ref_date - timedelta(days=6)
        return {
            "range": "weekly",
            "start_date": start.isoformat(),
            "end_date": ref_date.isoformat(),
            "label": f"Last 7 Days ({start.isoformat()} to {ref_date.isoformat()})",
            "error": None,
        }

    if key == "monthly":
        start = ref_date.replace(day=1)
        return {
            "range": "monthly",
            "start_date": start.isoformat(),
            "end_date": ref_date.isoformat(),
            "label": ref_date.strftime("%B %Y"),
            "error": None,
        }

    if key == "yearly":
        start = ref_date.replace(month=1, day=1)
        return {
            "range": "yearly",
            "start_date": start.isoformat(),
            "end_date": ref_date.isoformat(),
            "label": f"Year {ref_date.year}",
            "error": None,
        }

    if key == "custom":
        s_txt = (start_raw or "").strip()
        e_txt = (end_raw or "").strip()
        if not s_txt or not e_txt:
            return {
                "range": "custom",
                "start_date": s_txt,
                "end_date": e_txt,
                "label": "Custom Range",
                "error": "Please provide both a start date and an end date.",
            }
        try:
            s_date = date.fromisoformat(s_txt)
            e_date = date.fromisoformat(e_txt)
        except ValueError:
            return {
                "range": "custom",
                "start_date": s_txt,
                "end_date": e_txt,
                "label": "Custom Range",
                "error": "Custom dates must be valid YYYY-MM-DD dates.",
            }

        if s_date > e_date:
            return {
                "range": "custom",
                "start_date": s_txt,
                "end_date": e_txt,
                "label": "Custom Range",
                "error": "Start date cannot be after end date.",
            }

        return {
            "range": "custom",
            "start_date": s_date.isoformat(),
            "end_date": e_date.isoformat(),
            "label": f"{s_date.isoformat()} to {e_date.isoformat()}",
            "error": None,
        }

    return {
        "range": "all",
        "start_date": None,
        "end_date": None,
        "label": "All Time",
        "error": None,
    }


def _build_date_filter(start_date, end_date, alias="e"):
    """Return SQL WHERE fragments and bind parameters for expense_date bounds."""
    clauses = []
    params = []
    if start_date:
        clauses.append(f"{alias}.expense_date >= ?")
        params.append(start_date)
    if end_date:
        clauses.append(f"{alias}.expense_date <= ?")
        params.append(end_date)
    sql_fragment = (" AND " + " AND ".join(clauses)) if clauses else ""
    return sql_fragment, params


def build_analytics_dashboard_data(db, user_id, range_info, recent_expenses_fn):
    """Compute full SQLite analytics strictly scoped to the signed-in user's groups."""
    start_date = range_info.get("start_date")
    end_date = range_info.get("end_date")
    date_sql, date_params = _build_date_filter(start_date, end_date, alias="e")

    # 1. Overview totals across all user groups in the active date range
    overview_row = db.execute(
        f"""
        SELECT
            COUNT(e.id) AS expense_count,
            COALESCE(SUM(e.amount_cents), 0) AS total_group_spend_cents,
            COALESCE(SUM(CASE WHEN e.paid_by = ? THEN e.amount_cents ELSE 0 END), 0) AS total_user_paid_cents,
            COALESCE(SUM(COALESCE(es_user.share_cents, 0)), 0) AS total_user_share_cents,
            COUNT(DISTINCT e.group_id) AS active_groups_in_range
        FROM expenses e
        INNER JOIN group_members gm
            ON gm.group_id = e.group_id AND gm.user_id = ?
        LEFT JOIN expense_splits es_user
            ON es_user.expense_id = e.id AND es_user.user_id = ?
        WHERE 1 = 1 {date_sql}
        """,
        [user_id, user_id, user_id, *date_params],
    ).fetchone()

    exp_count = overview_row["expense_count"]
    total_group_cents = overview_row["total_group_spend_cents"]
    total_user_paid_cents = overview_row["total_user_paid_cents"]
    total_user_share_cents = overview_row["total_user_share_cents"]
    avg_cents = int(round(total_group_cents / exp_count)) if exp_count > 0 else 0

    # 2. Monthly spending overview (chronological YYYY-MM)
    monthly_rows = db.execute(
        f"""
        SELECT
            substr(e.expense_date, 1, 7) AS ym,
            COUNT(e.id) AS expense_count,
            COALESCE(SUM(e.amount_cents), 0) AS group_volume_cents,
            COALESCE(SUM(CASE WHEN e.paid_by = ? THEN e.amount_cents ELSE 0 END), 0) AS user_paid_cents,
            COALESCE(SUM(COALESCE(es_user.share_cents, 0)), 0) AS user_share_cents
        FROM expenses e
        INNER JOIN group_members gm
            ON gm.group_id = e.group_id AND gm.user_id = ?
        LEFT JOIN expense_splits es_user
            ON es_user.expense_id = e.id AND es_user.user_id = ?
        WHERE 1 = 1 {date_sql}
        GROUP BY ym
        ORDER BY ym ASC
        """,
        [user_id, user_id, user_id, *date_params],
    ).fetchall()

    monthly_series = [
        {
            "month": row["ym"],
            "expense_count": row["expense_count"],
            "group_volume_cents": row["group_volume_cents"],
            "group_volume": format_cents(row["group_volume_cents"]),
            "group_volume_dollars": round(row["group_volume_cents"] / 100.0, 2),
            "user_paid_cents": row["user_paid_cents"],
            "user_paid": format_cents(row["user_paid_cents"]),
            "user_paid_dollars": round(row["user_paid_cents"] / 100.0, 2),
            "user_share_cents": row["user_share_cents"],
            "user_share": format_cents(row["user_share_cents"]),
            "user_share_dollars": round(row["user_share_cents"] / 100.0, 2),
        }
        for row in monthly_rows
    ]

    # 3. Category-wise expense breakdown
    cat_rows = db.execute(
        f"""
        SELECT
            e.category,
            COUNT(e.id) AS expense_count,
            COALESCE(SUM(e.amount_cents), 0) AS group_spend_cents,
            COALESCE(SUM(COALESCE(es_user.share_cents, 0)), 0) AS user_share_cents
        FROM expenses e
        INNER JOIN group_members gm
            ON gm.group_id = e.group_id AND gm.user_id = ?
        LEFT JOIN expense_splits es_user
            ON es_user.expense_id = e.id AND es_user.user_id = ?
        WHERE 1 = 1 {date_sql}
        GROUP BY e.category
        ORDER BY group_spend_cents DESC, e.category ASC
        """,
        [user_id, user_id, *date_params],
    ).fetchall()

    categories = []
    for idx, row in enumerate(cat_rows):
        g_cents = row["group_spend_cents"]
        u_cents = row["user_share_cents"]
        g_pct = round((g_cents / total_group_cents) * 100, 1) if total_group_cents > 0 else 0.0
        u_pct = round((u_cents / total_user_share_cents) * 100, 1) if total_user_share_cents > 0 else 0.0
        categories.append(
            {
                "category": row["category"],
                "expense_count": row["expense_count"],
                "group_spend_cents": g_cents,
                "group_spend": format_cents(g_cents),
                "group_spend_dollars": round(g_cents / 100.0, 2),
                "group_percent": g_pct,
                "user_share_cents": u_cents,
                "user_share": format_cents(u_cents),
                "user_share_dollars": round(u_cents / 100.0, 2),
                "user_percent": u_pct,
                "color": CHART_COLORS[idx % len(CHART_COLORS)],
            }
        )

    # 4. Group-wise spending comparison (filtered spend + current net balance incl. settlements)
    user_groups = db.execute(
        """
        SELECT
            grp.id,
            grp.name,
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

    group_spend_rows = db.execute(
        f"""
        SELECT
            e.group_id,
            COUNT(e.id) AS expense_count,
            COALESCE(SUM(e.amount_cents), 0) AS group_spend_cents,
            COALESCE(SUM(CASE WHEN e.paid_by = ? THEN e.amount_cents ELSE 0 END), 0) AS user_paid_cents,
            COALESCE(SUM(COALESCE(es_user.share_cents, 0)), 0) AS user_share_cents
        FROM expenses e
        INNER JOIN group_members gm
            ON gm.group_id = e.group_id AND gm.user_id = ?
        LEFT JOIN expense_splits es_user
            ON es_user.expense_id = e.id AND es_user.user_id = ?
        WHERE 1 = 1 {date_sql}
        GROUP BY e.group_id
        """,
        [user_id, user_id, user_id, *date_params],
    ).fetchall()
    group_spend_map = {r["group_id"]: r for r in group_spend_rows}

    groups_comparison = []
    for grp in user_groups:
        gid = grp["id"]
        g_members = db.execute(
            """
            SELECT u.id, u.name
            FROM group_members gm
            INNER JOIN users u ON u.id = gm.user_id
            WHERE gm.group_id = ?
            """,
            (gid,),
        ).fetchall()
        g_expenses_all = db.execute(
            "SELECT id, paid_by, amount_cents FROM expenses WHERE group_id = ?",
            (gid,),
        ).fetchall()
        g_splits_all = db.execute(
            """
            SELECT es.user_id, es.share_cents
            FROM expense_splits es
            INNER JOIN expenses e ON e.id = es.expense_id
            WHERE e.group_id = ?
            """,
            (gid,),
        ).fetchall()
        g_settlements_all = db.execute(
            "SELECT payer_id, receiver_id, amount_cents, status FROM settlements WHERE group_id = ? AND status = 'paid'",
            (gid,),
        ).fetchall()

        bal = calculate_group_balances(
            [{"id": m["id"], "name": m["name"]} for m in g_members],
            g_expenses_all,
            g_splits_all,
            settlements=g_settlements_all,
        )
        net_cents = bal["net_cents"].get(user_id, 0)
        stats = group_spend_map.get(gid)
        g_spend = stats["group_spend_cents"] if stats else 0
        u_paid = stats["user_paid_cents"] if stats else 0
        u_share = stats["user_share_cents"] if stats else 0
        g_count = stats["expense_count"] if stats else 0

        groups_comparison.append(
            {
                "id": gid,
                "name": grp["name"],
                "member_count": grp["member_count"],
                "expense_count": g_count,
                "group_spend_cents": g_spend,
                "group_spend": format_cents(g_spend),
                "group_spend_dollars": round(g_spend / 100.0, 2),
                "user_paid_cents": u_paid,
                "user_paid": format_cents(u_paid),
                "user_share_cents": u_share,
                "user_share": format_cents(u_share),
                "user_share_dollars": round(u_share / 100.0, 2),
                "net_cents": net_cents,
                "net_balance": format_cents(net_cents, show_plus=True) if net_cents != 0 else format_cents(0),
                "net_status": "owed" if net_cents > 0 else ("owe" if net_cents < 0 else "settled"),
            }
        )

    groups_comparison.sort(key=lambda item: item["group_spend_cents"], reverse=True)

    # 5. Member-wise spending statistics (scoped strictly to shared-group members)
    shared_members = db.execute(
        """
        SELECT DISTINCT u.id, u.name
        FROM group_members gm_other
        INNER JOIN group_members gm_self
            ON gm_self.group_id = gm_other.group_id AND gm_self.user_id = ?
        INNER JOIN users u
            ON u.id = gm_other.user_id
        ORDER BY u.name ASC
        """,
        (user_id,),
    ).fetchall()

    paid_rows = db.execute(
        f"""
        SELECT
            e.paid_by AS member_id,
            COUNT(e.id) AS paid_count,
            COALESCE(SUM(e.amount_cents), 0) AS total_paid_cents
        FROM expenses e
        INNER JOIN group_members gm_self
            ON gm_self.group_id = e.group_id AND gm_self.user_id = ?
        WHERE 1 = 1 {date_sql}
        GROUP BY e.paid_by
        """,
        [user_id, *date_params],
    ).fetchall()
    paid_map = {r["member_id"]: r for r in paid_rows}

    share_rows = db.execute(
        f"""
        SELECT
            es.user_id AS member_id,
            COUNT(DISTINCT es.expense_id) AS split_count,
            COALESCE(SUM(es.share_cents), 0) AS total_share_cents
        FROM expense_splits es
        INNER JOIN expenses e
            ON e.id = es.expense_id
        INNER JOIN group_members gm_self
            ON gm_self.group_id = e.group_id AND gm_self.user_id = ?
        WHERE 1 = 1 {date_sql}
        GROUP BY es.user_id
        """,
        [user_id, *date_params],
    ).fetchall()
    share_map = {r["member_id"]: r for r in share_rows}

    member_stats = []
    for m in shared_members:
        mid = m["id"]
        p_row = paid_map.get(mid)
        s_row = share_map.get(mid)
        paid_cents = p_row["total_paid_cents"] if p_row else 0
        paid_count = p_row["paid_count"] if p_row else 0
        share_cents = s_row["total_share_cents"] if s_row else 0
        split_count = s_row["split_count"] if s_row else 0
        net_contrib_cents = paid_cents - share_cents

        member_stats.append(
            {
                "id": mid,
                "name": m["name"],
                "is_current_user": mid == user_id,
                "paid_count": paid_count,
                "split_count": split_count,
                "total_paid_cents": paid_cents,
                "total_paid": format_cents(paid_cents),
                "total_paid_dollars": round(paid_cents / 100.0, 2),
                "total_share_cents": share_cents,
                "total_share": format_cents(share_cents),
                "total_share_dollars": round(share_cents / 100.0, 2),
                "net_contrib_cents": net_contrib_cents,
                "net_contrib": format_cents(net_contrib_cents, show_plus=True) if net_contrib_cents != 0 else format_cents(0),
                "net_status": "owed" if net_contrib_cents > 0 else ("owe" if net_contrib_cents < 0 else "settled"),
            }
        )

    member_stats.sort(key=lambda item: (item["total_paid_cents"] + item["total_share_cents"]), reverse=True)

    # 6. Recent expense activity in the active date range
    recent_expenses = recent_expenses_fn(
        db,
        user_id,
        limit=12,
        start_date=start_date,
        end_date=end_date,
    )

    return {
        "currency": {"code": "INR", "symbol": "₹"},
        "range": {
            "key": range_info["range"],
            "start_date": start_date or "",
            "end_date": end_date or "",
            "label": range_info["label"],
        },
        "overview": {
            "expense_count": exp_count,
            "total_group_spend_cents": total_group_cents,
            "total_group_spend": format_cents(total_group_cents),
            "total_user_share_cents": total_user_share_cents,
            "total_user_share": format_cents(total_user_share_cents),
            "total_user_paid_cents": total_user_paid_cents,
            "total_user_paid": format_cents(total_user_paid_cents),
            "average_expense_cents": avg_cents,
            "average_expense": format_cents(avg_cents),
            "active_groups_in_range": overview_row["active_groups_in_range"],
            "total_groups_count": len(user_groups),
        },
        "monthly_series": monthly_series,
        "categories": categories,
        "groups": groups_comparison,
        "members": member_stats,
        "recent_expenses": recent_expenses,
    }
