"""Offline tests for extract.py: fake model answers, no network."""
import csv
import json
from pathlib import Path

import pytest

from extract import build_row

DATA = Path(__file__).resolve().parent.parent / "data" / "new_agreements_jul_nov_2026.csv"
AGREEMENTS = {a["agreement_id"]: a for a in csv.DictReader(DATA.open(encoding="utf-8"))}


def reply(answer, model="test/model:free"):
    return {"model": model, "choices": [{"message": {"content": json.dumps(answer)}}]}


def cov(lev, lev_q, cov_v, cov_q):
    return {
        "max_leverage_ratio": {"value": lev, "ratio_name": "x", "quote": lev_q},
        "min_interest_coverage_ratio": {"value": cov_v, "ratio_name": "y", "quote": cov_q},
    }


ANS_002 = {
    "borrower": {"value": "Redstone Aggregates Corp.", "quote": '"Company" means Redstone Aggregates Corp., a Texas corporation.'},
    "commitment_amount": {"value": "300000000", "quote": "aggregate principal amount of $300,000,000"},
    "closing_date": {"value": None, "quote": None},
    "maturity_date": {"value": "2031-07-07", "quote": '"Term Loan Maturity Date" means July 7, 2031.'},
    **cov("3.50", "Consolidated Leverage Ratio to exceed 3.50:1.00",
          "3.00", "Consolidated Interest Coverage Ratio to be less than 3.00:1.00"),
    "margin": {"type": "flat", "bps": "175", "quote": '"Applicable Rate" means 175 basis points per annum.'},
}


def test_clean_flat_row():
    row = build_row(AGREEMENTS["AGR-2026-002"], reply(ANS_002))
    assert row["needs_review"] == "false", row["review_reasons"]
    assert (row["borrower_name"], row["commitment_amount"], row["maturity_date"]) == \
        ("Redstone Aggregates Corp.", "300000000", "2031-07-07")
    assert (row["margin_type"], row["flat_margin_bps"]) == ("flat", "175")
    assert (row["max_leverage_ratio"], row["min_interest_coverage_ratio"]) == ("3.50", "3.00")
    assert row["model"] == "test/model:free"


def test_anniversary_maturity_is_computed_and_flagged():
    a = AGREEMENTS["AGR-2026-001"]
    ans = {
        "borrower": {"value": "Calloway Specialty Chemicals, Inc.", "quote": '"Borrower" means Calloway Specialty Chemicals, Inc.'},
        "commitment_amount": {"value": "500000000", "quote": '"Revolving Commitments" means $500,000,000.'},
        "closing_date": {"value": "2026-07-02", "quote": '"Closing Date" means July 2, 2026.'},
        "maturity_date": {"value": "2031-07-01", "quote": '"Maturity Date" means the fifth anniversary of the Closing Date.'},
        **cov("3.75", "Total Net Leverage Ratio not to exceed 3.75:1.00", "3.00", "Interest Coverage Ratio not less than 3.00:1.00"),
        "margin": {"type": "grid", "tiers": [
            {"leverage_threshold": "1.00", "margin_bps": "100"}, {"leverage_threshold": "2.00", "margin_bps": "125"},
            {"leverage_threshold": "3.00", "margin_bps": "150"}, {"leverage_threshold": "99.00", "margin_bps": "175"}],
            "quote": 'Level 1, Total Net Leverage Ratio < 1.00:1.00, 100 bps; Level 2, < 2.00:1.00, 125 bps; Level 3, < 3.00:1.00, 150 bps; Level 4, >= 3.00:1.00, 175 bps.'},
    }
    row = build_row(a, reply(ans))
    assert row["maturity_date"] == "2031-07-02"          # model's off-by-one is overridden
    assert "model said 2031-07-01, computed 2031-07-02" in row["review_reasons"]
    assert row["margin_type"] == "grid" and json.loads(row["pricing_grid"])[-1] == \
        {"leverage_threshold": "99.00", "margin_bps": "175"}


