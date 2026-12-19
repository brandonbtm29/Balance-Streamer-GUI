"""Max load warnings (2.5): the levels, when they count, and what each tab shows and sends."""

import contextlib
import os

import pytest

from balance_streamer import capacity
from balance_streamer.capacity import ALERT, OK, WARN, LoadWatch, grams
from balance_streamer.paths import CONFIG_DIR
from balance_streamer.remote_host import tab_state


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    yield
    for name in ("config.json", "secrets.json"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(CONFIG_DIR, name))


# --- the levels ---------------------------------------------------------------------------------


def test_grams():
    assert grams(1.5, "kg") == 1500 and grams(250, "g") == 250 and grams(500, "mg") == 0.5
    assert grams(10, "oz") is None and grams(None, "g") is None and grams(float("nan"), "g") is None


def _feed(watch, points, capacity_g=500):
    """(seconds, grams) pairs; returns every event, with the time it came."""
    events = []
    for now, mass in points:
        _, _, new = watch.update(mass, capacity_g, 80, 90, now=now)
        events += [(now, e) for e in new]
    return events


def test_a_level_counts_once_it_has_lasted_a_few_seconds():
    watch = LoadWatch(hold_s=5)
    assert _feed(watch, [(0, 300), (1, 410), (3, 410)]) == []
    assert watch.level == OK
    assert _feed(watch, [(6, 411)]) == [(6, WARN)]
    assert watch.level == WARN and watch.percent == pytest.approx(82.2)


def test_one_wild_reading_does_not_set_it_off():
    watch = LoadWatch(hold_s=5)
    assert _feed(watch, [(0, 300), (1, 9999), (2, 301), (8, 302)]) == []
    assert watch.level == OK


def test_each_level_alerts_once_until_the_jar_is_emptied():
    watch = LoadWatch(hold_s=5)
    events = _feed(
        watch,
        [(0, 405), (5, 406), (10, 420), (20, 455), (25, 456), (60, 470), (70, 430), (80, 430)],
    )
    assert events == [(5, WARN), (25, ALERT)]  # no repeats while it stays full
    assert watch.level == WARN  # back under 90 %, but not well below 80 %: nothing new
    events = _feed(watch, [(90, 50), (95, 50), (100, 410), (105, 410)])  # emptied, then filling again
    assert events == [(105, WARN)]


def test_straight_past_the_warn_level_is_one_urgent_alert():
    watch = LoadWatch(hold_s=5)
    assert _feed(watch, [(0, 470), (5, 471)]) == [(5, ALERT)]
    assert _feed(watch, [(10, 430), (15, 430)]) == []  # the warn level was passed already


def test_no_capacity_or_no_reading_means_no_warning():
    watch = LoadWatch(hold_s=0)
    assert watch.update(480, None, now=0) == (OK, None, [])
    assert watch.update(None, 500, now=1) == (OK, None, [])


# --- in a tab -----------------------------------------------------------------------------------


@pytest.fixture
def tab(window, monkeypatch):
    tab = window.tab_objects[0]
    tab.combo_brand.setCurrentText("Lachoi")
    monkeypatch.setattr(tab, "is_connected", lambda: True)
    sent = []
    monkeypatch.setattr(window.alerts, "send", lambda *a, **k: sent.append((a, k)) or True)
    tab.sent = sent
    return tab


def _reading(tab, grams_now, at):
    tab._last_value, tab._last_unit = grams_now, "g"
    return tab.check_load(now=at)


def test_max_load_comes_from_the_brand_unless_set(tab):
    assert tab.capacity_g() == 500
    assert "500 (Lachoi)" in tab.ent_capacity.placeholderText()
    tab.combo_brand.setCurrentText("Bonvoisin")
    assert tab.capacity_g() == 5000
    tab.ent_capacity.setText("4200")
    assert tab.capacity_g() == 4200
    tab.ent_capacity.setText("")
    others = [tab.combo_brand.itemText(i) for i in range(tab.combo_brand.count())]
    others = [b for b in others if b not in capacity.CAPACITY_BY_BRAND]
    if others:  # a brand with no max load known: none until it's typed in
        tab.combo_brand.setCurrentText(others[0])
        assert tab.capacity_g() is None and tab.ent_capacity.placeholderText() == "not set"


def test_near_max_the_pill_turns_amber_then_red_and_phones_are_told(tab):
    _reading(tab, 420, 0)
    assert _reading(tab, 421, 6) == [WARN]
    tab._update_run_strip()
    assert "84% of max load" in tab.lbl_state.text() and tab._state_colour == "#b9770e"
    (title, body), kwargs = tab.sent[0]
    assert title.startswith(tab.tab_name) and "84% of its max load" in title
    assert "421.0 g of 500 g" in body and kwargs["priority"] == 3

    _reading(tab, 460, 10)
    assert _reading(tab, 461, 16) == [ALERT]
    tab._update_run_strip()
    assert tab._state_colour == "#c0392b"
    assert tab.sent[1][1]["priority"] == 5 and "now" in tab.sent[1][0][1]
    assert "92% of max load" in tab_state(tab)["state_text"]  # computers watching through Sharing see it


def test_the_tab_can_keep_its_warnings_off_the_phones(tab):
    tab.chk_load_alerts.setChecked(False)
    _reading(tab, 470, 0)
    assert _reading(tab, 470, 6) == [ALERT]
    assert tab.sent == []  # still shown in the tab
    assert "94%" in tab.lbl_status.text()


def test_levels_set_per_tab(tab):
    tab.ent_warn_pct.setText("50")
    tab.ent_alert_pct.setText("60")
    _reading(tab, 260, 0)
    assert _reading(tab, 260, 6) == [WARN]


def test_not_connected_is_not_near_max(tab, monkeypatch):
    monkeypatch.setattr(tab, "is_connected", lambda: False)
    _reading(tab, 499, 0)
    assert _reading(tab, 499, 10) == []


def test_the_cable_that_tells_this_balance_apart(window, tab):
    window.config.setdefault("known_balances", {})[tab.tab_name] = {
        "cable": {"serial_number": "FTER3RWQA", "manufacturer": "FTDI", "vid": 0x0403, "pid": 0x6001}
    }
    tab.show_cable()
    assert "FTDI FTER3RWQA" in tab.lbl_cable.text()
    del window.config["known_balances"][tab.tab_name]
    tab.show_cable()
    assert "not known yet" in tab.lbl_cable.text()
