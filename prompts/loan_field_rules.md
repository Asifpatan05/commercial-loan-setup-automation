# Prompt: loan field rules

Write Pydantic v2 validation rules for our commercial loans in
loan_rules.py, then load all 20 rows of data/hand_checked_loans.csv
through them. Every rule must reject any value that breaks it.

The five loan fields and their rules:

1. borrower: text, 2-200 characters, at least one letter, no tabs or
   newlines, no double spaces.
2. commitment_amount: exact Decimal (never float), 1,000,000 to
   25,000,000,000, at most 2 decimal places.
3. maturity_date: a date written YYYY-MM-DD only, real calendar date,
   between 2000-01-01 and 2060-12-31. Don't require a future date;
   some loans have already matured.
4. covenants, two Decimals with 2 decimal places, each may be blank
   (covenant-lite):
   - max_leverage_ratio: 0.50 to 10.00
   - min_interest_coverage_ratio: 1.00 to 20.00
5. margin, either:
   - flat: whole basis points, 0 to 2,000
   - grid: keep the whole grid. 2-10 tiers of {leverage_threshold,
     margin_bps}; thresholds rise strictly; margin never falls as
     leverage rises; last tier is the 99.00 catch-all; not every tier
     the same margin; no tier threshold (other than 99.00) above the
     loan's max_leverage_ratio. A threshold is where its tier ends.

Reject unknown fields and missing fields, and re-check values edited
after loading. Keep all limits as constants at the top of the file.

In load_loans.py, read the CSV with exact decimals (no floats) and also
check: columns match the header exactly; agreement_id looks like
AGR-YYYY-NNN and is unique; margin_type is flat or grid, with only the
matching column filled in; pricing_grid is valid JSON. checked_by and
checked_date are audit columns, not loan fields. Print every problem
by line number and exit 1 if any row fails.

In tests/, prove all 20 rows load and match the CSV exactly, and add a
test for each rule that feeds it a bad value and expects rejection.

Run pytest and the loader and show me both results. Then write
DECISIONS.md explaining each field's type and limit and why you chose
it, citing the 20-row CSV where a limit comes from the data (for
example covenant-lite rows, already-matured loans, the 99.00 grid
catch-all). Commit everything with a clear message
