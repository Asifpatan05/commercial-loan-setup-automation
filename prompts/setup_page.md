# Prompt: loan setup page

Built `app.py` and `page_data.py` with Claude Code, in prompts run in order on the
`stage4-setup-page` branch (merged in pull request #9). The acceptance criteria are in
`docs/loan_setup_page_acceptance_criteria.md`.

## Prompt 1: build the page

```
Build a Streamlit loan setup page, app.py, on top of the existing
pipeline. It must meet docs/loan_setup_page_acceptance_criteria.md
(already in the repo; read it first).

A. Inputs, files only. Never type a value into the page code.
   - out/loan_rows.csv (from extract.py)
   - out/review_queue.csv (from review_queue.py)
   - out/review_status.csv (review decisions; create it if missing)
   Start with one command: streamlit run app.py. Add streamlit to
   requirements.txt and document the command in README.md. Never
   read or store the OpenRouter key; the page doesn't need it.

B. Agreement picker. A selectbox with all 40 agreements as
   "AGR-2026-001 - <borrower>", showing that agreement's row only.

C. Setup row, in this order, with these exact labels:
   Borrower (legal name) | Commitment Amount (USD) | Maturity Date |
   Margin Type | Margin | Max Leverage Ratio | Min Interest Coverage
   Ratio. Format: commitment as whole USD with commas (750,000,000);
   date YYYY-MM-DD; ratios to 2 decimals; blank covenant shown as
   "none". Flat margin in bps: whole when whole; show 187.5 as 187.5,
   never round it, and flag it.

D. Pricing grid. When Margin Type is grid, show a table with one row
   per level: leverage_threshold | margin_bps. Our rows store each
   tier's END threshold plus a 99.00 catch-all; convert to the
   threshold where each rate STARTS (first level 0.00, next level
   starts at the previous end, never show 99.00). AGR-2026-001 must
   show 0.00/100, 1.00/125, 2.00/150, 3.00/175. Never one number, an
   average, a range or only the first level. A grid with no levels is
   an error on the page, never an empty table.

E. Flags. Add a failed_check column to review_queue.py that maps each
   reason to a check name (e.g. source_quote_found,
   maturity_date_anniversary_computed, pricing_grid_levels_complete,
   sofr_base_rate_split, amendment_present, borrower_title_mismatch,
   covenant_not_found, rule_failed, reply_unreadable,
   awaiting_answer_key). For the chosen agreement, show every queue
   line with all seven columns: agreement_id, field_name,
   extracted_value, source_quote (full, never shortened),
   failed_check, review_status, reviewer. Show the real problems
   (queue steps 1-3) first; label step 4 as awaiting the answer key.

F. Review actions. A reviewer can mark a flag confirmed, or corrected
   with a new value, and must enter their name. Save it to
   out/review_status.csv (status flagged / clear / confirmed /
   corrected; reviewer blank while flagged), so it survives a restart.

G. Keep the logic testable without Streamlit: put loading, formatting,
   grid conversion and flag building in page_data.py, and keep app.py
   to layout. Add pytest tests: the field order and labels, the
   commitment and ratio formats, the 001 grid conversion, 187.5 shown
   unrounded, the seven flag columns with the full quote, a status
   saved and reloaded, and that no file in the repo contains
   the OpenRouter key prefix. Run all tests and show me the result.
```

(As run, the last test line named the key prefix itself. It's written here as
"the OpenRouter key prefix" because the repo's key guard tests fail on any file
containing that prefix, this one included.)

## Prompt 2: list every failed check

Claude Code reported that AGR-2026-016's borrower title mismatch never reached the page,
because the queue kept only the reason that stopped the row.

```
Yes, fix it without changing the step counts: keep stopped_at_step as
the first step that stops the cell, but make failed_check list every
check that failed for that cell, separated by "; " (so 016 borrower
shows rule_failed; borrower_title_mismatch). Keep the existing step
count tests passing and add one for the 016 borrower checks. Run all
tests, then commit everything on stage4-setup-page and push.
```

## Prompt 3: full sentences as source quotes

Some saved quotes were only the value (e.g. `$550,000,000`), which doesn't show a reviewer
what the number belongs to.

```
In page_data.py, make source_quote show the full sentence from the
agreement text (data/new_agreements_jul_nov_2026.csv) that contains the
saved quote, from the previous sentence break to the next one, never
shortened. Keep the saved quote unchanged in the CSVs. If the saved quote
isn't found in the text, show it as saved and add source_quote_found to
failed_check. Add a test that AGR-2026-019 commitment shows
'"Aggregate Commitments" means $550,000,000.' Run all tests, commit
and push.
```

## Prompt 4: key_value in the review flags

Run on the `review-flags-key-value` branch.

```
In the Review flags tables on the loan setup page, add a key_value
column right after extracted_value, read from the key_value column of
out/review_queue.csv and formatted like extracted_value (commitment with
commas, ratios to 2 decimals, grids as levels from their start
threshold). Show it only for keyed agreements (has_answer_key true);
hide it for the others. When key_value differs from extracted_value,
mark the cell clearly as a mismatch. When a keyed agreement has no key
value yet, show "awaiting key". Don't load data/hand_checked_loans.csv
as the key: it describes different loans. In the README, document that
python review_queue.py --key <matching key> fills the column.

Put the logic in page_data.py and add tests using a small made-up key:
a match, a mismatch that's marked, a keyed agreement with no key value
showing "awaiting key", and an unkeyed agreement with no key_value
column. Add this prompt to prompts/setup_page.md as Prompt 4. Run all
tests, commit on a new branch, push, and open a pull request.
```

## Result

`streamlit run app.py`. AGR-2026-001 shows its grid as four levels (0.00/100, 1.00/125,
2.00/150, 3.00/175) and every flag with all seven columns and the full agreement sentence.
