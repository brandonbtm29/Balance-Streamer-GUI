"""Phone alerts through ntfy (https://ntfy.sh), the way the Masterflex REGLO Pump app sends them.

ntfy pushes a message to every phone subscribed to a topic: coworkers install the free ntfy app
(iPhone or Android), add the topic, and need no account. Balance Streamer uses this for one thing,
for now: a balance nearing its maximum load (capacity.py).

- **Anyone who knows a topic name can read and post to it.** The topic is a long random name kept
  in ``secrets.json`` in the settings folder, never in the repository or a log. The pump app's topic
  works too, so the same phones get both apps' alerts.
- Messages go out from a background thread, so a slow or unreachable network never holds up the
  readings. A message that can't be sent is kept and tried again every minute for up to a day; one
  that goes out late says so.

The sending part is adapted from the pump app's ``ntfy_notify.py``. No Qt here.
"""

import json
import logging
import os
import re
import secrets
import string
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

DEFAULT_SERVER = "https://ntfy.sh"
SECRETS_FILE = "secrets.json"  # in the settings folder, beside config.json
TOPIC_KEY = "ntfy_topic"  # the pump app's key, so the file reads the same in both apps
TIMEOUT_S = 10
BACKOFF_S = (2, 5, 15, 30, 60)
OFFLINE_RETRY_S = 60
MAX_AGE_S = 24 * 3600
LATE_S = 120
MAX_QUEUED = 200
MAX_TITLE = 250
MAX_MESSAGE = 3800
USER_AGENT = "Balance-Streamer-GUI"
_TOPIC = re.compile(r"[A-Za-z0-9_-]{20,64}")
MIN_TOPIC = 20


# --- settings ----------------------------------------------------------------------------------


def new_topic(length=28):
    """A long random topic name, which nobody can guess."""
    chars = string.ascii_letters + string.digits
    return "balances-" + "".join(secrets.choice(chars) for _ in range(length))


def check_topic(topic):
    """ "" if ``topic`` is a usable, hard-to-guess topic name, else what's wrong."""
    if not topic:
        return "No topic yet: press Make a topic (or enter the one the phones already use)."
    if not _TOPIC.fullmatch(topic):
        return f"A topic is {MIN_TOPIC} to 64 letters, digits, - or _ (a short one can be guessed)."
    return ""


def check_server(url):
    parts = urllib.parse.urlsplit(url or "")
    if parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") or parts.query:
        return "The ntfy server must be an https:// address, like https://ntfy.sh."
    return ""


def settings(config):
    """``config['alerts']`` with the defaults filled in."""
    saved = config.get("alerts") if isinstance(config, dict) else None
    saved = saved if isinstance(saved, dict) else {}
    server = str(saved.get("server") or DEFAULT_SERVER).rstrip("/")
    return {
        "enabled": bool(saved.get("enabled", False)),
        "server": server if not check_server(server) else DEFAULT_SERVER,
    }


