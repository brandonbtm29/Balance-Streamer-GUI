"""The Analysis section (2.4): choosing the equation, Find steady flow, the fits table with each
fit's label and Flow set comparison, and the Fits sheet in the Excel file."""

import contextlib
import datetime
import os
import re

import numpy as np
import openpyxl
import pytest
from PyQt6.QtWidgets import QApplication

from balance_streamer import fitting
from balance_streamer.paths import CONFIG_DIR

TOKENS = [
    {"name": "Run", "value": "C2612"},
    {"name": "Column", "value": ""},
    {"name": "Flow set", "value": "0.80"},
    {"name": "Cartridge Label", "value": ""},
    {"name": "Initials", "value": ""},
]


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


@pytest.fixture
def tab(window):
    window.config["global_tokens"] = [dict(t) for t in TOKENS]
    tab = window.tab_objects[0]
    tab.refresh_tokens()
    tab.token_inputs["Column"].setText("1")
    tab.token_inputs["Cartridge Label"].setText("C2612-1-03")
    return tab


def _fill(tab, minutes, flow_at, per_minute=60, noise=0.0, seed=0):
    """Readings at ``per_minute`` a minute whose flow (g/min) at time t is flow_at(t)."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(minutes * per_minute) + 1) / per_minute
    flow = np.array([flow_at(x) for x in t])
    m = 250 + np.concatenate([[0], np.cumsum((flow[1:] + flow[:-1]) / 2 / per_minute)])
    m = m + rng.normal(0, noise, len(t)) if noise else m
    start = datetime.datetime(2026, 12, 14, 10, 0, 0)
    tab.times_sec = list(t * 60)
    tab.times_min = list(t)
    tab.weights = list(m)
    tab.flow_rates = [None] + list(flow[1:])
    tab.timestamps = [
        (start + datetime.timedelta(seconds=float(s))).strftime("%Y-%m-%d %H:%M:%S.000")
        for s in tab.times_sec
    ]
    tab.wall_clock_min = []


def _fit(tab, model, start, end, custom=""):
    tab.combo_fit_model.setCurrentText(model)
    tab.ent_fit_custom.setText(custom)
    tab.ent_fit_start.setText(str(start))
    tab.ent_fit_end.setText(str(end))
    return tab.apply_fit()


def test_a_fit_is_labelled_with_the_cartridge_and_compared_with_flow_set(tab):
    _fill(tab, 10, lambda t: 0.82)
    rec = _fit(tab, fitting.LINEAR, 1, 9)
    assert rec["label"] == "C2612-1-03" and rec["column"] == "1"
    assert rec["flow"] == pytest.approx(0.82)
    assert rec["flow_mean"] == pytest.approx(0.82)
    assert rec["deviation"] == pytest.approx(2.5)  # 0.82 against 0.80, at 1.000 g/mL
    assert tab.tbl_fits.rowCount() == 1
    cells = [tab.tbl_fits.item(0, c).text() for c in range(7)]
    assert (cells[0], cells[1], cells[2], cells[5]) == ("C2612-1-03", "0.8200", "+2.5%", "Linear")
    assert (
        "C2612-1-03" in tab.lbl_fit_result.text()
        and "+2.5% vs Flow set 0.8 mL/min" in tab.lbl_fit_result.text()
    )
    assert "[Linear fit, 1.00 to 9.00 min, C2612-1-03] Flow 0.8200 g/min" in tab.txt_notes.toPlainText()
    assert "Compared with Flow set 0.8 mL/min" in tab.lbl_flow_set.text()


def test_density_changes_the_comparison(tab):
    _fill(tab, 5, lambda t: 0.8)
    tab.ent_density.setText("0.997")
    rec = _fit(tab, fitting.LINEAR, 0, 5)
    assert rec["deviation"] == pytest.approx((0.8 / 0.997 - 0.8) / 0.8 * 100)


def test_a_big_difference_from_flow_set_stands_out(tab):
    _fill(tab, 5, lambda t: 0.7)
    _fit(tab, fitting.LINEAR, 0, 5)
    assert tab.tbl_fits.item(0, 2).text() == "-12.5%"
    assert "More than 5%" in tab.tbl_fits.item(0, 2).toolTip()


def test_without_a_flow_set_token_there_is_no_comparison(window):
    tab = window.tab_objects[0]
    _fill(tab, 5, lambda t: 0.8)
    rec = _fit(tab, fitting.LINEAR, 0, 5)
    assert rec["deviation"] is None and rec["label"] == ""
    assert tab.tbl_fits.item(0, 2).text() == "—"
    assert "fill in a Flow set token" in tab.lbl_flow_set.text()


def test_every_equation_from_the_section(tab):
    _fill(tab, 20, lambda t: 0.8 * (1 - np.exp(-t / 2.5)), per_minute=30)
    assert _fit(tab, fitting.APPROACH, 0, 20)["flow"] == pytest.approx(0.8, rel=0.01)
    assert _fit(tab, fitting.CURVE, 0, 20)["model"] == fitting.CURVE
    rec = _fit(tab, fitting.CUSTOM, 0, 20, custom="m0 + Q*(t - k*(1 - exp(-t/k)))")
    assert rec["params"].startswith("m0 = ")
    assert float(re.search(r"Q = ([-\d.e]+)", rec["params"]).group(1)) == pytest.approx(0.8, rel=0.01)
    assert [tab.tbl_fits.item(r, 5).text() for r in range(3)] == ["Approach", "Curve", "Custom"]


def test_the_custom_box_shows_only_for_a_custom_equation(tab):
    tab.combo_fit_model.setCurrentText(fitting.LINEAR)
    assert tab.ent_fit_custom.isHidden()
    assert "m = a + b·t" in tab.lbl_fit_equation.text()
    tab.combo_fit_model.setCurrentText(fitting.CUSTOM)
    assert not tab.ent_fit_custom.isHidden()


def test_a_custom_equation_that_cannot_be_read_says_why_and_adds_nothing(tab):
    _fill(tab, 5, lambda t: 0.8)
    assert _fit(tab, fitting.CUSTOM, 0, 5, custom="a + (") is None
    assert "Can't read" in tab.lbl_fit_result.text()
    assert tab.tbl_fits.rowCount() == 0 and tab.fits == []


def test_find_steady_flow_fits_the_steady_stretch(tab):
    def flow(t):
        if t < 4:
            return 0.8 * t / 4
        return 0.8 if t < 16 else 1.1

    _fill(tab, 22, flow, noise=0.001)
    tab.ent_steady_tol.setText("5")
    tab.ent_steady_min.setText("2")
    rec = tab.find_steady_flow()
    assert 3.5 <= rec["start"] <= 5.5 and 15.0 <= rec["end"] <= 16.5
    assert rec["flow"] == pytest.approx(0.8, rel=0.01)
    assert float(tab.ent_fit_start.text()) == pytest.approx(rec["start"], abs=0.001)
    assert tab.fit_span is not None


def test_find_steady_flow_says_when_there_is_none(tab):
    _fill(tab, 10, lambda t: 0.1 * t)  # the flow keeps rising
    tab.ent_steady_tol.setText("2")
    assert tab.find_steady_flow() is None
    assert "No stretch where the flow stays within ±2%" in tab.lbl_fit_result.text()
    assert tab.fits == []


def test_labels_can_be_changed_and_fits_removed(tab):
    _fill(tab, 10, lambda t: 0.8)
    for start in (0, 3, 6):
        _fit(tab, fitting.LINEAR, start, start + 3)
    tab.tbl_fits.item(1, 0).setText("C2612-1-04")
    assert tab.fits[1]["label"] == "C2612-1-04"
    tab.tbl_fits.selectRow(0)
    tab.remove_selected_fits()
    assert [f["start"] for f in tab.fits] == [3, 6]
    assert tab.tbl_fits.rowCount() == 2 and tab.tbl_fits.item(0, 0).text() == "C2612-1-04"
    assert tab.clear_fits() and tab.fits == [] and tab.tbl_fits.rowCount() == 0


def test_clicking_a_fit_shows_its_stretch(tab):
    _fill(tab, 10, lambda t: 0.8)
    _fit(tab, fitting.LINEAR, 2, 4)
    _fit(tab, fitting.LINEAR, 6, 8)
    tab.tbl_fits.setCurrentCell(0, 1)
    assert tab.fit_span.get_x() == pytest.approx(2.0)


def test_clear_data_clears_the_fits(tab):
    _fill(tab, 5, lambda t: 0.8)
    _fit(tab, fitting.LINEAR, 0, 5)
    tab.clear_data()
    assert tab.fits == [] and tab.tbl_fits.rowCount() == 0


def test_copy_puts_the_table_on_the_clipboard(tab):
    _fill(tab, 5, lambda t: 0.8)
    _fit(tab, fitting.LINEAR, 0, 5)
    tab.copy_fits()
    lines = QApplication.clipboard().text().splitlines()
    assert lines[0].startswith("Label\tColumn\tEquation")
    assert lines[1].startswith("C2612-1-03\t1\tLinear\t")


def test_the_fits_go_in_the_excel_file(tab, tmp_path):
    tab.ent_save_folder.setText(str(tmp_path))
    _fill(tab, 10, lambda t: 0.82)
    _fit(tab, fitting.LINEAR, 1, 9)
    _fit(tab, fitting.CURVE, 2, 8)
    path = tab.save_excel(auto=True)
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["Documentation", "Data", "Fits", "Chart"]
    ws = wb["Fits"]
    header = [c.value for c in ws[1]]
    assert header[:5] == ["Label", "Column", "Equation", "Fitted equation", "Parameters"]
    assert "Flow (g/min)" in header and "vs Flow set (%)" in header
    row = {h: c.value for h, c in zip(header, ws[2], strict=True)}
    assert row["Label"] == "C2612-1-03" and row["Equation"] == fitting.LINEAR
    assert row["Flow (g/min)"] == pytest.approx(0.82)
    assert row["vs Flow set (%)"] == pytest.approx(2.5)
    assert row["Start (min)"] == pytest.approx(1.0) and row["Readings"] == 481
    assert ws.max_row == 3


def test_no_fits_sheet_without_fits(tab, tmp_path):
    tab.ent_save_folder.setText(str(tmp_path))
    _fill(tab, 2, lambda t: 0.8)
    path = tab.save_excel(auto=True)
    assert "Fits" not in openpyxl.load_workbook(path).sheetnames
