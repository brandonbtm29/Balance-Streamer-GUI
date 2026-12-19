"""The main window: one Settings tab plus a tab per balance."""

import copy
import json
import logging
import os
import sys
import time

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import single_instance

from . import __version__, config_merge
from .alerts import Alerts
from .alerts_page import AlertsSettingsPage
from .balance_tab import BalanceTab
from .cables import cable_of, holds_other_cable, port_with_cable, usable_cable
from .paths import APP_DIR, CONFIG_DIR
from .remote_host import RemoteHost, RemoteSettings, RemoteSettingsPage
from .remote_view import RemoteTabView, RemoteView
from .serial_worker import port_details
from .settings_tab import SettingsTab
from .theme import apply_theme
from .update_panel import VersionStatus

log = logging.getLogger(__name__)

# The window's size and position and each balance tab's dividers, kept per computer in the app
# folder (gitignored, like local_state.json). Not in config.json: that may be in a settings
# folder SyncThing shares between computers, and a Mac's layout doesn't fit the Windows PC.
WINDOW_STATE_FILE = "window_state.json"
WINDOW_STATE_PATH = os.path.join(APP_DIR, WINDOW_STATE_FILE)
REMOTE_DIR = APP_DIR  # Sharing's settings and pairings: this computer's own (tests use a temp folder)


