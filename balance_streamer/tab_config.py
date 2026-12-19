"""Saving and loading a tab's settings, in the app config and as named configurations."""

import datetime

from PyQt6.QtCore import QByteArray
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import fitting

# The tab's dividers: saved per computer in window_state.json (see main_window.py). Older
# versions kept them in config.json under the same names.
SPLITTERS = {"splitter_state": "splitter", "mid_splitter_state": "mid_splitter"}


class TabConfigMixin:
    """Part of BalanceTab: saving and loading a tab's settings, in the app config and as named configurations."""

    def layout_state(self):
        """This tab's dividers and open section ("" = panel closed), for window_state.json."""
        state = {
            key: getattr(self, attr).saveState().toHex().data().decode() for key, attr in SPLITTERS.items()
        }
        state["section"] = self.current_section or ""
        return state

    def restore_layout(self, layout):
        for key, attr in SPLITTERS.items():
            if isinstance(layout.get(key), str):
                getattr(self, attr).restoreState(QByteArray.fromHex(layout[key].encode()))
        # restoreState also brings back the saved "collapsible" flag, and 1.8's three-column divider
        # (left column, chart, right column) had it on: the panel could be dragged shut and stay shut.
        self.splitter.setChildrenCollapsible(False)
        section = layout.get("section")
        if isinstance(section, str):  # only this computer's own layout has it; older ones keep the default
            self.open_section(section or None)
        if self.current_section is not None:
            self.keep_panel_wide_enough()

    def save_tab_settings(self):
        if not self.app:
            return
        kb = self.app.config.get("known_balances", {})
        if self.tab_name not in kb:
            kb[self.tab_name] = {
                "brand": self.combo_brand.currentText(),
                "port": self.combo_com.currentText(),
                "unsaved": False,
            }
        old = kb[self.tab_name].get("settings") or {}
        settings = self.settings_dict()
        kb[self.tab_name]["settings"] = dict(
            settings,
            col_widths=[self.table.columnWidth(i) for i in range(self.table.columnCount())],
        )
        self._settings_seen = settings  # what config.json has from this tab: see follow_config
        # The dividers are now saved per computer; keep any old values for older versions.
        for key in SPLITTERS:
            if key in old:
                kb[self.tab_name]["settings"][key] = old[key]

    def settings_dict(self):
        """Every setting of this tab, as kept in config.json: for the open tab (known_balances) and
        for Save Tab Configuration (saved_tabs). One list, so the two can't drift apart."""
        settings = {
            "interval": self.ent_interval.text(),
            "savgol_win": self.ent_savgol_win.text(),
            "savgol_poly": self.ent_savgol_poly.text(),
            "filter_type": self.combo_filter.currentText(),
            "filter_param": self.ent_filter_param.text(),
            "rpm": self.ent_rpm.text(),
            "rollers": self.ent_rollers.text(),
            "do_auto_scale_x": self.chk_auto_x.isChecked(),
            "do_auto_scale_y_mass": self.chk_auto_y_mass.isChecked(),
            "do_auto_scale_y_flow": self.chk_auto_y_flow.isChecked(),
            "show_flow": self.chk_show_flow.isChecked(),
            "x_axis": self.combo_xaxis.currentText(),
            "do_auto_stop": self.chk_auto_stop.isChecked(),
            "auto_stop_min": self.ent_auto_stop_min.text(),
            "auto_stop_thresh": self.ent_auto_stop_thresh.text(),
            "fit_start": self.ent_fit_start.text(),
            "fit_end": self.ent_fit_end.text(),
            "fit_model": self.combo_fit_model.currentText(),
            "fit_custom": self.ent_fit_custom.text(),
            "steady_tol": self.ent_steady_tol.text(),
            "steady_min": self.ent_steady_min.text(),
            "density": self.ent_density.text(),
            "capacity_g": self.ent_capacity.text(),
            "warn_pct": self.ent_warn_pct.text(),
            "alert_pct": self.ent_alert_pct.text(),
            "load_alerts": self.chk_load_alerts.isChecked(),
            "experiment_notes": self.txt_notes.toPlainText(),
            "save_folder": self.ent_save_folder.text().strip(),
            "use_global_template": self.chk_use_global_template.isChecked(),
            "save_template": self.ent_save_template.text(),
            "autosave_mode": self.combo_autosave.currentText(),
            "autosave_min": self.ent_autosave_min.text(),
            "save_on_pause": self.chk_save_on_pause.isChecked(),
            "xmin": self.ent_xmin.text(),
            "xmax": self.ent_xmax.text(),
            "ymin": self.ent_ymin.text(),
            "ymax": self.ent_ymax.text(),
            "flowmin": self.ent_flowmin.text(),
            "flowmax": self.ent_flowmax.text(),
        }
        if hasattr(self, "token_inputs"):
            settings.update(self.token_settings())
        return settings

    def token_settings(self):
        """This tab's metadata for config.json: the values, which are ticked (written in the Excel
        file), and which tokens are the tab's own (the others come from Settings → Global Settings)."""
        return {
            "tab_tokens": {k: v.text() for k, v in self.token_inputs.items()},
            "tab_tokens_saved": {k: c.isChecked() for k, c in self.token_saved.items()},
            "tab_own_tokens": sorted(self._own_tokens),
            "tab_token_choices": {
                k: list(v) for k, v in self._token_choices.items() if k in self.token_inputs
            },
        }

    def load_token_settings(self, settings):
        """The opposite of ``token_settings``. Settings from before 2.2 don't say which tokens are
        the tab's own, so every one that isn't global is kept as the tab's own."""
        choices = settings.get("tab_token_choices")
        if isinstance(choices, dict):  # before the values, so they can be picked from the lists
            lists = {
                str(k): [str(c).strip() for c in v if str(c).strip()]
                for k, v in choices.items()
                if isinstance(v, list)
            }
            lists = {k: v for k, v in lists.items() if v}
            if lists != self._token_choices:
                self._token_choices = lists
                self.refresh_tokens()
        own = settings.get("tab_own_tokens")
        saved = settings.get("tab_tokens_saved")
        saved = saved if isinstance(saved, dict) else {}
        for name, val in settings["tab_tokens"].items():
            if name in self.token_inputs:
                self.token_inputs[name].setText(val)
                if name in saved:
                    self.token_saved[name].setChecked(bool(saved[name]))
            elif not isinstance(own, list) or name in own:
                self.add_custom_token_ui(name, val, bool(saved.get(name, True)))

    def load_tab_settings(self):
        if not self.app:
            return
        self._loading_settings = True  # not a change to save
        try:
            self._load_tab_settings()
        finally:
            self._loading_settings = False
        self._settings_seen = self.settings_dict()

    def _load_tab_settings(self):
        kb = self.app.config.get("known_balances", {})
        # Dividers: this computer's own, or else the ones an older version saved in config.json.
        old = kb.get(self.tab_name, {}).get("settings") or {}
        self.restore_layout(self.app.tab_layout(self.tab_name) or old)
        settings = kb.get(self.tab_name, {}).get("settings")
        if isinstance(settings, dict):
            self.apply_tab_settings(settings)

    TOKEN_KEYS = ("tab_tokens", "tab_tokens_saved", "tab_own_tokens", "tab_token_choices")

    def apply_tab_settings(self, settings):
        """Show these settings in the tab's boxes (only the keys given)."""
        if "interval" in settings:
            self.ent_interval.setText(settings["interval"])
        if "savgol_win" in settings:
            self.ent_savgol_win.setText(settings["savgol_win"])
        if "savgol_poly" in settings:
            self.ent_savgol_poly.setText(settings["savgol_poly"])
        if "filter_type" in settings:
            self.combo_filter.setCurrentText(settings["filter_type"])
        if "filter_param" in settings:
            self.ent_filter_param.setText(settings["filter_param"])
        if "rpm" in settings:
            self.ent_rpm.setText(settings["rpm"])
        if "rollers" in settings:
            self.ent_rollers.setText(settings["rollers"])
        if "do_auto_scale_x" in settings:
            self.chk_auto_x.setChecked(settings["do_auto_scale_x"])
        if "do_auto_scale_y_mass" in settings:
            self.chk_auto_y_mass.setChecked(settings["do_auto_scale_y_mass"])
        if "do_auto_scale_y_flow" in settings:
            self.chk_auto_y_flow.setChecked(settings["do_auto_scale_y_flow"])
        if "do_auto_stop" in settings:
            self.chk_auto_stop.setChecked(settings["do_auto_stop"])
        if "auto_stop_min" in settings:
            self.ent_auto_stop_min.setText(settings["auto_stop_min"])
        if "auto_stop_thresh" in settings:
            self.ent_auto_stop_thresh.setText(settings["auto_stop_thresh"])
        if "experiment_notes" in settings:
            self.txt_notes.setText(settings["experiment_notes"])
        if "save_folder" in settings:
            self.ent_save_folder.setText(settings["save_folder"])
        if "xmin" in settings:
            self.ent_xmin.setText(settings["xmin"])
        if "xmax" in settings:
            self.ent_xmax.setText(settings["xmax"])
        if "ymin" in settings:
            self.ent_ymin.setText(settings["ymin"])
        if "ymax" in settings:
            self.ent_ymax.setText(settings["ymax"])
        if "flowmin" in settings:
            self.ent_flowmin.setText(settings["flowmin"])
        if "flowmax" in settings:
            self.ent_flowmax.setText(settings["flowmax"])
        if isinstance(settings.get("show_flow"), bool):
            self.chk_show_flow.setChecked(settings["show_flow"])
        if settings.get("x_axis") in ("Duration", "Timestamp"):
            self.combo_xaxis.setCurrentText(settings["x_axis"])
        if "fit_start" in settings:
            self.ent_fit_start.setText(settings["fit_start"])
        if "fit_end" in settings:
            self.ent_fit_end.setText(settings["fit_end"])
        if settings.get("fit_model") in fitting.MODELS:
            self.combo_fit_model.setCurrentText(settings["fit_model"])
        if "fit_custom" in settings:
            self.ent_fit_custom.setText(settings["fit_custom"])
        if "steady_tol" in settings:
            self.ent_steady_tol.setText(settings["steady_tol"])
        if "steady_min" in settings:
            self.ent_steady_min.setText(settings["steady_min"])
        if "density" in settings:
            self.ent_density.setText(settings["density"])
        if "capacity_g" in settings:
            self.ent_capacity.setText(settings["capacity_g"])
        if "warn_pct" in settings:
            self.ent_warn_pct.setText(settings["warn_pct"])
        if "alert_pct" in settings:
            self.ent_alert_pct.setText(settings["alert_pct"])
        if isinstance(settings.get("load_alerts"), bool):
            self.chk_load_alerts.setChecked(settings["load_alerts"])
        if "use_global_template" in settings:
            self.chk_use_global_template.setChecked(settings["use_global_template"])
        if "save_template" in settings:
            self.ent_save_template.setText(settings["save_template"])
        if "autosave_mode" in settings:
            self.combo_autosave.setCurrentText(settings["autosave_mode"])
        if "autosave_min" in settings:
            self.ent_autosave_min.setText(settings["autosave_min"])
        if "save_on_pause" in settings:
            self.chk_save_on_pause.setChecked(settings["save_on_pause"])
        if "col_widths" in settings:
            for i, w in enumerate(settings["col_widths"]):
                if i < self.table.columnCount():
                    self.table.setColumnWidth(i, w)
        if "tab_tokens" in settings and hasattr(self, "token_inputs"):
            self.load_token_settings(settings)

    def follow_config(self):
        """Show what another computer changed in this tab's settings, once save_config or
        pull_config has merged it into app.config. Without this the boxes kept the old values and
        the next save wrote them back, undoing the other computer's change."""
        if not self.app:
            return
        settings = self.app.config.get("known_balances", {}).get(self.tab_name, {}).get("settings")
        if not isinstance(settings, dict):
            return
        mine = self.settings_dict()
        seen = getattr(self, "_settings_seen", None) or mine

        def edited_here(key):  # changed in this tab since it last loaded or saved (maybe not saved yet)
            return mine.get(key) != seen.get(key, mine.get(key))

        changed = {k: v for k, v in settings.items() if k in mine and mine[k] != v and not edited_here(k)}
        if "filter_type" in changed and "filter_param" in settings and not edited_here("filter_param"):
            changed["filter_param"] = settings["filter_param"]  # a new type resets the value
        tokens = [k for k in self.TOKEN_KEYS if k in settings]
        if any(k in changed for k in tokens) and not any(edited_here(k) for k in tokens):
            changed.update({k: settings[k] for k in tokens})
        else:
            for k in tokens:
                changed.pop(k, None)
        if not changed:
            return
        self._loading_settings = True
        try:
            self.apply_tab_settings(changed)
        finally:
            self._loading_settings = False
        self._settings_seen = dict(seen, **{k: v for k, v in changed.items()})

    def save_tab_config(self, quiet=False):
        settings_dict = self.settings_dict()

        cfg = {
            "name": self.tab_name,
            "brand": self.combo_brand.currentText(),
            "port": self.combo_com.currentText(),
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "settings": settings_dict,
        }
        saved = self.app.config.setdefault("saved_tabs", [])
        found = False
        for i, s in enumerate(saved):
            if s.get("name") == self.tab_name:
                saved[i] = cfg
                found = True
                break
        if not found:
            saved.append(cfg)

        self.app.save_config()
        if not quiet:
            QMessageBox.information(self, "Success", "Tab Configuration Saved.")

    def load_tab_config_dialog(self):
        saved_tabs = self.app.config.get("saved_tabs", [])
        if not saved_tabs:
            QMessageBox.information(self, "Info", "No saved tab configurations found.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Load Tab Configuration")
        dialog.setMinimumSize(400, 300)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Select a saved tab configuration to load as a new tab:"))

        scroll = QScrollArea()
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)
        bg = QButtonGroup(dialog)

        for i, cfg in enumerate(saved_tabs):
            text = f"{cfg.get('name', 'Unknown')} - {cfg.get('brand', '')} on {cfg.get('port', '')} ({cfg.get('timestamp', '')})"
            rb = QRadioButton(text)
            if i == 0:
                rb.setChecked(True)
            bg.addButton(rb, i)
            scroll_layout.addWidget(rb)

        scroll_widget.setLayout(scroll_layout)
        scroll.setWidget(scroll_widget)
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)

        btn_layout = QHBoxLayout()
        btn_load = QPushButton("Load Selected")
        btn_delete = QPushButton("Delete Selected")
        btn_delete.setStyleSheet("background-color: #e74c3c; color: white;")
        btn_cancel = QPushButton("Cancel")

        btn_layout.addWidget(btn_load)
        btn_layout.addWidget(btn_delete)
        btn_layout.addWidget(btn_cancel)
        layout.addLayout(btn_layout)

        def do_load():
            idx = bg.checkedId()
            if idx >= 0:
                load_saved_config(self.app, saved_tabs[idx])
            dialog.accept()

        def do_delete():
            idx = bg.checkedId()
            if idx >= 0:
                del saved_tabs[idx]
                self.app.save_config()
                dialog.accept()
                self.load_tab_config_dialog()

        btn_load.clicked.connect(do_load)
        btn_delete.clicked.connect(do_delete)
        btn_cancel.clicked.connect(dialog.reject)
        dialog.exec()


