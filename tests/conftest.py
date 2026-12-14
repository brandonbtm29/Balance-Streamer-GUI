"""Shared test setup.

Importing the app moves the working directory into its data folder and reads its
settings folder, so both are pointed at a throwaway folder before anything is
imported (and deleted when the tests finish). Qt runs headless, so the tests work
without a screen (CI, SSH).
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest


def _offscreen_platform(config_dir, run_dir):
    """Qt's headless platform, with a 1920x1080 screen instead of its default 800x800.

    The windows' minimum size is bigger than 800x800, so on the default screen Qt shrinks a
    restored window and its dividers can't be dragged, which made the window-size tests fail
    on Windows CI. Qt splits the platform string on ':', so the path goes without its drive
    letter; that only works on the drive the tests run from, otherwise the default screen is used.
    """
    config = Path(config_dir) / "offscreen_screen.json"
    if not config.exists():
        config.write_text(
            '{"screens": [{"name": "Test screen", "x": 0, "y": 0, "width": 1920, "height": 1080,'
            ' "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}',
            encoding="utf-8",
        )
    drive, path = os.path.splitdrive(str(config))
    if drive.lower() != os.path.splitdrive(str(run_dir))[0].lower() or ":" in path:
        return "offscreen"
    return "offscreen:configfile=" + path.replace("\\", "/")


_START_DIR = os.getcwd()
_TMP = Path(tempfile.mkdtemp(prefix="balance-streamer-tests-"))
os.environ["UAKRON_APP_DATA_DIR"] = str(_TMP / "data")
os.environ["UAKRON_SETTINGS_DIR"] = str(_TMP / "settings")
if os.environ.get("QT_QPA_PLATFORM", "offscreen") == "offscreen":  # CI sets plain "offscreen"
    os.environ["QT_QPA_PLATFORM"] = _offscreen_platform(_TMP, _TMP)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_sessionfinish(session, exitstatus):
    """Delete the throwaway folder. The tests run inside it, so step out first (Windows needs that)."""
    os.chdir(_START_DIR)
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def data_dir():
    """Run every test inside the throwaway data folder, as the app does with the real one."""
    from balance_streamer.paths import DATA_DIR, enter_data_dir

    enter_data_dir()
    return Path(DATA_DIR)


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp):
    """A fresh main window with its default balance tab."""
    from balance_streamer.main_window import MultiBalanceApp

    win = MultiBalanceApp()
    yield win
    for tab in list(win.tab_objects):
        tab.update_timer.stop()
    win.close()
    win.deleteLater()
    import matplotlib.pyplot as plt

    plt.close("all")  # each balance tab opens a pyplot figure; don't keep them for the whole session


@pytest.fixture
def tab(window):
    return window.tab_objects[0]


@pytest.fixture(autouse=True)
def _private_shortcut_state(tmp_path, monkeypatch):
    """Keep the per-computer shortcut state, window layout and Remote files out of the real app folder."""
    from balance_streamer import main_window, shortcut

    monkeypatch.setattr(shortcut, "STATE_FILE", str(tmp_path / "local_state.json"))
    monkeypatch.setattr(main_window, "WINDOW_STATE_PATH", str(tmp_path / "window_state.json"))
    monkeypatch.setattr(main_window, "REMOTE_DIR", str(tmp_path))


@pytest.fixture(autouse=True)
def _no_real_serial_ports(monkeypatch):
    """Tests never see (or auto-connect to) the computer's real serial ports."""
    import serial.tools.list_ports

    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: [])


@pytest.fixture(autouse=True)
def _no_close_prompts(monkeypatch):
    """Closing a window or tab in a test never waits for an answer to "Close anyway?"."""
    from balance_streamer.main_window import MultiBalanceApp

    monkeypatch.setattr(MultiBalanceApp, "ask_before_closing", False)
