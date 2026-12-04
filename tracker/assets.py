"""Fixed assets (mijloace fixe) and their straight-line depreciation (amortizare liniară).

An asset costing more than the year's fixed-asset threshold is not deducted when it is paid: its cost is
deducted over its useful life, in equal monthly parts, starting the month after it is put into use. Each
year deducts the months it covers. Only the deductible share of the cost is deducted (a car used 50% for
the PFA: half of it).

Rounding: what has been depreciated by the end of a year is the cost × the months up to then ÷ all the
months, rounded to the ban; each year deducts the difference from the year before. The years therefore
always add up exactly to the cost, and the last year takes what is left.

Each asset keeps the useful life and share it was entered with. The threshold and the useful-life range of
its class are checked when it is added (and again only if its cost, date or class is changed), so editing
settings.json later never changes assets already entered.
"""
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from . import settings
from .config import CENT
from .deductible import FULL, clean_share, deductible_part
from .formatting import money
from .parsing import canonical, parse_amount, parse_date
from .rates import convert, load_rates

ZERO = Decimal(0)


def r2(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def first_month(in_use: date) -> tuple[int, int]:
    """The month depreciation starts: the month after the asset is put into use."""
    return (in_use.year + 1, 1) if in_use.month == 12 else (in_use.year, in_use.month + 1)


def months_by_year(in_use: date, months: int) -> dict[str, int]:
    """How many months of depreciation fall in each year, in order."""
    year, month = first_month(in_use)
    out: dict[str, int] = {}
    left = months
    while left > 0:
        here = min(left, 13 - month)
        out[str(year)] = here
        left -= here
        year, month = year + 1, 1
    return out


def schedule(cost: Decimal, months: int, in_use: date) -> dict[str, Decimal]:
    """The depreciation of each year, {year: amount}; the amounts add up exactly to the cost."""
    if months < 1:
        raise ValueError("the useful life must be at least one month")
    cost = Decimal(str(cost))
    out, done, counted = {}, 0, ZERO
    for year, n in months_by_year(in_use, months).items():
        done += n
        by_end = cost if done == months else r2(cost * done / months)
        out[year] = by_end - counted
        counted = by_end
    return out


def last_month(in_use: date, months: int) -> tuple[int, int]:
    year, month = first_month(in_use)
    index = year * 12 + month - 1 + months - 1
    return index // 12, index % 12 + 1


def deductible_cost(row) -> Decimal:
    return deductible_part(row["amount_ron"], row["deductible_share"])


def plan(row) -> dict:
    """An asset's whole depreciation: "full" (of the cost) and "deductible" (of the deductible share of the
    cost), each {year: amount}, with the first and last month ("YYYY-MM")."""
    in_use = date.fromisoformat(row["in_use_date"])
    months = int(row["useful_life_months"])
    first, last = first_month(in_use), last_month(in_use, months)
    return {"full": schedule(Decimal(row["amount_ron"]), months, in_use),
            "deductible": schedule(deductible_cost(row), months, in_use),
            "first": f"{first[0]:04d}-{first[1]:02d}", "last": f"{last[0]:04d}-{last[1]:02d}"}


def by_year(rows) -> tuple[dict[str, Decimal], dict[str, Decimal], dict[str, int]]:
    """For all assets: (deductible depreciation per year, full depreciation per year, how many assets
    are depreciated in each year)."""
    deductible, full, counts = defaultdict(Decimal), defaultdict(Decimal), defaultdict(int)
    for row in rows:
        p = plan(row)
        for year, amount in p["deductible"].items():
            deductible[year] += amount
            full[year] += p["full"][year]
            counts[year] += 1
    return deductible, full, counts


def position(row, year: str) -> dict:
    """Where an asset stands in a year: the depreciation of that year (full and deductible), what has been
    depreciated by the end of it, and what is left to depreciate after it."""
    p = plan(row)
    cost = Decimal(row["amount_ron"])
    done = sum((v for y, v in p["full"].items() if y <= year), ZERO)
    done_deductible = sum((v for y, v in p["deductible"].items() if y <= year), ZERO)
    return {**p, "year_full": p["full"].get(year, ZERO), "year_deductible": p["deductible"].get(year, ZERO),
            "accumulated": done, "accumulated_deductible": done_deductible, "remaining": cost - done,
            "deductible_cost": deductible_cost(row)}


# Checking an asset before it is stored

FIELDS = ("description", "asset_class", "date", "in_use_date", "amount", "currency", "useful_life_years",
          "deductible_share")


def build(form: dict, previous=None, conversion: dict | None = None, default_share: str | None = None) -> dict:
    """Checks an asset's fields and returns the row to store; raises ValueError with the reason.

    form: description, asset_class (a class key from settings.json), date (of purchase), in_use_date (the day
    it was put into use), amount, currency, useful_life_years (whole years within the class's range; empty =
    the shortest), deductible_share (percentage; empty = 100).
    previous: the stored row when an asset is being changed. Its conversion is kept when the amount, currency
    and date are unchanged, and the threshold and the class's range are only checked again for what changed.
    conversion: the conversion to keep (currency, rate, rate_date, amount_ron) instead of converting again: an
    expense moved to Assets keeps the one it had. The threshold is still checked.
    default_share: the share when none is given (an expense moved to Assets keeps its own); otherwise 100%.
    """
    description = " ".join((form.get("description") or "").split())
    if not description:
        raise ValueError("description is empty")
    bought = parse_date(form.get("date") or "")
    if not (form.get("in_use_date") or "").strip():
        raise ValueError("the date it was put into use is missing")
    in_use = parse_date(form["in_use_date"])
    if in_use < bought:
        raise ValueError(f"it cannot be put into use ({in_use.isoformat()}) before it was bought ({bought.isoformat()})")
    value = parse_amount(form.get("amount") or "")
    if value <= 0:
        raise ValueError("amount must be positive")
    currency = (form.get("currency") or "RON").strip().upper()
    currency = "RON" if currency == "LEI" else currency
    same_cost = (previous is not None and previous["date"] == bought.isoformat() and previous["currency"] == currency
                 and Decimal(previous["amount"]) == value)
    if same_cost:
        conv = {k: previous[k] for k in ("currency", "rate", "rate_date", "amount_ron")}
    elif conversion is not None:
        conv = {k: conversion[k] for k in ("currency", "rate", "rate_date", "amount_ron")}
    else:
        rates, rates_err = load_rates()
        conv = convert(rates, rates_err, value, currency, bought)
    key = (form.get("asset_class") or "").strip()
    years_text = (form.get("useful_life_years") or "").strip()
    same_life = (previous is not None and previous["asset_class"] == key
                 and (not years_text or years_text == str(int(previous["useful_life_months"]) // 12)))
    year = str(bought.year)
    values = err = None
    if not (same_cost and same_life):
        values, src, err = settings.asset_settings(year)
        if values is None:
            raise ValueError(err)
    if not same_cost and not Decimal(conv["amount_ron"]) > values["threshold"]:
        raise ValueError(f"{money(conv['amount_ron'])} RON is not above the fixed-asset threshold of "
                         f"{money(values['threshold'])} RON for {year}, so it is not a fixed asset: add it under "
                         f"Expenses, where it is deducted in full")
    if same_life:
        months = int(previous["useful_life_months"])
        label, code = previous["class_label"], previous["class_code"]
    else:
        cls = values["classes"].get(key)
        if cls is None:
            known = ", ".join(f"{k} ({c['label']})" for k, c in values["classes"].items())
            raise ValueError(f"choose the asset's class ({known})" if not key
                             else f"there is no asset class '{key}' in settings.json for {year} (there are: {known})")
        if years_text:
            if not years_text.isascii() or not years_text.isdigit():
                raise ValueError(f"the useful life must be a whole number of years (not '{years_text}')")
            life = int(years_text)
        else:
            life = cls["min_years"]
        if not cls["min_years"] <= life <= cls["max_years"]:
            raise ValueError(f"the useful life of {cls['label'].lower()} must be from {cls['min_years']} to "
                             f"{cls['max_years']} years, not {life}")
        months, label, code = life * 12, cls["label"], cls["code"]
    share_text = (form.get("deductible_share") or "").strip()
    if share_text:
        share = clean_share(share_text)
    else:
        share = previous["deductible_share"] if previous is not None else (default_share or FULL)
    return {"description": description, "asset_class": key, "class_label": label, "class_code": code,
            "date": bought.isoformat(), "in_use_date": in_use.isoformat(), "amount": canonical(value), **conv,
            "useful_life_months": months, "deductible_share": share}


def above_threshold(amount_ron, year: str) -> Decimal | None:
    """The year's fixed-asset threshold when an amount is above it (an expense that may be a fixed asset),
    else None. Nothing when settings.json has no threshold for that year."""
    values, _src, _err = settings.asset_settings(year)
    if values and Decimal(str(amount_ron)) > values["threshold"]:
        return values["threshold"]
    return None
