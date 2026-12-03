import copy
import csv
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from load_loans import CsvRow, load_csv
from loan_rules import FlatMargin, Loan, PricingGrid

DATA = Path(__file__).resolve().parent.parent / "data" / "hand_checked_loans.csv"

GOOD = {
    "borrower": "Northgate Industrial Holdings, Inc.",
    "commitment_amount": "750000000",
    "maturity_date": "2027-01-15",
    "covenants": {"max_leverage_ratio": "4.00", "min_interest_coverage_ratio": "2.50"},
    "margin": {
        "type": "grid",
        "tiers": [
            {"leverage_threshold": "1.50", "margin_bps": 125},
            {"leverage_threshold": "2.50", "margin_bps": 150},
            {"leverage_threshold": "3.50", "margin_bps": 175},
            {"leverage_threshold": "99.00", "margin_bps": 200},
        ],
    },
}


def with_(path, value):
    d = copy.deepcopy(GOOD)
    *parents, last = path
    node = d
    for p in parents:
        node = node[p]
    node[last] = value
    return d


# --- the answer key ------------------------------------------------------

def test_all_20_hand_checked_loans_load():
    loans, problems = load_csv(DATA)
    assert problems == []
    assert len(loans) == 20


def test_loaded_values_match_answer_key_exactly():
    loans, _ = load_csv(DATA)
    with DATA.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            loan = loans[row["agreement_id"]]
            assert loan.borrower == row["borrower_name"]
            assert loan.commitment_amount == Decimal(row["commitment_amount"])
            assert loan.maturity_date.isoformat() == row["maturity_date"]
            for k in ("max_leverage_ratio", "min_interest_coverage_ratio"):
                expected = Decimal(row[k]) if row[k] else None
                assert getattr(loan.covenants, k) == expected
            if row["margin_type"] == "flat":
                assert isinstance(loan.margin, FlatMargin)
                assert loan.margin.bps == int(row["flat_margin_bps"])
            else:
                assert isinstance(loan.margin, PricingGrid)
                assert len(loan.margin.tiers) == row["pricing_grid"].count("leverage_threshold")


def test_covenant_lite_loans_are_recognised():
    loans, _ = load_csv(DATA)
    lite = sorted(k for k, v in loans.items() if v.covenants.is_covenant_lite)
    assert lite == ["AGR-2026-009", "AGR-2026-017"]


def test_grid_lookup():
    grid = Loan.model_validate(GOOD).margin
    assert grid.margin_for(Decimal("1.00")) == 125
    assert grid.margin_for(Decimal("1.50")) == 150   # threshold is exclusive
    assert grid.margin_for(Decimal("3.49")) == 175
    assert grid.margin_for(Decimal("8.00")) == 200


# --- each rule rejects what breaks it --------------------------------------

BAD = [
    # 1. borrower
    (("borrower",), "", "at least 2"),
    (("borrower",), "X" * 201, "at most 200"),
    (("borrower",), "12345", "letter"),
    (("borrower",), "Acme\tCorp", "control"),
    (("borrower",), "Acme  Corp", "repeated spaces"),
    (("borrower",), None, "string"),
    # 2. commitment
    (("commitment_amount",), "0", "greater than or equal"),
    (("commitment_amount",), "-5000000", "greater than or equal"),
    (("commitment_amount",), "999999", "greater than or equal"),
    (("commitment_amount",), "25000000001", "less than or equal"),
    (("commitment_amount",), "1000000.005", "decimal places"),
    (("commitment_amount",), 750000000.0, "float"),
    (("commitment_amount",), "750m", "decimal"),
    # 3. maturity
    (("maturity_date",), "15/01/2027", "YYYY-MM-DD"),
    (("maturity_date",), "2027-02-30", "date"),
    (("maturity_date",), "2027-01-15T00:00:00", "YYYY-MM-DD"),
    (("maturity_date",), 20270115, "not a number"),
    (("maturity_date",), "1999-12-31", "between"),
    (("maturity_date",), "2061-01-01", "between"),
    # 4. covenants
    (("covenants", "max_leverage_ratio"), "0.25", "greater than or equal"),
    (("covenants", "max_leverage_ratio"), "12.00", "less than or equal"),
    (("covenants", "max_leverage_ratio"), "4.125", "decimal places"),
    (("covenants", "max_leverage_ratio"), 4.0, "float"),
    (("covenants", "min_interest_coverage_ratio"), "0.90", "greater than or equal"),
    (("covenants", "min_interest_coverage_ratio"), "25.00", "less than or equal"),
    (("covenants", "fixed_charge_ratio"), "1.25", "Extra inputs"),
    (("covenants",), {"max_leverage_ratio": "4.00"}, "Field required"),
    # 5a. flat margin
    (("margin",), {"type": "flat", "bps": -10}, "greater than or equal"),
    (("margin",), {"type": "flat", "bps": 2001}, "less than or equal"),
    (("margin",), {"type": "flat", "bps": "187.25"}, "1 decimal place"),
    (("margin",), {"type": "flat", "bps": "187.3"}, "multiple of 0.5"),
    (("margin",), {"type": "flat", "bps": 225.5}, "float"),
    (("margin",), {"type": "flat", "bps": 225.0}, "float"),
    (("margin",), {"type": "floating", "bps": 225}, "expected tags"),
    (("margin",), {"bps": 225}, "discriminator"),
]


@pytest.mark.parametrize("path,value,msg", BAD, ids=[f"{'.'.join(p)}={v!r}"[:60] for p, v, _ in BAD])
def test_rule_rejects(path, value, msg):
    with pytest.raises(ValidationError, match=msg):
        Loan.model_validate(with_(path, value))


