# Stage 2 notes: loan rows for the 40 agreements

Source: `data/new_agreements_jul_nov_2026.csv` (40 agreements signed Jul–Nov 2026).

## Blocker before scoring: the answer key doesn't match these agreements

`data/hand_checked_loans.csv` can't be used to score extraction from these 40 texts.

- 20 agreements are marked `has_answer_key = true`, but only 10 of them have an id in the answer key.
  - Flagged here, missing from the key: 003, 007, 010, 013, 016, 022, 024, 027, 033, 037.
  - In the key, not flagged here: 008, 009, 014, 015, 021, 023, 028, 031, 034, 036.
- Even where the ids match, they are different loans, e.g. AGR-2026-001 is Northgate
  Industrial Holdings in the key and Calloway Specialty Chemicals here. All 10 shared ids differ.
- Key maturities run Nov 2026 – Jan 2027; these agreements mature 2030–2033.

**Action:** ask Priya Raman / the course for the answer key that belongs to this file.

## How the 40 texts differ

| What | Variants | Agreements |
|---|---|---|
| Margin form | grid 27, flat 13 | flat: 002, 003, 009, 012, 013, 015, 020, 023, 024, 029, 030, 033, 039 |
| Grid tier labels | Level 1 / I / A, Category, Tier, Pricing Level, none | |
| Grid boundaries | `< 2.00`, `>= x and < y`, `at least x but less than y`, `x or more`, `thereafter` (010) | |
| Order | covenants before definitions | 003, 005, 011, 017, 026, 032, 040 |
| Section numbers | none before the definitions | 014, 018, 020 |
| Amount | `$500,000,000`; `$250.0 million`; words then figures | million: 007, 013, 028 · words: 004, 024 |
| Maturity | a date; or "Nth anniversary of the Closing Date" | anniversary: 001, 011, 020, 031, 038 |
| Ratio format | `3.75:1.00`; `3.50 to 1.00` | "to": 004, 025 |
| Leverage name | 10 names (Leverage, Total, Total Net, Consolidated, Net, First Lien, First Lien Net, Consolidated Net, Senior, Consolidated Total) | |
| Maturity label | Maturity Date, Termination Date, Term B Maturity Date, DDTL Maturity Date, … | |
| Facility type | revolver 18, term loan A 10, term loan B 8, delayed draw 4 | |

## Traps the extraction must handle

- **AGR-2026-019:** Section 2.03 amends the top grid tier from 175 to **200 bps**. The amended grid wins.
- **AGR-2026-012:** margin is `1.875%` = **187.5 bps**. Margins must allow half basis points
  (this also supports reading the key's 112/137/162/187 as 112.5/137.5/…).
- **AGR-2026-012, AGR-2026-029:** separate SOFR and Base Rate margins. Use the **SOFR** margin.
- **AGR-2026-016:** title says "Harlow Industrial Supply, Inc.", definition says
  "Harlow Industrial Supply Corporation". Use the definition; flag for review.

All 27 grids sit within their leverage covenant, and no agreement is covenant-lite.

## OpenRouter key

Not in the repo. It lives in a GitHub **Codespaces secret** named `OPENROUTER_API_KEY`,
which the Codespace exposes as an environment variable. The script reads
`os.environ["OPENROUTER_API_KEY"]` and stops with a clear message if it's missing.
For local runs outside Codespaces, a `.env` file is allowed; `.gitignore` excludes it,
and only `.env.example` (no real key) is committed.

## First full run (Nemotron): 30 clean, 10 flagged

Model: `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`. 7 flags are deliberate
(anniversary maturities 001, 011, 020, 031, 038; SOFR/Base Rate 012; amendment 019, checked:
the 200 bps tier was applied). 3 are real model misses, and in all three the value IS in the text:

| Agreement | Field | Agreement text | What the model did (from its saved reasoning) |
|---|---|---|---|
| AGR-2026-016 | maturity_date | `"Revolving Termination Date" means August 25, 2031.` | Found it, decided a "termination date" isn't a maturity date, returned null |
| AGR-2026-026 | min_interest_coverage_ratio | `Consolidated Interest Coverage Ratio shall not be less than 4.00:1.00` | Misread it as "shall be less than" (dropped "not"), returned null |
| AGR-2026-029 | min_interest_coverage_ratio | `Interest Coverage Ratio shall not be less than 2.00:1.00` | Same misreading, returned null |

The checks worked: each null was flagged, never treated as covenant-lite or guessed.

**Prompt fixes** (in `prompts/extraction_system_prompt.md`):
- "Revolving Termination Date" and any "Termination Date" with a date is the maturity date.
- Copy the coverage covenant sentence into the quote first, then read the value from the quote; watch for "not".
- Escape double quotes inside JSON strings (8 replies broke on unescaped `"Applicable Margin"`).
- Keep reasoning short (3 replies were cut off mid-thinking; calls now also send reasoning effort low).

To apply: `python extract.py --refresh --only AGR-2026-016 --only AGR-2026-026 --only AGR-2026-029`
(3 requests; the free limit resets at 05:30 IST).
