"""Crash-protection backups: pruning old rows and restoring a lost session."""

import csv
import datetime
import logging
import os
import time

from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .datafile import DataFileError, read_data_file

log = logging.getLogger(__name__)


class RecoveryMixin:
    """Part of BalanceTab: crash-protection backups: pruning old rows and restoring a lost session;
    and Load Data, which shows the readings from a saved Excel or CSV file."""

    # --- Load Data ---------------------------------------------------------------------------------

    def request_load_data(self, path=None):
        """The Load Data button: pick a saved Excel file (the app's own, or any with time and mass
        columns) or a CSV file, and show its readings in this tab. Returns True if it loaded."""
        if self.recording:
            QMessageBox.information(
                self, "Load Data", "Stop recording first: loading replaces this tab's readings."
            )
            return False
        if path is None:
            start = os.path.abspath(self.ent_save_folder.text().strip() or "Data")
            if not os.path.isdir(start):
                start = os.getcwd()
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Load Data",
                start,
                "Readings (*.xlsx *.csv);;Excel files (*.xlsx);;CSV files (*.csv);;All files (*)",
            )
            if not path:
                return False
        if self.times_sec and self.unsaved_changes:
            answer = QMessageBox.question(
                self, "Load Data", "This tab's readings aren't saved to Excel. Replace them with the file's?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        try:
            readings = read_data_file(path)
        except (DataFileError, OSError) as e:
            log.warning("Couldn't load %s: %s", path, e)
            QMessageBox.warning(self, "Load Data", str(e))
            return False
        self.load_readings(readings, path)
        return True

    def load_readings(self, readings, path):
        """Put ``readings`` (datafile.Readings) in this tab in place of its own."""
        self.clear_data()
        self.timestamps.extend(readings.timestamps)
        self.times_min.extend(readings.minutes)
        self.times_sec.extend(m * 60.0 for m in readings.minutes)
        self.weights.extend(readings.masses)
        self.flow_rates.extend(readings.flows)
        start = readings.start()
        if start is not None:
            self.session_start_time = start  # <Start Date> and <Start Time> in file names
        self.start_time = time.time() - self.times_sec[-1]
        self.last_recorded_time = self.times_sec[-1]
        # The file's own flows are kept; without any, they're worked out with this tab's settings.
        self.last_flow_calc_n = len(self.times_sec) if any(f is not None for f in readings.flows) else 0
        self.loaded_from = path
        name = os.path.basename(path)
        self.ax_mass.set_title(f"{self.tab_name} - {name}", color="black")
        skipped = f" ({readings.skipped} rows without a time or mass skipped)" if readings.skipped else ""
        self.lbl_status.setText(f"Status: Loaded {len(readings)} readings from {name}{skipped}")
        self.update_button_text()
        self.update_gui_components()
        log.info("Loaded %d readings from %s into %s", len(readings), path, self.tab_name)

    def prune_backup_file(self):
        if not os.path.exists(self.backup_path):
            return
        try:
            with open(self.backup_path, newline="", encoding="utf-8") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                rows = list(reader)

            if not header:
                return
            valid_rows = []
            thirty_days_ago = datetime.datetime.now() - datetime.timedelta(days=30)

            for row in rows:
                if len(row) > 0:
                    try:
                        ts_str = row[0]
                        if len(ts_str) <= 19:
                            ts = datetime.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
                        else:
                            ts = datetime.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S.%f")
                        if ts >= thirty_days_ago:
                            valid_rows.append(row)
                    except ValueError:  # unreadable time stamp: keep the row rather than lose data
                        valid_rows.append(row)

            with open(self.backup_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(header)
                writer.writerows(valid_rows)
        except OSError:
            log.warning("Couldn't prune old rows from %s", self.backup_path, exc_info=True)

    def scan_backup_sessions(self):
        import re

        target_path = self.backup_path
        if not os.path.exists(target_path):
            alt_name = re.sub(r"_\(\d+\)_Backup\.csv$", "_Backup.csv", target_path)
            if os.path.exists(alt_name):
                target_path = alt_name
            else:
                backup_dir = os.path.dirname(target_path)
                base_clean = re.sub(r"\s*\(\d+\)$", "", self.tab_name).replace(" ", "_")
                possible = os.path.join(backup_dir, f"{base_clean}_Backup.csv")
                if os.path.exists(possible):
                    target_path = possible
                else:
                    return []
        self._target_recovery_file = target_path
        sessions = []
        try:
            with open(target_path, newline="", encoding="utf-8") as f:
                reader = csv.reader(f)
                next(reader, None)
                rows = list(reader)
            current_session = None
            last_dur = -1.0
            for idx, row in enumerate(rows):
                if len(row) >= 4:
                    try:
                        ts, dur = row[0], float(row[1])
                        if current_session is None or dur < last_dur:
                            if current_session:
                                current_session["end_idx"] = idx - 1
                                sessions.append(current_session)
                            current_session = {"start_idx": idx, "start_ts": ts, "end_ts": ts, "points": 0}
                        current_session["end_ts"] = ts
                        current_session["points"] += 1
                        last_dur = dur
                    except ValueError:  # skip a damaged row
                        pass
            if current_session:
                current_session["end_idx"] = len(rows) - 1
                sessions.append(current_session)
        except OSError:
            log.warning("Couldn't read backup file %s", target_path, exc_info=True)
        return sessions

    def prompt_session_recovery(self):
        sessions = self.scan_backup_sessions()
        if not sessions:
            return QMessageBox.information(self, "Recovery", "No recovery sessions found.")

        display_sessions = list(reversed(sessions))

        dialog = QDialog(self)
        dialog.setWindowTitle("Restore Session")
        dialog.setMinimumSize(450, 320)
        layout = QVBoxLayout(dialog)
        layout.addWidget(
            QLabel("Multiple recording sessions were found. Please select which one to restore:")
        )

        scroll = QScrollArea()
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)

        bg = QButtonGroup(dialog)
        total_sessions = len(sessions)
        for i, s in enumerate(display_sessions):
            orig_num = total_sessions - i
            tag = " (Newest)" if i == 0 else (" (Oldest)" if i == total_sessions - 1 else "")
            rb = QRadioButton(
                f"Session {orig_num}{tag} | {s['start_ts']} -> {s['end_ts']} | {s['points']} pts"
            )
            if i == 0:
                rb.setChecked(True)
            bg.addButton(rb, i)
            scroll_layout.addWidget(rb)

        scroll_widget.setLayout(scroll_layout)
        scroll.setWidget(scroll_widget)
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)

        btn_layout = QHBoxLayout()
        btn_restore = QPushButton("Restore Selected")
        btn_ignore = QPushButton("Ignore")
        btn_layout.addWidget(btn_restore)
        btn_layout.addWidget(btn_ignore)
        layout.addLayout(btn_layout)

        recovery_file = getattr(self, "_target_recovery_file", self.backup_path)

        def do_restore():
            idx = bg.checkedId()
            if idx >= 0:
                s = display_sessions[idx]
                try:
                    with open(recovery_file, newline="", encoding="utf-8") as f:
                        reader = csv.reader(f)
                        next(reader, None)
                        rows = list(reader)
                    skipped = 0
                    for r_idx in range(s["start_idx"], s["end_idx"] + 1):
                        row = rows[r_idx]
                        if len(row) >= 4:
                            try:
                                dur = float(row[1])
                                mass = float(row[2])
                                flw = float(row[3]) if row[3] else None
                            except ValueError:  # skip a damaged row, keeping the lists in step
                                skipped += 1
                                continue
                            self.timestamps.append(row[0])
                            self.times_min.append(dur)
                            self.times_sec.append(dur * 60.0)
                            self.weights.append(mass)
                            if flw is not None:
                                self.flow_rates.append(flw)
                    if self.times_sec:
                        self.start_time = time.time() - self.times_sec[-1]
                        self.last_recorded_time = self.times_sec[-1]
                        self.unsaved_changes = True
                    if skipped:
                        log.warning("Skipped %d damaged rows while restoring from %s", skipped, recovery_file)
                except (OSError, IndexError) as e:
                    log.exception("Couldn't restore the session from %s", recovery_file)
                    QMessageBox.warning(self, "Recover Session", f"Couldn't restore this session:\n{e}")
            dialog.accept()

        btn_restore.clicked.connect(do_restore)
        btn_ignore.clicked.connect(dialog.reject)
        dialog.exec()
