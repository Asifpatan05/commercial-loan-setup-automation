"""Tests for page_data.py (the loan setup page's logic) and a smoke test of app.py.

Read the real pipeline files in out/; anything written goes to tmp_path.
"""
import ast
import csv
import json
import subprocess
from pathlib import Path

import pytest

import page_data as pdata
import review_queue as rq

ROOT = Path(__file__).resolve().parent.parent
ROWS = pdata.load_rows()
QUEUE = pdata.load_queue()


def field(row, name):
    return next(f for f in pdata.setup_row(row) if f.field == name)


# ---------------------------------------------------------------- setup row

def test_field_order_and_labels():
    assert [(f.label, f.field) for f in pdata.setup_row(ROWS["AGR-2026-002"])] == [
        ("Borrower (legal name)", "borrower_name"),
        ("Commitment Amount (USD)", "commitment_amount"),
        ("Maturity Date", "maturity_date"),
        ("Margin Type", "margin_type"),
        ("Margin", "margin"),
        ("Max Leverage Ratio", "max_leverage_ratio"),
        ("Min Interest Coverage Ratio", "min_interest_coverage_ratio"),
    ]


def test_picker_lists_all_40_agreements_with_borrower():
    options = pdata.agreement_options(ROWS)
    assert len(options) == 40
    assert options[0] == "AGR-2026-001 - Calloway Specialty Chemicals, Inc."
    assert [pdata.agreement_id_of(o) for o in options] == [f"AGR-2026-{i:03d}" for i in range(1, 41)]


@pytest.mark.parametrize("raw, shown", [("750000000", "750,000,000"), ("500000000.00", "500,000,000"),
                                        ("1,000,000", "1,000,000"), ("", "missing")])
def test_commitment_format(raw, shown):
    assert pdata.format_commitment(raw) == shown


def test_commitment_with_cents_is_an_error_not_rounded():
    with pytest.raises(pdata.PageDataError):
        pdata.format_commitment("750000000.50")


@pytest.mark.parametrize("raw, shown", [("3.5", "3.50"), ("3.50", "3.50"), ("2.75", "2.75"), ("4", "4.00"),
                                        ("", "none")])
def test_ratio_format(raw, shown):
    assert pdata.format_ratio(raw) == shown


def test_real_row_formats():
    row = pdata.setup_row(ROWS["AGR-2026-004"])
    assert [f.value for f in row if f.field != "margin"] == [
        "Northwind Materials Holdings, Inc.", "750,000,000", "2031-07-14", "grid", "3.50", "3.00"]


def test_covenant_lite_shows_none_but_failed_row_shows_missing():
    assert field(ROWS["AGR-2026-026"], "min_interest_coverage_ratio").value == "none"
    failed = field(ROWS["AGR-2026-016"], "min_interest_coverage_ratio")
    assert failed.value == "missing" and failed.error


def test_bad_date_is_an_error():
    with pytest.raises(pdata.PageDataError):
        pdata.format_date("July 2, 2031")


# ---------------------------------------------------------------- margin

def test_001_grid_converts_to_start_thresholds():
    m = field(ROWS["AGR-2026-001"], "margin")
    assert not m.error
    assert m.grid == [{"leverage_threshold": "0.00", "margin_bps": "100"},
                      {"leverage_threshold": "1.00", "margin_bps": "125"},
                      {"leverage_threshold": "2.00", "margin_bps": "150"},
                      {"leverage_threshold": "3.00", "margin_bps": "175"}]


def test_no_grid_ever_shows_99_or_loses_a_level():
    for aid, row in ROWS.items():
        if row["margin_type"] != "grid":
            continue
        m = field(row, "margin")
        tiers = json.loads(row["pricing_grid"])
        assert not m.error, aid
        assert len(m.grid) == len(tiers), aid
        assert "99.00" not in [lv["leverage_threshold"] for lv in m.grid], aid
        assert [lv["margin_bps"] for lv in m.grid] == [t["margin_bps"] for t in tiers], aid


