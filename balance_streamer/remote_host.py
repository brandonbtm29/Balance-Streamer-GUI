"""Sharing on the computer with the balances: paired computers watch its tabs and, if allowed,
press their buttons (remote_api.py has the network side, remote_view.py the other computer's).

- ``RemoteSettings``: this computer's own Remote settings, in ``remote_settings.json`` in the app
  folder. Not in config.json: that one may be shared through Syncthing with the other computers.
- ``RemoteHost``: listens (or not) as the settings say; ``snapshot`` answers /state with what the
  tabs show, ``execute`` does /command actions on the window's own thread through the same methods
  as the buttons. A dialog those methods would show becomes a message for the other computer, so
  nothing waits for a click on a screen nobody is looking at.
- ``RemoteSettingsPage``: Settings > Remote.
"""

import collections
import contextlib
import hashlib
import json
import logging
import math
import os
import platform
import threading
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import remote_api
from .paths import DATA_DIR
from .tab_config import load_saved_config

log = logging.getLogger("balance_streamer.remote")

SETTINGS_FILE = "remote_settings.json"
EVENTS_KEPT = 200  # remote actions this computer remembers (Settings > Sharing, other computers)
MAX_PLOT_POINTS = 1500  # points per line sent to the other computer (the chart is thinned to this)
RETRY_LISTEN_MS = 15000
STATE_TIMEOUT = 5.0  # seconds a /state may wait for the window
COMMAND_TIMEOUT = 60.0  # seconds a /command may take (a long run's Excel file takes a while)

ACCESS_LABELS = {
    "off": "Off",
    "watch": "Other computers can watch",
    "control": "Other computers can watch and control",
}

# command -> what it does, in the event list and the other computer's answers
COMMANDS = {
    "tab.record": "Record / Stop",
    "tab.tare": "Tare",
    "tab.save_excel": "Save to Excel",
    "tab.quick_save": "Quick Save",
    "tab.save_graph": "Save Graph PNG",
    "tab.clear": "Clear Data",
    "tab.connect": "Connect",
    "tab.disconnect": "Disconnect",
    "tab.refresh_ports": "Refresh Ports",
    "tab.rename": "Rename",
    "tab.save_config": "Save Tab Configuration",
    "tab.close": "Close Tab",
    "app.new_tab": "New Tab",
    "app.load_saved": "Load Tab Configuration",
}


class Refused(Exception):
    """A remote command that can't be done, with the reason in plain words."""


class RemoteSettings:
    """This computer's Sharing settings: ``access`` (off/watch/control), ``port``, and on the other
    computer ``view`` (the computer it showed last)."""

    def __init__(self, app_dir):
        self.path = os.path.join(app_dir, SETTINGS_FILE)
        self.data = remote_api._read_json(self.path)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            log.exception("Couldn't save %s", self.path)

    def access(self):
        mode = self.data.get("access", "off")
        return mode if mode in remote_api.ACCESS_MODES else "off"

    def port(self):
        try:
            port = int(self.data.get("port", remote_api.DEFAULT_PORT))
        except (TypeError, ValueError):
            return remote_api.DEFAULT_PORT
        return port if 1024 <= port <= 65535 else remote_api.DEFAULT_PORT


@contextlib.contextmanager
def quiet_dialogs(sink):
    """While a remote command runs: message boxes become lines in ``sink``, questions answer Yes
    (the other computer asked first), and file or name dialogs answer Cancel."""

    def note(_parent, title, text, *args, **kwargs):
        sink.append(f"{title}: {text}" if title and title not in ("Success", "Info") else str(text))
        return QMessageBox.StandardButton.Ok

    def yes(*args, **kwargs):
        return QMessageBox.StandardButton.Yes

    patches = [
        (QMessageBox, "information", note),
        (QMessageBox, "warning", note),
        (QMessageBox, "critical", note),
        (QMessageBox, "question", yes),
        (QInputDialog, "getText", lambda *a, **k: ("", False)),
        (QFileDialog, "getSaveFileName", lambda *a, **k: ("", "")),
        (QFileDialog, "getExistingDirectory", lambda *a, **k: ""),
    ]
    saved = [(cls, name, name in cls.__dict__, cls.__dict__.get(name)) for cls, name, _ in patches]
    try:
        for cls, name, fn in patches:
            setattr(cls, name, staticmethod(fn))
        yield sink
    finally:
        for cls, name, own, original in saved:
            if own:
                setattr(cls, name, original)
            else:
                delattr(cls, name)


