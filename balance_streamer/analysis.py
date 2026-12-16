"""The Analysis section of a balance tab: fit an equation to a stretch of the run (typed in,
boxed on the chart, or found by Find steady flow), compare its flow with the Flow set token,
and keep every fit in a table that the Excel file gets as its Fits sheet. The maths is in
fitting.py; this is the part with widgets. Mixed into BalanceTab."""

import datetime
import math

from matplotlib.patches import Rectangle
from openpyxl.styles import Font
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from . import fitting
from .widgets import SectionGroup

LABEL_TOKENS = ("Cartridge Label", "Cartridge", "Sample")  # the token a fit is labelled with
SHORT_NAMES = {
    fitting.LINEAR: "Linear",
    fitting.CURVE: "Curve",
    fitting.APPROACH: "Approach",
    fitting.CUSTOM: "Custom",
}
FLAG_PERCENT = 5.0  # vs Flow set is shown in orange beyond this
# The table's columns: what's looked at most first, as the panel is narrow.
COL_LABEL, COL_FLOW, COL_DEV, COL_R2, COL_RANGE, COL_MODEL, COL_MEAN = range(7)
HINT_STYLE = "color: #95a5a6; font-size: 8pt;"
CUSTOM_TIP = (
    "Your equation for the mass in t (minutes from Fit Start). Use + − * / ^ and ( ), exp, log or ln, "
    "log10, sqrt, abs, sin, cos, tan, tanh, pi and e (2.718…). Every other name is a parameter to fit; "
    "each starts from 1. Example: m0 + Q*t + A*exp(-t/k)"
)


def _finite(x):
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


