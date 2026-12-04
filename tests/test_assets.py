"""Fixed assets and deductible shares in the core: the depreciation schedule (the month after it is put into use,
split across years, to the ban), the threshold (strictly above), useful lives within their class's range, the
values each asset keeps, deductible shares on expenses and assets with presets from settings, the yearly totals,
Move to assets, backups, and existing expenses keeping exactly the totals they had."""
import io
import json
import sqlite3
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from conftest import LAST_YEAR, YEAR
from files import PDF, PNG
from tracker import assets, backup, db, deductible, services, settings, taxes
from tracker.config import ATTACHMENTS_DIR, DB_PATH

D = Decimal
FIXED_ASSETS = {
    "threshold": 2500, "checked": False, "note": "test values",
    "classes": {"computers": {"label": "Computers and peripherals", "code": "2.2.9", "min_years": 2, "max_years": 4},
                "cars": {"label": "Cars", "code": "2.3.2.1.1", "min_years": 4, "max_years": 6}},
}


def set_year_values(settings_path: Path, year: str = LAST_YEAR, **values) -> None:
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    data["years"].setdefault(year, {}).update(values)
    settings_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


@pytest.fixture
def asset_values(settings_path):
    """Fixed-asset values (threshold 2.500) and a 50% car preset for last year; the current year falls back."""
    set_year_values(settings_path, LAST_YEAR, fixed_assets=FIXED_ASSETS,
                    deductible_categories={"Car (mixed use)": 50})
    return settings_path


def laptop(**changes) -> dict:
    return {"description": "Laptop", "asset_class": "computers", "date": f"{LAST_YEAR}-03-10",
            "in_use_date": f"{LAST_YEAR}-03-15", "amount": "6000", "currency": "RON", "useful_life_years": "3",
            **changes}


def summary(year: str) -> dict:
    return next((s for s in taxes.all_years() if s["year"] == year), None)


# The schedule

def test_the_6000_laptop_example():
    """6.000 lei put into use on 15.03.2025 over 3 years: April 2025 to March 2028."""
    sched = assets.schedule(D("6000"), 36, date(2025, 3, 15))
    assert sched == {"2025": D("1500.00"), "2026": D("2000.00"), "2027": D("2000.00"), "2028": D("500.00")}
    assert sum(sched.values()) == D("6000")
    row = {"amount_ron": "6000.00", "deductible_share": "100", "in_use_date": "2025-03-15", "useful_life_months": 36}
    p = assets.plan(row)
    assert (p["first"], p["last"]) == ("2025-04", "2028-03") and p["deductible"] == p["full"] == sched


def test_the_6000_laptop_in_the_yearly_totals(asset_values):
    out = services.add_asset(laptop())
    assert out.ok, out.error
    assert "depreciated over 3 years" in out.message and f"{LAST_YEAR}-04 to {int(LAST_YEAR) + 3}-03" in out.message
    last, this = summary(LAST_YEAR), summary(YEAR)
    assert last["depreciation"] == D("1500.00") and last["expenses"] == D("1500.00") and last["n_assets"] == 1
    assert last["net"] == D("-1500.00") and last["expenses_paid"] == 0
    assert this["depreciation"] == D("2000.00") and this["expenses"] == D("2000.00")
    assert this == {**taxes.year_summary(YEAR, D(0), D("2000.00"), 0, 0, expenses_paid=D(0), expenses_deductible=D(0),
                                         depreciation=D("2000.00"), depreciation_full=D("2000.00"), n_assets=1)}


@pytest.mark.parametrize("in_use, first", [
    ("2025-03-01", (2025, 4)),      # the first day of a month still starts the month after
    ("2025-03-31", (2025, 4)),
    ("2025-12-01", (2026, 1)),      # December: depreciation starts in January of the next year
    ("2025-12-31", (2026, 1)),
    ("2024-02-29", (2024, 3)),
])
def test_depreciation_starts_the_month_after_it_is_put_into_use(in_use, first):
    assert assets.first_month(date.fromisoformat(in_use)) == first


def test_put_into_use_in_december_deducts_nothing_that_year():
    sched = assets.schedule(D("3600"), 24, date(2025, 12, 20))
    assert sched == {"2026": D("1800.00"), "2027": D("1800.00")}


def test_months_are_split_across_the_years_they_cover():
    assert assets.months_by_year(date(2025, 3, 15), 36) == {"2025": 9, "2026": 12, "2027": 12, "2028": 3}
    assert assets.months_by_year(date(2025, 1, 10), 12) == {"2025": 11, "2026": 1}
    assert assets.months_by_year(date(2024, 12, 31), 24) == {"2025": 12, "2026": 12}


