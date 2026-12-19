# Changelog

All notable changes to Balance Streamer. Versions follow [Semantic Versioning](https://semver.org/):
new features bump the middle number (1.0.0 → 1.1.0) and fixes bump the last (1.0.0 → 1.0.1).
A change to how the whole app looks or works bumps the first (1.8.1 → 2.0.0).

## [2.5.0] - 2026-12-18

### Added
- **Max load warnings**: each tab has a Max load (blank: its brand's, 500 g for Lachoi and 5000 g for
  Bonvoisin), Warn at (80 %) and Alert at (90 %) in its Connect section. Near the warn level the
  status pill turns amber with the percentage, near the alert level red, also on computers watching
  through Sharing, whether or not the tab is recording. A level must last 5 seconds first, so one wild
  reading doesn't set it off.
- **Phone alerts (Settings → Alerts)** through ntfy, as the Masterflex Pump app sends them (the same
  topic works, so the same phones): each level sends one alert (the alert level at the urgent
  priority), again only after the load has dropped well below the warn level, as when the jar is
  emptied. Off until turned on; **Make a topic** creates a long random topic and **Copy topic** puts
  it on the clipboard to send to the others; the topic is kept in `secrets.json` in the settings folder, never in
  the code or the logs; alerts that can't go out are kept and retried for up to a day; Send a test
  alert. A tab can keep its warnings off the phones.
- The Connect section shows **which cable a balance is on** (its USB-to-serial cable's serial number,
  by which the tab finds it on any port).
- **📂 Load Data**: shows the readings from a saved Excel file (the app's own, or any with a time and a
  mass column) or a CSV file (the backup files, or another program's export: commas, semicolons or
  tabs, decimal commas, minutes, seconds or timestamps) in the tab, to look at, fit or save again.
  The file's flows are kept; a file without any gets them worked out with the tab's settings. Record
  then starts a new run (it asks first) instead of adding live readings to the file's, and Quick Save
  never writes over the loaded file.

### Changed
- **The buttons above the chart have a row of their own**, under the state and live readings, which
  stay together on the left (also in the Sharing view).

## [2.4.0] - 2026-12-15

### Added
- **Drop-down lists for tokens**, per tab: ☰ beside a token in Saving → Metadata takes a list of
  values (one per line), and on that tab the token becomes a drop-down of them, so whoever runs a
  check picks the column or material instead of typing it. An empty list makes it a text box again;
  a value typed before the list existed is kept. The lists are kept with the tab's settings and in
  saved tab configurations, and show up on the other computers.
- **More equations** in Analysis: Curve (quadratic), Approach to steady flow (Q and its time
  constant τ) and a Custom equation you type, besides Linear. Each fit shows its parameters with
  their errors, R², and the flow it gives.
- **Find steady flow**: picks the longest stretch where the flow stays within ±5% (you set it) for at
  least 2 minutes (you set it too), shades it and fits it.
- **The Fits table**: every fit, labelled with the tab's Cartridge Label token, with its flow, how far
  it is from the Flow set token (mL/min, with the density you give; beyond 5% in orange), R², its
  stretch and the mean ± SD of the smoothed flow there. Labels can be changed; Remove, Copy and Clear.
  Clicking a row shows its stretch on the chart.
- **A Fits sheet** in the Excel file (Save to Excel, Quick Save, Auto-Save) with every fit, its
  parameters, flow statistics and Flow set comparison.

### Fixed
- The next file's name under Saving → File was cut off after two lines; the whole name shows now.

### Changed
- The Analysis section's code is in `analysis.py` and its maths in `fitting.py`. "Apply Linear Fit"
  is now **Fit**, for the chosen equation; the note it adds names the equation and the cartridge.

## [2.3.0] - 2026-12-14

### Added
- **Box on chart** (Analysis → Linear Fit): press it, then drag across the chart over the readings to
  fit. Fit Start and Fit End are filled in from the box, the range is shaded and the fit runs when
  you let go. The fit's range, number of readings, slope and R² show under the button.

### Fixed
- **Tab settings no longer change by themselves** (smoothing and derivative ones included). Every
  copy of the app that shares config.json (Syncthing) used to write back its own old view of every
  tab whenever it saved, undoing changes made on another computer. A save now writes only what
  changed on this computer since it last read the file and keeps the rest of the file as it is now,
  and changes made elsewhere show up in the open tabs within a few seconds.
- Tab settings are saved a moment after each change, not only when the window or tab closes, so a
  crash, a forced close or an update no longer loses them.
- Show Flow Rate, Plot X-Axis By, Fit Start and Fit End are now kept with the tab's settings and in
  saved tab configurations (they went back to their defaults at each start).
- **Save Globally** (Settings → Global Settings) saves at once and updates the open tabs' tokens; it
  had stopped doing either since the page moved into a scroll area, so the change waited for the
  app's next save.
- The linear fit is drawn in the right place when the chart's x-axis is Timestamp.

## [2.2.0] - 2026-12-14

### Added
- **Sharing**: show another computer's balance tabs in this window, and press their buttons there.
  On the computer with the balances, Settings → **Sharing** sets who may watch (or watch and
  control) and pairs a computer with a 6-digit code; it listens on its Tailscale address only
  (port 8652). On the other computer, the **Computer** box beside + New Tab picks it: its tabs
  take the place of this computer's own, with the live readings, the chart and every button.
  Record, Tare, Save to Excel, Quick Save, Save Graph PNG, Clear Data, Connect, Disconnect,
  Rename, Save Tab Configuration and Close Tab act there, and so do + New Tab and Load Tab
  Configuration. Files are saved on that computer, in its data folder. Settings → Sharing lists
  what other computers did, and the status bar shows who is watching. Sharing's settings and
  pairings stay on each computer (not in the shared config.json).

- **Pick which metadata tokens go in the Excel file**: each token in Saving → Metadata has a tick;
  only ticked ones are written in the Documentation sheet. Kept per tab and in saved tab
  configurations.

### Changed
- **The Saving section is laid out again**: File (the folder on one line with Browse, the file name
  template with an **Insert** menu of tokens, and the name the next file gets), Metadata (tick,
  name, value; + Add Token to This Tab) and Auto-Save.
- A token that is empty no longer leaves a double space in the file name.
- The buttons table in the README matches the 2.1 buttons.

### Fixed
- **The mass showed "T" instead of "g"** with a Lachoi balance (and its chart's axis said
  "Weight (T)"): a Lachoi starts each line with a model letter, which was taken for the unit.
  The unit is now the word right after the number. A reading with a space between its minus sign
  and its digits also lost the sign.
- A token removed in Settings → Global Settings stayed on every tab as that tab's own token, and
  (De)Sorption came back by itself each time Settings opened.

## [2.1.0] - 2026-12-13

### Changed
- **Every action is a button again, with its icon**: ▶ Record, ⚖ Tare, 📊 Save to Excel, ⚡ Quick
  Save, 🖼 Save Graph PNG, ↺ Recover Session and 🗑 Clear Data fill the strip above the chart (the
  More menu is gone). On a window too narrow for one row, the buttons move to a row of their own.
- **Five sections instead of eight**: Connect also holds the tab's own actions (was Tab), Record
  also holds flow and smoothing (was Flow), and Analysis also holds the experiment notes (was
  Notes). The section order and the open section saved by 2.0 carry over.
- **+ New Tab and Load Tab Configuration** are two buttons side by side at the right of the tab bar
  (Load Tab Configuration was behind the arrow next to + New Tab).

## [2.0.0] - 2026-12-13

A new layout for each balance tab. Updating from 1.x keeps your tabs, saved tab configurations
and settings; each tab opens with the Connect section showing.

### Changed
- **New layout for each balance tab** (rail and panel). A strip above the chart shows the balance's
  state (not connected, connected or recording, with its port and brand), the live mass, the flow
  rate and the elapsed time, with **Record/Stop**, **Save to Excel**, **Tare** and **More** (Quick
  Save, Save Graph PNG, Recover Session, Clear Data) as labelled buttons. Down the left, one button
  per section (Connect, Record, Flow, Chart, Analysis, Saving, Notes, Tab) opens that section's
  settings in a panel beside the chart; clicking it again, or «, closes the panel so the chart gets
  the whole width. Each computer remembers which section was open, and the panel's width.
  All settings and buttons are the same as before; they moved from the two side columns into the sections.
- **Settings → Section Order** replaces Panel Management: drag the sections into the order you want
  and press Apply. Every open tab changes at once, without a restart.
- A balance tab's own actions are also on the tab itself: right-click it for Rename, Save Tab
  Configuration, Load Tab Configuration and Close Tab, or double-click it to rename it.
- **Show Button Text** is gone from Settings: the buttons above the chart always have labels.

### Fixed
- **With every balance tab closed there was no way to add one**: Add Tab and Load Tab Configuration
  are in each balance tab's Tab Management box. A **+ New Tab** button at the right of the tab bar is
  now always there; its arrow opens **Load Tab Configuration...** (saved tab configurations).
- A new tab's default name no longer counts the Settings tab (it was "Balance 3" next to "Balance 1").

## [1.8.1] - 2026-11-27

### Fixed
- On Windows, the update's signature is checked with Git's own `ssh-keygen` first. Windows' built-in
  one (`System32\OpenSSH`) can hang when checking a signature in an SSH session (seen on BMAX), which
  would hold an update for a minute and then refuse it.

## [1.8.0] - 2026-11-25

### Changed
- **Updates install only signed releases.** Before moving to a release, the updater checks that its
  commit is signed with one of the keys in `.github/allowed_signers`, using the copy this computer
  already has, so a new release can't add its own key. If it isn't (unsigned, signed by a key that isn't
  listed, or the signature can't be checked), the update window says why and the app stays on the
  version it has. Checks start with this version: the update *to* 1.8.0 is still installed the old way.
- git and pip, run by the updater, no longer inherit `GIT_*` settings from the environment
  (`GIT_CONFIG_*` can make git run commands), and git never waits for a password.

## [1.7.0] - 2026-11-24

### Added
- **Detect** button next to the Brand box: finds out which balance is on the chosen port. It listens
  first without sending anything, then asks only for a reading or the model (Mettler Toledo `SI` and
  `I2`, Ohaus `IP` and `P`), never tare or calibration, and tries 2400, 4800, 19200 and 1200 baud if
  nothing answers at 9600. Mettler Toledo and Ohaus are recognised for certain; Bonvoisin and Lachoi
  are a best guess from the shape of their lines. A balance found at another speed is told to switch
  to 9600 baud, and an Ohaus that answers only `P` (the AR series) is reported as not readable yet.
  Shift-click records 10 seconds of what the balance sends. Everything a balance sent during Detect
  is saved in `Balance samples/<computer>/` in the data folder, to tune the rules with real balances.
- **Cable memory**: connecting a tab remembers its USB-to-serial cable (serial number and USB IDs) in
  the shared settings. At start-up the tab connects to the port that cable is on now, even if it moved
  to another USB socket or computer, and won't use a saved port that now has another balance's cable.
  Cables without a serial number, cables shared by two tabs and serial numbers seen on two ports at
  once are ignored, so nothing changes for them.
- **Data Folder** box in Settings → Application Settings: where exports, backups and logs go, an
  **Open Data Folder** button, and how to share the folder between computers with Syncthing.

### Changed
- **Where the data goes.** A computer that has `~/SyncThing/Balance Streamer Application` uses it: the
  app's own Syncthing folder, instead of `Balance Streamer Application` inside the shared
  `~/SyncThing/UAkron Playground` folder (retired in November 2026). A computer that has only the old
  folder keeps using it until Syncthing brings the new one. **Every other computer now uses
  `Documents/Balance Streamer`** instead of creating a `SyncThing` folder in the home folder (on
  Windows, the real Documents folder, even if it was moved). To share the data with Syncthing, share a
  folder named `Balance Streamer Application` inside `~/SyncThing` on each computer; the app uses it
  from its next start. `UAKRON_APP_DATA_DIR` and `UAKRON_DATA_DIR` still override this.

## [1.6.0] - 2026-11-11

### Added
- **Balance Guides** in Settings: one page per brand (Bonvoisin, Lachoi, Ohaus Adventurer, Mettler
  Toledo, and other balances such as the MyWeigh iBalance and Adam) with the menu steps to set the
  balance up for the app, how to calibrate it, what its error codes mean and which cable it needs.
  The Bonvoisin page has the full setup menu (01-diu … 12-off).
- A **Start here** page for common problems: the port isn't listed, "isn't on this computer",
  "already in use", connected but no readings, garbled or jumpy readings, the Tare button, readings
  that stop mid-run, and a flow rate that reads too low at slow flow rates because of the
  balance's zero tracking.

### Changed
- Help & About now points to Balance Guides instead of listing each brand.

## [1.5.0] - 2026-11-04

Fixes from a top-down check of the app and of the logs from real runs.

### Fixed
- **Long runs no longer freeze the window.** Mean, Median and Adaptive smoothing recalculated every
  point in slow Python code after each new reading: after 8 hours of 1 s readings that took about
  1.7 s per reading, after 24 hours 5 s, so the window froze and readings queued up. The same
  calculations now take about 10 ms after 8 hours, and give the same numbers (checked against the
  old code by the tests).
- **Readings are timed when they arrive** from the balance, not when the window gets round to them,
  so a busy window can't delay or bunch up their times (and with them the flow rates).
- **A balance's port is no longer swapped for another one.** When a saved port wasn't on the
  computer (COM12 on the Mac), the tab connected to the first port in the list instead (on a Mac,
  the built-in debug console) and saved that over the real port in the shared settings. Now the tab
  says the port isn't on this computer and waits for you to choose.
- **Settings are no longer rewritten on every reading.** `config.json` (in SyncThing) was saved after
  each reading of each balance; this was the likely cause of the occasional "Access is denied" when
  saving settings on Windows.
- Connecting a balance no longer drops its tab's saved settings from `config.json`.
- Disconnecting a balance no longer logs "Bad file descriptor" errors: the port is now closed by the
  thread that reads it, not from the window while a read is in progress.
- A computer without a Desktop folder no longer writes an error report to the log at every start.

### Added
- **Each computer remembers its own port for each balance**, so the same tab can use COM12 on the
  Windows PC and `/dev/cu.usbserial-…` on the Mac.
- **Two tabs can't use the same port**: the second one says which tab already has it.
- **Asks before losing readings**: closing the window while a balance is recording or has readings
  not saved to Excel, **Clear Data**, and closing a tab with unsaved readings all ask first. The
  readings also stay in the backup file for Recover Session.
- When the app closes normally, it writes `exited normally` in its fatal log. On Windows, Python's
  crash reporter also records errors Windows handles itself (such as `code 0x8001010d`); a report
  followed by that line was not a crash.

### Changed
- **Logs are kept per computer**: `logs/<computer name>/balance_streamer.log` in the data folder.
  Two computers writing the same log file in SyncThing made sync-conflict copies. The old
  `logs/balance_streamer.log` is no longer written and can be deleted.
- `requirements.txt` no longer installs PyInstaller (only needed to build a standalone app), so
  setup and updates are quicker. `build_app.py` installs it itself.
- The automatic tests on GitHub use the current versions of the checkout and set-up-Python actions.

## [1.4.0] - 2026-10-28

### Added
- `Setup_Windows.bat` / `Setup_Mac.command`: one double-click creates the `.venv` and installs everything.
  Since the launchers now do this by themselves (below), these are for repairing or reinstalling.
- **The launchers set the app up the first time.** Double-click `Launch_Windows.bat` or
  `Launch_Mac.command` on a new computer: it creates the `.venv` folder and installs what the app
  needs (this takes a minute or two), then starts the app. One file to double-click, first time and
  every time. If something goes wrong it shows why and waits for you instead of closing.
- **Only one copy at a time.** Opening Balance Streamer while it is already running brings the open
  window to the front, instead of starting a second copy that would fight over the same balances.
  Restart and Update and Restart still work as before.
- **Open Log Folder** and **Copy Diagnostics** in Settings → Application Settings → Troubleshooting.
  Copy Diagnostics copies the app version, your system, where the app keeps its files, how many
  balances are set up with their brands and ports, and the end of the log, ready to paste into a
  GitHub issue or an email. Your home folder is shortened to `~` and anything that looks like a
  password is blanked.
- `Troubleshoot_Windows.bat` and `Troubleshoot_Mac.command` run the app with its messages shown in a
  console window, for when something goes wrong.
- Dependabot keeps the GitHub Actions and Python dependencies up to date.

### Changed
- `Launch_Mac.command` now starts the app without keeping Terminal open: its window closes once the
  app has started. Showing the app's messages in Terminal moved to `Troubleshoot_Mac.command`.
- `Launch_Windows.bat` first checks that the app's packages work. If they don't, it says why in a
  window that stays open, instead of nothing happening.
- **Where the logs go:** still `logs/balance_streamer.log` in the data folder, which now also gets
  errors at start-up. They used to go to `startup-error.log` in the app's folder; that file is no
  longer written and can be deleted. A hard crash (in a driver or in Qt) is written to
  `logs/balance_streamer.fatal.log`. If the data folder can't be written to, the logs go to
  `%LOCALAPPDATA%\Balance Streamer\logs` on Windows or `~/Library/Logs/Balance Streamer` on a Mac.
- **Each computer remembers its own window size and position**, and the dividers in each balance
  tab. They used to be saved in `config.json`, so with a shared settings folder a Mac's layout was
  applied on the Windows PC. They are now in `window_state.json` in the app's folder. The first
  time, the app opens with the size and position the older version saved.

### Fixed
- **Apply and Restart** (Settings → Panel Management) now restarts the way Update and Restart does:
  it saves your tabs and disconnects the balances first, so the restarted app can open their ports.
  If a recording is running, it asks before restarting.
- If the app couldn't finish starting, it sometimes crashed while closing, after its message saying
  why, and left a confusing entry in `logs/balance_streamer.fatal.log`. It now closes normally.
- `Balance Streamer.app` in the app's folder: its "isn't set up yet" message now says to
  double-click `Launch_Mac.command`, which sets the app up.
- On Windows, saving settings sometimes failed with "Access is denied" when SyncThing or antivirus
  had `config.json` open for a moment, so the change was lost. The app now retries for about a second.

## [1.3.0] - 2026-10-15

### Added
- **Version in the bottom-right corner** of the window. When a newer release is out it turns orange
  and says the version is **out of date**, with an **Update to …** link that opens the update.
- **Update check at startup**: the app asks GitHub for the latest release a moment after it opens.
  Turn it off with **Check for updates when the app starts** in Settings → Application Settings.
- **Desktop icon without asking twice**: the first time the app starts on a computer it offers to
  put a Balance Streamer icon (with the balance picture) on the desktop, and after each update it
  refreshes that icon by itself.
- **Balance Streamer.app** in the app's folder on macOS: double-click it to start the app without
  a Terminal window.
- If the app can't start, it says why in a message box and writes `startup-error.log`.

### Changed
- `Launch_Windows.bat` starts the app without leaving a console window open.
- `Launch_Mac.command` is now the troubleshooting launcher (it shows the app's messages in Terminal).
- On Windows the app has its own taskbar entry and icon instead of grouping with other Python programs.
- The Mac desktop icon is made with Pillow, so it no longer depends on macOS's `sips` tool.

### Fixed
- Closing a balance tab within half a second of opening it could raise an error when its delayed
  auto-connect fired.

## [1.2.0] - 2026-10-15

### Added
- **Create Desktop Shortcut** (Settings → Application Settings). On Windows it makes a desktop
  shortcut with the balance icon that opens the app without the black console window. On a Mac it
  makes a small Balance Streamer app on the desktop that you can also drag to the Dock or
  Applications. The shortcut starts this copy of the app, so it keeps working after updates, and
  pressing the button again replaces it.
- The app's windows, taskbar entry and Dock icon now show the balance icon.

## [1.1.1] - 2026-10-14

### Fixed
- **Check for Updates** said "Couldn't reach GitHub" on Macs that use Python from python.org,
  which has no certificate store of its own. It now brings its own certificates (the `certifi`
  package), and a certificate problem gets its own message.
- An update check that fails for an expected reason (offline, no releases yet) no longer writes a
  full error trace to the log.

## [1.1.0] - 2026-10-14

### Added
- **Check for Updates** (Settings → Application Settings) replaces Restart Application. It shows the
  running version, asks GitHub for the latest release, and can update a `git clone` copy to it and
  restart. It never pulls unreleased work, never overwrites files you changed, and goes back to the
  old version if installing the new requirements fails. ZIP copies and standalone builds get a link
  to the release page.
- **Error log** at `logs/balance_streamer.log` in the data folder. Problems that used to be skipped
  silently are now recorded there.
- `python -m balance_streamer` starts the app.

### Changed
- An error nobody expected is now logged and shown in a message instead of closing the app, so a
  recording keeps going.
- If the backup file can't be written, the tab's status says so (recording carries on).
- An unreadable `config.json` is kept as `config.json.unreadable` instead of being overwritten with
  the default settings.
- The dark and light themes now use Qt's built-in Fusion style with the same colours, replacing the
  `pyqtdarktheme` package. Ticked check boxes are easier to see in dark mode.
- The Help page lists the four supported balances and their serial settings correctly. It no longer
  tells Mettler Toledo and Ohaus users to turn on continuous mode, which the app doesn't need.
- The code is now the `balance_streamer` package instead of one 2,600-line script.
  `multi_balance_stream.py` still starts the app, so the launchers work as before.

### Fixed
- The chart's **Timestamp** axis showed Duration instead of clock time, so gaps after a pause or a
  recovered session never appeared.
- Recover Session could leave the time and mass columns different lengths when a backup row was
  damaged; damaged rows are now skipped whole.
- Logging a calibration point or restoring a session no longer fails without a message.

### Upgrading from 1.0.0
1.0.0 has no update button. Update once by hand in the app's folder:
`git pull`, then `pip install -r requirements.txt` with the virtual environment's Python
(`.venv\Scripts\python -m pip install -r requirements.txt` on Windows,
`.venv/bin/python -m pip install -r requirements.txt` on macOS). After that, use Check for Updates.

## [1.0.0] - 2026-10-14

First tracked release. The app has been in daily lab use since mid-2026; this release gives it a
version number, tests and a proper README.

### What it does
- Streams several balances at once (Mettler Toledo, Ohaus Adventurer, Bonvoisin, Lachoi), one tab each.
- Live mass and flow-rate chart with Savitzky-Golay derivatives and Mean, Median, EMA, Butterworth or
  Adaptive smoothing.
- Excel export with a documentation sheet, data and chart; file names from token templates.
- Auto-save, auto-stop, Quick Save, crash-recovery backups (kept 30 days) and Recover Session.
- Data and settings live outside the code folder and can be shared between computers through a
  synced folder.

### Added
- `balance-streamer` command when installed with pip.
- Automated tests (balance parsers, flow rates, file names, Excel export) that run without a screen.
- Continuous integration on Windows, macOS and Linux, with a secret scan of the whole history.
- README with a screenshot, setup steps for Windows and macOS, and an explanation of where files go.

### Changed
- Dependencies are listed in `pyproject.toml` with minimum versions; `requirements.txt` still works
  for the launchers and `build_app.py`.
- The theme library `pyqtdarktheme` is pinned to 0.1.7 so every computer gets the same look.

Earlier versions were co-developed with Google Gemini in Antigravity; development continues with
Claude (Anthropic).

[Unreleased]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v2.5.0...HEAD
[2.5.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v2.4.0...v2.5.0
[2.4.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v2.3.0...v2.4.0
[2.3.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v2.2.0...v2.3.0
[2.2.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.8.1...v2.0.0
[1.8.1]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.8.0...v1.8.1
[1.8.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/brandonbtm29/Balance-Streamer-GUI/releases/tag/v1.0.0
