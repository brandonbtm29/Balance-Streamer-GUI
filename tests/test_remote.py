"""Sharing (2.2, the code calls it remote): another computer shows this one's balance tabs and presses their buttons.

Both ends run here, on 127.0.0.1. The server answers on the window's thread, so a request to it
is made from another thread while this one keeps the window's events going (``_in_thread``).
"""

import contextlib
import datetime
import os
import socket
import threading
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from balance_streamer import remote_api
from balance_streamer.paths import CONFIG_DIR
from balance_streamer.remote_host import RemoteSettings, plot_data, quiet_dialogs
from balance_streamer.remote_view import RemoteTabView


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    """Closing test windows saves config.json; remove it so later tests start fresh."""
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _in_thread(fn, timeout=20):
    box = {}

    def run():
        try:
            box["result"] = fn()
        except Exception as e:
            box["error"] = e

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    end = time.time() + timeout
    while thread.is_alive() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    assert not thread.is_alive(), "no answer in time"
    if "error" in box:
        raise box["error"]
    return box["result"]


def _wait_for(condition, timeout=20):
    end = time.time() + timeout
    while not condition() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    return condition()


@pytest.fixture
def host(window):
    host = window.remote_host
    host.bind_host = "127.0.0.1"
    window.remote_settings.set("port", _free_port())
    host.set_access("control")
    assert host.server is not None, host.status
    yield host
    window.remote_view.show_own()
    host.close()


@pytest.fixture
def client(host):
    code = host.pairing.open()
    c = remote_api.Client("127.0.0.1", host.server.address[1])
    _in_thread(lambda: c.pair(code, "Test laptop"))
    return c


def _names(window):
    return [t.tab_name for t in window.tab_objects]


def _fake_readings(tab, n=5):
    start = datetime.datetime(2026, 12, 13, 12, 0, 0)
    tab.times_sec = [float(i) for i in range(n)]
    tab.times_min = [i / 60 for i in range(n)]
    tab.weights = [10.0 + 0.1 * i for i in range(n)]
    tab.flow_rates = [None] + [6.0] * (n - 1)
    tab.timestamps = [(start + datetime.timedelta(seconds=i)).isoformat() for i in range(n)]
    tab.unsaved_changes = True


def test_remote_is_off_until_turned_on(window):
    assert window.remote_host.access() == "off"
    window.remote_host.apply_settings()
    assert window.remote_host.server is None and window.remote_host.status.startswith("Off")


def test_settings_stay_on_this_computer(window, tmp_path):
    window.remote_settings.set("access", "watch")
    assert RemoteSettings(str(tmp_path)).access() == "watch"  # conftest points REMOTE_DIR here
    assert "remote_access" not in window.config and "access" not in window.config


def test_pairing_needs_the_right_code(host):
    host.pairing.open()
    c = remote_api.Client("127.0.0.1", host.server.address[1])
    with pytest.raises(remote_api.RemoteError) as wrong:
        _in_thread(lambda: c.pair("000000" if host.pairing.code != "000000" else "111111", "Stranger"))
    assert wrong.value.status == 403 and host.paired.list() == []
    with pytest.raises(remote_api.RemoteError) as unpaired:
        _in_thread(lambda: remote_api.Client("127.0.0.1", host.server.address[1], "x" * 43).state())
    assert unpaired.value.status == 401


def test_state_shows_every_tab_and_resends_a_chart_only_when_it_changed(window, client):
    window.add_tab("Second")
    state = _in_thread(client.state)
    assert state["app"] == "balance_streamer" and state["access"] == "control"
    assert [t["name"] for t in state["tabs"]] == ["Balance 1", "Second"]
    assert [t["id"] for t in state["tabs"]] == [t.remote_id for t in window.tab_objects]
    assert all("plot" in t for t in state["tabs"])
    known = ",".join(f"{t['id']}:{t['plot_fp']}" for t in state["tabs"])
    again = _in_thread(lambda: client.state(plots=known))
    assert not any("plot" in t for t in again["tabs"])
    _fake_readings(window.tab_objects[1])
    changed = _in_thread(lambda: client.state(plots=known))
    assert ["plot" in t for t in changed["tabs"]] == [False, True]


def test_watch_only_refuses_commands(window, host, client):
    host.set_access("watch")
    with pytest.raises(remote_api.RemoteError) as refused:
        _in_thread(lambda: client.command("app.new_tab", name="Nope"))
    assert refused.value.status == 403 and _names(window) == ["Balance 1"]
    assert _in_thread(client.state)["access"] == "watch"