class AnalysisMixin:
    """Needs from BalanceTab: times_min, weights, flow_rates, ax_mass, ax_flow, canvas, line_fit,
    combo_xaxis, txt_notes, token_inputs, get_wall_clock_data, current_unit, app."""

    # --- building the section ------------------------------------------------------------------

    def _build_analysis(self, page, create_form_row):
        self.fits = []
        self._filling_fits = False

        gb = SectionGroup("Fit an equation")
        lay = QVBoxLayout()
        gb.setLayout(lay)
        row = QHBoxLayout()
        row.addWidget(QLabel("Equation:"))
        self.combo_fit_model = QComboBox()
        self.combo_fit_model.addItems(fitting.MODELS)
        for i, name in enumerate(fitting.MODELS):
            self.combo_fit_model.setItemData(i, fitting.MODEL_TIPS[name], Qt.ItemDataRole.ToolTipRole)
        row.addWidget(self.combo_fit_model, 1)
        lay.addLayout(row)
        self.lbl_fit_equation = QLabel("")
        self.lbl_fit_equation.setStyleSheet(HINT_STYLE)
        self.lbl_fit_equation.setWordWrap(True)
        lay.addWidget(self.lbl_fit_equation)
        self.ent_fit_custom = QLineEdit()
        self.ent_fit_custom.setPlaceholderText("m0 + Q*t + A*exp(-t/k)")
        self.ent_fit_custom.setToolTip(CUSTOM_TIP)
        lay.addWidget(self.ent_fit_custom)
        self.combo_fit_model.currentTextChanged.connect(self.fit_model_changed)

        self.ent_fit_start = create_form_row(lay, "Fit Start (min):", "0")
        self.ent_fit_end = create_form_row(lay, "Fit End (min):", "10")
        buttons = QHBoxLayout()
        self.btn_fit_box = QPushButton("📐 Box on chart")
        self.btn_fit_box.setCheckable(True)
        self.btn_fit_box.setToolTip(
            "Then drag across the chart over the readings to fit: Fit Start and End are filled in "
            "and the fit runs when you let go. Press again to cancel."
        )
        self.btn_fit_box.toggled.connect(self.toggle_fit_box)
        buttons.addWidget(self.btn_fit_box)
        self.btn_find_steady = QPushButton("🔎 Find steady flow")
        self.btn_find_steady.setToolTip(
            "Finds the longest stretch where the flow stays within the ± below for at least the "
            "time below, and fits it."
        )
        self.btn_find_steady.clicked.connect(self.find_steady_flow)
        buttons.addWidget(self.btn_find_steady)
        lay.addLayout(buttons)
        self.ent_steady_tol = create_form_row(lay, "Steady within ± (%):", "5")
        self.ent_steady_min = create_form_row(lay, "For at least (min):", "2")
        self.btn_apply_fit = QPushButton("Fit")
        self.btn_apply_fit.setStyleSheet("background-color: #e67e22; color: white;")
        self.btn_apply_fit.setToolTip("Fit the equation to the readings from Fit Start to Fit End")
        self.btn_apply_fit.clicked.connect(self.apply_fit)
        lay.addWidget(self.btn_apply_fit)
        self.lbl_fit_result = QLabel("")
        self.lbl_fit_result.setWordWrap(True)
        self.lbl_fit_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.lbl_fit_result)
        self.fit_model_changed(self.combo_fit_model.currentText())
        page.addWidget(gb)

        gb_fits = SectionGroup("Fits")
        lay2 = QVBoxLayout()
        gb_fits.setLayout(lay2)
        self.ent_density = create_form_row(lay2, "Density (g/mL):", "1.000")
        self.ent_density.setToolTip("Turns the mass flow into mL/min to compare it with the Flow set token")
        self.ent_density.textChanged.connect(self.update_flow_set_label)
        self.lbl_flow_set = QLabel("")
        self.lbl_flow_set.setStyleSheet(HINT_STYLE)
        self.lbl_flow_set.setWordWrap(True)
        lay2.addWidget(self.lbl_flow_set)
        self.tbl_fits = QTableWidget(0, 7)
        self._set_fit_headers("g")
        self.tbl_fits.verticalHeader().setVisible(False)
        self.tbl_fits.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_fits.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.tbl_fits.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_fits.setMinimumHeight(170)
        self.tbl_fits.setToolTip(
            "One row per fit; they go in the Excel file's Fits sheet. Double-click a label to change "
            "it; click a row to see its stretch on the chart."
        )
        self.tbl_fits.itemChanged.connect(self._fit_label_edited)
        self.tbl_fits.currentCellChanged.connect(self._fit_row_selected)
        lay2.addWidget(self.tbl_fits)
        row = QHBoxLayout()
        for text, tip, slot in (
            ("Remove", "Remove the selected fits", self.remove_selected_fits),
            (
                "Copy",
                "Copy the table (with each fit's parameters) to paste into Excel or Notion",
                self.copy_fits,
            ),
            ("Clear", "Remove every fit", lambda: self.clear_fits(ask=True)),
        ):
            btn = QPushButton(text)
            btn.setToolTip(tip)
            btn.clicked.connect(slot)
            row.addWidget(btn)
        lay2.addLayout(row)
        page.addWidget(gb_fits)
        self.update_flow_set_label()

    def _set_fit_headers(self, unit):
        self.tbl_fits.setHorizontalHeaderLabels(
            ["Label", f"Flow ({unit}/min)", "vs set", "R²", "Range (min)", "Equation", "Mean ± SD"]
        )

    def fit_model_changed(self, name):
        custom = name == fitting.CUSTOM
        self.ent_fit_custom.setVisible(custom)
        if custom:
            self.lbl_fit_equation.setText("m = your equation; t in minutes from Fit Start")
        else:
            self.lbl_fit_equation.setText(f"{fitting.EQUATIONS[name]}; t in minutes from Fit Start")
        self.lbl_fit_equation.setToolTip(fitting.MODEL_TIPS.get(name, ""))
        self.combo_fit_model.setToolTip(fitting.MODEL_TIPS.get(name, ""))

    # --- tokens: the label and Flow set --------------------------------------------------------

    def _token_value(self, *names):
        inputs = getattr(self, "token_inputs", {}) or {}
        wanted = [n.lower() for n in names]
        for want in wanted:
            for key, ent in inputs.items():
                if key.strip().lower() == want:
                    return ent.text().strip()
        return ""

    def _unit(self):
        return self.current_unit if getattr(self, "unit_set", False) else "g"

    def update_flow_set_label(self, *_):
        label = getattr(self, "lbl_flow_set", None)
        if label is None:
            return
        flow_set = fitting.parse_number(self._token_value("Flow set"))
        if flow_set is None:
            label.setText(
                "To compare with the set flow, fill in a Flow set token (mL/min) in Saving → Metadata."
            )
        elif self._unit() != "g":
            label.setText(f"Flow set {flow_set:g} mL/min: comparing needs the mass in g.")
        else:
            label.setText(f"Compared with Flow set {flow_set:g} mL/min (the Flow set token).")

    # --- the fit range: typed in, boxed on the chart, or found -----------------------------------

    def _x_shown(self):
        """The x of each reading as the chart shows it (Duration or Timestamp minutes)."""
        if self.combo_xaxis.currentText() == "Timestamp":
            x = list(self.get_wall_clock_data())
            if len(x) == len(self.times_min):
                return x
        return list(self.times_min)

    def toggle_fit_box(self, on):
        for cid in getattr(self, "_fit_cids", []):
            self.canvas.mpl_disconnect(cid)
        self._fit_cids = []
        self._fit_x0 = None
        if on:
            self._fit_cids = [
                self.canvas.mpl_connect("button_press_event", self._fit_press),
                self.canvas.mpl_connect("motion_notify_event", self._fit_motion),
                self.canvas.mpl_connect("button_release_event", self._fit_release),
            ]
            self.canvas.setCursor(Qt.CursorShape.CrossCursor)
            self.lbl_fit_result.setText("Drag across the chart over the readings to fit.")
        else:
            self.canvas.unsetCursor()

    def _on_chart(self, event):
        return event.inaxes in (self.ax_mass, self.ax_flow) and event.xdata is not None

    def _fit_press(self, event):
        if event.button != 1 or not self._on_chart(event):
            return
        self._fit_x0 = self._fit_x1 = event.xdata
        self._show_fit_span(event.xdata, event.xdata)

    def _fit_motion(self, event):
        if self._fit_x0 is None or not self._on_chart(event):
            return
        self._fit_x1 = event.xdata
        self._show_fit_span(self._fit_x0, self._fit_x1)

    def _fit_release(self, event):
        if self._fit_x0 is None:
            return
        if self._on_chart(event):
            self._fit_x1 = event.xdata
        start, end = sorted((self._fit_x0, self._fit_x1))
        self._fit_x0 = None
        self.btn_fit_box.setChecked(False)  # one box per press of the button
        self.fit_range_from_box(start, end)

    def fit_range_from_box(self, start, end):
        """A box drawn from start to end (in the chart's x): fill Fit Start/End, then fit."""
        inside = [i for i, x in enumerate(self._x_shown()) if start <= x <= end]
        if len(inside) < 2:
            self._show_fit_span(None, None)
            self.lbl_fit_result.setText("Fewer than 2 readings in that box: drag over more of the line.")
            return False
        self._set_fit_range(self.times_min[inside[0]], self.times_min[inside[-1]])
        return self.apply_fit() is not None

    def _set_fit_range(self, start, end):
        self.ent_fit_start.setText(f"{round(start, 3):g}")
        self.ent_fit_end.setText(f"{round(end, 3):g}")

    def _readings(self):
        """(index, minutes, mass) of every reading with a mass."""
        return [
            (i, t, w)
            for i, (t, w) in enumerate(zip(self.times_min, self.weights, strict=False))
            if w is not None
        ]

    def find_steady_flow(self):
        readings = self._readings()
        if len(readings) < 6:
            self.lbl_fit_result.setText("Not enough readings yet to look for steady flow.")
            return None
        tol = fitting.parse_number(self.ent_steady_tol.text())
        minutes = fitting.parse_number(self.ent_steady_min.text())
        tol = tol if tol and tol > 0 else 5.0
        minutes = minutes if minutes and minutes > 0 else 2.0
        found = fitting.find_steady([r[1] for r in readings], [r[2] for r in readings], tol / 100.0, minutes)
        if found is None:
            self._show_fit_span(None, None)
            self.lbl_fit_result.setText(
                f"No stretch where the flow stays within ±{tol:g}% for {minutes:g} min. "
                "Try a wider ± or a shorter time."
            )
            return None
        self._set_fit_range(*found)
        return self.apply_fit()

    # --- fitting ---------------------------------------------------------------------------------

    def apply_fit(self):
        """Fit the chosen equation from Fit Start to Fit End; the fit goes in the table and the
        notes. Returns the fit's record, or None (the reason is shown under the button)."""
        if len(self.times_min) < 2:
            self.lbl_fit_result.setText("No readings yet: record first.")
            return None
        try:
            start = float(self.ent_fit_start.text())
            end = float(self.ent_fit_end.text())
        except ValueError:
            self.lbl_fit_result.setText("Fit Start and Fit End need numbers (minutes).")
            return None
        start, end = min(start, end), max(start, end)
        inside = [r for r in self._readings() if start <= r[1] <= end]
        if len(inside) < 2:
            self.lbl_fit_result.setText("Fewer than 2 readings between Fit Start and Fit End.")
            return None
        idx = [r[0] for r in inside]
        t = [r[1] for r in inside]
        m = [r[2] for r in inside]
        model = self.combo_fit_model.currentText()
        try:
            result = fitting.fit(model, t, m, custom=self.ent_fit_custom.text())
        except fitting.FitError as e:
            self.lbl_fit_result.setText(str(e))
            return None

        x_shown = self._x_shown()  # draw where the chart shows these readings (Timestamp axis too)
        self.line_fit.set_data([x_shown[i] for i in idx], list(result.curve))
        self._show_fit_span(x_shown[idx[0]], x_shown[idx[-1]])
        flows = [self.flow_rates[i] if i < len(self.flow_rates) else None for i in idx]
        record = self._fit_record(result, fitting.flow_stats(t, m, flows), t[0], t[-1])
        self.fits.append(record)
        self._add_fit_row(record)
        self.lbl_fit_result.setText(self._fit_text(record))
        self.txt_notes.append(self._fit_note(record))
        self.unsaved_changes = True
        if self.app:
            self.app.set_unsaved_state(self.tab_name, True)
        return record

    def _fit_record(self, result, stats, start, end):
        unit = self._unit()
        flow_set = fitting.parse_number(self._token_value("Flow set"))
        density = fitting.parse_number(self.ent_density.text())
        return {
            "label": self._token_value(*LABEL_TOKENS),
            "column": self._token_value("Column"),
            "model": result.model,
            "equation": result.equation,
            "params": result.params_text(),
            "start": float(start),
            "end": float(end),
            "readings": stats["readings"],
            "flow": result.flow,
            "flow_meaning": result.flow_meaning,
            "r2": result.r2,
            "rmse": result.rmse,
            "flow_mean": stats["flow_mean"],
            "flow_sd": stats["flow_sd"],
            "flow_min": stats["flow_min"],
            "flow_max": stats["flow_max"],
            "avg_flow": stats["avg_flow"],
            "mass_change": stats["mass_change"],
            "flow_set": flow_set,
            "density": density,
            "deviation": fitting.deviation(result.flow, flow_set, density or 0, unit),
            "unit": unit,
            "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    @staticmethod
    def _fit_text(rec):
        unit = rec["unit"]
        lines = [
            f"{rec['label'] + ': ' if rec['label'] else ''}{rec['start']:.2f} to {rec['end']:.2f} min, "
            f"{rec['readings']} readings",
            f"{SHORT_NAMES[rec['model']]}: flow {rec['flow']:.4f} {unit}/min ({rec['flow_meaning']}) · "
            f"R² {rec['r2']:.4f}",
        ]
        if _finite(rec["flow_mean"]):
            lines.append(f"Smoothed flow {rec['flow_mean']:.4f} ± {rec['flow_sd']:.4f} {unit}/min")
        if rec["deviation"] is not None:
            lines.append(f"{rec['deviation']:+.1f}% vs Flow set {rec['flow_set']:g} mL/min")
        lines.append(rec["params"])
        return "\n".join(lines)

    @staticmethod
    def _fit_note(rec):
        where = f"{rec['start']:.2f} to {rec['end']:.2f} min"
        if rec["label"]:
            where += f", {rec['label']}"
        note = (
            f"\n[{rec['model']} fit, {where}] Flow {rec['flow']:.4f} {rec['unit']}/min "
            f"({rec['flow_meaning']}) | R²: {rec['r2']:.4f}"
        )
        if rec["deviation"] is not None:
            note += f" | {rec['deviation']:+.1f}% vs Flow set {rec['flow_set']:g} mL/min"
        return note

    # --- the fits table --------------------------------------------------------------------------

    def _add_fit_row(self, rec):
        self._filling_fits = True
        try:
            self._set_fit_headers(rec["unit"])
            row = self.tbl_fits.rowCount()
            self.tbl_fits.insertRow(row)
            mean = f"{rec['flow_mean']:.3f} ± {rec['flow_sd']:.3f}" if _finite(rec["flow_mean"]) else "—"
            dev = rec["deviation"]
            cells = [
                rec["label"],
                f"{rec['flow']:.4f}",
                f"{dev:+.1f}%" if dev is not None else "—",
                f"{rec['r2']:.4f}",
                f"{rec['start']:.2f}–{rec['end']:.2f}",
                SHORT_NAMES[rec["model"]],
                mean,
            ]
            tip = f"{rec['equation']}\n{rec['params']}"
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(tip)
                if col != COL_LABEL:  # only the label can be edited
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if col == COL_DEV and dev is not None and abs(dev) > FLAG_PERCENT:
                    item.setForeground(QColor("#e67e22"))
                    item.setToolTip(f"More than {FLAG_PERCENT:g}% from Flow set\n{tip}")
                self.tbl_fits.setItem(row, col, item)
            self.tbl_fits.scrollToBottom()
        finally:
            self._filling_fits = False

    def _fit_label_edited(self, item):
        if self._filling_fits or item.column() != COL_LABEL or item.row() >= len(self.fits):
            return
        self.fits[item.row()]["label"] = item.text().strip()
        self.unsaved_changes = True
        if self.app:
            self.app.set_unsaved_state(self.tab_name, True)

    def _fit_row_selected(self, row, *_):
        if 0 <= row < len(self.fits):
            self._shade_minutes(self.fits[row]["start"], self.fits[row]["end"])

    def _shade_minutes(self, start, end):
        x_shown = self._x_shown()
        inside = [i for i, t in enumerate(self.times_min) if start <= t <= end]
        if inside:
            self._show_fit_span(x_shown[inside[0]], x_shown[inside[-1]])

    def remove_selected_fits(self):
        rows = sorted({i.row() for i in self.tbl_fits.selectedIndexes()}, reverse=True)
        for row in rows:
            if row < len(self.fits):
                del self.fits[row]
            self.tbl_fits.removeRow(row)
        if rows:
            self._show_fit_span(None, None)
            self.line_fit.set_data([], [])
            self.canvas.draw_idle()

    def clear_fits(self, ask=False):
        if ask and self.fits:
            answer = QMessageBox.question(
                self, "Clear fits?", f"Remove all {len(self.fits)} fits from the table?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.fits = []
        self.tbl_fits.setRowCount(0)
        return True

    FIT_FIELDS = (
        ("Label", "label"),
        ("Column", "column"),
        ("Equation", "model"),
        ("Fitted equation", "equation"),
        ("Parameters", "params"),
        ("Start (min)", "start"),
        ("End (min)", "end"),
        ("Readings", "readings"),
        ("Flow ({unit}/min)", "flow"),
        ("Flow is", "flow_meaning"),
        ("R²", "r2"),
        ("RMSE ({unit})", "rmse"),
        ("Smoothed flow mean ({unit}/min)", "flow_mean"),
        ("Smoothed flow SD", "flow_sd"),
        ("Smoothed flow min", "flow_min"),
        ("Smoothed flow max", "flow_max"),
        ("Mass change / time ({unit}/min)", "avg_flow"),
        ("Flow set (mL/min)", "flow_set"),
        ("Density (g/mL)", "density"),
        ("vs Flow set (%)", "deviation"),
        ("Fitted at", "at"),
    )

    def _fit_rows(self):
        """Header and one row per fit, numbers as numbers (blank where there's none)."""
        unit = self.fits[0]["unit"] if self.fits else self._unit()
        header = [h.format(unit=unit) for h, _ in self.FIT_FIELDS]
        rows = []
        for rec in self.fits:
            row = []
            for _, key in self.FIT_FIELDS:
                value = rec.get(key)
                if isinstance(value, float) and not math.isfinite(value):
                    value = None
                row.append(value)
            rows.append(row)
        return header, rows

    def copy_fits(self):
        header, rows = self._fit_rows()
        lines = ["\t".join(header)]
        for row in rows:
            lines.append("\t".join("" if v is None else str(v) for v in row))
        QApplication.clipboard().setText("\n".join(lines))
        self.lbl_fit_result.setText(f"Copied {len(rows)} fits.")

    def write_fits_sheet(self, wb):
        """The Excel file's Fits sheet: every fit in the table (no sheet when there are none)."""
        if not self.fits:
            return None
        ws = wb.create_sheet("Fits")
        header, rows = self._fit_rows()
        ws.append(header)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append(row)
        formats = {"start": "0.000", "end": "0.000", "flow": "0.0000", "r2": "0.00000", "rmse": "0.0000"}
        formats.update({k: "0.0000" for k in ("flow_mean", "flow_sd", "flow_min", "flow_max", "avg_flow")})
        formats.update(deviation="+0.0;-0.0;0.0", density="0.000")
        for col, (_, key) in enumerate(self.FIT_FIELDS, start=1):
            letter = ws.cell(row=1, column=col).column_letter
            ws.column_dimensions[letter].width = 14 if key not in ("params", "equation") else 36
            if key in formats:
                for r in range(2, len(rows) + 2):
                    ws.cell(row=r, column=col).number_format = formats[key]
        ws.freeze_panes = "A2"
        return ws

    # --- drawing --------------------------------------------------------------------------------

    def _show_fit_span(self, start, end):
        """Shade the fit range on the chart (None: no shading). An artist, not a patch, so
        auto-scale doesn't stretch the axis to it."""
        span = getattr(self, "fit_span", None)
        if span is not None:
            try:
                span.remove()
            except (ValueError, NotImplementedError):
                pass
            self.fit_span = None
        if start is not None and end is not None:
            rect = Rectangle(
                (start, 0),
                end - start,
                1,
                transform=self.ax_mass.get_xaxis_transform(),
                facecolor="#f1c40f",
                edgecolor="#f39c12",
                alpha=0.2,
                zorder=0,
            )
            self.fit_span = self.ax_mass.add_artist(rect)
        self.canvas.draw_idle()

    def clear_fit_drawing(self, *_):
        self.line_fit.set_data([], [])
        self._show_fit_span(None, None)
        if hasattr(self, "lbl_fit_result"):
            self.lbl_fit_result.setText("")