@pytest.mark.parametrize("cost", ["2500.01", "3333.33", "6000", "10000.99", "123456.78", "999999999.99"])
@pytest.mark.parametrize("months", [12, 24, 36, 48, 60, 72, 180])
@pytest.mark.parametrize("in_use", ["2025-01-01", "2025-06-30", "2025-11-15", "2025-12-31"])
def test_the_years_always_add_up_to_the_cost_to_the_ban(cost, months, in_use):
    day = date.fromisoformat(in_use)
    sched = assets.schedule(D(cost), months, day)
    assert sum(sched.values()) == D(cost)
    done = 0
    for year, amount in sched.items():
        done += assets.months_by_year(day, months)[year]
        assert amount > 0 and amount == amount.quantize(D("0.01"))
        # what is depreciated by the end of each year is the cost × months ÷ all months, to the ban
        by_end = sum(v for y, v in sched.items() if y <= year)
        assert abs(by_end - D(cost) * done / months) <= D("0.005")


def test_the_last_year_takes_what_is_left():
    sched = assets.schedule(D("1000"), 36, date(2025, 1, 15))     # 27,777… a month
    assert sched == {"2025": D("305.56"), "2026": D("333.33"), "2027": D("333.33"), "2028": D("27.78")}


def test_register_position_in_a_year(asset_values):
    services.add_asset(laptop())
    row = db.list_assets()[0]
    where = assets.position(row, YEAR)
    assert where["year_full"] == D("2000.00") and where["accumulated"] == D("3500.00") and where["remaining"] == D("2500.00")
    before = assets.position(row, str(int(LAST_YEAR) - 1))
    assert before["year_full"] == 0 and before["accumulated"] == 0 and before["remaining"] == D("6000.00")
    view = services.assets_view(YEAR)
    entry = view["assets"][0]
    assert entry["useful_life_years"] == 3 and entry["share_display"] == "100%" and view["depreciation"] == D("2000.00")
    assert services.assets_view(str(int(LAST_YEAR) - 1))["year"] != str(int(LAST_YEAR) - 1)   # not an offered year


# The threshold: strictly above

@pytest.mark.parametrize("amount, currency, ok", [
    ("2500", "RON", False), ("2500,00", "RON", False), ("2.500", "RON", False), ("2499.99", "RON", False),
    ("2500.01", "RON", True), ("500", "EUR", False), ("500.01", "EUR", True), ("625", "USD", False), ("625.01", "USD", True),
])
def test_the_register_takes_only_what_is_strictly_above_the_threshold(asset_values, amount, currency, ok):
    out = services.add_asset(laptop(amount=amount, currency=currency))
    assert out.ok is ok, out.error
    if not ok:
        assert "is not above the fixed-asset threshold of 2.500,00 RON" in out.error
        assert "add it under Expenses" in out.error and db.list_assets() == []
        assert out.form["amount"] == amount          # what was typed stays in the form


def test_the_threshold_of_the_year_it_was_bought_applies(asset_values, settings_path):
    set_year_values(settings_path, YEAR, fixed_assets={**FIXED_ASSETS, "threshold": 10000})
    assert services.add_asset(laptop()).ok                                   # last year: 2.500
    if date.today() >= date(int(YEAR), 1, 2):
        out = services.add_asset(laptop(date=f"{YEAR}-01-01", in_use_date=f"{YEAR}-01-01"))
        assert not out.ok and "threshold of 10.000,00 RON for " + YEAR in out.error


def test_no_fixed_asset_values_refuses_assets_but_changes_no_taxes(settings_path):
    out = services.add_asset(laptop())
    assert not out.ok and "there are no fixed-asset values" in out.error and "fixed_assets block" in out.error
    assert settings.tax_settings(LAST_YEAR)[2] is None                       # the tax values still work


def test_a_later_year_uses_the_latest_earlier_fixed_asset_values(asset_values):
    values, src, err = settings.asset_settings(YEAR)
    assert err is None and src == LAST_YEAR and values["threshold"] == 2500
    assert services.asset_classes(YEAR)["source"] == LAST_YEAR
    values, src, err = settings.asset_settings(str(int(LAST_YEAR) - 1))
    assert values is None and "no fixed-asset values" in err


