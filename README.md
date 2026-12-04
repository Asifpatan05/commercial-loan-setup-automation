# commercial-loan-setup-automation
Automate commercial loan setup by extracting key terms from credit agreements, validating loan fields, and flagging discrepancies for human review. Improve data accuracy, reduce manual entry, prevent billing errors, and streamline loan servicing operations.


## Loan field rules

Pydantic rules for the five loan fields. Every rule rejects a value that breaks it, so a new loan row is either correct on day one or doesn't load.

```bash
pip install -r requirements.txt
python load_loans.py data/hand_checked_loans.csv   # 20 loaded, 0 rejected
pytest                                             # 154 tests
```

### The rules

| Field | Type | Rules |
|---|---|---|
| `borrower` | text | 2–200 characters; at least one letter; no tabs/newlines; no double spaces |
| `commitment_amount` | Decimal | 1,000,000 to 25,000,000,000; at most 2 decimal places; never a float |
| `maturity_date` | date | written `YYYY-MM-DD` only; a real calendar date; 2000-01-01 to 2060-12-31 |
| `covenants.max_leverage_ratio` | Decimal or blank | 0.50x–10.00x, 2 decimal places. Debt/EBITDA must stay **at or below** it |
| `covenants.min_interest_coverage_ratio` | Decimal or blank | 1.00x–20.00x, 2 decimal places. EBITDA/interest must stay **at or above** it |
| `margin` (flat) | bps, half-point steps | 0–2,000 (187.5 allowed) |
| `margin` (grid) | the full grid | 2–10 tiers; thresholds rise strictly; margin never falls as leverage rises; last tier is the 99.00 catch-all; not all tiers the same margin; no real tier above the leverage covenant |

Every model also rejects unknown fields and missing fields, and re-checks a value if it's edited after loading.

Both covenants may be blank: that is a covenant-lite loan (AGR-2026-009 and AGR-2026-017 in the answer key).

**Grid tiers.** `leverage_threshold` is the upper bound of a tier: a tier applies while leverage is below its threshold and at or above the one before. `PricingGrid.margin_for(leverage)` looks up the margin.

### CSV rows

`load_loans.py` also checks the CSV itself before building the loan:

- columns must match the answer key exactly, in order
- `agreement_id` must look like `AGR-2026-001`, and appear once
- `margin_type` is `flat` or `grid`; a flat row must have `flat_margin_bps` and no grid, a grid row the reverse
- `pricing_grid` must be valid JSON
- numbers are read as exact decimals (never floats)

`checked_by` and `checked_date` are audit columns and aren't part of the loan.

### Files

- `loan_rules.py`: the five-field `Loan` model and all limits (constants at the top)
- `load_loans.py`: loads the CSV, reports every problem by line, exits 1 if any row fails
- `data/hand_checked_loans.csv`: the 20 hand-checked agreements
- `tests/`: all 20 loans load and match the answer key; every rule has a test that breaks it
- `prompts/loan_field_rules.md`: the prompt used to write the loan field rules

## Extracting loan rows from agreements

`extract.py` sends each agreement in `data/new_agreements_jul_nov_2026.csv` to one fixed free model on
OpenRouter (`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`) and writes `out/loan_rows.csv`: one row per agreement, in the same columns as the
answer key, plus the exact words each value came from and a review flag.

```bash
# needs the OPENROUTER_API_KEY Codespaces secret (never commit the key)
python extract.py                       # all 40 agreements, with Nemotron (free)
python extract.py --only AGR-2026-019   # just one
```

Every answer is checked before it becomes a row:

- each quote must be the agreement's exact words, and each value must match its own quote
- "Nth anniversary of the Closing Date" maturities are calculated by the script, not trusted from the model
- the row must pass the loan rules in `loan_rules.py`
- amendments, SOFR/Base Rate splits and title/definition name mismatches are always flagged

Any problem sets `needs_review = true` with the reasons. Answers are saved in `out/raw/` as they
arrive, so a rerun after hitting the free-model limit (50 requests a day) only asks for what's missing.

- `prompts/extraction_system_prompt.md`: the instructions sent to the model
- `prompts/extraction_script.md`: the prompt used to write the extraction script
- `docs/stage2_notes.md`: how the 40 agreements differ, the traps, and the answer-key mismatch

## Scoring fields against an answer key

```bash
python score.py --key data/<answer_key>.csv                  # official key: decides auto-accept
python score.py --key data/<provisional>.csv --provisional   # stand-in: scores only, never auto-accepts
```

