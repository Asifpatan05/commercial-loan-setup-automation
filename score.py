"""Score extracted loan rows against an answer key, field by field.

Usage:
    python score.py --key data/<answer_key>.csv
    python score.py --key data/<answer_key>.csv --rows out/loan_rows.csv --label provisional

The key must use the answer-key columns (agreement_id, borrower_name,
commitment_amount, maturity_date, margin_type, flat_margin_bps, pricing_grid,
max_leverage_ratio, min_interest_coverage_ratio). Only rows in the key are scored.

Each field is scored on its own. The margin is split by the key's margin_type:
margin_flat on flat loans, margin_grid on grid loans (the whole grid, every tier).
The row's margin_type must match too; the other column is "not applicable".
Pricing grids are always sent to review, whatever their score.

Each keyed row gets one of three outcomes per field:
    correct    the row has a value and it matches the key
    wrong      the row has a value and it doesn't match the key
    no_answer  the row failed (blank loan fields); it goes to review anyway

A blank covenant counts as an answer ("this loan has none"): it's correct only
if the key is blank too.

Writes reports/accuracy_<label>.csv (one line per field) and
reports/mismatches_<label>.csv (every wrong or missing value, with both sides).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AUTO_ACCEPT_PRECISION = Decimal("0.95")
MIN_SCORED = 19                 # with a 20-row key: at most 1 miss, and at most 1 row unscored
KEY_SANITY_MIN = Decimal("0.5")  # below this share of matching borrowers, the key is likely for other loans

FIELDS = ["borrower_name", "commitment_amount", "maturity_date",
          "max_leverage_ratio", "min_interest_coverage_ratio", "margin_flat", "margin_grid"]
# A pricing grid is scored as a whole (every threshold and every tier), on the loans the key
# says are grids. One wrong tier makes the bill wrong whenever leverage enters that tier, often
# months later, so grids never skip review on a sample score. See docs/stage3_notes.md.
ALWAYS_REVIEW = {"margin_grid": "pricing grids are always reviewed"}
MARGIN_SPLIT = {"margin_flat": "flat", "margin_grid": "grid"}
LOAN_COLUMNS = ["borrower_name", "commitment_amount", "maturity_date", "margin_type"]


# ---------------------------------------------------------------------------
# Normalising values so format differences don't count as errors
# ---------------------------------------------------------------------------
def _dec(s) -> Decimal | None:
    s = "" if s is None else str(s).strip().replace(",", "").replace("$", "")
    if s == "":
        return None
    try:
        return Decimal(s).normalize()
    except InvalidOperation:
        return None


def norm_borrower(s: str) -> str:
    s = (s or "").casefold()
    s = re.sub(r"[.,]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_grid(s: str):
    if not (s or "").strip():
        return None
    try:
        tiers = json.loads(s, parse_float=str)
        return tuple((_dec(t["leverage_threshold"]), _dec(t["margin_bps"])) for t in tiers)
    except (json.JSONDecodeError, KeyError, TypeError):
        return ("unparseable", s)


def margin_value(r: dict):
    t = (r.get("margin_type") or "").strip()
    if t == "flat":
        return ("flat", _dec(r.get("flat_margin_bps")))
    if t == "grid":
        return ("grid", norm_grid(r.get("pricing_grid")))
    return None


def field_value(r: dict, field: str):
    if field == "borrower_name":
        return norm_borrower(r.get(field))
    if field == "maturity_date":
        return (r.get(field) or "").strip()
    if field in MARGIN_SPLIT:
        return margin_value(r)
    return _dec(r.get(field))


def row_failed(r: dict) -> bool:
    """A row that failed the loan rules has every loan field blank."""
    return all(not (r.get(c) or "").strip() for c in LOAN_COLUMNS)


def half_bps_gap(a, b) -> bool:
    """True if two margins differ only by dropped half basis points."""
    def bps(m):
        if not m:
            return []
        return [m[1]] if m[0] == "flat" else [t[1] for t in (m[1] or ())]
    x, y = bps(a), bps(b)
    if not x or len(x) != len(y) or a[0] != b[0] or None in x + y:
        return False
    return any(p != q for p, q in zip(x, y)) and all(abs(p - q) <= Decimal("0.5") for p, q in zip(x, y))


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def score(key_rows: list[dict], loan_rows: list[dict]):
    rows = {r["agreement_id"]: r for r in loan_rows}
    missing_ids = [k["agreement_id"] for k in key_rows if k["agreement_id"] not in rows]
    keyed = [k for k in key_rows if k["agreement_id"] in rows]

    borrower_hits = sum(field_value(k, "borrower_name") == field_value(rows[k["agreement_id"]], "borrower_name")
                        for k in keyed)
    sanity = Decimal(borrower_hits) / len(keyed) if keyed else Decimal(0)

    results, mismatches = [], []
    for field in FIELDS:
        c = w = na = 0
        scope = [k for k in keyed if field not in MARGIN_SPLIT
                 or (k.get("margin_type") or "").strip() == MARGIN_SPLIT[field]]
        for k in scope:
            r = rows[k["agreement_id"]]
            if row_failed(r):
                na += 1
                mismatches.append(_mm(k, r, field, "no_answer", ""))
                continue
            kv, rv = field_value(k, field), field_value(r, field)
            if kv == rv:
                c += 1
            else:
                w += 1
                note = ("half-bps gap: check the agreement"
                        if field in MARGIN_SPLIT and half_bps_gap(kv, rv) else "")
                mismatches.append(_mm(k, r, field, "wrong", note))
        answered = c + w
        precision = Decimal(c) / answered if answered else None
        coverage = Decimal(answered) / len(scope) if scope else None
        results.append({"field": field, "keyed": len(scope), "answered": answered, "correct": c,
                        "wrong": w, "no_answer": na, "precision": precision, "coverage": coverage})
    return results, mismatches, sanity, missing_ids


def _mm(k, r, field, outcome, note):
    def show(row):
        if field in MARGIN_SPLIT:
            t = row.get("margin_type", "")
            return f"{t}: " + (row.get("flat_margin_bps", "") if t == "flat" else row.get("pricing_grid", ""))
        return row.get(field, "")
    return {"agreement_id": k["agreement_id"], "field": field, "outcome": outcome,
            "key_value": show(k), "row_value": show(r), "note": note,
            "row_needs_review": r.get("needs_review", ""), "row_review_reasons": r.get("review_reasons", "")}


def decide(res: dict, key_trusted: bool, official: bool) -> str:
    if res.get("field") in ALWAYS_REVIEW:
        return f"review ({ALWAYS_REVIEW[res['field']]})"
    if not official:
        return "review (provisional key: not used for auto-accept)"
    if not key_trusted:
        return "review (key doesn't match these loans)"
    if res["precision"] is None or res["answered"] < MIN_SCORED:
        return f"review (only {res['answered']} scored; need {MIN_SCORED})"
    if res["precision"] >= AUTO_ACCEPT_PRECISION:
        return "auto-accept"
    return "review"


def _pct(d):
    return "" if d is None else f"{(d * 100):.1f}%"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True, type=Path)
    ap.add_argument("--rows", default=ROOT / "out" / "loan_rows.csv", type=Path)
    ap.add_argument("--label", help="name for the report files (default: key file name)")
    ap.add_argument("--provisional", action="store_true",
                    help="key is a stand-in: report scores but never auto-accept")
    args = ap.parse_args(argv)

    key_rows = list(csv.DictReader(args.key.open(encoding="utf-8-sig")))
    loan_rows = list(csv.DictReader(args.rows.open(encoding="utf-8-sig")))
    results, mismatches, sanity, missing_ids = score(key_rows, loan_rows)
    key_trusted = sanity >= KEY_SANITY_MIN
    label = args.label or args.key.stem

    print(f"Key: {args.key}  ({len(key_rows)} rows{', PROVISIONAL' if args.provisional else ''})")
    if missing_ids:
        print(f"  key rows with no loan row: {missing_ids}")
    print(f"  borrower names matching: {_pct(sanity)}")
    if not key_trusted:
        print("  WARNING: under half the borrowers match. This key probably describes different loans.\n"
              "  Scores below are not meaningful and no field will be auto-accepted.")
    print(f"\n{'field':30}{'answered':>9}{'correct':>8}{'wrong':>6}{'no ans':>7}{'precision':>10}{'coverage':>9}  decision")
    for r in results:
        r["decision"] = decide(r, key_trusted, not args.provisional)
        print(f"{r['field']:30}{r['answered']:>9}{r['correct']:>8}{r['wrong']:>6}{r['no_answer']:>7}"
              f"{_pct(r['precision']):>10}{_pct(r['coverage']):>9}  {r['decision']}")

    out = ROOT / "reports"
    out.mkdir(exist_ok=True)
    with (out / f"accuracy_{label}.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        for r in results:
            w.writerow({**r, "precision": _pct(r["precision"]), "coverage": _pct(r["coverage"])})
    with (out / f"mismatches_{label}.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["agreement_id", "field", "outcome", "key_value", "row_value", "note",
                                          "row_needs_review", "row_review_reasons"])
        w.writeheader()
        w.writerows(mismatches)
    print(f"\nWrote reports/accuracy_{label}.csv and reports/mismatches_{label}.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
