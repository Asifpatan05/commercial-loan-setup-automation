# Decisions: loan field types and limits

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

## What the 20 rows contain

| | In the data | Limit |
|---|---|---|
| Borrower name length | 25–43 characters | 2–200 |
| Commitment | 35,000,000 (AGR-2026-030) to 1,150,000,000 (AGR-2026-014) | 1,000,000–25,000,000,000 |
| Maturity | 2026-11-24 (AGR-2026-030) to 2027-01-15 (AGR-2026-001) | 2000-01-01–2060-12-31 |
| Max leverage covenant | 3.00x–6.00x, plus 2 blank | 0.50x–10.00x or blank |
| Min interest coverage covenant | 1.50x–3.50x, plus 2 blank | 1.00x–20.00x or blank |
| Margin type | 6 flat, 14 grid | flat or grid, never both |
| Flat margin | 175–450 bps | 0–2,000 bps |
| Grid size | 3–5 tiers | 2–10 tiers |
| Grid last tier | 99.00 in all 14 grids | must be 99.00 |

## 1. `borrower`: text, 2–200 characters

- **Type:** a string, trimmed of leading and trailing spaces.
- **2–200 characters:** the names in the data run from 25 to 43 characters. 200 leaves
  room for long legal names; 2 blocks an empty or one-character value.
- **At least one letter:** a name of only digits or punctuation (`12345`) is a field
  mix-up, probably an id or amount in the wrong column.
- **No tabs, newlines or double spaces:** these are invisible in most screens and
  come from copy-paste. Two names that differ only by a double space would look
  identical to a person but different to a database. The data has none.
- **Punctuation allowed:** commas and periods are part of real legal names
  ("Northgate Industrial Holdings, Inc.", "Harborline Energy Partners, L.P.").

## 2. `commitment_amount`: exact Decimal, 1M to 25B, at most 2 decimal places

- **Decimal, never float:** a float can't store most decimal amounts exactly
  (`0.1 + 0.2 != 0.3`), and a rounding error in a loan amount becomes a billing error.
  Floats are rejected outright instead of converted, so a caller that sends a float
  finds out straight away. The loader never makes floats: the CSV gives strings, and
  the grid JSON is read with `parse_float=str`.
- **1,000,000 to 25,000,000,000:** the data runs from 35M (AGR-2026-030) to 1.15B
  (AGR-2026-014). Both bounds are sanity bounds. 1M is below any commercial facility
  in this book, and it catches an amount written in millions ("750" for 750M).
  25B is well above the largest syndicated deal, and it catches an extra zero or two.
- **At most 2 decimal places:** money is in whole cents. All 20 amounts are whole dollars.

## 3. `maturity_date`: `YYYY-MM-DD`, a real date, 2000-01-01 to 2060-12-31

- **`YYYY-MM-DD` only:** `01/02/2027` means January 2 in the US and February 1 in
  the UK. Allowing only one format removes that guess. All 20 rows use it.
- **A real calendar date:** `2027-02-30` is rejected.
- **No "must be in the future" rule:** this comes from the data. Four agreements had
  already matured by the time this was written (2026-12-03): AGR-2026-009 (2026-11-30),
  AGR-2026-015 (2026-11-27), AGR-2026-019 (2026-12-01) and AGR-2026-030
  (2026-11-24). They were hand-checked as correct, so they must load. A
  future-only rule would also make the same file pass today and fail tomorrow.
- **2000–2060:** the data is all 2026–2027. These are sanity bounds that catch
  two-digit-year and typo errors (`1927`, `2207`) and still allow back-loaded
  history and very long-dated facilities.

## 4. `covenants`: two ratios, each may be blank

| Covenant | Meaning | Limit |
|---|---|---|
| `max_leverage_ratio` | Total Debt / EBITDA must stay **at or below** it | 0.50x–10.00x |
| `min_interest_coverage_ratio` | EBITDA / Interest must stay **at or above** it | 1.00x–20.00x |

- **Decimal, at most 2 decimal places:** covenants are written to the hundredth
  (4.00x, 2.25x), as all 18 filled-in rows show. Floats are rejected for the same
  reason as amounts.
- **Blank is allowed:** this comes from the data. AGR-2026-009 and AGR-2026-017 are
  **covenant-lite**, with both cells blank. Blank becomes `None`, and
  `Covenants.is_covenant_lite` reports it.
- **Blank isn't the same as missing:** both keys must be present, even if `None`.
  A key that's left out more likely means the extraction dropped it than that the
  loan has no covenant.