def load_window_state():
    """The saved window layout for this computer ({} if there is none or it can't be read)."""
    try:
        with open(WINDOW_STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("Couldn't read %s; using the default window layout", WINDOW_STATE_PATH, exc_info=True)
        return {}
    return data if isinstance(data, dict) else {}


def pick_port(here, shared, available, cable=None, details=None):
    """Which port a saved balance should use on this computer, or None to wait for the user.

    ``here`` is the port it last used on this computer, ``shared`` the one in the shared
    settings (possibly saved on the other computer). A port that isn't on this computer is
    never swapped for another one: that used to connect the tab to whatever port came first
    (on a Mac, the built-in debug console) and save that port over the real one.

    ``cable`` is the balance's remembered USB-to-serial cable (cables.py) and ``details`` this
    computer's ports with their cables. The port that cable is on now comes first, and a saved
    port that now has a different cable on it is not used.
    """
    details = details or {}
    if cable:
        found = port_with_cable(cable, details)
        if found and found in available:
            return found
    for port in (here, shared):
        if port and port in available and not (cable and holds_other_cable(port, cable, details)):
            return port
    return None


def replace_file(src, dst, attempts=10, wait=0.1):
    """os.replace, retried briefly when Windows says "Access is denied".

    On Windows a file that SyncThing, antivirus or the search indexer has open for a moment can't
    be replaced, and os.replace raises PermissionError (WinError 5). That's always short-lived,
    so try again for about a second before giving up.
    """
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(wait)


def save_window_state(state):
    """Write the window layout safely: a crash mid-write leaves the old file, not half a file."""
    tmp_path = WINDOW_STATE_PATH + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        replace_file(tmp_path, WINDOW_STATE_PATH)
    except (OSError, TypeError, ValueError):
        log.warning("Couldn't save the window size and position to %s", WINDOW_STATE_PATH, exc_info=True)


class MultiBalanceApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Multi-Balance Data Streamer (PyQt6)")
        self.resize(1400, 800)

        self.config_path = os.path.join(CONFIG_DIR, "config.json")
        self.config = {"auto_connect": True, "known_balances": {}, "saved_tabs": []}
        # The file as this copy last read or wrote it: a save writes only what changed here since
        # then and keeps the rest of the file as it is now (other computers share it; config_merge.py).
        self._config_base = {}
        self._config_stamp = None
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, encoding="utf-8") as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict):
                    raise ValueError("not a JSON object")
                self.config.update(loaded)
                self._config_base = copy.deepcopy(loaded)
                self._config_stamp = self._config_file_stamp()
            except (OSError, ValueError):
                # Keep the unreadable file so saving the defaults doesn't destroy it.
                log.exception("Couldn't read %s; starting from default settings", self.config_path)
                try:
                    os.replace(self.config_path, self.config_path + ".unreadable")
                    log.warning("Moved it to %s.unreadable", self.config_path)
                except OSError:
                    log.exception("Couldn't move %s aside", self.config_path)
        self.alerts = Alerts(CONFIG_DIR, lambda: self.config)  # phone alerts (ntfy) for max load
        self._window_state = load_window_state()  # read before the tabs, which restore their dividers

        # Main Layout
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        self.tabs = QTabWidget()
        self.tabs.setMovable(True)
        layout.addWidget(self.tabs)

        # Always there, at the right of the tab bar: Add Tab and Load Tab Configuration also live in
        # each balance tab's own Connect section, so with every balance tab closed they were gone.
        self.tab_corner = QWidget()
        corner = QHBoxLayout(self.tab_corner)
        corner.setContentsMargins(0, 0, 4, 0)
        corner.setSpacing(4)
        self.btn_new_tab = QToolButton()
        self.btn_new_tab.setText("+ New Tab")
        self.btn_new_tab.setToolTip("Add an empty balance tab.")
        self.btn_new_tab.clicked.connect(self._new_tab_clicked)
        corner.addWidget(self.btn_new_tab)
        self.btn_open_saved_tab = QToolButton()
        self.btn_open_saved_tab.setText("📂 Load Tab Configuration")
        self.btn_open_saved_tab.setToolTip("Open a tab saved with Save Tab Configuration.")
        self.btn_open_saved_tab.clicked.connect(self._open_saved_clicked)
        corner.addWidget(self.btn_open_saved_tab)
        self.tabs.setCornerWidget(self.tab_corner, Qt.Corner.TopRightCorner)
        # A balance tab's own actions on the tab itself: right-click for a menu, double-click to rename.
        tab_bar = self.tabs.tabBar()
        tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tab_bar.customContextMenuRequested.connect(self._tab_menu)
        self.tabs.tabBarDoubleClicked.connect(self._rename_tab_at)

        self.tab_objects = []

        has_known = False
        if self.config.get("auto_connect", True):
            for name, details in self.config["known_balances"].items():
                self.add_tab_with_settings(name, details["brand"], details["port"])
                has_known = True

        if not has_known:
            self.add_tab()

        settings_tab = SettingsTab(self)
        self.settings_tab = settings_tab
        self.tabs.insertTab(0, settings_tab, "Settings")
        self.tabs.setCurrentIndex(1)  # Default to showing the first balance tab instead of settings

        # Sharing (remote_host.py, remote_view.py): other computers may show this one's tabs, and
        # the Computer box shows another computer's tabs here. Settings kept on this computer only.
        self.remote_settings = RemoteSettings(REMOTE_DIR)
        self.remote_host = RemoteHost(self, REMOTE_DIR, self.remote_settings, __version__)
        settings_tab.add_page("🌐 Sharing", RemoteSettingsPage(self.remote_host))
        settings_tab.add_page("📱 Alerts", AlertsSettingsPage(self))
        self.remote_view = RemoteView(self, self.remote_settings, REMOTE_DIR)
        corner.insertWidget(0, self.remote_view.box)

        # Bottom-right corner: the version, and a warning when a newer release is out.
        self.version_status = VersionStatus()
        self.remote_watchers = QLabel("")
        self.statusBar().addPermanentWidget(self.remote_watchers)
        self.remote_host.watchers_changed.connect(self.remote_watchers.setText)
        self.statusBar().addPermanentWidget(self.version_status)
        settings_tab.update_panel.checked.connect(self.version_status.show_result)
        self.version_status.update_clicked.connect(self.show_update)

        # Size and position from last time on this computer (Qt keeps the window on a screen that
        # is still there). Older versions kept them in config.json as "app_geometry": that is used
        # until this computer has saved its own, and left in config.json for those versions.
        geometry = self._window_state.get("geometry")
        if not isinstance(geometry, str):
            geometry = self.config.get("app_geometry")
        if isinstance(geometry, str) and geometry:
            from PyQt6.QtCore import QByteArray

            self.restoreGeometry(QByteArray.fromHex(geometry.encode()))

    # --- window layout, remembered per computer (window_state.json in the app folder) -----------

    def tab_layout(self, tab_name):
        """The dividers saved on this computer for the balance tab with this name ({} if none)."""
        tabs = self._window_state.get("tabs")
        layout = tabs.get(tab_name) if isinstance(tabs, dict) else None
        return layout if isinstance(layout, dict) else {}

    def remember_window_state(self):
        """Save the window's size and position and each tab's dividers, for this computer only."""
        known = self.config.get("known_balances", {})
        saved_tabs = self._window_state.get("tabs")
        tabs = {}
        if isinstance(saved_tabs, dict):  # balances that are set up but not open right now
            tabs = {name: layout for name, layout in saved_tabs.items() if name in known}
        for tab in self.tab_objects:
            tabs[tab.tab_name] = tab.layout_state()
        self._window_state = {
            "geometry": self.saveGeometry().toHex().data().decode(),
            "tabs": tabs,
            "ports": self._ports_here(),
        }
        save_window_state(self._window_state)

    # --- which port each balance uses, remembered per computer ---------------------------------
    # COM12 on the Windows PC is /dev/cu.usbserial-... on the Mac, so the port a balance uses is
    # kept per computer (in window_state.json) as well as in the shared config.json.

    def _ports_here(self):
        ports = self._window_state.get("ports")
        known = self.config.get("known_balances", {})
        return {n: p for n, p in ports.items() if n in known} if isinstance(ports, dict) else {}

    def port_here(self, tab_name):
        """The port this balance last used on this computer, or None."""
        port = self._ports_here().get(tab_name)
        return port if isinstance(port, str) and port else None

    def remember_port_here(self, tab_name, port):
        ports = self._ports_here()
        ports[tab_name] = port
        self._window_state["ports"] = ports
        save_window_state(self._window_state)

    def tab_using_port(self, port, exclude=None):
        """The open balance tab that is connected to ``port``, if any."""
        for tab in self.tab_objects:
            worker = getattr(tab, "serial_thread", None)
            if tab is not exclude and worker is not None and worker.isRunning() and worker.port == port:
                return tab
        return None

    # --- after the window is shown ----------------------------------------------------------

    def start_background_tasks(self):
        """Things that may take a moment, run once the window is up (not during tests)."""
        if self.settings_tab.update_panel.check_on_start():
            QTimer.singleShot(1500, lambda: self.settings_tab.update_panel.check(quiet=True))
        QTimer.singleShot(800, self.settings_tab.shortcut_panel.startup_check)
        self.remote_host.apply_settings()
        QTimer.singleShot(300, self.remote_view.restore)
        self._config_watch = QTimer(self)  # take in other computers' changes (Syncthing)
        self._config_watch.setInterval(3000)
        self._config_watch.timeout.connect(self.pull_config)
        self._config_watch.start()

    def _new_tab_clicked(self):
        if self.remote_view.active:
            self.remote_view.new_tab()
        else:
            self.add_tab()

    def _open_saved_clicked(self):
        if self.remote_view.active:
            self.remote_view.open_saved_tab()
        else:
            self.open_saved_tab()

    def show_update(self):
        """Open Settings → Application Settings and show the update offer."""
        self.tabs.setCurrentWidget(self.settings_tab)
        self.settings_tab.sidebar.setCurrentRow(0)
        self.settings_tab.update_panel.offer_latest()

    def toggle_theme(self, checked=None):
        if checked is not None:
            self.config["dark_mode"] = checked
        else:
            self.config["dark_mode"] = self.action_dark_mode.isChecked()
        self.save_config()
        self.apply_theme()

    def apply_theme(self):
        apply_theme(dark=self.config.get("dark_mode", True))

    def show_help_dialog(self):
        msg = QMessageBox(self)
        msg.setWindowTitle("About Flow Rate Engine")
        msg.setText(
            "<b>Derivative Engine:</b><br>"
            "This application uses a Savitzky-Golay (SavGol) filter to compute the flow rate (derivative) from the raw mass data. "
            "Savitzky-Golay fits a local polynomial to the data points, which smooths out high-frequency noise while calculating a highly accurate derivative.<br><br>"
            "<b>Secondary Smoothing:</b><br>"
            "Because flow rate is a derivative, it can be inherently noisy. Secondary Smoothing applies a final low-pass filter to the calculated flow rate for better visualization.<br>"
            "<ul>"
            "<li><b>Mean/Median:</b> Standard moving window averages.</li>"
            "<li><b>EMA:</b> Exponential Moving Average, gives more weight to recent data.</li>"
            "<li><b>Butterworth:</b> A sophisticated signal processing filter for extremely smooth lines.</li>"
            "<li><b>Adaptive:</b> Automatically adjusts its window size based on your pump RPM and roller count.</li>"
            "</ul>"
        )
        msg.exec()

    def recording_warning(self):
        """Ask-first text for closing or restarting: tabs that are recording or hold readings that
        aren't in an Excel file yet ("" if none)."""
        recording = [t.tab_name for t in self.tab_objects if getattr(t, "recording", False)]
        unsaved = [
            t.tab_name
            for t in self.tab_objects
            if not getattr(t, "recording", False) and getattr(t, "unsaved_changes", False) and t.times_sec
        ]
        parts = []
        if recording:
            parts.append("Recording is running in: " + ", ".join(recording) + ". It will stop.")
        if unsaved:
            parts.append("Not saved to Excel yet: " + ", ".join(unsaved) + ".")
        if not parts:
            return ""
        return (
            "\n\n" + " ".join(parts) + " The readings so far are kept in the backup files and can be "
            "brought back with Recover Session."
        )

    ask_before_closing = True  # tests turn this off; they can't answer a dialog

    def _ok_to_close(self):
        """Ask before closing if a balance is recording or has readings not saved to Excel."""
        warning = self.recording_warning()
        if not warning or not self.ask_before_closing:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Close Balance Streamer?")
        box.setText("Close Balance Streamer?" + warning)
        close = box.addButton("Close Anyway", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is close

    def restart_app(self):
        """Save everything, let go of the balances and start a new copy of the app."""
        self.remember_window_state()
        self.save_config()
        for tab in self.tab_objects:
            if hasattr(tab, "save_tab_settings"):
                tab.save_tab_settings()
            if tab.serial_thread:
                tab.disconnect_serial()

        import subprocess

        single_instance.release()  # or the new copy would find this one running and quit
        subprocess.Popen([sys.executable] + sys.argv)  # noqa: S603 (restarts this app)
        QApplication.quit()

    def _read_config_file(self):
        """config.json as it is on disk now (another computer may have changed it), or None."""
        try:
            with open(self.config_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _config_file_stamp(self):
        try:
            st = os.stat(self.config_path)
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def _show_merged_config(self, previous):
        """After other computers' changes were merged in: show them in the open tabs and on the
        Settings > Saving page, so the boxes don't keep (and later save back) the old values."""
        for tab in self.tab_objects:
            if hasattr(tab, "follow_config"):
                tab.follow_config()
        global_widget = getattr(getattr(self, "settings_tab", None), "global_widget", None)
        if global_widget is not None:
            global_widget.follow_config(previous)

    def pull_config(self):
        """config.json changed on disk (another computer's save, synced): take it in now rather
        than at this copy's next save."""
        stamp = self._config_file_stamp()
        if stamp is None or stamp == self._config_stamp:
            return
        self._config_stamp = stamp
        disk = self._read_config_file()
        if disk is None or disk == self._config_base:
            return
        merged = config_merge.merge(self._config_base, self.config, disk)
        if not isinstance(merged, dict):
            return
        previous = copy.deepcopy(self.config)
        self.config.clear()
        self.config.update(merged)
        self._config_base = copy.deepcopy(disk)  # what this copy changed still differs, so it saves later
        self._show_merged_config(previous)

    def save_config(self):
        for tab in self.tab_objects:  # a change still waiting for its timer goes in now
            timer = getattr(tab, "_settings_timer", None)
            if timer is not None and timer.isActive():
                timer.stop()
                tab.save_tab_settings()
        known = self.config.get("known_balances")
        if isinstance(known, dict):  # the open tabs first, in their order on the tab bar
            open_tabs = sorted(self.tab_objects, key=self.tabs.indexOf)
            new_known = {t.tab_name: known[t.tab_name] for t in open_tabs if t.tab_name in known}
            new_known.update({name: details for name, details in known.items() if name not in new_known})
            self.config["known_balances"] = new_known

        merged = self.config
        disk = self._read_config_file()
        if disk is not None and disk != self._config_base:  # changed elsewhere since this copy read it
            merged = config_merge.merge(self._config_base, self.config, disk)
            if not isinstance(merged, dict):
                merged = self.config
        try:
            tmp_path = self.config_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(merged, f, indent=4)
            replace_file(tmp_path, self.config_path)
        except (OSError, TypeError, ValueError):
            log.exception("Couldn't save settings to %s", self.config_path)
            return
        self._config_stamp = self._config_file_stamp()
        if merged is not self.config:  # take in the other computers' changes (same dict: others hold it)
            previous = copy.deepcopy(self.config)
            self.config.clear()
            self.config.update(merged)
            self._config_base = copy.deepcopy(self.config)
            self._show_merged_config(previous)
        else:
            self._config_base = copy.deepcopy(self.config)

    def save_connection(self, name, brand, port):
        known = self.config.setdefault("known_balances", {})
        entry = known.get(name) if isinstance(known.get(name), dict) else {}
        # Update the entry rather than replace it: replacing it dropped the tab's saved settings.
        entry.update({"brand": brand, "port": port, "unsaved": False})
        # Remember the cable too, so the balance is found again if its cable moves (cables.py).
        cable = cable_of(port_details().get(port))
        if cable:
            entry["cable"] = cable
        else:
            entry.pop("cable", None)  # no serial number on this cable: nothing to recognise
        known[name] = entry
        self.save_config()
        self.remember_port_here(name, port)

    def set_unsaved_state(self, name, state):
        """Mark a balance as having data that isn't in an Excel file yet.

        Saved only when the value changes. It used to rewrite config.json (in SyncThing) on every
        single reading, which also made Windows refuse the save now and then ("Access is denied").
        """
        entry = self.config.get("known_balances", {}).get(name)
        if isinstance(entry, dict) and entry.get("unsaved") != state:
            entry["unsaved"] = state
            self.save_config()

    def add_tab(self, name=None):
        if not name:
            name = f"Balance {len(self.tab_objects) + 1}"  # the Settings tab doesn't count
        self.add_tab_with_settings(name, "Bonvoisin", "")

    def _balance_tab_at(self, index):
        widget = self.tabs.widget(index) if index >= 0 else None
        return widget if widget in self.tab_objects else None

    def _rename_tab_at(self, index):
        widget = self.tabs.widget(index) if index >= 0 else None
        if isinstance(widget, RemoteTabView):
            widget.rename()
            return
        tab = self._balance_tab_at(index)
        if tab is not None:
            self.tabs.setCurrentWidget(tab)
            self.rename_tab()

    def tab_menu(self, tab):
        """The right-click menu of a balance tab on the tab bar."""
        menu = QMenu(self)
        menu.addAction("Rename...", lambda: self._rename_tab_at(self.tabs.indexOf(tab)))
        menu.addAction("Save Tab Configuration", lambda: tab.save_tab_config())
        menu.addAction("Load Tab Configuration...", lambda: self.open_saved_tab())
        menu.addSeparator()
        menu.addAction("Close Tab", lambda: tab.close_tab())
        return menu

    def _tab_menu(self, pos):
        tab_bar = self.tabs.tabBar()
        widget = self.tabs.widget(tab_bar.tabAt(pos))
        if isinstance(widget, RemoteTabView):
            self.remote_view.tab_menu(widget).exec(tab_bar.mapToGlobal(pos))
            return
        tab = self._balance_tab_at(tab_bar.tabAt(pos))
        if tab is not None:
            self.tab_menu(tab).exec(tab_bar.mapToGlobal(pos))

    def open_saved_tab(self):
        """Load a saved tab configuration as a tab, also when no balance tab is open."""
        if not self.config.get("saved_tabs"):
            QMessageBox.information(
                self,
                "Load Tab Configuration",
                "No saved tab configurations yet. Right-click a balance tab (or open its Connect "
                "section) and choose Save Tab Configuration to keep one.",
            )
            return
        current = self.tabs.currentWidget()
        tab = current if current in self.tab_objects else (self.tab_objects[0] if self.tab_objects else None)
        if tab is None:
            self.add_tab()  # an empty tab: loading the configuration fills it in
            tab = self.tab_objects[-1]
        tab.load_tab_config_dialog()

    def add_tab_with_settings(self, name, brand, port):
        existing_names = [t.tab_name for t in self.tab_objects if hasattr(t, "tab_name")]
        unique_name = name
        counter = 1
        while unique_name in existing_names:
            unique_name = f"{name} ({counter})"
            counter += 1

        if name in self.config.get("known_balances", {}) and unique_name != name:
            self.config.setdefault("known_balances", {})[unique_name] = self.config["known_balances"][name]

        tab = BalanceTab(app=self, tab_name=unique_name)
        tab.combo_brand.setCurrentText(brand)
        saved = self.port_here(name) or port
        details = port_details()
        cable = usable_cable(name, self.config.get("known_balances", {}))
        port = pick_port(self.port_here(name), port, tab.port_choices(), cable, details)
        if port:
            tab.combo_com.setCurrentText(port)
            if saved and port != saved and cable and port == port_with_cable(cable, details):
                log.info("%s: its cable is on %s now, not %s", unique_name, port, saved)
        elif saved:
            other_cable = (
                bool(cable) and saved in tab.port_choices() and holds_other_cable(saved, cable, details)
            )
            tab.show_missing_port(saved, other_cable=other_cable)

        tab.load_tab_settings()

        self.tabs.addTab(tab, unique_name)
        self.tab_objects.append(tab)
        self.tabs.setCurrentWidget(tab)

        if self.config.get("auto_connect", True) and port:
            # Skip it if the tab was closed in the meantime.
            QTimer.singleShot(500, lambda: None if sip.isdeleted(tab) else tab.connect_serial(auto=True))

    def rename_tab(self):
        widget = self.tabs.currentWidget()
        if not isinstance(widget, BalanceTab):
            return
        tab = widget
        from PyQt6.QtWidgets import QInputDialog

        new_name, ok = QInputDialog.getText(self, "Rename Tab", "New Name:", text=tab.tab_name)
        if ok:
            self.rename_tab_to(tab, new_name)

    def rename_tab_to(self, tab, new_name):
        """Rename a balance tab (its backup file and saved settings follow). Returns why it can't
        be done, or "" when it was renamed (or the name didn't change)."""
        new_name = (new_name or "").strip()
        if not new_name or new_name == tab.tab_name:
            return "" if new_name else "Type a name."
        if new_name in [t.tab_name for t in self.tab_objects]:
            return f"There is already a tab called {new_name!r}."
        idx = self.tabs.indexOf(tab)
        old_name = tab.tab_name
        tab.tab_name = new_name
        self.tabs.setTabText(idx, new_name)
        tab.ax_mass.set_title(f"{new_name} - Live Weight Data")
        tab.canvas.draw_idle()

        old_backup = tab.backup_path
        tab.setup_backup_path()
        if os.path.exists(old_backup):
            try:
                os.rename(old_backup, tab.backup_path)
            except OSError:
                log.warning("Couldn't rename backup %s to %s", old_backup, tab.backup_path, exc_info=True)

        if old_name in self.config.get("known_balances", {}):
            port_here = self.port_here(old_name)
            self.config["known_balances"][new_name] = self.config["known_balances"].pop(old_name)
            self.save_config()
            if port_here:
                self.remember_port_here(new_name, port_here)
        return ""

    def close_tab(self, tab):
        idx = self.tabs.indexOf(tab)
        if idx >= 0:
            if hasattr(tab, "save_tab_settings"):
                tab.save_tab_settings()
            if tab.serial_thread:
                tab.disconnect_serial()
            tab.update_timer.stop()
            self.tabs.removeTab(idx)
            self.tab_objects.remove(tab)
            if tab.tab_name in self.config.get("known_balances", {}):
                del self.config["known_balances"][tab.tab_name]
                self.save_config()
            tab.deleteLater()

    def closeEvent(self, event):
        if not self._ok_to_close():
            event.ignore()
            return
        self.remote_view.close()
        self.remote_host.close()
        self.alerts.close()
        self.remember_window_state()
        for tab in self.tab_objects:
            if hasattr(tab, "save_tab_settings"):
                tab.save_tab_settings()
            if tab.serial_thread:
                tab.disconnect_serial()
            tab.update_timer.stop()
        self.save_config()
        event.accept()
