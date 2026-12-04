"""Overview tab: the year's totals, the tax breakdown and all years side by side."""
import html

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from .. import formatting, services
from .common import PALETTE, Card, fill_row, hbox, invalidate_all, label, money, small_button, table


class OverviewTab(QScrollArea):
    """The page scrolls as a whole, so every line of the breakdown and every year shows at full height."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.setWidget(inner)
        box = QVBoxLayout(inner)
        self.heading = label("", "pageTitle")
        box.addWidget(self.heading)
        self.warning = label("", "error")
        box.addWidget(self.warning)
        cards = QHBoxLayout()
        self.income_card, self.expense_card = Card("Gross income"), Card("Total deducted")
        self.net_card, self.total_card = Card("Net income"), Card("Total to pay", accent=True)
        for c in (self.income_card, self.expense_card, self.net_card, self.total_card):
            cards.addWidget(c, 1)
        self.income_card.layout().addWidget(self.go_button("details", lambda: self.window.income))
        self.expense_card.layout().addLayout(hbox(self.go_button("expenses", lambda: self.window.expenses),
                                                  self.go_button("assets", lambda: self.window.assets)))
        box.addLayout(cards)

        box.addWidget(label("Taxes and contributions", "pageTitle"))
        row = QHBoxLayout()
        self.breakdown = table(["", "Amount", "To pay"], {1, 2}, stretch=0)
        row.addWidget(self.breakdown, 2)
        self.values = label("")
        self.values.setObjectName("card")
        self.values.setMinimumWidth(300)
        self.values.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        row.addWidget(self.values, 1)
        box.addLayout(row)
        box.addWidget(label("Estimate only — check the final figures for Declarația unică with your accountant. "
                            "Special cases (pensioners, people insured elsewhere, opting in to CAS below the threshold) "
                            "are not handled.", "muted"))
        box.addWidget(label("All years", "pageTitle"))
        self.all_years = table(["Year", "Income", "Deductible\nexpenses", "Depreciation", "Net income", "CAS", "CASS",
                                "Taxable", "Income tax", "Total to pay"], set(range(1, 10)), all_equal=True)
        self.all_years.cellDoubleClicked.connect(self.open_year)
        box.addWidget(self.all_years)
        self.empty = label("No data yet. Import invoices on the Income tab, add expenses on the Expenses tab and fixed "
                           "assets on the Assets tab.", "muted")
        box.addWidget(self.empty)
        box.addStretch(1)

    def refresh(self, view: dict) -> None:
        year, cur = view["year"], view["current"]
        s = cur.get("settings")
        self.heading.setText(f"Overview {year}")
        warnings = []
        if cur.get("settings_error"):
            warnings.append(f"Tax settings: {cur['settings_error']}. CAS and CASS are not calculated; "
                            "income tax is shown at 10% of net income.")
        if s and cur.get("settings_year") != year:
            warnings.append(f"There are no tax values for {year} in {services.settings_view()['settings_path']}, so the {cur['settings_year']} "
                            f"values are used. Add a {year} block to the file.")
        self.warning.setText("\n".join(warnings))
        self.warning.setVisible(bool(warnings))

        self.income_card.set(money(cur["income"]), f"RON · {cur['n_invoices']} invoice(s)")
        self.expense_card.set(money(cur["expenses"]), f"RON · expenses {money(cur['expenses_deductible'])} + "
                                                      f"depreciation {money(cur['depreciation'])}")
        self.net_card.set(money(cur["net"]), "RON · income − total deducted")
        self.total_card.set(money(cur["total_due"]), "RON · CAS + CASS + income tax (estimate)")

        rows = [(line["label"] + (f"\n{line['note']}" if line["note"] else ""), line["amount"], "")
                for line in view["deductions"]]
        rows.append(("Net income\ngross income − total deducted", money(cur["net"]), ""))
        if s:
            rows += [
                (f"CAS – pension, {formatting.percent(s['cas_rate'])} of the base\n{cur['cas_note']}",
                 f"base {money(cur['cas_base'])}", money(cur["cas"])),
                (f"CASS – health, {formatting.percent(s['cass_rate'])} of the base\n{cur['cass_note']}",
                 f"base {money(cur['cass_base'])}", money(cur["cass"])),
                ("Taxable income\nnet income − CAS − CASS, not below 0", money(cur["taxable"]), ""),
                (f"Income tax, {formatting.percent(s['income_tax_rate'])} of taxable income"
                 + (f"\nNot charged: {cur['tax_exempt_note']}." if cur.get("tax_exempt_note") else ""), "", money(cur["tax"])),
            ]
        else:
            rows.append(("Income tax, 10% of net income", "", money(cur["tax"])))
        rows.append((f"Total to pay for {year}", "", money(cur["total_due"])))
        self.breakdown.setRowCount(len(rows))
        for i, r in enumerate(rows):
            fill_row(self.breakdown, i, list(r), {1, 2})
        self.breakdown.resizeRowsToContents()
        fit_rows(self.breakdown)

        if s:
            mw = s["minimum_wage"]
            text = (f"<b>Values used{'' if cur['settings_year'] == year else ' (from ' + cur['settings_year'] + ')'}</b><ul>"
                    f"<li>Minimum wage: {money(mw)} RON</li>"
                    f"<li>CAS {formatting.percent(s['cas_rate'])}: base {formatting.number(s['cas_low_wages'])} wages from "
                    f"{money(s['cas_low_wages'] * mw)}, {formatting.number(s['cas_high_wages'])} wages from {money(s['cas_high_wages'] * mw)}</li>"
                    f"<li>CASS {formatting.percent(s['cass_rate'])}: floor {money(s['cass_floor_wages'] * mw)}"
                    f"{' (not applied)' if s['has_salary'] else ''}, ceiling {money(s['cass_ceiling_wages'] * mw)}</li>"
                    f"<li>Income tax {formatting.percent(s['income_tax_rate'])}</li>"
                    f"<li>Salaried job in {year}: <b>{'yes' if s['has_salary'] else 'no'}</b></li></ul>")
            if not s["checked"]:
                text += f"<div style='color:{PALETTE['warn']}'>Not yet marked as checked against an official source.</div>"
            if s["note"]:
                text += f"<div style='color:{PALETTE['muted']}'>{html.escape(str(s['note']))}</div>"
        else:
            text = ""
        text += ("<div style='margin-top:6px'>Firm and salaried job: Settings tab. Minimum wage and thresholds: "
                 "settings.json (see the README).</div>")
        self.values.setText(text)

        summaries = view["summaries"]
        self.all_years.setRowCount(len(summaries))
        for i, y in enumerate(summaries):
            label_year = y["year"] + (" (salaried)" if y.get("settings") and y["settings"]["has_salary"] else "")
            fill_row(self.all_years, i, [label_year, money(y["income"]), money(y["expenses_deductible"]),
                                         money(y["depreciation"]), money(y["net"]), money(y["cas"]), money(y["cass"]),
                                         money(y["taxable"]), money(y["tax"]), money(y["total_due"])], set(range(1, 10)))
            if y["year"] == year:
                self.all_years.selectRow(i)
        self.all_years.resizeRowsToContents()
        fit_rows(self.all_years)
        self.all_years.setVisible(bool(summaries))
        self.empty.setVisible(not summaries)
        self.fit_height()
        QTimer.singleShot(0, self.fit_height)          # again once Qt has laid out the new texts

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.fit_height()

    def fit_height(self) -> None:
        """The page is as tall as its content at the current width (like Settings), so a card whose text starts
        to wrap grows instead of having its lines pressed together."""
        inner = self.widget()
        invalidate_all(inner.layout())     # nested rows keep heights worked out before a text wrapped otherwise
        inner.setMinimumHeight(inner.layout().totalHeightForWidth(self.viewport().width()))

    def go_button(self, text: str, tab):
        """A small button on a card that opens another tab (the browser's links)."""
        button = small_button(text)
        button.clicked.connect(lambda _=False: self.window.tabs.setCurrentWidget(tab()))
        return button

    def open_year(self, row: int, _col: int) -> None:
        item = self.all_years.item(row, 0)
        if item:
            self.window.choose_year(item.text()[:4])


def fit_rows(t) -> None:
    """A table exactly as tall as its header and rows (the page scrolls instead of the table)."""
    t.setFixedHeight(t.horizontalHeader().height() + sum(t.rowHeight(r) for r in range(t.rowCount()))
                     + 2 * t.frameWidth() + 2)
