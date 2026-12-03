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

## All 40 agreements: one rule, keyed or not

The real answer key will cover the 20 agreements flagged `has_answer_key = true`. The other 20 have
no hand-checked values, so nothing about them can be scored directly. They still need a decision,
field by field.

| Group | Agreements |
|---|---|
| Keyed (20) | 001 003 004 006 007 010 012 013 016 017 019 022 024 025 027 030 033 037 038 040 |
| Not keyed (20) | 002 005 008 009 011 014 015 018 020 021 023 026 028 029 031 032 034 035 036 039 |

### The keyed 20 are a fair sample of the other 20

| | Keyed | Not keyed |
|---|---|---|
| Revolver / Term A / Term B / Delayed draw | 8 / 6 / 4 / 2 | 10 / 4 / 4 / 2 |
| Grid / flat margin | 13 / 6 (+1 failed row) | 13 / 7 |
| Rows flagged by the extraction checks | 5 | 5 |

Same facility mix, same margin mix, same flag rate. So a field's score on the keyed 20 is a fair
estimate of how it does on the other 20, and the same field-level decision applies to all 40.
If a later key or batch breaks this balance (for example, all grids keyed), the scores no longer
carry over and every field goes to review until it's rescored.

### The rule, for every agreement and every field

Each of the 40 agreements has 6 fields (borrower, commitment, maturity, max leverage, min coverage,
margin), 240 cells in all. A cell is **auto-accepted only if every check below passes**. Otherwise
it goes to the review queue, with the first reason that stopped it.

1. **Row-level stop → review the whole row.** The row failed the loan rules or had no usable reply
   (`rule failed`, `model reply unreadable`, `not run yet`, `model call failed`), or the agreement
   contains an amendment (`agreement contains an amendment`), because an amendment can change any field.
2. **Pricing grid → review the margin.** Grids are always reviewed (see above).
3. **A review reason names the field → review that field.** For example `maturity_date: computed as
   Closing Date + 5 years`, `borrower: title says …`, `min_interest_coverage_ratio: none found`,
   `margin: … quote not found`, and `agreement gives SOFR and Base Rate margins` (margin).
4. **The field didn't earn auto-accept → review.** Only fields at precision ≥ 95% on ≥ 19 scored rows
   against the **official** key pass. The stage 1 key and any provisional key never pass.
5. **Keyed agreements only: the value must match the key.** For the 20 keyed agreements, a value that
   differs from the hand-checked key goes to review, even in a field that earned auto-accept. The
   key is a person's answer; a disagreement is always worth a look.
6. Otherwise, **auto-accept**.

The not-keyed 20 go through steps 1–4 and 6 exactly like the keyed 20. The only difference is step 5:
there's no key to compare against, so they rely on the field's score from the keyed 20 plus their own
extraction checks. They never get a looser rule, and no field's decision is ever based on them.

### What this means today

- No field has earned auto-accept yet (no matching key), so **all 240 cells are in review** for now.
  The queue still records the specific reason for each cell, so reviewers can start with the real
  problems (016, 026, 029, the amendment) rather than the routine ones.
- When the official key arrives, rerun `score.py`. Fields that pass move out of review for all 40
  agreements at once, except cells stopped by steps 1–3 and, for keyed agreements, step 5.
