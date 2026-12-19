"""Load Data (2.5): readings from a saved Excel or CSV file shown in a tab."""

import contextlib
import datetime
import os

import pytest
from PyQt6.QtWidgets import QMessageBox

from balance_streamer import datafile
from balance_streamer.datafile import DataFileError, read_data_file
from balance_streamer.paths import CONFIG_DIR

START = datetime.datetime(2026, 12, 15, 21, 36, 39)


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    yield
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CONFIG_DIR, "config.json"))


def _fill(tab, n=120, flow=0.8):
    tab.times_sec = [float(i) for i in range(n)]
    tab.times_min = [i / 60 for i in range(n)]
    tab.weights = [100 + flow * i / 60 for i in range(n)]
    tab.flow_rates = [None] + [flow] * (n - 1)
    tab.timestamps = [
        (START + datetime.timedelta(seconds=i)).strftime("%Y-%m-%d %H:%M:%S.000") for i in range(n)
    ]
    tab.session_start_time = START


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


# --- reading files ------------------------------------------------------------------------------


def test_reads_the_apps_own_excel_file(window, tmp_path):
    tab = window.tab_objects[0]
    tab.ent_save_folder.setText(str(tmp_path))
    _fill(tab)
    path = tab.save_excel(auto=True)
    r = read_data_file(path)
    assert len(r) == 120 and r.skipped == 0
    assert r.minutes[:2] == pytest.approx([0, 1 / 60])
    assert r.masses[-1] == pytest.approx(100 + 0.8 * 119 / 60, abs=1e-3)
    assert r.flows[0] is None and r.flows[1] == pytest.approx(0.8)
    assert r.start() == START


def test_reads_a_backup_csv_and_keeps_flows_in_step(tmp_path):
    path = _write(
        tmp_path / "Col1_Lachoi_COM9_Backup.csv",
        "Timestamp,Duration (min),Mass (g),Flow Rate (g/min)\n"
        "2026-12-15 21:36:39.000,0.0,100.0,\n"
        "2026-12-15 21:36:40.000,0.016667,100.013,0.79\n"
        "2026-12-15 21:36:41.000,0.033333,100.027,0.81\n",
    )
    r = read_data_file(path)
    assert r.flows == [None, pytest.approx(0.79), pytest.approx(0.81)]  # three readings, three flows
    assert r.timestamps[1] == "2026-12-15 21:36:40.000"


def test_reads_someone_elses_csv_with_seconds_semicolons_and_decimal_commas(tmp_path):
    path = _write(tmp_path / "export.csv", "Time (s);Weight (g)\n0;250,0\n30;250,4\n60;250,8\n;\n")
    r = read_data_file(path)
    assert r.minutes == pytest.approx([0, 0.5, 1.0])
    assert r.masses == pytest.approx([250.0, 250.4, 250.8])
    assert r.flows == [None, None, None]


def test_time_comes_from_timestamps_without_a_duration_column(tmp_path):
    path = _write(tmp_path / "log.csv", "Timestamp,Mass\n2026-12-15 10:00:00,1\n2026-12-15 10:02:30,2\n")
    assert read_data_file(path).minutes == pytest.approx([0, 2.5])


def test_rows_without_a_number_are_skipped_and_counted(tmp_path):
    path = _write(tmp_path / "gaps.csv", "Duration (min),Mass (g)\n0,1\n0.5,ERR\n1,2\n")
    r = read_data_file(path)
    assert len(r) == 2 and r.skipped == 1


@pytest.mark.parametrize(
    "text, words",
    [
        ("Duration (min),Temperature\n0,20\n", "no Mass or Weight column"),
        ("Mass (g),Note\n1,a\n", "no Duration or Timestamp column"),
        ("", "is empty"),
        ("Duration (min),Mass (g)\n", "no readings"),
    ],
)
def test_files_that_cannot_be_read_say_why(tmp_path, text, words):
    with pytest.raises(DataFileError, match=words):
        read_data_file(_write(tmp_path / "bad.csv", text))