@pytest.mark.parametrize("block, message", [
    ("many", "should be a set of values"),
    ({**FIXED_ASSETS, "threshold": 0}, "threshold should be an amount"),
    ({**FIXED_ASSETS, "threshold": "2500"}, "threshold should be an amount"),
    ({**FIXED_ASSETS, "threshold": True}, "threshold should be an amount"),
    ({**FIXED_ASSETS, "classes": {}}, "at least one asset class"),
    ({**FIXED_ASSETS, "classes": {"x": {"label": "X", "min_years": 5, "max_years": 2}}}, "min ≤ max"),
    ({**FIXED_ASSETS, "classes": {"x": {"label": "X", "min_years": 2.5, "max_years": 4}}}, "whole years"),
    ({**FIXED_ASSETS, "classes": {"x": {"min_years": 2, "max_years": 4}}}, "needs a label"),
])
def test_damaged_fixed_asset_values_are_reported(settings_path, block, message):
    set_year_values(settings_path, LAST_YEAR, fixed_assets=block)
    out = services.add_asset(laptop())
    assert not out.ok and message in out.error
    assert summary(LAST_YEAR) is None and services.year_view(LAST_YEAR)   # the rest still works


# Useful life: within the class's range, the shortest when not chosen

def test_the_useful_life_starts_at_the_shortest_of_its_class(asset_values):
    out = services.add_asset(laptop(useful_life_years=""))
    assert out.ok and db.list_assets()[0]["useful_life_months"] == 24
    classes = {c["key"]: c for c in services.asset_classes(LAST_YEAR)["classes"]}
    assert classes["computers"]["default_years"] == 2 and classes["cars"]["min_years"] == 4


@pytest.mark.parametrize("years, ok", [("1", False), ("2", True), ("4", True), ("5", False), ("2.5", False),
                                       ("3,5", False), ("three", False), ("-3", False), ("٣", False)])
def test_the_useful_life_must_be_within_the_range(asset_values, years, ok):
    out = services.add_asset(laptop(useful_life_years=years))
    assert out.ok is ok, out.error
    if not ok:
        assert "useful life" in out.error


def test_an_unknown_or_missing_class_is_refused(asset_values):
    out = services.add_asset(laptop(asset_class="spaceships"))
    assert not out.ok and "no asset class 'spaceships'" in out.error and "computers (Computers and peripherals)" in out.error
    out = services.add_asset(laptop(asset_class=""))
    assert not out.ok and "choose the asset's class" in out.error


@pytest.mark.parametrize("changes, message", [
    ({"description": "  "}, "description is empty"),
    ({"in_use_date": ""}, "put into use is missing"),
    ({"in_use_date": f"{LAST_YEAR}-03-09"}, "before it was bought"),
    ({"date": "2099-01-01", "in_use_date": "2099-01-01"}, "in the future"),
    ({"date": "1999-12-31"}, "before 2000"),
    ({"amount": "-6000"}, "amount must be positive"),
    ({"amount": "abc"}, "unrecognised amount"),
    ({"currency": "XYZ"}, "no rates for XYZ"),
    ({"deductible_share": "0"}, "from 1 to 100"),
])
def test_wrong_asset_fields_are_refused(asset_values, changes, message):
    out = services.add_asset(laptop(**changes))
    assert not out.ok and message in out.error and db.list_assets() == []


# Each asset keeps what it was entered with

def test_editing_settings_later_never_changes_an_asset(asset_values, settings_path):
    services.add_asset(laptop(deductible_share="80"))
    before = summary(LAST_YEAR)["depreciation"], summary(YEAR)["depreciation"]
    set_year_values(settings_path, LAST_YEAR, fixed_assets={
        **FIXED_ASSETS, "threshold": 50000,
        "classes": {"computers": {"label": "Renamed", "min_years": 5, "max_years": 8}}})
    assert (summary(LAST_YEAR)["depreciation"], summary(YEAR)["depreciation"]) == before
    row = db.list_assets()[0]
    assert row["useful_life_months"] == 36 and row["class_label"] == "Computers and peripherals"
    # a change that touches neither the cost nor the class keeps everything
    out = services.update_asset(row["id"], {**laptop(description="Laptop Dell"), "deductible_share": ""})
    assert out.ok, out.error
    row = db.list_assets()[0]
    assert row["description"] == "Laptop Dell" and row["useful_life_months"] == 36 and row["deductible_share"] == "80"
    # a new cost is checked against the threshold again
    out = services.update_asset(row["id"], laptop(amount="7000"))
    assert not out.ok and "threshold of 50.000,00 RON" in out.error and db.list_assets()[0]["amount"] == "6000"
    # a new useful life is checked against the class's range as it is now
    out = services.update_asset(row["id"], laptop(useful_life_years="4"))
    assert not out.ok and "from 5 to 8 years" in out.error