def _number(x, digits):
    return round(x, digits) if isinstance(x, (int, float)) and math.isfinite(x) else None


def plot_data(tab):
    """The tab's chart for another computer: minutes, mass and flow, thinned to MAX_PLOT_POINTS."""
    n = min(len(tab.times_min), len(tab.weights))
    step = max(1, math.ceil(n / MAX_PLOT_POINTS))
    idx = list(range(0, n, step))
    if n and idx[-1] != n - 1:
        idx.append(n - 1)
    flows = tab.flow_rates
    unit = tab._last_unit or getattr(tab, "current_unit", "g") or "g"
    return {
        "t": [_number(tab.times_min[i], 4) for i in idx],
        "m": [_number(tab.weights[i], 4) for i in idx],
        "f": [_number(flows[i], 5) if i < len(flows) else None for i in idx],
        "unit": unit,
        "title": tab.ax_mass.get_title(),
    }


def fingerprint(data):
    body = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def parse_known(text):
    """``"id:fp,id:fp"`` -> {id: fp}."""
    known = {}
    for part in (text or "").split(","):
        tab_id, _, fp = part.partition(":")
        if tab_id and fp:
            known[tab_id] = fp
    return known


def tab_state(tab, known_fp=""):
    """What one balance tab shows, for another computer. The chart only if it changed."""
    combo = tab.combo_com
    state = {
        "id": tab.remote_id,
        "name": tab.tab_name,
        "brand": tab.combo_brand.currentText(),
        "brands": [tab.combo_brand.itemText(i) for i in range(tab.combo_brand.count())],
        "port": combo.currentText(),
        "ports": [combo.itemText(i) for i in range(combo.count())],
        "connected": tab.is_connected(),
        "recording": bool(tab.recording),
        "state_text": tab.lbl_state.text(),
        "state_colour": tab._state_colour,
        "mass": tab.lbl_mass_value.text(),
        "flow": tab.lbl_flow_value.text(),
        "elapsed": tab.lbl_elapsed_value.text(),
        "record_text": tab.btn_record.text(),
        "status": tab.lbl_status.text(),
        "readings": len(tab.times_sec),
        "unsaved": bool(tab.unsaved_changes and tab.times_sec),
        "last_saved": os.path.basename(getattr(tab, "last_saved_filepath", None) or ""),
    }
    plot = plot_data(tab)
    fp = fingerprint(plot)
    state["plot_fp"] = fp
    if fp != known_fp:
        state["plot"] = plot
    return state


def where(path):
    """A saved file's place, shown to the other computer: relative to the data folder if it's in it."""
    try:
        rel = os.path.relpath(os.path.abspath(path), DATA_DIR)
    except ValueError:  # another drive
        return path
    return path if rel.startswith("..") else rel


class _Bridge(QObject):
    job = pyqtSignal(object)