@pytest.mark.parametrize("grid", ["", "[]", "not json"])
def test_grid_with_no_levels_is_an_error_not_an_empty_table(grid):
    m = field({"margin_type": "grid", "pricing_grid": grid}, "margin")
    assert m.error and not m.grid


def test_grid_missing_its_catch_all_is_an_error():
    with pytest.raises(pdata.PageDataError, match="top level"):
        pdata.grid_levels('[{"leverage_threshold": "1.00", "margin_bps": "100"}, '
                          '{"leverage_threshold": "2.00", "margin_bps": "125"}]')


def test_187_5_is_shown_unrounded_and_flagged():
    m = field(ROWS["AGR-2026-012"], "margin")
    assert m.value == "187.5"
    assert m.warning and "187.5" in m.warning
    assert pdata.format_bps("187.50") == "187.5"


def test_whole_flat_margin_is_whole_and_not_flagged():
    m = field(ROWS["AGR-2026-002"], "margin")
    assert (m.value, m.warning) == ("175", "")
    assert pdata.format_bps("175.00") == "175"


# ---------------------------------------------------------------- flags

TEXTS = pdata.load_agreement_texts()


def flag(aid, name, queue=None, texts=None):
    return next(fl for fl in pdata.build_flags(aid, queue or QUEUE, {}, texts or TEXTS) if fl["field_name"] == name)


def test_flags_have_seven_columns_and_the_full_quote():
    flags = pdata.build_flags("AGR-2026-001", QUEUE, {})
    assert len(flags) == 6
    raw = {q["field"]: q for q in QUEUE if q["agreement_id"] == "AGR-2026-001"}
    for fl in flags:
        shown = {c: fl[c] for c in pdata.FLAG_COLUMNS}
        assert list(shown) == ["agreement_id", "field_name", "extracted_value", "source_quote",
                               "failed_check", "review_status", "reviewer"]
        for q in (raw[fl["field_name"]]["quote"], raw[fl["field_name"]]["quote_2"]):
            assert q in fl["source_quote"]                     # the saved quote, inside its sentence
    margin = next(fl for fl in flags if fl["field_name"] == "margin")
    assert margin["source_quote"] == '"Applicable Margin": ' + raw["margin"]["quote"]
    assert margin["failed_check"] == "pricing_grid_levels_complete"
    assert margin["extracted_value"] == ("grid: from 0.00: 100 bps; from 1.00: 125 bps; "
                                         "from 2.00: 150 bps; from 3.00: 175 bps")


def test_source_quote_is_the_full_sentence_from_the_agreement():
    c = flag("AGR-2026-019", "commitment_amount")
    assert c["source_quote"] == '"Aggregate Commitments" means $550,000,000.'
    assert c["failed_check"] == "amendment_present"
    # The CSVs keep the saved quote as it was.
    saved = next(q for q in QUEUE if q["agreement_id"] == "AGR-2026-019" and q["field"] == "commitment_amount")
    assert saved["quote"] == "$550,000,000" == ROWS["AGR-2026-019"]["commitment_quote"]


def test_two_quotes_show_two_sentences():
    assert flag("AGR-2026-001", "maturity_date")["source_quote"] == (
        '"Maturity Date" means the fifth anniversary of the Closing Date. | "Closing Date" means July 2, 2026.')


def test_short_covenant_quote_shows_the_covenant_sentence_not_the_grid():
    # '3.00:1.00' is in AGR-2026-001's grid twice and in the covenant once.
    assert flag("AGR-2026-001", "min_interest_coverage_ratio")["source_quote"] == (
        "Total Net Leverage Ratio not to exceed 3.75:1.00; Interest Coverage Ratio not less than 3.00:1.00.")


@pytest.mark.parametrize("text, quote, sentence", [
    ('A. "Borrower" means Acme Corp., a Delaware corporation. B.', "Acme Corp.",
     '"Borrower" means Acme Corp., a Delaware corporation.'),               # "Corp., a" isn't a break
    ("Limit 3.50:1.00 here. Next", "3.50", "Limit 3.50:1.00 here."),          # decimals aren't breaks
    ('"Applicable  Margin" means 175 bps', "Applicable Margin means 175",     # quote marks and spacing
     '"Applicable  Margin" means 175 bps'),
])
def test_sentence_breaks(text, quote, sentence):
    assert pdata.quote_sentence(text, quote) == sentence