def test_an_edit_keeps_the_conversion_unless_the_cost_changes(asset_values, rates_path):
    assert services.add_asset(laptop(amount="2000", currency="EUR")).ok          # 10.000 RON at 5
    row = db.list_assets()[0]
    rates_path.write_text(rates_path.read_text().replace("5.0000", "6.0000"))
    services.update_asset(row["id"], laptop(amount="2000", currency="EUR", description="Laptop (new name)"))
    assert db.list_assets()[0]["amount_ron"] == "10000.00"
    services.update_asset(row["id"], laptop(amount="2100", currency="EUR"))
    assert db.list_assets()[0]["amount_ron"] == "12600.00"


def test_asset_proofs_are_kept_apart_and_deleted_with_the_asset(asset_values):
    out = services.add_asset(laptop(), ("factura laptop.pdf", PDF))
    row = db.list_assets()[0]
    assert out.ok and row["attachment"] == f"{row['id']}_factura_laptop.pdf"
    assert (ATTACHMENTS_DIR / "assets" / row["attachment"]).read_bytes() == PDF
    found = services.proof("assets", row["id"])
    assert found and found[1] == "factura_laptop.pdf"
    bad = services.add_asset(laptop(), ("fake.pdf", PNG))
    assert not bad.ok and len(db.list_assets()) == 1
    out = services.delete("assets", row["id"])
    assert out.ok and out.message == "Asset deleted." and out.year == LAST_YEAR
    assert not (ATTACHMENTS_DIR / "assets" / row["attachment"]).exists() and db.list_assets() == []
    assert summary(LAST_YEAR) is None
    assert not services.delete("assets", row["id"]).ok and not services.delete("nothing", 1).ok


# Deductible shares

@pytest.mark.parametrize("text, stored", [("50", "50"), ("50%", "50"), (" 50 % ", "50"), ("33,33", "33.33"),
                                          ("33.3", "33.3"), ("100", "100"), ("100.00", "100"), ("1", "1")])
def test_shares_as_typed(text, stored):
    assert deductible.clean_share(text) == stored


@pytest.mark.parametrize("text", ["0", "0.5", "100.01", "101", "-50", "abc", "", "50.555", "1e2", "NaN", "５０", "50%%"])
def test_impossible_shares_are_refused(text):
    with pytest.raises(ValueError):
        deductible.clean_share(text)


def test_the_deductible_part_is_rounded_to_the_ban_per_expense():
    assert deductible.deductible_part("401.00", "50") == D("200.50")
    assert deductible.deductible_part("0.01", "50") == D("0.01")          # half a ban rounds up
    assert deductible.deductible_part("100.00", "33.33") == D("33.33")
    assert str(deductible.deductible_part("123.45", "100")) == "123.45"   # at 100% the amount itself


def test_an_expense_with_a_share_counts_only_its_deductible_part(asset_values):
    out = services.add_expense({"date": f"{LAST_YEAR}-05-01", "description": "Fuel", "category": "fuel",
                                "amount": "401", "currency": "RON", "deductible_share": "50"})
    assert out.ok and db.list_year("expenses", LAST_YEAR)[0]["deductible_share"] == "50"
    s = summary(LAST_YEAR)
    assert s["expenses_paid"] == D("401.00") and s["expenses_deductible"] == D("200.50")
    assert s["expenses"] == D("200.50") and s["net"] == D("-200.50")
    assert services.expense_for_edit(1)["deductible_share"] == "50"


def test_a_category_preset_fills_the_share_of_new_expenses(asset_values):
    for i, category in enumerate(["Car (mixed use)", "  car   (MIXED use) ", "Car", ""]):
        services.add_expense({"date": f"{LAST_YEAR}-05-0{i + 1}", "description": f"e{i}", "category": category,
                              "amount": "100", "currency": "RON"})
    assert [r["deductible_share"] for r in db.list_year("expenses", LAST_YEAR)] == ["50", "50", "100", "100"]
    # a share typed in wins over the preset
    services.add_expense({"date": f"{LAST_YEAR}-06-01", "description": "x", "category": "Car (mixed use)",
                          "amount": "100", "currency": "RON", "deductible_share": "70"})
    assert db.list_year("expenses", LAST_YEAR)[-1]["deductible_share"] == "70"


def test_editing_an_expense_keeps_its_share_unless_one_is_typed(asset_values):
    services.add_expense({"date": f"{LAST_YEAR}-05-01", "description": "Fuel", "amount": "100", "currency": "RON"})
    row_id = db.list_year("expenses", LAST_YEAR)[0]["id"]
    # the old forms send no share: the category now matching a preset must not change the expense
    out = services.update_expense(row_id, {"date": f"{LAST_YEAR}-05-01", "description": "Fuel",
                                           "category": "Car (mixed use)", "amount": "100", "currency": "RON"})
    assert out.ok and db.get("expenses", row_id)["deductible_share"] == "100"
    services.update_expense(row_id, {"date": f"{LAST_YEAR}-05-01", "description": "Fuel", "category": "",
                                     "amount": "100", "currency": "RON", "deductible_share": "25"})
    assert db.get("expenses", row_id)["deductible_share"] == "25" and summary(LAST_YEAR)["expenses"] == D("25.00")
    bad = services.update_expense(row_id, {"date": f"{LAST_YEAR}-05-01", "description": "Fuel", "amount": "100",
                                           "currency": "RON", "deductible_share": "150"})
    assert not bad.ok and "from 1 to 100" in bad.error and db.get("expenses", row_id)["deductible_share"] == "25"


