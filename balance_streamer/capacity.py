"""Warning when a balance nears its maximum load (2.5).

Each tab has a Max load (blank: the brand's, 500 g for the Lachoi balances and 5000 g for the
Bonvoisin ones), a Warn at % (80) and an Alert at % (90). Near the warn level the status pill turns
amber, near the alert level red, here and on computers watching through Sharing; each level can
also send a phone alert once (alerts.py), again only after the load drops back well below the warn
level, as when the jar is emptied. A level has to last a few seconds first, so one wild reading
doesn't set it off.

Each balance is told apart by its USB-to-serial cable's serial number (cables.py), which the tab
follows from port to port; the tab's Max load is that balance's.
"""

import math
import time

CAPACITY_BY_BRAND = {"Lachoi": 500.0, "Bonvoisin": 5000.0}  # g (Brandon, 2026-12-18)
DEFAULT_WARN_PCT = 80.0
DEFAULT_ALERT_PCT = 90.0
HOLD_S = 5.0  # a level counts once it has lasted this long
REARM_POINTS = 5.0  # alerts again only after the load drops this many % below the warn level
TO_GRAMS = {"g": 1.0, "kg": 1000.0, "mg": 0.001}

OK, WARN, ALERT = "ok", "warn", "alert"
RANK = {OK: 0, WARN: 1, ALERT: 2}


def grams(value, unit):
    """A reading in grams (None for a unit it can't convert, such as ct or oz)."""
    factor = TO_GRAMS.get((unit or "g").strip().lower())
    if factor is None or value is None or not math.isfinite(value):
        return None
    return value * factor


def number(text, default=None):
    try:
        value = float(str(text).strip())
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


class LoadWatch:
    """Which level a balance's load is at, and when to say so.

    ``update`` returns (level, percent, events): events are the levels just reached that haven't
    been announced since the load was last well below the warn level."""

    def __init__(self, hold_s=HOLD_S, rearm_points=REARM_POINTS):
        self.hold_s, self.rearm_points = hold_s, rearm_points
        self.level = OK
        self.percent = None
        self._pending, self._since = OK, None
        self._announced = set()

    def update(self, mass_g, capacity_g, warn_pct=DEFAULT_WARN_PCT, alert_pct=DEFAULT_ALERT_PCT, now=None):
        now = time.time() if now is None else now
        if mass_g is None or not capacity_g or capacity_g <= 0:
            self.level, self.percent, self._pending, self._since = OK, None, OK, None
            return self.level, None, []
        percent = 100.0 * mass_g / capacity_g
        self.percent = percent
        raw = ALERT if percent >= alert_pct else WARN if percent >= warn_pct else OK
        if raw != self._pending:
            self._pending, self._since = raw, now
        if self._since is not None and now - self._since >= self.hold_s:
            self.level = self._pending
        if self.level == OK and percent < warn_pct - self.rearm_points:
            self._announced.clear()  # emptied, and that has lasted: the next filling alerts again
        events = []
        if self.level != OK and self.level not in self._announced:
            events.append(self.level)  # straight past the warn level: one alert, the urgent one
            self._announced.update(lv for lv in (WARN, ALERT) if RANK[lv] <= RANK[self.level])
        return self.level, percent, events


