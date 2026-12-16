"""Token drop-downs (2.4): a list of values for a token on one tab (Saving → Metadata → ☰), so
whoever runs the check picks the material instead of typing it."""

import contextlib
import datetime
import json
import os

import openpyxl
import pytest
from PyQt6.QtWidgets import QLineEdit

from balance_streamer.paths import CONFIG_DIR
from balance_streamer.widgets import ChoiceBox

TOKENS = [
    {"name": "Run", "value": "C2612"},
    {"name": "Column", "value": ""},
    {"name": "Material", "value": ""},
    {"name": "Cartridge Label", "value": ""},
]
TEMPLATE = "<Start Date> <Start Time> Flow rate <Run> C<Column> <Material> <Cartridge Label>"


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


@pytest.fixture
def tab(window):
    window.config["global_tokens"] = [dict(t) for t in TOKENS]
    window.config["global_filename_template"] = TEMPLATE
    tab = window.tab_objects[0]
    tab.refresh_tokens()
    tab.session_start_time = datetime.datetime(2026, 12, 15, 10, 0, 0)
    return tab


def test_choices_turn_a_token_into_a_drop_down(tab):
    tab.token_inputs["Material"].setText("CCF400")
    tab.set_token_choices("Material", ["CCF400", "iPP gel", "", " iPP gel "])
    box = tab.token_inputs["Material"]
    assert isinstance(box, ChoiceBox)
    assert box.choices() == ["CCF400", "iPP gel"]  # blanks and repeats dropped
    assert box.text() == "CCF400"  # the value typed before is kept
    assert isinstance(tab.token_inputs["Column"], QLineEdit)  # other tokens stay text boxes


def test_picking_from_the_list_names_the_file(tab):
    tab.set_token_choices("Column", ["1", "3"])
    tab.set_token_choices("Material", ["CCF400", "iPP gel"])
    tab.token_inputs["Column"].setCurrentText("3")
    tab.token_inputs["Material"].setCurrentText("iPP gel")
    tab.token_inputs["Cartridge Label"].setText("C2612-3-02")
    assert (
        os.path.basename(tab.next_file_path())
        == "2026-12-15 100000 Flow rate C2612 C3 iPP gel C2612-3-02.xlsx"
    )
    assert "C3 iPP gel" in tab.lbl_file_preview.text()


def test_a_value_not_in_the_list_is_kept(tab):
    tab.set_token_choices("Material", ["CCF400"])
    tab.token_inputs["Material"].setText("Old material")
    assert tab.token_inputs["Material"].text() == "Old material"
    assert tab.token_inputs["Material"].choices() == ["CCF400", "Old material"]


def test_an_empty_list_makes_it_a_text_box_again(tab):
    tab.set_token_choices("Material", ["CCF400"])
    tab.token_inputs["Material"].setText("CCF400")
    tab.set_token_choices("Material", [])
    assert isinstance(tab.token_inputs["Material"], QLineEdit)
    assert tab.token_inputs["Material"].text() == "CCF400"


def test_picking_is_a_change_to_save(tab):
    tab.set_token_choices("Material", ["CCF400", "iPP gel"])
    tab._settings_timer.stop()
    tab.token_inputs["Material"].setCurrentText("iPP gel")
    assert tab._settings_timer.isActive()


def test_lists_and_choices_survive_a_restart(window, tab):
    tab.set_token_choices("Material", ["CCF400", "iPP gel"])
    tab.token_inputs["Material"].setCurrentText("iPP gel")
    tab.save_tab_settings()
    window.save_config()
    with open(window.config_path, encoding="utf-8") as f:
        settings = json.load(f)["known_balances"][tab.tab_name]["settings"]
    assert settings["tab_token_choices"] == {"Material": ["CCF400", "iPP gel"]}

    tab.set_token_choices("Material", [])  # as a new copy of the app starts
    tab.load_tab_settings()
    assert isinstance(tab.token_inputs["Material"], ChoiceBox)
    assert tab.token_inputs["Material"].text() == "iPP gel"


def test_saved_tab_configurations_keep_the_lists(window, tab):
    tab.set_token_choices("Column", ["2", "4"])
    tab.save_tab_config(quiet=True)
    saved = next(s for s in window.config["saved_tabs"] if s["name"] == tab.tab_name)
    assert saved["settings"]["tab_token_choices"] == {"Column": ["2", "4"]}


def test_a_list_made_on_another_computer_shows_up(window, tab):
    tab.save_tab_settings()
    window.save_config()
    with open(window.config_path, encoding="utf-8") as f:
        other = json.load(f)
    other["known_balances"][tab.tab_name]["settings"]["tab_token_choices"] = {
        "Material": ["CCF400", "iPP gel"]
    }
    before = os.stat(window.config_path).st_mtime
    with open(window.config_path, "w", encoding="utf-8") as f:
        json.dump(other, f)
    os.utime(window.config_path, (before + 5, before + 5))
    window.pull_config()
    assert isinstance(tab.token_inputs["Material"], ChoiceBox)
    assert tab.token_inputs["Material"].choices() == ["CCF400", "iPP gel"]


def test_the_choice_goes_in_the_excel_file(tab, tmp_path):
    tab.ent_save_folder.setText(str(tmp_path))
    tab.set_token_choices("Material", ["CCF400", "iPP gel"])
    tab.token_inputs["Material"].setCurrentText("CCF400")
    start = datetime.datetime(2026, 12, 15, 10, 0, 0)
    tab.times_sec = [0.0, 1.0, 2.0]
    tab.times_min = [0.0, 1 / 60, 2 / 60]
    tab.weights = [10.0, 10.01, 10.02]
    tab.flow_rates = [None, 0.6, 0.6]
    tab.timestamps = [
        (start + datetime.timedelta(seconds=s)).strftime("%Y-%m-%d %H:%M:%S.000") for s in tab.times_sec
    ]
    path = tab.save_excel(auto=True)
    sheet = openpyxl.load_workbook(path)["Documentation"]
    labels = [sheet[f"A{r}"].value for r in range(1, sheet.max_row + 1)]
    assert sheet[f"B{labels.index('Material:') + 1}"].value == "CCF400"
