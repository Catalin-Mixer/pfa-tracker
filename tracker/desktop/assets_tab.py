"""Assets tab: add a fixed asset, and the register of the selected year with each asset's depreciation."""
from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QComboBox, QDateEdit, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from .. import services
from .common import Card, fill_row, hbox, label, money, qdate, row_buttons, small_button, table, text_of
from .income import ProofPicker

INTRO = ("Something bought for the PFA that costs more than the fixed-asset threshold and is used for more than a "
         "year is a fixed asset. It is not deducted when it is paid: its cost is deducted by straight-line "
         "depreciation over its useful life, starting the month after it is put into use. Anything cheaper is an "
         "expense.")
FORM_HELP = ("The cost is what you paid (with VAT, for a PFA that is not registered for VAT), converted at the rate "
             "of the day it was bought. The useful life is chosen in whole years within the class's range; left empty, "
             "the shortest. Deductible share: the percentage used for the PFA (a car used half for the business: 50).")
EDIT_HELP = (" The asset keeps its conversion, useful life and share unless you change them; the threshold and the "
             "class's range are checked again only for what you change.")
LEGEND = ("Months = the first and the last month of depreciation: it starts the month after the asset is put into use, "
          "with the same amount each month, and each year deducts its months. Deductible = the depreciation that "
          "counts in {year}, with the share when it is less than 100%. Depreciated by end of {year} and Left are of "
          "the whole cost. “Open” shows the proof.")
NUMERIC = {2, 3, 5, 6, 7, 8}


def class_choices(combo: QComboBox, classes: list[dict], chosen: str = "", stored_label: str = "") -> None:
    """Fills a class drop-down like the browser's: "Choose…", then each class with its code and range. A class
    that is no longer in settings.json (an asset being edited) is still shown, so it is not changed unseen."""
    combo.clear()
    combo.addItem("Choose…", "")
    for c in classes:
        combo.addItem(f"{c['label']}{' (' + c['code'] + ')' if c['code'] else ''} · {c['min_years']}–{c['max_years']} years",
                      c["key"])
        combo.setItemData(combo.count() - 1, (c["min_years"], c["max_years"]), Qt.ItemDataRole.UserRole + 1)
    if chosen and combo.findData(chosen) < 0:
        combo.addItem(stored_label or chosen, chosen)
    combo.setCurrentIndex(max(combo.findData(chosen), 0))


def threshold_text(classes: dict) -> str:
    """"Threshold for 2026: more than 2.500,00 RON (the 2025 values) — not yet checked …", as in the browser."""
    if classes["error"]:
        return ""
    text = f"Threshold for {classes['year']}: more than {money(classes['threshold'])} RON"
    if classes["source"] != classes["year"]:
        text += f" (the {classes['source']} values)"
    if not classes["checked"]:
        text += " — not yet checked against an official source"
    return text + "."


class AssetsTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.editing: int | None = None          # the id of the asset being edited, None when adding
        self.editing_row: dict | None = None
        box = QVBoxLayout(self)
        self.heading = label("", "pageTitle")
        box.addWidget(self.heading)
        top = QHBoxLayout()
        self.depreciation_card, self.count_card = Card("Depreciation", accent=True), Card("Fixed assets")
        top.addWidget(self.depreciation_card, 1)
        top.addWidget(self.count_card, 1)
        top.addWidget(label(INTRO, "muted"), 2)
        box.addLayout(top)

        form = QGroupBox("Add a fixed asset")
        self.form = form
        grid = QGridLayout(form)
        self.missing = label("", "error")
        self.missing.setVisible(False)
        grid.addWidget(self.missing, 0, 0, 1, 6)
        self.description = QLineEdit(placeholderText="e.g. laptop, car, desk")
        self.asset_class = QComboBox()
        self.asset_class.activated.connect(self.class_chosen)
        self.bought = QDateEdit(calendarPopup=True)
        self.in_use = QDateEdit(calendarPopup=True)
        for d in (self.bought, self.in_use):
            d.setDisplayFormat("yyyy-MM-dd")
        self.bought.dateChanged.connect(self.bought_changed)
        self.amount = QLineEdit(placeholderText="6.000,00")
        self.currency = QComboBox()
        self.life = QLineEdit(placeholderText="shortest")
        self.share = QLineEdit(placeholderText="100")
        self.share.setToolTip("Percentage of the asset that is deductible")
        self.proof = ProofPicker(window)
        self.add_button = QPushButton("Add asset")
        self.add_button.clicked.connect(self.add)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setToolTip("Leaves the asset as it is stored.")
        self.cancel_button.clicked.connect(self.cancel_edit)
        for col, (title, widget) in enumerate([("Description", self.description), ("Class", self.asset_class),
                                               ("Bought on", self.bought), ("Put into use on", self.in_use)]):
            grid.addWidget(QLabel(title), 1, col if col < 2 else col + 1)
            grid.addWidget(widget, 2, col if col < 2 else col + 1, 1, 2 if col == 1 else 1)
        for col, (title, widget) in enumerate([("Cost", self.amount), ("Currency", self.currency),
                                               ("Useful life (years)", self.life), ("Deductible share", self.share)]):
            grid.addWidget(QLabel(title), 3, col)
            grid.addWidget(widget, 4, col)
        for col, weight in enumerate((3, 2, 2, 1, 1)):
            grid.setColumnStretch(col, weight)
        grid.addWidget(QLabel("Proof"), 5, 0)
        grid.addWidget(self.proof.current_line, 5, 1, 1, 4)
        grid.addWidget(self.proof, 6, 0, 1, 4)
        grid.addLayout(hbox(self.add_button, self.cancel_button, stretch=False), 6, 4, 1, 2,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self.help = label("", "muted")
        grid.addWidget(self.help, 7, 0, 1, 6)
        box.addWidget(form)

        self.list_title = label("", "pageTitle")
        box.addWidget(self.list_title)
        self.table = table(["Description", "Bought / in use", "Cost (RON)", "Life", "Months", "Depreciation",
                            "Deductible", "Depreciated by end of", "Left", "Proof", ""], NUMERIC, stretch=0)
        box.addWidget(self.table, 1)
        self.total = label("")
        box.addWidget(self.total)
        self.empty = label("", "muted")
        box.addWidget(self.empty)
        self.legend = label("", "muted")
        box.addWidget(self.legend)
        self.classes = services.asset_classes(str(services.today().year))
        self.shown_year = None
        self.reset_form(str(services.today().year))

    # the form

    def reset_form(self, year: str) -> None:
        today = services.today()
        for d in (self.bought, self.in_use):
            d.setMinimumDate(QDate(2000, 1, 1))
            d.setMaximumDate(qdate(today))
        day = qdate(today) if year == str(today.year) else QDate(int(year), 12, 31)
        self.bought.setDate(day)
        self.in_use.setDate(day)
        for w in (self.description, self.amount, self.life, self.share):
            w.clear()
        self.show_mode(None)

    def show_mode(self, row_id: int | None, stored_proof: str = "") -> None:
        """The form adds a new asset (row_id None) or edits the stored asset row_id."""
        self.editing = row_id
        editing = row_id is not None
        if not editing:
            self.editing_row = None
            self.classes = services.asset_classes(str(services.today().year))
            class_choices(self.asset_class, self.classes["classes"])
        self.form.setTitle("Edit fixed asset" if editing else "Add a fixed asset")
        self.add_button.setText("Save changes" if editing else "Add asset")
        self.cancel_button.setVisible(editing)
        self.proof.show_stored(editing, stored_proof)
        self.show_help()

    def show_help(self) -> None:
        c = self.classes
        self.missing.setText(f"Fixed-asset values for {c['year']}: {c['error']}. Assets cannot be added until they "
                             f"are there." if c["error"] else "")
        self.missing.setVisible(bool(c["error"]))
        text = threshold_text(c)
        self.help.setText((text + " " if text else "") + FORM_HELP + (EDIT_HELP if self.editing is not None else ""))

    def class_chosen(self, _index: int = 0) -> None:
        """Choosing a class fills in the shortest useful life of its range, as in the browser."""
        years = self.asset_class.currentData(Qt.ItemDataRole.UserRole + 1)
        if years:
            self.life.setText(str(years[0]))

    def bought_changed(self, day: QDate) -> None:
        """It cannot be put into use before it was bought."""
        self.in_use.setMinimumDate(day)

    def fields(self) -> dict:
        return {"description": self.description.text(), "asset_class": self.asset_class.currentData() or "",
                "date": text_of(self.bought.date()), "in_use_date": text_of(self.in_use.date()),
                "amount": self.amount.text(), "currency": self.currency.currentText(),
                "useful_life_years": self.life.text(), "deductible_share": self.share.text()}

    def add(self) -> None:
        if self.editing is not None:
            outcome = services.update_asset(self.editing, self.fields(), self.proof.upload, self.proof.remove_requested())
        else:
            outcome = services.add_asset(self.fields(), self.proof.upload)
        if outcome.ok:
            self.end_edit()
        self.window.after_action(outcome)

    def edit(self, row_id: int) -> None:
        """Loads a stored asset into the form to change it."""
        found = services.asset_for_edit(row_id)
        if found is None:
            self.window.after_action(services.Outcome(False, error="Asset not changed: it no longer exists."))
            return
        self.editing_row = found
        self.classes = services.asset_classes(found["date"][:4])
        class_choices(self.asset_class, self.classes["classes"], found["asset_class"], found["class_label"])
        bought, in_use = date.fromisoformat(found["date"]), date.fromisoformat(found["in_use_date"])
        for widget, day in ((self.bought, bought), (self.in_use, in_use)):
            widget.setMinimumDate(min(QDate(2000, 1, 1), qdate(bought)))
            widget.setDate(qdate(day))
        for field, value in ((self.description, found["description"]), (self.amount, found["amount"]),
                             (self.life, found["useful_life_years"]), (self.share, found["deductible_share"])):
            field.setText(value)
            field.setCursorPosition(0)
        self.show_currency(found["currency"])
        self.show_mode(row_id, services.proof_name("assets", found["attachment"]) if found["attachment"] else "")
        self.window.clear_message()
        self.description.setFocus()

    def show_currency(self, code: str) -> None:
        if self.currency.findText(code) < 0:
            self.currency.addItem(code)
        self.currency.setCurrentText(code)

    def end_edit(self) -> None:
        """Back to adding: the form is filled in afresh for the year shown at the next refresh."""
        if self.editing is not None:
            self.show_mode(None)
        self.shown_year = None

    def cancel_edit(self) -> None:
        self.end_edit()
        self.window.clear_message()
        self.window.refresh()

    def delete(self, row_id: int) -> None:
        if self.window.dialogs.confirm("Delete asset", "Delete this asset (and its proof)?"):
            outcome = services.delete("assets", row_id)
            if outcome.ok and row_id == self.editing:
                self.end_edit()
            self.window.after_action(outcome)

    # the register

    def refresh(self, view: dict) -> None:
        v = services.assets_view(view["year"])
        year = v["year"]
        if year != self.shown_year:
            if self.editing is None:                 # what is being edited stays in the form
                self.reset_form(year)
            self.shown_year = year
        self.heading.setText(f"Assets {year}")
        before = (f" · {money(v['depreciation_full'])} before the deductible shares"
                  if v["depreciation_full"] != v["depreciation"] else "")
        self.depreciation_card.set(money(v["depreciation"]), f"RON deducted in {year}{before}", f"Depreciation {year}")
        self.count_card.set(str(len(v["assets"])), f"bought by the end of {year}")
        chosen = self.currency.currentText() or "RON"
        self.currency.clear()
        self.currency.addItems(services.currencies())
        self.show_currency(chosen)
        self.list_title.setText(f"Register {year}")
        # long headers on two lines, as they wrap in the browser
        self.table.setHorizontalHeaderLabels(["Description", "Bought /\nin use", "Cost (RON)", "Life", "Months",
                                              f"Depreciation\n{year}", f"Deductible\n{year}",
                                              f"Depreciated by\nend of {year}", "Left", "Proof", ""])
        rows = v["assets"]
        self.table.setRowCount(len(rows))
        for i, a in enumerate(rows):
            fill_row(self.table, i, register_cells(a) + [self.proof_button(a), self.row_actions(a["id"])], NUMERIC)
        self.table.resizeRowsToContents()
        self.table.setVisible(bool(rows))
        self.total.setText(f"<b>Total {year}: depreciation {money(v['depreciation_full'])} RON · deductible "
                           f"{money(v['depreciation'])} RON</b>" if rows else "")
        self.empty.setText("" if rows else f"No fixed assets bought by the end of {year}.")
        self.legend.setText(LEGEND.format(year=year))

    def proof_button(self, a: dict):
        if not a["attachment"]:
            return ""
        button = small_button("Open")
        button.setToolTip(services.proof_name("assets", a["attachment"]))
        button.clicked.connect(lambda _=False, rid=a["id"]: self.window.open_proof("assets", rid))
        return button

    def row_actions(self, row_id: int) -> QWidget:
        change = small_button("Edit")
        change.setToolTip("Change this asset in the form above.")
        change.clicked.connect(lambda _=False, rid=row_id: self.edit(rid))
        remove = small_button("Delete", "link")
        remove.clicked.connect(lambda _=False, rid=row_id: self.delete(rid))
        return row_buttons(change, remove)


def register_cells(a: dict) -> list[str]:
    """One asset's cells in the register, with the same text as the browser's (second lines after a line break)."""
    description = a["description"] + "\n" + a["class_label"] + (f" ({a['class_code']})" if a["class_code"] else "") \
        + (" · moved from Expenses" if a["moved_from"] else "")
    cost = money(a["amount_ron"]) + (f"\n{money(a['amount'])} {a['currency']} × {a['rate']}" if a["currency"] != "RON" else "")
    deductible = money(a["year_deductible"]) + (f" ({a['share_display']})" if a["deductible_share"] != "100" else "")
    return [description, f"{a['date']}\nin use {a['in_use_date']}", cost, f"{a['useful_life_years']} years",
            f"{a['first']}\nto {a['last']}", money(a["year_full"]), deductible, money(a["accumulated"]),
            money(a["remaining"])]