def test_tab_commands_act_on_this_computer(window, host, client):
    def do(command, **args):
        return _in_thread(lambda: client.command(command, **args))

    assert do("app.new_tab", name="Remote tab")["ok"] and _names(window) == ["Balance 1", "Remote tab"]
    remote_tab = window.tab_objects[1]
    assert do("tab.rename", tab=remote_tab.remote_id, name="C1")["ok"] and remote_tab.tab_name == "C1"
    assert not do("tab.rename", tab=remote_tab.remote_id, name="Balance 1")["ok"]  # already taken
    assert do("tab.save_config", tab=remote_tab.remote_id)["ok"]
    assert "C1" in [c["name"] for c in window.config["saved_tabs"]]
    assert do("tab.close", tab=remote_tab.remote_id)["ok"] and _names(window) == ["Balance 1"]
    reply = do("app.load_saved", name="C1")
    assert reply["ok"] and _names(window) == ["Balance 1", "C1"]

    tab = window.tab_objects[0]
    assert do("tab.record", tab=tab.remote_id)["messages"] == ["Recording."] and tab.recording
    assert not do("tab.close", tab=tab.remote_id)["ok"]  # still recording
    assert do("tab.record", tab=tab.remote_id)["ok"] and not tab.recording
    tare = do("tab.tare", tab=tab.remote_id)
    assert not tare["ok"] and "Connect the balance first" in tare["messages"][0]
    gone = do("tab.record", tab="nothere")
    assert not gone["ok"] and "isn't open" in gone["messages"][0]
    assert not do("tab.explode", tab=tab.remote_id)["ok"]
    assert any("From Test laptop: Rename (C1)" in line for line in host.events())


def test_saving_from_another_computer_saves_here(window, client):
    tab = window.tab_objects[0]
    assert not _in_thread(lambda: client.command("tab.save_excel", tab=tab.remote_id))["ok"]  # no readings
    _fake_readings(tab)
    first = _in_thread(lambda: client.command("tab.save_excel", tab=tab.remote_id))
    assert first["ok"] and first["messages"][0].startswith("Saved ")
    path = tab.last_saved_filepath
    assert os.path.exists(path) and not tab.unsaved_changes
    second = _in_thread(lambda: client.command("tab.save_excel", tab=tab.remote_id))
    assert second["ok"] and tab.last_saved_filepath != path  # never overwrites
    graph = _in_thread(lambda: client.command("tab.save_graph", tab=tab.remote_id))
    assert graph["ok"] and graph["messages"][0].endswith(".png on " + window.remote_host.computer + ".")
    cleared = _in_thread(lambda: client.command("tab.clear", tab=tab.remote_id))
    assert cleared["ok"] and tab.times_sec == []


def test_dialogs_come_back_after_a_command():
    before = {name: QMessageBox.__dict__.get(name) for name in ("information", "question")}
    sink = []
    with quiet_dialogs(sink):
        QMessageBox.information(None, "Detect", "Choose the port first.")
        assert QMessageBox.question(None, "Close", "Sure?") == QMessageBox.StandardButton.Yes
    assert sink == ["Detect: Choose the port first."]
    assert {name: QMessageBox.__dict__.get(name) for name in before} == before


def test_the_chart_is_thinned_for_another_computer(tab):
    _fake_readings(tab, n=4000)
    plot = plot_data(tab)
    assert len(plot["t"]) <= 1501 and plot["t"][-1] == pytest.approx(3999 / 60, abs=1e-4)
    assert plot["f"][0] is None and plot["unit"] == "g"


def _remote_state(names, access="control"):
    return {
        "app": "balance_streamer",
        "computer": "LAB-PC",
        "access": access,
        "saved_tabs": [{"name": "C1 Lachoi", "brand": "Lachoi", "port": "COM9", "timestamp": ""}],
        "tabs": [
            {
                "id": f"id{i}",
                "name": name,
                "brand": "Lachoi",
                "brands": ["Bonvoisin", "Lachoi"],
                "port": "COM9",
                "ports": ["COM9", "COM12"],
                "connected": True,
                "recording": False,
                "state_text": "● Connected · COM9 · Lachoi",
                "state_colour": "#1f6fbf",
                "mass": "12.345 g",
                "flow": "—",
                "elapsed": "00:00:00",
                "record_text": "▶ Record",
                "status": "Status: Connected (COM9)",
                "readings": 3,
                "unsaved": True,
                "last_saved": "",
                "plot_fp": f"fp{i}",
                "plot": {
                    "t": [0, 1, 2],
                    "m": [1.0, 1.1, 1.2],
                    "f": [None, 0.1, 0.1],
                    "unit": "g",
                    "title": name,
                },
            }
            for i, name in enumerate(names)
        ],
    }