@pytest.mark.parametrize("presets, message", [
    ({"Car": 0.5}, "write 50 for 50%"), ({"Car": 0}, "from 1 to 100"), ({"Car": 150}, "from 1 to 100"),
    ({"Car": "50"}, "from 1 to 100"), ("car", "category: percent pairs"),
])
def test_damaged_presets_are_reported_and_never_guessed(settings_path, presets, message):
    set_year_values(settings_path, LAST_YEAR, deductible_categories=presets)
    found, _src, err = settings.share_presets(LAST_YEAR)
    assert found == {} and message in err
    services.add_expense({"date": f"{LAST_YEAR}-05-01", "description": "x", "category": "Car", "amount": "100",
                          "currency": "RON"})
    assert db.list_year("expenses", LAST_YEAR)[0]["deductible_share"] == "100"


def test_a_car_asset_used_half_for_the_pfa_depreciates_half(asset_values):
    out = services.add_asset(laptop(description="Car", asset_class="cars", amount="80000.01", useful_life_years="5",
                                    in_use_date=f"{LAST_YEAR}-06-20", deductible_share="50"))
    assert out.ok and "50% of 80.000,01 RON is deductible" in out.message
    p = assets.plan(db.list_assets()[0])
    assert sum(p["full"].values()) == D("80000.01") and sum(p["deductible"].values()) == D("40000.01")   # 40.000,005
    s = summary(LAST_YEAR)
    assert s["depreciation_full"] == D("8000.00") and s["depreciation"] == D("4000.00")      # 6 of 60 months
    assert s["expenses"] == D("4000.00")


# The hint above the threshold

def test_an_expense_above_the_threshold_gets_a_hint_and_is_still_saved(asset_values):
    out = services.add_expense({"date": f"{LAST_YEAR}-05-01", "description": "Phone", "amount": "2500.01",
                                "currency": "RON"})
    assert out.ok and out.message == "Expense added." and "above the fixed-asset threshold of 2.500,00 RON" in out.extra["asset_hint"]
    assert "Move to assets" in out.extra["asset_hint"] and summary(LAST_YEAR)["expenses"] == D("2500.01")
    out = services.add_expense({"date": f"{LAST_YEAR}-05-01", "description": "Desk", "amount": "2500",
                                "currency": "RON"})
    assert out.ok and "asset_hint" not in out.extra
    out = services.update_expense(2, {"date": f"{LAST_YEAR}-05-01", "description": "Desk", "amount": "600",
                                      "currency": "EUR"})
    assert out.ok and "3.000,00 RON is above" in out.extra["asset_hint"]


def test_no_hint_without_fixed_asset_values():
    out = services.add_expense({"date": f"{LAST_YEAR}-05-01", "description": "Phone", "amount": "99999",
                                "currency": "RON"})
    assert out.ok and out.extra == {"id": 1}                            # no asset_hint


# Yearly totals and the years offered

def test_a_year_with_only_depreciation_is_offered_but_never_a_future_one(asset_values, settings_path):
    earlier = str(int(LAST_YEAR) - 1)
    set_year_values(settings_path, earlier, fixed_assets=FIXED_ASSETS)
    services.add_asset(laptop(date=f"{earlier}-11-10", in_use_date=f"{earlier}-11-15", useful_life_years="4"))
    years = [s["year"] for s in taxes.all_years()]
    assert years == [YEAR, LAST_YEAR, earlier]                     # 4 years of depreciation, only up to this year
    assert LAST_YEAR in services.available_years() and str(int(YEAR) + 1) not in years
    assert summary(LAST_YEAR)["n_expenses"] == 0 and summary(LAST_YEAR)["depreciation"] == D("1500.00")


