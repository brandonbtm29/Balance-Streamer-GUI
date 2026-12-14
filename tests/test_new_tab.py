"""+ New Tab and Load Tab Configuration: a tab can be added or loaded even with every balance tab closed."""

import contextlib
import os

import pytest

from balance_streamer import main_window
from balance_streamer.balance_tab import BalanceTab
from balance_streamer.paths import CONFIG_DIR


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    """Closing tabs and test windows saves config.json; remove it so later tests start fresh."""
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


def _close_all(window):
    for tab in list(window.tab_objects):
        window.close_tab(tab)
    assert window.tab_objects == []


def test_new_tab_button_works_with_every_tab_closed(window):
    _close_all(window)
    corner = window.tabs.cornerWidget()
    assert corner is window.tab_corner and corner.isAncestorOf(window.btn_new_tab)
    assert corner.isAncestorOf(window.btn_open_saved_tab)
    window.btn_new_tab.click()
    assert [t.tab_name for t in window.tab_objects] == ["Balance 1"]
    assert window.tabs.currentWidget() is window.tab_objects[0]


def test_new_tab_names_leave_out_the_settings_tab(window):
    window.add_tab()
    assert [t.tab_name for t in window.tab_objects] == ["Balance 1", "Balance 2"]


def test_load_tab_configuration_with_every_tab_closed(window, monkeypatch):
    _close_all(window)
    window.config["saved_tabs"] = [{"name": "C1 Lachoi", "brand": "Lachoi", "port": "COM9", "settings": {}}]
    opened = []
    monkeypatch.setattr(BalanceTab, "load_tab_config_dialog", lambda self: opened.append(self))
    window.btn_open_saved_tab.click()
    assert len(window.tab_objects) == 1
    assert opened == [window.tab_objects[0]]  # the empty tab the configuration will fill in


def test_load_tab_configuration_uses_the_open_tab(window, monkeypatch):
    window.config["saved_tabs"] = [{"name": "C1 Lachoi", "brand": "Lachoi", "port": "COM9", "settings": {}}]
    opened = []
    monkeypatch.setattr(BalanceTab, "load_tab_config_dialog", lambda self: opened.append(self))
    window.open_saved_tab()
    assert len(window.tab_objects) == 1 and opened == [window.tab_objects[0]]


def test_load_tab_configuration_when_none_is_saved(window, monkeypatch):
    told = []
    monkeypatch.setattr(main_window.QMessageBox, "information", lambda *a: told.append(a[2]))
    window.config["saved_tabs"] = []
    window.open_saved_tab()
    assert "No saved tab configurations" in told[0]
    assert len(window.tab_objects) == 1
