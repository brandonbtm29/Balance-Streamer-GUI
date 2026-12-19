"""Tab settings (2.3): every setting is saved, a moment after it changes, and copies of the app
that share config.json through Syncthing keep each other's changes instead of undoing them."""

import contextlib
import json
import os
import types

import pytest

from balance_streamer.config_merge import merge
from balance_streamer.paths import CONFIG_DIR


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


# Every setting a tab keeps, each set to something other than its default.
NOT_DEFAULTS = {
    "interval": "2.5",
    "savgol_win": "9",
    "savgol_poly": "2",
    "filter_type": "Butterworth",
    "filter_param": "0.05",
    "rpm": "12",
    "rollers": "6",
    "do_auto_scale_x": False,
    "do_auto_scale_y_mass": False,
    "do_auto_scale_y_flow": False,
    "show_flow": False,
    "x_axis": "Timestamp",
    "do_auto_stop": True,
    "auto_stop_min": "7",
    "auto_stop_thresh": "0.3",
    "fit_start": "1.5",
    "fit_end": "4",
    "fit_model": "Approach to steady flow",
    "fit_custom": "a + b*t",
    "steady_tol": "3",
    "steady_min": "4",
    "density": "0.997",
    "capacity_g": "450",
    "warn_pct": "75",
    "alert_pct": "95",
    "load_alerts": False,
    "experiment_notes": "C2612 visit",
    "save_folder": "Data/Column Runs/Test",
    "use_global_template": False,
    "save_template": "<Date> test",
    "autosave_mode": "Every X Minutes",
    "autosave_min": "9",
    "save_on_pause": True,
    "xmin": "1",
    "xmax": "50",
    "ymin": "200",
    "ymax": "400",
    "flowmin": "0.1",
    "flowmax": "2",
}


def _disk(window):
    with open(window.config_path, encoding="utf-8") as f:
        return json.load(f)


