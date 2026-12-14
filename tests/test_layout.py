"""The balance tab's layout (2.0, five sections since 2.1): run strip, section rail and the panel beside the chart."""

import contextlib
import os
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget

from balance_streamer.paths import CONFIG_DIR
from balance_streamer.sections import DEFAULT_SECTION, SECTION_KEYS, section_order
from balance_streamer.widgets import WrapRow


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    """Closing test windows saves config.json; remove it so later tests start fresh."""
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


def _rail(tab):
    items = (tab.rail_layout.itemAt(i).widget() for i in range(tab.rail_layout.count()))
    keys = {btn: key for key, btn in tab.section_buttons.items()}
    return [keys[w] for w in items if w in keys]


def test_rail_has_every_section_and_connect_opens_first(tab):
    assert _rail(tab) == SECTION_KEYS
    assert tab.current_section == DEFAULT_SECTION
    assert tab.section_buttons["connect"].isChecked()
    assert tab.lbl_panel_title.text() == "Connection and tab"


def test_clicking_the_open_section_closes_the_panel(tab):
    tab.section_buttons["connect"].click()
    assert tab.current_section is None and tab.panel.isHidden()
    assert not any(b.isChecked() for b in tab.section_buttons.values())
    tab.section_buttons["chart"].click()
    assert tab.current_section == "chart" and not tab.panel.isHidden()
    assert tab.section_stack.currentWidget() is tab._section_pages["chart"]
    assert [k for k, b in tab.section_buttons.items() if b.isChecked()] == ["chart"]
    tab.btn_close_panel.click()
    assert tab.current_section is None and tab.panel.isHidden()


def test_every_setting_is_in_its_section(tab):
    where = {
        "connect": [tab.combo_brand, tab.btn_detect, tab.combo_com, tab.btn_connect, tab.lbl_status]
        + [tab.ent_new_tab, tab.btn_save_tab, tab.btn_load_tab, tab.btn_close_tab],
        "record": [tab.ent_interval, tab.chk_auto_stop]
        + [tab.ent_savgol_win, tab.combo_filter, tab.ent_rpm, tab.btn_log_cal],
        "chart": [tab.chk_auto_x, tab.combo_xaxis, tab.btn_apply_lims],
        "analysis": [tab.ent_fit_start, tab.btn_apply_fit, tab.txt_notes],
        "saving": [tab.ent_save_folder, tab.combo_autosave, tab.btn_add_tab_token],
    }
    assert sorted(where) == sorted(SECTION_KEYS)
    for key, widgets in where.items():
        page = tab._section_pages[key]
        for widget in widgets:
            assert page.isAncestorOf(widget), (key, widget)


def test_run_strip_shows_state_and_live_readings(tab):
    tab._update_run_strip()
    assert "Not connected" in tab.lbl_state.text() and tab.lbl_mass_value.text() == "—"

    tab.serial_thread = SimpleNamespace(
        port="COM5", isRunning=lambda: True, stop=lambda: None, wait=lambda: True
    )
    tab.on_data_received(1.2345, "g", 0.0)  # not recording: shown, not kept
    tab._update_run_strip()
    assert tab.lbl_state.text() == "● Connected · COM5 · Bonvoisin"
    assert tab.lbl_mass_value.text() == "1.234 g" and tab.times_sec == []

    tab.recording = True
    tab.times_sec, tab.flow_rates = [3725.0], [0.25]
    tab._update_run_strip()
    assert tab.lbl_state.text().startswith("● Recording · COM5")
    assert tab.lbl_flow_value.text() == "0.2500 g/min"
    assert tab.lbl_elapsed_value.text() == "01:02:05"
    tab.recording, tab.times_sec, tab.flow_rates = False, [], []
    tab.serial_thread = None


def test_record_button_says_what_it_does(tab):
    assert tab.btn_record.text() == "▶ Record"
    tab.toggle_record()
    assert tab.btn_record.text() == "⏹ Stop"
    tab.times_sec.append(1.0)
    tab.toggle_record()
    assert tab.btn_record.text() == "▶ Resume"
    tab.times_sec.clear()


def test_every_action_is_a_button_with_its_icon(tab, monkeypatch):
    layout = tab.run_buttons.layout()
    texts = [layout.itemAt(i).widget().text() for i in range(layout.count())]
    assert texts == [
        "▶ Record",
        "⚖ Tare",
        "📊 Save to Excel",
        "⚡ Quick Save",
        "🖼 Save Graph PNG",
        "↺ Recover Session",
        "🗑 Clear Data",
    ]
    called = []
    monkeypatch.setattr(tab, "request_clear_data", lambda: called.append("clear"))
    monkeypatch.setattr(tab, "prompt_session_recovery", lambda: called.append("recover"))
    monkeypatch.setattr(tab, "save_graph", lambda: called.append("graph"))
    monkeypatch.setattr(tab, "save_excel", lambda quick_save=False: called.append(("excel", quick_save)))
    for btn in (tab.btn_clear, tab.btn_recover, tab.btn_save_graph, tab.btn_quick_save):
        btn.click()
    assert called == ["clear", "recover", "graph", ("excel", True)]


