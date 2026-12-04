"""The desktop app behaves like the browser version in the details a parity check found different at first:
error colours, escaped text, CAEN exclusion details, typed settings kept, messages shown once."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402

from conftest import YEAR, write_caen  # noqa: E402
from tracker import services  # noqa: E402
from tracker.config import CAEN_PATH  # noqa: E402


class ScriptedDialogs:
    def __init__(self):
        self.files, self.answers, self.asked = [], [], []

    def open_file(self, title, file_filter):
        return self.files.pop(0) if self.files else None

    def confirm(self, title, text):
        self.asked.append((title, text))
        return self.answers.pop(0) if self.answers else False

    def open_path(self, path):
        pass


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
    win.tabs.setCurrentIndex(["Overview", "Income", "Expenses", "Assets", "Invoicing", "Settings"].index(name))
    QtWidgets.QApplication.processEvents()


def background_is_red(widget) -> bool:
    """The browser shows errors on a red background (msg err) and successes on green."""
    img = widget.grab().toImage()
    c = img.pixelColor(img.width() - 6, img.height() // 2)
    return c.red() > c.green()


def test_an_error_message_is_shown_in_the_error_style_not_the_success_style(win):
    go_tab(win, "Settings")
    win.settings.inputs["email"].setText("bad@")
    win.settings.save()
    QtWidgets.QApplication.processEvents()
    assert win.message.text().startswith("Not saved")
    assert background_is_red(win.message)


def test_an_import_with_problem_rows_is_shown_in_the_error_style(win, tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("date,client,amount,currency\n2026-01-05,A,abc,RON\n", encoding="utf-8")
    go_tab(win, "Income")
    win.dialogs.files = [p]
    win.income.import_csv()
    QtWidgets.QApplication.processEvents()
    assert "row(s) with problems" in win.income.import_result.text()
    assert background_is_red(win.income.import_result)


def test_import_problem_rows_show_the_row_text_as_written(win, tmp_path):
    """The browser escapes the row; the desktop label is rich text, so '<Ltd>' disappears."""
    from PySide6.QtGui import QTextDocument
    p = tmp_path / "bad.csv"
    p.write_text("date,client,amount,currency\n2026-01-05,Tom & Jerry <Ltd>,abc,RON\n", encoding="utf-8")
    go_tab(win, "Income")
    win.dialogs.files = [p]
    win.income.import_csv()
    doc = QTextDocument()
    doc.setHtml(win.income.import_result.text())
    assert "Tom & Jerry <Ltd>" in doc.toPlainText()


def test_the_caen_exclusion_shows_its_years_and_legal_basis_like_the_browser(win):
    write_caen(CAEN_PATH, excluded={"6210": (2020, 2030, "Test basis art. 1")})
    go_tab(win, "Settings")
    assert "(2020–2030) — Test basis art. 1" in win.settings.caen_note.text()
    assert "(2020–2030) — Test basis art. 1" in win.settings.caen_info.text()


def test_unsaved_settings_are_not_wiped_when_the_window_is_activated_again(win):
    go_tab(win, "Settings")
    win.settings.inputs["name"].setText("Typed, not saved yet")
    QCoreApplication.sendEvent(win, QEvent(QEvent.Type.WindowActivate))
    assert win.settings.inputs["name"].text() == "Typed, not saved yet"


def test_a_message_is_shown_once_like_the_browser(win):
    go_tab(win, "Expenses")
    win.expenses.amount.setText("10")
    win.expenses.description.setText("Pen")
    win.expenses.add()
    assert win.message.isVisible() and win.message.text() == "Expense added."
    go_tab(win, "Overview")
    assert not win.message.isVisible()


# Fixed assets and deductible shares: the same data shows the same figures and words in both versions

from conftest import LAST_YEAR, csv_upload, sample_csv  # noqa: E402
from test_assets import asset_values  # noqa: E402,F401  (a fixture)
import test_desktop_assets as desk  # noqa: E402
import test_web_assets as web  # noqa: E402

TABS = ["Overview", "Income", "Expenses", "Assets", "Invoicing", "Settings"]


def both_enter_the_same_data(win, client):
    """Some of it typed in the browser, some in the desktop app."""
    client.post("/income/import", files=csv_upload(sample_csv(LAST_YEAR)))
    web.add_expense(client, description="Rent", amount="1000")
    web.add_expense(client, description="Fuel", category="Car (mixed use)", amount="301")
    desk.add_expense(win, description="Monitor", amount="3200", day=f"{LAST_YEAR}-05-07")
    desk.add_expense(win, description="Software", amount="150", currency="EUR", share="80", day=f"{LAST_YEAR}-05-08")
    web.add_asset(client)
    desk.add_asset(win, description="Car", asset_class="cars", amount="16000", currency="EUR", life="5",
                   bought=f"{LAST_YEAR}-06-10", in_use=f"{LAST_YEAR}-06-20", share="50")


def desktop_page(win, year, tab):
    win.choose_year(year)
    desk.go_tab(win, tab)
    win.refresh()


@pytest.mark.parametrize("year_offset", [1, 0])
def test_assets_and_shares_show_the_same_figures_in_both_versions(win, client, asset_values, year_offset):
    both_enter_the_same_data(win, client)
    year = str(int(YEAR) - year_offset)

    # Overview: what is deducted, the net income, the cards, and all years
    html = web.page(client, "/", year)
    desktop_page(win, year, "Overview")
    ov = win.overview
    web_lines = web.rows(html, "deductions") + web.rows(html[html.index('id="deductions"'):])[:1]
    assert desk.cells(ov.breakdown)[:6] == web_lines
    for card in (ov.income_card, ov.expense_card, ov.net_card, ov.total_card):
        assert f'<div class="val">{card.value.text()}</div>' in html
    assert f"RON · expenses {ov.expense_card.sub.text().split('expenses ')[1]}" in html
    all_years = html[html.index("<h3>All years</h3>"):]
    assert desk.headers(ov.all_years) == web.headers(all_years)
    assert desk.cells(ov.all_years) == web.rows(all_years)

    # Expenses: the list with its Deductible column, and the card
    html = web.page(client, "/expenses", year)
    desktop_page(win, year, "Expenses")
    tab = win.expenses
    if tab.table.rowCount():
        assert [r[:9] for r in desk.cells(tab.table, 9)] == [r[:9] for r in web.rows(html)]
        assert desk.headers(tab.table)[:9] == web.headers(html)[:9]
    else:                                               # both say there are none
        assert tab.empty.text() == f"No expenses for {year}." and f'<div class="empty">{tab.empty.text()}</div>' in html
    assert f'id="deductible-total">{tab.total_card.value.text()}<' in html
    assert tab.total_card.sub.text() in html

    # Assets: the register and its totals
    html = web.page(client, "/assets", year)
    desktop_page(win, year, "Assets")
    tab = win.assets
    assert [r[:9] for r in desk.cells(tab.table, 9)] == [r[:9] for r in web.rows(html, "register")]
    assert desk.headers(tab.table)[:9] == web.headers(html, "register")[:9]
    assert f'id="depreciation-total">{tab.depreciation_card.value.text()}<' in html
    assert tab.depreciation_card.sub.text() in html
    web_total = web.rows(html, "register", "tfoot")[0]
    assert f"depreciation {web_total[1]} RON · deductible {web_total[2]} RON" in tab.total.text()


def test_the_fixed_asset_values_are_the_same_on_both_settings_pages(win, client, asset_values, settings_path):
    from test_assets import FIXED_ASSETS, set_year_values
    web.add_expense(client, amount="10")
    set_year_values(settings_path, YEAR, fixed_assets={"threshold": -1}, deductible_categories={"Car": 0.5})
    set_year_values(settings_path, LAST_YEAR, fixed_assets={**FIXED_ASSETS, "checked": True})
    html = web.page(client, "/settings")
    desk.go_tab(win, "Settings")
    desktop = [[c for c in row if c] for row in desk.cells(win.settings.asset_table)]
    assert desktop == [[c for c in row if c] for row in web.rows(html, "asset-values")]


def test_the_hint_and_the_move_question_have_the_same_words(win, client, asset_values):
    web.add_expense(client, amount="3000")
    html = web.page(client, "/expenses")
    web_hint = web.re.search(r'id="hint">(.*?) <a', html).group(1)
    desk.go_tab(win, "Expenses")
    win.choose_year(LAST_YEAR)
    desk.buttons(win.expenses.table, 0)["Edit"].click()
    win.expenses.add_button.click()                     # saved again as it is: the same hint
    assert win.hint_text.text() == web_hint and win.hint_button.isVisible()

    fields = {"description": "Laptop", "asset_class": "computers", "in_use_date": f"{LAST_YEAR}-05-15",
              "useful_life_years": "3", "deductible_share": "100"}
    web_question = web.htmllib.unescape(client.post("/expenses/1/move", data={**fields, "action": "ask"}).text)
    panel = desk.open_move(win)
    desk.fill_move(panel)
    panel.ask_button.click()                            # answered no
    question = win.dialogs.asked[-1][1]
    assert f"<p>{question}</p>" in web_question


@pytest.mark.parametrize("changes, web_changes", [
    ({"amount": "2500"}, {"amount": "2500"}),
    ({"life": "5"}, {"useful_life_years": "5"}),
    ({"share": "0"}, {"deductible_share": "0"}),
])
def test_refused_assets_get_the_same_message_in_both(win, client, asset_values, changes, web_changes):
    r = web.add_asset(client, **web_changes)
    web_error = web.re.search(r'<div class="msg err">(.*?)</div>', web.htmllib.unescape(r.text)).group(1)
    desk.add_asset(win, **changes)
    assert win.message.text() == web_error
