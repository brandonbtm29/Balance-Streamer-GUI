"""Sharing, on the other computer: the window shows another computer's balance tabs.

Pick a paired computer in the **Computer** box beside + New Tab: this computer's own balance tabs
step aside (they keep running) and that computer's tabs take their place, with the live readings,
the chart and the buttons, which act there. + New Tab and Load Tab Configuration act there too.
Settings stays this computer's own. Pick "This computer" to go back.

- ``RemoteLink``: asks the other computer for its tabs about once a second (in a thread), and
  sends commands; after a failure it tries again after 1, 2, 3, 5, 10, then every 15 s.
- ``RemoteTabView``: one of the other computer's tabs, laid out like a balance tab.
- ``RemoteView``: the Computer box and the switching.
- ``PairDialog``: pair with a computer by its 6-digit code (shown there in Settings > Sharing).
"""

import logging
import os
import platform
import threading
import time

import matplotlib.pyplot as plt
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import remote_api
from .balance_tab import PILL_STYLE
from .widgets import SectionGroup, WrapRow, readout

log = logging.getLogger("balance_streamer.remote")

POLL_SECONDS = 1.0
RETRY_SECONDS = (1, 2, 3, 5, 10, 15)
STALE_SECONDS = 10  # no answer for this long: the readings fade and a banner says so
PAIR_ITEM = "pair"


class RemoteLink(QObject):
    """The connection to one other computer. Its signals arrive on the window's thread."""

    state_ready = pyqtSignal(dict)
    failed = pyqtSignal(str, float)  # why, seconds since the last answer
    answered = pyqtSignal(str, bool, list)  # what was asked, done?, messages

    def __init__(self, host, port, token, parent=None):
        super().__init__(parent)
        self.host, self.port = host, port
        self.client = remote_api.Client(host, port, token)
        self.known = {}  # tab id -> chart fingerprint this computer has
        self._since = 0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="remote-view", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def refresh_soon(self):
        self._wake.set()

    def _known_text(self):
        return ",".join(f"{k}:{v}" for k, v in list(self.known.items()))

    def _loop(self):
        fails, last_ok = 0, time.time()
        while not self._stop.is_set():
            try:
                state = self.client.state(self._since, self._known_text())
                events = state.get("events") or []
                if events and isinstance(events[-1], list) and events[-1]:
                    self._since = int(events[-1][0])
                fails, last_ok = 0, time.time()
                if not self._stop.is_set():
                    self.state_ready.emit(state)
                wait = POLL_SECONDS
            except remote_api.RemoteError as e:
                fails += 1
                if not self._stop.is_set():
                    self.failed.emit(str(e), time.time() - last_ok)
                wait = RETRY_SECONDS[min(fails, len(RETRY_SECONDS)) - 1]
            except Exception as e:  # never let the thread die silently
                log.exception("Sharing: asking %s failed", self.host)
                fails += 1
                self.failed.emit(f"Something went wrong ({e}).", time.time() - last_ok)
                wait = RETRY_SECONDS[-1]
            self._pause(wait)

    def _pause(self, seconds):
        """Wait before asking again; stop waiting when woken, and when this computer has just
        woken from sleep (the clock jumped), so the tabs catch up at once."""
        deadline = time.monotonic() + seconds
        wall = time.time()
        while not self._stop.is_set() and time.monotonic() < deadline:
            if self._wake.wait(min(1.0, max(0.0, deadline - time.monotonic()))):
                break
            now = time.time()
            if now - wall > 5:
                break
            wall = now
        self._wake.clear()

    def send(self, command, label, **args):
        threading.Thread(
            target=self._send, args=(command, label, args), name="remote-command", daemon=True
        ).start()

    def _send(self, command, label, args):
        try:
            reply = self.client.command(command, **args)
            ok, messages = bool(reply.get("ok")), [str(m) for m in reply.get("messages") or []]
        except remote_api.RemoteError as e:
            ok, messages = False, [str(e)]
        if not self._stop.is_set():
            self.answered.emit(label, ok, messages)
        self._wake.set()  # show the result at once


