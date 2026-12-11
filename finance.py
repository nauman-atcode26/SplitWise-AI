"""Exact money parsing, expense splitting, and balance calculation helpers.

All monetary values are stored in integer minor units (paise/cents: ₹12.50 -> 1250)
so rounding is always exact to two decimal places without floating-point errors.
Default currency is Indian Rupees (INR / ₹) formatted with Indian grouping (en-IN).
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CURRENCY_CODE = "INR"
CURRENCY_SYMBOL = "₹"

EXPENSE_CATEGORIES = [
    "Food & Dining",
    "Rent & Utilities",
    "Travel & Transport",
    "Groceries",
    "Entertainment",
    "Shopping",
    "Other",
]

SETTLEMENT_METHODS = [
    "Cash",
    "UPI",
    "Bank Transfer",
    "Card",
    "Other",
]


def format_indian_number(amount_decimal):
    """Format a non-negative Decimal/numeric amount using Indian (en-IN) digit grouping."""
    formatted = f"{Decimal(amount_decimal):.2f}"
    int_part, dec_part = formatted.split(".")
    if len(int_part) <= 3:
        return f"{int_part}.{dec_part}"

    last_three = int_part[-3:]
    leading = int_part[:-3]
    groups = []
    while len(leading) > 2:
        groups.append(leading[-2:])
        leading = leading[:-2]
    if leading:
        groups.append(leading)
    groups.reverse()
    return f"{','.join(groups)},{last_three}.{dec_part}"


def format_currency(cents, show_plus=False):
    """Format an integer minor-unit value as Indian Rupees (e.g. '₹1,25,000.50')."""
    amount = Decimal(abs(cents)) / Decimal(100)
    num_str = format_indian_number(amount)
    if cents < 0:
        return f"-{CURRENCY_SYMBOL}{num_str}"
    if cents > 0 and show_plus:
        return f"+{CURRENCY_SYMBOL}{num_str}"
    return f"{CURRENCY_SYMBOL}{num_str}"


# Canonical alias preserved for existing modules
format_cents = format_currency


def parse_amount_to_cents(raw_value, allow_zero=False):
    """Parse a user-entered currency string into integer minor units (paise/cents).

    Returns (cents, error_message).
    """
    text = (
        (raw_value or "")
        .strip()
        .replace(CURRENCY_SYMBOL, "")
        .replace("$", "")
        .replace(",", "")
        .strip()
    )
    if not text:
        return None, "Please enter an amount."

    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None, "Please enter a valid number for the amount."

    if not dec.is_finite():
        return None, "Please enter a valid finite amount."

    # Reject values with more than 2 decimal places (e.g. 10.123)
    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        return None, "Amounts can have at most 2 decimal places (e.g., 25.50)."

    quantized = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    cents = int(quantized * 100)

    if allow_zero:
        if cents < 0:
            return None, "Amounts cannot be negative."
    else:
        if cents <= 0:
            return None, f"Amount must be greater than {CURRENCY_SYMBOL}0.00."

    return cents, None


def calculate_equal_splits(total_cents, participant_ids):
    """Split total_cents equally across participant_ids with exact minor-unit distribution.

    Any leftover minor units from division (for example, ₹10.00 / 3 = ₹3.33 with 1 left)
    are distributed 1 unit at a time to the first participants so the sum always equals total_cents.
    """
    if not participant_ids:
        raise ValueError("At least one participant is required for an equal split.")

    count = len(participant_ids)
    base_share = total_cents // count
    remainder = total_cents % count

    splits = {}
    for index, user_id in enumerate(participant_ids):
        extra = 1 if index < remainder else 0
        splits[user_id] = base_share + extra

    return splits


def validate_custom_splits(total_cents, participant_ids, raw_custom_amounts):
    """Validate and parse custom split amounts for each selected participant.

    Returns (splits_dict, error_message).
    """
    if not participant_ids:
        return None, "Please select at least one participating member."

    splits = {}
    assigned_total = 0

    for user_id in participant_ids:
        raw_share = raw_custom_amounts.get(user_id, "")
        share_cents, error = parse_amount_to_cents(raw_share, allow_zero=True)
        if error is not None:
            return None, f"Invalid custom split amount: {error}"
        splits[user_id] = share_cents
        assigned_total += share_cents

    if assigned_total != total_cents:
        diff_cents = abs(total_cents - assigned_total)
        return (
            None,
            f"Custom split amounts ({format_cents(assigned_total)}) must equal the total expense "
            f"({format_cents(total_cents)}). Difference: {format_cents(diff_cents)}.",
        )

    return splits, None


def calculate_group_balances(members, expenses, splits, settlements=None):
    """Compute each member's net balance and simplified 'who owes whom' transfers.

    - Positive net_cents: others owe this member money.
    - Negative net_cents: this member owes money to the group.
    - Paid settlements add to payer_id (reducing debt) and subtract from receiver_id.
    """
    member_map = {m["id"]: m for m in members}
    net_cents = {m["id"]: 0 for m in members}
    total_spend_cents = 0

    for expense in expenses:
        amount = expense["amount_cents"]
        total_spend_cents += amount
        if expense["paid_by"] in net_cents:
            net_cents[expense["paid_by"]] += amount

    for split in splits:
        if split["user_id"] in net_cents:
            net_cents[split["user_id"]] -= split["share_cents"]

    for settlement in settlements or []:
        if settlement["status"] != "paid":
            continue
        amount = settlement["amount_cents"]
        if settlement["payer_id"] in net_cents:
            net_cents[settlement["payer_id"]] += amount
        if settlement["receiver_id"] in net_cents:
            net_cents[settlement["receiver_id"]] -= amount

    member_balances = []
    creditors = []
    debtors = []

    for m in members:
        uid = m["id"]
        balance = net_cents[uid]
        if balance > 0:
            status = "owed"
            creditors.append([uid, balance])
        elif balance < 0:
            status = "owe"
            debtors.append([uid, -balance])
        else:
            status = "settled"

        member_balances.append(
            {
                "user_id": uid,
                "name": m["name"],
                "initials": m.get("initials", ""),
                "is_current_user": m.get("is_current_user", False),
                "net_cents": balance,
                "net_formatted": format_cents(balance, show_plus=True),
                "status": status,
            }
        )

    # Sort largest amounts first for clean minimal transfers
    creditors.sort(key=lambda item: item[1], reverse=True)
    debtors.sort(key=lambda item: item[1], reverse=True)

    transfers = []
    c_idx = 0
    d_idx = 0

    while d_idx < len(debtors) and c_idx < len(creditors):
        debtor_id, owe_amount = debtors[d_idx]
        creditor_id, owed_amount = creditors[c_idx]

        transfer_cents = min(owe_amount, owed_amount)
        if transfer_cents > 0:
            transfers.append(
                {
                    "from_id": debtor_id,
                    "from_name": member_map[debtor_id]["name"],
                    "to_id": creditor_id,
                    "to_name": member_map[creditor_id]["name"],
                    "amount_cents": transfer_cents,
                    "amount": format_cents(transfer_cents),
                }
            )

        debtors[d_idx][1] -= transfer_cents
        creditors[c_idx][1] -= transfer_cents

        if debtors[d_idx][1] == 0:
            d_idx += 1
        if creditors[c_idx][1] == 0:
            c_idx += 1

    return {
        "total_spend_cents": total_spend_cents,
        "total_spend": format_cents(total_spend_cents),
        "net_cents": net_cents,
        "member_balances": member_balances,
        "transfers": transfers,
    }


def validate_settlement_against_balances(
    net_cents, payer_id, receiver_id, amount_cents, existing_pending_cents=0
):
    """Ensure a settlement is consistent with current group balances.

    Prevents self-payments, reversed-direction payments, overpayments, and
    excessive duplicate pending settlements.
    Returns an error string or None if valid.
    """
    if payer_id == receiver_id:
        return "Payer and receiver cannot be the same member."

    if amount_cents <= 0:
        return f"Settlement amount must be greater than {CURRENCY_SYMBOL}0.00."

    payer_net = net_cents.get(payer_id, 0)
    receiver_net = net_cents.get(receiver_id, 0)

    if payer_net >= 0:
        return "The selected payer does not owe any money in this group right now."

    if receiver_net <= 0:
        return "The selected receiver is not owed any money in this group right now."

    max_settle_cents = min(-payer_net, receiver_net)
    remaining_after_pending = max_settle_cents - max(0, existing_pending_cents)

    if remaining_after_pending <= 0:
        return (
            "There is already a pending settlement covering this remaining balance. "
            "Mark the pending payment as paid instead of creating a duplicate."
        )

    if amount_cents > remaining_after_pending:
        return (
            f"Settlement amount ({format_cents(amount_cents)}) exceeds the remaining "
            f"unsettled balance between these members ({format_cents(remaining_after_pending)})."
        )

    return None
