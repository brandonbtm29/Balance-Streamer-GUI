"""Phone alerts through ntfy (2.5): settings, the topic kept secret, sending and retrying."""

import contextlib
import os

import pytest

from balance_streamer import alerts
from balance_streamer.alerts import Alerts, Note, Notifier
from balance_streamer.paths import CONFIG_DIR

TOPIC = "balance-test-" + "x" * 24


@pytest.fixture(autouse=True)
def _no_settings_left_behind():
    yield
    for name in ("config.json", "secrets.json"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(CONFIG_DIR, name))


class FakePost:
    def __init__(self, answers=(200,)):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, data):
        self.calls.append((url, data))
        answer = self.answers.pop(0) if self.answers else 200
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_topic_and_server_checks():
    assert alerts.check_topic("") and alerts.check_topic("short")
    assert alerts.check_topic(TOPIC) == ""
    assert alerts.check_server("https://ntfy.sh") == "" and alerts.check_server("http://ntfy.sh")


def test_a_new_topic_is_long_and_random():
    a, b = alerts.new_topic(), alerts.new_topic()
    assert a != b and a.startswith("balances-") and alerts.check_topic(a) == ""


def test_settings_default_to_off_on_ntfy_sh():
    assert alerts.settings({}) == {"enabled": False, "server": "https://ntfy.sh"}
    assert alerts.settings({"alerts": {"enabled": True, "server": "ftp://x"}})["server"] == "https://ntfy.sh"


def test_the_topic_lives_in_secrets_json_beside_other_keys(tmp_path):
    alerts.save_secrets(str(tmp_path), {"other": "kept"})
    a = Alerts(str(tmp_path), lambda: {})
    a.set_topic(TOPIC)
    assert alerts.load_secrets(str(tmp_path)) == {"other": "kept", "ntfy_topic": TOPIC}
    a.set_topic("")
    assert alerts.load_secrets(str(tmp_path)) == {"other": "kept"}


def test_nothing_goes_out_while_alerts_are_off(tmp_path):
    post = FakePost()
    a = Alerts(str(tmp_path), lambda: {"alerts": {"enabled": False}}, Notifier(post=post))
    a.set_topic(TOPIC)
    assert a.send("Col1 near max load") is False
    assert "off" in a.problem() and post.calls == []


def test_an_alert_goes_to_the_topic(tmp_path):
    post = FakePost()
    a = Alerts(str(tmp_path), lambda: {"alerts": {"enabled": True}}, Notifier(post=post))
    a.set_topic(TOPIC)
    assert a.problem() == ""
    assert a.send("Col1: 92% of its max load", "461.0 g of 500 g.", priority=5, tags=["rotating_light"])
    a.notifier.wait_idle(5)
    url, data = post.calls[0]
    assert url == "https://ntfy.sh/"
    assert data == {
        "topic": TOPIC,
        "title": "Col1: 92% of its max load",
        "message": "461.0 g of 500 g.",
        "priority": 5,
        "tags": ["rotating_light"],
    }


def test_a_test_alert_goes_even_when_off_and_reports_back(tmp_path):
    post, results = FakePost(), []
    a = Alerts(str(tmp_path), lambda: {}, Notifier(post=post))
    a.set_topic(TOPIC)
    assert a.send("Test", force=True, on_done=lambda ok, why: results.append((ok, why)))
    a.notifier.wait_idle(5)
    assert results == [(True, "")]


def test_without_a_topic_it_says_why(tmp_path):
    results = []
    a = Alerts(str(tmp_path), lambda: {"alerts": {"enabled": True}}, Notifier(post=FakePost()))
    assert a.send("Test", on_done=lambda ok, why: results.append((ok, why))) is False
    assert results[0][0] is False and "No topic" in results[0][1]


def test_offline_alerts_are_kept_and_sent_later():
    clock = [1000.0]
    post = FakePost([OSError(f"no route to https://ntfy.sh/{TOPIC}"), 200])
    n = Notifier(post=post, clock=lambda: clock[0])
    results = []
    n.send(
        "https://ntfy.sh",
        TOPIC,
        Note("Col2 near max", created=1000.0),
        on_done=lambda ok, why: results.append(why),
    )
    for _ in range(200):  # first try fails; the retry waits for the clock
        if post.calls:
            break
        n.wait_idle(0.01)
    assert TOPIC not in results[0] and "<hidden>" in results[0]  # the topic never shows in an error
    assert n.pending() == 1
    clock[0] += 3
    assert n.wait_idle(5)
    assert len(post.calls) == 2 and n.last_problem == ""
    n.close()


def test_a_refused_alert_is_not_retried():
    post = FakePost([403])
    n = Notifier(post=post)
    n.send("https://ntfy.sh", TOPIC, Note("x"))
    assert n.wait_idle(5)
    assert len(post.calls) == 1 and "403" in n.last_problem


def test_a_late_alert_says_so():
    note = Note("x", "body", created=0)
    assert note.message(now=600).startswith("Sent late: this alert is from")


# --- Settings → Alerts --------------------------------------------------------------------------


def test_the_alerts_page(window, monkeypatch):
    from balance_streamer.alerts_page import AlertsSettingsPage

    post = FakePost()
    window.alerts.notifier = Notifier(post=post)
    page = AlertsSettingsPage(window)
    assert not page.chk_enabled.isChecked() and "off" in page.lbl_state.text()

    page.ent_topic.setText("short")
    page._topic_changed()
    assert "64 letters" in page.lbl_state.text() and window.alerts.topic() == ""
    page.ent_topic.setText(TOPIC)
    page._topic_changed()
    assert window.alerts.topic() == TOPIC
    assert page.ent_topic.echoMode() == page.ent_topic.EchoMode.Password  # not shown on screen

    assert page.make_topic(ask=False) and window.alerts.topic().startswith("balances-")
    page.copy_topic()
    from PyQt6.QtWidgets import QApplication as _App

    assert _App.clipboard().text() == window.alerts.topic()
    page.ent_topic.setText(TOPIC)
    page._topic_changed()

    page.chk_enabled.setChecked(True)
    assert window.config["alerts"]["enabled"] is True and page.lbl_state.text() == "Phone alerts are on."

    results = []
    page.test_done.connect(lambda ok, why: results.append(ok))
    page.send_test()
    window.alerts.notifier.wait_idle(5)
    from PyQt6.QtWidgets import QApplication

    for _ in range(20):
        QApplication.processEvents()
        if results:
            break
    assert results == [True] and post.calls[0][1]["title"] == "Balance Streamer test alert"
    assert "Test alert sent" in page.lbl_state.text()
