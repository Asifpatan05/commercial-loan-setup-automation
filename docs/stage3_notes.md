# Stage 3 notes: which loan fields need human review

Inputs: `out/loan_rows.csv` (40 extracted rows) and `data/hand_checked_loans.csv`
(the 20-row answer key from stage 1).

## Blocker: the answer key describes different loans

The key's 20 `agreement_id`s all exist in the loan rows, but they belong to different loans.
Joining on `agreement_id` looks valid and compares unrelated loans.

| Field | Exact matches, key vs rows |
|---|---|
| borrower_name | 0 / 20 |
| commitment_amount | 0 / 20 |
| maturity_date | 0 / 20 |
| max_leverage_ratio | 2 / 20 (coincidence) |
| min_interest_coverage_ratio | 1 / 20 (coincidence) |
| margin_type | 15 / 20 (coincidence: most loans of either kind are grids) |

Example: AGR-2026-001 is Northgate Industrial Holdings, $750M, maturing 2027-01-15 in the key;
the agreement is Calloway Specialty Chemicals, $500M, maturing 2031-07-02.

Other signs the key isn't for these 40 agreements:
- Only 10 of the 20 agreements flagged `has_answer_key = true` are in the key
  (001, 004, 006, 012, 017, 019, 025, 030, 038, 040).
- The key shows AGR-2026-009 and AGR-2026-017 as covenant-lite; both agreements have covenants
  (5.50x / 2.00x and 4.00x / 2.75x).
- Key maturities run Nov 2026 – Jan 2027; these agreements were signed Jul–Nov 2026 for 5–7 years.

**Action:** get the answer key that matches `data/new_agreements_jul_nov_2026.csv` before scoring.
No field accuracy below is meaningful until then.

## Margin columns: blank cells must not count as matches

`margin_type` decides which margin column is filled. The other must be blank.

| File | flat (flat filled, grid blank) | grid (grid filled, flat blank) | Inconsistent |
|---|---|---|---|
| Answer key | 6 | 14 | none |
| Loan rows | 13 | 26 | AGR-2026-016: margin_type, flat and grid all blank (row failed a rule; needs review) |

A naive cell-by-cell comparison of the key and rows finds 12 `flat_margin_bps` matches and
3 `pricing_grid` matches. **Every one of them is a blank cell matching a blank cell.**
There are zero matches where a margin value is actually filled in. Counted naively, the
margin would look 60% and 15% accurate when nothing was matched.

What a blank means, and how scoring treats it:

- **Blank because of `margin_type` ("not applicable").** A grid loan's `flat_margin_bps` is
  blank, and a flat loan's `pricing_grid` is blank. That isn't an answer, so it isn't scored.
  Score the margin as **one field**: first `margin_type`, then only the column that type uses.
  If the types differ, the margin is wrong, and the other column isn't scored separately.
- **Blank because the row failed** (`needs_review = true`, like 016). The model gave no
  usable answer. It's neither right nor wrong. It counts as **"no answer"**, which goes
  straight to the review queue and lowers that field's auto-accept rate (coverage).
- **Blank covenant.** In both files a blank covenant means "the agreement has none"
  (covenant-lite). Blank vs blank is a real match only if the agreement truly has no
  covenant. Blank vs a value is wrong either way round.

Other format rules for scoring:
- Compare grids as parsed tiers: the key writes numbers (`1.50`, `125`), the rows write
  strings (`"1.50"`, `"125"`).
- The key's 112 / 137 / 162 / 187 bps likely drop a half (112.5 …). Treat a 0.5 bps gap as
  "check", not a silent miss.
- Compare amounts and ratios as numbers (750000000 = 750000000.00; 3.5 = 3.50).
- Normalize borrower punctuation and case before comparing (Inc vs Inc.).
- With 20 rows, one miss costs 5 points: 95% means at most 1 miss per field.
