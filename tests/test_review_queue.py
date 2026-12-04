"""Tests for review_queue.py. Offline; no real accuracy numbers."""
import csv
from collections import Counter
from pathlib import Path

import pytest

import review_queue as rq

ROOT = Path(__file__).resolve().parent.parent
AGREEMENTS = list(csv.DictReader((ROOT / "data" / "new_agreements_jul_nov_2026.csv").open(encoding="utf-8")))
ROWS = {r["agreement_id"]: r for r in csv.DictReader((ROOT / "out" / "loan_rows.csv").open(encoding="utf-8"))}
ALL_FIELDS = {"borrower_name", "commitment_amount", "maturity_date", "max_leverage_ratio",
              "min_interest_coverage_ratio", "margin_flat", "margin_grid"}


def cell(queue, aid, field):
    return next(c for c in queue if c["agreement_id"] == aid and c["field"] == field)


def test_today_counts_match_the_worked_out_rule():
    queue = rq.build(AGREEMENTS, ROWS, set(), {})
    steps = Counter(c["stopped_at_step"] for c in queue)
    assert len(queue) == 240
    assert (steps[1], steps[2], steps[3], steps[4], steps[5], steps[6]) == (12, 25, 9, 194, 0, 0)
    assert all(c["decision"] == "review" for c in queue)


def test_failed_row_and_amendment_stop_the_whole_row():
    queue = rq.build(AGREEMENTS, ROWS, ALL_FIELDS, {})
    for aid in ("AGR-2026-016", "AGR-2026-019"):
        assert {cell(queue, aid, f)["stopped_at_step"] for f in rq.FIELDS} == {1}
    assert "amendment" in cell(queue, "AGR-2026-019", "borrower_name")["reason"]


def test_grid_margin_is_always_reviewed():
    queue = rq.build(AGREEMENTS, ROWS, ALL_FIELDS, {})
    c = cell(queue, "AGR-2026-004", "margin")
    assert c["stopped_at_step"] == 2 and c["quote"]          # the grid quote is there for the reviewer


def test_named_reasons_hit_only_their_field():
    queue = rq.build(AGREEMENTS, ROWS, ALL_FIELDS, {})
    assert cell(queue, "AGR-2026-026", "min_interest_coverage_ratio")["stopped_at_step"] == 3
    assert cell(queue, "AGR-2026-026", "max_leverage_ratio")["stopped_at_step"] == 6
    assert cell(queue, "AGR-2026-012", "margin")["stopped_at_step"] == 3      # SOFR / Base Rate
    assert cell(queue, "AGR-2026-001", "maturity_date")["stopped_at_step"] == 3
    assert cell(queue, "AGR-2026-001", "maturity_date")["quote_2"]            # closing date quote


def test_earned_field_is_auto_accepted_on_unkeyed_rows():
    queue = rq.build(AGREEMENTS, ROWS, {"commitment_amount"}, {})
    c = cell(queue, "AGR-2026-002", "commitment_amount")                     # not keyed
    assert (c["stopped_at_step"], c["decision"]) == (6, "auto-accept")
    assert cell(queue, "AGR-2026-002", "borrower_name")["stopped_at_step"] == 4


def test_keyed_rows_must_match_the_key():
    key = {"AGR-2026-003": dict(ROWS["AGR-2026-003"])}
    queue = rq.build(AGREEMENTS, ROWS, {"commitment_amount", "borrower_name"}, key)
    assert cell(queue, "AGR-2026-003", "commitment_amount")["decision"] == "auto-accept"
    key["AGR-2026-003"]["commitment_amount"] = "1"
    queue = rq.build(AGREEMENTS, ROWS, {"commitment_amount"}, key)
    c = cell(queue, "AGR-2026-003", "commitment_amount")
    assert c["stopped_at_step"] == 5 and c["key_value"] == "1"
    # A keyed agreement with no key row isn't auto-accepted.
    assert cell(queue, "AGR-2026-001", "commitment_amount")["stopped_at_step"] == 5


@pytest.mark.parametrize("decision", ["review (provisional key: not used for auto-accept)",
                                      "review (key doesn't match these loans)", "review"])
def test_only_auto_accept_decisions_count(tmp_path, decision):
    p = tmp_path / "acc.csv"
    p.write_text("field,decision\ncommitment_amount," + decision + "\n", encoding="utf-8")
    assert rq.load_accepted(p) == set()


def test_steps_1_to_3_are_listed_first(tmp_path):
    out = tmp_path / "q.csv"
    rq.main(["--out", str(out)])
    steps = [int(r["stopped_at_step"]) for r in csv.DictReader(out.open())]
    assert all(s <= 3 for s in steps[:46]) and all(s > 3 for s in steps[46:])


def test_failed_check_lists_every_check_for_the_cell_without_changing_the_step():
    queue = rq.build(AGREEMENTS, ROWS, set(), {})
    c = cell(queue, "AGR-2026-016", "borrower_name")
    assert c["stopped_at_step"] == 1                                  # still the first step that stops it
    assert c["reason"].startswith("Row stopped: rule failed")
    assert c["failed_check"] == "rule_failed; borrower_title_mismatch"
    assert cell(queue, "AGR-2026-016", "commitment_amount")["failed_check"] == "rule_failed"
    # One problem only: one check name. Step 4 lines keep their single check.
    assert cell(queue, "AGR-2026-001", "margin")["failed_check"] == "pricing_grid_levels_complete"
    assert cell(queue, "AGR-2026-002", "borrower_name")["failed_check"] == "awaiting_answer_key"