def tiers(*pairs):
    return {"type": "grid", "tiers": [{"leverage_threshold": t, "margin_bps": b} for t, b in pairs]}


GRID_BAD = [
    (tiers(("99.00", 200)), "at least 2"),
    (tiers(*[(f"{i}.00", 100 + i) for i in range(1, 11)], ("99.00", 300)), "at most 10"),
    (tiers(("2.50", 150), ("1.50", 125), ("99.00", 200)), "rise strictly"),
    (tiers(("1.50", 125), ("1.50", 150), ("99.00", 200)), "rise strictly"),
    (tiers(("1.50", 150), ("2.50", 125), ("99.00", 200)), "must not fall"),
    (tiers(("1.50", 125), ("2.50", 150), ("50.00", 200)), "catch-all"),
    (tiers(("1.50", 150), ("99.00", 150)), "same margin"),
    (tiers(("0", 125), ("99.00", 200)), "greater than 0"),
    (tiers(("1.50", 125), ("5.00", 150), ("99.00", 200)), "above the 4.00x leverage covenant"),
    ({"type": "grid", "tiers": [{"leverage_threshold": "1.50", "bps": 125}]}, "Field required"),
    (tiers(("1.50", 125.0), ("99.00", 200)), "float"),
]


@pytest.mark.parametrize("grid,msg", GRID_BAD)
def test_grid_rule_rejects(grid, msg):
    with pytest.raises(ValidationError, match=msg):
        Loan.model_validate(with_(("margin",), grid))


def test_missing_field_rejected():
    d = copy.deepcopy(GOOD)
    del d["maturity_date"]
    with pytest.raises(ValidationError, match="Field required"):
        Loan.model_validate(d)


def test_unknown_field_rejected():
    with pytest.raises(ValidationError, match="Extra inputs"):
        Loan.model_validate({**GOOD, "currency": "USD"})


def test_edits_are_rechecked():
    loan = Loan.model_validate(GOOD)
    with pytest.raises(ValidationError):
        loan.commitment_amount = Decimal("0")


# --- CSV row rules ---------------------------------------------------------

CSV_GOOD = {
    "agreement_id": "AGR-2026-004", "borrower_name": "Cedar Ridge Logistics LLC",
    "commitment_amount": "125000000", "maturity_date": "2026-12-31",
    "margin_type": "flat", "flat_margin_bps": "225", "pricing_grid": "",
    "max_leverage_ratio": "3.50", "min_interest_coverage_ratio": "3.00",
    "checked_by": "Priya Raman", "checked_date": "2026-10-20",
}


@pytest.mark.parametrize("change,msg", [
    ({"agreement_id": "2026-004"}, "pattern"),
    ({"agreement_id": "AGR-26-004"}, "pattern"),
    ({"margin_type": "Flat"}, "'flat' or 'grid'"),
    ({"flat_margin_bps": ""}, "flat_margin_bps is blank"),
    ({"pricing_grid": '[{"leverage_threshold": 2.0, "margin_bps": 150}]'}, "also filled in"),
    ({"flat_margin_bps": "225.25"}, "at most one decimal place"),
    ({"margin_type": "grid", "flat_margin_bps": ""}, "pricing_grid is blank"),
])
def test_csv_row_rejects(change, msg):
    with pytest.raises(ValidationError, match=msg):
        CsvRow.model_validate({**CSV_GOOD, **change})


def test_csv_future_year_id_accepted():
    row = CsvRow.model_validate({**CSV_GOOD, "agreement_id": "AGR-2027-001"})
    assert row.agreement_id == "AGR-2027-001"


def test_csv_bad_grid_json_rejected():
    row = CsvRow.model_validate({**CSV_GOOD, "margin_type": "grid", "flat_margin_bps": "",
                                 "pricing_grid": "[{leverage: 1.5}"})
    with pytest.raises(ValueError, match="not valid JSON"):
        row.to_loan()


def test_csv_duplicate_id_rejected(tmp_path):
    lines = DATA.read_text(encoding="utf-8").splitlines()
    bad = tmp_path / "dup.csv"
    bad.write_text("\n".join(lines + [lines[1]]) + "\n", encoding="utf-8")
    loans, problems = load_csv(bad)
    assert len(loans) == 20
    assert problems and "duplicate" in problems[0][2]


def test_csv_wrong_header_rejected(tmp_path):
    lines = DATA.read_text(encoding="utf-8").splitlines()
    bad = tmp_path / "header.csv"
    bad.write_text("\n".join([lines[0].replace("borrower_name", "borrower")] + lines[1:]) + "\n",
                   encoding="utf-8")
    with pytest.raises(SystemExit, match="expected"):
        load_csv(bad)


def test_loader_exits_1_when_a_row_fails(tmp_path, capsys):
    from load_loans import main
    lines = DATA.read_text(encoding="utf-8").splitlines()
    bad = tmp_path / "bad.csv"
    bad.write_text("\n".join([lines[0], lines[2].replace("125000000", "0")]) + "\n", encoding="utf-8")
    assert main(["load_loans.py", str(bad)]) == 1
    out = capsys.readouterr().out
    assert "0 loaded, 1 rejected" in out and "line 2 AGR-2026-004" in out
    assert main(["load_loans.py", str(DATA)]) == 0


def test_half_basis_points_allowed():
    loan = Loan.model_validate(with_(("margin",), {"type": "flat", "bps": "187.5"}))
    assert loan.margin.bps == Decimal("187.5")
    grid = Loan.model_validate(with_(("margin",), tiers(("1.50", "112.5"), ("99.00", "137.5")))).margin
    assert grid.margin_for(Decimal("1.00")) == Decimal("112.5")