class RemoteHost(QObject):
    """The balances' computer's side. ``app`` is the main window."""

    status_changed = pyqtSignal(str)
    watchers_changed = pyqtSignal(str)
    events_changed = pyqtSignal()

    def __init__(self, app, app_dir, settings, version=""):
        super().__init__(app)
        self.app = app
        self.settings = settings
        self.version = version
        self.computer = remote_api.clean_name(platform.node())
        self.paired = remote_api.PairedComputers(os.path.join(app_dir, remote_api.PAIRED_FILE))
        self.pairing = remote_api.Pairing()
        self.server = None
        self.status = "Off."
        self._events = collections.deque(maxlen=EVENTS_KEPT)
        self._seq = 0
        self._watchers_text = ""
        self._ticks = 0
        self._bridge = _Bridge()
        self._bridge.job.connect(self._run_job, Qt.ConnectionType.QueuedConnection)
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.apply_settings)
        self.bind_host = None  # tests listen on 127.0.0.1 instead of the Tailscale address
        self._watch_timer = QTimer(self)
        self._watch_timer.timeout.connect(self._check_watchers)
        self._watch_timer.start(2000)

    # --- settings -----------------------------------------------------------------------------

    def access(self):
        return self.settings.access()

    def set_access(self, mode):
        self.settings.set("access", mode if mode in remote_api.ACCESS_MODES else "off")
        self.apply_settings()

    def apply_settings(self):
        """Listen (or stop) as the settings say."""
        self._retry.stop()
        mode = self.access()
        if mode == "off":
            self.stop()
            self._set_status("Off: no other computer can connect.")
            return
        host = self.bind_host or remote_api.tailscale_address()
        if not host:
            self.stop()
            self._set_status(
                "Waiting for Tailscale: it isn't running on this computer. Trying again shortly."
            )
            self._retry.start(RETRY_LISTEN_MS)
            return
        if self.server and self.server.address and self.server.address[0] == host:
            self._set_status(self._listening_text(mode))
            return
        self.stop()
        server = remote_api.Server(
            self.paired,
            self.pairing,
            self.get_state,
            self.run_command,
            self.access,
            self.computer,
            event=self.note_event,
        )
        try:
            server.start(host, self.settings.port())
        except OSError as e:
            self._set_status(
                f"Couldn't listen on {host}:{self.settings.port()} ({e.strerror or e}). Trying again shortly."
            )
            self._retry.start(RETRY_LISTEN_MS)
            return
        self.server = server
        self._set_status(self._listening_text(mode))

    def _listening_text(self, mode):
        host, port = self.server.address
        what = "watch and control" if mode == "control" else "watch"
        return f"On: paired computers can {what} this computer's balance tabs at {host}:{port} (Tailscale)."

    def stop(self):
        server, self.server = self.server, None
        if server:
            server.stop()

    def close(self):
        self._retry.stop()
        self._watch_timer.stop()
        self.stop()

    def _set_status(self, text):
        self.status = text
        self.status_changed.emit(text)

    def watchers(self):
        return self.server.watchers() if self.server else []

    def _check_watchers(self):
        # Every 30 s: if Tailscale came back with another address, listen on the new one.
        self._ticks += 1
        if self._ticks % 15 == 0 and self.access() != "off" and self.bind_host is None:
            if not self.server or self.server.address[0] != remote_api.tailscale_address():
                self.apply_settings()
        names = self.watchers()
        text = f"Watching: {', '.join(names)}" if names else ""
        if text != self._watchers_text:
            self._watchers_text = text
            self.watchers_changed.emit(text)

    # --- what other computers did here ---------------------------------------------------------

    def note_event(self, text):
        self._seq += 1
        self._events.append((self._seq, f"{time.strftime('%H:%M:%S')}  {text}"))
        log.info("Sharing: %s", text)
        self.events_changed.emit()

    def events(self):
        return [line for _, line in self._events]

    def events_since(self, since):
        if since > self._seq:  # this app restarted: send them all again
            since = 0
        return [[seq, line] for seq, line in self._events if seq > since]

    # --- called from the server's threads: done on the window's thread --------------------------

    def _call(self, fn, timeout):
        job = {"fn": fn, "done": threading.Event(), "result": None, "error": None}
        self._bridge.job.emit(job)
        if not job["done"].wait(timeout):
            raise TimeoutError("timed out")
        if job["error"] is not None:
            raise job["error"]
        return job["result"]

    def _run_job(self, job):
        try:
            job["result"] = job["fn"]()
        except Exception as e:  # handed back to the server thread, which answers 503
            job["error"] = e
        finally:
            job["done"].set()

    def get_state(self, since, known):
        return self._call(lambda: self.snapshot(since, known), STATE_TIMEOUT)

    def run_command(self, who, command, args):
        return self._call(lambda: self.execute(who, command, args), COMMAND_TIMEOUT)

    # --- on the window's thread ------------------------------------------------------------------

    def snapshot(self, since=0, known=None):
        known_fp = parse_known((known or {}).get("plots", ""))
        app = self.app
        current = app.tabs.currentWidget()
        return {
            "app": "balance_streamer",
            "version": self.version,
            "computer": self.computer,
            "tabs": [tab_state(tab, known_fp.get(tab.remote_id, "")) for tab in app.tab_objects],
            "current": current.remote_id if current in app.tab_objects else "",
            "saved_tabs": [
                {k: str(cfg.get(k, "")) for k in ("name", "brand", "port", "timestamp")}
                for cfg in app.config.get("saved_tabs", [])
                if isinstance(cfg, dict)
            ],
            "events": self.events_since(since),
        }

    def execute(self, who, command, args):
        """Do one command from ``who``; returns {"ok", "messages"}."""
        label = COMMANDS.get(command)
        if label is None:
            return {
                "ok": False,
                "messages": [f"This computer's Balance Streamer can't do {command!r}: update it?"],
            }
        sink = []
        tab = None
        try:
            if command.startswith("tab."):
                tab = self._tab(args.get("tab"))
            with quiet_dialogs(sink):
                done = self._do(command, tab, args, sink)
        except Refused as e:
            return {"ok": False, "messages": [str(e)]}
        except Exception as e:  # shown on the other computer; the traceback goes to this one's log
            log.exception("Sharing: command %s from %s failed", command, who)
            return {"ok": False, "messages": [f"{label} didn't work: {e}"]}
        what = f"{label} ({tab.tab_name})" if tab is not None else label
        self.note_event(f"From {who}: {what}")
        if done:
            sink.insert(0, done)
        return {"ok": True, "messages": sink}

    def _tab(self, tab_id):
        for tab in self.app.tab_objects:
            if tab.remote_id == tab_id:
                return tab
        raise Refused(f"That tab isn't open on {self.computer} any more.")

    def _do(self, command, tab, args, sink):
        app = self.app
        if command == "tab.record":
            tab.toggle_record()
            return "Recording." if tab.recording else "Stopped recording."
        if command == "tab.tare":
            if not tab.is_connected():
                raise Refused("Connect the balance first.")
            tab.tare_balance()
            return "Tare sent to the balance."
        if command == "tab.save_excel":
            if not tab.times_sec:
                raise Refused("No readings to save yet.")
            path = tab.save_excel(remote=True)
            return f"Saved {where(path)} on {self.computer}."
        if command == "tab.quick_save":
            if not tab.times_sec:
                raise Refused("No readings to save yet.")
            path = tab.save_excel(quick_save=True)
            if not path:
                raise Refused(tab.lbl_status.text().replace("Status: ", ""))
            return f"Saved {where(path)} on {self.computer}."
        if command == "tab.save_graph":
            path = tab.save_graph(remote=True)
            return f"Saved {where(path)} on {self.computer}."
        if command == "tab.clear":
            tab.clear_data()
            return "Cleared the readings."
        if command == "tab.connect":
            brand, port = str(args.get("brand", "")), str(args.get("port", ""))
            if brand:
                if tab.combo_brand.findText(brand) < 0:
                    raise Refused(f"{brand!r} isn't a brand this version knows.")
                tab.combo_brand.setCurrentText(brand)
            if port:
                if tab.combo_com.findText(port) < 0:
                    raise Refused(f"{port} isn't on {self.computer} now: press Refresh Ports.")
                tab.combo_com.setCurrentText(port)
            tab.connect_serial()
            if not tab.is_connected():
                raise Refused(" ".join(sink) or tab.lbl_status.text().replace("Status: ", ""))
            return tab.lbl_status.text().replace("Status: ", "")
        if command == "tab.disconnect":
            tab.disconnect_serial()
            return "Disconnected."
        if command == "tab.refresh_ports":
            tab.refresh_com_ports()
            return "Ports refreshed."
        if command == "tab.rename":
            why = app.rename_tab_to(tab, str(args.get("name", "")))
            if why:
                raise Refused(why)
            return f"Renamed to {tab.tab_name}."
        if command == "tab.save_config":
            tab.save_tab_config(quiet=True)
            return "Tab configuration saved."
        if command == "tab.close":
            if tab.recording:
                raise Refused("Stop recording first.")
            app.close_tab(tab)
            return "Tab closed."
        if command == "app.new_tab":
            name = str(args.get("name", "")).strip()
            app.add_tab(name or None)
            return f"Added {app.tab_objects[-1].tab_name}."
        if command == "app.load_saved":
            name = str(args.get("name", ""))
            cfg = next((c for c in app.config.get("saved_tabs", []) if c.get("name") == name), None)
            if cfg is None:
                raise Refused(f"There's no saved configuration called {name!r} on {self.computer}.")
            tab = load_saved_config(app, cfg, reuse_current=False)
            return f"Opened {tab.tab_name}."
        raise Refused(f"{command!r} isn't handled.")


