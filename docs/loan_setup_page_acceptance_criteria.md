# Loan Setup Page Acceptance Criteria

These are the criteria Commercial Loan Operations will use to accept the Streamlit loan setup page at its final review on 2027-01-14.

## Field display order and labels

The setup row for one agreement shows these fields in this order, with these labels. The labels match the intake screen on the loan servicing platform, so an analyst can key the row in without translating anything. An agreement picker sits above the row. It lists all 40 agreements by agreement_id (AGR-2026-001 to AGR-2026-040) next to the borrower name. Choosing an agreement shows that agreement's row only. A static list of every row with no picker is not accepted.

| Screen Position | Screen Label | Field Name | Format Shown |
|---|---|---|---|
| 1 | Borrower (legal name) | borrower_name | Plain text, exactly as written in the agreement |
| 2 | Commitment Amount (USD) | commitment_amount | Whole USD, thousands separators, no cents (e.g. 750,000,000) |
| 3 | Maturity Date | maturity_date | YYYY-MM-DD |
| 4 | Margin Type | margin_type | `flat` or `grid` |
| 5 | Margin | margin | Flat: whole basis points. Grid: one row per level (see next section) |
| 6 | Max Leverage Ratio | max_leverage_ratio | Numeric ratio to two decimals (e.g. 3.50) |
| 7 | Min Interest Coverage Ratio | min_interest_coverage_ratio | Numeric ratio to two decimals (e.g. 2.75) |

## How a pricing grid must be shown

When Margin Type is `grid`, the Margin field opens into a small table. Each level of the grid gets its own row, showing its leverage_threshold (the leverage ratio at which that rate applies) and its margin_bps (whole basis points). A grid is never shown as one number. It is not shown as an average, a range or only the first level either. If Margin Type is `grid` and no levels appear, the page is not accepted. Billing cares about this most of all: a margin 25 basis points too low on a $750 million loan under-bills the client by roughly $1.9 million a year. The layout looks like this (the values here only show the format):

| leverage_threshold | margin_bps |
|---|---|
| 3.50 | 225 |
| 2.75 | 200 |
| 2.00 | 175 |

## What a flagged row must show on screen

Every flagged row on the page shows all seven review queue columns. A bare warning icon or a plain "needs review" label is not accepted. The reviewer must be able to confirm or correct the value from the screen alone, without opening the full agreement. Flags cover all 40 agreements, not only the 20 with a hand-checked answer key.

| Item | What appears on screen |
|---|---|
| agreement_id | The agreement the flag belongs to, e.g. AGR-2026-017 |
| field_name | One of the six scored fields: borrower_name, commitment_amount, maturity_date, margin, max_leverage_ratio, min_interest_coverage_ratio |
| extracted_value | The value the script pulled out, in the format from the field table |
| source_quote | The full exact wording from the agreement, not shortened |
| failed_check | The check name as written, e.g. `maturity_date_iso_format`, `pricing_grid_levels_complete`, `source_quote_found` |
| review_status | One of `flagged`, `clear`, `confirmed`, `corrected` |
| reviewer | The name of the person who confirmed or corrected the value; blank while `flagged` |

## What each reviewer will try on 2027-01-14

The final review is a 45-minute meeting where the page is presented live. The page and repo are due 2027-01-12.

| Reviewer | Role | What they will try |
|---|---|---|
| Marcus Lindqvist | Loan Setup Analyst | Picks one grid-based agreement and one flat-margin agreement. Reads the full setup row off the screen for each, in intake-screen order, without asking a question. |
| Rachel Kim | Loan Billing Lead | Picks any flagged row. Checks that the full source quote and the failed check name are both visible. Checks that every grid level shows its own leverage_threshold and margin_bps. |
| Priya Raman | Senior Loan Setup Analyst | Opens an agreement she hand-checked. Checks that the page shows the same values she recorded in the answer key. |
| Kwame Asante | Software Engineer, Loan Servicing Platform | Checks that the page starts from the project repo with one documented command (e.g. `streamlit run app.py`). Checks that it reads the extracted loan rows and review queue files the script produced, with no values typed into the page code. Checks that the repo holds no API key. The OpenRouter key must come from an environment variable. |

---

**Accepting reviewers:** Marcus Lindqvist (Loan Setup Analyst) · Rachel Kim (Loan Billing Lead) · Priya Raman (Senior Loan Setup Analyst) · Kwame Asante (Software Engineer, Loan Servicing Platform)