def test_expenses_and_depreciation_add_up_in_the_year(asset_values, client):
    from conftest import csv_upload, sample_csv
    client.post("/income/import", files=csv_upload(sample_csv(LAST_YEAR)))         # 6.700 RON
    services.add_expense({"date": f"{LAST_YEAR}-02-01", "description": "Rent", "amount": "1000", "currency": "RON"})
    services.add_expense({"date": f"{LAST_YEAR}-02-02", "description": "Fuel", "category": "Car (mixed use)",
                          "amount": "301", "currency": "RON"})
    services.add_asset(laptop())
    s = summary(LAST_YEAR)
    assert (s["expenses_paid"], s["expenses_deductible"], s["depreciation"]) == (D("1301.00"), D("1150.50"), D("1500.00"))
    assert s["expenses"] == D("2650.50") and s["net"] == D("4049.50") and s["n_expenses"] == 2 and s["n_assets"] == 1
    assert s == {**s, **taxes.compute(LAST_YEAR, D("6700.00"), D("2650.50"))}


# Existing expenses keep exactly the totals they had

OLD_SCHEMA = """
CREATE TABLE invoices (id INTEGER PRIMARY KEY, date TEXT NOT NULL, client TEXT NOT NULL, number TEXT NOT NULL DEFAULT '',
    amount TEXT NOT NULL, currency TEXT NOT NULL, rate TEXT NOT NULL, rate_date TEXT NOT NULL, amount_ron TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, UNIQUE (date, client, number, amount, currency));
CREATE TABLE expenses (id INTEGER PRIMARY KEY, date TEXT NOT NULL, description TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '', amount TEXT NOT NULL, currency TEXT NOT NULL, rate TEXT NOT NULL,
    rate_date TEXT NOT NULL, amount_ron TEXT NOT NULL, attachment TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
"""


def test_existing_expenses_keep_exactly_the_totals_they_had(asset_values):
    """A database from before shares and assets, with expenses in categories that now have a 50% preset:
    after the upgrade every expense is 100% and every year's figures are what they were."""
    DB_PATH.unlink()
    rows = [(f"{LAST_YEAR}-01-05", "Car (mixed use)", "1000.00"), (f"{LAST_YEAR}-02-05", "car (mixed use)", "333.33"),
            (f"{LAST_YEAR}-03-05", "", "0.01"), (f"{LAST_YEAR}-04-05", "rent", "4999.99"),
            (f"{YEAR}-01-02", "Car (mixed use)", "2500.01"), (f"{YEAR}-01-03", "equipment", "7000.00")]
    with sqlite3.connect(DB_PATH) as con:
        con.executescript(OLD_SCHEMA)
        con.execute("INSERT INTO invoices (date, client, amount, currency, rate, rate_date, amount_ron, created_at) "
                    f"VALUES ('{LAST_YEAR}-06-01', 'Acme', '60000', 'RON', '1', '{LAST_YEAR}-06-01', '60000.00', 'x')")
        for d, cat, ron in rows:
            con.execute("INSERT INTO expenses (date, description, category, amount, currency, rate, rate_date, amount_ron,"
                        " created_at) VALUES (?, 'old', ?, ?, 'RON', '1', ?, ?, 'x')", (d, cat, ron, d, ron))
    db.init_db()
    with db.connect() as con:
        assert {r[0] for r in con.execute("SELECT deductible_share FROM expenses")} == {"100"}
    got = {s["year"]: s for s in taxes.all_years()}
    # worked out by hand: last year 60.000 − 6.333,33; this year 0 − 9.500,01
    assert got[LAST_YEAR]["expenses"] == D("6333.33") and got[LAST_YEAR]["net"] == D("53666.67")
    assert got[YEAR]["expenses"] == D("9500.01") and got[YEAR]["net"] == D("-9500.01")
    for year, income, expenses, n_exp in ((LAST_YEAR, "60000.00", "6333.33", 4), (YEAR, "0", "9500.01", 2)):
        before = taxes.year_summary(year, D(income), D(expenses), 1 if income != "0" else 0, n_exp)
        for key in ("income", "expenses", "net", "cas", "cass", "taxable", "tax", "total_due", "n_expenses"):
            assert got[year][key] == before[key], (year, key)
        assert got[year]["expenses_paid"] == got[year]["expenses_deductible"] == D(expenses)
        assert got[year]["depreciation"] == 0
    # an old row edited through a form that sends no share stays at 100%, even in a preset category
    old = db.list_year("expenses", LAST_YEAR)[0]
    services.update_expense(old["id"], {"date": old["date"], "description": "old", "category": old["category"],
                                        "amount": "1000", "currency": "RON"})
    assert db.get("expenses", old["id"])["deductible_share"] == "100"
    assert summary(LAST_YEAR)["expenses"] == D("6333.33")


def test_a_year_summary_without_the_new_parts_is_as_before():
    s = taxes.year_summary(LAST_YEAR, D("10000"), D("700"), 2, 1)
    assert (s["expenses"], s["expenses_paid"], s["expenses_deductible"], s["depreciation"]) == (D("700"),) * 3 + (0,)
    assert s["net"] == D("9300")


