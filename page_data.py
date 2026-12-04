"""Data for the loan setup page (app.py): loading, formatting, grid conversion and flags.

No Streamlit here, so every rule the page shows can be tested on its own.
Inputs are files only:

    out/loan_rows.csv       extract.py      one row per agreement
    out/review_queue.csv    review_queue.py one line per agreement x field (key_value from --key)
    out/review_status.csv   this page       reviewer decisions (created if missing)
    data/new_agreements_jul_nov_2026.csv    the agreement text, for each quote's full sentence

The page never reads the OpenRouter key; it doesn't call the model.
"""

from __future__ import annotations

import csv
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ROWS = ROOT / "out" / "loan_rows.csv"
QUEUE = ROOT / "out" / "review_queue.csv"
STATUS = ROOT / "out" / "review_status.csv"
AGREEMENTS = ROOT / "data" / "new_agreements_jul_nov_2026.csv"

# The setup row, in intake-screen order: (screen label, field name).
SETUP_FIELDS = [
    ("Borrower (legal name)", "borrower_name"),
    ("Commitment Amount (USD)", "commitment_amount"),
    ("Maturity Date", "maturity_date"),
    ("Margin Type", "margin_type"),
    ("Margin", "margin"),
    ("Max Leverage Ratio", "max_leverage_ratio"),
    ("Min Interest Coverage Ratio", "min_interest_coverage_ratio"),
]
# The six fields the review queue scores (margin_type is reviewed as part of margin).
QUEUE_FIELDS = ["borrower_name", "commitment_amount", "maturity_date", "margin",
                "max_leverage_ratio", "min_interest_coverage_ratio"]
FLAG_COLUMNS = ["agreement_id", "field_name", "extracted_value", "source_quote",
                "failed_check", "review_status", "reviewer"]
# Keyed agreements (has_answer_key true) also show the hand-checked key value, right after extracted_value.
KEYED_FLAG_COLUMNS = FLAG_COLUMNS[:3] + ["key_value"] + FLAG_COLUMNS[3:]
AWAITING_KEY = "awaiting key"   # a keyed agreement whose key value isn't in the queue yet
MISMATCH = "MISMATCH: "         # prefix on a key value that differs from the extracted value
STATUS_COLUMNS = ["agreement_id", "field_name", "review_status", "reviewer",
                  "corrected_value", "reviewed_at"]
STATUSES = ("flagged", "clear", "confirmed", "corrected")
CATCH_ALL = Decimal("99.00")
MISSING = "missing"          # a value the extraction didn't produce
NO_COVENANT = "none"         # a blank covenant: the agreement has none (covenant-lite)
# Reasons that mean the extraction gave no usable row: its blanks are "missing", never "none".
ROW_FAILURES = ("rule failed", "model reply unreadable", "not run yet", "model call failed")


class PageDataError(ValueError):
    """A value the page must show as an error, never as a blank or a guess."""


# ---------------------------------------------------------------- loading