def test_percent_margin_becomes_half_bps_and_base_rate_flagged():
    a = AGREEMENTS["AGR-2026-012"]
    ans = {
        "borrower": {"value": "Ellery Grove Foods, Inc.", "quote": '"Borrower" means Ellery Grove Foods, Inc.'},
        "commitment_amount": {"value": "275000000", "quote": '"Aggregate Revolving Commitments" means $275,000,000.'},
        "closing_date": {"value": None, "quote": None},
        "maturity_date": {"value": "2031-08-11", "quote": '"Revolving Maturity Date" means August 11, 2031.'},
        **cov("3.50", "Maximum Consolidated Leverage Ratio: 3.50:1.00", "3.00", "Minimum Consolidated Interest Coverage Ratio: 3.00:1.00"),
        "margin": {"type": "flat", "bps": "187.5", "quote": '"Applicable Margin" means 1.875% per annum for SOFR Loans'},
    }
    row = build_row(a, reply(ans))
    assert row["flat_margin_bps"] == "187.5"
    assert row["review_reasons"] == "agreement gives SOFR and Base Rate margins; SOFR used"


def test_amendment_must_be_applied():
    a = AGREEMENTS["AGR-2026-019"]
    grid_q = 'Level I, Leverage Ratio < 2.00:1.00, 125 bps; Level II, >= 2.00:1.00 and < 3.00:1.00, 150 bps; Level III, >= 3.00:1.00, 175 bps.'
    base = {
        "borrower": {"value": "Harbor Point Logistics LLC", "quote": '"Borrower" means Harbor Point Logistics LLC.'},
        "commitment_amount": {"value": "550000000", "quote": '"Aggregate Commitments" means $550,000,000.'},
        "closing_date": {"value": None, "quote": None},
        "maturity_date": {"value": "2031-09-03", "quote": '"Maturity Date" means September 3, 2031.'},
        **cov("3.75", "Leverage Ratio not to exceed 3.75:1.00", "3.00", "Interest Coverage Ratio not less than 3.00:1.00"),
    }
    tiers = lambda top: [{"leverage_threshold": "2.00", "margin_bps": "125"},
                         {"leverage_threshold": "3.00", "margin_bps": "150"},
                         {"leverage_threshold": "99.00", "margin_bps": top}]
    good = build_row(a, reply({**base, "margin": {"type": "grid", "tiers": tiers("200"), "quote": grid_q,
                                                  "quote_2": "Level III is replaced as follows: >= 3.00:1.00, 200 bps."}}))
    assert json.loads(good["pricing_grid"])[-1]["margin_bps"] == "200"
    assert "amendment" in good["review_reasons"]
    # Title says "LLC" with no punctuation difference, so no borrower flag.
    assert "borrower" not in good["review_reasons"]


def test_invented_quote_and_wrong_value_are_flagged():
    bad = json.loads(json.dumps(ANS_002))
    bad["commitment_amount"] = {"value": "350000000", "quote": "aggregate principal amount of $300,000,000"}
    bad["borrower"]["quote"] = '"Company" means Redstone Aggregates Corporation'
    row = build_row(AGREEMENTS["AGR-2026-002"], reply(bad))
    assert row["needs_review"] == "true"
    assert "borrower: quote not found in agreement" in row["review_reasons"]
    assert "commitment_amount: value doesn't match its quote" in row["review_reasons"]


def test_title_and_definition_disagree():
    a = AGREEMENTS["AGR-2026-016"]
    ans = {
        "borrower": {"value": "Harlow Industrial Supply Corporation", "quote": '"Borrower" means Harlow Industrial Supply Corporation, a Delaware corporation.'},
        "commitment_amount": {"value": "300000000", "quote": '"Revolving Credit Commitments" means $300,000,000.'},
        "closing_date": {"value": None, "quote": None},
        "maturity_date": {"value": "2031-08-25", "quote": '"Revolving Termination Date" means August 25, 2031.'},
        **cov("3.75", "Consolidated Leverage Ratio shall not exceed 3.75:1.00", "3.00", "Consolidated Interest Coverage Ratio shall not be less than 3.00:1.00"),
        "margin": {"type": "flat", "bps": "125", "quote": "Level I, Consolidated Leverage Ratio < 2.00:1.00, 125 bps"},
    }
    row = build_row(a, reply(ans))
    assert "title says 'Harlow Industrial Supply, Inc.'" in row["review_reasons"]


