# Prompt: extraction script

Write extract.py to build a loan row for each of the 40 agreements in
data/new_agreements_jul_nov_2026.csv, using a free model on OpenRouter.

- Read the key only from the OPENROUTER_API_KEY environment variable
  (a Codespaces secret). Never write it to a file. Stop with a clear
  message if it's missing.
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
- Save each raw reply in out/raw/ as it arrives and reuse it on rerun,
  so the 50-requests-a-day free limit isn't wasted. Pause between calls
  and stop cleanly on a 429.
- Write out/loan_rows.csv in the answer-key columns plus the quotes,
  needs_review, review_reasons and the model used.
- Add offline tests with fake model replies (no network) covering a
  clean row, the anniversary, the percent margin, the amendment, an
  invented quote, a rule failure and an unreadable reply.
