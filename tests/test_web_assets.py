"""Fixed assets and deductible shares in the browser version: the Assets tab (form, register, edit, delete, proofs,
years), the deductible share, Deductible column, hint and Move to assets (question first) on Expenses, the
deductions on the Overview and in the all-years table, and the fixed-asset values on Settings."""
import html as htmllib
import json
import re
from urllib.parse import quote

import pytest

from conftest import LAST_YEAR, YEAR, csv_upload, sample_csv
from files import PDF, PNG
from test_assets import FIXED_ASSETS, asset_values, set_year_values  # noqa: F401  (asset_values is a fixture)
from tracker import db
from tracker.config import ATTACHMENTS_DIR

NEXT = str(int(YEAR) + 1)


def page(client, path: str, year: str | None = None) -> str:
    if year:
        client.post("/year", data={"year": year, "page": {"/": "overview"}.get(path, path.strip("/"))})
    return htmllib.unescape(client.get(path).text)


def add_asset(client, **fields):
    data = {"description": "Laptop", "asset_class": "computers", "date": f"{LAST_YEAR}-03-10",
            "in_use_date": f"{LAST_YEAR}-03-15", "amount": "6000", "currency": "RON", "useful_life_years": "3"}
    data.update({k: v for k, v in fields.items() if k != "attachment"})
    files = {"attachment": fields["attachment"]} if "attachment" in fields else None
    return client.post("/assets", data=data, files=files, follow_redirects=False)


def add_expense(client, **fields):
    data = {"date": f"{LAST_YEAR}-05-05", "description": "Laptop", "amount": "6000", "currency": "RON"}
    data.update({k: v for k, v in fields.items() if k != "attachment"})
    files = {"attachment": fields["attachment"]} if "attachment" in fields else None
    return client.post("/expenses", data=data, files=files, follow_redirects=False)


def cells(row_html: str) -> list[str]:
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)]


def rows(html: str, table_id: str | None = None, section: str = "tbody") -> list[list[str]]:
    if table_id:
        html = html[html.rindex("<", 0, html.index(f'id="{table_id}"')):]
    body = re.search(rf"<{section}[^>]*>(.*?)</{section}>", html, re.S).group(1)
    return [cells(r) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)]


