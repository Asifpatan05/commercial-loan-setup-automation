"""Build a loan row for every credit agreement.

Sends each agreement's text to a free model on OpenRouter, checks every
answer against the agreement's own words, runs it through the loan rules,
and flags anything a person should look at.

Usage (in the Codespace, with the OPENROUTER_API_KEY secret set):
    python extract.py                         # all agreements
    python extract.py --only AGR-2026-019     # one agreement
    python extract.py --model some/other-model:free   # try a different model

Outputs:
    out/raw/<agreement_id>.json   the model's raw answer (saved as it arrives)
    out/loan_rows.csv             one row per agreement, with quotes and review flags

The model is fixed (not the openrouter/free router), so runs are repeatable.
Answers already in out/raw/ are reused only if that same model gave them, so
a rerun after a rate-limit stop only calls the model for agreements that are
still missing. Pass --refresh to ask again anyway.

The API key is read only from the OPENROUTER_API_KEY environment variable
(a Codespaces secret). It is never written to code or files.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import ValidationError

from loan_rules import FlatMargin, Loan

ROOT = Path(__file__).resolve().parent
AGREEMENTS = ROOT / "data" / "new_agreements_jul_nov_2026.csv"
PROMPT = ROOT / "prompts" / "extraction_system_prompt.md"
OUT = ROOT / "out"
API_URL = "https://openrouter.ai/api/v1/chat/completions"
# One fixed free model so every run is repeatable. Override with --model or OPENROUTER_MODEL.
DEFAULT_MODEL = os.environ.get("OPENROUTER_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free")
PAUSE_SECONDS = 4  # free models allow about 20 requests a minute

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
            "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}

ROW_COLUMNS = [
    "agreement_id", "borrower_name", "commitment_amount", "maturity_date",
    "margin_type", "flat_margin_bps", "pricing_grid",
    "max_leverage_ratio", "min_interest_coverage_ratio",
    "needs_review", "review_reasons", "model",
    "borrower_quote", "commitment_quote", "maturity_quote", "closing_date_quote",
    "leverage_ratio_name", "leverage_quote", "coverage_quote", "margin_quote", "margin_quote_2",
]


class RateLimited(Exception):
    pass


def same_model(answered: str, wanted: str) -> bool:
    """True if a saved answer came from the model we're asking for now."""
    base = lambda m: m.split(":")[0].strip().lower()
    return base(answered) == base(wanted)


# ---------------------------------------------------------------------------
# Calling the model
# ---------------------------------------------------------------------------
def call_model(text: str, model: str, key: str) -> dict:
    body = {
        "model": model,
        "temperature": 0,
        # Reasoning models can think until they run out of room and never answer.
        "reasoning": {"effort": "low"},
        "max_tokens": 16000,
        "messages": [
            {"role": "system", "content": PROMPT.read_text(encoding="utf-8")},
            {"role": "user", "content": text},
        ],
    }
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "X-Title": "commercial-loan-setup-automation",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        if e.code == 429:
            raise RateLimited(detail) from None
        raise RuntimeError(f"OpenRouter HTTP {e.code}: {detail}") from None


def _repair_quotes(s: str) -> str:
    """Escape stray double quotes the model copied from the agreement.

    Models copy defined terms like "Applicable Margin" into a JSON string
    without escaping them. Each time the parser stops just after such a
    quote, escape that quote and try again. Only quote marks change.
    """
    for _ in range(50):
        try:
            json.loads(s)
            return s
        except json.JSONDecodeError as e:
            if not e.msg.startswith(("Expecting ',' delimiter", "Expecting ':' delimiter")):
                raise
            i = s.rfind('"', 0, e.pos)
            if i <= 0 or s[i - 1] == "\\":
                raise
            s = s[:i] + '\\"' + s[i + 1:]
    raise ValueError("too many stray quotes to repair")


def parse_answer(raw: dict) -> dict:
    """Pull the JSON object out of the model's reply, tolerating ``` fences
    and unescaped quote marks copied from the agreement."""
    choice = raw["choices"][0]
    content = choice["message"].get("content") or ""
    m = re.search(r"\{.*\}", content, re.S)
    if not m:
        if choice.get("finish_reason") == "length":
            raise ValueError("model ran out of room before answering (finish_reason=length)")
        raise ValueError("reply has no JSON object")
    return json.loads(_repair_quotes(m.group(0)))


def has_answer(raw: dict) -> bool:
    """A saved reply is worth reusing only if it contains an answer."""
    try:
        return bool(re.search(r"\{.*\}", raw["choices"][0]["message"].get("content") or "", re.S))
    except (KeyError, IndexError, TypeError):
        return False


# ---------------------------------------------------------------------------
# Checking the answer against the agreement's own words
# ---------------------------------------------------------------------------
def _squash(s: str) -> str:
    """Compare words, not quote marks or spacing: the model may drop the
    quotes around a defined term like "Applicable Margin"."""
    return re.sub(r"\s+", " ", s.replace('"', "").replace("\u201c", "").replace("\u201d", "")).strip()


def quote_found(quote, text: str) -> bool:
    return bool(quote) and _squash(quote) in _squash(text)


