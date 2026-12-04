"""Fixed assets and deductible shares in the desktop app, driven through its widgets: the Assets tab (form,
classes, register, edit, delete, proofs, years), the deductible share with its presets, the Deductible column, the
hint and Move to assets (asked first) on Expenses, the breakdown and columns on the Overview, and the fixed-asset
values on Settings."""
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QDate, Qt  # noqa: E402

from conftest import LAST_YEAR, YEAR  # noqa: E402
from files import PDF, PNG  # noqa: E402
from test_assets import FIXED_ASSETS, asset_values, set_year_values  # noqa: E402,F401  (asset_values is a fixture)
from tracker import db, services  # noqa: E402
from tracker.config import ATTACHMENTS_DIR  # noqa: E402

TABS = ["Overview", "Income", "Expenses", "Assets", "Invoicing", "Settings"]


class ScriptedDialogs:
    """Stands in for file pickers and questions: answers are queued by the test, questions are recorded."""

    def __init__(self):
        self.files, self.saves, self.answers, self.asked, self.opened = [], [], [], [], []

    def open_file(self, title, file_filter):
        return self.files.pop(0) if self.files else None

    def save_file(self, title, suggested, file_filter):
        return self.saves.pop(0) if self.saves else None

    def confirm(self, title, text):
        self.asked.append((title, text))
        return self.answers.pop(0) if self.answers else False

    def open_path(self, path):
        self.opened.append(Path(path))


@pytest.fixture(scope="module")
def qapp():
    from tracker.desktop.common import STYLE
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setStyleSheet(STYLE)
    return app


@pytest.fixture
def win(qapp):
    from tracker.desktop.app import MainWindow
    w = MainWindow()
    w.dialogs = ScriptedDialogs()
    w.show()
    yield w
    w.close()
    w.deleteLater()
    qapp.processEvents()


def go_tab(win, name):
    win.tabs.setCurrentIndex(TABS.index(name))
    QtWidgets.QApplication.processEvents()


def qd(text):
    y, m, d = map(int, text.split("-"))
    return QDate(y, m, d)


def shown(win) -> str:
    return win.message.text() if win.message.isVisible() else ""


def flat(text: str) -> str:
    return " ".join(text.split())


def cells(t, columns: int | None = None) -> list[list[str]]:
    """A table's text, each cell on one line (second lines joined with a space, as the browser shows them)."""
    n = columns or t.columnCount()
    return [[flat(t.item(r, c).text()) if t.item(r, c) else "" for c in range(n)] for r in range(t.rowCount())]


def headers(t) -> list[str]:
    return [flat(t.horizontalHeaderItem(c).text()) for c in range(t.columnCount())]


def buttons(t, row: int) -> dict:
    cell = t.cellWidget(row, t.columnCount() - 1)
    return {b.text(): b for b in cell.findChildren(QtWidgets.QPushButton)}


def add_asset(win, description="Laptop", asset_class="computers", bought=f"{LAST_YEAR}-03-10",
              in_use=f"{LAST_YEAR}-03-15", amount="6000", currency="RON", life="3", share="", proof=None):
    go_tab(win, "Assets")
    tab = win.assets
    if proof:
        win.dialogs.files.append(proof)
        tab.proof.choose()
    tab.description.setText(description)
    tab.asset_class.setCurrentIndex(max(tab.asset_class.findData(asset_class), 0))
    tab.class_chosen()
    if life is not None:
        tab.life.setText(life)
    tab.bought.setDate(qd(bought))
    tab.in_use.setDate(qd(in_use))
    tab.amount.setText(amount)
    tab.currency.setCurrentText(currency)
    tab.share.setText(share)
    tab.add_button.click()
    QtWidgets.QApplication.processEvents()


def add_expense(win, day=f"{LAST_YEAR}-05-05", description="Laptop", amount="6000", currency="RON", category="",
                share="", proof=None):
    go_tab(win, "Expenses")
    tab = win.expenses
    if proof:
        win.dialogs.files.append(proof)
        tab.proof.choose()
    tab.date.setDate(qd(day))
    tab.amount.setText(amount)
    tab.currency.setCurrentText(currency)
    tab.description.setText(description)
    tab.category.setText(category)
    tab.share.setText(share)
    tab.add_button.click()
    QtWidgets.QApplication.processEvents()


# The tab

def test_the_assets_tab_sits_between_expenses_and_invoicing(win):
    assert [win.tabs.tabText(i) for i in range(win.tabs.count())] == TABS
    go_tab(win, "Assets")
    assert win.assets.heading.text() == f"Assets {YEAR}" and win.year_box.isVisible()
    assert win.assets.empty.text() == f"No fixed assets bought by the end of {YEAR}." and not win.assets.table.isVisible()


def test_without_fixed_asset_values_the_tab_says_so_and_refuses(win):
    go_tab(win, "Assets")
    assert win.assets.missing.isVisible() and "Assets cannot be added until they are there" in win.assets.missing.text()
    add_asset(win)
    assert shown(win).startswith("Asset not added: there are no fixed-asset values") and db.list_assets() == []
    assert win.assets.description.text() == "Laptop"                      # what was typed stays


