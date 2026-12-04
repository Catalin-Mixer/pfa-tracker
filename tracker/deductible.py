"""The deductible share of an expense or a fixed asset: the part used for the PFA (a car used 50% for the
business is 50% deductible). Every expense and asset stores its own share, as a percentage; expenses stored
before shares existed are 100%, so their totals never change."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from . import settings
from .config import CENT
from .parsing import canonical

FULL = "100"


def clean_share(text: str | None) -> str:
    """A share as typed ("50", "50%", "33,33") → its stored form ("50", "33.33"); raises ValueError.
    From 1 to 100, at most two decimals."""
    t = (text or "").strip().removesuffix("%").strip().replace(",", ".")
    bad = ValueError(f"the deductible share must be a percentage from 1 to 100, e.g. 50 (not '{(text or '').strip()}')")
    if not t or not t.isascii() or t.count(".") > 1 or not t.replace(".", "").isdigit():
        raise bad
    try:
        value = Decimal(t)
    except InvalidOperation:
        raise bad
    if not 1 <= value <= 100:
        raise bad
    if value != value.quantize(CENT):
        raise ValueError("the deductible share can have at most two decimals")
    return canonical(value)


def deductible_part(amount_ron, share: str) -> Decimal:
    """The deductible part of an amount in RON, to the ban. At 100% it is the amount itself, unrounded, so
    expenses stored before shares existed keep exactly the totals they had."""
    amount = Decimal(str(amount_ron))
    if Decimal(share) == 100:
        return amount
    return (amount * Decimal(share) / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def preset_for(category: str, year: str) -> str | None:
    """The deductible share settings.json gives an expense category in a year (deductible_categories), as a
    stored share, or None. Categories match without regard to case or extra spaces."""
    presets, _src, _err = settings.share_presets(year)
    wanted = " ".join((category or "").split()).casefold()
    for name, pct in presets.items():
        if " ".join(name.split()).casefold() == wanted and wanted:
            return canonical(pct)
    return None


def display(share: str) -> str:
    """50 → "50%", 33.33 → "33,33%"."""
    return share.replace(".", ",") + "%"
