# Security policy

## Reporting a vulnerability

Please **don't** open a public issue for security problems. Use GitHub's
"Report a vulnerability" button (Security tab → Advisories) to report privately.
I'll reply within a week.

## Security model

Balance Streamer is a desktop app. It talks to balances on the computer's serial ports and writes
files to its own data and settings folders. It stores no passwords or keys.

It goes online only to check for updates, when it starts (this can be turned off in Settings) and
when you press **Check for Updates**: it asks GitHub's public API for this repository's latest
release (no account, nothing about you is sent), and if you choose to update,
it runs `git fetch` from the folder's own `origin` remote, checks that the release tag's commit is
signed with a key in `.github/allowed_signers` (this computer's own copy, so a release can't add its
own key), moves to the tag (fast-forward only) and runs `pip install -r requirements.txt` with the
app's Python. git and pip run without any `GIT_*` settings from the environment.

**Sharing (off by default)** lets your other computers show this computer's balance tabs and, if
you allow it, press their buttons, from their own copy of the app (`balance_streamer/remote_api.py`,
the same design as the Masterflex REGLO Pump app's):

- **Where it listens:** only on the computer's Tailscale address (100.x.y.z), port 8652, and it
  refuses any connection that isn't from a Tailscale address. Nothing listens while Sharing is off.
- **Pairing:** every request needs `Authorization: Bearer <token>`. A computer gets its own 256-bit
  token by sending the 6-digit code shown in Settings → Sharing → Pair a computer, which works for
  10 minutes and 5 tries, one computer at a time; a wrong code waits half a second. The lab
  computer keeps only each token's SHA-256 hash, in `paired_computers.json` in its app folder
  (gitignored, never synced); **Unpair** stops a token at once. The other computer keeps its token
  in `remote_credentials.json` in its own app folder (gitignored, readable only by you on macOS).
- **Watch or control:** "watch" answers only what the tabs show; commands are refused (403).
- **What a command can do:** the same as the tab's own buttons (record, tare, save under the
  default name in the save folder, connect to a listed port, rename, save or load a tab
  configuration, add or close a tab). It can't name a file, run anything or read files.
- Requests and answers are JSON over plain HTTP inside Tailscale's encrypted tunnel; bodies are
  limited to 64 KB, and tokens never go into logs.

Things that would count as security issues:

- The app reading or writing files outside its data folder, settings folder, or a folder you chose
- A crafted reading from a serial device causing code to run or files to be overwritten
- The updater installing anything other than a published release of this repository
- Sharing answering a computer that isn't paired, or a command when access is "watch"
- Personal data or secrets ending up in the repository or its history

## Phone alerts (ntfy)

Settings → Alerts sends a balance's max load warnings to phones through [ntfy](https://ntfy.sh).
An ntfy topic works like a shared password: anyone who knows it can read and post to it, so it is a
long random name, kept in `secrets.json` in the settings folder (ignored by git and never written to
the logs; it is blanked out of error messages). The alerts carry only the tab's name, the load in
grams and the computer's name. They go out over HTTPS from a background thread, and only while the
alerts are turned on.