def test_the_form_offers_the_classes_with_their_ranges(win, asset_values):
    go_tab(win, "Assets")
    combo = win.assets.asset_class
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Choose…", "Computers and peripherals (2.2.9) · 2–4 years", "Cars (2.3.2.1.1) · 4–6 years"]
    assert win.assets.life.placeholderText() == "shortest" and not win.assets.missing.isVisible()
    assert win.assets.help.text().startswith(f"Threshold for {YEAR}: more than 2.500,00 RON (the {LAST_YEAR} values) — "
                                             "not yet checked against an official source.")
    combo.setCurrentIndex(2)
    win.assets.class_chosen()
    assert win.assets.life.text() == "4"                                  # the shortest of cars


def test_the_6000_laptop_in_the_register(win, asset_values):
    add_asset(win)
    assert shown(win).startswith("Asset added, depreciated over 3 years") and win.year == LAST_YEAR
    tab = win.assets
    assert headers(tab.table) == ["Description", "Bought / in use", "Cost (RON)", "Life", "Months",
                                  f"Depreciation {LAST_YEAR}", f"Deductible {LAST_YEAR}",
                                  f"Depreciated by end of {LAST_YEAR}", "Left", "Proof", ""]
    assert cells(tab.table, 9) == [["Laptop Computers and peripherals (2.2.9)",
                                    f"{LAST_YEAR}-03-10 in use {LAST_YEAR}-03-15", "6.000,00", "3 years",
                                    f"{LAST_YEAR}-04 to {int(LAST_YEAR) + 3}-03", "1.500,00", "1.500,00", "1.500,00",
                                    "4.500,00"]]
    assert tab.depreciation_card.value.text() == "1.500,00" and tab.count_card.value.text() == "1"
    assert f"Total {LAST_YEAR}: depreciation 1.500,00 RON · deductible 1.500,00 RON" in tab.total.text()
    assert tab.description.text() == "" and tab.form.title() == "Add a fixed asset"          # ready for the next
    win.choose_year(YEAR)
    assert cells(tab.table, 9)[0][5:9] == ["2.000,00", "2.000,00", "3.500,00", "2.500,00"]


def test_an_asset_in_another_currency_shows_its_rate(win, asset_values):
    add_asset(win, amount="1.500,00", currency="EUR")
    assert cells(win.assets.table, 3)[0][2] == "7.500,00 1.500,00 EUR × 5.0000"


@pytest.mark.parametrize("amount, currency", [("2500", "RON"), ("2.500,00", "RON"), ("500", "EUR")])
def test_at_or_below_the_threshold_is_refused_and_points_to_expenses(win, asset_values, amount, currency):
    add_asset(win, amount=amount, currency=currency)
    assert shown(win).startswith("Asset not added:") and "not above the fixed-asset threshold of 2.500,00 RON" in shown(win)
    assert "add it under Expenses, where it is deducted in full" in shown(win)
    assert win.assets.amount.text() == amount and win.assets.description.text() == "Laptop" and db.list_assets() == []


@pytest.mark.parametrize("changes, message", [
    ({"life": "5"}, "must be from 2 to 4 years, not 5"),
    ({"life": "2.5"}, "whole number of years"),
    ({"asset_class": ""}, "choose the asset's class"),
    ({"share": "0"}, "from 1 to 100"),
    ({"description": ""}, "description is empty"),
])
def test_wrong_assets_are_refused_with_the_reason_and_keep_the_form(win, asset_values, changes, message):
    add_asset(win, **changes)
    assert message in shown(win) and db.list_assets() == [] and win.assets.amount.text() == "6000"


def test_the_in_use_date_cannot_be_set_before_the_purchase(win, asset_values):
    go_tab(win, "Assets")
    win.assets.bought.setDate(qd(f"{LAST_YEAR}-03-10"))
    win.assets.in_use.setDate(qd(f"{LAST_YEAR}-03-01"))
    assert win.assets.in_use.date() == qd(f"{LAST_YEAR}-03-10")


def test_an_empty_useful_life_is_the_shortest(win, asset_values):
    add_asset(win, life="")                                   # the shortest filled in, then emptied
    assert cells(win.assets.table, 4)[0][3] == "2 years" and db.list_assets()[0]["useful_life_months"] == 24


def test_an_empty_life_without_choosing_again_is_the_shortest(win, asset_values):
    go_tab(win, "Assets")
    tab = win.assets
    tab.description.setText("Laptop")
    tab.asset_class.setCurrentIndex(tab.asset_class.findData("computers"))     # chosen without the fill-in
    tab.bought.setDate(qd(f"{LAST_YEAR}-03-10"))
    tab.in_use.setDate(qd(f"{LAST_YEAR}-03-15"))
    tab.amount.setText("6000")
    tab.add_button.click()
    assert db.list_assets()[0]["useful_life_months"] == 24 and cells(tab.table, 4)[0][3] == "2 years"