def load_saved_config(app, cfg, reuse_current=True):
    """Open a saved tab configuration: in the current tab if it is still empty (and
    ``reuse_current``), otherwise as a new tab."""
    cfg_name = cfg.get("name", "New Tab")
    brand = cfg.get("brand", "")
    port = cfg.get("port", "")
    settings = cfg.get("settings", {})

    kb = app.config.setdefault("known_balances", {})
    kb[cfg_name] = {"brand": brand, "port": port, "settings": settings, "unsaved": False}

    from .balance_tab import BalanceTab  # here to avoid a circular import

    current_tab = app.tabs.currentWidget() if reuse_current else None
    is_unused = isinstance(current_tab, BalanceTab) and (
        (not current_tab.times_sec) and (not current_tab.recording) and (not current_tab.serial_thread)
    )
    if is_unused:
        current_tab.tab_name = cfg_name
        idx_tab = app.tabs.indexOf(current_tab)
        if idx_tab >= 0:
            app.tabs.setTabText(idx_tab, cfg_name)
        current_tab.combo_brand.setCurrentText(brand)
        if port:
            current_tab.combo_com.setCurrentText(port)
        current_tab.load_tab_settings()
        current_tab.setup_backup_path()
        current_tab.ax_mass.set_title(f"{cfg_name} - Live Weight Data")
        current_tab.canvas.draw_idle()
        return current_tab
    app.add_tab_with_settings(cfg_name, brand, port)
    return app.tab_objects[-1]
