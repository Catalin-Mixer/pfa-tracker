from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from . import assets, caen, db, settings
from .config import CENT
from .formatting import money, number

ZERO = Decimal(0)
FALLBACK_TAX_RATE = Decimal("0.10")


def r2(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def _cas(net: Decimal, s: dict) -> tuple[Decimal, str]:
    mw, low_n, high_n = s["minimum_wage"], s["cas_low_wages"], s["cas_high_wages"]
    low, high = low_n * mw, high_n * mw
    if net < low:
        return ZERO, f"net income is under {number(low_n)} minimum wages ({money(low)}), so no CAS is due"
    if net < high:
        return low, (f"net income is between {number(low_n)} and {number(high_n)} minimum wages, "
                     f"so the base is {number(low_n)} × {money(mw)} = {money(low)}")
    return high, (f"net income is at least {number(high_n)} minimum wages ({money(high)}), "
                  f"so the base is {number(high_n)} × {money(mw)} = {money(high)}")


def _cass(net: Decimal, s: dict) -> tuple[Decimal, str]:
    mw = s["minimum_wage"]
    floor, ceiling = s["cass_floor_wages"] * mw, s["cass_ceiling_wages"] * mw
    base = max(net, ZERO)
    if base > ceiling:
        return ceiling, f"net income is above the ceiling of {number(s['cass_ceiling_wages'])} minimum wages, so the base is capped at {money(ceiling)}"
    if base < floor and not s["has_salary"]:
        return floor, f"net income is under the floor of {number(s['cass_floor_wages'])} minimum wages, so the base is raised to {money(floor)}"
    if base < floor:
        return base, "net income is under the floor, but with a salaried job the floor does not apply, so the base is the net income"
    return base, "the base is the net income (between the floor and the ceiling)"


def compute(year: str, income: Decimal, expenses: Decimal) -> dict:
    with localcontext() as ctx:
        ctx.prec = 60   # even absurd amounts must not overflow
        return _compute(year, income, expenses)


def _compute(year: str, income: Decimal, expenses: Decimal) -> dict:
    net = income - expenses
    res = {"net": net, "cas": ZERO, "cass": ZERO, "cas_base": ZERO, "cass_base": ZERO,
           "taxable": max(net, ZERO), "tax": ZERO, "total_due": ZERO, "cas_note": "", "cass_note": "",
           "tax_exempt_note": None}
    s, src, err = settings.tax_settings(year)
    res.update(settings=s, settings_year=src, settings_error=err)
    if s is None:
        res["tax"] = res["total_due"] = r2(res["taxable"] * FALLBACK_TAX_RATE)
        return res
    res["cas_base"], res["cas_note"] = _cas(net, s)
    res["cas"] = r2(res["cas_base"] * s["cas_rate"])
    res["cass_base"], res["cass_note"] = _cass(net, s)
    res["cass"] = r2(res["cass_base"] * s["cass_rate"])
    res["taxable"] = max(net - res["cas"] - res["cass"], ZERO)
    res["tax_exempt_note"] = caen.exemption(year)
    res["tax"] = ZERO if res["tax_exempt_note"] else r2(res["taxable"] * s["income_tax_rate"])
    res["total_due"] = res["cas"] + res["cass"] + res["tax"]
    return res


def year_summary(year: str, income: Decimal = ZERO, expenses: Decimal = ZERO,
                 n_invoices: int = 0, n_expenses: int = 0, *, expenses_paid: Decimal | None = None,
                 expenses_deductible: Decimal | None = None, depreciation: Decimal = ZERO,
                 depreciation_full: Decimal = ZERO, n_assets: int = 0) -> dict:
    """A year's totals and taxes.

    expenses is everything deducted that year: the deductible part of the expenses plus the deductible
    depreciation of fixed assets. Its parts are expenses_paid (what the expenses cost), expenses_deductible
    (their deductible share), depreciation (deductible) and depreciation_full (before the shares).
    Called with expenses alone, the expenses are taken as paid and deductible in full."""
    paid = expenses if expenses_paid is None else expenses_paid
    row = {"year": year, "income": income, "expenses": expenses, "n_invoices": n_invoices, "n_expenses": n_expenses,
           "expenses_paid": paid, "expenses_deductible": paid if expenses_deductible is None else expenses_deductible,
           "depreciation": depreciation, "depreciation_full": depreciation_full, "n_assets": n_assets}
    row.update(compute(year, income, expenses))
    return row


def all_years() -> list[dict]:
    """The totals and taxes of every year with invoices or expenses, or in which a fixed asset was bought or
    depreciated, up to this year (later years of depreciation are not shown yet), newest first."""
    income, n_inv = db.totals_by_year("invoices")
    paid, deductible, n_exp = db.expense_totals_by_year()
    rows = db.list_assets()
    depreciation, depreciation_full, n_assets = assets.by_year(rows)
    this_year = date.today().year
    bought = {r["date"][:4] for r in rows}
    years = set(income) | set(paid) | {y for y in set(depreciation) | bought if y.isdigit() and int(y) <= this_year}
    out = []
    for y in sorted(years, reverse=True):
        dep = depreciation.get(y, ZERO)
        out.append(year_summary(y, income.get(y, ZERO), deductible.get(y, ZERO) + dep, n_inv.get(y, 0),
                                n_exp.get(y, 0), expenses_paid=paid.get(y, ZERO),
                                expenses_deductible=deductible.get(y, ZERO), depreciation=dep,
                                depreciation_full=depreciation_full.get(y, ZERO), n_assets=n_assets.get(y, 0)))
    return out
