"""One balance tab. Flow maths, export, recovery and tab settings live in mixin modules."""

import csv
import datetime
import logging
import math
import os
import secrets
import threading
import time

import matplotlib
import serial
from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

matplotlib.use("QtAgg")
import matplotlib.pyplot as plt
import scipy.signal
import scipy.stats
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.patches import Rectangle

from .detect import DetectionCancelled, Detector, save_sample
from .export import ExportMixin
from .flow import FlowMixin
from .recovery import RecoveryMixin
from .sections import (
    DEFAULT_SECTION,
    SECTION_KEYS,
    section_icon,
    section_key,
    section_label,
    section_order,
    section_title,
)
from .serial_worker import SerialWorker, available_ports
from .tab_config import TabConfigMixin
from .update_panel import _Task
from .widgets import SectionGroup, WrapRow, readout

log = logging.getLogger(__name__)


PILL_STYLE = "background: {}; color: white; font-weight: bold; border-radius: 10px; padding: 3px 10px;"


class BalanceTab(FlowMixin, ExportMixin, RecoveryMixin, TabConfigMixin, QWidget):
    """One tab per balance: connection, live chart, table, filters and saving."""

    def __init__(self, parent=None, app=None, tab_name="Balance"):
        super().__init__(parent)
        self.app = app
        self.tab_name = tab_name
        self.remote_id = secrets.token_hex(4)  # names this tab to other computers (Settings > Remote)
        self.serial_thread = None
        self.current_section = None  # the section whose panel is open (sections.py)
        self._state_text = None  # what the status pill says now
        self._state_colour = "#5f6368"
        self._last_value = None  # the latest reading, shown in the run strip even when not recording
        self._last_unit = "g"
        self._detect_task = None  # Detect running in the background (detect.py)
        self._detect_progress = None

        # Data tracking
        self.times_sec = []
        self.times_min = []
        self.weights = []
        self.flow_rates = []
        self.timestamps = []
        self.start_time = None
        self.last_recorded_time = 0
        self.unsaved_changes = False

        self.recording = False
        self.current_unit = "g"
        self.unit_set = False

        # Backup path
        self.setup_backup_path()

        self.build_ui()
        self.load_tab_settings()
        self._watch_settings()

        # Update timer for GUI plotting
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self.update_gui_components)
        self.update_timer.start(500)  # 2 Hz update

    def setup_backup_path(self):
        backup_dir = os.path.join(os.getcwd(), "Data Backups")
        os.makedirs(backup_dir, exist_ok=True)
        self.backup_path = os.path.join(backup_dir, f"{self.tab_name.replace(' ', '_')}_Backup.csv")
        self.prune_backup_file()

    def update_button_text(self):
        """The Record button says what pressing it does."""
        if self.recording:
            self.btn_record.setText("⏹ Stop")
            self.btn_record.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold;")
        else:
            self.btn_record.setText("▶ Resume" if self.times_sec else "▶ Record")
            self.btn_record.setStyleSheet("background-color: #1e8449; color: white; font-weight: bold;")

    def build_ui(self):
        """Run strip on top; below it the section rail, the open section's panel, and the chart and table."""
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(8)
        self._build_run_strip(main_layout)

        body = QHBoxLayout()
        body.setSpacing(0)
        main_layout.addLayout(body, 1)

        # The rail: one button per section (filled in by _build_rail once the sections exist).
        self.rail = QWidget()
        self.rail.setObjectName("sectionRail")
        self.rail.setStyleSheet(
            "#sectionRail QToolButton { border: none; border-radius: 6px; padding: 6px 2px; }"
            "#sectionRail QToolButton:checked { background: rgba(138, 180, 248, 0.2); color: palette(highlight);"
            " font-weight: bold; }"
            "#sectionRail QToolButton:hover:!checked { background: palette(alternate-base); }"
        )
        self.rail_layout = QVBoxLayout(self.rail)
        self.rail_layout.setContentsMargins(0, 0, 6, 0)
        self.rail_layout.setSpacing(2)
        body.addWidget(self.rail)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        body.addWidget(self.splitter, 1)

        # The panel: the open section's settings.
        self.panel = QFrame()
        self.panel.setMinimumWidth(260)
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(8, 4, 8, 4)
        header = QHBoxLayout()
        self.lbl_panel_title = QLabel()
        title_font = self.lbl_panel_title.font()
        title_font.setBold(True)
        title_font.setPointSizeF(title_font.pointSizeF() * 1.15)
        self.lbl_panel_title.setFont(title_font)
        header.addWidget(self.lbl_panel_title)
        header.addStretch()
        self.btn_close_panel = QToolButton()
        self.btn_close_panel.setText("«")
        self.btn_close_panel.setAutoRaise(True)
        self.btn_close_panel.setToolTip("Close the panel; click a section on the left to open it again")
        self.btn_close_panel.clicked.connect(lambda: self.open_section(None))
        header.addWidget(self.btn_close_panel)
        panel_layout.addLayout(header)
        self.section_stack = QStackedWidget()
        panel_layout.addWidget(self.section_stack, 1)
        self.splitter.addWidget(self.panel)

        self._section_pages = {}
        pages = {key: self._section_page(key) for key in SECTION_KEYS}

        def create_form_row(layout, label, default=""):
            row = QHBoxLayout()
            lbl = QLabel(label)
            ent = QLineEdit(default)
            row.addWidget(lbl)
            row.addWidget(ent)
            layout.addLayout(row)
            return ent

        # --- Connect ---
        gb_conn = SectionGroup("Connection")
        l_conn = QVBoxLayout()
        gb_conn.setLayout(l_conn)
        l_conn.addWidget(QLabel("Balance Brand:"))
        self.combo_brand = QComboBox()
        self.combo_brand.addItems(["Bonvoisin", "Mettler Toledo", "Ohaus Adventurer", "Lachoi"])
        row_brand = QHBoxLayout()
        row_brand.addWidget(self.combo_brand, 1)
        self.btn_detect = QPushButton("Detect")
        self.btn_detect.setToolTip(
            "Find out which kind of balance is on the chosen port. It listens first, then only asks "
            "for a reading: it never tares or calibrates.\n"
            f"Shift-click: record {self.CAPTURE_SECONDS} s of what the balance sends, for troubleshooting."
        )
        self.btn_detect.clicked.connect(self.request_detect)
        row_brand.addWidget(self.btn_detect)
        l_conn.addLayout(row_brand)

        l_conn.addWidget(QLabel("COM Port:"))
        self.combo_com = QComboBox()
        self.refresh_com_ports()
        l_conn.addWidget(self.combo_com)

        self.btn_refresh = QPushButton("Refresh Ports")
        self.btn_refresh.clicked.connect(self.refresh_com_ports)
        l_conn.addWidget(self.btn_refresh)

        self.btn_connect = QPushButton("Connect")
        self.btn_connect.setStyleSheet("background-color: #3498db; color: white; font-weight: bold;")
        self.btn_connect.clicked.connect(self.connect_serial)
        l_conn.addWidget(self.btn_connect)

        self.btn_disconnect = QPushButton("Disconnect")
        self.btn_disconnect.setStyleSheet("background-color: #e74c3c; color: white;")
        self.btn_disconnect.clicked.connect(self.disconnect_serial)
        l_conn.addWidget(self.btn_disconnect)

        self.lbl_status = QLabel("Status: Disconnected")
        self.lbl_status.setStyleSheet("color: gray; font-weight: bold;")
        self.lbl_status.setWordWrap(True)
        l_conn.addWidget(self.lbl_status)
        pages["connect"].addWidget(gb_conn)

        # --- Record ---
        gb_rec = SectionGroup("Recording")
        l_rec = QVBoxLayout()
        gb_rec.setLayout(l_rec)
        self.ent_interval = create_form_row(l_rec, "Interval (s):", "1.0")

        self.chk_auto_stop = QCheckBox("Enable Auto-Stop")
        l_rec.addWidget(self.chk_auto_stop)
        self.ent_auto_stop_min = create_form_row(l_rec, "Auto-Stop After (min):", "5.0")
        self.ent_auto_stop_thresh = create_form_row(l_rec, "Flow Threshold:", "0.1")
        pages["record"].addWidget(gb_rec)

        # --- Flow and smoothing ---
        gb_der = SectionGroup("Derivative Engine")
        l_der = QVBoxLayout()
        gb_der.setLayout(l_der)
        self.ent_savgol_win = create_form_row(l_der, "SavGol Window:", "5")
        self.ent_savgol_poly = create_form_row(l_der, "SavGol Poly:", "3")
        pages["record"].addWidget(gb_der)

        gb_filt = SectionGroup("Secondary Smoothing")
        l_filt = QVBoxLayout()
        gb_filt.setLayout(l_filt)
        self.combo_filter = QComboBox()
        self.combo_filter.addItems(["Mean", "Median", "EMA", "Butterworth", "Adaptive"])
        self.combo_filter.currentTextChanged.connect(self.on_filter_change)
        l_filt.addWidget(self.combo_filter)

        self.lbl_filter_param = QLabel("Window Size (samples):")
        l_filt.addWidget(self.lbl_filter_param)
        self.ent_filter_param = QLineEdit("20")
        l_filt.addWidget(self.ent_filter_param)

        self.btn_apply_filter = QPushButton("Apply Smoothing")
        self.btn_apply_filter.setStyleSheet("background-color: #27ae60; color: white;")
        self.btn_apply_filter.clicked.connect(self.manual_apply_filters)
        l_filt.addWidget(self.btn_apply_filter)
        pages["record"].addWidget(gb_filt)

        gb_cal = SectionGroup("Pump Calibration")
        l_cal = QVBoxLayout()
        gb_cal.setLayout(l_cal)
        self.ent_rpm = create_form_row(l_cal, "Pump RPM:", "30")
        self.ent_rollers = create_form_row(l_cal, "Rollers:", "3")
        self.btn_log_cal = QPushButton("Log Calibration Point")
        self.btn_log_cal.setStyleSheet("background-color: #8e44ad; color: white; font-weight: bold;")
        self.btn_log_cal.clicked.connect(self.log_calibration)
        l_cal.addWidget(self.btn_log_cal)
        pages["record"].addWidget(gb_cal)

        # --- Chart ---
        gb_axis = SectionGroup("Axis Limits")
        l_axis = QVBoxLayout()
        gb_axis.setLayout(l_axis)

        self.chk_auto_x = QCheckBox("Auto Time")
        self.chk_auto_x.setChecked(True)
        self.chk_auto_y_mass = QCheckBox("Auto Mass")
        self.chk_auto_y_mass.setChecked(True)
        self.chk_auto_y_flow = QCheckBox("Auto Flow")
        self.chk_auto_y_flow.setChecked(True)
        self.chk_show_flow = QCheckBox("Show Flow Rate")
        self.chk_show_flow.setChecked(True)
        self.chk_show_flow.stateChanged.connect(self.toggle_flow_axis)

        l_axis.addWidget(self.chk_auto_x)
        l_axis.addWidget(self.chk_auto_y_mass)
        l_axis.addWidget(self.chk_auto_y_flow)
        l_axis.addWidget(self.chk_show_flow)

        self.combo_xaxis = QComboBox()
        self.combo_xaxis.addItems(["Duration", "Timestamp"])
        self.combo_xaxis.currentTextChanged.connect(self.clear_fit_drawing)  # it was drawn on the other axis
        l_axis.addWidget(QLabel("Plot X-Axis By:"))
        l_axis.addWidget(self.combo_xaxis)

        self.ent_xmin = create_form_row(l_axis, "X Min (min):", "0")
        self.ent_xmax = create_form_row(l_axis, "X Max (min):", "10")
        self.ent_ymin = create_form_row(l_axis, "Mass Min (g):", "0")
        self.ent_ymax = create_form_row(l_axis, "Mass Max (g):", "100")
        self.ent_flowmin = create_form_row(l_axis, "Flow Min:", "0")
        self.ent_flowmax = create_form_row(l_axis, "Flow Max:", "20")

        self.btn_apply_lims = QPushButton("Apply Manual Limits")
        self.btn_apply_lims.clicked.connect(self.apply_axis_limits)
        l_axis.addWidget(self.btn_apply_lims)
        pages["chart"].addWidget(gb_axis)

        # --- Analysis ---
        gb_ana = SectionGroup("Linear Fit")
        l_ana = QVBoxLayout()
        gb_ana.setLayout(l_ana)
        self.ent_fit_start = create_form_row(l_ana, "Fit Start (min):", "0")
        self.ent_fit_end = create_form_row(l_ana, "Fit End (min):", "10")
        self.btn_fit_box = QPushButton("📐 Box on chart")
        self.btn_fit_box.setCheckable(True)
        self.btn_fit_box.setToolTip(
            "Then drag across the chart over the readings to fit: Fit Start and End are filled in "
            "and the fit runs when you let go. Press again to cancel."
        )
        self.btn_fit_box.toggled.connect(self.toggle_fit_box)
        l_ana.addWidget(self.btn_fit_box)
        self.btn_apply_fit = QPushButton("Apply Linear Fit")
        self.btn_apply_fit.setStyleSheet("background-color: #e67e22; color: white;")
        self.btn_apply_fit.clicked.connect(self.apply_linear_fit)
        l_ana.addWidget(self.btn_apply_fit)
        self.lbl_fit_result = QLabel("")
        self.lbl_fit_result.setWordWrap(True)
        self.lbl_fit_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l_ana.addWidget(self.lbl_fit_result)
        pages["analysis"].addWidget(gb_ana)

        # --- Saving: the file (folder, name), its metadata tokens, Auto-Save ---
        gb_file = SectionGroup("File")
        l_file = QVBoxLayout()
        gb_file.setLayout(l_file)
        l_file.addWidget(QLabel("Folder (in the data folder unless it's a full path):"))
        folder_row = QHBoxLayout()
        default_folder = self.app.config.get("global_default_save_folder", "Data") if self.app else "Data"
        self.ent_save_folder = QLineEdit(default_folder)
        folder_row.addWidget(self.ent_save_folder, 1)
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self.browse_save_folder)
        folder_row.addWidget(btn_browse)
        l_file.addLayout(folder_row)

        l_file.addWidget(QLabel("File name:"))
        self.chk_use_global_template = QCheckBox("Use the global template (Settings → Global Settings)")
        self.chk_use_global_template.setChecked(True)
        self.chk_use_global_template.stateChanged.connect(self.toggle_template_source)
        l_file.addWidget(self.chk_use_global_template)
        name_row = QHBoxLayout()
        self.ent_save_template = QLineEdit()
        if self.app:
            self.ent_save_template.setText(
                self.app.config.get("global_filename_template", "<Tab Name>_<Date>_<Time>")
            )
        self.ent_save_template.setEnabled(False)
        name_row.addWidget(self.ent_save_template, 1)
        self.btn_insert_token = QToolButton()
        self.btn_insert_token.setText("Insert")
        self.btn_insert_token.setToolTip(
            "Put a token in the file name at the cursor: it becomes the token's value."
        )
        self.btn_insert_token.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.insert_token_menu = QMenu(self.btn_insert_token)
        self.btn_insert_token.setMenu(self.insert_token_menu)
        self.btn_insert_token.setEnabled(False)  # on with the tab's own template
        name_row.addWidget(self.btn_insert_token)
        l_file.addLayout(name_row)
        self.lbl_file_preview = QLabel("")
        self.lbl_file_preview.setWordWrap(True)
        self.lbl_file_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_file_preview.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        l_file.addWidget(self.lbl_file_preview)
        pages["saving"].addWidget(gb_file)

        self.gb_tokens = SectionGroup("Metadata")
        self.tokens_outer_layout = QVBoxLayout()
        self.gb_tokens.setLayout(self.tokens_outer_layout)
        hint = QLabel(
            "Ticked tokens are written in the Excel file (Documentation sheet). Any token can also go "
            "in the file name (Insert)."
        )
        hint.setWordWrap(True)
        hint.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self.tokens_outer_layout.addWidget(hint)
        self.l_tokens = QGridLayout()
        self.l_tokens.setHorizontalSpacing(6)
        self.l_tokens.setColumnStretch(2, 1)
        self.tokens_outer_layout.addLayout(self.l_tokens)
        self.btn_add_tab_token = QPushButton("+ Add Token to This Tab")
        self.btn_add_tab_token.setToolTip(
            "A token only this tab has. Tokens for every tab: Settings → Global Settings."
        )
        self.btn_add_tab_token.clicked.connect(self.request_add_custom_token)
        self.tokens_outer_layout.addWidget(self.btn_add_tab_token)
        self.token_inputs = {}  # name -> its value box
        self.token_saved = {}  # name -> its "write in the Excel file" box
        self._own_tokens = set()  # names only this tab has (the rest are Settings → Global Settings')
        pages["saving"].addWidget(self.gb_tokens)

        gb_save = SectionGroup("Auto-Save")
        l_save = QVBoxLayout()
        gb_save.setLayout(l_save)
        mode_layout = QFormLayout()
        mode_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.combo_autosave = QComboBox()
        self.combo_autosave.addItems(["Off", "On Auto-Stop", "Every X Minutes"])
        mode_layout.addRow("Auto-Save:", self.combo_autosave)
        self.ent_autosave_min = QLineEdit("5.0")
        mode_layout.addRow("Every (min):", self.ent_autosave_min)
        l_save.addLayout(mode_layout)
        self.chk_save_on_pause = QCheckBox("Save when recording stops")
        self.chk_save_on_pause.setChecked(False)
        l_save.addWidget(self.chk_save_on_pause)
        self.combo_autosave.currentIndexChanged.connect(self.toggle_autosave_interval)
        self.toggle_autosave_interval()
        pages["saving"].addWidget(gb_save)

        self.refresh_tokens()
        self.ent_save_folder.textChanged.connect(self.update_file_preview)
        self.ent_save_template.textChanged.connect(self.update_file_preview)
        self.chk_use_global_template.stateChanged.connect(self.update_file_preview)

        # --- Notes ---
        gb_notes = SectionGroup("Experiment notes")
        l_notes = QVBoxLayout()
        gb_notes.setLayout(l_notes)
        self.txt_notes = QTextEdit()
        self.txt_notes.setMinimumHeight(220)
        l_notes.addWidget(self.txt_notes)
        pages["analysis"].addWidget(gb_notes)

        # --- This tab (also on the tab bar: + New Tab, and a right-click on a tab) ---
        gb_tab = SectionGroup("This tab")
        l_tab = QVBoxLayout()
        gb_tab.setLayout(l_tab)

        l_tab.addWidget(QLabel("New Tab Name:"))
        self.ent_new_tab = QLineEdit()
        l_tab.addWidget(self.ent_new_tab)

        btn_add_tab = QPushButton("Add Tab")
        btn_add_tab.clicked.connect(self.request_add_tab)
        l_tab.addWidget(btn_add_tab)

        btn_rename_tab = QPushButton("Rename Current Tab")
        btn_rename_tab.clicked.connect(self.request_rename_tab)
        l_tab.addWidget(btn_rename_tab)

        self.btn_save_tab = QPushButton("Save Tab Configuration")
        self.btn_save_tab.clicked.connect(self.save_tab_config)
        l_tab.addWidget(self.btn_save_tab)

        self.btn_load_tab = QPushButton("Load Tab Configuration")
        self.btn_load_tab.clicked.connect(self.load_tab_config_dialog)
        l_tab.addWidget(self.btn_load_tab)

        self.btn_close_tab = QPushButton("✖ Close Tab")
        self.btn_close_tab.setStyleSheet("background-color: #e74c3c; color: white;")
        self.btn_close_tab.clicked.connect(self.close_tab)
        l_tab.addWidget(self.btn_close_tab)
        pages["connect"].addWidget(gb_tab)

        for page_layout in pages.values():
            page_layout.addStretch()

        # --- Chart and readings table ---
        mid_widget = QWidget()
        mid_layout = QVBoxLayout(mid_widget)
        mid_layout.setContentsMargins(0, 0, 0, 0)
        self.mid_splitter = QSplitter(Qt.Orientation.Vertical)
        mid_layout.addWidget(self.mid_splitter)

        # Plot
        self.fig, self.ax_mass = plt.subplots(figsize=(8, 6))
        self.fig.patch.set_facecolor("white")
        self.ax_mass.set_facecolor("white")
        self.ax_flow = self.ax_mass.twinx()

        self.ax_mass.set_title(f"{self.tab_name} - Live Weight Data", color="black")
        self.ax_mass.set_xlabel("Time (minutes)", color="black")
        self.ax_mass.set_ylabel("Weight (g)", color="#2980b9")
        self.ax_mass.tick_params(axis="x", colors="black")
        self.ax_mass.tick_params(axis="y", labelcolor="#2980b9")
        self.ax_mass.grid(True, alpha=0.3, color="gray")

        self.ax_flow.set_ylabel("Flow Rate (g/min)", color="#c0392b")
        self.ax_flow.tick_params(axis="y", labelcolor="#c0392b")

        (self.line_mass,) = self.ax_mass.plot(
            [], [], marker="o", linestyle="-", color="#3498db", label="Mass"
        )
        (self.line_flow,) = self.ax_flow.plot([], [], marker="", linestyle="-", color="#e74c3c", label="Flow")
        (self.line_fit,) = self.ax_mass.plot(
            [], [], marker="", linestyle="--", color="#f1c40f", label="Linear Fit", linewidth=2.5
        )
        self.fig.tight_layout()

        self.canvas = FigureCanvasQTAgg(self.fig)
        self.mid_splitter.addWidget(self.canvas)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Timestamp", "Duration (min)", "Mass (g)", "Flow (g/min)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.mid_splitter.addWidget(self.table)
        self.mid_splitter.setSizes([600, 200])

        self.splitter.addWidget(mid_widget)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([320, 900])

        self.section_buttons = {}
        self._build_rail()
        self.open_section(DEFAULT_SECTION)

    # --- the run strip: status, live readings and what you press during a run ----------------------

    def _build_run_strip(self, main_layout):
        """State and live readings, then every action as a button. The buttons fill the rest of the
        row, and move to a row of their own when the window is too narrow for both."""
        readings = QWidget()
        info = QHBoxLayout(readings)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(20)
        self.lbl_state = QLabel()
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

        self.btn_record = action("", self.toggle_record)
        self.btn_tare = action("⚖ Tare", self.tare_balance, "Tare the balance")
        self.btn_save_excel = action("📊 Save to Excel", self.save_excel)
        self.btn_quick_save = action(
            "⚡ Quick Save",
            lambda: self.save_excel(quick_save=True),
            "Overwrite the last Auto-Save file without asking.",
        )
        self.btn_save_graph = action("🖼 Save Graph PNG", lambda: self.save_graph())
        self.btn_recover = action("↺ Recover Session", lambda: self.prompt_session_recovery())
        self.btn_clear = action("🗑 Clear Data", lambda: self.request_clear_data())

        self.run_strip = WrapRow(readings, self.run_buttons)
        self.run_strip.setObjectName("runStrip")
        self.run_strip.setStyleSheet(
            "#runStrip { border: 1px solid palette(mid); border-radius: 8px; background: palette(base); }"
        )
        self.run_strip.grid.setContentsMargins(12, 6, 12, 6)
        main_layout.addWidget(self.run_strip)
        self.update_button_text()
        self._update_run_strip()

    # --- saving this tab's settings a moment after a change (not only when the window closes) ----

    def _watch_settings(self):
        """A crash, a forced close or a restart used to lose every change made since the app
        opened: settings were written only when the window closed."""
        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(1500)
        self._settings_timer.timeout.connect(self.save_settings_now)
        line_edits = [
            self.ent_interval,
            self.ent_savgol_win,
            self.ent_savgol_poly,
            self.ent_filter_param,
            self.ent_rpm,
            self.ent_rollers,
            self.ent_auto_stop_min,
            self.ent_auto_stop_thresh,
            self.ent_fit_start,
            self.ent_fit_end,
            self.ent_save_folder,
            self.ent_save_template,
            self.ent_autosave_min,
            self.ent_xmin,
            self.ent_xmax,
            self.ent_ymin,
            self.ent_ymax,
            self.ent_flowmin,
            self.ent_flowmax,
        ]
        for widget in line_edits:
            widget.textChanged.connect(self.settings_changed)
        for widget in (
            self.chk_auto_x,
            self.chk_auto_y_mass,
            self.chk_auto_y_flow,
            self.chk_show_flow,
            self.chk_auto_stop,
            self.chk_use_global_template,
            self.chk_save_on_pause,
        ):
            widget.toggled.connect(self.settings_changed)
        for widget in (self.combo_filter, self.combo_xaxis, self.combo_autosave):
            widget.currentTextChanged.connect(self.settings_changed)
        self.txt_notes.textChanged.connect(self.settings_changed)

    @staticmethod
    def _show_limit(widget, text):
        """Auto-scale shows its limits in the boxes: not a change to save."""
        widget.blockSignals(True)
        try:
            widget.setText(text)
        finally:
            widget.blockSignals(False)

    def settings_changed(self, *_):
        timer = getattr(self, "_settings_timer", None)
        if timer is not None and not getattr(self, "_loading_settings", False):
            timer.start()

    def save_settings_now(self):
        if self.app is None or self not in self.app.tab_objects:  # closed meanwhile
            return
        self.save_tab_settings()
        self.app.save_config()

    def is_connected(self):
        """True while this tab's serial thread runs."""
        is_running = getattr(self.serial_thread, "isRunning", None)
        try:
            return bool(is_running and is_running())
        except RuntimeError:  # the thread object is already gone
            return False

    def _update_run_strip(self):
        """The status pill and the live readings above the chart (also called by the 2 Hz timer)."""
        worker = self.serial_thread
        connected = self.is_connected()
        if connected:
            where = f"{getattr(worker, 'port', '')} · {self.combo_brand.currentText()}"
            text, colour = (
                (f"● Recording · {where}", "#1e8449")
                if self.recording
                else (f"● Connected · {where}", "#1f6fbf")
            )
        elif self.recording:
            text, colour = "● Recording · not connected", "#b9770e"
        else:
            text, colour = "● Not connected", "#5f6368"
        if text != self._state_text:
            self._state_text, self._state_colour = text, colour
            self.lbl_state.setText(text)
            self.lbl_state.setStyleSheet(PILL_STYLE.format(colour))

        value = self._last_value
        unit = self._last_unit or "g"
        self.lbl_mass_value.setText(f"{value:.3f} {unit}" if connected and value is not None else "—")
        flow = self.flow_rates[-1] if self.flow_rates else None
        if isinstance(flow, (int, float)) and math.isfinite(flow):
            self.lbl_flow_value.setText(f"{flow:.4f} {unit}/min")
        else:
            self.lbl_flow_value.setText("—")
        seconds = int(self.times_sec[-1]) if self.times_sec else 0
        self.lbl_elapsed_value.setText(f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}")

    # --- the sections down the left (sections.py) -----------------------------------------------

    def _section_page(self, key):
        """An empty, scrolling page for one section; returns the layout to fill."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 2, 6, 2)
        layout.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        self.section_stack.addWidget(scroll)
        self._section_pages[key] = scroll
        return layout

    def _build_rail(self):
        on_color = self.palette().color(QPalette.ColorRole.Highlight).name()
        for key in SECTION_KEYS:
            btn = QToolButton()
            btn.setText(section_label(key))
            btn.setIcon(section_icon(key, on_color))
            btn.setIconSize(QSize(22, 22))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setCheckable(True)
            btn.setFixedWidth(68)
            btn.setToolTip(section_title(key))
            btn.clicked.connect(lambda checked=False, k=key: self.toggle_section(k))
            self.section_buttons[key] = btn
        self.apply_section_order()

    def apply_section_order(self):
        """Put the rail's buttons in the order from Settings → Section Order."""
        while self.rail_layout.count():
            self.rail_layout.takeAt(0)  # the buttons stay; only the layout's items go
        for key in section_order(self.app.config if self.app else {}):
            self.rail_layout.addWidget(self.section_buttons[key])
        self.rail_layout.addStretch()

    def toggle_section(self, key):
        """A rail button: open its section, or close the panel if it is the one already open."""
        self.open_section(None if key == self.current_section else key)

    def open_section(self, key):
        """Show this section beside the chart. None closes the panel, so the chart gets the width."""
        key = section_key(key) if isinstance(key, str) else key
        if key not in self._section_pages:
            key = None
        self.current_section = key
        for k, btn in self.section_buttons.items():
            btn.setChecked(k == key)
        if key is None:
            self.panel.hide()
            return
        self.lbl_panel_title.setText(section_title(key))
        self.section_stack.setCurrentWidget(self._section_pages[key])
        if self.panel.isHidden():
            self.panel.show()
            self.keep_panel_wide_enough()

    def keep_panel_wide_enough(self):
        """Give an open panel a usable width back if its divider left it narrower than its minimum."""
        sizes = self.splitter.sizes()
        total = sum(sizes)
        if len(sizes) == 2 and total and sizes[0] < self.panel.minimumWidth():
            width = 320 if total > 900 else self.panel.minimumWidth()
            self.splitter.setSizes([width, max(total - width, 1)])

    def token_names(self):
        """Every token this tab knows: the built-in ones, the global ones, then this tab's own."""
        names = ["Tab Name", "Date", "Time", "Start Date", "Start Time"]
        for t in self.app.config.get("global_tokens", []) if self.app else []:
            name = t.get("name", "").strip()
            if name and name not in names:
                names.append(name)
        for name in self.token_inputs:
            if name not in names:
                names.append(name)
        return names

    def refresh_local_token_buttons(self):
        """The Insert menu beside the file name."""
        self.insert_token_menu.clear()
        for tok in self.token_names():
            self.insert_token_menu.addAction(
                f"<{tok}>", lambda t=tok: self.ent_save_template.insert(f"<{t}>")
            )

    def refresh_tokens(self):
        """Rebuild the Metadata rows: the global tokens (Settings → Global Settings), then this tab's
        own. Values and ticks typed here are kept."""
        old_values = {k: v.text() for k, v in self.token_inputs.items()}
        old_saved = {k: c.isChecked() for k, c in self.token_saved.items()}
        while self.l_tokens.count():
            widget = self.l_tokens.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.token_inputs, self.token_saved = {}, {}

        global_names = []
        for t in self.app.config.get("global_tokens", []) if self.app else []:
            name = t.get("name", "").strip()
            if name and name not in global_names:
                global_names.append(name)
                self._add_token_row(name, old_values.get(name, t.get("value", "")), old_saved.get(name, True))
        for name, value in old_values.items():
            if name not in global_names and name in self._own_tokens:  # a removed global token goes
                self._add_token_row(name, value, old_saved.get(name, True), own=True)
        self._own_tokens &= set(self.token_inputs)
        self.refresh_local_token_buttons()
        self.update_file_preview()

    def _add_token_row(self, name, value, saved=True, own=False):
        row = self.l_tokens.rowCount()
        chk = QCheckBox()
        chk.setChecked(saved)
        chk.setToolTip(f"Write {name} in the Excel file (Documentation sheet)")
        ent = QLineEdit(value)
        ent.textChanged.connect(self.update_file_preview)
        ent.textChanged.connect(self.settings_changed)
        chk.toggled.connect(self.settings_changed)
        self.l_tokens.addWidget(chk, row, 0)
        self.l_tokens.addWidget(QLabel(name), row, 1)
        self.l_tokens.addWidget(ent, row, 2)
        if own:
            self._own_tokens.add(name)
            btn = QToolButton()
            btn.setText("✕")
            btn.setToolTip(f"Remove {name} from this tab")
            btn.clicked.connect(lambda _=False, n=name: self.remove_custom_token(n))
            self.l_tokens.addWidget(btn, row, 3)
        self.token_inputs[name] = ent
        self.token_saved[name] = chk

    def request_add_custom_token(self):
        from PyQt6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, "Add Token to This Tab", "Token name:")
        if ok and name.strip():
            name = name.strip()
            if name in self.token_inputs or name in ("Tab Name", "Date", "Time", "Start Date", "Start Time"):
                QMessageBox.warning(self, "Add Token", f"There is already a token called {name}.")
                return
            self.add_custom_token_ui(name, "")

    def add_custom_token_ui(self, name, value, saved=True):
        self._add_token_row(name, value, saved, own=True)
        self.refresh_local_token_buttons()
        self.update_file_preview()

    def remove_custom_token(self, name):
        if name in self.token_inputs:
            self.token_inputs.pop(name)
            self.token_saved.pop(name, None)
            self._own_tokens.discard(name)
            self.refresh_tokens()

    def update_file_preview(self, *_):
        """Saving > File: the name the next Excel file gets."""
        label = getattr(self, "lbl_file_preview", None)
        if label is None or not hasattr(self, "chk_use_global_template"):
            return
        try:
            path = self.next_file_path()
        except Exception:  # a half-typed folder or template: no preview, no error
            log.debug("No file-name preview for %s", self.tab_name, exc_info=True)
            path = ""
        label.setText(f"Next file: {os.path.normpath(path)}" if path else "")

    def refresh_com_ports(self):
        previous = self.combo_com.currentText()
        nothing_chosen = self.combo_com.currentIndex() == -1 and self.combo_com.count() > 0
        ports = available_ports()
        self.combo_com.clear()
        if ports:
            self.combo_com.addItems(ports)
            if previous in ports:
                self.combo_com.setCurrentText(previous)
            elif nothing_chosen:
                self.combo_com.setCurrentIndex(-1)  # still waiting for the user to pick one
        else:
            self.combo_com.addItem("No Ports Found")

    def port_choices(self):
        """The ports listed in this tab's port box."""
        items = [self.combo_com.itemText(i) for i in range(self.combo_com.count())]
        return [p for p in items if p and p != "No Ports Found"]

    def show_missing_port(self, port, other_cable=False):
        """The saved port isn't on this computer, or now has another balance's cable on it: pick
        nothing and say so (no auto-connect)."""
        self.combo_com.setCurrentIndex(-1)
        if other_cable:
            self.combo_com.setPlaceholderText(f"{port} has another cable: choose a port")
            self.lbl_status.setText(
                f"Status: {port} now has a different cable on it, not this balance's. Choose the "
                "balance's port, then Connect."
            )
        else:
            self.combo_com.setPlaceholderText(f"{port} isn't here: choose a port")
            self.lbl_status.setText(
                f"Status: {port} isn't on this computer. Choose the balance's port, then Connect."
            )
        self.lbl_status.setStyleSheet("color: #e67e22; font-weight: bold;")

    def toggle_flow_axis(self):
        self.ax_flow.set_visible(self.chk_show_flow.isChecked())
        self.canvas.draw()

    def on_filter_change(self, choice):
        if choice in ["Mean", "Median"]:
            self.lbl_filter_param.setText("Window Size (samples):")
            if choice == "Mean":
                self.ent_filter_param.setText("20")
        elif choice == "EMA":
            self.lbl_filter_param.setText("Alpha (0.01 - 1.0):")
            self.ent_filter_param.setText("0.1")
        elif choice == "Butterworth":
            self.lbl_filter_param.setText("Cutoff Freq (Hz):")
            self.ent_filter_param.setText("0.01")
        elif choice == "Adaptive":
            self.lbl_filter_param.setText("Window (Auto-calculated)")

    def connect_serial(self, auto=False):
        port = self.combo_com.currentText()
        if not port or port == "No Ports Found":
            if not auto:
                QMessageBox.critical(self, "Error", "Invalid COM Port.")
            return

        if self.serial_thread and self.serial_thread.isRunning():
            self.serial_thread.stop()
            self.serial_thread.wait()

        other = self.app.tab_using_port(port, exclude=self) if self.app else None
        if other is not None:
            message = f"{port} is already in use by the tab {other.tab_name!r}."
            self.lbl_status.setText(f"Status: {message}")
            self.lbl_status.setStyleSheet("color: #e74c3c;")
            if not auto:
                QMessageBox.warning(self, "Port in use", message + "\n\nDisconnect that tab first.")
            return

        baud = 9600
        brand = self.combo_brand.currentText()

        self.serial_thread = SerialWorker(port, baud, brand)
        if hasattr(self.serial_thread, "error_msg"):
            self.lbl_status.setText("Status: Connection Failed")
            self.lbl_status.setStyleSheet("color: #e74c3c;")
            if not auto:
                QMessageBox.critical(self, "Error", f"Could not connect:\n{self.serial_thread.error_msg}")
            return

        self.serial_thread.data_received.connect(self.on_data_received)
        self.serial_thread.start()

        self.lbl_status.setText(f"Status: Connected ({port})")
        self.lbl_status.setStyleSheet("color: #2ecc71; font-weight: bold;")
        self.btn_connect.setText("Connected")
        self.btn_connect.setStyleSheet("background-color: #2ecc71; color: white;")

        if self.app:
            self.app.save_connection(self.tab_name, brand, port)

    # --- Detect: which balance is on this port? (detect.py) --------------------------------------

    CAPTURE_SECONDS = 10

    def request_detect(self):
        """The Detect button. With Shift held, record what the balance sends instead."""
        shift = QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier
        self.detect_brand(capture=bool(shift))

    def detect_brand(self, capture=False):
        """Check the chosen port in the background, then offer the brand found."""
        port = self.combo_com.currentText()
        if not port or port == "No Ports Found":
            QMessageBox.information(self, "Detect", "Choose the balance's port first.")
            return
        if self.recording:
            QMessageBox.warning(self, "Detect", "Stop recording first: Detect needs the port to itself.")
            return
        other = self.app.tab_using_port(port, exclude=self) if self.app else None
        if other is not None:
            QMessageBox.warning(
                self, "Detect", f"{port} is in use by the tab {other.tab_name!r}. Disconnect that tab first."
            )
            return
        was_connected = bool(self.serial_thread and self.serial_thread.isRunning())
        if was_connected:
            self.disconnect_serial()

        stop = threading.Event()
        detector = Detector(port, cancelled=stop.is_set)
        seconds = self.CAPTURE_SECONDS

        def job(progress):
            try:
                return detector.capture(seconds, progress) if capture else detector.run(progress)
            except DetectionCancelled:
                return None
            except (serial.SerialException, OSError) as e:
                return OSError(f"Couldn't open {port}: {e}")

        self.btn_detect.setEnabled(False)
        self.btn_connect.setEnabled(False)
        self.lbl_status.setText(f"Status: Detecting on {port}...")
        self.lbl_status.setStyleSheet("color: #3498db; font-weight: bold;")
        progress = QProgressDialog("Detect: starting...", "Cancel", 0, 0, self)
        progress.setWindowTitle("Detect balance")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.canceled.connect(stop.set)
        self._detect_progress = progress
        task = _Task(job, self)
        task.progress.connect(progress.setLabelText)
        task.done.connect(lambda result: self._detection_done(result, port, was_connected))
        self._detect_task = task
        task.start()
        progress.show()

    def _detection_done(self, result, port, was_connected):
        """Back on the GUI thread: show what Detect found and act on the answer."""
        if self._detect_progress is not None:
            self._detect_progress.reset()
            self._detect_progress.close()
            self._detect_progress = None
        self._detect_task = None
        self.btn_detect.setEnabled(True)
        self.btn_connect.setEnabled(True)
        self.lbl_status.setText("Status: Disconnected")
        self.lbl_status.setStyleSheet("color: gray;")
        choice = "close"
        if isinstance(result, Exception):
            QMessageBox.warning(self, "Detect", f"Couldn't check {port}:\n{result}")
        elif result is not None:  # None: cancelled
            sample = None
            if result.heard_anything:
                try:
                    sample = save_sample(result, port)
                except OSError:
                    log.warning("Couldn't save what %s sent", port, exc_info=True)
            choice = self._detection_choice(result, port, sample)
        self._apply_detection(result, choice, was_connected)

    def _detection_choice(self, result, port, sample_path):
        """Show what Detect found. "use", "guide" or "close"."""
        box = QMessageBox(self)
        box.setWindowTitle("Detect balance")
        if result.brand:
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(f"<b>{port}: {result.brand}</b> ({'certain' if result.certain else 'best guess'})")
        else:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(f"<b>{port}: no brand the app can use as it is</b>")
        details = [
            result.summary,
            "Sent: " + ("; ".join(result.sent) if result.sent else "nothing, it only listened."),
        ]
        if sample_path:
            details.append(f"What the balance sent is saved in {sample_path}")
        box.setInformativeText("\n\n".join(details))
        use = None
        if result.brand:
            use = box.addButton(f"Use {result.brand} and Connect", QMessageBox.ButtonRole.AcceptRole)
        guide = box.addButton(f"Open Guide: {result.guide}", QMessageBox.ButtonRole.ActionRole)
        close = box.addButton(QMessageBox.StandardButton.Close)
        box.setDefaultButton(use or close)
        box.exec()
        clicked = box.clickedButton()
        if use is not None and clicked is use:
            return "use"
        return "guide" if clicked is guide else "close"

    def _apply_detection(self, result, choice, was_connected):
        if choice == "use" and result is not None and result.brand:
            self.combo_brand.setCurrentText(result.brand)
            self.connect_serial()
            return
        if choice == "guide" and result is not None and self.app is not None:
            self.app.tabs.setCurrentWidget(self.app.settings_tab)
            self.app.settings_tab.show_guide(result.guide)
        if was_connected:
            self.connect_serial(auto=True)  # back as it was before Detect

    def disconnect_serial(self):
        if self.serial_thread:
            self.serial_thread.stop()
            self.serial_thread.wait()
            self.serial_thread = None
        self.lbl_status.setText("Status: Disconnected")
        self.lbl_status.setStyleSheet("color: gray;")
        self.btn_connect.setText("Connect")
        self.btn_connect.setStyleSheet("background-color: #3498db; color: white; font-weight: bold;")

    def on_data_received(self, value, unit, read_time=None):
        """A reading from the serial thread. read_time is when the line arrived (time.time())."""
        self._last_value = value
        self._last_unit = unit or self._last_unit
        if not self.recording:
            return
        if read_time is None:
            read_time = time.time()

        try:
            intrvl = float(self.ent_interval.text())
        except ValueError:
            intrvl = 1.0

        curr = read_time - self.start_time
        if curr < 0:
            return  # read just before Start Recording was pressed
        if (curr - self.last_recorded_time >= intrvl) or len(self.times_sec) == 0:
            self.last_recorded_time = curr

            self.times_sec.append(curr)
            self.times_min.append(curr / 60.0)
            self.weights.append(value)

            ts = datetime.datetime.fromtimestamp(read_time).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            self.timestamps.append(ts)

            try:
                is_new = not os.path.exists(self.backup_path)
                with open(self.backup_path, "a", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    if is_new:
                        writer.writerow(["Timestamp", "Duration (min)", "Mass (g)", "Flow Rate (g/min)"])
                    writer.writerow([ts, round(curr / 60.0, 5), value, ""])
            except OSError:
                # Recording carries on, but crash protection is off: say so once.
                if not getattr(self, "_backup_error_logged", False):
                    log.error("Couldn't write the backup file %s", self.backup_path, exc_info=True)
                    self._backup_error_logged = True
                    self.lbl_status.setText("Status: Backup file can't be written (see log)")
                    self.lbl_status.setStyleSheet("color: #e74c3c; font-weight: bold;")

            self.unsaved_changes = True
            if self.app:
                self.app.set_unsaved_state(self.tab_name, True)

            if not self.unit_set:
                self.current_unit = unit
                self.unit_set = True

    def update_gui_components(self):
        if self.current_section == "saving":
            self.update_file_preview()  # <Time> and the like move on
        self._update_run_strip()
        n = len(self.times_sec)
        n_items = self.table.rowCount()
        needs_redraw = False

        if n > getattr(self, "last_flow_calc_n", 0):
            self.calculate_flows()
            self.last_flow_calc_n = n
            needs_redraw = True
            self._update_run_strip()  # show the new flow rate now, not on the next tick

            if self.recording and self.chk_auto_stop.isChecked():
                if len(self.flow_rates) > 0 and self.flow_rates[-1] is not None:
                    current_flow = self.flow_rates[-1]
                    try:
                        thresh = float(self.ent_auto_stop_thresh.text())
                    except ValueError:
                        thresh = 0.1

                    if abs(current_flow) > thresh:
                        self.last_activity_time = time.time()
                    else:
                        try:
                            stop_min = float(self.ent_auto_stop_min.text())
                        except ValueError:
                            stop_min = 5.0
                        if time.time() - getattr(self, "last_activity_time", time.time()) > (stop_min * 60.0):
                            self.toggle_record()
                            self.txt_notes.append(
                                f"\n[Auto-Stop] Triggered at {datetime.datetime.now().strftime('%H:%M:%S')} due to flow rate < {thresh} for {stop_min} min."
                            )

                            if self.combo_autosave.currentText() == "On Auto-Stop":
                                self.save_excel(auto=True)
                                self.txt_notes.append("[Auto-Save] Data saved to Data folder automatically.")

            if self.recording and self.combo_autosave.currentText() == "Every X Minutes":
                try:
                    autosave_interval = float(self.ent_autosave_min.text())
                except ValueError:
                    autosave_interval = 5.0

                if len(self.times_sec) > 0:
                    elapsed_min = self.times_sec[-1] / 60.0
                    last_autosave = getattr(self, "last_autosave_min", 0.0)
                    if (elapsed_min - last_autosave) >= autosave_interval:
                        self.save_excel(auto=True)
                        self.last_autosave_min = elapsed_min
        if needs_redraw or n > n_items:
            try:
                # Update plot
                f_v = []
                if len(self.times_min) > 0:
                    if self.combo_xaxis.currentText() == "Timestamp":
                        x_data = self.get_wall_clock_data()
                        self.ax_mass.set_xlabel("Elapsed Timestamp (min)")
                    else:
                        x_data = self.times_min
                        self.ax_mass.set_xlabel("Duration (min)")

                    self.line_mass.set_data(list(x_data), list(self.weights))

                    f_v = [f for f in self.flow_rates if f is not None]
                    if self.chk_show_flow.isChecked() and len(f_v) > 0:
                        t_v = [x_data[i] for i in range(len(x_data)) if self.flow_rates[i] is not None]
                        self.line_flow.set_data(list(t_v), list(f_v))

                if self.unit_set:
                    self.ax_mass.set_ylabel(f"Weight ({self.current_unit})")

                if (
                    self.chk_auto_x.isChecked()
                    or self.chk_auto_y_mass.isChecked()
                    or self.chk_auto_y_flow.isChecked()
                ):
                    self.ax_mass.relim()
                    if self.chk_auto_x.isChecked():
                        self.ax_mass.autoscale(enable=True, axis="x", tight=None)
                    if self.chk_auto_y_mass.isChecked():
                        self.ax_mass.autoscale(enable=True, axis="y", tight=None)
                    if self.chk_show_flow.isChecked() and len(f_v) > 0:
                        self.ax_flow.relim()
                        if self.chk_auto_y_flow.isChecked():
                            self.ax_flow.autoscale(enable=True, axis="y", tight=None)

                    xl = self.ax_mass.get_xlim()
                    yl = self.ax_mass.get_ylim()
                    if self.chk_auto_x.isChecked():
                        self._show_limit(self.ent_xmin, str(round(xl[0], 2)))
                        self._show_limit(self.ent_xmax, str(round(xl[1], 2)))
                    if self.chk_auto_y_mass.isChecked():
                        self._show_limit(self.ent_ymin, str(round(yl[0], 2)))
                        self._show_limit(self.ent_ymax, str(round(yl[1], 2)))

                    if self.chk_show_flow.isChecked() and len(f_v) > 0:
                        fl = self.ax_flow.get_ylim()
                        if self.chk_auto_y_flow.isChecked():
                            self._show_limit(self.ent_flowmin, str(round(fl[0], 2)))
                            self._show_limit(self.ent_flowmax, str(round(fl[1], 2)))

                self.canvas.draw_idle()

                # Update Table
                start_idx = n_items
                self.table.setRowCount(n)
                for i in range(start_idx, n):
                    if i < len(self.flow_rates) and self.flow_rates[i] is not None:
                        flow_str = f"{self.flow_rates[i]:.4f}"
                    else:
                        flow_str = ""
                    self.table.setItem(i, 0, QTableWidgetItem(self.timestamps[i].split(" ")[1]))
                    self.table.setItem(i, 1, QTableWidgetItem(f"{self.times_min[i]:.3f}"))
                    self.table.setItem(i, 2, QTableWidgetItem(f"{self.weights[i]:.3f}"))
                    self.table.setItem(i, 3, QTableWidgetItem(flow_str))

                if n > 0:
                    self.table.scrollToBottom()
            except Exception:
                # A drawing problem shouldn't stop recording; log it once per tab.
                if not getattr(self, "_redraw_error_logged", False):
                    log.warning("Couldn't update the chart or table for %s", self.tab_name, exc_info=True)
                    self._redraw_error_logged = True

    def toggle_record(self):
        import datetime

        if not self.recording:
            if len(self.times_sec) == 0:
                self.start_time = time.time()
                self.session_start_time = datetime.datetime.now()
                self.last_autosave_min = 0.0
            if hasattr(self, "wall_clock_min"):
                self.wall_clock_min.clear()
            self.recording = True
            self.last_activity_time = time.time()
            self.ax_mass.set_title(f"{self.tab_name} - Live Weight Data (RECORDING)", color="black")
            self.update_button_text()
        else:
            self.recording = False
            self.ax_mass.set_title(f"{self.tab_name} - Live Weight Data (PAUSED)", color="black")
            self.update_button_text()

            if hasattr(self, "chk_save_on_pause") and self.chk_save_on_pause.isChecked():
                self.save_excel(auto=True)
                self.txt_notes.append("[Auto-Save] Data saved automatically upon pause.")
        self.canvas.draw_idle()

    def tare_balance(self):
        if self.serial_thread:
            self.serial_thread.send_tare()

    def request_clear_data(self):
        """The Clear Data button: ask first if the readings aren't saved to Excel."""
        if self._ok_to_drop_readings("Clear Data", "Clear the readings in this tab and start a new run?"):
            self.clear_data()

    def clear_data(self):
        self.times_sec.clear()
        self.times_min.clear()
        self.weights.clear()
        self.timestamps.clear()
        self.flow_rates.clear()
        if hasattr(self, "wall_clock_min"):
            self.wall_clock_min.clear()
        self.start_time = time.time()
        import datetime

        self.session_start_time = datetime.datetime.now()
        self.last_activity_time = time.time()
        self.last_recorded_time = 0.0
        self.last_flow_calc_n = 0
        self.last_saved_filepath = None
        self.unsaved_changes = False
        if self.app:
            self.app.set_unsaved_state(self.tab_name, False)

        self.line_mass.set_data([], [])
        self.line_flow.set_data([], [])
        self.clear_fit_drawing()

        self.table.setRowCount(0)

    def apply_axis_limits(self):
        if not self.chk_auto_x.isChecked():
            try:
                self.ax_mass.set_xlim(float(self.ent_xmin.text()), float(self.ent_xmax.text()))
            except ValueError:
                pass  # limits not filled in (yet): keep automatic
        if not self.chk_auto_y_mass.isChecked():
            try:
                self.ax_mass.set_ylim(float(self.ent_ymin.text()), float(self.ent_ymax.text()))
            except ValueError:
                pass  # limits not filled in (yet): keep automatic
        if not self.chk_auto_y_flow.isChecked() and self.chk_show_flow.isChecked():
            try:
                self.ax_flow.set_ylim(float(self.ent_flowmin.text()), float(self.ent_flowmax.text()))
            except ValueError:
                pass  # limits not filled in (yet): keep automatic
        self.canvas.draw_idle()

    def manual_apply_filters(self):
        self.last_flow_calc_n = -1
        self.update_gui_components()

    # --- the fit range: typed in, or boxed on the chart ---------------------------------------------

    def _x_shown(self):
        """The x of each reading as the chart shows it (Duration or Timestamp minutes)."""
        if self.combo_xaxis.currentText() == "Timestamp":
            x = list(self.get_wall_clock_data())
            if len(x) == len(self.times_min):
                return x
        return list(self.times_min)

    def toggle_fit_box(self, on):
        for cid in getattr(self, "_fit_cids", []):
            self.canvas.mpl_disconnect(cid)
        self._fit_cids = []
        self._fit_x0 = None
        if on:
            self._fit_cids = [
                self.canvas.mpl_connect("button_press_event", self._fit_press),
                self.canvas.mpl_connect("motion_notify_event", self._fit_motion),
                self.canvas.mpl_connect("button_release_event", self._fit_release),
            ]
            self.canvas.setCursor(Qt.CursorShape.CrossCursor)
            self.lbl_fit_result.setText("Drag across the chart over the readings to fit.")
        else:
            self.canvas.unsetCursor()

    def _on_chart(self, event):
        return event.inaxes in (self.ax_mass, self.ax_flow) and event.xdata is not None

    def _fit_press(self, event):
        if event.button != 1 or not self._on_chart(event):
            return
        self._fit_x0 = self._fit_x1 = event.xdata
        self._show_fit_span(event.xdata, event.xdata)

    def _fit_motion(self, event):
        if self._fit_x0 is None or not self._on_chart(event):
            return
        self._fit_x1 = event.xdata
        self._show_fit_span(self._fit_x0, self._fit_x1)

    def _fit_release(self, event):
        if self._fit_x0 is None:
            return
        if self._on_chart(event):
            self._fit_x1 = event.xdata
        start, end = sorted((self._fit_x0, self._fit_x1))
        self._fit_x0 = None
        self.btn_fit_box.setChecked(False)  # one box per press of the button
        self.fit_range_from_box(start, end)

    def fit_range_from_box(self, start, end):
        """A box drawn from start to end (in the chart's x): fill Fit Start/End, then fit."""
        inside = [i for i, x in enumerate(self._x_shown()) if start <= x <= end]
        if len(inside) < 2:
            self._show_fit_span(None, None)
            self.lbl_fit_result.setText("Fewer than 2 readings in that box: drag over more of the line.")
            return False
        self.ent_fit_start.setText(f"{round(self.times_min[inside[0]], 3):g}")
        self.ent_fit_end.setText(f"{round(self.times_min[inside[-1]], 3):g}")
        self.apply_linear_fit()
        return True

    def _show_fit_span(self, start, end):
        """Shade the fit range on the chart (None: no shading). An artist, not a patch, so
        auto-scale doesn't stretch the axis to it."""
        span = getattr(self, "fit_span", None)
        if span is not None:
            try:
                span.remove()
            except (ValueError, NotImplementedError):
                pass
            self.fit_span = None
        if start is not None and end is not None:
            rect = Rectangle(
                (start, 0),
                end - start,
                1,
                transform=self.ax_mass.get_xaxis_transform(),
                facecolor="#f1c40f",
                edgecolor="#f39c12",
                alpha=0.2,
                zorder=0,
            )
            self.fit_span = self.ax_mass.add_artist(rect)
        self.canvas.draw_idle()

    def clear_fit_drawing(self, *_):
        self.line_fit.set_data([], [])
        self._show_fit_span(None, None)
        if hasattr(self, "lbl_fit_result"):
            self.lbl_fit_result.setText("")

    def apply_linear_fit(self):
        if len(self.times_min) < 2:
            return
        try:
            start_min = float(self.ent_fit_start.text())
            end_min = float(self.ent_fit_end.text())
        except ValueError:
            self.lbl_fit_result.setText("Fit Start and Fit End need numbers (minutes).")
            return

        valid_indices = [i for i, t in enumerate(self.times_min) if start_min <= t <= end_min]
        if len(valid_indices) < 2:
            self.lbl_fit_result.setText("Fewer than 2 readings between Fit Start and Fit End.")
            return

        x_vals = [self.times_min[i] for i in valid_indices]
        y_vals = [self.weights[i] for i in valid_indices]
        x_shown = self._x_shown()  # draw where the chart shows these readings (Timestamp axis too)

        try:
            slope, intercept, r_value, p_value, std_err = scipy.stats.linregress(x_vals, y_vals)
            fit_y = [slope * x + intercept for x in x_vals]
            self.line_fit.set_data([x_shown[i] for i in valid_indices], fit_y)
            self._show_fit_span(x_shown[valid_indices[0]], x_shown[valid_indices[-1]])
            unit = self.current_unit if getattr(self, "unit_set", False) else "g"
            self.lbl_fit_result.setText(
                f"{x_vals[0]:.2f} to {x_vals[-1]:.2f} min, {len(x_vals)} readings\n"
                f"Slope {slope:.4f} {unit}/min · R² {r_value**2:.4f}"
            )

            note = f"\n[Linear Fit: {start_min} to {end_min} min] Avg Flow Rate: {slope:.4f} g/min | R²: {r_value**2:.4f}"
            self.txt_notes.append(note)
            self.unsaved_changes = True
            if self.app:
                self.app.set_unsaved_state(self.tab_name, True)
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))

    def log_calibration(self):
        try:
            rpm = float(self.ent_rpm.text())
        except ValueError:
            return QMessageBox.critical(self, "Error", "Invalid RPM.")
        if len(self.flow_rates) == 0 or len(self.times_sec) == 0:
            return

        current_time = self.times_sec[-1]
        stable_flows = []
        for i in range(len(self.times_sec) - 1, -1, -1):
            if self.flow_rates[i] is not None:
                if current_time - self.times_sec[i] <= 30.0:
                    stable_flows.append(self.flow_rates[i])
                else:
                    break

        if not stable_flows:
            return
        flow = sum(stable_flows) / len(stable_flows)

        cal_path = os.path.join(
            os.getcwd(), "Data Backups", f"{self.tab_name.replace(' ', '_')}_Calibration.csv"
        )
        is_new = not os.path.exists(cal_path)

        try:
            with open(cal_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if is_new:
                    writer.writerow(
                        ["Timestamp", "Pump RPM", "Avg Flow Rate (g/min)", "Averaging Window (s)"]
                    )
                ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                writer.writerow([ts, rpm, round(flow, 4), "30.0"])
            QMessageBox.information(self, "Success", f"Logged: {round(flow, 4)} g/min")
        except OSError as e:
            log.exception("Couldn't write the calibration file %s", cal_path)
            QMessageBox.critical(self, "Error", f"Couldn't save the calibration point:\n{e}")

    def browse_save_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Select Save Folder", self.ent_save_folder.text().strip()
        )
        if folder:
            self.ent_save_folder.setText(folder)

    def toggle_autosave_interval(self):
        self.ent_autosave_min.setEnabled(self.combo_autosave.currentText() == "Every X Minutes")

    def toggle_template_source(self):
        use_global = self.chk_use_global_template.isChecked()
        self.ent_save_template.setEnabled(not use_global)
        self.btn_insert_token.setEnabled(not use_global)
        if use_global and self.app:
            self.ent_save_template.setText(
                self.app.config.get("global_filename_template", "<Tab Name>_<Date>_<Time>")
            )

    def close_tab(self):
        if self.recording:
            QMessageBox.warning(self, "Warning", "Stop recording before closing.")
            return
        if not self._ok_to_drop_readings("Close Tab", "Close this tab?"):
            return
        if self.app:
            self.app.close_tab(self)

    def _ok_to_drop_readings(self, title, question):
        """Ask before throwing away readings that aren't in an Excel file yet."""
        if not (self.unsaved_changes and self.times_sec):
            return True
        if self.app is not None and not self.app.ask_before_closing:
            return True
        answer = QMessageBox.question(
            self,
            title,
            f"{question}\n\n{self.tab_name} has {len(self.times_sec)} readings that aren't saved to Excel. "
            "They stay in the backup file, and Recover Session can bring them back.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def request_add_tab(self):
        if self.app:
            self.app.add_tab(self.ent_new_tab.text())
            self.ent_new_tab.clear()

    def request_rename_tab(self):
        if self.app:
            self.app.rename_tab()
