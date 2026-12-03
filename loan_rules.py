"""Validation rules for the five loan fields.

    1. borrower            legal name of the borrower
    2. commitment_amount   amount the lenders commit
    3. maturity_date       final repayment date
    4. covenants           the two financial promises the borrower makes:
                             max_leverage_ratio          Total Debt / EBITDA must stay AT OR BELOW
                             min_interest_coverage_ratio EBITDA / Interest must stay AT OR ABOVE
                           Either may be absent (covenant-lite loans).
    5. margin              one flat rate, or the full pricing grid

Every rule rejects a value that breaks it. All limits are constants at the
top so they can be tuned in one place.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------
BORROWER_MIN_LEN = 2
BORROWER_MAX_LEN = 200

COMMITMENT_MIN = Decimal("1000000")          # 1 million
COMMITMENT_MAX = Decimal("25000000000")      # 25 billion

MATURITY_EARLIEST = date(2000, 1, 1)
MATURITY_LATEST = date(2060, 12, 31)

LEVERAGE_COVENANT_MIN = Decimal("0.50")      # x EBITDA
LEVERAGE_COVENANT_MAX = Decimal("10.00")
COVERAGE_COVENANT_MIN = Decimal("1.00")      # x interest; below 1.00 EBITDA wouldn't cover interest
COVERAGE_COVENANT_MAX = Decimal("20.00")

MARGIN_BPS_MIN = 0
MARGIN_BPS_MAX = 2000                        # 20.00% over the base rate
GRID_MIN_TIERS = 2
GRID_MAX_TIERS = 10
GRID_CATCH_ALL = Decimal("99.00")            # top tier's threshold: "everything above the last real tier"

_STRICT = ConfigDict(extra="forbid", str_strip_whitespace=True, validate_assignment=True)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _ratio(lo: Decimal, hi: Decimal):
    return Annotated[Decimal, Field(ge=lo, le=hi, max_digits=5, decimal_places=2)]


def _reject_float(v):
    # Floats can't hold most decimals exactly (0.1 + 0.2 != 0.3). Numbers must
    # arrive as strings or ints; the CSV and JSON loaders already do this.
    if isinstance(v, float):
        raise ValueError("number arrived as a float; send it as a string or int so no precision is lost")
    return v


# Half basis points are allowed: 1.875% is 187.5 bps (AGR-2026-012 in the new agreements).
MARGIN_BPS_STEP = Decimal("0.5")
Bps = Annotated[Decimal, Field(ge=MARGIN_BPS_MIN, le=MARGIN_BPS_MAX, decimal_places=1, multiple_of=MARGIN_BPS_STEP)]


# ---------------------------------------------------------------------------
# 4. Covenants
# ---------------------------------------------------------------------------
class Covenants(BaseModel):
    model_config = _STRICT

    # Both keys are required; either value may be None (blank), which is not the same as missing.
    max_leverage_ratio: Optional[_ratio(LEVERAGE_COVENANT_MIN, LEVERAGE_COVENANT_MAX)]
    min_interest_coverage_ratio: Optional[_ratio(COVERAGE_COVENANT_MIN, COVERAGE_COVENANT_MAX)]

    _no_float = field_validator("*", mode="before")(classmethod(lambda cls, v: _reject_float(v)))

    @property
    def is_covenant_lite(self) -> bool:
        return self.max_leverage_ratio is None and self.min_interest_coverage_ratio is None


# ---------------------------------------------------------------------------
# 5. Margin: flat rate or full pricing grid
# ---------------------------------------------------------------------------
class FlatMargin(BaseModel):
    model_config = _STRICT

    type: Literal["flat"] = "flat"
    bps: Bps

    _no_float = field_validator("bps", mode="before")(classmethod(lambda cls, v: _reject_float(v)))


class GridTier(BaseModel):
    """Margin that applies while leverage is below `leverage_threshold`
    (and at or above the previous tier's threshold)."""
    model_config = _STRICT

    leverage_threshold: Annotated[Decimal, Field(gt=0, le=GRID_CATCH_ALL, max_digits=5, decimal_places=2)]
    margin_bps: Bps

    _no_float = field_validator("leverage_threshold", "margin_bps", mode="before")(classmethod(lambda cls, v: _reject_float(v)))


class PricingGrid(BaseModel):
    """The whole grid is kept, every tier in order."""
    model_config = _STRICT

    type: Literal["grid"] = "grid"
    tiers: Annotated[list[GridTier], Field(min_length=GRID_MIN_TIERS, max_length=GRID_MAX_TIERS)]

    @model_validator(mode="after")
    def _grid_shape(self):
        t = self.tiers
        for prev, cur in zip(t, t[1:]):
            if cur.leverage_threshold <= prev.leverage_threshold:
                raise ValueError(
                    f"tier thresholds must rise strictly ({prev.leverage_threshold} then {cur.leverage_threshold})"
                )
            if cur.margin_bps < prev.margin_bps:
                raise ValueError(
                    f"margin must not fall as leverage rises "
                    f"({prev.margin_bps} bps then {cur.margin_bps} bps)"
                )
        if t[-1].leverage_threshold != GRID_CATCH_ALL:
            raise ValueError(
                f"last tier must be the catch-all at {GRID_CATCH_ALL} so every leverage level has a margin"
            )
        if t[-2].leverage_threshold > LEVERAGE_COVENANT_MAX:
            raise ValueError(f"real tier thresholds must be at or below {LEVERAGE_COVENANT_MAX}x")
        if t[0].margin_bps == t[-1].margin_bps:
            raise ValueError("every tier has the same margin; use a flat margin instead")
        return self

    def margin_for(self, leverage: Decimal) -> Decimal:
        """Margin in bps at a given leverage."""
        for tier in self.tiers:
            if leverage < tier.leverage_threshold:
                return tier.margin_bps
        return self.tiers[-1].margin_bps


Margin = Annotated[Union[FlatMargin, PricingGrid], Field(discriminator="type")]


# ---------------------------------------------------------------------------
# The loan
# ---------------------------------------------------------------------------
class Loan(BaseModel):
    model_config = _STRICT

    # 1
    borrower: Annotated[str, StringConstraints(min_length=BORROWER_MIN_LEN, max_length=BORROWER_MAX_LEN)]
    # 2
    commitment_amount: Annotated[Decimal, Field(ge=COMMITMENT_MIN, le=COMMITMENT_MAX, decimal_places=2)]
    # 3
    maturity_date: date
    # 4
    covenants: Covenants
    # 5
    margin: Margin

    @field_validator("borrower")
    @classmethod
    def _borrower_clean(cls, v: str) -> str:
        if _CONTROL_CHARS.search(v):
            raise ValueError("borrower contains control characters (tab, newline, etc.)")
        if not re.search(r"[A-Za-z]", v):
            raise ValueError("borrower must contain at least one letter")
        if "  " in v:
            raise ValueError("borrower has repeated spaces")
        return v

    @field_validator("commitment_amount", mode="before")
    @classmethod
    def _commitment_not_float(cls, v):
        return _reject_float(v)

    @field_validator("maturity_date", mode="before")
    @classmethod
    def _iso_date_only(cls, v):
        if isinstance(v, (int, float)):
            raise ValueError("maturity_date must be a date written YYYY-MM-DD, not a number")
        if isinstance(v, str) and not _ISO_DATE.fullmatch(v.strip()):
            raise ValueError("maturity_date must be written YYYY-MM-DD")
        return v

    @field_validator("maturity_date")
    @classmethod
    def _maturity_range(cls, v: date) -> date:
        if not (MATURITY_EARLIEST <= v <= MATURITY_LATEST):
            raise ValueError(f"maturity_date must be between {MATURITY_EARLIEST} and {MATURITY_LATEST}")
        return v

    @model_validator(mode="after")
    def _grid_fits_covenant(self):
        # A grid tier that starts above the leverage covenant can only apply once
        # the borrower is already in breach, so it is almost certainly a typo.
        cap = self.covenants.max_leverage_ratio
        if isinstance(self.margin, PricingGrid) and cap is not None:
            real = [t.leverage_threshold for t in self.margin.tiers[:-1]]
            above = [x for x in real if x > cap]
            if above:
                raise ValueError(
                    f"pricing grid has tier thresholds {above} above the {cap}x leverage covenant"
                )
        return self