def _is_address(key):
    """True for "100.88.184.123:8652" (an IP address), False for "continuous-column:8652"."""
    host = key.rsplit(":", 1)[0].strip("[]")
    return host.replace(".", "").isdigit() or ":" in host


def _set_items(combo, items, current):
    """Fill a combo box only when its items changed, so a choice being made isn't lost."""
    now = [combo.itemText(i) for i in range(combo.count())]
    if now != items:
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(items)
        combo.blockSignals(False)
    if current and combo.findText(current) >= 0:
        combo.setCurrentText(current)


class RemoteTabView(QWidget):
    """One of the other computer's balance tabs."""

    def __init__(self, view, tab_id):
        super().__init__()
        self.view = view
        self.tab_id = tab_id
        self.state = {}
        self._server_choice = None  # the brand and port last shown by the other computer
        self._stale = False

        main = QVBoxLayout(self)
        main.setSpacing(8)

        # run strip, as on a balance tab
        readings = QWidget()
        info = QHBoxLayout(readings)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(20)
        self.lbl_state = QLabel("● Connecting...")
        self.lbl_state.setStyleSheet(PILL_STYLE.format("#5f6368"))
        info.addWidget(self.lbl_state)
        self.lbl_mass_value = readout(info, "Mass", "-00000.000 mg")
        self.lbl_flow_value = readout(info, "Flow", "-0000.0000 g/min")
        self.lbl_elapsed_value = readout(info, "Elapsed", "000:00:00")

        self.run_buttons = QWidget()
        actions = QHBoxLayout(self.run_buttons)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)

        def action(text, slot, tip=None):
            btn = QPushButton(text)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(slot)
            if tip:
                btn.setToolTip(tip)
            actions.addWidget(btn)
            return btn

        self.btn_record = action("▶ Record", self.toggle_record)
        self.btn_tare = action("⚖ Tare", lambda: self.send("tab.tare", "Tare"), "Tare the balance")
        self.btn_save_excel = action(
            "📊 Save to Excel",
            lambda: self.send("tab.save_excel", "Save to Excel"),
            "Saves on the other computer, in its data folder, under the usual file name.",
        )
        self.btn_quick_save = action(
            "⚡ Quick Save",
            lambda: self.send("tab.quick_save", "Quick Save"),
            "Overwrite the last file saved there, without asking.",
        )
        self.btn_save_graph = action(
            "🖼 Save Graph PNG",
            lambda: self.send("tab.save_graph", "Save Graph PNG"),
            "Saves the chart as a PNG on the other computer, in this tab's save folder.",
        )
        self.btn_recover = action("↺ Recover Session", lambda: None)
        self.btn_recover.setEnabled(False)
        self.btn_recover.setToolTip("Recover Session works on the computer with the balance only.")
        self.btn_clear = action("🗑 Clear Data", self.clear_data)
        self._control_buttons = [
            self.btn_record,
            self.btn_tare,
            self.btn_save_excel,
            self.btn_quick_save,
            self.btn_save_graph,
            self.btn_clear,
        ]

        self.run_strip = WrapRow(readings, self.run_buttons)
        self.run_strip.setObjectName("runStrip")
        self.run_strip.setStyleSheet(
            "#runStrip { border: 1px solid palette(mid); border-radius: 8px; background: palette(base); }"
        )
        self.run_strip.grid.setContentsMargins(12, 6, 12, 6)
        main.addWidget(self.run_strip)

        self.lbl_link = QLabel("")
        self.lbl_link.setWordWrap(True)
        self.lbl_link.setStyleSheet(
            "background: #b9770e; color: white; border-radius: 6px; padding: 4px 10px;"
        )
        self.lbl_link.hide()
        main.addWidget(self.lbl_link)

        body = QHBoxLayout()
        main.addLayout(body, 1)

        panel = QFrame()
        panel.setFixedWidth(290)
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(4, 0, 4, 0)

        gb_conn = SectionGroup("Connection")
        lc = QVBoxLayout()
        gb_conn.setLayout(lc)
        lc.addWidget(QLabel("Balance Brand:"))
        self.combo_brand = QComboBox()
        lc.addWidget(self.combo_brand)
        lc.addWidget(QLabel("COM Port:"))
        port_row = QHBoxLayout()
        self.combo_com = QComboBox()
        port_row.addWidget(self.combo_com, 1)
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(lambda: self.send("tab.refresh_ports", "Refresh Ports"))
        port_row.addWidget(self.btn_refresh)
        lc.addLayout(port_row)
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.setStyleSheet("background-color: #3498db; color: white; font-weight: bold;")
        self.btn_connect.clicked.connect(self.connect_balance)
        lc.addWidget(self.btn_connect)
        self.btn_disconnect = QPushButton("Disconnect")
        self.btn_disconnect.setStyleSheet("background-color: #e74c3c; color: white;")
        self.btn_disconnect.clicked.connect(self.disconnect_balance)
        lc.addWidget(self.btn_disconnect)
        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: gray; font-weight: bold;")
        lc.addWidget(self.lbl_status)
        pl.addWidget(gb_conn)

        gb_tab = SectionGroup("This tab")
        lt = QVBoxLayout()
        gb_tab.setLayout(lt)
        self.btn_rename = QPushButton("Rename...")
        self.btn_rename.clicked.connect(self.rename)
        lt.addWidget(self.btn_rename)
        self.btn_save_config = QPushButton("Save Tab Configuration")
        self.btn_save_config.clicked.connect(lambda: self.send("tab.save_config", "Save Tab Configuration"))
        lt.addWidget(self.btn_save_config)
        self.btn_close_tab = QPushButton("✖ Close Tab")
        self.btn_close_tab.setStyleSheet("background-color: #e74c3c; color: white;")
        self.btn_close_tab.clicked.connect(self.close_tab)
        lt.addWidget(self.btn_close_tab)
        pl.addWidget(gb_tab)
        self._control_buttons += [
            self.btn_refresh,
            self.btn_connect,
            self.btn_disconnect,
            self.btn_rename,
            self.btn_save_config,
            self.btn_close_tab,
            self.combo_brand,
            self.combo_com,
        ]

        self._tips = {w: w.toolTip() for w in self._control_buttons}  # put back after watch-only

        self.lbl_saved = QLabel("")
        self.lbl_saved.setWordWrap(True)
        pl.addWidget(self.lbl_saved)
        self.lbl_where = QLabel("")
        self.lbl_where.setWordWrap(True)
        pl.addWidget(self.lbl_where)
        pl.addStretch()
        body.addWidget(panel)

        self.fig, self.ax_mass = plt.subplots()
        self.ax_flow = self.ax_mass.twinx()
        (self.line_mass,) = self.ax_mass.plot([], [], color="#1f77b4", label="Mass")
        (self.line_flow,) = self.ax_flow.plot([], [], color="#d62728", label="Flow")
        self.ax_mass.set_xlabel("Time (minutes)")
        self.ax_mass.set_ylabel("Weight (g)", color="#1f77b4")
        self.ax_flow.set_ylabel("Flow Rate (g/min)", color="#d62728")
        self.ax_mass.grid(True, alpha=0.3)
        self.fig.tight_layout()
        self.canvas = FigureCanvasQTAgg(self.fig)
        body.addWidget(self.canvas, 1)

        self.lbl_answer = QLabel("")
        self.lbl_answer.setWordWrap(True)
        main.addWidget(self.lbl_answer)

    # --- what the other computer shows --------------------------------------------------------

    def apply(self, state, computer, control):
        self.state = state
        self.lbl_state.setText(state.get("state_text", ""))
        self.lbl_state.setStyleSheet(PILL_STYLE.format(state.get("state_colour") or "#5f6368"))
        self.lbl_mass_value.setText(state.get("mass", "—"))
        self.lbl_flow_value.setText(state.get("flow", "—"))
        self.lbl_elapsed_value.setText(state.get("elapsed", "—"))
        recording = bool(state.get("recording"))
        self.btn_record.setText(state.get("record_text") or ("⏹ Stop" if recording else "▶ Record"))
        colour = "#c0392b" if recording else "#1e8449"
        self.btn_record.setStyleSheet(f"background-color: {colour}; color: white; font-weight: bold;")

        choice = (state.get("brand"), state.get("port"), tuple(state.get("ports") or ()))
        if choice != self._server_choice:  # only when it changed there: a choice being made here stays
            self._server_choice = choice
            _set_items(self.combo_brand, list(state.get("brands") or []), state.get("brand", ""))
            _set_items(self.combo_com, list(state.get("ports") or []), state.get("port", ""))
        connected = bool(state.get("connected"))
        self.btn_connect.setText("Connected" if connected else "Connect")
        self.lbl_status.setText(state.get("status", ""))
        saved = state.get("last_saved")
        readings = state.get("readings", 0)
        unsaved = " (not saved to Excel yet)" if state.get("unsaved") else ""
        self.lbl_saved.setText(f"{readings} readings{unsaved}." + (f"\nLast saved: {saved}" if saved else ""))
        self.lbl_where.setText(
            f"Showing {computer}'s tab. Record, Chart, Analysis and Saving settings are changed there."
        )

        for widget in self._control_buttons:
            widget.setEnabled(control)
        self.btn_tare.setEnabled(control and connected)
        self.btn_disconnect.setEnabled(control and connected)
        self.btn_close_tab.setEnabled(control and not recording)
        watch_only = f"{computer} allows watching only (Settings > Sharing there)."
        for widget in self._control_buttons:
            widget.setToolTip(self._tips[widget] if control else watch_only)

        plot = state.get("plot")
        if isinstance(plot, dict):
            self._draw(plot)
        self.set_stale("")

    def _draw(self, plot):
        t = plot.get("t") or []
        m = plot.get("m") or []
        f = plot.get("f") or []
        unit = plot.get("unit") or "g"
        self.line_mass.set_data(t, [float("nan") if v is None else v for v in m])
        self.line_flow.set_data(t, [float("nan") if v is None else v for v in f])
        self.ax_mass.set_title(plot.get("title") or "")
        self.ax_mass.set_ylabel(f"Weight ({unit})", color="#1f77b4")
        self.ax_flow.set_ylabel(f"Flow Rate ({unit}/min)", color="#d62728")
        for ax in (self.ax_mass, self.ax_flow):
            ax.relim()
            ax.autoscale_view()
        self.canvas.draw_idle()

    def set_stale(self, text):
        stale = bool(text)
        if stale:
            self.lbl_link.setText(text)
        self.lbl_link.setVisible(stale)
        if stale != self._stale:
            self._stale = stale
            for label in (self.lbl_mass_value, self.lbl_flow_value, self.lbl_elapsed_value):
                label.setEnabled(not stale)

    def show_answer(self, text, ok):
        self.lbl_answer.setText(text)
        self.lbl_answer.setStyleSheet(f"color: {'#2ecc71' if ok else '#e74c3c'}; font-weight: bold;")

    # --- buttons: each one is a command for the other computer ---------------------------------

    def send(self, command, label, **args):
        self.view.send(command, label, tab=self.tab_id, **args)

    def _sure(self, title, text):
        answer = QMessageBox.question(
            self,
            title,
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _name(self):
        return self.state.get("name", "this tab")

    def toggle_record(self):
        if self.state.get("recording"):
            if not self._sure("Stop recording", f"Stop recording {self._name()} on {self.view.computer}?"):
                return
        self.send("tab.record", "Record / Stop")

    def clear_data(self):
        readings = self.state.get("readings", 0)
        unsaved = " They aren't saved to Excel yet." if self.state.get("unsaved") else ""
        text = f"Clear the {readings} readings in {self._name()} on {self.view.computer}?{unsaved}"
        if self._sure("Clear Data", text):
            self.send("tab.clear", "Clear Data")

    def connect_balance(self):
        self.send(
            "tab.connect", "Connect", brand=self.combo_brand.currentText(), port=self.combo_com.currentText()
        )

    def disconnect_balance(self):
        if self._sure("Disconnect", f"Disconnect {self._name()} on {self.view.computer}?"):
            self.send("tab.disconnect", "Disconnect")

    def rename(self):
        name, ok = QInputDialog.getText(self, "Rename Tab", "New Name:", text=self._name())
        if ok and name.strip() and name.strip() != self._name():
            self.send("tab.rename", "Rename", name=name.strip())

    def close_tab(self):
        unsaved = (
            f"\n\nIts {self.state.get('readings', 0)} readings aren't saved to Excel yet."
            if self.state.get("unsaved")
            else ""
        )
        if self._sure("Close Tab", f"Close {self._name()} on {self.view.computer}?{unsaved}"):
            self.send("tab.close", "Close Tab")


class PairDialog(QDialog):
    """Pair with another computer: its Tailscale name and the code shown there."""

    def __init__(self, credentials, parent=None):
        super().__init__(parent)
        self.credentials = credentials
        self.key = None
        self.setWindowTitle("Pair another computer")
        layout = QVBoxLayout(self)
        intro = QLabel(
            "On the computer with the balances: Settings > Sharing, set Access to watch (or watch "
            "and control), press <b>Pair a computer...</b>, and type its 6-digit code here."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addWidget(QLabel("Its Tailscale name (e.g. continuous-column):"))
        self.address = QLineEdit()
        layout.addWidget(self.address)
        layout.addWidget(QLabel("Code:"))
        self.code = QLineEdit()
        self.code.setMaxLength(7)
        layout.addWidget(self.code)
        self.lbl_error = QLabel("")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setStyleSheet("color: #c0392b;")
        layout.addWidget(self.lbl_error)
        row = QHBoxLayout()
        row.addStretch()
        self.btn_pair = QPushButton("Pair")
        self.btn_pair.setDefault(True)
        self.btn_pair.clicked.connect(self.pair)
        row.addWidget(self.btn_pair)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        layout.addLayout(row)

    def pair(self):
        try:
            host, port = remote_api.split_address(self.address.text())
            client = remote_api.Client(host, port)
            token, computer = client.pair(self.code.text().replace(" ", ""), platform.node())
        except remote_api.RemoteError as e:
            self.lbl_error.setText(str(e))
            return
        self.credentials.set(host, port, token, computer)
        self.key = remote_api.address_key(host, port)
        self.accept()


class RemoteView(QObject):
    """The Computer box beside + New Tab, and showing another computer's tabs in this window."""

    def __init__(self, app, settings, app_dir):
        super().__init__(app)
        self.app = app
        self.settings = settings
        self.credentials = remote_api.Credentials(os.path.join(app_dir, remote_api.CREDENTIALS_FILE))
        self.link = None
        self.key = None  # "host:port" shown now, None = this computer
        self.computer = ""
        self.control = False
        self.views = {}  # tab id -> RemoteTabView
        self.saved_tabs = []
        self._placeholder = None

        self.box = QWidget()
        row = QHBoxLayout(self.box)
        row.setContentsMargins(0, 0, 8, 0)
        row.setSpacing(4)
        row.addWidget(QLabel("Computer:"))
        self.picker = QComboBox()
        self.picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.picker.setToolTip(
            "Show this computer's balance tabs, or another computer's (Settings > Sharing there)."
        )
        row.addWidget(self.picker)
        self.refresh_picker()
        self.picker.activated.connect(self._picked)

    @property
    def active(self):
        return self.key is not None

    # --- the Computer box --------------------------------------------------------------------

    def computers(self):
        """[(label, key, tip)] for each paired computer, one per token (several addresses may point
        to one): its Tailscale name (as typed when pairing), or its own name for an address."""
        seen, items = set(), []
        for key, item in sorted(self.credentials.servers().items(), key=lambda kv: _is_address(kv[0])):
            token = item.get("token", "")
            if not token or token in seen:
                continue
            seen.add(token)
            host = key.rsplit(":", 1)[0]
            name = item.get("computer") or host
            label = name if _is_address(key) else host
            items.append((label, key, f"{name} at {key}"))
        return items

    def refresh_picker(self):
        self.picker.blockSignals(True)
        self.picker.clear()
        self.picker.addItem("This computer", None)
        for label, key, tip in self.computers():
            self.picker.addItem(label, key)
            self.picker.setItemData(self.picker.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.picker.addItem("Pair another computer...", PAIR_ITEM)
        index = self.picker.findData(self.key) if self.key else 0
        self.picker.setCurrentIndex(max(0, index))
        self.picker.blockSignals(False)

    def _picked(self, index):
        key = self.picker.itemData(index)
        if key == PAIR_ITEM:
            dialog = PairDialog(self.credentials, self.app)
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.key:
                self.refresh_picker()
                self.show_computer(self._key_for(dialog.key))
            else:
                self.refresh_picker()
            return
        if key is None:
            self.show_own()
        elif key != self.key:
            self.show_computer(key)

    def _key_for(self, key):
        """The picker's key for a pairing (the first name of the same token)."""
        token = (self.credentials.servers().get(key) or {}).get("token")
        for _, k, _ in self.computers():
            if (self.credentials.servers().get(k) or {}).get("token") == token:
                return k
        return key

    def restore(self):
        """At start: show the computer shown last time, if it is still paired."""
        key = self.settings.get("view")
        if isinstance(key, str) and key in self.credentials.servers():
            self.show_computer(key)

    # --- switching ----------------------------------------------------------------------------

    def _local_tabs_visible(self, visible):
        tabs = self.app.tabs
        for tab in self.app.tab_objects:
            index = tabs.indexOf(tab)
            if index >= 0:
                tabs.setTabVisible(index, visible)

    def show_computer(self, key):
        self.show_own(remember=False)
        host, _, port = key.rpartition(":")
        try:
            port = int(port)
        except ValueError:
            return
        token = self.credentials.get(host, port)
        if not token:
            QMessageBox.warning(
                self.app, "Sharing", f"This computer isn't paired with {host}: pair it again."
            )
            return
        self.key = key
        self.computer = (self.credentials.servers().get(key) or {}).get("computer") or host
        self.settings.set("view", key)
        self._local_tabs_visible(False)
        self._placeholder = QLabel(f"Connecting to {self.computer}...")
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.app.tabs.addTab(self._placeholder, self.computer)
        self.app.tabs.setCurrentWidget(self._placeholder)
        self.link = RemoteLink(host, port, token, self)
        self.link.state_ready.connect(self.apply_state)
        self.link.failed.connect(self.link_failed)
        self.link.answered.connect(self.show_answer)
        self.link.start()
        self.refresh_picker()

    def show_own(self, remember=True):
        if self.link is not None:
            self.link.stop()
            self.link.deleteLater()
            self.link = None
        tabs = self.app.tabs
        for widget in list(self.views.values()) + ([self._placeholder] if self._placeholder else []):
            index = tabs.indexOf(widget)
            if index >= 0:
                tabs.removeTab(index)
            if isinstance(widget, RemoteTabView):
                plt.close(widget.fig)
            widget.deleteLater()
        self.views.clear()
        self._placeholder = None
        was_remote = self.key is not None
        self.key = None
        self.computer = ""
        self._local_tabs_visible(True)
        if remember:
            self.settings.set("view", "")
            if was_remote and self.app.tab_objects:
                tabs.setCurrentWidget(self.app.tab_objects[0])
            self.refresh_picker()

    def close(self):
        if self.link is not None:
            self.link.stop()

    # --- from the link -----------------------------------------------------------------------

    def apply_state(self, state):
        if self.link is None:
            return
        if state.get("app") != "balance_streamer":
            self.link_failed(f"{self.link.host} answered, but it isn't Balance Streamer's Sharing.", 0)
            return
        self.computer = state.get("computer") or self.computer
        self.control = state.get("access") == "control"
        self.saved_tabs = [t for t in state.get("saved_tabs") or [] if isinstance(t, dict)]
        tabs = self.app.tabs
        seen = []
        for tab_state in state.get("tabs") or []:
            tab_id = str(tab_state.get("id", ""))
            if not tab_id:
                continue
            seen.append(tab_id)
            view = self.views.get(tab_id)
            if view is None:
                view = RemoteTabView(self, tab_id)
                self.views[tab_id] = view
                tabs.addTab(view, tab_state.get("name", ""))
            view.apply(tab_state, self.computer, self.control)
            index = tabs.indexOf(view)
            if index >= 0 and tabs.tabText(index) != tab_state.get("name", ""):
                tabs.setTabText(index, tab_state.get("name", ""))
            if tab_state.get("plot_fp"):
                self.link.known[tab_id] = tab_state["plot_fp"]
        for tab_id in [t for t in self.views if t not in seen]:
            view = self.views.pop(tab_id)
            self.link.known.pop(tab_id, None)
            index = tabs.indexOf(view)
            if index >= 0:
                tabs.removeTab(index)
            plt.close(view.fig)
            view.deleteLater()
        if self._placeholder is not None:
            if self.views:
                current_is_placeholder = tabs.currentWidget() is self._placeholder
                tabs.removeTab(tabs.indexOf(self._placeholder))
                self._placeholder.deleteLater()
                self._placeholder = None
                if current_is_placeholder:
                    tabs.setCurrentWidget(next(iter(self.views.values())))
            else:
                self._placeholder.setText(f"{self.computer} has no balance tabs open. Press + New Tab.")
        self._local_tabs_visible(False)  # a tab opened here meanwhile stays out of the way too

    def link_failed(self, why, seconds):
        if seconds < STALE_SECONDS and self.views:
            return
        text = f"No answer from {self.computer or 'the other computer'} for {int(seconds)} s: {why}"
        for view in self.views.values():
            view.set_stale(text)
        if self._placeholder is not None:
            self._placeholder.setText(text)

    def show_answer(self, label, ok, messages):
        text = " ".join(messages) or (f"{label}: done." if ok else f"{label} didn't work.")
        view = self.app.tabs.currentWidget()
        targets = [view] if isinstance(view, RemoteTabView) else list(self.views.values())[:1]
        for target in targets:
            target.show_answer(f"{self.computer}: {text}", ok)
        if not targets:
            QMessageBox.information(self.app, "Sharing", f"{self.computer}: {text}")

    # --- actions -----------------------------------------------------------------------------

    def send(self, command, label, **args):
        if self.link is None:
            return
        if not self.control:
            self.show_answer(
                label, False, [f"{self.computer} allows watching only (Settings > Sharing there)."]
            )
            return
        self.link.send(command, label, **args)

    def new_tab(self):
        name, ok = QInputDialog.getText(
            self.app, "New Tab", f"Name of the new tab on {self.computer} (leave empty for the usual name):"
        )
        if ok:
            self.send("app.new_tab", "New Tab", name=name.strip())

    def open_saved_tab(self):
        names = [t.get("name", "") for t in self.saved_tabs if t.get("name")]
        if not names:
            QMessageBox.information(
                self.app, "Load Tab Configuration", f"{self.computer} has no saved tab configurations."
            )
            return
        labels = [
            f"{t.get('name')} - {t.get('brand', '')} on {t.get('port', '')} ({t.get('timestamp', '')})"
            for t in self.saved_tabs
            if t.get("name")
        ]
        label, ok = QInputDialog.getItem(
            self.app, "Load Tab Configuration", f"Open on {self.computer} as a new tab:", labels, 0, False
        )
        if ok and label in labels:
            self.send("app.load_saved", "Load Tab Configuration", name=names[labels.index(label)])

    def tab_menu(self, view):
        menu = QMenu(self.app)
        menu.addAction("Rename...", view.rename)
        menu.addAction(
            "Save Tab Configuration", lambda: view.send("tab.save_config", "Save Tab Configuration")
        )
        menu.addAction("Load Tab Configuration...", self.open_saved_tab)
        menu.addSeparator()
        menu.addAction("Close Tab", view.close_tab)
        return menu