class CapacityMixin:
    """Part of BalanceTab: the Max load fields (Connection section) and the warning."""

    def _build_capacity(self, layout, create_form_row):
        from PyQt6.QtWidgets import QCheckBox, QLabel

        self.lbl_cable = QLabel("")
        self.lbl_cable.setStyleSheet("color: #95a5a6; font-size: 8pt;")
        self.lbl_cable.setWordWrap(True)
        layout.addWidget(self.lbl_cable)
        self.ent_capacity = create_form_row(layout, "Max load (g):", "")
        self.ent_capacity.setToolTip(
            "This balance's maximum load. Blank: its brand's (Lachoi 500 g, Bonvoisin 5000 g)."
        )
        self.ent_warn_pct = create_form_row(layout, "Warn at (% of max):", f"{DEFAULT_WARN_PCT:g}")
        self.ent_alert_pct = create_form_row(layout, "Alert at (% of max):", f"{DEFAULT_ALERT_PCT:g}")
        self.chk_load_alerts = QCheckBox("Send phone alerts at these levels (Settings → Alerts)")
        self.chk_load_alerts.setChecked(True)
        layout.addWidget(self.chk_load_alerts)
        self.load_watch = LoadWatch()
        self.combo_brand.currentTextChanged.connect(self._capacity_placeholder)
        self._capacity_placeholder()
        self.show_cable()

    def _capacity_placeholder(self, *_):
        default = CAPACITY_BY_BRAND.get(self.combo_brand.currentText())
        self.ent_capacity.setPlaceholderText(
            f"{default:g} ({self.combo_brand.currentText()})" if default else "not set"
        )

    def capacity_g(self):
        """This balance's max load in grams: the field, else its brand's; None if neither."""
        value = number(self.ent_capacity.text())
        if value is not None and value > 0:
            return value
        return CAPACITY_BY_BRAND.get(self.combo_brand.currentText())

    def show_cable(self):
        """Which cable this tab's balance is on (cables.py), so it can be told apart from the others."""
        entry = (self.app.config.get("known_balances", {}) if self.app else {}).get(self.tab_name)
        cable = entry.get("cable") if isinstance(entry, dict) else None
        if isinstance(cable, dict) and cable.get("serial_number"):
            maker = cable.get("manufacturer") or "USB"
            self.lbl_cable.setText(
                f"Cable: {maker} {cable['serial_number']}: this balance is found by it on any port"
            )
        else:
            self.lbl_cable.setText("Cable: not known yet (it's remembered when the tab connects)")

    def check_load(self, now=None):
        """After each reading: the level, and an alert for a level newly reached."""
        watch = getattr(self, "load_watch", None)
        if watch is None:
            return []
        mass = grams(self._last_value, self._last_unit) if self.is_connected() else None
        warn = number(self.ent_warn_pct.text(), DEFAULT_WARN_PCT)
        alert = number(self.ent_alert_pct.text(), DEFAULT_ALERT_PCT)
        level, percent, events = watch.update(mass, self.capacity_g(), warn, max(alert, warn), now)
        for event in events:
            self._announce_load(event, mass, percent)
        return events

    def load_note(self):
        """What the status pill adds for the load, and its colour ("" and None when it's fine)."""
        watch = getattr(self, "load_watch", None)
        if watch is None or watch.level == OK or watch.percent is None:
            return "", None
        if watch.level == ALERT:
            return f" · ⚠ {watch.percent:.0f}% of max load", "#c0392b"
        return f" · ⚠ {watch.percent:.0f}% of max load", "#b9770e"

    def _announce_load(self, level, mass, percent):
        import logging

        cap = self.capacity_g()
        computer = getattr(getattr(self.app, "remote_host", None), "computer", "") or ""
        where = f" on {computer}" if computer else ""
        urgent = level == ALERT
        title = f"{self.tab_name}: {percent:.0f}% of its max load"
        body = f"{mass:.1f} g of {cap:g} g{where}. " + (
            "Empty or change the jar now." if urgent else "Plan to empty or change the jar soon."
        )
        logging.getLogger(__name__).warning("%s (%s)", title, body)
        self.lbl_status.setText(f"Status: {percent:.0f}% of max load ({mass:.1f} of {cap:g} g)")
        self.lbl_status.setStyleSheet(f"color: {'#c0392b' if urgent else '#b9770e'}; font-weight: bold;")
        alerts = getattr(self.app, "alerts", None)
        if alerts is not None and self.chk_load_alerts.isChecked():
            alerts.send(
                title, body, priority=5 if urgent else 3, tags=["rotating_light" if urgent else "warning"]
            )