def _read_csv(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_rows(path: Path | None = None) -> dict[str, dict]:
    """Extracted loan rows by agreement_id, in file order."""
    return {r["agreement_id"]: r for r in _read_csv(path or ROWS)}


def load_queue(path: Path | None = None) -> list[dict]:
    path = path or QUEUE
    rows = _read_csv(path)
    if rows and "failed_check" not in rows[0]:
        raise PageDataError(f"{path} has no failed_check column: rerun python review_queue.py")
    return rows


def ensure_status_file(path: Path | None = None) -> None:
    path = Path(path or STATUS)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_status(path, [])


def load_status(path: Path | None = None) -> dict[tuple[str, str], dict]:
    """Saved reviewer decisions by (agreement_id, field_name). Creates the file if missing."""
    path = path or STATUS
    ensure_status_file(path)
    return {(r["agreement_id"], r["field_name"]): r for r in _read_csv(path)}


def _write_status(path: Path, rows: list[dict]) -> None:
    # Write to a temp file and swap it in, so a crash never leaves half a file.
    fd, tmp = tempfile.mkstemp(dir=Path(path).parent, prefix=".review_status.", suffix=".csv")
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=STATUS_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def load_agreement_texts(path: Path | None = None) -> dict[str, str]:
    """Agreement text by agreement_id."""
    return {r["agreement_id"]: r["agreement_text"] for r in _read_csv(path or AGREEMENTS)}


def agreement_options(rows: dict[str, dict]) -> list[str]:
    """Picker labels: 'AGR-2026-001 - Calloway Specialty Chemicals, Inc.'"""
    return [f"{aid} - {r.get('borrower_name') or '(borrower not extracted)'}" for aid, r in sorted(rows.items())]


def agreement_id_of(option: str) -> str:
    return option.split(" - ", 1)[0]


# ---------------------------------------------------------------- formatting

def _decimal(value: str, field: str) -> Decimal:
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise PageDataError(f"{field}: {value!r} is not a number") from None


def format_commitment(value: str) -> str:
    """Whole USD with thousands separators: 750000000 -> '750,000,000'."""
    if not (value or "").strip():
        return MISSING
    d = _decimal(value, "commitment_amount")
    if d != d.to_integral_value():
        raise PageDataError(f"commitment_amount: {value} has cents; the intake screen takes whole USD")
    return f"{int(d):,}"


def format_date(value: str) -> str:
    """YYYY-MM-DD; anything else is an error, not a reformatted guess."""
    if not (value or "").strip():
        return MISSING
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        raise PageDataError(f"maturity_date: {value!r} is not a YYYY-MM-DD date") from None


def format_ratio(value: str, field: str = "ratio") -> str:
    """Two decimals: '3.5' -> '3.50'. Blank covenant -> 'none'."""
    if not (value or "").strip():
        return NO_COVENANT
    return f"{_decimal(value, field).quantize(Decimal('0.01'))}"


def format_bps(value: str) -> str:
    """Basis points: whole when whole ('175'), otherwise exactly as given ('187.5'), never rounded."""
    d = _decimal(value, "margin")
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def is_half_bps(value: str) -> bool:
    d = _decimal(value, "margin")
    return d != d.to_integral_value()


# ---------------------------------------------------------------- pricing grid

def grid_levels(pricing_grid: str) -> list[dict]:
    """Convert stored tiers (each tier's END threshold, last is the 99.00 catch-all) into levels
    keyed by the threshold where each rate STARTS: first level 0.00, each next level starts at
    the previous tier's end. 99.00 is never shown.

    '[{1.00,100},{2.00,125},{3.00,150},{99.00,175}]' ->
        [{0.00,100},{1.00,125},{2.00,150},{3.00,175}]
    """
    if not (pricing_grid or "").strip():
        raise PageDataError("margin_type is grid but the pricing grid has no levels")
    try:
        tiers = json.loads(pricing_grid)
    except json.JSONDecodeError as e:
        raise PageDataError(f"pricing grid is not readable: {e}") from None
    if not isinstance(tiers, list) or not tiers:
        raise PageDataError("margin_type is grid but the pricing grid has no levels")

    levels, start = [], Decimal("0")
    for i, t in enumerate(tiers, 1):
        if not isinstance(t, dict) or "leverage_threshold" not in t or "margin_bps" not in t:
            raise PageDataError(f"pricing grid level {i} is missing leverage_threshold or margin_bps")
        end = _decimal(t["leverage_threshold"], "leverage_threshold")
        if end <= start:
            raise PageDataError(f"pricing grid level {i} ends at {end}, not above where it starts ({start})")
        levels.append({"leverage_threshold": f"{start.quantize(Decimal('0.01'))}",
                       "margin_bps": format_bps(t["margin_bps"])})
        start = end
    if start != CATCH_ALL:
        raise PageDataError(f"pricing grid's last level ends at {start}, not the 99.00 catch-all: "
                            "the top level is missing")
    return levels


def format_grid_inline(pricing_grid: str) -> str:
    """One line for the flags table: 'from 0.00: 100 bps; from 1.00: 125 bps; ...'."""
    return "; ".join(f"from {lv['leverage_threshold']}: {lv['margin_bps']} bps"
                     for lv in grid_levels(pricing_grid))


# ---------------------------------------------------------------- setup row

@dataclass
class SetupField:
    label: str
    field: str
    value: str                       # what the page shows ('' when grid levels are shown instead)
    grid: list[dict] | None = None   # grid levels, when margin_type is grid
    error: str = ""                  # shown on the page as an error
    warning: str = ""                # shown on the page as a flag


def row_failed(row: dict) -> bool:
    reasons = [x.strip() for x in (row.get("review_reasons") or "").split(";")]
    return any(r.startswith(ROW_FAILURES) for r in reasons)


def setup_row(row: dict) -> list[SetupField]:
    """The seven setup fields of one agreement, in intake-screen order, formatted for display."""
    out = []
    failed = row_failed(row)
    margin_type = (row.get("margin_type") or "").strip()
    for label, field in SETUP_FIELDS:
        f = SetupField(label, field, "")
        try:
            if field == "borrower_name":
                f.value = row.get("borrower_name") or MISSING
            elif field == "commitment_amount":
                f.value = format_commitment(row.get("commitment_amount", ""))
            elif field == "maturity_date":
                f.value = format_date(row.get("maturity_date", ""))
            elif field == "margin_type":
                f.value = margin_type or MISSING
            elif field == "margin":
                if margin_type == "grid":
                    f.grid = grid_levels(row.get("pricing_grid", ""))
                elif margin_type == "flat":
                    bps = row.get("flat_margin_bps", "")
                    if not bps.strip():
                        raise PageDataError("margin_type is flat but there is no margin")
                    f.value = format_bps(bps)
                    if is_half_bps(bps):
                        f.warning = (f"{f.value} bps is not a whole basis point. Shown exactly as in the "
                                     "agreement, not rounded: confirm the intake screen can take it.")
                else:
                    f.value = MISSING
            elif failed and not (row.get(field) or "").strip():
                f.value = MISSING            # the row failed: a blank is no answer, not covenant-lite
            else:
                f.value = format_ratio(row.get(field, ""), field)
        except PageDataError as e:
            f.error = str(e)
        if f.value == MISSING:
            f.error = f.error or "not extracted: see the flags below"
        out.append(f)
    return out


# ---------------------------------------------------------------- flags

def format_extracted(field: str, raw: str) -> str:
    """The queue's extracted_value in the field table's format."""
    try:
        if field == "commitment_amount":
            return format_commitment(raw)
        if field == "maturity_date":
            return format_date(raw)
        if field in ("max_leverage_ratio", "min_interest_coverage_ratio"):
            return format_ratio(raw, field)
        if field == "margin":
            kind, _, value = raw.partition(": ")
            if kind == "grid":
                return "grid: " + format_grid_inline(value)
            if kind == "flat":
                return f"flat: {format_bps(value)} bps"
            return MISSING
        return raw or MISSING
    except PageDataError as e:
        return f"{raw} (error: {e})"


def is_keyed(line: dict) -> bool:
    """The queue's keyed column, which review_queue.py copies from has_answer_key."""
    return (line.get("keyed") or "").strip().lower() in ("yes", "true")


def key_cell(field: str, raw_key: str, extracted: str, key_loaded: bool) -> tuple[str, bool]:
    """(the key_value cell, whether it differs from the extracted value) for a keyed agreement.
    The key is formatted like extracted_value and compared in that format, so 3.5 and 3.50 match.
    key_loaded: the agreement has any key value in the queue. Then a blank ratio is the key saying
    "no covenant" ('none'); without any key value the whole key is still to come ('awaiting key')."""
    if not key_loaded:
        return AWAITING_KEY, False
    if not (raw_key or "").strip() and field not in ("max_leverage_ratio", "min_interest_coverage_ratio"):
        return AWAITING_KEY, False
    shown = format_extracted(field, raw_key)
    if shown != extracted:
        return MISMATCH + shown, True
    return shown, False


def flag_columns(flags: list[dict]) -> list[str]:
    """The columns to show: key_value only when the agreement is keyed."""
    return KEYED_FLAG_COLUMNS if any("key_value" in fl for fl in flags) else FLAG_COLUMNS


# A sentence ends at . ! or ? followed by space and a word that doesn't start in lower case, or at
# the end of the text. So "Corp., a Delaware corporation" and "2.00:1.00" don't end one, but
# "Inc. \"Closing Date\" means" and "Section 1.01. \"Borrower\"" do.
_SENTENCE_END = re.compile(r"[.!?](?=\s+[^\sa-z]|\s*$)")
_QUOTE_MARKS = '"\u201c\u201d'
# The model writes JSON null as a quote when it has none; that is no quote, not a missing one.
_NO_QUOTE = {"", "null", "none"}
# When a short quote ("3.00:1.00") is in more than one sentence, the one that names the field.
_FIELD_SENTENCE = {
    "max_leverage_ratio": lambda s: "leverage" in s and not re.search(r"bps|basis points|applicable", s),
    "min_interest_coverage_ratio": lambda s: "coverage" in s,
}


def _squashed(text: str) -> tuple[str, list[int]]:
    """The text without quote marks and with runs of space as one, plus each kept char's position.
    The same comparison extract.py uses to check a quote is the agreement's words."""
    chars, where = [], []
    for i, ch in enumerate(text):
        if ch in _QUOTE_MARKS:
            continue
        if ch.isspace():
            if not chars or chars[-1] == " ":
                continue
            ch = " "
        chars.append(ch)
        where.append(i)
    return "".join(chars), where


def quote_sentences(text: str, quote: str) -> list[str]:
    """Every full sentence of the agreement that contains the quote, from the sentence break before
    it to the one after it, never shortened. Empty when the quote isn't in the text."""
    needle = _squashed(quote)[0].strip()
    if not needle:
        return []
    flat, where = _squashed(text)
    ends = [m.start() for m in _SENTENCE_END.finditer(text)]
    found, at = [], flat.find(needle)
    while at != -1:
        start, end = where[at], where[at + len(needle) - 1]          # first and last char of the quote
        before = [e for e in ends if e < start]
        after = [e for e in ends if e >= end]
        sentence = text[(before[-1] + 1 if before else 0):(after[0] + 1 if after else len(text))].strip()
        if sentence not in found:
            found.append(sentence)
        at = flat.find(needle, at + 1)
    return found


def quote_sentence(text: str, quote: str, field: str = "") -> str | None:
    """The sentence to show for a saved quote, or None if the quote isn't in the agreement.
    A quote found in several sentences shows the one that names the field, else all of them."""
    found = quote_sentences(text, quote)
    if not found:
        return None
    named = [s for s in found if _FIELD_SENTENCE.get(field, lambda s: False)(s.lower())]
    return " | ".join(named if len(named) == 1 else found)


def source_quote(line: dict, text: str) -> tuple[str, bool]:
    """(what the page shows as source_quote, whether every saved quote was found in the text).
    Each quote becomes its full sentence; a quote not found is shown exactly as saved."""
    shown, all_found = [], True
    for q in (line.get("quote", ""), line.get("quote_2", "")):
        if q.strip().lower() in _NO_QUOTE:
            continue
        sentence = quote_sentence(text, q, line.get("field", ""))
        if sentence is None:
            all_found = False
        if (sentence or q) not in shown:
            shown.append(sentence or q)
    return " | ".join(shown), all_found


def add_check(checks: str, name: str) -> str:
    names = [c for c in checks.split("; ") if c]
    return "; ".join(names if name in names else names + [name])


def step_group(line: dict, quote_found: bool = True) -> str:
    step = int(line["stopped_at_step"])
    if step <= 3 or not quote_found:
        return "problem"
    if step == 4:
        return "awaiting_answer_key"
    return "other"


def build_flags(agreement_id: str, queue: list[dict], status: dict[tuple[str, str], dict],
                texts: dict[str, str] | None = None) -> list[dict]:
    """Every queue line for one agreement: the seven flag columns (plus key_value when the agreement
    is keyed, see key_cell) and the step and reason.
    Real problems (steps 1-3, or a quote not in the agreement) first, then step 4 (awaiting the
    answer key), then the rest. texts: agreement text by id (default: read from data/)."""
    text = (texts if texts is not None else load_agreement_texts()).get(agreement_id, "")
    order = {"problem": 0, "awaiting_answer_key": 1, "other": 2}
    lines = [q for q in queue if q["agreement_id"] == agreement_id]
    key_loaded = any((q.get("key_value") or "").strip() for q in lines)
    flags = []
    for q in lines:
        quote, found = source_quote(q, text)
        checks = q["failed_check"] if found else add_check(q["failed_check"], "source_quote_found")
        default = "flagged" if q["decision"] == "review" or not found else "clear"
        saved = status.get((agreement_id, q["field"]), {})
        review_status = saved.get("review_status") or default
        extracted = format_extracted(q["field"], q["extracted_value"])
        flag = {
            "agreement_id": agreement_id,
            "field_name": q["field"],
            "extracted_value": extracted,
            "source_quote": quote,
            "failed_check": checks,
            "review_status": review_status,
            "reviewer": "" if review_status == "flagged" else saved.get("reviewer", ""),
            # Not part of the seven columns; the page uses them for grouping and actions.
            "step": int(q["stopped_at_step"]),
            "group": step_group(q, found),
            "reason": q["reason"] if found else q["reason"] + "; saved quote not found in the agreement",
            "corrected_value": saved.get("corrected_value", "") if review_status == "corrected" else "",
        }
        if is_keyed(q):
            flag["key_value"], flag["key_mismatch"] = key_cell(q["field"], q.get("key_value", ""),
                                                               extracted, key_loaded)
        flags.append(flag)
    flags.sort(key=lambda f: (order[f["group"]], f["step"], QUEUE_FIELDS.index(f["field_name"])))
    return flags


# ---------------------------------------------------------------- review actions

_RATIO = re.compile(r"^\d{1,2}(\.\d{1,2})?$")


def check_correction(field: str, value: str) -> str:
    """Normalize a reviewer's corrected value, or raise PageDataError saying what's wrong."""
    v = (value or "").strip()
    if not v:
        raise PageDataError("enter the corrected value")
    if field == "commitment_amount":
        if not re.fullmatch(r"\d{1,3}(,\d{3})*|\d+", v):
            raise PageDataError("commitment: whole USD, digits and thousands commas only, no cents")
        return format_commitment(v)
    if field == "maturity_date":
        return format_date(v)
    if field in ("max_leverage_ratio", "min_interest_coverage_ratio"):
        if v.lower() == NO_COVENANT:
            return NO_COVENANT
        if not _RATIO.match(v):
            raise PageDataError("ratio: a number like 3.50, or 'none' for no covenant")
        return format_ratio(v, field)
    return v


def save_status(agreement_id: str, field_name: str, review_status: str, reviewer: str = "",
                corrected_value: str = "", path: Path | None = None) -> dict:
    """Save one reviewer decision to out/review_status.csv (one line per agreement x field)."""
    if review_status not in STATUSES:
        raise PageDataError(f"review_status must be one of {', '.join(STATUSES)}")
    reviewer = (reviewer or "").strip()
    if review_status in ("confirmed", "corrected") and not reviewer:
        raise PageDataError("enter your name to confirm or correct a value")
    if review_status == "corrected":
        corrected_value = check_correction(field_name, corrected_value)
    else:
        corrected_value = ""
    if review_status == "flagged":
        reviewer = ""
    path = Path(path or STATUS)
    status = load_status(path)
    line = {"agreement_id": agreement_id, "field_name": field_name, "review_status": review_status,
            "reviewer": reviewer, "corrected_value": corrected_value,
            "reviewed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    status[(agreement_id, field_name)] = line
    _write_status(path, [status[k] for k in sorted(status)])
    return line
