"""Saving (2.2): the file's folder and name, the metadata tokens and which go in the Excel file."""

import contextlib
import datetime
import os

import openpyxl
import pytest

from balance_streamer.paths import CONFIG_DIR

COLUMN_RUN_TEMPLATE = (
    "<Start Date> <Start Time> Flow rate <Run> C<Column> <Material> <Flow set> mL_min <Cartridge> <By>"
)
COLUMN_RUN_TOKENS = [
    {"name": n, "value": v}
    for n, v in (
        ("Run", "C2612"),
        ("Column", ""),
        ("Material", ""),
        ("Flow set", "0.80"),
        ("Cartridge", ""),
        ("By", ""),
    )
]


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


@pytest.fixture
def column_tab(window):
    window.config["global_tokens"] = [dict(t) for t in COLUMN_RUN_TOKENS]
    window.config["global_filename_template"] = COLUMN_RUN_TEMPLATE
    tab = window.tab_objects[0]
    tab.refresh_tokens()
    tab.toggle_template_source()
    tab.session_start_time = datetime.datetime(2026, 12, 13, 16, 0, 0)
    return tab


def _fake_readings(tab, n=5):
    start = datetime.datetime(2026, 12, 13, 16, 0, 0)
    tab.times_sec = [float(i) for i in range(n)]
    tab.times_min = [i / 60 for i in range(n)]
    tab.weights = [10.0 + 0.1 * i for i in range(n)]
    tab.flow_rates = [None] + [6.0] * (n - 1)
    tab.timestamps = [
        (start + datetime.timedelta(seconds=i)).strftime("%Y-%m-%d %H:%M:%S.000") for i in range(n)
    ]
    tab.unsaved_changes = True


def test_column_run_file_name_and_preview(column_tab):
    tab = column_tab
    tab.ent_save_folder.setText("Data/Column Runs/C2612")
    for name, value in (("Column", "1"), ("Cartridge", "C2612-1-03"), ("By", "BTM")):
        tab.token_inputs[name].setText(value)
    expected = os.path.join(
        "Data/Column Runs/C2612", "2026-12-13 160000 Flow rate C2612 C1 0.80 mL_min C2612-1-03 BTM.xlsx"
    )
    assert tab.next_file_path() == expected  # Material is empty: no double space where it would be
    assert tab.lbl_file_preview.text() == f"Next file: {os.path.normpath(expected)}"


def test_only_ticked_tokens_go_in_the_excel_file(column_tab, tmp_path):
    tab = column_tab
    tab.ent_save_folder.setText(str(tmp_path))
    tab.token_inputs["Column"].setText("2")
    tab.token_saved["Material"].setChecked(False)
    _fake_readings(tab)
    path = tab.save_excel(auto=True)
    sheet = openpyxl.load_workbook(path)["Documentation"]
    labels = [sheet[f"A{r}"].value for r in range(1, sheet.max_row + 1)]
    assert "Run:" in labels and "Column:" in labels and "Material:" not in labels
    assert sheet[f"B{labels.index('Column:') + 1}"].value == 2


def test_ticks_and_the_tabs_own_tokens_are_kept(window, column_tab):
    tab = column_tab
    tab.add_custom_token_ui("Pump", "REGLO")
    tab.token_saved["Run"].setChecked(False)
    settings = tab.token_settings()
    assert settings["tab_own_tokens"] == ["Pump"] and settings["tab_tokens_saved"]["Run"] is False

    window.add_tab("Second")
    other = window.tab_objects[-1]
    other.load_token_settings(settings)
    assert other.token_inputs["Pump"].text() == "REGLO" and not other.token_saved["Run"].isChecked()


def test_a_removed_global_token_goes_from_the_tab(window):
    window.config["global_tokens"] = [{"name": "Run", "value": ""}, {"name": "Bed length", "value": ""}]
    tab = window.tab_objects[0]
    tab.refresh_tokens()
    tab.add_custom_token_ui("Pump", "")
    window.config["global_tokens"] = [{"name": "Run", "value": ""}]
    tab.refresh_tokens()
    assert list(tab.token_inputs) == ["Run", "Pump"]
    # settings saved before 2.2 don't list the tab's own tokens: anything not global is kept
    tab.load_token_settings({"tab_tokens": {"Run": "C2612", "Old one": "x"}})
    assert tab.token_inputs["Run"].text() == "C2612" and "Old one" in tab.token_inputs


def test_insert_menu_lists_every_token(column_tab):
    tab = column_tab
    tab.chk_use_global_template.setChecked(False)
    assert tab.btn_insert_token.isEnabled()
    labels = [a.text() for a in tab.insert_token_menu.actions()]
    assert labels[:5] == ["<Tab Name>", "<Date>", "<Time>", "<Start Date>", "<Start Time>"]
    assert "<Cartridge>" in labels
    tab.ent_save_template.setText("")
    next(a for a in tab.insert_token_menu.actions() if a.text() == "<Run>").trigger()
    assert tab.ent_save_template.text() == "<Run>"
