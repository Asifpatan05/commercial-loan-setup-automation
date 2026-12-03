# Prompt: extraction script

Write extract.py to build a loan row for each of the 40 agreements in
data/new_agreements_jul_nov_2026.csv (columns: agreement_id,
agreement_title, facility_type, signed_date, has_answer_key,
agreement_text), using the free OpenRouter model
nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free. Use that exact model
ID as the default, not the openrouter/free router, so every run is
repeatable. Allow --model to override it.

- Read the API key only from the OPENROUTER_API_KEY environment variable
  (a Codespaces secret). Never put the key in code, prompts, tests or any
  file, and never print it. Stop with a clear message if it's missing.
- Every row must pass the loan field rules in loan_rules.py (the Pydantic
  Loan model from the last stage). Import Loan from there; don't copy or
  loosen the rules. A row that breaks one is left blank and flagged:
  - borrower: text, 2-200 characters, at least one letter, no tabs,
    newlines or double spaces.
  - commitment_amount: exact Decimal (never float), 1,000,000 to
    25,000,000,000, at most 2 decimal places.
  - maturity_date: YYYY-MM-DD, a real date, 2000-01-01 to 2060-12-31.
  - covenants: max_leverage_ratio 0.50-10.00 and
    min_interest_coverage_ratio 1.00-20.00, 2 decimal places; each may
    be blank only if the agreement truly has none.
  - margin: flat basis points 0-2,000 in 0.5 steps (1.875% = 187.5),
    or the whole pricing grid: 2-10 tiers, thresholds rising, margins
    never falling, the last tier the 99.00 catch-all, and no real tier
    above the max_leverage_ratio covenant.
  - unknown or missing fields are rejected.
- Keep the model's instructions in prompts/extraction_system_prompt.md.
  Ask for one JSON object with each loan field's value AND an exact quote
  of the agreement words it came from.
- Handle the differences in docs/stage2_notes.md: grids vs flat rates,
  tier wording, covenants before definitions, "$250.0 million", amounts in
  words, "Nth anniversary of the Closing Date", "3.50 to 1.00", SOFR vs
  Base Rate margins, 1.875% = 187.5 bps, and the AGR-2026-019 amendment.
- Check every answer in Python, not by trusting the model: each quote
  must appear in the agreement text, each value must match its quote,
  anniversary maturities are calculated from the Closing Date, and the
  row must pass loan_rules.py.
- Flag a row for review (needs_review + reasons) on any failed check,
  any amendment, any SOFR/Base Rate split, or a borrower name that
  differs between the title and the definition. Never crash on a bad
  reply; flag it.
- Save each raw reply in out/raw/ as it arrives, and reuse it on rerun
  only if the same model gave it, so the 50-requests-a-day free limit
  isn't wasted. Pause between calls and stop cleanly on a 429.
- Write out/loan_rows.csv in the answer-key columns plus the quotes,
  needs_review, review_reasons and the model used.
- Add offline tests with fake model replies (no network) covering a
  clean row, the anniversary, the percent margin, the amendment, an
  invented quote, a rule failure, an unreadable reply, reuse of saved
  answers, and a check that no key appears in any file.