def test_quote_not_in_the_agreement_is_shown_as_saved_and_flagged():
    line = dict(next(q for q in QUEUE if q["agreement_id"] == "AGR-2026-002" and q["field"] == "commitment_amount"),
                quote="$999,000,000", decision="auto-accept", stopped_at_step="6", failed_check="")
    fl = flag("AGR-2026-002", "commitment_amount", queue=[line])
    assert fl["source_quote"] == "$999,000,000"
    assert fl["failed_check"] == "source_quote_found"
    assert (fl["review_status"], fl["group"]) == ("flagged", "problem")
    line["failed_check"] = "awaiting_answer_key"
    assert flag("AGR-2026-002", "commitment_amount", queue=[line])["failed_check"] == (
        "awaiting_answer_key; source_quote_found")


def test_every_saved_quote_is_found_today():
    for aid in TEXTS:
        assert not [fl for fl in pdata.build_flags(aid, QUEUE, {}, TEXTS)
                    if "source_quote_found" in fl["failed_check"]], aid


def test_model_null_is_no_quote():
    line = {"field": "maturity_date", "quote": "July 9, 2033", "quote_2": "null"}
    assert pdata.source_quote(line, '"Maturity Date" means July 9, 2033.') == (
        '"Maturity Date" means July 9, 2033.', True)


def test_real_problems_come_first_then_awaiting_answer_key():
    flags = pdata.build_flags("AGR-2026-001", QUEUE, {})
    assert [(fl["field_name"], fl["failed_check"]) for fl in flags[:2]] == [
        ("margin", "pricing_grid_levels_complete"),
        ("maturity_date", "maturity_date_anniversary_computed")]
    assert {fl["group"] for fl in flags[2:]} == {"awaiting_answer_key"}
    assert {fl["failed_check"] for fl in flags[2:]} == {"awaiting_answer_key"}
    assert all(fl["review_status"] == "flagged" and fl["reviewer"] == "" for fl in flags)


# ---------------------------------------------------------------- key_value (made-up key)

def made_up_queue():
    """A queue built by review_queue.py from two made-up agreements and a made-up key:
    TEST-K1 keyed and in the key, TEST-K2 keyed but not in the key yet, TEST-U1 not keyed."""
    agreements = [{"agreement_id": "TEST-K1", "has_answer_key": "true"},
                  {"agreement_id": "TEST-K2", "has_answer_key": "TRUE"},
                  {"agreement_id": "TEST-U1", "has_answer_key": "false"}]
    row = {"borrower_name": "Made Up Co.", "commitment_amount": "250000000", "maturity_date": "2030-01-31",
           "margin_type": "grid", "flat_margin_bps": "",
           "pricing_grid": '[{"leverage_threshold": "2.00", "margin_bps": "150"}, '
                           '{"leverage_threshold": "99.00", "margin_bps": "200"}]',
           "max_leverage_ratio": "3.5", "min_interest_coverage_ratio": "3.00", "review_reasons": ""}
    rows = {a["agreement_id"]: dict(row, agreement_id=a["agreement_id"]) for a in agreements}
    key = {"TEST-K1": dict(row, agreement_id="TEST-K1", commitment_amount="275000000",   # differs
                           max_leverage_ratio="3.50",                                    # same, other format
                           pricing_grid='[{"leverage_threshold": 2.00, "margin_bps": 150}, '
                                        '{"leverage_threshold": 99.00, "margin_bps": 200}]')}
    return rq.build(agreements, rows, set(), key)


def made_up_flags(aid):
    return {fl["field_name"]: fl for fl in pdata.build_flags(aid, made_up_queue(), {}, {})}


def test_key_value_column_sits_after_extracted_value_for_keyed_agreements():
    flags = list(made_up_flags("TEST-K1").values())
    assert pdata.flag_columns(flags) == ["agreement_id", "field_name", "extracted_value", "key_value",
                                         "source_quote", "failed_check", "review_status", "reviewer"]