Scores each field of `out/loan_rows.csv` on the rows in the key and writes `reports/accuracy_<label>.csv`
and `reports/mismatches_<label>.csv`.

- **precision** = correct / answered: how often a value the pipeline gives is right. **This decides auto-accept:**
  a field skips review at **95% or higher on at least 19 scored rows**.
- **coverage** = answered / keyed: how often the pipeline gives a value at all. Rows with no answer already
  go to review, so coverage affects workload, not safety.
- The margin is scored as one field (type, then the column that type uses); blank "not applicable" cells never count as matches.
- Formats don't count as errors: numbers are compared as numbers, grids as parsed tiers, borrower names without case or `.,`.
- If under half the borrower names match, the key is treated as describing other loans and nothing is auto-accepted.
- The margin is scored as `margin_flat` (flat loans) and `margin_grid` (grid loans, the whole grid). Blank "not applicable"
  cells never count as matches. **Pricing grids are always reviewed**; see `docs/stage3_notes.md`.

## Review queue

```bash
python review_queue.py                                   # today: no matching key, all 240 cells reviewed
python review_queue.py --accuracy reports/accuracy_<label>.csv --key data/<answer_key>.csv
```

Writes `out/review_queue.csv`: one line per agreement and field (40 x 6 = 240), with the decision,
the first step that stopped it and its reason, every check that failed for the cell (`failed_check`,
`; `-separated, the stopping one first, e.g. `rule_failed; borrower_title_mismatch`), the extracted and key values, and the agreement quotes a
reviewer needs. Steps 1–3 (real problems) are listed first. The rule is in `docs/stage3_notes.md`;
the prompt is in `prompts/review_queue.md`. The setup page prompts are in `prompts/setup_page.md`.

## Loan setup page

```bash
pip install -r requirements.txt
streamlit run app.py
```

Run it from the repo root. The page reads only the pipeline's files, with no values typed into its code,
and never reads the OpenRouter key:

- `out/loan_rows.csv` (from `extract.py`): the setup row
- `out/review_queue.csv` (from `review_queue.py`): the review flags; rerun `python review_queue.py` after a new extraction
- `out/review_status.csv`: reviewer decisions, created on first start; survives a restart
- `data/new_agreements_jul_nov_2026.csv`: the agreement text, to show each saved quote's full sentence

What it shows for the agreement picked (all 40, as `AGR-2026-001 - <borrower>`):

- **Setup row**, in intake-screen order: Borrower (legal name), Commitment Amount (USD) as `750,000,000`,
  Maturity Date as `YYYY-MM-DD`, Margin Type, Margin, Max Leverage Ratio and Min Interest Coverage Ratio
  to two decimals (`none` when the agreement has no covenant; `missing` when extraction failed).
  A flat margin is whole basis points; a half point such as 187.5 is shown exactly and flagged, never rounded.
- **Pricing grid**: one row per level, `leverage_threshold | margin_bps`, where the threshold is the leverage
  at which that rate *starts*. `loan_rows.csv` stores each tier's end and a 99.00 catch-all, so the page shifts
  them: AGR-2026-001 shows 0.00/100, 1.00/125, 2.00/150, 3.00/175. A grid with no levels, or no catch-all,
  is shown as an error.
- **Review flags**: every queue line, with agreement_id, field_name, extracted_value, source_quote,
  failed_check, review_status and reviewer. source_quote is the full sentence of the agreement that holds the
  saved quote (sentence break to sentence break, never shortened); the CSVs keep the saved quote as it was.
  A saved quote that isn't in the agreement is shown as saved and adds `source_quote_found` to failed_check.
  Real problems (queue steps 1-3, or a quote not found) come first; step 4 lines are labelled as awaiting
  the answer key.
- **key_value** (keyed agreements only, `has_answer_key` true; hidden for the others): the hand-checked key
  value, right after extracted_value and in the same format. It is read from the `key_value` column of
  `out/review_queue.csv`, which `python review_queue.py --key <matching key>` fills (add
  `--accuracy reports/accuracy_<label>.csv` as above). Until then every keyed line shows `awaiting key`.
  A key value that differs from the extracted value is shown as `MISMATCH: <key value>` and listed under the table.
  Don't pass `data/hand_checked_loans.csv` as the key: it describes different loans.
- **Review a flag**: mark a field `confirmed`, or `corrected` with the new value; the reviewer's name is required.
  Saved to `out/review_status.csv` (`flagged` / `clear` / `confirmed` / `corrected`; reviewer blank while flagged).

The logic is in `page_data.py` (no Streamlit) and tested in `tests/test_page_data.py`; `app.py` is layout only.