# Move to assets

def expense_with_proof(amount="6000", **extra) -> int:
    out = services.add_expense({"date": f"{LAST_YEAR}-03-10", "description": "Laptop", "category": "equipment",
                                "amount": amount, "currency": "RON", **extra}, ("factura.pdf", PDF))
    assert out.ok, out.error
    return db.list_year("expenses", LAST_YEAR)[-1]["id"]


MOVE = {"asset_class": "computers", "in_use_date": f"{LAST_YEAR}-03-15", "useful_life_years": "3"}


def test_move_to_assets_asks_first_and_changes_nothing_until_confirmed(asset_values):
    expense_id = expense_with_proof()
    before = summary(LAST_YEAR)
    q = services.move_expense_question(expense_id, MOVE)
    assert q.ok and q.extra["question"].startswith(f"Move “Laptop” (6.000,00 RON, {LAST_YEAR}-03-10) from Expenses to Assets?")
    assert f"deductible expenses of {LAST_YEAR} go down by 6.000,00 RON" in q.extra["question"]
    assert f"{LAST_YEAR}: 1.500,00, {YEAR}: 2.000,00" in q.extra["question"] and "Its proof moves with it." in q.extra["question"]
    for confirmed in (False, None, ""):
        out = services.move_expense_to_asset(expense_id, MOVE, confirmed)
        assert not out.ok and out.error == "Not moved: the move was not confirmed."
    assert summary(LAST_YEAR) == before and db.list_assets() == [] and db.get("expenses", expense_id)


def test_move_to_assets_moves_the_expense_its_rate_share_and_proof(asset_values, rates_path):
    out = services.add_expense({"date": f"{LAST_YEAR}-03-10", "description": "Car", "category": "Car (mixed use)",
                                "amount": "10000", "currency": "EUR"}, ("factura.pdf", PDF))
    expense = db.list_year("expenses", LAST_YEAR)[0]
    assert out.ok and expense["deductible_share"] == "50" and summary(LAST_YEAR)["expenses"] == D("25000.00")
    rates_path.write_text(rates_path.read_text().replace("5.0000", "6.0000"))        # the move keeps the old rate
    out = services.move_expense_to_asset(expense["id"], {"asset_class": "cars", "in_use_date": f"{LAST_YEAR}-03-20"}, True)
    assert out.ok, out.error
    assert out.message.startswith("“Car” moved from Expenses to Assets: it is now depreciated over 4 years")
    asset = db.list_assets()[0]
    assert db.get("expenses", expense["id"]) is None
    assert (asset["amount"], asset["currency"], asset["amount_ron"]) == ("10000", "EUR", "50000.00")
    assert (asset["rate"], asset["rate_date"]) == (expense["rate"], expense["rate_date"])
    assert asset["deductible_share"] == "50" and asset["useful_life_months"] == 48
    assert asset["moved_from"] == f"expense {expense['id']}" and asset["date"] == f"{LAST_YEAR}-03-10"
    assert asset["attachment"] == f"{asset['id']}_factura.pdf"
    assert (ATTACHMENTS_DIR / "assets" / asset["attachment"]).read_bytes() == PDF
    assert not (ATTACHMENTS_DIR / "expenses" / expense["attachment"]).exists()
    s = summary(LAST_YEAR)                                      # 25.000 over 48 months, 9 of them last year
    assert s["expenses_paid"] == 0 and s["depreciation"] == D("4687.50") and s["expenses"] == D("4687.50")


def test_move_to_assets_is_refused_at_or_below_the_threshold(asset_values):
    expense_id = expense_with_proof(amount="2500")
    for ask in (services.move_expense_question, lambda i, f: services.move_expense_to_asset(i, f, True)):
        out = ask(expense_id, MOVE)
        assert not out.ok and "not above the fixed-asset threshold" in out.error
    assert db.get("expenses", expense_id) and db.list_assets() == []


@pytest.mark.parametrize("fields, message", [
    ({**MOVE, "asset_class": ""}, "choose the asset's class"),
    ({**MOVE, "in_use_date": ""}, "put into use is missing"),
    ({**MOVE, "in_use_date": f"{LAST_YEAR}-03-01"}, "before it was bought"),
    ({**MOVE, "useful_life_years": "9"}, "from 2 to 4 years"),
])
def test_move_to_assets_with_wrong_fields_changes_nothing(asset_values, fields, message):
    expense_id = expense_with_proof()
    out = services.move_expense_to_asset(expense_id, fields, True)
    assert not out.ok and message in out.error and db.get("expenses", expense_id) and db.list_assets() == []
    assert (ATTACHMENTS_DIR / "expenses" / db.get("expenses", expense_id)["attachment"]).exists()