def test_key_value_that_matches_is_formatted_like_extracted_value():
    flags = made_up_flags("TEST-K1")
    lev = flags["max_leverage_ratio"]
    assert (lev["extracted_value"], lev["key_value"], lev["key_mismatch"]) == ("3.50", "3.50", False)
    margin = flags["margin"]
    assert margin["key_value"] == margin["extracted_value"] == "grid: from 0.00: 150 bps; from 2.00: 200 bps"
    assert not margin["key_mismatch"]


def test_key_value_that_differs_is_marked_as_a_mismatch():
    c = made_up_flags("TEST-K1")["commitment_amount"]
    assert c["extracted_value"] == "250,000,000"
    assert c["key_value"] == "MISMATCH: 275,000,000"
    assert c["key_mismatch"] is True
    assert [f for f, fl in made_up_flags("TEST-K1").items() if fl["key_mismatch"]] == ["commitment_amount"]


def test_keyed_agreement_with_no_key_value_shows_awaiting_key():
    flags = made_up_flags("TEST-K2")
    assert len(flags) == 6
    assert {fl["key_value"] for fl in flags.values()} == {"awaiting key"}
    assert not any(fl["key_mismatch"] for fl in flags.values())
    assert "key_value" in pdata.flag_columns(list(flags.values()))


def test_unkeyed_agreement_has_no_key_value_column():
    flags = list(made_up_flags("TEST-U1").values())
    assert not any("key_value" in fl for fl in flags)
    assert pdata.flag_columns(flags) == pdata.FLAG_COLUMNS
    assert "key_value" not in pdata.FLAG_COLUMNS


def test_key_with_a_blank_covenant_is_none_not_awaiting_key():
    assert pdata.key_cell("min_interest_coverage_ratio", "", "3.00", key_loaded=True) == ("MISMATCH: none", True)
    assert pdata.key_cell("min_interest_coverage_ratio", "", "none", key_loaded=True) == ("none", False)
    assert pdata.key_cell("min_interest_coverage_ratio", "", "3.00", key_loaded=False) == ("awaiting key", False)


def test_real_queue_has_no_key_yet():
    # Today no matching key exists: keyed agreements show "awaiting key", the others no column.
    assert pdata.flag_columns(pdata.build_flags("AGR-2026-001", QUEUE, {})) == pdata.KEYED_FLAG_COLUMNS
    assert {fl["key_value"] for fl in pdata.build_flags("AGR-2026-001", QUEUE, {})} == {"awaiting key"}
    assert pdata.flag_columns(pdata.build_flags("AGR-2026-002", QUEUE, {})) == pdata.FLAG_COLUMNS


def test_every_queue_reason_has_a_check_name():
    assert all(q["failed_check"] for q in QUEUE if q["decision"] == "review")
    assert rq.failed_check("borrower: title says 'Harlow Industrial Supply, Inc.'") == "borrower_title_mismatch"
    assert rq.failed_check("commitment_amount: quote not found in agreement") == "source_quote_found"
    assert rq.failed_check("Row stopped: model reply unreadable: bad json") == "reply_unreadable"
    with pytest.raises(ValueError):
        rq.failed_check("something nobody mapped")


# ---------------------------------------------------------------- review status

def test_status_file_is_created_when_missing(tmp_path):
    path = tmp_path / "out" / "review_status.csv"
    assert pdata.load_status(path) == {}
    assert path.read_text(encoding="utf-8").splitlines() == [",".join(pdata.STATUS_COLUMNS)]