def test_buttons_fill_the_row_and_move_down_when_narrow():
    first = QPushButton("State and readings " * 3)
    second = QWidget()
    row_layout = QHBoxLayout(second)
    for i in range(7):
        row_layout.addWidget(QPushButton(f"Button {i}"))
    row = WrapRow(first, second)
    row.show()
    try:
        row.resize(row.side_by_side_width() + 200, 80)
        QApplication.processEvents()
        assert row.one_row and row.grid.getItemPosition(row.grid.indexOf(second))[:2] == (0, 1)
        assert second.width() > second.minimumSizeHint().width()  # the extra width went to the buttons

        row.resize(row.side_by_side_width() - 1, 80)
        QApplication.processEvents()
        assert not row.one_row and row.grid.getItemPosition(row.grid.indexOf(second))[:2] == (1, 0)
        assert row.minimumWidth() < row.side_by_side_width()  # the window can still be made narrow
    finally:
        row.close()


def test_run_strip_wraps_by_its_width_and_never_holds_the_window_wide(window):
    """Font sizes differ between computers (and CI), so this checks the rule, not a pixel width."""
    window.resize(1900, 1000)
    window.show()
    for _ in range(5):  # the strip's own layout settles a few events after the window's
        QApplication.processEvents()
    strip = window.tab_objects[0].run_strip
    assert strip.one_row == (strip.width() >= strip.side_by_side_width())
    assert strip.minimumWidth() < strip.side_by_side_width()


def test_tab_bar_menu_and_double_click(window, monkeypatch):
    tab = window.tab_objects[0]
    texts = [a.text() for a in window.tab_menu(tab).actions() if a.text()]
    assert texts == ["Rename...", "Save Tab Configuration", "Load Tab Configuration...", "Close Tab"]
    renamed = []
    monkeypatch.setattr(window, "rename_tab", lambda: renamed.append(window.tabs.currentWidget()))
    window.tabs.setCurrentWidget(window.settings_tab)
    window._rename_tab_at(window.tabs.indexOf(tab))
    assert renamed == [tab]
    window._rename_tab_at(window.tabs.indexOf(window.settings_tab))  # the Settings tab can't be renamed
    assert renamed == [tab]


def test_section_order_keeps_every_section():
    assert section_order({}) == SECTION_KEYS
    assert section_order({"section_order": ["saving", "bogus", "saving", "chart"]})[:2] == ["saving", "chart"]
    assert sorted(section_order({"section_order": ["saving"]})) == sorted(SECTION_KEYS)
    assert section_order({"section_order": "saving"}) == SECTION_KEYS
    # an order saved by 2.0, which had Flow, Notes and Tab as sections of their own
    old = ["notes", "saving", "flow", "tab", "chart", "record", "analysis", "connect"]
    assert section_order({"section_order": old}) == ["analysis", "saving", "record", "connect", "chart"]


def test_a_section_saved_by_2_0_opens_where_it_went(tab):
    for old, new in (("tab", "connect"), ("flow", "record"), ("notes", "analysis")):
        tab.restore_layout({"section": old})
        assert tab.current_section == new and tab.section_buttons[new].isChecked()


def test_open_section_is_restored_and_closed_counts(tab):
    tab.open_section("saving")
    assert tab.layout_state()["section"] == "saving"
    tab.open_section(None)
    state = tab.layout_state()
    assert state["section"] == ""
    tab.open_section("chart")
    tab.restore_layout(state)
    assert tab.current_section is None and tab.panel.isHidden()
    tab.restore_layout({"section": "analysis"})
    assert tab.current_section == "analysis"
    tab.restore_layout({})  # an older layout without it: unchanged
    assert tab.current_section == "analysis"


@pytest.mark.parametrize("old_sizes", [[380, 1000, 380], [0, 1000, 380]])
def test_dividers_saved_by_1_8_leave_the_panel_and_chart_usable(tab, old_sizes):
    """1.8 saved a three-column divider (left column, chart, right column); 2.0's has two parts."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QSplitter, QWidget

    old = QSplitter(Qt.Orientation.Horizontal)
    for _ in old_sizes:
        old.addWidget(QWidget())
    old.resize(sum(old_sizes) + 20, 600)
    old.setSizes(old_sizes)
    tab.restore_layout({"splitter_state": old.saveState().toHex().data().decode()})
    assert not tab.splitter.childrenCollapsible()
    assert tab.current_section == DEFAULT_SECTION
    panel, chart = tab.splitter.sizes()
    assert panel >= tab.panel.minimumWidth()
    assert chart > 0