def test_move_to_assets_of_an_expense_that_is_gone(asset_values):
    for expense_id in (999, 0, -1, 2**70, "1", None):
        assert services.move_expense_to_asset(expense_id, MOVE, True).error == "Not moved: that expense does not exist (any more)."
        assert not services.move_expense_question(expense_id, MOVE).ok


def test_move_to_assets_is_all_or_nothing(asset_values, monkeypatch):
    expense_id = expense_with_proof()
    stored = db.get("expenses", expense_id)["attachment"]

    def broken_insert(*_a, **_k):
        raise sqlite3.OperationalError("disk full")
    monkeypatch.setattr(db, "insert_asset", broken_insert)
    out = services.move_expense_to_asset(expense_id, MOVE, True)
    assert not out.ok and "Nothing was changed" in out.error
    assert db.get("expenses", expense_id) and db.list_assets() == []
    assert (ATTACHMENTS_DIR / "expenses" / stored).read_bytes() == PDF


def test_move_to_assets_rolls_back_when_the_proof_cannot_be_moved(asset_values, monkeypatch):
    from tracker import attachments
    expense_id = expense_with_proof()

    def broken_move(*_a, **_k):
        raise OSError("read-only folder")
    monkeypatch.setattr(attachments, "move", broken_move)
    out = services.move_expense_to_asset(expense_id, MOVE, True)
    assert not out.ok and "read-only folder" in out.error
    assert db.get("expenses", expense_id) and db.list_assets() == []


# Backups

def test_backups_carry_assets_and_their_proofs(asset_values):
    services.add_asset(laptop(), ("factura.pdf", PDF))
    name, data = backup.export_bundle()
    z = zipfile.ZipFile(io.BytesIO(data))
    assert "attachments/assets/1_factura.pdf" in z.namelist()
    assert json.loads(z.read("manifest.json"))["counts"] == {"assets": 1, "expenses": 0, "invoices": 0, "attachments": 1}
    services.delete("assets", 1)
    out = services.restore_backup(data, True)
    assert out.ok, out.error
    assert len(db.list_assets()) == 1 and (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").read_bytes() == PDF
    assert summary(LAST_YEAR)["depreciation"] == D("1500.00")


def test_a_backup_from_before_assets_restores_with_none(asset_values, tmp_path):
    old = io.BytesIO()
    with zipfile.ZipFile(old, "w") as z:
        with sqlite3.connect(tmp_path / "old.sqlite") as con:
            con.executescript(OLD_SCHEMA)
            con.execute("INSERT INTO expenses (date, description, category, amount, currency, rate, rate_date, amount_ron,"
                        f" created_at) VALUES ('{LAST_YEAR}-02-02', 'Desk', 'Car (mixed use)', '700', 'RON', '1', "
                        f"'{LAST_YEAR}-02-02', '700.00', 'x')")
        z.write(tmp_path / "old.sqlite", "pfa.sqlite")
        z.writestr("settings.json", Path(asset_values).read_text())
        z.writestr("manifest.json", json.dumps({"app": "pfa-tracker", "format": 1, "counts": {"invoices": 0, "expenses": 1}}))
    services.add_asset(laptop())
    out = services.restore_backup(old.getvalue(), True)
    assert out.ok, out.error
    assert db.list_assets() == [] and db.list_year("expenses", LAST_YEAR)[0]["deductible_share"] == "100"
    assert summary(LAST_YEAR)["expenses"] == D("700.00")


@pytest.mark.parametrize("sql, what", [
    ("UPDATE expenses SET deductible_share='lots'", "unreadable deductible share"),
    ("UPDATE assets SET useful_life_months=0", "unreadable asset"),
    ("UPDATE assets SET in_use_date='soon'", "unreadable asset"),
    ("UPDATE assets SET deductible_share='0'", "unreadable asset"),
])
def test_backups_with_unreadable_shares_or_assets_are_refused(asset_values, sql, what):
    services.add_expense({"date": f"{LAST_YEAR}-02-02", "description": "Desk", "amount": "700", "currency": "RON"})
    services.add_asset(laptop())
    with db.connect() as con:
        con.execute(sql)
    _name, data = backup.export_bundle()
    with db.connect() as con:
        con.execute("UPDATE expenses SET deductible_share='100'")
    out = services.restore_backup(data, True)
    assert not out.ok and what in out.error


def test_record_counts_include_assets(asset_values):
    services.add_asset(laptop())
    assert services.record_counts() == {"invoices": 0, "expenses": 0, "assets": 1}
