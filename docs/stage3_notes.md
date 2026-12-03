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

## Pricing grid margins: not on the 95% bar. Always reviewed

**Answer: no.** A pricing grid shouldn't skip review on the same 95% bar as the other fields.
Flat margins keep the 95% bar; grids always go to a person.

### What one wrong tier does to the bill

The 26 extracted grids have 3–5 tiers (88 tier values in all), and the steps between tiers are
25 bps (20 grids), 20 bps (3) or 15 bps (3). The bill only ever uses one tier at a time:
whichever tier the borrower's leverage falls in that quarter.

If one tier is off by one step, interest on that loan is wrong by commitment × step per year,
for as long as leverage sits in that tier (if fully drawn; a revolver bills on what's drawn):

| | Loan | Commitment | Step | Wrong by, per year |
|---|---|---|---|---|
| smallest | AGR-2026-027 | $90M | 25 bps | $225,000 |
| typical | AGR-2026-040 | $325M | 25 bps | $812,500 |
| largest | AGR-2026-004 | $750M | 25 bps | $1,875,000 |

Across all 26 grids the median is $750,000 a year and the average about $841,000.

Example: missing the AGR-2026-019 amendment (top tier 175 bps instead of 200) undercharges
$550M × 25 bps = **$1.375M a year** once leverage reaches 3.00x.

A wrong threshold does the same damage: the borrower gets billed at the neighbouring tier
whenever leverage is between the wrong and the right threshold.

### Why the 95% bar doesn't fit grids

1. **The error is latent.** A wrong tier sits unused until leverage moves into it, often after
   months or years, during exactly the period when credit is getting worse. Nothing on the
   first bills would show it. A wrong flat rate is visible on the first bill.
2. **One field holds many values.** A 4-tier grid is 4 thresholds and 4 margins that must
   all be right. "95% of grids exactly right" still allows a wrong tier on 1 loan in 20, each
   worth up to about $1.9M a year here.
3. **The sample can't prove it.** The key has 14 grids (the stage 1 key) and will have
   roughly 13 if Priya's matches the extraction's split. That's below the 19-row minimum,
   and even 13/13 right can't show a 95% rate reliably.
4. **The hardest traps are grid traps.** The amendment (019), "thereafter" tiers (010) and
   threshold wording ("at least … but less than") all land here.

### Policy (in `score.py`)

- The margin is scored separately: `margin_flat` on loans the key says are flat, and
  `margin_grid` on loans the key says are grids. A grid is correct only if every threshold
  and every tier matches.
- `margin_grid` is always sent to review, whatever its score; the score is still reported.
- `margin_flat` uses the normal bar (precision ≥ 95% on ≥ 19 scored rows). With a 20-row key,
  that sample won't be reached, so flat margins also go to review until the key has more flat loans.
- The grid review is light: the row already carries the exact grid quote (and any amendment
  in `margin_quote_2`), so a reviewer compares tiers to the quote without opening the agreement.