def load_secrets(config_dir):
    try:
        with open(os.path.join(config_dir, SECRETS_FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_secrets(config_dir, data):
    """Write ``secrets.json`` whole (other keys kept by the caller), atomically."""
    path = os.path.join(config_dir, SECRETS_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def scrub(text, *hidden):
    """Blank the topic out of an error message."""
    text = str(text)
    for h in hidden:
        if h:
            text = text.replace(h, "<hidden>")
    return text


# --- messages ----------------------------------------------------------------------------------


def _cut(text, limit):
    text = str(text or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class Note:
    title: str
    body: str = ""
    priority: int = 3  # 1-5; 5 makes phones ring through Do Not Disturb (if allowed)
    tags: list = field(default_factory=list)  # shown as emoji on the phone, e.g. "warning"
    created: float = field(default_factory=time.time)

    def message(self, now=None):
        text = self.body.strip() or self.title
        now = time.time() if now is None else now
        if now - self.created >= LATE_S:
            made = time.strftime("%H:%M", time.localtime(self.created))
            text = f"Sent late: this alert is from {made}.\n{text}"
        return _cut(text, MAX_MESSAGE)


def payload(note, topic, now=None):
    """The JSON ntfy publishes (POST to the server's root)."""
    return {
        "topic": topic,
        "title": _cut(note.title, MAX_TITLE),
        "message": note.message(now),
        "priority": max(1, min(5, int(note.priority))),
        "tags": list(note.tags),
    }


def urllib_post(url, data, timeout=TIMEOUT_S):
    """POST JSON; returns the HTTP status (raises OSError when the network is down)."""
    body = json.dumps(data).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)  # noqa: S310 - https only
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https only (check_server)
            resp.read(4096)
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


# --- sending -----------------------------------------------------------------------------------


@dataclass
class _Item:
    server: str
    topic: str
    note: Note
    on_done: object = None
    tries: int = 0
    next_try: float = 0.0


class Notifier:
    """Sends notes one at a time from a background thread; keeps them while the network is down."""

    def __init__(self, post=None, clock=time.time):
        self._post = post or urllib_post
        self._clock = clock
        self._lock = threading.Condition()
        self._queue = deque()
        self._busy = False
        self._closing = False
        self._thread = None
        self.last_problem = ""

    def send(self, server, topic, note, on_done=None):
        """Queue ``note``. False (and on_done(False, why)) if the topic or server is unusable."""
        problem = check_topic(topic) or check_server(server)
        if problem:
            if on_done:
                on_done(False, problem)
            return False
        with self._lock:
            if len(self._queue) >= MAX_QUEUED:
                self._queue.popleft()  # the oldest goes: the newest says most about now
            self._queue.append(_Item(server.rstrip("/"), topic, note, on_done))
            self._lock.notify_all()
            self._start()
        return True

    def pending(self):
        with self._lock:
            return len(self._queue) + (1 if self._busy else 0)

    def wait_idle(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        with self._lock:
            while self._queue or self._busy:
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    return False
                self._lock.wait(0.05 if left is None else min(0.05, left))
        return True

    def close(self, timeout=2.0):
        """Try what's queued for up to ``timeout`` seconds, then stop."""
        self.wait_idle(timeout)
        with self._lock:
            self._closing = True
            self._lock.notify_all()

    def _start(self):
        if self._thread is None or not self._thread.is_alive():
            self._closing = False
            self._thread = threading.Thread(target=self._work, name="ntfy", daemon=True)
            self._thread.start()

    def _work(self):
        while True:
            with self._lock:
                while not self._closing and (not self._queue or self._queue[0].next_try > self._clock()):
                    wait = self._queue[0].next_try - self._clock() if self._queue else None
                    self._lock.wait(None if wait is None else max(0.01, min(wait, 1.0)))
                if self._closing:
                    return
                item = self._queue.popleft()
                self._busy = True
            done = self._deliver(item)
            with self._lock:
                self._busy = False
                if not done:
                    self._queue.appendleft(item)  # keep the order: it goes first when it can
                self._lock.notify_all()

    def _deliver(self, item):
        """True when finished with ``item`` (sent, refused or too old); False to try again later."""
        now = self._clock()
        if now - item.note.created > MAX_AGE_S:
            self._done(item.on_done, False, "too old to send")
            return True
        try:
            status = self._post(item.server + "/", payload(item.note, item.topic, now))
        except (OSError, ValueError) as e:
            status, problem = None, scrub(e, item.topic)
        else:
            problem = "" if 200 <= status < 300 else f"ntfy answered {status}"
        if status is not None and 200 <= status < 300:
            self.last_problem = ""
            self._done(item.on_done, True, "")
            return True
        if status is not None and 400 <= status < 500 and status != 429:
            log.warning("ntfy refused an alert: %s", problem)
            self.last_problem = problem
            self._done(item.on_done, False, problem)
            return True
        item.tries += 1
        if item.tries == 1:
            log.warning("ntfy alert not sent yet (%s); trying again", problem)
            if item.on_done:  # a test alert says straight away that it didn't go
                self._done(item.on_done, False, problem)
                item.on_done = None
        self.last_problem = problem
        wait = BACKOFF_S[item.tries - 1] if item.tries <= len(BACKOFF_S) else OFFLINE_RETRY_S
        item.next_try = now + wait
        return False

    @staticmethod
    def _done(on_done, ok, problem):
        if on_done:
            try:
                on_done(ok, problem)
            except Exception:  # a callback's own error must never stop the sender
                log.exception("ntfy callback failed")


class Alerts:
    """The app's alerts: settings from config.json (``alerts``), the topic from secrets.json."""

    def __init__(self, config_dir, get_config, notifier=None):
        self.config_dir = config_dir
        self.get_config = get_config
        self.notifier = notifier or Notifier()

    def topic(self):
        return str(load_secrets(self.config_dir).get(TOPIC_KEY, "") or "")

    def set_topic(self, topic):
        data = load_secrets(self.config_dir)
        if (topic or "") == data.get(TOPIC_KEY, ""):
            return
        if topic:
            data[TOPIC_KEY] = topic
        else:
            data.pop(TOPIC_KEY, None)
        save_secrets(self.config_dir, data)

    def problem(self):
        """Why alerts can't go out now ("" when they can)."""
        cfg = settings(self.get_config())
        if not cfg["enabled"]:
            return "Phone alerts are off (Settings → Alerts)."
        return check_topic(self.topic()) or check_server(cfg["server"])

    def send(self, title, body="", priority=3, tags=(), on_done=None, force=False):
        """Queue an alert; False if alerts are off (unless ``force``, for a test) or not set up."""
        cfg = settings(self.get_config())
        if not cfg["enabled"] and not force:
            return False
        note = Note(title, body, priority, list(tags))
        return self.notifier.send(cfg["server"], self.topic(), note, on_done)

    def close(self):
        self.notifier.close()