def headers(html: str, table_id: str | None = None) -> list[str]:
    if table_id:
        html = html[html.index(f'id="{table_id}"'):]
    head = re.search(r"<thead>(.*?)</thead>", html, re.S).group(1)
    return [re.sub(r"<[^>]+>", "", h).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", head, re.S)]


def offered_years(html: str) -> list[str]:
    return re.findall(r'name="year" value="(\d{4})" class="pill', html)


# The tab

def test_the_assets_tab_sits_between_expenses_and_invoicing(client):
    html = client.get("/").text
    nav = re.search(r'<nav class="tabs">(.*?)</nav>', html, re.S).group(1)
    assert re.findall(r'href="([^"]+)"', nav) == ["/", "/income", "/expenses", "/assets", "/invoicing", "/settings"]
    r = client.get("/assets")
    assert r.status_code == 200 and f"Assets {YEAR}" in r.text and 'href="/assets" class="on"' in r.text
    assert "No fixed assets bought by the end of " + YEAR in r.text


def test_the_assets_address_takes_nothing_extra(client):
    r = client.get(f"/assets?year={LAST_YEAR}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/assets"
    assert "Addresses with extra parts are not used" in page(client, "/assets")


def test_without_fixed_asset_values_the_tab_says_so_and_refuses(client):
    html = page(client, "/assets")
    assert "Assets cannot be added until they are there" in html and "fixed_assets block" in html
    r = add_asset(client)
    assert r.status_code == 200 and "Asset not added: there are no fixed-asset values" in htmllib.unescape(r.text)
    assert 'value="Laptop"' in r.text and db.list_assets() == []


def test_the_form_offers_the_classes_with_their_ranges(client, asset_values):
    html = page(client, "/assets")
    assert "Computers and peripherals (2.2.9) · 2–4 years" in html and 'data-min="2" data-max="4"' in html
    assert 'placeholder="shortest"' in html and f"Threshold for {YEAR}: more than 2.500,00 RON (the {LAST_YEAR} values)" in html
    assert "not yet checked against an official source" in html


# Adding, the register, and the years

def test_the_6000_laptop_in_the_register(client, asset_values):
    r = add_asset(client)
    assert r.status_code == 303 and r.headers["location"] == "/assets"
    html = page(client, "/assets")
    assert "Asset added, depreciated over 3 years" in html and f"Assets {LAST_YEAR}" in html   # the year it was bought
    assert headers(html, "register") == ["Description", "Bought / in use", "Cost (RON)", "Life", "Months",
                                         f"Depreciation {LAST_YEAR}", f"Deductible {LAST_YEAR}",
                                         f"Depreciated by end of {LAST_YEAR}", "Left", "", ""]
    row = rows(html, "register")[0]
    assert row[:9] == ["Laptop Computers and peripherals (2.2.9)", f"{LAST_YEAR}-03-10 in use {LAST_YEAR}-03-15",
                       "6.000,00", "3 years", f"{LAST_YEAR}-04 to {int(LAST_YEAR) + 3}-03", "1.500,00", "1.500,00",
                       "1.500,00", "4.500,00"]
    assert rows(html, "register", "tfoot")[0][1:3] == ["1.500,00", "1.500,00"]
    assert re.search(r'id="depreciation-total">1\.500,00<', html)
    row = rows(page(client, "/assets", YEAR), "register")[0]
    assert row[5:9] == ["2.000,00", "2.000,00", "3.500,00", "2.500,00"]


def test_an_asset_in_another_currency_shows_its_rate(client, asset_values):
    add_asset(client, amount="1.500,00", currency="EUR")
    row = rows(page(client, "/assets", LAST_YEAR), "register")[0]
    assert row[2] == "7.500,00 1.500,00 EUR × 5.0000"


@pytest.mark.parametrize("amount, currency", [("2500", "RON"), ("2.500,00", "RON"), ("500", "EUR"), ("100", "RON")])
def test_at_or_below_the_threshold_is_refused_and_points_to_expenses(client, asset_values, amount, currency):
    r = add_asset(client, amount=amount, currency=currency)
    text = htmllib.unescape(r.text)
    assert r.status_code == 200 and "Asset not added:" in text and "not above the fixed-asset threshold of 2.500,00 RON" in text
    assert "add it under Expenses, where it is deducted in full" in text
    assert f'value="{amount}"' in r.text and 'value="Laptop"' in r.text and db.list_assets() == []


@pytest.mark.parametrize("field, value, message", [
    ("useful_life_years", "5", "must be from 2 to 4 years, not 5"),
    ("useful_life_years", "2.5", "whole number of years"),
    ("asset_class", "", "choose the asset's class"),
    ("asset_class", "boats", "no asset class 'boats'"),
    ("in_use_date", f"{LAST_YEAR}-03-01", "before it was bought"),
    ("date", "2099-01-01", "in the future"),
    ("deductible_share", "0", "from 1 to 100"),
    ("description", "", "description is empty"),
])
def test_wrong_assets_are_refused_with_the_reason_and_keep_the_form(client, asset_values, field, value, message):
    r = add_asset(client, **{field: value})
    assert r.status_code == 200 and message in htmllib.unescape(r.text) and db.list_assets() == []
    assert 'value="6000"' in r.text


def test_an_empty_useful_life_is_the_shortest(client, asset_values):
    add_asset(client, useful_life_years="")
    assert rows(page(client, "/assets", LAST_YEAR), "register")[0][3] == "2 years"


def test_a_year_with_only_an_asset_is_offered(client, asset_values):
    add_asset(client, date=f"{LAST_YEAR}-12-10", in_use_date=f"{LAST_YEAR}-12-20")   # no depreciation that year
    for path in ("/", "/assets", "/expenses", "/income"):
        assert LAST_YEAR in offered_years(client.get(path).text), path
    html = page(client, "/assets", LAST_YEAR)
    assert rows(html, "register")[0][5:9] == ["0,00", "0,00", "0,00", "6.000,00"]
    assert NEXT not in offered_years(html)
    earlier = page(client, "/assets", str(int(LAST_YEAR) - 1))            # not offered: the picker stays
    assert f"Assets {int(LAST_YEAR) - 1}" not in earlier


def test_assets_bought_later_are_not_in_an_earlier_register(client, asset_values):
    add_asset(client)
    add_expense(client, date=f"{int(LAST_YEAR) - 1}-05-05", amount="10")       # makes the year before offered
    html = page(client, "/assets", str(int(LAST_YEAR) - 1))
    assert "No fixed assets bought by the end of " + str(int(LAST_YEAR) - 1) in html


def test_a_share_on_an_asset(client, asset_values):
    add_asset(client, description="Car", asset_class="cars", amount="48000", useful_life_years="4",
              in_use_date=f"{LAST_YEAR}-03-31", deductible_share="50")
    html = page(client, "/assets")                      # adding chose its year; the message is shown once
    assert rows(html, "register")[0][5:7] == ["9.000,00", "4.500,00 (50%)"]           # 9 of 48 months
    assert "9.000,00 before the deductible shares" in html and "50% of 48.000,00 RON is deductible" in html


# Editing and deleting

def test_editing_an_asset(client, asset_values):
    add_asset(client, attachment=("factura.pdf", PDF, "application/pdf"))
    html = page(client, "/assets/1/edit")
    assert "Edit fixed asset" in html and 'value="6.000,00"' in html and 'value="3"' in html
    assert '<option value="computers" data-min="2" data-max="4" selected>' in html and 'href="/assets">Cancel' in html
    assert "Remove the current proof (factura.pdf)" in html and 'class="editing"' in html
    r = client.post("/assets/1/edit", data={"description": "Laptop Dell", "asset_class": "computers",
                                            "date": f"{LAST_YEAR}-03-10", "in_use_date": f"{LAST_YEAR}-03-15",
                                            "amount": "6.000,00", "currency": "RON", "useful_life_years": "4",
                                            "deductible_share": "100"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/assets"
    html = page(client, "/assets")
    assert "Asset changed, depreciated over 4 years" in html
    assert rows(html, "register")[0][:4] == ["Laptop Dell Computers and peripherals (2.2.9)",
                                             f"{LAST_YEAR}-03-10 in use {LAST_YEAR}-03-15", "6.000,00", "4 years"]
    assert (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").exists()          # the proof stays


def test_a_refused_edit_keeps_what_was_typed(client, asset_values):
    add_asset(client)
    r = client.post("/assets/1/edit", data={"description": "Laptop", "asset_class": "computers",
                                            "date": f"{LAST_YEAR}-03-10", "in_use_date": f"{LAST_YEAR}-03-15",
                                            "amount": "6000", "currency": "RON", "useful_life_years": "9"})
    text = htmllib.unescape(r.text)
    assert r.status_code == 200 and "Asset not changed: the useful life of computers and peripherals must be from 2 to 4" in text
    assert 'value="9"' in r.text and "Edit fixed asset" in text
    assert db.list_assets()[0]["useful_life_months"] == 36


def test_editing_or_deleting_an_asset_that_is_gone(client, asset_values):
    r = client.get("/assets/7/edit", follow_redirects=False)
    assert r.status_code == 303 and "That asset does not exist (any more)." in page(client, "/assets")
    assert "Asset not changed: it no longer exists." in client.post("/assets/7/edit", data={"description": "x"}).text
    assert "Nothing to delete." in client.post("/assets/7/delete").text
    for url in ("/assets/abc/edit", "/assets/0/edit", "/assets/99999999999999999999/attachment"):
        assert client.get(url).status_code == 422
    assert client.post("/assets/0/delete").status_code == 422
    assert client.get("/assets/7/attachment").status_code == 404


def test_deleting_an_asset_removes_it_and_its_proof(client, asset_values):
    add_asset(client, attachment=("bon.png", PNG, "image/png"))
    html = page(client, "/assets")
    assert 'href="/assets/1/attachment"' in html and "Delete this asset?" in html
    assert client.get("/assets/1/attachment").content == PNG
    r = client.post("/assets/1/delete", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/assets"
    assert "Asset deleted." in page(client, "/assets") and db.list_assets() == []
    assert not (ATTACHMENTS_DIR / "assets" / "1_bon.png").exists()


def test_a_damaged_proof_is_refused_and_the_asset_not_added(client, asset_values):
    r = add_asset(client, attachment=("fake.pdf", PNG, "application/pdf"))
    assert r.status_code == 200 and "Asset not added" in r.text and db.list_assets() == []


# Expenses: the share, the Deductible column, the hint and Move to assets

def test_the_expense_form_has_the_share_and_its_presets(client, asset_values):
    html = page(client, "/expenses")
    assert 'name="deductible_share"' in html and '<option value="Car (mixed use)">50% deductible</option>' in html
    assert "the category's preset (Car (mixed use): 50%), otherwise 100%" in html
    assert 'list="share-presets"' in html and '"share": "50"' in html           # the preset shown while typing


def test_a_preset_category_counts_half_and_shows_it(client, asset_values):
    add_expense(client, description="Fuel", category="car (mixed use)", amount="401")
    add_expense(client, description="Rent", amount="1000")
    html = page(client, "/expenses", LAST_YEAR)
    assert headers(html)[7:9] == ["RON", "Deductible"]
    body = rows(html)
    assert [r[8] for r in body] == ["1.000,00", "200,50 (50%)"] or [r[8] for r in body] == ["200,50 (50%)", "1.000,00"]
    assert rows(html, section="tfoot")[0][1:3] == ["1.401,00", "1.200,50"]
    assert re.search(r'id="deductible-total">1\.200,50<', html) and "of 1.401,00 RON paid" in html


def test_a_typed_share_wins_and_a_wrong_one_is_refused(client, asset_values):
    add_expense(client, description="Fuel", category="Car (mixed use)", amount="100", deductible_share="70")
    assert rows(page(client, "/expenses", LAST_YEAR))[0][8] == "70,00 (70%)"
    r = add_expense(client, amount="100", deductible_share="150")
    assert r.status_code == 200 and "Expense not added: the deductible share must be a percentage from 1 to 100" in htmllib.unescape(r.text)
    assert 'value="150"' in r.text


def test_editing_an_expense_shows_and_keeps_its_share(client, asset_values):
    add_expense(client, description="Fuel", category="Car (mixed use)", amount="100")
    html = page(client, "/expenses/1/edit")
    assert 'name="deductible_share" value="50"' in html and "Left empty, the expense keeps the share it has." in html
    client.post("/expenses/1/edit", data={"date": f"{LAST_YEAR}-05-05", "description": "Fuel", "category": "",
                                          "amount": "100", "currency": "RON", "deductible_share": ""})
    assert db.get("expenses", 1)["deductible_share"] == "50"
    client.post("/expenses/1/edit", data={"date": f"{LAST_YEAR}-05-05", "description": "Fuel", "category": "",
                                          "amount": "100", "currency": "RON", "deductible_share": "33,33"})
    assert rows(page(client, "/expenses", LAST_YEAR))[0][8] == "33,33 (33,33%)"


def test_an_expense_above_the_threshold_gets_the_hint_once(client, asset_values):
    r = add_expense(client, amount="3000")
    assert r.status_code == 303
    html = page(client, "/expenses")
    assert "Expense added." in html and "3.000,00 RON is above the fixed-asset threshold of 2.500,00 RON" in html
    assert re.search(r'id="hint">.*<a class="button secondary" href="/expenses/1/move">Move to assets</a>', html)
    assert 'id="hint"' not in client.get("/expenses").text                   # shown once, like a message
    add_expense(client, amount="2500")
    assert 'id="hint"' not in client.get("/expenses").text
    r = client.post("/expenses/2/edit", data={"date": f"{LAST_YEAR}-05-05", "description": "Laptop", "amount": "2600",
                                              "currency": "RON"})
    assert "Expense changed." in r.text and 'href="/expenses/2/move">Move to assets</a></div>' in r.text


def test_a_hint_cannot_carry_another_link(client):
    for link in ("https://example.com", "/settings", "/expenses/1/move?x=1", "javascript:alert(1)", 5):
        client.cookies.set("pfa_flash", quote(json.dumps({"note": "Look", "note_link": link})))
        html = client.get("/expenses").text
        assert 'id="hint">Look</div>' in html, link
    client.cookies.set("pfa_flash", quote(json.dumps({"note": ["x"]})))
    assert 'id="hint"' not in client.get("/expenses").text


def test_move_to_assets_is_offered_only_above_the_threshold(client, asset_values):
    add_expense(client, amount="3000")
    add_expense(client, description="Desk", amount="2500")
    html = page(client, "/expenses", LAST_YEAR)
    assert 'href="/expenses/1/move"' in html and 'href="/expenses/2/move"' not in html


def test_no_move_button_without_fixed_asset_values(client):
    add_expense(client, amount="30000")
    assert "/move" not in page(client, "/expenses", LAST_YEAR)


MOVE = {"description": "Laptop", "asset_class": "computers", "in_use_date": f"{LAST_YEAR}-05-15",
        "useful_life_years": "3", "deductible_share": "100"}


def test_move_to_assets_shows_the_question_first_and_changes_nothing(client, asset_values):
    add_expense(client, attachment=("factura.pdf", PDF, "application/pdf"))
    html = page(client, "/expenses/1/move")
    assert "Move an expense to Assets" in html and "Nothing is changed until you confirm." in html
    assert f'name="in_use_date" value="{LAST_YEAR}-05-05"' in html and '<option value="" selected>Choose…</option>' in html
    assert "Yes, move it" not in html
    r = client.post("/expenses/1/move", data={**MOVE, "action": "ask"})
    text = htmllib.unescape(r.text)
    assert r.status_code == 200 and f"Move “Laptop” (6.000,00 RON, {LAST_YEAR}-05-05) from Expenses to Assets?" in text
    assert f"{LAST_YEAR}: 1.166,67, {YEAR}: 2.000,00" in text and "Its proof moves with it." in text
    assert '<button type="submit" name="confirmed" value="1">Yes, move it to Assets</button>' in text
    assert 'name="useful_life_years" value="3"' in text
    assert db.get("expenses", 1) and db.list_assets() == []                        # only the question so far


def test_move_to_assets_after_confirming(client, asset_values):
    add_expense(client, attachment=("factura.pdf", PDF, "application/pdf"))
    client.post("/expenses/1/move", data={**MOVE, "action": "ask"})
    r = client.post("/expenses/1/move", data={**MOVE, "action": "confirm", "confirmed": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/assets"
    html = page(client, "/assets")
    assert "“Laptop” moved from Expenses to Assets: it is now depreciated over 3 years" in html
    assert rows(html, "register")[0][0] == "Laptop Computers and peripherals (2.2.9) · moved from Expenses"
    assert db.get("expenses", 1) is None and (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").read_bytes() == PDF
    assert "No expenses for " + LAST_YEAR in page(client, "/expenses", LAST_YEAR)


def test_a_confirmation_without_the_yes_moves_nothing(client, asset_values):
    add_expense(client)
    r = client.post("/expenses/1/move", data={**MOVE, "action": "confirm"})
    assert r.status_code == 200 and "Not moved: the move was not confirmed." in r.text
    assert db.get("expenses", 1) and db.list_assets() == []


@pytest.mark.parametrize("field, value, message", [
    ("asset_class", "", "choose the asset's class"),
    ("in_use_date", f"{LAST_YEAR}-05-01", "before it was bought"),
    ("useful_life_years", "7", "from 2 to 4 years"),
    ("deductible_share", "500", "from 1 to 100"),
])
@pytest.mark.parametrize("action", ["ask", "confirm"])
def test_wrong_move_details_are_refused_and_kept(client, asset_values, field, value, message, action):
    add_expense(client)
    r = client.post("/expenses/1/move", data={**MOVE, field: value, "action": action, "confirmed": "1"})
    text = htmllib.unescape(r.text)
    assert r.status_code == 200 and "Not moved: " in text and message in text and "Yes, move it" not in text
    assert f'value="{value}"' in r.text or field == "asset_class"
    assert db.get("expenses", 1) and db.list_assets() == []


def test_an_expense_at_the_threshold_cannot_be_moved(client, asset_values):
    add_expense(client, amount="2500")
    html = page(client, "/expenses/1/move")
    assert "It cannot be moved: 2.500,00 RON is not above the fixed-asset threshold of 2.500,00 RON" in html
    assert 'id="move-form"' not in html
    r = client.post("/expenses/1/move", data={**MOVE, "action": "confirm", "confirmed": "1"})
    assert "not above the fixed-asset threshold" in htmllib.unescape(r.text) and db.get("expenses", 1)


def test_moving_without_fixed_asset_values(client):
    add_expense(client)
    assert "It cannot be moved: there are no fixed-asset values" in page(client, "/expenses/1/move")


def test_moving_an_expense_that_is_gone(client, asset_values):
    r = client.get("/expenses/9/move", follow_redirects=False)
    assert r.status_code == 303 and "That expense does not exist (any more)." in page(client, "/expenses")
    r = client.post("/expenses/9/move", data={**MOVE, "action": "confirm", "confirmed": "1"})
    assert "That expense does not exist (any more)." in r.text
    assert client.get("/expenses/abc/move").status_code == 422 and client.post("/expenses/0/move").status_code == 422


def test_an_expense_moved_meanwhile_is_not_moved_twice(client, asset_values):
    add_expense(client)
    client.post("/expenses/1/move", data={**MOVE, "action": "confirm", "confirmed": "1"})
    r = client.post("/expenses/1/move", data={**MOVE, "action": "confirm", "confirmed": "1"}, follow_redirects=False)
    assert r.status_code == 303 and len(db.list_assets()) == 1


# Overview

def test_the_overview_splits_what_is_deducted(client, asset_values):
    client.post("/income/import", files=csv_upload(sample_csv(LAST_YEAR)))                      # 6.700 RON
    add_expense(client, description="Rent", amount="1000")
    add_expense(client, description="Fuel", category="Car (mixed use)", amount="301")
    add_asset(client)
    html = page(client, "/", LAST_YEAR)
    assert rows(html, "deductions") == [
        ["Gross income", "6.700,00", ""],
        ["Expenses paid 2 expense(s), in RON", "1.301,00", ""],
        ["Non-deductible part the part of expenses with a deductible share under 100%", "−150,50", ""],
        ["Depreciation of fixed assets 1 asset(s)", "1.500,00", ""],
        ["Total deducted expenses paid − non-deductible part + depreciation", "2.650,50", ""],
    ]
    assert rows(html, "deductions")[-1] != rows(html[html.index('id="deductions"'):])[0]
    assert rows(html[html.index('id="deductions"'):])[0] == ["Net income gross income − total deducted", "4.049,50", ""]
    assert re.search(r'Total deducted</div><div class="val">2\.650,50</div><div class="sub">RON · expenses 1\.150,50 '
                     r'\+ depreciation 1\.500,00', html)


def test_the_all_years_table_has_a_depreciation_column(client, asset_values):
    add_expense(client, description="Rent", amount="1000")
    add_asset(client)
    html = page(client, "/", YEAR)
    heads = headers(html[html.index("<h3>All years</h3>"):])
    assert heads == ["Year", "Income", "Deductible expenses", "Depreciation", "Net income", "CAS", "CASS", "Taxable",
                     "Income tax", "Total to pay"]
    table = rows(html[html.index("<h3>All years</h3>"):])
    assert [r[:5] for r in table] == [[YEAR, "0,00", "0,00", "2.000,00", "-2.000,00"],
                                      [LAST_YEAR, "0,00", "1.000,00", "1.500,00", "-2.500,00"]]


def test_the_overview_without_assets_or_shares_shows_the_same_figures(client):
    client.post("/income/import", files=csv_upload(sample_csv(LAST_YEAR)))
    add_expense(client, description="x", amount="700")
    html = page(client, "/", LAST_YEAR)
    assert [r[1] for r in rows(html, "deductions")] == ["6.700,00", "700,00", "0,00", "0,00", "700,00"]
    assert "6.000,00" in html and "360,00" in html                   # net income and income tax, as before


# Settings

def test_settings_show_the_fixed_asset_values_per_year(client, asset_values, settings_path):
    add_expense(client, amount="10")                     # the years shown are the years offered
    html = page(client, "/settings")
    assert headers(html, "asset-values") == ["Year", "Fixed-asset threshold", "Asset classes and useful lives", "Status",
                                             "Deductible-share presets"]
    table = rows(html, "asset-values")
    assert table[0] == [YEAR, "more than 2.500,00 RON",
                        "Computers and peripherals (2.2.9): 2–4 years Cars (2.3.2.1.1): 4–6 years",
                        f"no values for {YEAR} — uses {LAST_YEAR}, not checked", "Car (mixed use): 50%"]
    assert table[1][0] == LAST_YEAR and table[1][3] == "not checked"
    set_year_values(settings_path, LAST_YEAR, fixed_assets={**FIXED_ASSETS, "checked": True})
    set_year_values(settings_path, YEAR, fixed_assets={**FIXED_ASSETS, "threshold": 3000, "checked": False})
    table = rows(page(client, "/settings"), "asset-values")
    assert table[0][1] == "more than 3.000,00 RON" and table[0][3] == "not checked"
    assert table[1][3] == "checked"


def test_settings_show_missing_or_damaged_fixed_asset_values(client, settings_path):
    table = rows(page(client, "/settings"), "asset-values")
    assert "there are no fixed-asset values" in table[0][1] and table[0][2] == "none (every expense 100%)"
    set_year_values(settings_path, YEAR, fixed_assets={"threshold": -1}, deductible_categories={"Car": 0.5})
    table = rows(page(client, "/settings"), "asset-values")
    assert "threshold should be an amount" in table[0][1] and "write 50 for 50%" in table[0][2]


def test_settings_and_restore_count_the_fixed_assets(client, asset_values):
    assert "fixed asset(s)" not in page(client, "/settings")                 # none yet: as before
    add_asset(client, attachment=("factura.pdf", PDF, "application/pdf"))
    html = page(client, "/settings")
    assert "(0 invoice(s), 0 expense(s), 1 fixed asset(s))" in html and "all invoices, expenses and fixed assets" in html
    data = client.get("/backup").content
    r = client.post("/restore", data={"confirm": "1"}, files={"file": ("b.zip", data, "application/zip")})
    assert "0 invoice(s), 0 expense(s), 1 fixed asset(s), 1 proof(s)." in htmllib.unescape(r.text)


# Cases met in real use

def test_a_laptop_bought_in_eur_on_a_saturday_uses_fridays_rate(client, asset_values):
    from conftest import ODD_FRIDAY, ODD_SATURDAY
    add_asset(client, amount="1000", currency="EUR", date=ODD_SATURDAY.isoformat(), in_use_date=ODD_SATURDAY.isoformat())
    asset = db.list_assets()[0]
    assert (asset["rate"], asset["rate_date"], asset["amount_ron"]) == ("4.5000", ODD_FRIDAY.isoformat(), "4500.00")
    row = rows(page(client, "/assets"), "register")[0]
    assert row[2] == "4.500,00 1.000,00 EUR × 4.5000" and row[3] == "3 years"


def test_an_asset_put_into_use_on_31_december(client, asset_values):
    add_asset(client, date=f"{LAST_YEAR}-12-31", in_use_date=f"{LAST_YEAR}-12-31")
    html = page(client, "/assets")
    assert f"Assets {LAST_YEAR}" in html
    assert rows(html, "register")[0][4:9] == [f"{YEAR}-01 to {int(YEAR) + 2}-12", "0,00", "0,00", "0,00", "6.000,00"]
    assert rows(page(client, "/", LAST_YEAR), "deductions")[3] == ["Depreciation of fixed assets 0 asset(s)", "0,00", ""]
    assert rows(page(client, "/assets", YEAR), "register")[0][5:9] == ["2.000,00", "2.000,00", "2.000,00", "4.000,00"]


def test_deleting_an_asset_moved_from_expenses_removes_the_proof_it_took_along(client, asset_values):
    add_expense(client, attachment=("factura.pdf", PDF, "application/pdf"))
    client.post("/expenses/1/move", data={**MOVE, "action": "confirm", "confirmed": "1"})
    assert (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").exists()
    assert "Asset deleted." in client.post("/assets/1/delete").text
    assert list((ATTACHMENTS_DIR / "assets").iterdir()) == [] and list((ATTACHMENTS_DIR / "expenses").iterdir()) == []


def test_a_backup_with_assets_restores_in_the_browser(client, asset_values):
    add_asset(client, attachment=("factura.pdf", PDF, "application/pdf"))
    add_expense(client, description="Fuel", category="Car (mixed use)", amount="301")
    before = rows(page(client, "/assets", LAST_YEAR), "register")
    data = client.get("/backup").content
    client.post("/assets/1/delete")
    assert "Replaces everything here (settings, invoices, expenses, fixed assets, proofs" in page(client, "/settings")
    r = client.post("/restore", data={"confirm": "1"}, files={"file": ("b.zip", data, "application/zip")})
    assert "0 invoice(s), 1 expense(s), 1 fixed asset(s), 1 proof(s)." in htmllib.unescape(r.text)
    assert rows(page(client, "/assets", LAST_YEAR), "register") == before
    assert client.get("/assets/1/attachment").content == PDF
    assert rows(page(client, "/", LAST_YEAR), "deductions")[4][1] == "1.650,50"
