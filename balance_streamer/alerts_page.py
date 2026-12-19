"""Settings → Alerts: phone alerts through ntfy (alerts.py) when a balance nears its max load."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import alerts
from .widgets import SectionGroup

HELP = (
    "Press Make a topic once, then each person installs the free ntfy app (iPhone or Android) and "
    "subscribes to that topic; no account is needed. If the phones already follow a topic (the "
    "Masterflex Pump app's, say), enter that one instead so they get both apps' alerts. Each balance's levels are in its Connection section (Max load, Warn at, Alert at). "
    "The topic is kept in secrets.json in the settings folder, never in the code or the logs."
)


class AlertsSettingsPage(QWidget):
    test_done = pyqtSignal(bool, str)  # from the sending thread to this page

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self._filling = False
        outer = QVBoxLayout(self)
        gb = SectionGroup("Phone alerts (ntfy)")
        lay = QVBoxLayout()
        gb.setLayout(lay)
        self.chk_enabled = QCheckBox("Send phone alerts when a balance nears its max load")
        lay.addWidget(self.chk_enabled)

        row = QHBoxLayout()
        row.addWidget(QLabel("Topic:"))
        self.ent_topic = QLineEdit()
        self.ent_topic.setEchoMode(QLineEdit.EchoMode.Password)
        self.ent_topic.setPlaceholderText("the topic the phones are subscribed to")
        row.addWidget(self.ent_topic, 1)
        self.btn_show = QToolButton()
        self.btn_show.setText("👁")
        self.btn_show.setCheckable(True)
        self.btn_show.setToolTip("Show the topic")
        self.btn_show.toggled.connect(
            lambda on: self.ent_topic.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            )
        )
        row.addWidget(self.btn_show)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.btn_make = QPushButton("Make a topic")
        self.btn_make.setToolTip("A new long random topic name; then add it in the ntfy app on each phone")
        self.btn_make.clicked.connect(self.make_topic)
        row.addWidget(self.btn_make)
        self.btn_copy = QPushButton("Copy topic")
        self.btn_copy.setToolTip("To send it to the people who should get the alerts (privately)")
        self.btn_copy.clicked.connect(self.copy_topic)
        row.addWidget(self.btn_copy)
        lay.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Server:"))
        self.ent_server = QLineEdit()
        self.ent_server.setPlaceholderText(alerts.DEFAULT_SERVER)
        row.addWidget(self.ent_server, 1)
        lay.addLayout(row)

        self.btn_test = QPushButton("Send a test alert")
        self.btn_test.setToolTip("Every phone subscribed to the topic gets it")
        lay.addWidget(self.btn_test)
        self.lbl_state = QLabel("")
        self.lbl_state.setWordWrap(True)
        lay.addWidget(self.lbl_state)
        hint = QLabel(HELP)
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #95a5a6;")
        lay.addWidget(hint)
        outer.addWidget(gb)
        outer.addStretch()

        self.chk_enabled.toggled.connect(self._enabled_changed)
        self.ent_topic.editingFinished.connect(self._topic_changed)
        self.ent_server.editingFinished.connect(self._server_changed)
        self.btn_test.clicked.connect(self.send_test)
        self.test_done.connect(self._show_test_result)
        self.refresh()

    def showEvent(self, event):  # noqa: N802 - Qt's name
        super().showEvent(event)
        self.refresh()  # another computer may have changed them

    def refresh(self):
        cfg = alerts.settings(self.app.config)
        self._filling = True
        try:
            self.chk_enabled.setChecked(cfg["enabled"])
            if not self.ent_topic.hasFocus():
                self.ent_topic.setText(self.app.alerts.topic())
            if not self.ent_server.hasFocus():
                self.ent_server.setText("" if cfg["server"] == alerts.DEFAULT_SERVER else cfg["server"])
        finally:
            self._filling = False
        problem = self.app.alerts.problem()
        self.lbl_state.setText(problem or "Phone alerts are on.")
        self.lbl_state.setStyleSheet("color: #b9770e;" if problem else "color: #2ecc71;")

    def _saved(self):
        saved = self.app.config.get("alerts")
        saved = dict(saved) if isinstance(saved, dict) else {}
        return saved

    def _enabled_changed(self, on):
        if self._filling:
            return
        saved = self._saved()
        saved["enabled"] = bool(on)
        self.app.config["alerts"] = saved
        self.app.save_config()
        self.refresh()

    def _topic_changed(self):
        if self._filling:
            return
        topic = self.ent_topic.text().strip()
        problem = alerts.check_topic(topic) if topic else ""
        if problem:
            self.lbl_state.setText(problem)
            self.lbl_state.setStyleSheet("color: #e74c3c;")
            return
        try:
            self.app.alerts.set_topic(topic)
        except OSError as e:
            self.lbl_state.setText(f"Couldn't save the topic ({e.strerror or e}).")
            self.lbl_state.setStyleSheet("color: #e74c3c;")
            return
        self.refresh()

    def _server_changed(self):
        if self._filling:
            return
        server = self.ent_server.text().strip().rstrip("/") or alerts.DEFAULT_SERVER
        problem = alerts.check_server(server)
        if problem:
            self.lbl_state.setText(problem)
            self.lbl_state.setStyleSheet("color: #e74c3c;")
            return
        saved = self._saved()
        saved["server"] = server
        self.app.config["alerts"] = saved
        self.app.save_config()
        self.refresh()

    def make_topic(self, ask=True):
        from PyQt6.QtWidgets import QMessageBox

        if ask and self.app.alerts.topic():
            answer = QMessageBox.question(
                self,
                "Make a topic",
                "Replace the topic? Phones subscribed to the old one stop getting the balances' alerts.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.ent_topic.setText(alerts.new_topic())
        self._topic_changed()
        return True

    def copy_topic(self):
        from PyQt6.QtWidgets import QApplication

        topic = self.app.alerts.topic()
        if topic:
            QApplication.clipboard().setText(topic)
            self.lbl_state.setText("Topic copied: send it privately; anyone who has it can read the alerts.")
            self.lbl_state.setStyleSheet("")

    def send_test(self):
        self._topic_changed()
        computer = getattr(getattr(self.app, "remote_host", None), "computer", "") or "this computer"
        self.lbl_state.setText("Sending…")
        self.lbl_state.setStyleSheet("")
        queued = self.app.alerts.send(
            "Balance Streamer test alert",
            f"From {computer}: phone alerts from the balances work.",
            priority=3,
            tags=["bell"],
            on_done=lambda ok, why: self.test_done.emit(ok, why),
            force=True,
        )
        if not queued:
            self.lbl_state.setText(self.app.alerts.problem() or "Couldn't send.")
            self.lbl_state.setStyleSheet("color: #e74c3c;")

    def _show_test_result(self, ok, why):
        self.lbl_state.setText("Test alert sent: check the phones." if ok else f"Not sent: {why}")
        self.lbl_state.setStyleSheet("color: #2ecc71;" if ok else "color: #e74c3c;")
