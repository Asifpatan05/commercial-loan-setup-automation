"""Load the loan CSV through the rules and report every failure.

Usage:
    python load_loans.py data/hand_checked_loans.csv

Exit code is 0 only if every row passes, so this can gate a pipeline.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from loan_rules import Covenants, FlatMargin, Loan, PricingGrid

EXPECTED_COLUMNS = [
    "agreement_id", "borrower_name", "commitment_amount", "maturity_date",
    "margin_type", "flat_margin_bps", "pricing_grid",
    "max_leverage_ratio", "min_interest_coverage_ratio",
    "checked_by", "checked_date",
]


class CsvRow(BaseModel):
    """One CSV row exactly as written. Blank cells become None."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agreement_id: Annotated[str, Field(pattern=r"^AGR-\d{4}-\d{3}$")]
    borrower_name: str
    commitment_amount: str
    maturity_date: str
    margin_type: Literal["flat", "grid"]
    flat_margin_bps: Optional[str] = None
    pricing_grid: Optional[str] = None
    max_leverage_ratio: Optional[str] = None
    min_interest_coverage_ratio: Optional[str] = None
    checked_by: Optional[str] = None
    checked_date: Optional[date] = None

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return None if isinstance(v, str) and v.strip() == "" else v

    @field_validator("flat_margin_bps")
    @classmethod
    def _whole_bps(cls, v):
        if v is not None and not re.fullmatch(r"\d+(\.\d)?", v):
            raise ValueError("flat_margin_bps must be basis points with at most one decimal place, e.g. 187.5")
        return v

    @model_validator(mode="after")
    def _one_margin_only(self):
        if self.margin_type == "flat":
            if self.flat_margin_bps is None:
                raise ValueError("margin_type is flat but flat_margin_bps is blank")
            if self.pricing_grid is not None:
                raise ValueError("margin_type is flat but pricing_grid is also filled in")
        else:
            if self.pricing_grid is None:
                raise ValueError("margin_type is grid but pricing_grid is blank")
            if self.flat_margin_bps is not None:
                raise ValueError("margin_type is grid but flat_margin_bps is also filled in")
        return self

    def to_loan(self) -> Loan:
        if self.margin_type == "flat":
            margin = {"type": "flat", "bps": self.flat_margin_bps}
        else:
            try:
                # parse_float=str keeps 1.50 exactly as written
                tiers = json.loads(self.pricing_grid, parse_float=str)
            except json.JSONDecodeError as e:
                raise ValueError(f"pricing_grid is not valid JSON: {e}") from None
            margin = {"type": "grid", "tiers": tiers}
        return Loan.model_validate({
            "borrower": self.borrower_name,
            "commitment_amount": self.commitment_amount,
            "maturity_date": self.maturity_date,
            "covenants": {
                "max_leverage_ratio": self.max_leverage_ratio,
                "min_interest_coverage_ratio": self.min_interest_coverage_ratio,
            },
            "margin": margin,
        })


def load_csv(path: Path) -> tuple[dict[str, Loan], list[tuple[int, str, str]]]:
    """Return (loans by agreement_id, problems as (line, id, message))."""
    loans: dict[str, Loan] = {}
    problems: list[tuple[int, str, str]] = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != EXPECTED_COLUMNS:
            raise SystemExit(f"{path}: columns are {reader.fieldnames}, expected {EXPECTED_COLUMNS}")
        for line, raw in enumerate(reader, start=2):
            rid = raw.get("agreement_id") or "?"
            try:
                row = CsvRow.model_validate(raw)
                loan = row.to_loan()
            except ValidationError as e:
                for err in e.errors():
                    where = ".".join(str(p) for p in err["loc"]) or "(row)"
                    problems.append((line, rid, f"{where}: {err['msg']}"))
                continue
            except ValueError as e:
                problems.append((line, rid, str(e)))
                continue
            if row.agreement_id in loans:
                problems.append((line, rid, "duplicate agreement_id"))
                continue
            loans[row.agreement_id] = loan
    return loans, problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    loans, problems = load_csv(Path(argv[1]))
    failed = {rid for _, rid, _ in problems}
    print(f"{len(loans)} loaded, {len(failed)} rejected")
    for line, rid, msg in problems:
        print(f"  line {line} {rid}: {msg}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