def _num(s) -> Decimal | None:
    try:
        return Decimal(str(s).replace(",", "").replace("$", ""))
    except (InvalidOperation, TypeError):
        return None


def _date_in(quote: str) -> date | None:
    m = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", quote or "")
    return datetime.strptime(m.group(1), "%B %d, %Y").date() if m else None


def _add_years(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + n, day=28)


def amount_in_quote(value, quote: str) -> bool:
    v = _num(value)
    if v is None or not quote:
        return False
    for m in re.finditer(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", quote):
        n = _num(m.group(1))
        mult = {"million": 10**6, "billion": 10**9}.get((m.group(2) or "").lower(), 1)
        if n is not None and n * mult == v:
            return True
    return False


def ratio_in_quote(value, quote: str) -> bool:
    v = _num(value)
    return v is not None and bool(quote) and any(
        _num(x) == v for x in re.findall(r"(\d+\.\d+)\s*(?::|to)\s*1\.00", quote)
    )


def bps_in_quote(bps, quote: str) -> bool:
    """187.5 bps may be written 187.5 bps or 1.875%."""
    v = _num(bps)
    if v is None or not quote:
        return False
    nums = [_num(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:bps|basis points)", quote)]
    pct = [_num(x) * 100 for x in re.findall(r"(\d+(?:\.\d+)?)%", quote)]
    return v in nums + pct


def check(agreement: dict, ans: dict) -> tuple[dict, list[str]]:
    """Turn an answer into a loan-rules dict plus the reasons a person should look."""
    text = agreement["agreement_text"]
    reasons: list[str] = []
    g = lambda k: ans.get(k) or {}

    # Every quote must be the agreement's exact words.
    for field in ("borrower", "commitment_amount", "maturity_date", "max_leverage_ratio",
                  "min_interest_coverage_ratio", "margin"):
        q = g(field).get("quote")
        if g(field).get("value", g(field).get("type")) is not None and not quote_found(q, text):
            reasons.append(f"{field}: quote not found in agreement")
    q2 = g("margin").get("quote_2")
    if q2 and not quote_found(q2, text):
        reasons.append("margin: quote_2 not found in agreement")

    for field in ("borrower", "commitment_amount", "maturity_date"):
        if not g(field).get("value"):
            reasons.append(f"{field}: none found")

    # Each value must match its own quote.
    b = g("borrower")
    if b.get("value") and b.get("quote") and b["value"] not in b["quote"]:
        reasons.append("borrower: value not in its quote")
    title = re.search(r"among (.+?) and ", agreement.get("agreement_title", ""))
    if title and b.get("value") and title.group(1).rstrip(".") != b["value"].rstrip("."):
        reasons.append(f"borrower: title says {title.group(1)!r}")

    c = g("commitment_amount")
    if c.get("value") and not amount_in_quote(c["value"], c.get("quote")):
        reasons.append("commitment_amount: value doesn't match its quote")

    mat = g("maturity_date")
    mq = mat.get("quote") or ""
    anniv = re.search(r"(\w+) anniversary of the Closing Date", mq)
    if anniv:
        closing = _date_in(g("closing_date").get("quote")) or _date_in(
            (re.search(r'"Closing Date" means [^"]+', text) or [""])[0])
        n = ORDINALS.get(anniv.group(1).lower())
        if closing and n:
            computed = _add_years(closing, n).isoformat()
            if mat.get("value") != computed:
                reasons.append(f"maturity_date: model said {mat.get('value')}, computed {computed}")
            mat = {**mat, "value": computed}
            reasons.append(f"maturity_date: computed as Closing Date + {n} years")
        else:
            reasons.append("maturity_date: anniversary wording but no Closing Date found")
    elif mat.get("value"):
        d = _date_in(mq)
        if not d or d.isoformat() != mat["value"]:
            reasons.append("maturity_date: value doesn't match its quote")

    for field in ("max_leverage_ratio", "min_interest_coverage_ratio"):
        f = g(field)
        if f.get("value") and not ratio_in_quote(f["value"], f.get("quote")):
            reasons.append(f"{field}: value doesn't match its quote")
        if not f.get("value"):
            reasons.append(f"{field}: none found (covenant-lite?)")

    m = g("margin")
    mq_all = " ".join(x for x in (m.get("quote"), m.get("quote_2")) if x)
    if m.get("type") == "flat":
        if not bps_in_quote(m.get("bps"), mq_all):
            reasons.append("margin: bps doesn't match its quote")
        margin = {"type": "flat", "bps": m.get("bps")}
    else:
        tiers = m.get("tiers") or []
        for t in tiers:
            if not bps_in_quote(t.get("margin_bps"), mq_all):
                reasons.append(f"margin: tier {t.get('margin_bps')} bps not in its quote")
        margin = {"type": "grid", "tiers": tiers}

    # Wording that needs a person whatever the model said.
    if re.search(r"\bamend", text, re.I):
        reasons.append("agreement contains an amendment; confirm it's applied")
    if "Base Rate Loans" in text:
        reasons.append("agreement gives SOFR and Base Rate margins; SOFR used")

    loan = {
        "borrower": b.get("value"),
        "commitment_amount": c.get("value"),
        "maturity_date": mat.get("value"),
        "covenants": {
            "max_leverage_ratio": g("max_leverage_ratio").get("value"),
            "min_interest_coverage_ratio": g("min_interest_coverage_ratio").get("value"),
        },
        "margin": margin,
    }
    return loan, reasons


# ---------------------------------------------------------------------------
# Building the row
# ---------------------------------------------------------------------------
def _fmt(d) -> str:
    if d is None:
        return ""
    s = format(Decimal(d), "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def build_row(agreement: dict, raw: dict | None, error: str | None = None) -> dict:
    row = {k: "" for k in ROW_COLUMNS}
    row["agreement_id"] = agreement["agreement_id"]
    reasons: list[str] = []
    if error:
        reasons.append(error)
    ans = None
    if raw is not None:
        row["model"] = raw.get("model", "")
        try:
            ans = parse_answer(raw)
        except (ValueError, KeyError, IndexError, json.JSONDecodeError) as e:
            reasons.append(f"model reply unreadable: {e}")

    if ans is not None:
        loan_dict, more = check(agreement, ans)
        reasons += more
        g = lambda k: ans.get(k) or {}
        row.update({
            "borrower_quote": g("borrower").get("quote") or "",
            "commitment_quote": g("commitment_amount").get("quote") or "",
            "maturity_quote": g("maturity_date").get("quote") or "",
            "closing_date_quote": g("closing_date").get("quote") or "",
            "leverage_ratio_name": g("max_leverage_ratio").get("ratio_name") or "",
            "leverage_quote": g("max_leverage_ratio").get("quote") or "",
            "coverage_quote": g("min_interest_coverage_ratio").get("quote") or "",
            "margin_quote": g("margin").get("quote") or "",
            "margin_quote_2": g("margin").get("quote_2") or "",
        })
        try:
            loan = Loan.model_validate(loan_dict)
        except ValidationError as e:
            for err in e.errors():
                where = ".".join(str(p) for p in err["loc"])
                reasons.append(f"rule failed: {where}: {err['msg']}")
            loan = None
        if loan is not None:
            cov = loan.covenants
            row.update({
                "borrower_name": loan.borrower,
                "commitment_amount": _fmt(loan.commitment_amount),
                "maturity_date": loan.maturity_date.isoformat(),
                "max_leverage_ratio": "" if cov.max_leverage_ratio is None else f"{cov.max_leverage_ratio:.2f}",
                "min_interest_coverage_ratio": "" if cov.min_interest_coverage_ratio is None else f"{cov.min_interest_coverage_ratio:.2f}",
            })
            if isinstance(loan.margin, FlatMargin):
                row.update(margin_type="flat", flat_margin_bps=_fmt(loan.margin.bps))
            else:
                row.update(margin_type="grid", pricing_grid=json.dumps(
                    [{"leverage_threshold": f"{t.leverage_threshold:.2f}", "margin_bps": _fmt(t.margin_bps)}
                     for t in loan.margin.tiers]))

    row["needs_review"] = "true" if reasons else "false"
    row["review_reasons"] = "; ".join(reasons)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--only", action="append", help="agreement_id to run (repeatable)")
    ap.add_argument("--refresh", action="store_true", help="ignore saved answers and ask again")
    args = ap.parse_args(argv)

    key = os.environ.get("OPENROUTER_API_KEY")
    agreements = list(csv.DictReader(AGREEMENTS.open(encoding="utf-8")))
    if args.only:
        agreements = [a for a in agreements if a["agreement_id"] in set(args.only)]
    raw_dir = OUT / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    rows, stopped = [], None
    for a in agreements:
        path = raw_dir / f"{a['agreement_id']}.json"
        raw, err = None, None
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if (saved is not None and not args.refresh and has_answer(saved)
                and same_model(saved.get("model", ""), args.model)):
            raw = saved
        elif stopped:
            err = "not run yet: " + stopped
        elif not key:
            sys.exit("OPENROUTER_API_KEY is not set. Add it as a Codespaces secret and restart the Codespace.")
        else:
            print(f"{a['agreement_id']}: asking {args.model} ...", flush=True)
            try:
                raw = call_model(a["agreement_text"], args.model, key)
                path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
                time.sleep(PAUSE_SECONDS)
            except RateLimited:
                stopped = "OpenRouter rate limit reached; rerun later and finished ones are reused"
                err = "not run yet: " + stopped
                print(stopped, flush=True)
            except RuntimeError as e:
                err = f"model call failed: {e}"
                print(err, flush=True)
        rows.append(build_row(a, raw, err))

    out_csv = OUT / "loan_rows.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ROW_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    clean = sum(r["needs_review"] == "false" for r in rows)
    shown = out_csv.relative_to(ROOT) if out_csv.is_relative_to(ROOT) else out_csv
    print(f"\n{len(rows)} rows written to {shown}: "
          f"{clean} clean, {len(rows) - clean} need review")
    for r in rows:
        if r["needs_review"] == "true":
            print(f"  {r['agreement_id']}: {r['review_reasons']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
