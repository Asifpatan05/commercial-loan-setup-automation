"""Build the review queue: every field of every agreement, auto-accepted or sent to a person.

Usage:
    python review_queue.py                                      # no matching key yet: everything reviewed
    python review_queue.py --accuracy reports/accuracy_<label>.csv --key data/<answer_key>.csv

Applies the rule in docs/stage3_notes.md ("All 40 agreements: one rule") to each
agreement x field, stopping at the first step that fails:

    Step 1  row stopped (rule failed, unreadable or missing reply, amendment): whole row
    Step 2  margin is a pricing grid
    Step 3  an extraction review reason names the field
    Step 4  field didn't earn auto-accept in the accuracy report from score.py
    Step 5  keyed agreements only: value differs from the hand-checked key
    Step 6  otherwise: auto-accept

Writes out/review_queue.csv, one line per cell, with the quotes a reviewer needs.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

from score import field_value

ROOT = Path(__file__).resolve().parent
AGREEMENTS = ROOT / "data" / "new_agreements_jul_nov_2026.csv"
ROWS = ROOT / "out" / "loan_rows.csv"
OUT = ROOT / "out" / "review_queue.csv"

FIELDS = ["borrower_name", "commitment_amount", "maturity_date",
          "max_leverage_ratio", "min_interest_coverage_ratio", "margin"]
ROW_STOPS = ("rule failed", "model reply unreadable", "not run yet", "model call failed",
             "agreement contains an amendment")
# Which saved quote columns prove each field.
QUOTES = {
    "borrower_name": ["borrower_quote"],
    "commitment_amount": ["commitment_quote"],
    "maturity_date": ["maturity_quote", "closing_date_quote"],
    "max_leverage_ratio": ["leverage_quote"],
    "min_interest_coverage_ratio": ["coverage_quote"],
    "margin": ["margin_quote", "margin_quote_2"],
}
# Names a review reason may use for a field.
REASON_PREFIX = {"borrower_name": ("borrower:",), "margin": ("margin:",)}
COLUMNS = ["agreement_id", "keyed", "field", "decision", "stopped_at_step", "reason", "failed_check",
           "extracted_value", "key_value", "quote", "quote_2"]
# Each reason maps to the name of the check that failed, read from the reason's wording.
# The first pattern that matches wins; a reason that matches none is a bug (see failed_check).
# A cell's failed_check lists every check that failed for it (see checks_for).
CHECKS = [
    (r"Row stopped: agreement contains an amendment", "amendment_present"),
    (r"Row stopped: rule failed", "rule_failed"),
    (r"Row stopped: model reply unreadable", "reply_unreadable"),
    (r"Row stopped: (not run yet|model call failed)", "extraction_ran"),
    (r"^Pricing grid: always reviewed", "pricing_grid_levels_complete"),
    (r"SOFR and Base Rate", "sofr_base_rate_split"),
    (r"^maturity_date: (computed as Closing Date|model said .*, computed|anniversary wording)",
     "maturity_date_anniversary_computed"),
    (r"quote(_2)? not found in agreement", "source_quote_found"),
    (r"^(max_leverage_ratio|min_interest_coverage_ratio): none found", "covenant_not_found"),
    (r": none found", "value_found"),
    (r"^borrower: title says", "borrower_title_mismatch"),
    (r"(not in its quote|doesn't match its quote)", "value_matches_quote"),
    (r"^Field hasn't earned auto-accept", "awaiting_answer_key"),
    (r"^(Differs from the answer key|Keyed agreement is missing)", "answer_key_match"),
    (r"^Passed every check$", ""),
]


def reasons_of(row: dict) -> list[str]:
    return [x.strip() for x in (row.get("review_reasons") or "").split(";") if x.strip()]


def shown(row: dict | None, field: str) -> str:
    if not row:
        return ""
    if field == "margin":
        t = row.get("margin_type", "")
        return f"{t}: " + (row.get("flat_margin_bps", "") if t == "flat" else row.get("pricing_grid", "")) if t else ""
    return row.get(field, "")


def accuracy_field(row: dict, field: str) -> str:
    """score.py splits the margin by type."""
    if field != "margin":
        return field
    return "margin_grid" if row.get("margin_type") == "grid" else "margin_flat"


def problems(row: dict, field: str) -> list[tuple[int, str]]:
    """Every step 1-3 problem with this cell, as (step, reason), in step order."""
    reasons = reasons_of(row)
    found = [(1, f"Row stopped: {r}") for r in reasons if r.startswith(ROW_STOPS)]       # Step 1: row stopped
    if field == "margin" and row.get("margin_type") == "grid":
        found.append((2, "Pricing grid: always reviewed"))                               # Step 2: grid
    prefixes = (field + ":",) + REASON_PREFIX.get(field, ())                             # Step 3: named
    found += [(3, r) for r in reasons
              if r.startswith(prefixes) or (field == "margin" and "SOFR and Base Rate" in r)]
    return found


def checks_for(row: dict, field: str, reason: str) -> str:
    """failed_check: every check that failed for the cell, "; "-separated, the stopping one first.
    Steps 4-5 are only reached when steps 1-3 found nothing, so then the stopping reason is the only one."""
    names = [failed_check(reason)] + [failed_check(r) for _, r in problems(row, field)]
    return "; ".join(dict.fromkeys(n for n in names if n))


def route(row: dict, field: str, keyed: bool, accepted: set[str], key_row: dict | None) -> tuple[int, str]:
    # Steps 1-3: the first real problem stops the cell.
    found = problems(row, field)
    if found:
        return found[0]

    # Step 4: the field must have earned auto-accept on the official key.
    if accuracy_field(row, field) not in accepted:
        return 4, "Field hasn't earned auto-accept (needs precision >= 95% on >= 19 rows, official key)"

    # Step 5: keyed agreements must match the hand-checked key.
    if keyed:
        if key_row is None:
            return 5, "Keyed agreement is missing from the answer key"
        if field_value(row, field) != field_value(key_row, field):
            return 5, f"Differs from the answer key ({shown(key_row, field)})"

    return 6, "Passed every check"


def failed_check(reason: str) -> str:
    """The check name for a queue reason, e.g. 'pricing_grid_levels_complete'."""
    for pattern, name in CHECKS:
        if re.search(pattern, reason):
            return name
    raise ValueError(f"no check name for review reason: {reason!r}")


def load_accepted(path: Path | None) -> set[str]:
    if not path:
        return set()
    with path.open(encoding="utf-8-sig") as f:
        return {r["field"] for r in csv.DictReader(f) if r.get("decision", "").strip() == "auto-accept"}


def build(agreements: list[dict], rows: dict, accepted: set[str], key: dict) -> list[dict]:
    out = []
    for a in agreements:
        aid = a["agreement_id"]
        keyed = a.get("has_answer_key", "").strip().lower() == "true"
        row = rows.get(aid) or {"agreement_id": aid, "review_reasons": "not run yet: no extracted row"}
        for field in FIELDS:
            step, reason = route(row, field, keyed, accepted, key.get(aid))
            q = [row.get(c, "") for c in QUOTES[field]]
            out.append({
                "agreement_id": aid, "keyed": "yes" if keyed else "no", "field": field,
                "decision": "auto-accept" if step == 6 else "review",
                "stopped_at_step": step, "reason": reason, "failed_check": checks_for(row, field, reason),
                "extracted_value": shown(row, field),
                "key_value": shown(key.get(aid), field) if keyed else "",
                "quote": q[0], "quote_2": q[1] if len(q) > 1 else "",
            })
    # Real problems (steps 1-3) first, then by agreement and field order.
    out.sort(key=lambda r: (r["stopped_at_step"] > 3, r["agreement_id"], FIELDS.index(r["field"])))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--accuracy", type=Path, help="reports/accuracy_<label>.csv from score.py")
    ap.add_argument("--key", type=Path, help="answer key csv, for step 5 on keyed agreements")
    ap.add_argument("--rows", type=Path, default=ROWS)
    ap.add_argument("--agreements", type=Path, default=AGREEMENTS)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)

    agreements = list(csv.DictReader(args.agreements.open(encoding="utf-8-sig")))
    rows = {r["agreement_id"]: r for r in csv.DictReader(args.rows.open(encoding="utf-8-sig"))}
    key = {r["agreement_id"]: r for r in csv.DictReader(args.key.open(encoding="utf-8-sig"))} if args.key else {}
    accepted = load_accepted(args.accuracy)

    queue = build(agreements, rows, accepted, key)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(queue)

    steps = Counter(r["stopped_at_step"] for r in queue)
    keyed = Counter((r["stopped_at_step"], r["keyed"]) for r in queue)
    names = {1: "row stopped", 2: "pricing grid", 3: "reason names the field",
             4: "field hasn't earned auto-accept", 5: "differs from key", 6: "auto-accepted"}
    print(f"{len(queue)} cells ({len(agreements)} agreements x {len(FIELDS)} fields)")
    print(f"auto-accept fields from accuracy report: {sorted(accepted) or 'none'}\n")
    print(f"{'step':<38}{'cells':>6}{'keyed':>7}{'not keyed':>11}")
    for s in range(1, 7):
        print(f"{f'Step {s}: {names[s]}':<38}{steps[s]:>6}{keyed[(s, 'yes')]:>7}{keyed[(s, 'no')]:>11}")
    review = sum(r["decision"] == "review" for r in queue)
    print(f"\n{review} in review, {len(queue) - review} auto-accepted -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