- **Leverage 0.50x–10.00x:** the data runs 3.00x (AGR-2026-030, AGR-2026-036) to
  6.00x (AGR-2026-025). The bounds are sanity bounds. Below 0.50x the borrower could
  hardly borrow at all; above 10.00x is beyond even aggressive leveraged loans.
- **Coverage 1.00x–20.00x:** the data runs 1.50x (AGR-2026-028) to 3.50x
  (AGR-2026-030). 1.00x is a hard floor, because below it EBITDA doesn't cover
  interest and the covenant would allow default. 20.00x is a sanity bound.

## 5. `margin`: a flat rate, or the whole pricing grid

`margin_type` says which. A row is one or the other, never both: a flat row with
a grid filled in (or the reverse) is ambiguous about which rate to bill, so it's rejected.

### Flat: basis points in half-point steps, 0–2,000

- **Half-bps steps (Decimal, one decimal place, multiple of 0.5; floats rejected):** basis points
  are the unit loans are priced in, and margins quoted in eighths of a percent land on half
  points: AGR-2026-012 in the new agreements is 1.875% = 187.5 bps.
  The six flat rows are 175–450 bps (AGR-2026-036 to AGR-2026-028).
- **0–2,000:** 0 allows a loan priced at the base rate. 2,000 bps (20%) is a sanity
  bound well above the 450 bps maximum in the data.

### Grid: the whole grid is kept

A grid sets the margin by the borrower's leverage. Each tier's
`leverage_threshold` is that tier's upper edge: the tier applies while leverage is below
its threshold and at or above the previous one. The whole grid is stored, not just
today's rate, because the rate changes whenever leverage is retested.

- **2–10 tiers:** one tier is really a flat rate. The data has 3–5 tiers
  (AGR-2026-014 has 5); 10 is headroom.
- **Thresholds rise strictly:** otherwise a leverage level would match two tiers,
  or none. Every grid in the data rises.
- **Margin never falls as leverage rises:** more leverage means more risk, so it never
  costs less. Every grid in the data steps up by 25 bps per tier. A falling margin is
  almost always two cells swapped.
- **Last tier is the 99.00 catch-all:** this comes from the data. All 14 grids end in
  a tier at 99.00, which stands for "everything above the last real tier".
  Requiring it means every possible leverage level has a margin. A grid ending at,
  say, 50.00 would leave leverage above 50x unpriced.
- **Not all tiers the same margin:** a grid where every tier is equal is really a
  flat rate and should be entered as one. This goes beyond the original spec. No row
  in the data breaks it.
- **No real tier above the leverage covenant:** a tier starting above the covenant
  could only apply once the borrower is already in breach, so it's almost certainly a
  typo. The 99.00 catch-all is exempt. This comes from the data in two ways:
  - The comparison is **at or below**, not strictly below, because two hand-checked
    rows have a top real tier *exactly at* the covenant: AGR-2026-019 (4.00 tier,
    4.00x covenant) and AGR-2026-030 (3.00 tier, 3.00x covenant).
  - The check is skipped when the leverage covenant is blank. AGR-2026-017 is
    covenant-lite *and* has a grid (4.00 / 4.50 / 99.00), and it must load.

## Missing and unknown fields

Every model rejects unknown fields (`extra="forbid"`) and requires every field. An
unknown field usually means a misspelling (`max_leverage` for `max_leverage_ratio`) that
would otherwise be ignored without warning. A value edited after loading is checked
again (`validate_assignment=True`).

## The CSV loader

- **Columns must match exactly, in order:** a renamed or reordered column would
  otherwise put values in the wrong field without any error.
- **`agreement_id` is `AGR-YYYY-###` and unique:** any 4-digit year is allowed, so new
  agreements load in future years (`AGR-2027-001`). A 2-digit year (`AGR-26-004`) is
  rejected. All 20 ids in the data are `AGR-2026-###`. A duplicate id would make one
  row overwrite another.
- **No floats:** cells are read as strings and the grid JSON with `parse_float=str`,
  so `1.50` stays `1.50`.
- **Every problem is reported with its line number, and the loader exits 1 if any row
  fails:** the person fixing the file sees every problem at once, and a pipeline can
  stop on the exit code. `checked_by` and `checked_date` are audit columns, not part of
  the loan.

## Open question

AGR-2026-021 (112 / 137 / 162 / 187) and AGR-2026-040 (137 / 162 / 187) in the answer key have
grid margins that aren't multiples of 25. They look like 112.5, 137.5 and so on with the half
dropped. Margins now accept half basis points, so the corrected values would load; the answer
key still needs confirming against the agreements. See also `docs/stage2_notes.md`: the answer
key doesn't match the 40 new agreements at all.