def test_rule_failure_is_a_review_reason_not_a_crash():
    bad = json.loads(json.dumps(ANS_002))
    bad["max_leverage_ratio"]["value"] = "35.0"
    row = build_row(AGREEMENTS["AGR-2026-002"], reply(bad))
    assert row["borrower_name"] == ""                     # nothing half-filled
    assert "rule failed: covenants.max_leverage_ratio" in row["review_reasons"]


@pytest.mark.parametrize("content", ["Sorry, I can't help.", "```json\n{not json}\n```"])
def test_unreadable_reply(content):
    row = build_row(AGREEMENTS["AGR-2026-002"], {"model": "m", "choices": [{"message": {"content": content}}]})
    assert row["needs_review"] == "true" and "model reply unreadable" in row["review_reasons"]


def test_fenced_json_is_accepted():
    raw = {"model": "m", "choices": [{"message": {"content": "```json\n" + json.dumps(ANS_002) + "\n```"}}]}
    assert build_row(AGREEMENTS["AGR-2026-002"], raw)["needs_review"] == "false"


def test_every_agreement_has_a_unique_id():
    assert len(AGREEMENTS) == 40


def test_saved_answers_reused_only_from_the_same_model(tmp_path, monkeypatch):
    import extract
    from extract import same_model
    assert same_model("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
                      "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free")
    assert not same_model("liquid/lfm-3-1.7b:free", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free")

    monkeypatch.setattr(extract, "OUT", tmp_path)
    monkeypatch.setattr(extract, "PAUSE_SECONDS", 0)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "AGR-2026-002.json").write_text(json.dumps(reply(ANS_002, model="liquid/lfm-3-1.7b:free")))
    calls = []

    def fake_call(text, model, key):
        calls.append(model)
        return reply(ANS_002, model=model)

    monkeypatch.setattr(extract, "call_model", fake_call)
    extract.main(["--only", "AGR-2026-002", "--model", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"])
    assert calls == ["nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"]   # other model's answer replaced
    extract.main(["--only", "AGR-2026-002", "--model", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"])
    assert len(calls) == 1                                                 # same model's answer reused
    rows = list(csv.DictReader((tmp_path / "loan_rows.csv").open()))
    assert rows[0]["model"] == "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"


def test_key_never_appears_in_code_or_files():
    root = Path(__file__).resolve().parent.parent
    for f in list(root.glob("*.py")) + list(root.glob("prompts/*.md")):
        assert "sk-" + "or-" not in f.read_text(encoding="utf-8"), f


def test_unescaped_quotes_from_the_agreement_are_repaired():
    # Exactly what Nemotron sent for AGR-2026-004: the defined term's quote mark isn't escaped.
    content = json.dumps(ANS_002).replace(
        '"quote": "\\"Applicable Rate\\" means 175 basis points per annum."',
        '"quote": "Applicable Rate" means 175 basis points per annum."')
    assert '"quote": "Applicable Rate" means' in content
    row = build_row(AGREEMENTS["AGR-2026-002"], {"model": "m", "choices": [{"message": {"content": content}}]})
    assert row["needs_review"] == "false", row["review_reasons"]
    assert row["flat_margin_bps"] == "175"


def test_quote_marks_dropped_by_the_model_still_match():
    ans = json.loads(json.dumps(ANS_002))
    ans["margin"]["quote"] = "Applicable Rate means 175 basis points per annum."
    assert build_row(AGREEMENTS["AGR-2026-002"], reply(ans))["needs_review"] == "false"


def test_cut_off_reply_is_flagged_and_asked_again():
    from extract import has_answer
    cut = {"model": "m", "choices": [{"finish_reason": "length", "message": {"content": "", "reasoning": "..."}}]}
    row = build_row(AGREEMENTS["AGR-2026-002"], cut)
    assert "ran out of room before answering" in row["review_reasons"]
    assert not has_answer(cut) and has_answer(reply(ANS_002))


def test_missing_value_is_named():
    ans = json.loads(json.dumps(ANS_002))
    ans["maturity_date"] = {"value": None, "quote": None}
    row = build_row(AGREEMENTS["AGR-2026-002"], reply(ans))
    assert "maturity_date: none found" in row["review_reasons"]
