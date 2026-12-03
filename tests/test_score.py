"""Tests for score.py using small made-up keys. No real accuracy numbers here."""
import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest

import score
from score import decide, score as run_score

ROWS = Path(__file__).resolve().parent.parent / "out" / "loan_rows.csv"
KEY = Path(__file__).resolve().parent.parent / "data" / "hand_checked_loans.csv"


def loan_rows():
    return list(csv.DictReader(ROWS.open(encoding="utf-8")))


def key_from_rows(ids):
    """A key that agrees exactly with the rows, written in the answer key's own format."""
    out = []
    for r in loan_rows():
        if r["agreement_id"] not in ids:
            continue
        k = {c: r[c] for c in ["agreement_id", "borrower_name", "commitment_amount", "maturity_date",
                               "margin_type", "flat_margin_bps", "pricing_grid",
                               "max_leverage_ratio", "min_interest_coverage_ratio"]}
        if k["pricing_grid"]:   # key style: JSON numbers, not strings
            k["pricing_grid"] = json.dumps([{"leverage_threshold": float(t["leverage_threshold"]),
                                             "margin_bps": float(t["margin_bps"])}
                                            for t in json.loads(k["pricing_grid"])])
        k["commitment_amount"] += ".00"
        k["borrower_name"] = k["borrower_name"].rstrip(".")
        out.append(k)
    return out


CLEAN_GRID = ["AGR-2026-004", "AGR-2026-007", "AGR-2026-010"]
CLEAN_FLAT = ["AGR-2026-002", "AGR-2026-013"]


def by_field(results):
    return {r["field"]: r for r in results}


def test_format_differences_are_not_errors():
    res, mm, sanity, missing = run_score(key_from_rows(CLEAN_GRID + CLEAN_FLAT), loan_rows())
    assert sanity == 1 and missing == []
    res = by_field(res)
    for f in ["borrower_name", "commitment_amount", "maturity_date", "max_leverage_ratio", "min_interest_coverage_ratio"]:
        assert res[f]["correct"] == 5 and res[f]["wrong"] == 0, mm
    assert (res["margin_grid"]["correct"], res["margin_flat"]["correct"]) == (3, 2)


def test_blank_margin_cells_are_not_matches():
    key = key_from_rows(["AGR-2026-004"])          # a grid loan
    key[0]["margin_type"] = "flat"                 # key says flat with the same blank grid cell
    key[0]["flat_margin_bps"] = "150"
    key[0]["pricing_grid"] = ""
    res = by_field(run_score(key, loan_rows())[0])
    assert res["margin_flat"]["wrong"] == 1 and res["margin_flat"]["correct"] == 0
    assert res["margin_grid"]["keyed"] == 0


def test_failed_row_is_no_answer_not_wrong():
    key = key_from_rows(["AGR-2026-002"])
    key[0]["agreement_id"] = "AGR-2026-016"        # 016 failed the rules: every loan field blank
    res = by_field(run_score(key, loan_rows())[0])
    assert res["maturity_date"]["no_answer"] == 1 and res["maturity_date"]["wrong"] == 0
    assert res["maturity_date"]["precision"] is None


def test_blank_covenant_is_an_answer():
    key = key_from_rows(["AGR-2026-002"])
    key[0]["min_interest_coverage_ratio"] = ""     # key says covenant-lite, row says 3.00
    res = by_field(run_score(key, loan_rows())[0])
    assert res["min_interest_coverage_ratio"]["wrong"] == 1


def test_half_bps_gap_is_noted():
    key = key_from_rows(["AGR-2026-012"])          # row: flat 187.5
    key[0]["flat_margin_bps"] = "187"
    _, mm, _, _ = run_score(key, loan_rows())
    m = [x for x in mm if x["field"] == "margin_flat"][0]
    assert m["outcome"] == "wrong" and "half-bps" in m["note"]


def test_wrong_value_is_wrong():
    key = key_from_rows(["AGR-2026-002"])
    key[0]["commitment_amount"] = "350000000"
    res = by_field(run_score(key, loan_rows())[0])
    assert res["commitment_amount"]["wrong"] == 1 and res["borrower_name"]["correct"] == 1


def test_stage1_key_is_recognised_as_other_loans():
    key = list(csv.DictReader(KEY.open(encoding="utf-8")))
    _, _, sanity, _ = run_score(key, loan_rows())
    assert sanity < score.KEY_SANITY_MIN


@pytest.mark.parametrize("answered,correct,trusted,official,expected", [
    (20, 20, True, True, "auto-accept"),
    (20, 19, True, True, "auto-accept"),        # 95.0%
    (20, 18, True, True, "review"),             # 90%
    (18, 18, True, True, "review (only 18"),    # too few scored to trust
    (20, 20, False, True, "review (key doesn't match"),
    (20, 20, True, False, "review (provisional"),
])
def test_decision(answered, correct, trusted, official, expected):
    r = {"answered": answered, "precision": Decimal(correct) / answered}
    assert decide(r, trusted, official).startswith(expected)


def test_cli_writes_reports(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(score, "ROOT", tmp_path)
    k = tmp_path / "k.csv"
    rows = key_from_rows(CLEAN_FLAT)
    with k.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    assert score.main(["--key", str(k), "--rows", str(ROWS), "--provisional"]) == 0
    assert (tmp_path / "reports" / "accuracy_k.csv").exists()
    assert "provisional key" in capsys.readouterr().out


def test_one_wrong_tier_makes_the_whole_grid_wrong_and_grids_always_review():
    key = key_from_rows(["AGR-2026-019"])
    tiers = json.loads(key[0]["pricing_grid"])
    tiers[-1]["margin_bps"] = 175.0                    # the pre-amendment top tier
    key[0]["pricing_grid"] = json.dumps(tiers)
    res = by_field(run_score(key, loan_rows())[0])
    assert res["margin_grid"]["wrong"] == 1
    perfect = {"field": "margin_grid", "answered": 20, "precision": Decimal(1)}
    assert decide(perfect, True, True) == "review (pricing grids are always reviewed)"