class RemoteSettingsPage(QWidget):
    """Settings > Sharing: who may watch or control this computer's tabs, pairing, the paired list."""

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        layout = QVBoxLayout(self)

        intro = QLabel(
            "<b>Sharing</b> lets your other computers show this computer's balance tabs in their own "
            "Balance Streamer (the <b>Computer</b> box beside + New Tab) and, if you allow it, press "
            "their buttons: Record, Tare, Save to Excel, + New Tab and the rest. It works over "
            "<a href='https://tailscale.com'>Tailscale</a> only (both computers need it), and only "
            "computers you pair here can connect. Files they save are saved here."
        )
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        layout.addWidget(intro)

        row = QHBoxLayout()
        row.addWidget(QLabel("Access:"))
        self.mode = QComboBox()
        for mode in remote_api.ACCESS_MODES:
            self.mode.addItem(ACCESS_LABELS[mode], mode)
        self.mode.setCurrentIndex(max(0, self.mode.findData(host.access())))
        self.mode.currentIndexChanged.connect(lambda *_: self._set_access())
        row.addWidget(self.mode, 1)
        layout.addLayout(row)

        self.lbl_status = QLabel(host.status)
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)
        host.status_changed.connect(self._status_changed)

        pair_row = QHBoxLayout()
        self.pair_btn = QPushButton("Pair a computer...")
        self.pair_btn.clicked.connect(self.start_pairing)
        pair_row.addWidget(self.pair_btn)
        self.lbl_code = QLabel("")
        font = self.lbl_code.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        self.lbl_code.setFont(font)
        pair_row.addWidget(self.lbl_code, 1)
        layout.addLayout(pair_row)
        self._code_timer = QTimer(self)
        self._code_timer.timeout.connect(self._show_code)

        layout.addWidget(QLabel("<b>Paired computers</b>"))
        self.paired = QListWidget()
        self.paired.setMaximumHeight(110)
        layout.addWidget(self.paired)
        self.unpair_btn = QPushButton("Unpair")
        self.unpair_btn.clicked.connect(self.unpair)
        layout.addWidget(self.unpair_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.lbl_watchers = QLabel("")
        layout.addWidget(self.lbl_watchers)
        host.watchers_changed.connect(
            lambda text: self.lbl_watchers.setText(text.replace("Watching:", "Connected now:"))
        )

        layout.addWidget(QLabel("<b>What other computers did here</b>"))
        self.events = QListWidget()
        layout.addWidget(self.events, 1)
        host.events_changed.connect(self.refresh_events)

        note = QLabel(
            "On Windows, the first time Sharing is on, allow Balance Streamer through the firewall "
            "(private networks are enough: Tailscale's addresses). Sharing settings and pairings are "
            "kept on this computer only."
        )
        note.setWordWrap(True)
        note.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        layout.addWidget(note)

        self.refresh_paired()
        self.refresh_events()
        self._update_buttons()

    def _set_access(self):
        self.host.set_access(self.mode.currentData())
        self._update_buttons()

    def _status_changed(self, text):
        """Follow the setting, also when it changed elsewhere (it is read again at every start)."""
        self.lbl_status.setText(text)
        index = self.mode.findData(self.host.access())
        if index >= 0 and index != self.mode.currentIndex():
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(index)
            self.mode.blockSignals(False)
        self._update_buttons()

    def _update_buttons(self):
        on = self.host.access() != "off"
        self.pair_btn.setEnabled(on)
        if not on:
            self.host.pairing.close()
            self._code_timer.stop()
            self.lbl_code.setText("")

    def start_pairing(self):
        code = self.host.pairing.open()
        self._known = {c["name"] for c in self.host.paired.list()}
        self.lbl_code.setText(f"{code[:3]} {code[3:]}")
        self._code_timer.start(1000)
        self._show_code()

    def _show_code(self):
        left = self.host.pairing.seconds_left()
        names = {c["name"] for c in self.host.paired.list()}
        if names - getattr(self, "_known", set()):
            self._code_timer.stop()
            self.lbl_code.setText("Paired.")
            self.refresh_paired()
            return
        if left <= 0:
            self._code_timer.stop()
            self.lbl_code.setText("")
            return
        code = self.host.pairing.code
        self.lbl_code.setText(f"{code[:3]} {code[3:]}   ({left // 60}:{left % 60:02d} left)")

    def refresh_paired(self):
        self.paired.clear()
        for c in self.host.paired.list():
            self.paired.addItem(f"{c['name']}   (paired {c['added']})")
            self.paired.item(self.paired.count() - 1).setData(Qt.ItemDataRole.UserRole, c["name"])

    def unpair(self):
        item = self.paired.currentItem()
        if item is None:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if self.host.paired.remove(name):
            self.host.note_event(f"Unpaired {name}.")
        self.refresh_paired()

    def refresh_events(self):
        self.events.clear()
        for line in reversed(self.host.events()[-50:]):
            self.events.addItem(line)