def _write_disk(window, data):
    """Another computer's save, as Syncthing brings it: new content and a newer time."""
    before = os.stat(window.config_path).st_mtime
    with open(window.config_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    os.utime(window.config_path, (before + 5, before + 5))


def _settings(data, tab):
    return data["known_balances"][tab.tab_name]["settings"]


# --- every setting is kept ----------------------------------------------------------------------


def test_the_test_covers_every_setting(window):
    tab = window.tab_objects[0]
    assert set(NOT_DEFAULTS) == set(tab.settings_dict()) - set(tab.TOKEN_KEYS)


def test_every_setting_survives_a_restart(window):
    tab = window.tab_objects[0]
    tab.apply_tab_settings(NOT_DEFAULTS)
    assert {k: tab.settings_dict()[k] for k in NOT_DEFAULTS} == NOT_DEFAULTS
    tab.save_tab_settings()
    window.save_config()
    assert {k: _settings(_disk(window), tab)[k] for k in NOT_DEFAULTS} == NOT_DEFAULTS

    tab.ent_savgol_win.setText("5")  # back to defaults, then load what was saved
    tab.combo_filter.setCurrentText("Mean")
    tab.chk_show_flow.setChecked(True)
    tab.combo_xaxis.setCurrentText("Duration")
    tab.ent_fit_start.setText("0")
    tab.load_tab_settings()
    assert {k: tab.settings_dict()[k] for k in NOT_DEFAULTS} == NOT_DEFAULTS


def test_save_tab_configuration_keeps_every_setting(window):
    tab = window.tab_objects[0]
    tab.apply_tab_settings(NOT_DEFAULTS)
    tab.save_tab_config(quiet=True)
    saved = next(s for s in window.config["saved_tabs"] if s["name"] == tab.tab_name)
    assert {k: saved["settings"][k] for k in NOT_DEFAULTS} == NOT_DEFAULTS


# --- saved a moment after a change, not only when the window closes -----------------------------


def test_a_change_is_saved_without_closing_the_app(window):
    tab = window.tab_objects[0]
    tab.ent_savgol_win.setText("13")
    assert tab._settings_timer.isActive()
    tab._settings_timer.timeout.emit()
    assert _settings(_disk(window), tab)["savgol_win"] == "13"


def test_loading_and_auto_scale_are_not_changes_to_save(window):
    tab = window.tab_objects[0]
    tab._settings_timer.stop()
    tab.load_tab_settings()
    tab._show_limit(tab.ent_xmin, "3.5")
    assert not tab._settings_timer.isActive()
    tab.combo_filter.setCurrentText("EMA")
    assert tab._settings_timer.isActive()


# --- copies sharing config.json -----------------------------------------------------------------


def test_merge_keeps_both_computers_changes():
    base = {"kb": {"T": {"settings": {"savgol_win": "5", "filter_type": "Mean"}}}}
    ours = {"kb": {"T": {"settings": {"savgol_win": "5", "filter_type": "EMA"}}}}
    theirs = {"kb": {"T": {"settings": {"savgol_win": "11", "filter_type": "Mean"}}}}
    assert merge(base, ours, theirs) == {
        "kb": {"T": {"settings": {"savgol_win": "11", "filter_type": "EMA"}}}
    }


def test_merge_added_and_deleted_keys():
    assert merge({"a": 1, "b": 2}, {"a": 1}, {"a": 1, "b": 2, "c": 3}) == {"a": 1, "c": 3}
    assert merge({"b": 2}, {}, {"b": 5}) == {"b": 5}  # deleted here, changed there: kept
    assert merge({"a": 1}, {"a": 2}, {}) == {"a": 2}  # changed here, deleted there: kept


def test_merge_saved_tab_configurations_by_name():
    base = {"saved_tabs": [{"name": "A", "x": 1}, {"name": "D", "x": 4}]}
    ours = {"saved_tabs": [{"name": "A", "x": 1}, {"name": "B", "x": 2}]}  # D deleted here, B added
    theirs = {"saved_tabs": [{"name": "A", "x": 9}, {"name": "C", "x": 3}, {"name": "D", "x": 4}]}
    merged = merge(base, ours, theirs)["saved_tabs"]
    assert merged == [{"name": "A", "x": 9}, {"name": "C", "x": 3}, {"name": "B", "x": 2}]


def test_merge_keeps_this_copys_tab_order():
    merged = merge({}, {"known_balances": {"Y": {}, "X": {}}}, {"known_balances": {"X": {}, "Y": {}}})
    assert list(merged["known_balances"]) == ["Y", "X"]


def test_saving_keeps_another_computers_change(window):
    tab = window.tab_objects[0]
    tab.save_tab_settings()
    window.save_config()
    other = _disk(window)
    _settings(other, tab)["savgol_win"] = "21"  # changed on another computer
    other["saved_tabs"] = [{"name": "From NOVA", "settings": {}}]
    _write_disk(window, other)

    tab.ent_filter_param.setText("33")  # changed here
    tab.save_settings_now()
    saved = _disk(window)
    assert _settings(saved, tab)["savgol_win"] == "21"
    assert _settings(saved, tab)["filter_param"] == "33"
    assert [s["name"] for s in saved["saved_tabs"]] == ["From NOVA"]
    assert tab.ent_savgol_win.text() == "21"  # shown here, so a later save doesn't put back "5"
    tab.save_tab_settings()
    window.save_config()
    assert _settings(_disk(window), tab)["savgol_win"] == "21"


def test_another_computers_change_shows_up_without_a_save_here(window):
    tab = window.tab_objects[0]
    tab.save_tab_settings()
    window.save_config()
    other = _disk(window)
    _settings(other, tab).update(savgol_win="15", filter_type="EMA", filter_param="0.2")
    _write_disk(window, other)
    window.pull_config()
    assert (tab.ent_savgol_win.text(), tab.combo_filter.currentText(), tab.ent_filter_param.text()) == (
        "15",
        "EMA",
        "0.2",
    )
    assert not tab._settings_timer.isActive()  # showing it is not a change of this computer's


def test_a_change_waiting_here_is_not_overwritten(window):
    tab = window.tab_objects[0]
    tab.save_tab_settings()
    window.save_config()
    other = _disk(window)
    _settings(other, tab)["rpm"] = "40"
    _write_disk(window, other)
    tab.ent_savgol_win.setText("17")  # typed here a moment ago, not saved yet
    window.pull_config()
    assert tab.ent_savgol_win.text() == "17"
    assert tab.ent_rpm.text() == "40"  # the other computer's change still shows
    tab.save_settings_now()
    saved = _settings(_disk(window), tab)
    assert (saved["savgol_win"], saved["rpm"]) == ("17", "40")


def test_saving_page_follows_another_computers_tokens(window):
    page = window.settings_tab.global_widget
    for row in list(page.token_rows):
        page.remove_token_row(row)
    page.add_token_row("Run", "C2612")
    page.apply_settings()  # Save Globally: saves at once (it didn't, from inside its scroll area)
    assert _disk(window)["global_tokens"] == [{"name": "Run", "value": "C2612"}]
    other = _disk(window)
    other["global_tokens"] = [{"name": "Run", "value": "C2701"}, {"name": "Initials", "value": ""}]
    _write_disk(window, other)
    window.pull_config()
    assert page.get_tokens() == [{"name": "Run", "value": "C2701"}, {"name": "Initials", "value": ""}]


# --- the fit range, boxed on the chart ----------------------------------------------------------


def _readings(tab, minutes=10.0, step=0.5, slope=0.8):
    tab.times_min = [i * step for i in range(int(minutes / step) + 1)]
    tab.weights = [100 + slope * t for t in tab.times_min]


def _event(tab, x, button=1):
    return types.SimpleNamespace(button=button, inaxes=tab.ax_flow, xdata=x)


def test_a_box_on_the_chart_sets_the_range_and_fits(window):
    tab = window.tab_objects[0]
    _readings(tab)
    tab.btn_fit_box.setChecked(True)
    tab._fit_press(_event(tab, 2.2))
    tab._fit_motion(_event(tab, 4.0))
    assert tab.fit_span is not None  # shaded while dragging
    tab._fit_release(_event(tab, 6.1))

    assert (tab.ent_fit_start.text(), tab.ent_fit_end.text()) == ("2.5", "6")
    assert "Linear: flow 0.8000 g/min (slope)" in tab.lbl_fit_result.text()
    assert "8 readings" in tab.lbl_fit_result.text()
    assert len(tab.line_fit.get_data()[0]) == 8
    assert not tab.btn_fit_box.isChecked()  # one box per press of the button
    assert "[Linear fit, 2.50 to 6.00 min] Flow 0.8000 g/min" in tab.txt_notes.toPlainText()


def test_a_box_dragged_right_to_left_works_too(window):
    tab = window.tab_objects[0]
    _readings(tab)
    tab.btn_fit_box.setChecked(True)
    tab._fit_press(_event(tab, 9.0))
    tab._fit_release(_event(tab, 7.0))
    assert (tab.ent_fit_start.text(), tab.ent_fit_end.text()) == ("7", "9")


def test_a_box_over_too_few_readings_says_so(window):
    tab = window.tab_objects[0]
    _readings(tab)
    tab.btn_fit_box.setChecked(True)
    tab._fit_press(_event(tab, 2.1))
    tab._fit_release(_event(tab, 2.2))
    assert "Fewer than 2 readings" in tab.lbl_fit_result.text()
    assert tab.fit_span is None
    assert tab.ent_fit_start.text() == "0"  # unchanged


def test_the_box_ignores_other_buttons_and_clicks_off_the_chart(window):
    tab = window.tab_objects[0]
    _readings(tab)
    tab.btn_fit_box.setChecked(True)
    tab._fit_press(_event(tab, 2.0, button=3))
    tab._fit_press(types.SimpleNamespace(button=1, inaxes=None, xdata=None))
    assert tab._fit_x0 is None
    tab.btn_fit_box.setChecked(False)
    assert tab._fit_cids == []


def test_the_fit_is_drawn_where_the_timestamp_axis_shows_the_readings(window):
    tab = window.tab_objects[0]
    _readings(tab, minutes=4, step=1)  # 0..4 min of recording, with a 10-minute pause after 2
    start = 1_700_000_000
    import datetime

    clock = [0, 60, 120, 780, 840]
    tab.timestamps = [
        datetime.datetime.fromtimestamp(start + s).strftime("%Y-%m-%d %H:%M:%S.000") for s in clock
    ]
    tab.wall_clock_min = []
    tab.combo_xaxis.setCurrentText("Timestamp")
    tab.ent_fit_start.setText("1")
    tab.ent_fit_end.setText("4")
    tab.apply_fit()
    assert list(tab.line_fit.get_data()[0]) == pytest.approx([1, 2, 13, 14])

    tab.combo_xaxis.setCurrentText("Duration")  # drawn for the other axis: cleared
    assert len(tab.line_fit.get_data()[0]) == 0
    assert tab.fit_span is None