def test_a_file_that_is_not_excel(tmp_path):
    path = tmp_path / "fake.xlsx"
    path.write_bytes(b"not a workbook")
    with pytest.raises(DataFileError, match="as an Excel file"):
        read_data_file(str(path))


def test_find_columns_by_header():
    cols = datafile.find_columns(["Timestamp", "Duration (min)", "Mass (g)", "Flow Rate (g/min)"])
    assert cols == {"timestamp": 0, "duration": 1, "duration_seconds": False, "mass": 2, "flow": 3}


# --- the button ---------------------------------------------------------------------------------


@pytest.fixture
def saved_file(window, tmp_path):
    tab = window.tab_objects[0]
    tab.ent_save_folder.setText(str(tmp_path))
    _fill(tab)
    path = tab.save_excel(auto=True)
    tab.clear_data()
    return path


def test_load_data_shows_the_files_readings(window, saved_file):
    tab = window.tab_objects[0]
    assert tab.request_load_data(saved_file)
    assert len(tab.times_min) == 120 and tab.table.rowCount() == 120
    assert tab.flow_rates[5] == pytest.approx(0.8)  # the file's flows are kept
    assert tab.session_start_time == START
    assert os.path.basename(saved_file) in tab.ax_mass.get_title()
    assert "Loaded 120 readings" in tab.lbl_status.text()
    assert tab.btn_record.text() == "▶ Record" and not tab.unsaved_changes
    assert tab.lbl_elapsed_value is not None


def test_a_file_without_flows_gets_them_worked_out(window, tmp_path):
    tab = window.tab_objects[0]
    rows = "\n".join(f"{i / 60},{100 + 0.8 * i / 60}" for i in range(200))
    assert tab.request_load_data(_write(tmp_path / "plain.csv", "Duration (min),Mass (g)\n" + rows + "\n"))
    assert any(f is not None for f in tab.flow_rates)


def test_unsaved_readings_are_not_replaced_without_asking(window, saved_file, monkeypatch):
    tab = window.tab_objects[0]
    _fill(tab, n=10)
    tab.unsaved_changes = True
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert not tab.request_load_data(saved_file)
    assert len(tab.times_min) == 10


def test_no_loading_while_recording(window, saved_file, monkeypatch):
    tab = window.tab_objects[0]
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    tab.recording = True
    try:
        assert not tab.request_load_data(saved_file)
    finally:
        tab.recording = False
    assert "Stop recording first" in shown[0]


def test_a_bad_file_says_why_and_leaves_the_tab_alone(window, tmp_path, monkeypatch):
    tab = window.tab_objects[0]
    _fill(tab, n=10)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    assert not tab.request_load_data(_write(tmp_path / "bad.csv", "A,B\n1,2\n"))
    assert "no Mass or Weight column" in shown[0] and len(tab.times_min) == 10


def test_record_after_loading_starts_a_new_run(window, saved_file, monkeypatch):
    tab = window.tab_objects[0]
    tab.request_load_data(saved_file)
    asked = []

    def answer(*a, **k):
        asked.append(a[2])
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", answer)
    tab.toggle_record()
    assert not tab.recording and len(tab.times_min) == 120  # No: nothing changes
    assert "Clear it and start a new run?" in asked[0]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    tab.toggle_record()
    try:
        assert tab.recording and tab.times_min == [] and tab.loaded_from is None
    finally:
        tab.recording = False


def test_quick_save_never_overwrites_the_loaded_file(window, saved_file):
    tab = window.tab_objects[0]
    before = os.path.getmtime(saved_file), os.path.getsize(saved_file)
    tab.request_load_data(saved_file)
    new = tab.save_excel(quick_save=True)
    assert new != saved_file and os.path.exists(new)
    assert (os.path.getmtime(saved_file), os.path.getsize(saved_file)) == before


def test_clear_data_forgets_the_loaded_file(window, saved_file):
    tab = window.tab_objects[0]
    tab.request_load_data(saved_file)
    tab.clear_data()
    assert tab.loaded_from is None and "Live Weight Data" in tab.ax_mass.get_title()
