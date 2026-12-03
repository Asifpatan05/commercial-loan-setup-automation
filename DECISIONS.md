![alt text](image.png)# Decisions: loan field types and limits

This explains why each of the five loan fields has the type and limits it has in
`loan_rules.py`, and why `load_loans.py` checks the CSV the way it does.

Every limit falls into one of two kinds:

- **From the data:** the 20 hand-checked agreements in `data/hand_checked_loans.csv`
  show the value really happens, so the rule must allow it (or must be written a
  certain way to fit it).
- **Sanity bound:** the data sits well inside it. The bound exists to catch typos
  (an extra zero, a swapped field), not to describe the portfolio. These are wide
  on purpose, so a real but unusual loan isn't rejected.

All limits are constants at the top of `loan_rules.py`, so changing one is a one-line edit.

### How sources are cited

Each rule has a **Source** line:

- **Answer key:** `hand_checked_loans.csv line N, AGR-2026-###, column`. Line 1 is the
  header and the 20 agreements are on lines 2–21, one per line (no cell spans lines).
  Every line number was checked against the file.
- **Chosen:** "Chosen bound, not from any agreement or the answer key" (or "Chosen
  rule" when it isn't a numeric bound), with the reason. Where the rule was set in
  the original request, the line in `prompts/loan_field_rules.md` is given too.

We don't have the agreement documents, so no rule cites an agreement section.

Quick index of answer-key lines: 2 AGR-2026-001, 3 -004, 4 -006, 5 -008, 6 -009,
7 -012, 8 -014, 9 -015, 10 -017, 11 -019, 12 -021, 13 -023, 14 -025, 15 -028, 16 -030,
17 -031, 18 -034, 19 -036, 20 -038, 21 -040. Flat rows: lines 3, 6, 9, 13, 15, 19.
Grid rows: lines 2, 4, 5, 7, 8, 10, 11, 12, 14, 16, 17, 18, 20, 21.

## What the 20 rows contain

| | In the data | Limit | Source |
|---|---|---|---|
| Borrower name length | 25 (line 3, AGR-2026-004) to 43 (line 20, AGR-2026-038) characters | 2–200 | Chosen bound |
| Commitment | 35,000,000 (line 16, AGR-2026-030) to 1,150,000,000 (line 8, AGR-2026-014) | 1,000,000–25,000,000,000 | Chosen bound |
| Maturity | 2026-11-24 (line 16, AGR-2026-030) to 2027-01-15 (line 2, AGR-2026-001) | 2000-01-01–2060-12-31 | Chosen bound; no future-date rule because of lines 6, 9, 11, 16 |
| Max leverage covenant | 3.00x (lines 16, 19) to 6.00x (line 14), blank on lines 6 and 10 | 0.50x–10.00x or blank | Range: chosen bound. Blank: answer key lines 6, 10 |
| Min interest coverage covenant | 1.50x (line 15) to 3.50x (line 16), blank on lines 6 and 10 | 1.00x–20.00x or blank | Range: chosen bound. Blank: answer key lines 6, 10 |
| Margin type | 6 flat, 14 grid | flat or grid, never both | Chosen rule |
| Flat margin | 175 (line 19, AGR-2026-036) to 450 (line 15, AGR-2026-028) bps | 0–2,000 bps | Chosen bound |
| Grid size | 3 tiers (lines 5, 7, 10, 16, 20, 21) to 5 tiers (line 8, AGR-2026-014) | 2–10 tiers | Chosen bound |
| Grid last tier | 99.00 in all 14 grids | must be 99.00 | Answer key: all 14 grid rows |

## 1. `borrower`: text, 2–200 characters

- **Type:** a string, trimmed of leading and trailing spaces.
  - Source: Chosen rule, not from any agreement or the answer key. Stray edge spaces
    come from copy-paste and would make the same name look like two different names.
- **2–200 characters:** the names in the data run from 25 to 43 characters. 200 leaves
  room for long legal names; 2 blocks an empty or one-character value.
  - Source: Chosen bound, not from any agreement or the answer key. Wide enough for any
    real legal name; set in `prompts/loan_field_rules.md` line 9. Data range for comparison:
    hand_checked_loans.csv line 3, AGR-2026-004, borrower_name (25 characters) to
    line 20, AGR-2026-038, borrower_name (43 characters).
- **At least one letter:** a name of only digits or punctuation (`12345`) is a field
  mix-up, probably an id or amount in the wrong column.
  - Source: Chosen rule, not from any agreement or the answer key. Catches values put
    in the wrong column; set in `prompts/loan_field_rules.md` line 9.
- **No tabs, newlines or double spaces:** these are invisible in most screens and
  come from copy-paste. Two names that differ only by a double space would look
  identical to a person but different to a database. The data has none.
  - Source: Chosen rule, not from any agreement or the answer key. Invisible characters
    make one borrower look like two; set in `prompts/loan_field_rules.md` lines 9–10.
- **Punctuation allowed:** commas and periods are part of real legal names
  ("Northgate Industrial Holdings, Inc.", "Harborline Energy Partners, L.P.").
  - Source: hand_checked_loans.csv line 2, AGR-2026-001, borrower_name
    "Northgate Industrial Holdings, Inc."; line 4, AGR-2026-006, borrower_name
    "Harborline Energy Partners, L.P.". Periods also on line 7 (AGR-2026-012),
    line 12 (AGR-2026-021), line 16 (AGR-2026-030) and line 19 (AGR-2026-036).

## 2. `commitment_amount`: exact Decimal, 1M to 25B, at most 2 decimal places

- **Decimal, never float:** a float can't store most decimal amounts exactly
  (`0.1 + 0.2 != 0.3`), and a rounding error in a loan amount becomes a billing error.
  Floats are rejected outright instead of converted, so a caller that sends a float
  finds out straight away. The loader never makes floats: the CSV gives strings, and
  the grid JSON is read with `parse_float=str`.
  - Source: Chosen rule, not from any agreement or the answer key. Floats round money
    without warning; set in `prompts/loan_field_rules.md` line 11.
- **1,000,000 to 25,000,000,000:** the data runs from 35M to 1.15B. Both bounds are
  sanity bounds. 1M is below any commercial facility in this book, and it catches an
  amount written in millions ("750" for 750M). 25B is well above the largest
  syndicated deal, and it catches an extra zero or two.
  - Source: Chosen bound, not from any agreement or the answer key. Catches amounts
    entered in millions or with extra zeros; set in `prompts/loan_field_rules.md`
    lines 11–12. Data range for comparison: hand_checked_loans.csv line 16,
    AGR-2026-030, commitment_amount 35000000 to line 8, AGR-2026-014,
    commitment_amount 1150000000.
- **At most 2 decimal places:** money is in whole cents. All 20 amounts are whole dollars.
  - Source: Chosen bound, not from any agreement or the answer key. Money has no unit
    smaller than a cent; set in `prompts/loan_field_rules.md` line 12. Consistent with
    hand_checked_loans.csv lines 2–21, commitment_amount (all whole dollars).

## 3. `maturity_date`: `YYYY-MM-DD`, a real date, 2000-01-01 to 2060-12-31

- **`YYYY-MM-DD` only:** `01/02/2027` means January 2 in the US and February 1 in
  the UK. Allowing only one format removes that guess. All 20 rows use it.
  - Source: Chosen rule, not from any agreement or the answer key. Removes the
    day/month guess; set in `prompts/loan_field_rules.md` line 13. Consistent with
    hand_checked_loans.csv lines 2–21, maturity_date.
- **A real calendar date:** `2027-02-30` is rejected.
  - Source: Chosen rule, not from any agreement or the answer key. An impossible date
    is always a typo; set in `prompts/loan_field_rules.md` line 13.
- **No "must be in the future" rule:** this comes from the data. Four agreements had
  already matured when this was written (2026-12-03). They were hand-checked as
  correct, so they must load. A future-only rule would also make the same file pass
  today and fail tomorrow.
  - Source: hand_checked_loans.csv line 6, AGR-2026-009, maturity_date 2026-11-30;
    line 9, AGR-2026-015, maturity_date 2026-11-27; line 11, AGR-2026-019,
    maturity_date 2026-12-01; line 16, AGR-2026-030, maturity_date 2026-11-24.
    Also `prompts/loan_field_rules.md` lines 14–15.
- **2000–2060:** the data is all 2026–2027. These are sanity bounds that catch
  two-digit-year and typo errors (`1927`, `2207`) and still allow back-loaded
  history and very long-dated facilities.
  - Source: Chosen bound, not from any agreement or the answer key. Catches mistyped
    years and still allows old and long-dated loans; set in `prompts/loan_field_rules.md`
    line 14. Data range for comparison: hand_checked_loans.csv line 16, AGR-2026-030,
    maturity_date 2026-11-24 to line 2, AGR-2026-001, maturity_date 2027-01-15.

## 4. `covenants`: two ratios, each may be blank

| Covenant | Meaning | Limit |
|---|---|---|
| `max_leverage_ratio` | Total Debt / EBITDA must stay **at or below** it | 0.50x–10.00x |
| `min_interest_coverage_ratio` | EBITDA / Interest must stay **at or above** it | 1.00x–20.00x |

- **Decimal, at most 2 decimal places:** covenants are written to the hundredth
  (4.00x, 2.25x), as all 18 filled-in rows show. Floats are rejected for the same
  reason as amounts.
  - Source: Chosen rule, not from any agreement or the answer key. Exact decimals for
    the same reason as amounts; set in `prompts/loan_field_rules.md` line 16. Consistent
    with hand_checked_loans.csv lines 2–5, 7–9 and 11–21, max_leverage_ratio and
    min_interest_coverage_ratio (all 2 decimal places).
- **Blank is allowed:** this comes from the data. AGR-2026-009 and AGR-2026-017 are
  **covenant-lite**, with both cells blank. Blank becomes `None`, and
  `Covenants.is_covenant_lite` reports it.
  - Source: hand_checked_loans.csv line 6, AGR-2026-009, max_leverage_ratio and
    min_interest_coverage_ratio blank; line 10, AGR-2026-017, max_leverage_ratio and
    min_interest_coverage_ratio blank.
- **Blank isn't the same as missing:** both keys must be present, even if `None`.
  A key that's left out more likely means the extraction dropped it than that the
  loan has no covenant.
  - Source: Chosen rule, not from any agreement or the answer key. A dropped key is
    more likely a lost value than a covenant-lite loan; follows from
    `prompts/loan_field_rules.md` line 28 ("reject ... missing fields").
- **Leverage 0.50x–10.00x:** the bounds are sanity bounds. Below 0.50x the borrower
  could hardly borrow at all; above 10.00x is beyond even aggressive leveraged loans.
  - Source: Chosen bound, not from any agreement or the answer key. Outside this range
    the value is almost certainly a typo; set in `prompts/loan_field_rules.md` line 18.
    Data range for comparison: hand_checked_loans.csv line 16, AGR-2026-030, and
    line 19, AGR-2026-036, max_leverage_ratio 3.00 to line 14, AGR-2026-025,
    max_leverage_ratio 6.00.
- **Coverage 1.00x–20.00x:** 1.00x is a hard floor, because below it EBITDA doesn't
  cover interest and the covenant would allow default. 20.00x is a sanity bound.
  - Source: Chosen bound, not from any agreement or the answer key. Below 1.00x the
    covenant would allow a borrower that can't pay interest; set in
    `prompts/loan_field_rules.md` line 19. Data range for comparison:
    hand_checked_loans.csv line 15, AGR-2026-028, min_interest_coverage_ratio 1.50 to
    line 16, AGR-2026-030, min_interest_coverage_ratio 3.50.

## 5. `margin`: a flat rate, or the whole pricing grid

`margin_type` says which. A row is one or the other, never both: a flat row with
a grid filled in (or the reverse) is ambiguous about which rate to bill, so it's rejected.

- Source: Chosen rule, not from any agreement or the answer key. Two rates on one row
  means nobody knows which to bill; set in `prompts/loan_field_rules.md` lines 33–34.
  Consistent with hand_checked_loans.csv: flat_margin_bps only on lines 3, 6, 9, 13,
  15, 19; pricing_grid only on the other 14 lines.

### Flat: whole basis points, 0–2,000

- **Whole bps (int, floats rejected):** basis points are the unit loans are priced in.
  - Source: Chosen rule, not from any agreement or the answer key. Basis points are
    the pricing unit; set in `prompts/loan_field_rules.md` line 21. Consistent with
    hand_checked_loans.csv lines 3, 6, 9, 13, 15, 19, flat_margin_bps (all whole numbers).
- **0–2,000:** 0 allows a loan priced at the base rate. 2,000 bps (20%) is a sanity
  bound well above the 450 bps maximum in the data.
  - Source: Chosen bound, not from any agreement or the answer key. Allows base-rate
    pricing and catches an extra digit; set in `prompts/loan_field_rules.md` line 21.
    Data range for comparison: hand_checked_loans.csv line 19, AGR-2026-036,
    flat_margin_bps 175 to line 15, AGR-2026-028, flat_margin_bps 450.

### Grid: the whole grid is kept

A grid sets the margin by the borrower's leverage. Each tier's
`leverage_threshold` is that tier's upper edge: the tier applies while leverage is below
its threshold and at or above the previous one. The whole grid is stored, not just
today's rate, because the rate changes whenever leverage is retested.

- Source (keep the whole grid; threshold is the tier's upper edge): Chosen rule, not
  from any agreement or the answer key. The rate changes at every leverage test, so
  one number isn't enough; set in `prompts/loan_field_rules.md` lines 22 and 26.

- **2–10 tiers:** one tier is really a flat rate. 10 is headroom.
  - Source: Chosen bound, not from any agreement or the answer key. One tier is a flat
    rate, and more than 10 is almost certainly a parsing error; set in
    `prompts/loan_field_rules.md` line 22. Data range for comparison:
    hand_checked_loans.csv pricing_grid has 3 tiers on line 5 (AGR-2026-008), line 7
    (AGR-2026-012), line 10 (AGR-2026-017), line 16 (AGR-2026-030), line 20
    (AGR-2026-038) and line 21 (AGR-2026-040), and 5 tiers on line 8 (AGR-2026-014).
- **Thresholds rise strictly:** otherwise a leverage level would match two tiers,
  or none.
  - Source: Chosen rule, not from any agreement or the answer key. Without it a leverage
    level has two margins or none; set in `prompts/loan_field_rules.md` line 23.
    Consistent with hand_checked_loans.csv pricing_grid on all 14 grid lines.
- **Margin never falls as leverage rises:** more leverage means more risk, so it never
  costs less. A falling margin is almost always two cells swapped.
  - Source: Chosen rule, not from any agreement or the answer key. A falling margin is
    almost always swapped cells; set in `prompts/loan_field_rules.md` lines 23–24.
    Consistent with hand_checked_loans.csv pricing_grid on all 14 grid lines, each of
    which steps up by 25 bps per tier.
- **Last tier is the 99.00 catch-all:** this comes from the data. All 14 grids end in
  a tier at 99.00, which stands for "everything above the last real tier".
  Requiring it means every possible leverage level has a margin. A grid ending at,
  say, 50.00 would leave leverage above 50x unpriced.
  - Source: hand_checked_loans.csv pricing_grid, last tier leverage_threshold 99.00, on
    line 2 (AGR-2026-001), 4 (-006), 5 (-008), 7 (-012), 8 (-014), 10 (-017),
    11 (-019), 12 (-021), 14 (-025), 16 (-030), 17 (-031), 18 (-034), 20 (-038) and
    21 (-040). Also `prompts/loan_field_rules.md` line 24.
- **Not all tiers the same margin:** a grid where every tier is equal is really a
  flat rate and should be entered as one.
  - Source: Chosen rule, not from any agreement or the answer key. A grid with one
    margin is a flat rate entered the wrong way; set in `prompts/loan_field_rules.md`
    lines 24–25. No row in the answer key breaks it.
- **No real tier above the leverage covenant:** a tier starting above the covenant
  could only apply once the borrower is already in breach, so it's almost certainly a
  typo. The 99.00 catch-all is exempt.
  - Source (the rule itself): Chosen rule, not from any agreement or the answer key.
    A tier only reachable in breach is almost certainly a typo; set in
    `prompts/loan_field_rules.md` lines 25–26.
  - The comparison is **at or below**, not strictly below, because two hand-checked
    rows have a top real tier *exactly at* the covenant.
    Source: hand_checked_loans.csv line 11, AGR-2026-019, pricing_grid tier 4.00 and
    max_leverage_ratio 4.00; line 16, AGR-2026-030, pricing_grid tier 3.00 and
    max_leverage_ratio 3.00.
  - The check is skipped when the leverage covenant is blank, because a covenant-lite
    loan can still have a grid.
    Source: hand_checked_loans.csv line 10, AGR-2026-017, max_leverage_ratio blank and
    pricing_grid 4.00 / 4.50 / 99.00.

## Missing and unknown fields

Every model rejects unknown fields (`extra="forbid"`) and requires every field. An
unknown field usually means a misspelling (`max_leverage` for `max_leverage_ratio`) that
would otherwise be ignored without warning. A value edited after loading is checked
again (`validate_assignment=True`).

- Source: Chosen rule, not from any agreement or the answer key. A misspelt field would
  otherwise be dropped silently; set in `prompts/loan_field_rules.md` lines 28–29.

## The CSV loader

- **Columns must match exactly, in order:** a renamed or reordered column would
  otherwise put values in the wrong field without any error.
  - Source: the expected columns are hand_checked_loans.csv line 1 (the header).
    Requiring an exact match is a chosen rule, not from any agreement or the answer
    key: a moved column would load into the wrong field. Set in
    `prompts/loan_field_rules.md` line 32.
- **`agreement_id` is `AGR-YYYY-###` and unique:** any 4-digit year is allowed, so new
  agreements load in future years (`AGR-2027-001`). A 2-digit year (`AGR-26-004`) is
  rejected. A duplicate id would make one row overwrite another.
  - Source: Chosen rule, not from any agreement or the answer key. Future years must
    load and a duplicate would overwrite a row; set in `prompts/loan_field_rules.md`
    lines 32–33. Consistent with hand_checked_loans.csv lines 2–21, agreement_id
    (all `AGR-2026-###`, all unique).
- **No floats:** cells are read as strings and the grid JSON with `parse_float=str`,
  so `1.50` stays `1.50`.
  - Source: Chosen rule, not from any agreement or the answer key. Same reason as
    amounts; set in `prompts/loan_field_rules.md` line 31.
- **Every problem is reported with its line number, and the loader exits 1 if any row
  fails:** the person fixing the file sees every problem at once, and a pipeline can
  stop on the exit code.
  - Source: Chosen rule, not from any agreement or the answer key. Lets a person fix
    everything in one pass and a pipeline stop; set in `prompts/loan_field_rules.md`
    lines 35–36.
- **`checked_by` and `checked_date` are audit columns, not part of the loan.**
  - Source: hand_checked_loans.csv line 1, columns checked_by and checked_date;
    treated as audit columns per `prompts/loan_field_rules.md` lines 34–35.

## Open question

AGR-2026-021 (112 / 137 / 162 / 187) and AGR-2026-040 (137 / 162 / 187) have grid
margins that aren't multiples of 25. These are what you get when 1.125%, 1.375% and so on
are written as whole bps with the half-point dropped. The rule requires whole bps, and
the hand-checked file records these values as written, so they load. It's worth
confirming against the agreements whether the true margins are 112.5, 137.5 and so on.
If they are, `margin_bps` needs to allow one decimal place.

- Source: hand_checked_loans.csv line 12, AGR-2026-021, pricing_grid margin_bps
  112 / 137 / 162 / 187; line 21, AGR-2026-040, pricing_grid margin_bps 137 / 162 / 187.
