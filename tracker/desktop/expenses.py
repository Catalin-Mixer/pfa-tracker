"""Expenses tab: add an expense with its deductible share, list the year's expenses, and move one that is above the
fixed-asset threshold to Assets (after showing what will change and asking)."""
from datetime import date
from html import escape

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QComboBox, QCompleter, QDateEdit, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from .. import services
from .assets_tab import class_choices, threshold_text
from .common import LEGEND, Card, fill_row, hbox, label, money, qdate, row_buttons, small_button, table, text_of
from .income import ProofPicker

INTRO = ("Add each expense with the form below. Amounts in another currency are converted to RON with the rate of "
         "that day, like invoices. Only the deductible share of an expense counts. Something costing more than the "
         "fixed-asset threshold and used for more than a year belongs in Assets, where it is depreciated.")
SHARE_HELP = "Deductible share: the percentage used for the PFA, from 1 to 100 (a car used half for the business: 50)."
MOVE_HELP = ("Nothing is changed until you confirm. The useful life is chosen in whole years within the class's range; "
             "left empty, the shortest.")
NUMERIC = {3, 5, 7, 8}


def norm(text: str) -> str:
    return " ".join(text.split()).casefold()


class ExpensesTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.presets: dict = {"presets": [], "error": None}
        box = QVBoxLayout(self)
        self.heading = label("", "pageTitle")
        box.addWidget(self.heading)
        top = QHBoxLayout()
        self.total_card, self.count_card = Card("Deductible expenses", accent=True), Card("Expenses")
        top.addWidget(self.total_card, 1)
        top.addWidget(self.count_card, 1)
        top.addWidget(label(INTRO, "muted"), 2)
        box.addLayout(top)

        form = QGroupBox("Add a deductible expense")
        self.form = form
        self.editing: int | None = None          # the id of the expense being edited, None when adding
        grid = QGridLayout(form)
        self.date = QDateEdit(calendarPopup=True)
        self.date.setDisplayFormat("yyyy-MM-dd")
        self.amount = QLineEdit(placeholderText="250,00")
        self.currency = QComboBox()
        self.description = QLineEdit(placeholderText="e.g. accounting fee, internet, fuel")
        self.category = QLineEdit(placeholderText="e.g. rent, Car (mixed use) (optional)")
        self.category.textChanged.connect(self.show_preset)
        self.share = QLineEdit(placeholderText="100")
        self.share.setToolTip("Percentage of the expense that is deductible")
        self.proof = ProofPicker(window)
        self.add_button = QPushButton("Add expense")
        self.add_button.clicked.connect(self.add)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setToolTip("Leaves the expense as it is stored.")
        self.cancel_button.clicked.connect(self.cancel_edit)
        for col, (title, widget) in enumerate([("Date", self.date), ("Amount", self.amount), ("Currency", self.currency),
                                               ("Description", self.description), ("Category", self.category),
                                               ("Deductible share", self.share)]):
            grid.addWidget(QLabel(title), 0, col)
            grid.addWidget(widget, 1, col)
        for col, weight in enumerate((0, 1, 0, 3, 2, 1)):
            grid.setColumnStretch(col, weight)
        grid.addWidget(QLabel("Proof"), 2, 0)
        grid.addWidget(self.proof.current_line, 2, 1, 1, 5)
        grid.addWidget(self.proof, 3, 0, 1, 4)
        grid.addLayout(hbox(self.add_button, self.cancel_button, stretch=False), 3, 4, 1, 2,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self.share_help = label("", "muted")
        grid.addWidget(self.share_help, 4, 0, 1, 6)
        self.presets_error = label("", "warn")
        grid.addWidget(self.presets_error, 5, 0, 1, 6)
        box.addWidget(form)

        self.mover = MovePanel(self)
        box.addWidget(self.mover)

        self.list_title = label("", "pageTitle")
        box.addWidget(self.list_title)
        self.table = table(["Date", "Description", "Category", "Amount", "Cur.", "Rate", "Rate of", "RON", "Deductible",
                            "Proof", ""], NUMERIC, stretch=1)
        box.addWidget(self.table, 1)
        self.total = label("")
        box.addWidget(self.total)
        self.empty = label("", "muted")
        box.addWidget(self.empty)
        box.addWidget(label(LEGEND + " Deductible = the part of the expense in RON that counts, with its share when it "
                            "is less than 100%. “Move to assets” is offered for expenses above the fixed-asset "
                            "threshold; it asks before changing anything.", "muted"))
        self.shown_year = None
        self.reset_form(str(services.today().year))

    def reset_form(self, year: str) -> None:
        today = services.today()
        self.date.setMinimumDate(QDate(2000, 1, 1))
        self.date.setMaximumDate(qdate(today))
        # today in the current year; the last day of a past year otherwise
        self.date.setDate(qdate(today) if year == str(today.year) else QDate(int(year), 12, 31))
        for w in (self.amount, self.description, self.category, self.share):
            w.clear()
        self.show_mode(None)

    def show_mode(self, row_id: int | None, stored_proof: str = "") -> None:
        """The form adds a new expense (row_id None) or edits the stored expense row_id."""
        self.editing = row_id
        editing = row_id is not None
        self.form.setTitle("Edit expense" if editing else "Add a deductible expense")
        self.add_button.setText("Save changes" if editing else "Add expense")
        self.cancel_button.setVisible(editing)
        self.proof.show_stored(editing, stored_proof)
        self.show_presets()

    def show_presets(self) -> None:
        """The help under the share, the categories offered while typing, and the share's placeholder."""
        presets = self.presets["presets"]
        if self.editing is not None:
            left_empty = "Left empty, the expense keeps the share it has."
        elif presets:
            left_empty = ("Left empty: the category's preset (" + ", ".join(f"{p['category']}: {p['display']}"
                                                                           for p in presets) + "), otherwise 100%.")
        else:
            left_empty = "Left empty: 100%."
        self.share_help.setText(SHARE_HELP + " " + left_empty)
        error = self.presets["error"]
        self.presets_error.setText(f"Deductible-share presets: {error}." if error else "")
        self.presets_error.setVisible(bool(error))
        completer = QCompleter([p["category"] for p in presets], self.category)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.category.setCompleter(completer)
        self.show_preset()

    def show_preset(self, _text: str = "") -> None:
        """While adding, the share field shows the preset of the category typed in (left empty, that is saved)."""
        found = next((p for p in self.presets["presets"]
                      if norm(p["category"]) == norm(self.category.text()) and norm(self.category.text())), None)
        self.share.setPlaceholderText(found["share"] + " (preset)" if found and self.editing is None else "100")

    def end_edit(self) -> None:
        """Back to adding: the form is filled in afresh for the year shown at the next refresh."""
        if self.editing is not None:
            self.show_mode(None)
        self.shown_year = None

    def edit(self, row_id: int) -> None:
        """Loads a stored expense into the form to change it."""
        found = services.expense_for_edit(row_id)
        if found is None:
            self.window.after_action(services.Outcome(False, error="Expense not changed: it no longer exists."))
            return
        self.mover.end()
        day = qdate(date.fromisoformat(found["date"]))
        self.date.setMinimumDate(min(QDate(2000, 1, 1), day))
        self.date.setDate(day)
        self.amount.setText(found["amount"])
        self.show_currency(found["currency"])
        for field, value in ((self.description, found["description"]), (self.category, found["category"]),
                             (self.share, found["deductible_share"])):
            field.setText(value)
            field.setCursorPosition(0)
        self.show_mode(row_id, services.proof_name("expenses", found["attachment"]) if found["attachment"] else "")
        self.window.clear_message()
        self.description.setFocus()

    def show_currency(self, code: str) -> None:
        if self.currency.findText(code) < 0:     # e.g. no longer in the rates file: shown, so it is not changed unseen
            self.currency.addItem(code)
        self.currency.setCurrentText(code)

    def cancel_edit(self) -> None:
        self.end_edit()
        self.window.clear_message()
        self.window.refresh()

    def refresh(self, view: dict) -> None:
        year, cur = view["year"], view["current"]
        self.presets = view["share_presets"]
        if year != self.shown_year:
            if self.editing is None:              # what is being edited stays in the form
                self.reset_form(year)
            self.shown_year = year
        else:
            self.show_presets()
        self.heading.setText(f"Expenses {year}")
        self.total_card.set(money(cur["expenses_deductible"]), f"RON · of {money(cur['expenses_paid'])} RON paid",
                            f"Deductible expenses {year}")
        self.count_card.set(str(cur["n_expenses"]), f"in {year}")
        chosen = self.currency.currentText() or "RON"
        self.currency.clear()
        self.currency.addItems(services.currencies())
        if self.editing is not None:
            self.show_currency(chosen)
        else:
            self.currency.setCurrentText(chosen)
        self.list_title.setText(f"Expenses {year}")
        rows = view["expenses"]
        info = view["expense_info"]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            proof = small_button("Open") if r["attachment"] else ""
            if proof:
                proof.setToolTip(services.proof_name("expenses", r["attachment"]))
                proof.clicked.connect(lambda _=False, rid=r["id"]: self.window.open_proof("expenses", rid))
            change = small_button("Edit")
            change.setToolTip("Change this expense in the form above.")
            change.clicked.connect(lambda _=False, rid=r["id"]: self.edit(rid))
            buttons = [change]
            if info[r["id"]]["movable"]:
                move = small_button("Move to assets")
                move.setToolTip("Above the fixed-asset threshold: make it a fixed asset, depreciated over its useful life")
                move.clicked.connect(lambda _=False, rid=r["id"]: self.mover.start(rid))
                buttons.append(move)
            remove = small_button("Delete", "link")
            remove.clicked.connect(lambda _=False, rid=r["id"]: self.delete(rid))
            buttons.append(remove)
            fallback = r["currency"] != "RON" and r["rate_date"] != r["date"]
            share = info[r["id"]]["share"]
            deductible = money(info[r["id"]]["deductible"]) + (f" ({share})" if share != "100%" else "")
            fill_row(self.table, i, [r["date"], r["description"], r["category"], money(r["amount"]), r["currency"],
                                     r["rate"], r["rate_date"] if r["currency"] != "RON" else "", money(r["amount_ron"]),
                                     deductible, proof, row_buttons(*buttons)], NUMERIC, warn={6} if fallback else set(),
                     tips={6: f"No rate for {r['date']}; the latest earlier rate was used"} if fallback else None)
        self.table.setVisible(True)
        self.total.setText(f"<b>Total {year}: {money(cur['expenses_paid'])} RON paid · "
                           f"{money(cur['expenses_deductible'])} RON deductible</b>" if rows else "")
        self.empty.setText("" if rows else f"No expenses for {year}.")
        self.mover.refresh()

    def add(self) -> None:
        fields = {"date": text_of(self.date.date()), "description": self.description.text(),
                  "category": self.category.text(), "amount": self.amount.text(), "currency": self.currency.currentText(),
                  "deductible_share": self.share.text()}
        if self.editing is not None:
            outcome = services.update_expense(self.editing, fields, self.proof.upload, self.proof.remove_requested())
        else:
            outcome = services.add_expense(fields, self.proof.upload)
        if outcome.ok:
            self.end_edit()
        self.window.after_action(outcome)

    def delete(self, row_id: int) -> None:
        if self.window.dialogs.confirm("Delete expense", "Delete this expense (and its proof)?"):
            outcome = services.delete("expenses", row_id)
            if outcome.ok and row_id == self.editing:
                self.end_edit()                    # the expense being edited is gone
            if outcome.ok and row_id == self.mover.moving:
                self.mover.end()
            self.window.after_action(outcome)


class MovePanel(QGroupBox):
    """Moving an expense to Assets, in place of the expense form: the asset's details, then "Show what will change…"
    asks the question (services.move_expense_question) and moves the expense only if the answer is yes."""

    def __init__(self, tab: ExpensesTab):
        super().__init__("Move an expense to Assets")
        self.tab, self.window = tab, tab.window
        self.moving: int | None = None           # the id of the expense being moved
        box = QVBoxLayout(self)
        self.summary = label("")
        self.explain = label("", "muted")
        self.reason = label("", "error")
        for w in (self.summary, self.explain, self.reason):
            box.addWidget(w)
        self.details = QWidget()
        grid = QGridLayout(self.details)
        grid.setContentsMargins(0, 0, 0, 0)
        self.description = QLineEdit()
        self.asset_class = QComboBox()
        self.asset_class.activated.connect(self.class_chosen)
        self.in_use = QDateEdit(calendarPopup=True)
        self.in_use.setDisplayFormat("yyyy-MM-dd")
        self.life = QLineEdit(placeholderText="shortest")
        self.share = QLineEdit(placeholderText="100")
        for col, (title, widget) in enumerate([("Description", self.description), ("Class", self.asset_class),
                                               ("Put into use on", self.in_use), ("Useful life (years)", self.life),
                                               ("Deductible share", self.share)]):
            grid.addWidget(QLabel(title), 0, col)
            grid.addWidget(widget, 1, col)
        for col, weight in enumerate((3, 3, 1, 1, 1)):
            grid.setColumnStretch(col, weight)
        self.ask_button = QPushButton("Show what will change…")
        self.ask_button.setToolTip("Shows what the move will do and asks before changing anything.")
        self.ask_button.clicked.connect(self.ask)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setToolTip("Leaves the expense in Expenses.")
        self.cancel_button.clicked.connect(self.cancel)
        grid.addLayout(hbox(self.ask_button, self.cancel_button), 2, 0, 1, 5)
        self.help = label("", "muted")
        grid.addWidget(self.help, 3, 0, 1, 5)
        box.addWidget(self.details)
        self.back_button = QPushButton("Back to Expenses")
        self.back_button.clicked.connect(self.cancel)
        box.addLayout(hbox(self.back_button))
        self.setVisible(False)

    def start(self, expense_id: int) -> None:
        """Opens the panel for an expense, like the browser's Move to assets page."""
        view = services.move_view(expense_id)
        if view is None:
            self.window.after_action(services.Outcome(False, error="That expense does not exist (any more)."))
            return
        self.tab.end_edit()
        self.moving = expense_id
        e, cl, form = view["expense"], view["classes"], view["form"]
        self.summary.setText(f"<b>{escape(e['description'])}</b> · {e['date']} · {money(e['amount'])} {e['currency']}"
                             + (f" = {money(e['amount_ron'])} RON" if e["currency"] != "RON" else "")
                             + f" · deductible share {e['share']}"
                             + (f" · category {escape(e['category'])}" if e["category"] else "")
                             + (" · with a proof" if e["attachment"] else ""))
        self.explain.setText(f"As an expense, {money(e['deductible'])} RON of it is deducted in {view['year']}. As a "
                             f"fixed asset it is deducted by depreciation over its useful life instead, starting the month "
                             f"after it is put into use. It keeps its date, amount, exchange rate and proof.")
        if cl["error"]:
            reason = f"It cannot be moved: {cl['error']}."
        elif not view["movable"]:
            reason = (f"It cannot be moved: {money(e['amount_ron'])} RON is not above the fixed-asset threshold of "
                      f"{money(cl['threshold'])} RON for {view['year']}, so it is not a fixed asset and stays an expense.")
        else:
            reason = ""
        self.reason.setText(reason)
        self.reason.setVisible(bool(reason))
        self.details.setVisible(not reason)
        self.back_button.setVisible(bool(reason))
        class_choices(self.asset_class, cl["classes"], form["asset_class"])
        self.description.setText(form["description"])
        self.description.setCursorPosition(0)
        bought = qdate(date.fromisoformat(e["date"]))
        self.in_use.setMinimumDate(bought)
        self.in_use.setMaximumDate(qdate(services.today()))
        self.in_use.setDate(qdate(date.fromisoformat(form["in_use_date"])))
        self.life.setText(form["useful_life_years"])
        self.share.setText(form["deductible_share"])
        threshold = threshold_text({**cl, "year": view["year"]})
        self.help.setText(MOVE_HELP + (" " + threshold if threshold else ""))
        self.tab.form.setVisible(False)
        self.setVisible(True)
        self.window.clear_message()

    def class_chosen(self, _index: int = 0) -> None:
        years = self.asset_class.currentData(Qt.ItemDataRole.UserRole + 1)
        if years:
            self.life.setText(str(years[0]))

    def fields(self) -> dict:
        return {"description": self.description.text(), "asset_class": self.asset_class.currentData() or "",
                "in_use_date": text_of(self.in_use.date()), "useful_life_years": self.life.text(),
                "deductible_share": self.share.text()}

    def ask(self) -> None:
        """Shows what will change and moves the expense only when the answer is yes."""
        question = services.move_expense_question(self.moving, self.fields())
        if not question.ok:
            if services.move_view(self.moving) is None:
                self.end()
                self.window.after_action(question)
            else:
                self.window.show_outcome(question)
            return
        self.window.clear_message()
        if not self.window.dialogs.confirm("Move to assets", question.extra["question"]):
            return                                   # nothing changed; the details stay to be changed or cancelled
        outcome = services.move_expense_to_asset(self.moving, self.fields(), confirmed=True)
        if outcome.ok:
            self.end()
            self.window.tabs.setCurrentWidget(self.window.assets)     # like the browser, which goes to Assets
            self.window.after_action(outcome)                          # (after the switch, which clears messages)
        else:
            self.window.show_outcome(outcome)

    def cancel(self) -> None:
        self.end()
        self.window.clear_message()

    def end(self) -> None:
        self.moving = None
        self.setVisible(False)
        self.tab.form.setVisible(True)

    def refresh(self) -> None:
        """An expense deleted or moved meanwhile (in the browser, say) is no longer offered for moving."""
        if self.moving is not None and services.move_view(self.moving) is None:
            self.end()
