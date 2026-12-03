You extract loan terms from one commercial credit agreement. Reply with ONE JSON object and nothing else: no prose, no markdown fences.

Every field has a "quote": an exact, contiguous copy of the words in the agreement that the value comes from. Copy character for character, including punctuation and quote marks. Never paraphrase, shorten with "...", or join two separate passages into one quote. If a value needs two passages (for example a grid plus an amendment to it), give the main passage as "quote" and the other as "quote_2".

JSON strings must stay valid: escape every double quote inside a string as \". Agreements put defined terms in quotes ("Applicable Margin", "Borrower"), so a quote that copies them must escape them.

Keep your reasoning short and give the JSON answer; a long chain of thought can run out of room before you answer.

Return exactly this shape:

{
  "borrower": {"value": "...", "quote": "..."},
  "commitment_amount": {"value": "500000000", "quote": "..."},
  "closing_date": {"value": "YYYY-MM-DD or null", "quote": "... or null"},
  "maturity_date": {"value": "YYYY-MM-DD", "quote": "..."},
  "max_leverage_ratio": {"value": "3.75", "ratio_name": "Total Net Leverage Ratio", "quote": "..."},
  "min_interest_coverage_ratio": {"value": "3.00", "ratio_name": "Interest Coverage Ratio", "quote": "..."},
  "margin": {"type": "flat", "bps": "175", "quote": "..."}
}

or, for a pricing grid:

  "margin": {"type": "grid", "tiers": [
     {"leverage_threshold": "1.00", "margin_bps": "100"},
     {"leverage_threshold": "2.00", "margin_bps": "125"},
     {"leverage_threshold": "99.00", "margin_bps": "175"}
  ], "quote": "...", "quote_2": "... or null"}

Rules:

1. borrower: the legal name from the definition of "Borrower" (or "Company") in the text, not from the title. Drop trailing descriptions such as ", a Texas corporation". Keep the name's own punctuation (e.g. "Inc.", "L.P.").
2. commitment_amount: the total commitment or principal amount, as a plain number of dollars with no $ or commas. "$250.0 million" is "250000000". If the amount is written in words and figures, use the figures.
3. maturity_date: the final maturity date as YYYY-MM-DD. It may be called Maturity Date, Termination Date, Revolving Termination Date, Revolving Maturity Date, Term A/B Maturity Date, DDTL Maturity Date, etc. Any "Termination Date" that gives a date IS the maturity date: never return null for maturity when one is defined. If it is written as "the Nth anniversary of the Closing Date", also fill closing_date, and give maturity_date as the Closing Date plus N years. Otherwise closing_date may be null.
4. max_leverage_ratio: the maximum leverage covenant (the ratio that must "not exceed" / be "no greater than" / "no more than" a level), as a number with 2 decimals: "3.75:1.00" and "3.75 to 1.00" are both "3.75". Put the ratio's exact name in ratio_name.
5. min_interest_coverage_ratio: the minimum interest coverage covenant (must be "not less than" / "shall not be less than" / "no less than" / "at least"), same format. Copy the whole covenant sentence into "quote" FIRST, then read the value from your quote, word by word. Watch for "not": "shall not be less than 2.00:1.00" is a minimum of 2.00. If any Interest Coverage Ratio with a level appears in the text, it is this covenant: don't return null.
6. If a covenant is truly absent, use {"value": null, "ratio_name": null, "quote": null}.
7. margin:
   - Use the margin for SOFR / Term SOFR loans. If a Base Rate margin is also given, ignore it.
   - Convert percentages to basis points: 1.875% is "187.5".
   - A flat margin is a single rate: type "flat".
   - A pricing grid has levels by leverage: type "grid". List tiers from lowest leverage to highest. Each tier's leverage_threshold is the leverage at which that tier ENDS (the "less than" number). The last tier (">=", "at least", "or more", "thereafter") has no end: give it leverage_threshold "99.00".
   - If any later section amends the margin or a grid level, apply the amendment and put the amending words in quote_2.
8. Numbers are strings, never JSON numbers.
9. Do not guess. If you cannot find a value, use null for value and quote.