def test_status_saved_and_reloaded(tmp_path):
    path = tmp_path / "review_status.csv"
    pdata.save_status("AGR-2026-001", "margin", "confirmed", "Rachel Kim", path=path)
    pdata.save_status("AGR-2026-001", "commitment_amount", "corrected", "Priya Raman", "500000000", path=path)
    # A fresh load from disk, as after a restart.
    status = pdata.load_status(path)
    flags = {fl["field_name"]: fl for fl in pdata.build_flags("AGR-2026-001", QUEUE, status)}
    assert (flags["margin"]["review_status"], flags["margin"]["reviewer"]) == ("confirmed", "Rachel Kim")
    c = flags["commitment_amount"]
    assert (c["review_status"], c["reviewer"], c["corrected_value"]) == ("corrected", "Priya Raman", "500,000,000")
    assert flags["borrower_name"]["review_status"] == "flagged"
    # Saving again replaces the line, never duplicates it.
    pdata.save_status("AGR-2026-001", "margin", "corrected", "Rachel Kim", "flat: 150", path=path)
    lines = list(csv.DictReader(path.open(encoding="utf-8")))
    assert len(lines) == 2 and lines[1]["review_status"] == "corrected"


@pytest.mark.parametrize("args", [
    ("confirmed", "", ""),                       # no reviewer name
    ("corrected", "Rachel Kim", ""),             # no corrected value
    ("corrected", "Rachel Kim", "7/14/2031"),    # not YYYY-MM-DD
    ("approved", "Rachel Kim", ""),              # not a status
])
def test_bad_review_is_refused_and_nothing_saved(tmp_path, args):
    path = tmp_path / "review_status.csv"
    with pytest.raises(pdata.PageDataError):
        pdata.save_status("AGR-2026-001", "maturity_date", *args, path=path)
    assert pdata.load_status(path) == {}


def test_flagged_has_blank_reviewer(tmp_path):
    path = tmp_path / "review_status.csv"
    line = pdata.save_status("AGR-2026-001", "margin", "flagged", "Rachel Kim", path=path)
    assert line["reviewer"] == ""


# ---------------------------------------------------------------- repo

def repo_files():
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                             cwd=ROOT, capture_output=True, check=True).stdout
        return [ROOT / p for p in out.decode().split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        skip = {".git", ".venv", "__pycache__", ".pytest_cache"}
        return [p for p in ROOT.rglob("*") if p.is_file() and not skip & set(p.relative_to(ROOT).parts)]


def test_no_file_in_the_repo_holds_an_openrouter_key():
    prefix = ("sk-" + "or-").encode()           # spelled in two parts so this file passes too
    files = [p for p in repo_files() if p.is_file()]
    assert len(files) > 50
    assert [str(p.relative_to(ROOT)) for p in files if prefix in p.read_bytes()] == []


def code_strings(path):
    """Every string literal in the code, docstrings left out (they hold worked examples)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_page_code_has_no_typed_in_values_and_never_reads_the_key():
    for name in ("app.py", "page_data.py"):
        strings = " ".join(code_strings(ROOT / name))
        for typed in ("Calloway", "750,000,000", "500000000", "AGR-2026-", "2031-"):
            assert typed not in strings, (name, typed)
        code = (ROOT / name).read_text(encoding="utf-8")
        assert "OPENROUTER" not in code and "environ" not in code and "getenv" not in code, name


# ---------------------------------------------------------------- app.py

def test_app_renders(tmp_path, monkeypatch):
    testing = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setattr(pdata, "STATUS", tmp_path / "review_status.csv")
    at = testing.AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not at.exception
    assert len(at.selectbox[0].options) == 40
    at.selectbox[0].select("AGR-2026-001 - Calloway Specialty Chemicals, Inc.").run()
    tables = [t.value for t in at.table]
    grid = tables[0]
    assert list(grid["leverage_threshold"]) == ["0.00", "1.00", "2.00", "3.00"]
    assert list(grid["margin_bps"]) == ["100", "125", "150", "175"]
    text = " ".join(m.value for m in at.markdown)
    for label, _ in pdata.SETUP_FIELDS:
        assert f"**{label}**" in text
    # Confirm a flag from the page, then check it reached the file.
    at.text_input[1].input("Rachel Kim")
    at.button[0].click().run()
    assert not at.exception
    saved = pdata.load_status(tmp_path / "review_status.csv")
    assert next(iter(saved.values()))["reviewer"] == "Rachel Kim"