def test_the_window_shows_another_computers_tabs_in_place_of_its_own(window, monkeypatch):
    view = window.remote_view
    sent = []
    view.link = SimpleNamespace(known={}, host="lab-pc", send=lambda c, label, **a: sent.append((c, a)))
    view.key, view.computer = "lab-pc:8652", "LAB-PC"
    view._local_tabs_visible(False)
    view.apply_state(_remote_state(["C1 Lachoi", "C2 Lachoi"]))

    tabs = window.tabs
    shown = [tabs.tabText(i) for i in range(tabs.count()) if tabs.isTabVisible(i)]
    assert shown == ["Settings", "C1 Lachoi", "C2 Lachoi"]
    remote = view.views["id0"]
    assert isinstance(remote, RemoteTabView) and remote.lbl_mass_value.text() == "12.345 g"
    assert remote.btn_tare.isEnabled() and view.link.known == {"id0": "fp0", "id1": "fp1"}

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    remote.clear_data()
    remote.btn_save_excel.click()
    assert sent == [("tab.clear", {"tab": "id0"}), ("tab.save_excel", {"tab": "id0"})]

    view.apply_state(_remote_state(["C1 Lachoi"], access="watch"))  # C2 closed there; watch only
    assert list(view.views) == ["id0"] and not remote.btn_record.isEnabled()

    view.link = None  # (a stub: show_own would stop a real one)
    view.show_own()
    shown = [tabs.tabText(i) for i in range(tabs.count()) if tabs.isTabVisible(i)]
    assert shown == ["Settings", "Balance 1"] and view.views == {}


def test_another_computer_end_to_end(window, host, client):
    view = window.remote_view
    port = host.server.address[1]
    view.credentials.set("127.0.0.1", port, client.token, "LAB-PC")
    view.refresh_picker()
    assert [view.picker.itemText(i) for i in range(view.picker.count())] == [
        "This computer",
        "LAB-PC",  # an address shows the computer's own name; a Tailscale name shows itself
        "Pair another computer...",
    ]
    view.show_computer(f"127.0.0.1:{port}")
    assert _wait_for(lambda: len(view.views) == 1), "the other computer's tab never showed"
    remote = next(iter(view.views.values()))
    assert window.tabs.tabText(window.tabs.indexOf(remote)) == "Balance 1"
    assert not window.tabs.isTabVisible(window.tabs.indexOf(window.tab_objects[0]))

    view.send("app.new_tab", "New Tab", name="From afar")
    assert _wait_for(lambda: "From afar" in [v.state.get("name") for v in view.views.values()])
    assert "From afar" in _names(window)  # it was made "there" (here, in this test)
    assert _wait_for(lambda: "New Tab" in remote.lbl_answer.text() or "Added" in remote.lbl_answer.text())

    view.show_own()
    assert view.views == {} and view.settings.get("view") == ""
    assert all(window.tabs.isTabVisible(window.tabs.indexOf(t)) for t in window.tab_objects)


def test_the_computer_box_names_each_paired_computer_once(window):
    view = window.remote_view
    token = "t" * 43
    for host in ("continuous-column", "continuous-column.tail70150b.ts.net", "100.88.184.123"):
        view.credentials.set(host, 8652, token, "DESKTOP-QNC21NH")
    view.refresh_picker()
    labels = [view.picker.itemText(i) for i in range(view.picker.count())]
    assert labels == ["This computer", "continuous-column", "Pair another computer..."]
    assert view.picker.itemData(1, 3) == "DESKTOP-QNC21NH at continuous-column:8652"  # 3 = tooltip role


def test_settings_page_follows_the_setting(window):
    page = window.settings_tab.stack.widget(
        [
            window.settings_tab.sidebar.item(i).text() for i in range(window.settings_tab.sidebar.count())
        ].index("🌐 Sharing")
    )
    window.remote_host.bind_host = "127.0.0.1"
    window.remote_settings.set("port", _free_port())
    window.remote_host.set_access("watch")
    try:
        assert page.mode.currentData() == "watch" and page.pair_btn.isEnabled()
    finally:
        window.remote_host.close()
