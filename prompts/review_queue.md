# Prompt: review queue

Write review_queue.py to build the review queue for all 40 agreements,
using the rule in docs/stage3_notes.md ("All 40 agreements: one rule").

Inputs:
- out/loan_rows.csv (extracted rows, with needs_review and review_reasons)
- data/new_agreements_jul_nov_2026.csv (has_answer_key marks the keyed 20)
- --accuracy reports/accuracy_<label>.csv from score.py (optional). Only
  fields whose decision is "auto-accept" pass Step 4. With no report, or
  a provisional or mismatched key, no field passes.
- --key <answer key csv> (optional), used only for Step 5 on keyed rows.

For each of the 40 agreements and each of 6 fields (borrower_name,
commitment_amount, maturity_date, max_leverage_ratio,
min_interest_coverage_ratio, margin), apply the steps in order and stop
at the first that fails:

- Step 1: Row stopped (rule failed, unreadable or missing reply,
  amendment): the whole row goes to review.
- Step 2: Margin is a pricing grid: review.
- Step 3: A review reason names the field ("borrower:" covers
  borrower_name; the SOFR/Base Rate reason covers margin): review.
- Step 4: Field didn't earn auto-accept in the accuracy report: review.
- Step 5: Keyed agreements only: value differs from the key (compare as
  numbers, parsed grids, borrower without case or .,): review.
- Step 6: Otherwise auto-accept.

Write out/review_queue.csv with one line per cell: agreement_id, keyed,
field, decision, stopped_at_step, reason, extracted_value, key_value,
and the saved quote(s) for that field, so a reviewer can check without
opening the agreement. Sort Steps 1-3 first, then by agreement.

Print a summary: cells per step, keyed vs not keyed, and how many
auto-accepted. Reuse score.py's comparison helpers; don't copy them.

Add offline tests: a failed row, the amendment row, a grid, a named
reason, a field that earned auto-accept, a keyed mismatch, and that an
accuracy report from a provisional key auto-accepts nothing. Today, with
no matching key, the summary must show 0 auto-accepted and 240 in review
(12 at Step 1, 25 at Step 2, 9 at Step 3, 194 at Step 4).