def test_a_share_on_an_asset(win, asset_values):
    add_asset(win, description="Car", asset_class="cars", amount="48000", life="4", in_use=f"{LAST_YEAR}-03-31",
              share="50")
    assert "50% of 48.000,00 RON is deductible" in shown(win)
    assert cells(win.assets.table, 9)[0][5:7] == ["9.000,00", "4.500,00 (50%)"]
    assert win.assets.depreciation_card.sub.text() == f"RON deducted in {LAST_YEAR} · 9.000,00 before the deductible shares"


def test_a_year_with_only_an_asset_is_offered(win, asset_values):
    add_asset(win, bought=f"{LAST_YEAR}-12-10", in_use=f"{LAST_YEAR}-12-20")
    assert LAST_YEAR in [win.year_box.itemText(i) for i in range(win.year_box.count())]
    assert cells(win.assets.table, 9)[0][5:9] == ["0,00", "0,00", "0,00", "6.000,00"]


# Editing and deleting

def test_editing_an_asset(win, asset_values, tmp_path):
    proof = tmp_path / "factura.pdf"
    proof.write_bytes(PDF)
    add_asset(win, proof=proof)
    tab = win.assets
    buttons(tab.table, 0)["Edit"].click()
    assert tab.form.title() == "Edit fixed asset" and tab.add_button.text() == "Save changes"
    assert (tab.description.text(), tab.amount.text(), tab.life.text(), tab.share.text()) == ("Laptop", "6.000,00", "3", "100")
    assert tab.asset_class.currentData() == "computers" and tab.cancel_button.isVisible()
    assert tab.proof.current.text() == "Current proof: factura.pdf" and "checked again only for what you change" in tab.help.text()
    tab.description.setText("Laptop Dell")
    tab.life.setText("4")
    tab.add_button.click()
    assert shown(win).startswith("Asset changed, depreciated over 4 years") and tab.editing is None
    assert cells(tab.table, 4)[0] == ["Laptop Dell Computers and peripherals (2.2.9)",
                                      f"{LAST_YEAR}-03-10 in use {LAST_YEAR}-03-15", "6.000,00", "4 years"]
    assert (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").exists()


def test_a_refused_edit_keeps_what_was_typed_and_cancel_leaves_it(win, asset_values):
    add_asset(win)
    tab = win.assets
    buttons(tab.table, 0)["Edit"].click()
    tab.life.setText("9")
    tab.add_button.click()
    assert "Asset not changed: the useful life of computers and peripherals must be from 2 to 4" in shown(win)
    assert tab.editing == 1 and tab.life.text() == "9" and db.list_assets()[0]["useful_life_months"] == 36
    tab.cancel_button.click()
    assert tab.editing is None and tab.life.text() == "" and db.list_assets()[0]["useful_life_months"] == 36


def test_editing_an_asset_that_is_gone(win, asset_values):
    add_asset(win)
    services.delete("assets", 1)                                        # deleted in the browser meanwhile
    buttons(win.assets.table, 0)["Edit"].click()
    assert shown(win) == "Asset not changed: it no longer exists." and win.assets.table.rowCount() == 0


def test_deleting_an_asset_asks_first_and_removes_its_proof(win, asset_values, tmp_path):
    proof = tmp_path / "bon.png"
    proof.write_bytes(PNG)
    add_asset(win, proof=proof)
    tab = win.assets
    buttons(tab.table, 0)["Delete"].click()                             # answered no
    assert win.dialogs.asked[-1] == ("Delete asset", "Delete this asset (and its proof)?") and len(db.list_assets()) == 1
    tab.table.cellWidget(0, 9).click()
    assert win.dialogs.opened == [ATTACHMENTS_DIR / "assets" / "1_bon.png"]
    win.dialogs.answers.append(True)
    buttons(tab.table, 0)["Delete"].click()
    assert shown(win) == "Asset deleted." and db.list_assets() == []
    assert not (ATTACHMENTS_DIR / "assets" / "1_bon.png").exists()


def test_switching_profile_leaves_no_asset_in_the_form(win, asset_values):
    add_asset(win)
    buttons(win.assets.table, 0)["Edit"].click()
    win.profile_changed(services.Outcome(True, message="Now showing another profile."))
    assert win.assets.editing is None and win.assets.description.text() == ""


# Expenses: the share, the Deductible column, the hint and Move to assets

def test_the_expense_form_has_the_share_and_its_presets(win, asset_values):
    win.choose_year(YEAR)
    go_tab(win, "Expenses")
    tab = win.expenses
    assert tab.share.placeholderText() == "100"
    assert tab.share_help.text().endswith("Left empty: the category's preset (Car (mixed use): 50%), otherwise 100%.")
    model = tab.category.completer().model()
    assert [model.index(i, 0).data() for i in range(model.rowCount())] == ["Car (mixed use)"]
    tab.category.setText("  car (MIXED use) ")
    assert tab.share.placeholderText() == "50 (preset)"
    tab.category.setText("Rent")
    assert tab.share.placeholderText() == "100"


def test_a_preset_category_counts_half_and_shows_it(win, asset_values):
    add_expense(win, description="Fuel", category="car (mixed use)", amount="401")
    add_expense(win, description="Rent", amount="1000", day=f"{LAST_YEAR}-05-06")
    tab = win.expenses
    assert [c[7:9] for c in cells(tab.table, 9)] == [["401,00", "200,50 (50%)"], ["1.000,00", "1.000,00"]]
    assert tab.table.horizontalHeaderItem(8).text() == "Deductible"
    assert tab.total_card.value.text() == "1.200,50" and tab.total_card.sub.text() == "RON · of 1.401,00 RON paid"
    assert f"Total {LAST_YEAR}: 1.401,00 RON paid · 1.200,50 RON deductible" in tab.total.text()


def test_a_typed_share_wins_and_a_wrong_one_is_refused(win, asset_values):
    add_expense(win, description="Fuel", category="Car (mixed use)", amount="100", share="70")
    assert cells(win.expenses.table, 9)[0][8] == "70,00 (70%)"
    add_expense(win, amount="100", share="150")
    assert shown(win).startswith("Expense not added: the deductible share must be a percentage from 1 to 100")
    assert win.expenses.share.text() == "150"


def test_editing_an_expense_shows_and_keeps_its_share(win, asset_values):
    add_expense(win, description="Fuel", category="Car (mixed use)", amount="100")
    tab = win.expenses
    buttons(tab.table, 0)["Edit"].click()
    assert tab.share.text() == "50" and tab.share_help.text().endswith("Left empty, the expense keeps the share it has.")
    assert tab.share.placeholderText() == "100"
    tab.share.clear()
    tab.category.clear()
    tab.add_button.click()
    assert db.get("expenses", 1)["deductible_share"] == "50"
    buttons(tab.table, 0)["Edit"].click()
    tab.share.setText("33,33")
    tab.add_button.click()
    assert cells(tab.table, 9)[0][8] == "33,33 (33,33%)"


def test_an_expense_above_the_threshold_gets_the_hint_once(win, asset_values):
    add_expense(win, amount="3000")
    assert shown(win) == "Expense added." and win.hint.isVisible() and win.hint_button.isVisible()
    assert win.hint_text.text().startswith("3.000,00 RON is above the fixed-asset threshold of 2.500,00 RON")
    go_tab(win, "Overview")
    assert not win.hint.isVisible()                                         # shown once, like a message
    add_expense(win, amount="2500", description="Desk")
    assert shown(win) == "Expense added." and not win.hint.isVisible()
    buttons(win.expenses.table, 1)["Edit"].click()
    win.expenses.amount.setText("2600")
    win.expenses.add_button.click()
    assert shown(win) == "Expense changed." and win.hint.isVisible() and win.hint_expense == 2


def test_the_hint_opens_move_to_assets_for_that_expense(win, asset_values):
    add_expense(win, amount="3000")
    go_tab(win, "Income")
    add_expense(win, amount="3100", description="Phone", day=f"{LAST_YEAR}-05-06")
    win.hint_button.click()
    assert win.current_tab() is win.expenses and win.expenses.mover.isVisible() and win.expenses.mover.moving == 2
    assert not win.expenses.form.isVisible()


def test_no_hint_and_no_move_without_fixed_asset_values(win):
    add_expense(win, amount="30000")
    assert shown(win) == "Expense added." and not win.hint.isVisible()
    assert "Move to assets" not in buttons(win.expenses.table, 0)


def test_move_to_assets_is_offered_only_above_the_threshold(win, asset_values):
    add_expense(win, amount="3000")
    add_expense(win, description="Desk", amount="2500", day=f"{LAST_YEAR}-05-06")
    assert list(buttons(win.expenses.table, 0)) == ["Edit", "Move to assets", "Delete"]
    assert list(buttons(win.expenses.table, 1)) == ["Edit", "Delete"]


MOVE_CLASS = "computers"


def open_move(win, row=0):
    buttons(win.expenses.table, row)["Move to assets"].click()
    return win.expenses.mover


def fill_move(panel, in_use=f"{LAST_YEAR}-05-15", life="3"):
    panel.asset_class.setCurrentIndex(panel.asset_class.findData(MOVE_CLASS))
    panel.class_chosen()
    panel.in_use.setDate(qd(in_use))
    panel.life.setText(life)


def test_move_to_assets_shows_the_question_first_and_changes_nothing(win, asset_values, tmp_path):
    proof = tmp_path / "factura.pdf"
    proof.write_bytes(PDF)
    add_expense(win, proof=proof)
    panel = open_move(win)
    assert panel.isVisible() and not win.expenses.form.isVisible() and panel.details.isVisible()
    assert panel.summary.text() == f"<b>Laptop</b> · {LAST_YEAR}-05-05 · 6.000,00 RON · deductible share 100% · with a proof"
    assert panel.in_use.date() == qd(f"{LAST_YEAR}-05-05") and panel.asset_class.currentText() == "Choose…"
    assert panel.help.text().startswith("Nothing is changed until you confirm.")
    fill_move(panel)
    panel.ask_button.click()                                                # answered no
    title, question = win.dialogs.asked[-1]
    assert title == "Move to assets"
    assert question.startswith(f"Move “Laptop” (6.000,00 RON, {LAST_YEAR}-05-05) from Expenses to Assets?")
    assert f"{LAST_YEAR}: 1.166,67, {YEAR}: 2.000,00" in question and "Its proof moves with it." in question
    assert db.get("expenses", 1) and db.list_assets() == [] and panel.isVisible() and panel.life.text() == "3"


def test_move_to_assets_after_confirming(win, asset_values, tmp_path):
    proof = tmp_path / "factura.pdf"
    proof.write_bytes(PDF)
    add_expense(win, proof=proof)
    panel = open_move(win)
    fill_move(panel)
    win.dialogs.answers.append(True)
    panel.ask_button.click()
    assert shown(win).startswith("“Laptop” moved from Expenses to Assets: it is now depreciated over 3 years")
    assert win.current_tab() is win.assets and panel.isHidden() and not win.expenses.form.isHidden()
    assert cells(win.assets.table, 1)[0] == ["Laptop Computers and peripherals (2.2.9) · moved from Expenses"]
    assert db.get("expenses", 1) is None and (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").read_bytes() == PDF
    go_tab(win, "Expenses")
    assert win.expenses.empty.text() == f"No expenses for {LAST_YEAR}."


@pytest.mark.parametrize("change, message", [
    ("no class", "choose the asset's class"),
    ("life 7", "from 2 to 4 years"),
    ("share 500", "from 1 to 100"),
])
def test_wrong_move_details_are_refused_and_kept(win, asset_values, change, message):
    add_expense(win)
    panel = open_move(win)
    fill_move(panel)
    if change == "no class":
        panel.asset_class.setCurrentIndex(0)
    elif change.startswith("life"):
        panel.life.setText(change.split()[1])
    else:
        panel.share.setText(change.split()[1])
    win.dialogs.answers.append(True)
    panel.ask_button.click()
    assert shown(win).startswith("Not moved: ") and message in shown(win) and win.dialogs.asked == []
    assert panel.isVisible() and db.get("expenses", 1) and db.list_assets() == []


def test_an_expense_at_the_threshold_cannot_be_moved(win, asset_values):
    add_expense(win, amount="3000")
    services.update_expense(1, {"date": f"{LAST_YEAR}-05-05", "description": "Laptop", "amount": "2500",
                                "currency": "RON"})                        # changed in the browser meanwhile
    win.expenses.mover.start(1)
    panel = win.expenses.mover
    assert panel.reason.text() == (f"It cannot be moved: 2.500,00 RON is not above the fixed-asset threshold of "
                                   f"2.500,00 RON for {LAST_YEAR}, so it is not a fixed asset and stays an expense.")
    assert not panel.details.isVisible() and panel.back_button.isVisible()
    panel.back_button.click()
    assert not panel.isVisible() and win.expenses.form.isVisible()


def test_moving_an_expense_deleted_meanwhile(win, asset_values):
    add_expense(win)
    panel = open_move(win)
    fill_move(panel)
    services.delete("expenses", 1)                                          # in the browser meanwhile
    win.dialogs.answers.append(True)
    panel.ask_button.click()
    assert shown(win) == "Not moved: that expense does not exist (any more)." and not panel.isVisible()
    assert db.list_assets() == []


def test_cancel_and_deleting_the_expense_close_the_move(win, asset_values):
    add_expense(win)
    panel = open_move(win)
    panel.cancel_button.click()
    assert not panel.isVisible() and win.expenses.form.isVisible() and panel.moving is None
    panel = open_move(win)
    win.dialogs.answers.append(True)
    buttons(win.expenses.table, 0)["Delete"].click()
    assert shown(win) == "Expense deleted." and not panel.isVisible()


# Overview

def test_the_overview_splits_what_is_deducted(win, asset_values, client):
    from conftest import csv_upload, sample_csv
    client.post("/income/import", files=csv_upload(sample_csv(LAST_YEAR)))                 # 6.700 RON
    add_expense(win, description="Rent", amount="1000")
    add_expense(win, description="Fuel", category="Car (mixed use)", amount="301", day=f"{LAST_YEAR}-05-06")
    add_asset(win)
    go_tab(win, "Overview")
    ov = win.overview
    assert cells(ov.breakdown)[:6] == [
        ["Gross income", "6.700,00", ""],
        ["Expenses paid 2 expense(s), in RON", "1.301,00", ""],
        ["Non-deductible part the part of expenses with a deductible share under 100%", "−150,50", ""],
        ["Depreciation of fixed assets 1 asset(s)", "1.500,00", ""],
        ["Total deducted expenses paid − non-deductible part + depreciation", "2.650,50", ""],
        ["Net income gross income − total deducted", "4.049,50", ""],
    ]
    assert ov.expense_card.title.text() == "Total deducted" and ov.expense_card.value.text() == "2.650,50"
    assert ov.expense_card.sub.text() == "RON · expenses 1.150,50 + depreciation 1.500,00"
    assert ov.net_card.sub.text() == "RON · income − total deducted"


def test_the_overview_buttons_open_the_tabs(win):
    go_tab(win, "Overview")
    for text, tab in (("details", win.income), ("expenses", win.expenses), ("assets", win.assets)):
        go_tab(win, "Overview")
        next(b for b in win.overview.findChildren(QtWidgets.QPushButton) if b.text() == text).click()
        assert win.current_tab() is tab, text


def test_the_all_years_table_has_a_depreciation_column(win, asset_values):
    add_expense(win, description="Rent", amount="1000")
    add_asset(win)
    win.choose_year(YEAR)
    go_tab(win, "Overview")
    assert headers(win.overview.all_years) == ["Year", "Income", "Deductible expenses", "Depreciation", "Net income",
                                               "CAS", "CASS", "Taxable", "Income tax", "Total to pay"]
    assert [r[:5] for r in cells(win.overview.all_years)] == [[YEAR, "0,00", "0,00", "2.000,00", "-2.000,00"],
                                                              [LAST_YEAR, "0,00", "1.000,00", "1.500,00", "-2.500,00"]]


def test_the_overview_shows_every_line_without_scrolling_the_table(win, asset_values):
    add_asset(win)
    go_tab(win, "Overview")
    t = win.overview.breakdown
    assert t.verticalScrollBar().maximum() == 0 and t.rowCount() == 11


# Settings

def test_settings_show_the_fixed_asset_values_per_year(win, asset_values, settings_path):
    add_expense(win, amount="10")
    go_tab(win, "Settings")
    t = win.settings.asset_table
    assert headers(t) == ["Year", "Fixed-asset threshold", "Asset classes and useful lives", "Status",
                          "Deductible-share presets"]
    assert cells(t) == [
        [YEAR, "more than 2.500,00 RON", "Computers and peripherals (2.2.9): 2–4 years Cars (2.3.2.1.1): 4–6 years",
         f"no values for {YEAR} — uses {LAST_YEAR}, not checked", "Car (mixed use): 50%"],
        [LAST_YEAR, "more than 2.500,00 RON", "Computers and peripherals (2.2.9): 2–4 years Cars (2.3.2.1.1): 4–6 years",
         "not checked", "Car (mixed use): 50%"]]
    assert t.item(0, 3).data(Qt.ItemDataRole.ForegroundRole) is not None            # amber, like the browser
    set_year_values(settings_path, LAST_YEAR, fixed_assets={**FIXED_ASSETS, "checked": True})
    go_tab(win, "Overview")
    go_tab(win, "Settings")
    assert cells(t)[1][3] == "checked" and t.item(1, 3).data(Qt.ItemDataRole.ForegroundRole) is None


def test_settings_show_missing_or_damaged_fixed_asset_values(win, settings_path):
    go_tab(win, "Settings")
    row = cells(win.settings.asset_table)[0]
    assert "there are no fixed-asset values" in row[1] and row[4] == "none (every expense 100%)"
    set_year_values(settings_path, YEAR, fixed_assets={"threshold": -1}, deductible_categories={"Car": 0.5})
    go_tab(win, "Overview")
    go_tab(win, "Settings")
    row = cells(win.settings.asset_table)[0]
    assert "threshold should be an amount" in row[1] and "write 50 for 50%" in row[4]


def test_settings_count_the_fixed_assets(win, asset_values):
    go_tab(win, "Settings")
    assert "fixed asset(s)" not in win.settings.data_info.text()
    add_asset(win)
    go_tab(win, "Settings")
    assert "(0 invoice(s), 0 expense(s), 1 fixed asset(s))" in win.settings.data_info.text()


# Cards whose text wraps

def squeezed_labels(win) -> list[str]:
    """Cards, or card labels, given less height than their content needs at their width (cut off at the bottom,
    or lines pressed together)."""
    from tracker.desktop.common import Card
    out = []
    for card in win.findChildren(Card):
        if card.isVisibleTo(win) and card.height() < card.minimumSizeHint().height():
            out.append(f"{card.title.text()}: the card has {card.height()} px, needs {card.minimumSizeHint().height()}")
        for lbl in card.findChildren(QtWidgets.QLabel):
            if not lbl.isVisibleTo(win) or not lbl.text():
                continue
            need = lbl.heightForWidth(lbl.width()) if lbl.wordWrap() else lbl.sizeHint().height()
            if lbl.height() < need:
                out.append(f"{card.title.text()}: {lbl.text()!r} has {lbl.height()} px, needs {need}")
    return out


@pytest.mark.parametrize("width", [1346, 1100, 960])
def test_card_text_that_starts_wrapping_is_not_cut_off(qapp, asset_values, width):
    """The Total deducted card's line goes from one line to two when an expense is added after the Overview was
    shown: the card must grow, not squeeze its value and text into the old height (the value then read "2.500.00",
    its comma's tail cut off). Found at this computer's screen width, 1346 px, with the window opened on data."""
    from PySide6.QtCore import QDate
    from tracker.desktop.app import MainWindow
    services.add_asset({"description": "Computer", "asset_class": "computers", "date": f"{LAST_YEAR}-03-15",
                        "in_use_date": f"{LAST_YEAR}-03-15", "amount": "6000", "currency": "RON",
                        "useful_life_years": "3"})
    w = MainWindow()                                   # opened on data that is already there
    w.dialogs = ScriptedDialogs()
    w.resize(width, 863)
    w.show()
    qapp.processEvents()
    try:
        w.choose_year(LAST_YEAR)
        w.tabs.setCurrentWidget(w.overview)
        qapp.processEvents()
        card = w.overview.expense_card
        assert card.sub.text() == "RON · expenses 0,00 + depreciation 1.500,00" and squeezed_labels(w) == []
        w.tabs.setCurrentWidget(w.expenses)
        qapp.processEvents()
        e = w.expenses
        e.date.setDate(QDate(int(LAST_YEAR), 6, 10))
        e.amount.setText("1000")
        e.description.setText("Car service")
        e.category.setText("Car")
        e.add_button.click()
        w.choose_year(LAST_YEAR)
        w.tabs.setCurrentWidget(w.overview)
        qapp.processEvents()
        assert card.sub.text() == "RON · expenses 1.000,00 + depreciation 1.500,00"
        assert card.sub.heightForWidth(card.sub.width()) > card.sub.fontMetrics().lineSpacing()      # it wraps
        assert squeezed_labels(w) == []
        assert card.value.text() == "2.500,00"
    finally:
        w.close()
        w.deleteLater()
        qapp.processEvents()


def test_a_card_grows_and_shrinks_with_its_text(qapp):
    """Each line keeps the height its text needs, and gives it back when the text gets shorter again."""
    from tracker.desktop.common import Card
    card = Card("Total deducted")
    card.resize(319, 200)
    card.show()
    one_line = card.sub.fontMetrics().lineSpacing()
    heights = []
    for text in ("RON", "RON · expenses 1.000,00 + depreciation 1.500,00 and a longer tail of words", "RON"):
        card.set("2.500,00", text)
        qapp.processEvents()
        heights.append(card.sub.minimumHeight())
        assert card.sub.height() >= card.sub.heightForWidth(card.sub.width())
        assert card.value.height() >= card.value.heightForWidth(card.value.width())
    assert heights[0] == heights[2] == one_line and heights[1] >= 2 * one_line
    card.close()


# Cases met in real use

def backup_to(win, path):
    go_tab(win, "Settings")
    win.dialogs.saves = [path]
    win.settings.backup_button.click()
    assert "Backup saved" in shown(win), shown(win)


def restore_from(win, path):
    go_tab(win, "Settings")
    win.dialogs.files.append(path)
    win.dialogs.answers.append(True)
    win.settings.restore_button.click()


def test_a_backup_with_assets_restores_in_the_desktop(win, asset_values, tmp_path):
    proof = tmp_path / "factura.pdf"
    proof.write_bytes(PDF)
    add_asset(win, proof=proof)
    add_expense(win, description="Fuel", category="Car (mixed use)", amount="301")
    before = [r[:9] for r in cells(win.assets.table, 9)]
    target = tmp_path / "backup.zip"
    backup_to(win, target)
    services.delete("assets", 1)
    assert not (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").exists()
    restore_from(win, target)
    assert shown(win).startswith("Backup restored") and "0 invoice(s), 1 expense(s), 1 fixed asset(s), 1 proof(s)." in shown(win)
    win.choose_year(LAST_YEAR)
    go_tab(win, "Assets")
    assert [r[:9] for r in cells(win.assets.table, 9)] == before
    assert (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").read_bytes() == PDF
    go_tab(win, "Overview")
    assert cells(win.overview.breakdown)[4] == ["Total deducted expenses paid − non-deductible part + depreciation",
                                                "1.650,50", ""]                 # 150,50 + 1.500,00


def test_a_restore_ends_an_asset_edit_and_a_move_in_progress(win, asset_values, tmp_path):
    """Ids are given out again: after the restore, the asset or expense shown in the form may be another one with
    the same id. Saving the form, or answering yes, would then change that other one."""
    add_asset(win, description="Laptop")                                  # asset 1 in the backup
    add_expense(win, description="Monitor", amount="3200")                # expense 1 in the backup
    target = tmp_path / "backup.zip"
    backup_to(win, target)
    services.delete("assets", 1)
    services.delete("expenses", 1)
    add_asset(win, description="Phone", amount="3000", life="2")          # gets id 1 again
    add_expense(win, description="Printer", amount="2800")                # gets id 1 again
    assert db.list_assets()[0]["id"] == 1 and db.get("expenses", 1)["description"] == "Printer"
    go_tab(win, "Assets")
    buttons(win.assets.table, 0)["Edit"].click()                          # editing the Phone
    go_tab(win, "Expenses")
    buttons(win.expenses.table, 0)["Move to assets"].click()              # about to move the Printer
    restore_from(win, target)
    assert shown(win).startswith("Backup restored")
    assert win.assets.editing is None and win.expenses.mover.moving is None
    go_tab(win, "Assets")                                                  # the form, as it is shown next
    assert win.assets.description.text() == "" and win.assets.form.title() == "Add a fixed asset"
    go_tab(win, "Expenses")
    assert win.expenses.mover.isHidden() and not win.expenses.form.isHidden()
    assert db.list_assets()[0]["description"] == "Laptop" and db.get("expenses", 1)["description"] == "Monitor"


def test_a_backup_from_before_assets_restores_in_the_desktop(win, asset_values, tmp_path):
    import io
    import json
    import sqlite3
    import zipfile
    from test_assets import OLD_SCHEMA
    old_db = tmp_path / "old.sqlite"
    with sqlite3.connect(old_db) as con:
        con.executescript(OLD_SCHEMA)
        con.execute("INSERT INTO expenses (date, description, category, amount, currency, rate, rate_date, amount_ron,"
                    f" created_at) VALUES ('{LAST_YEAR}-02-02', 'Desk', 'Car (mixed use)', '700', 'RON', '1', "
                    f"'{LAST_YEAR}-02-02', '700.00', 'x')")
    bundle = tmp_path / "old.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.write(old_db, "pfa.sqlite")
        z.writestr("settings.json", Path(asset_values).read_text())
        z.writestr("manifest.json", json.dumps({"app": "pfa-tracker", "format": 1}))
    add_asset(win)
    restore_from(win, bundle)
    assert shown(win).startswith("Backup restored") and "fixed asset(s)" not in shown(win)
    win.choose_year(LAST_YEAR)
    go_tab(win, "Assets")
    assert win.assets.table.rowCount() == 0 and win.assets.empty.text() == f"No fixed assets bought by the end of {LAST_YEAR}."
    go_tab(win, "Expenses")
    assert cells(win.expenses.table, 9)[0][8] == "700,00"                    # 100%, whatever its category


def test_a_laptop_bought_in_eur_on_a_saturday_uses_fridays_rate(win, asset_values):
    from conftest import ODD_FRIDAY, ODD_SATURDAY
    add_asset(win, amount="1000", currency="EUR", bought=ODD_SATURDAY.isoformat(), in_use=ODD_SATURDAY.isoformat())
    asset = db.list_assets()[0]
    assert (asset["rate"], asset["rate_date"], asset["amount_ron"]) == ("4.5000", ODD_FRIDAY.isoformat(), "4500.00")
    row = cells(win.assets.table, 9)[0]
    assert row[2] == "4.500,00 1.000,00 EUR × 4.5000" and row[3] == "3 years"


def test_an_asset_put_into_use_on_31_december(win, asset_values):
    add_asset(win, bought=f"{LAST_YEAR}-12-31", in_use=f"{LAST_YEAR}-12-31")
    assert win.year == LAST_YEAR
    assert cells(win.assets.table, 9)[0][4:9] == [f"{YEAR}-01 to {int(YEAR) + 2}-12", "0,00", "0,00", "0,00", "6.000,00"]
    go_tab(win, "Overview")
    assert cells(win.overview.breakdown)[3] == ["Depreciation of fixed assets 0 asset(s)", "0,00", ""]
    win.choose_year(YEAR)
    go_tab(win, "Assets")
    assert cells(win.assets.table, 9)[0][5:9] == ["2.000,00", "2.000,00", "2.000,00", "4.000,00"]


def test_deleting_the_asset_being_edited_removes_its_proof_and_ends_the_edit(win, asset_values, tmp_path):
    proof = tmp_path / "factura.pdf"
    proof.write_bytes(PDF)
    add_asset(win, proof=proof)
    buttons(win.assets.table, 0)["Edit"].click()
    assert win.assets.editing == 1
    win.dialogs.answers.append(True)
    buttons(win.assets.table, 0)["Delete"].click()
    assert shown(win) == "Asset deleted." and win.assets.editing is None and win.assets.form.title() == "Add a fixed asset"
    assert list((ATTACHMENTS_DIR / "assets").iterdir()) == [] and db.list_assets() == []


def test_deleting_an_asset_moved_from_expenses_removes_the_proof_it_took_along(win, asset_values, tmp_path):
    proof = tmp_path / "factura.pdf"
    proof.write_bytes(PDF)
    add_expense(win, proof=proof)
    panel = open_move(win)
    fill_move(panel)
    win.dialogs.answers.append(True)
    panel.ask_button.click()
    assert (ATTACHMENTS_DIR / "assets" / "1_factura.pdf").exists()
    win.dialogs.answers.append(True)
    buttons(win.assets.table, 0)["Delete"].click()
    assert shown(win) == "Asset deleted."
    assert list((ATTACHMENTS_DIR / "assets").iterdir()) == [] and list((ATTACHMENTS_DIR / "expenses").iterdir()) == []
