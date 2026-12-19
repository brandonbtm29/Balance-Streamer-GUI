# Balance Streamer

[![CI](https://github.com/brandonbtm29/Balance-Streamer-GUI/actions/workflows/ci.yml/badge.svg)](https://github.com/brandonbtm29/Balance-Streamer-GUI/actions/workflows/ci.yml)

A desktop app that reads several laboratory balances at once over RS-232/USB, turns the mass
readings into a live flow rate, and saves each run to Excel.

![Balance Streamer recording a run: mass and flow rate on one chart, with the readings table below](docs/screenshot.png)

*Screenshot made with simulated data: a pump running at 0.25 g/min, stepped up to 0.5 g/min at 25 minutes.*

## Why

When a pump feeds a column, the easiest honest measure of flow is the mass of liquid that comes out.
Balance Streamer logs that mass every second (or at any interval you choose) from one or more
balances, and shows the flow rate as it happens, so you can see a pump drift or a column clog while
the run is still going. It was built for column experiments in a polymer engineering lab.

## Features

- **Several balances at once**: one tab per balance, each with its own connection, chart and settings.
- **Live flow rate**: mass and flow rate (g/min) on one chart, plus a table of every reading.
- **Choice of smoothing**: a Savitzky-Golay derivative, then Mean, Median, EMA, Butterworth, or an
  Adaptive filter that matches its window to your peristaltic pump's speed and roller count.
- **Excel export**: one `.xlsx` per run with a Documentation sheet (balance, port, notes, your metadata),
  a Data sheet and a chart. File names come from a template built from tokens, for example
  `<Start Date> <Start Time> Flow rate <Material>`, where `<Material>` is a token you add yourself.
- **Auto-save and auto-stop**: save every few minutes, or stop and save when the flow drops below a
  threshold for a set time. Quick Save overwrites the last file without asking.
- **Crash protection**: every reading is also written to a backup CSV straight away. If the computer
  crashes or loses power, Recover Session brings the run back. Backups older than 30 days are deleted.
- **Balance guides**: Settings → Balance Guides shows, for each brand, how to set the balance up for
  the app, calibrate it and read its error codes, plus fixes for common connection problems.
- **Detect**: not sure which balance is on a port? Choose the port and press **Detect** next to the
  Brand box. It listens first, then only asks for a reading (it never tares or calibrates), tries
  other speeds if nothing answers, and offers the brand it found. Mettler Toledo and Ohaus are
  recognised for certain; Bonvoisin, Lachoi and other balances that send readings on their own are a
  best guess (the app reads them the same way). **Shift-click** records 10 seconds of what the balance
  sends. What it heard is saved in `Balance samples/<computer>/` in the data folder.
- **Cable memory**: each tab remembers its USB-to-serial cable by the cable's serial number, so the
  balance is found again after its cable moves to another USB socket or another computer. Cables
  without a serial number (many CH340 and Prolific ones) keep using the saved port.
- **One screen per balance**: live mass, flow rate and elapsed time above the chart, with every
  action as a button beside them (Record, Tare, Save to Excel, Quick Save, Save Graph PNG, Recover
  Session, Clear Data). The settings are in five sections down the left (Connect, Record, Chart,
  Analysis, Saving): click one to open it beside the chart, click it again to give the chart the
  whole width. Settings → Section Order sets their order.
- **Tare** above the chart; **pump calibration** in the Record section; **fitting** in Analysis
  (a line, a curve, flow approaching a steady value or your own equation; over a stretch you type,
  box on the chart or let **Find steady flow** pick), with every fit kept in a table, compared with
  the Flow set token and saved in the Excel file's Fits sheet.
- **Sharing**: from your laptop or another PC, show the lab computer's balance tabs in your own
  Balance Streamer and press their buttons (Record, Save to Excel, + New Tab...), over Tailscale.
  See [Sharing](#sharing-the-lab-computers-tabs-from-another-computer).
- **Dark or light theme**, and panels you can collapse and reorder.
- **Always know your version**: the bottom-right corner shows the version. When a newer release is
  out it turns orange ("out of date") with an **Update to …** link.
- **One-click updates**: the app checks GitHub when it starts (you can turn this off), and
  **Check for Updates** installs the newest release and restarts.
- **Desktop icon**: the first time it starts on a computer, the app offers to put a Balance Streamer
  icon on the desktop, and it refreshes that icon after every update. No terminal window opens.
- **One copy at a time**: opening the app again brings the open window to the front, instead of
  starting a second copy that would fight over the same balances.
- **Error log and diagnostics**: problems are written to a log in the data folder (one folder per
  computer) instead of being skipped silently. **Open Log Folder** and **Copy Diagnostics** (Settings →
  Application Settings → Troubleshooting) make a bug report one paste.

## Supported balances

| Balance | How it reads | Set the balance to |
|---|---|---|
| Mettler Toledo | Asks for a reading (MT-SICS `SI`) | 9600 baud, host mode |
| Ohaus Adventurer | Asks for a reading (`IP`) | 9600 baud, 8 data bits, 1 stop bit, Stable off |
| Bonvoisin | Listens to continuous output | 9600 baud, output mode 3 (continuous), zero tracking off |
| Lachoi | Listens to continuous output | 9600 baud (C3-4), continuous output (C5-0) |

All connections use 9600 baud, 8 data bits, no parity, 1 stop bit. Other balances that print a
number and a unit on each line usually work with the Bonvoisin or Lachoi setting. **Settings → Balance Guides** has a page for each brand: the menu steps to set it up,
how to calibrate it, its error codes, the right cable, and a "Start here" page for common problems
(port missing, no readings, jumpy readings, flow rate too low at slow flows).

## Install

**Easiest:** download the code (step 1 below), then double-click `Launch_Windows.bat` (Windows) or
`Launch_Mac.command` (macOS). The first time, it sets itself up: it creates the `.venv` folder and
installs everything the app needs (this takes a minute or two), then starts the app. After that it
just starts the app. `Setup_Windows.bat` and `Setup_Mac.command` are for repairs: run one if the app
says its packages are missing or broken. The manual steps follow.

You need **Python 3.11 or newer** ([python.org](https://www.python.org/downloads/)) and a USB or
RS-232 cable for each balance.

1. Download the code: **Code → Download ZIP** on GitHub, or
   ```bash
   git clone https://github.com/brandonbtm29/Balance-Streamer-GUI.git
   cd Balance-Streamer-GUI
   ```
2. Create a virtual environment and install:

   **Windows**
   ```bat
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
   **macOS**
   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```
3. Start it, with no terminal window:
   - **Windows**: double-click `Launch_Windows.bat`.
   - **macOS**: double-click `Launch_Mac.command` (its Terminal window closes once the app has
     started), or **Balance Streamer.app** in the app's folder.
4. The first time, the app asks whether to put a **Balance Streamer icon on your desktop**. Say yes,
   and from then on start it from there. (On a Mac you can also drag the desktop app to the Dock.)
   You can make the icon later with **Settings → Application Settings → Create Desktop Shortcut**.

If the app doesn't open, the launcher or a message box says why, and the details are written to
the log in the data folder (see [Where files go](#where-files-go)).
`Troubleshoot_Windows.bat` and `Troubleshoot_Mac.command` run the app with its messages visible in a
console window, which helps when asking for help. Once the app is open, **Settings → Application
Settings → Troubleshooting → Copy Diagnostics** copies the version, your system, where the app keeps
its files, your balances and ports, and the end of the log, ready to paste into a GitHub issue or an
email. **Open Log Folder** next to it shows the log files. If macOS says **Balance Streamer.app** or a
`.command` file "can't be opened" (this can happen with a ZIP download), right-click it and choose
**Open** once.

If your computer doesn't list the balance's port, install the driver for your USB-serial adapter
(for example FTDI).

## Updating

When the app starts it asks GitHub whether a newer release is out. If there is one, the version in
the bottom-right corner turns orange and says **out of date**; click **Update to …** (or press
**Check for Updates** in **Settings → Application Settings**). **Update and Restart** saves your
tabs, downloads it, reinstalls the requirements and restarts. A recording in progress stops; its
data stays in the backup file for Recover Session. Your desktop icon is refreshed automatically the
next time the app starts. To stop the check at startup, untick **Check for updates when the app
starts**.

This works when the app was installed with `git clone` (step 1 above) and needs git on the computer.
It only moves to published releases, never to unfinished work, and it won't overwrite files you
changed in the app's folder. If installing the new requirements fails, the app goes back to the
version you had. It installs only releases signed with one of the keys in `.github/allowed_signers`,
checked against the copy this computer already has (so a new release can't add its own key); if a
release isn't, the update window says why and the app stays on the version it has. Copies downloaded as a ZIP, and standalone builds, show a link to the
[release page](https://github.com/brandonbtm29/Balance-Streamer-GUI/releases/latest) instead.

Version 1.0.0 has no update button: update it once by running `git pull` in the app's folder, then
`pip install -r requirements.txt` with the virtual environment's Python.

## Using it

1. Plug in the balance and set it up as in the table above.
2. In the balance tab's **Connect** section, pick the **Balance Brand** and **COM Port** (Refresh Ports if it's missing),
   then **Connect**. Each computer remembers the port it used for each balance, so the same tab can
   be COM12 on Windows and `/dev/cu.usbserial-…` on a Mac. If a balance's port isn't on this
   computer, the tab says so and waits for you to pick one; it never connects to another port by
   itself, except where the balance's own cable is now (cable memory). Two tabs can't use the same
   port. Not sure of the brand? Choose the port and press **Detect**.
3. Press **▶ Record** above the chart to start recording, and **⏹ Stop** to stop.
4. Press **📊 Save to Excel** to save, or set up **Auto-Save** so it saves for you. The **Saving**
   section sets the folder and the file name: a template of fixed words and tokens such as
   `<Start Date> <Start Time> Flow rate <Run> C<Column> <Material>`, with the next file's name
   shown under it. Its **Metadata** rows hold each token's value for this tab; ticked ones are also
   written in the Excel file's Documentation sheet. Tokens for every tab are set in Settings →
   Global Settings, and **+ Add Token to This Tab** adds one for this tab only. **☰** beside a token
   gives it a list of values on this tab (one per line), so it becomes a drop-down: handy when
   others run the checks and each balance only ever sees a few columns or materials.
5. Add a tab for each extra balance with **+ New Tab** at the right of the tab bar (or **Add Tab**
   in the Connect section). **Save Tab Configuration** keeps a tab's brand, port and settings;
   **Load Tab Configuration**, next to + New Tab, opens one again, even after you closed it.
   Tabs and saved configurations are kept in `config.json` in the settings folder, so computers that
   share it see the same ones; each computer keeps its own port for each balance.

The strip above the chart shows the state and live readings, with the buttons in a row under them, left to right:

| Button | What it does |
|---|---|
| ▶ Record / ⏹ Stop | Start or stop logging readings (▶ Resume carries on a stopped run) |
| ⚖ Tare | Send a tare command (`T`) to the balance |
| 📊 Save to Excel | Save the run to Excel (asks where) |
| ⚡ Quick Save | Overwrite the last saved file without asking |
| 🖼 Save Graph PNG | Save the chart as an image |
| ↺ Recover Session | Restore a run from the backup files |
| 📂 Load Data | Show the readings from a saved Excel or CSV file in this tab, to look at, fit or save again (Record then starts a new run) |
| 🗑 Clear Data | Clear the readings in this tab and start a new run (asks first if they aren't saved to Excel) |

### Max load and phone alerts

Each tab's **Connect** section has the balance's **Max load** (leave it blank for its brand's: 500 g
for Lachoi, 5000 g for Bonvoisin), **Warn at** (80 % of it) and **Alert at** (90 %). When the load stays
past a level for 5 seconds, the status pill above the chart turns amber or red and shows the percentage,
here and on computers watching through Sharing, recording or not. It also shows which cable the
balance is on: each USB-to-serial cable has a serial number of its own, and the tab follows its
balance's cable from port to port, so each tab's Max load stays with its balance.

With **Settings → Alerts** turned on, each level also sends one phone alert through
[ntfy](https://ntfy.sh). Press **Make a topic** once and send it (**Copy topic**) to the people who
should get the alerts; each installs the free ntfy app and subscribes to it. If the phones already
follow a topic (the Masterflex Pump app's, say), enter that one instead. The alert level is
sent at the urgent priority. A level alerts again only after the load drops well below the warn level,
as when the jar is emptied. **Send a test alert** checks it; a tab's own checkbox keeps its warnings
off the phones. The topic is kept in `secrets.json` in the settings folder, never in the code or logs.

### Analysis: fitting a stretch of the run

The **Analysis** section fits an equation to the mass readings between **Fit Start** and **Fit End**
(minutes; t in an equation counts from Fit Start):

| Equation | Use it for | Its flow |
|---|---|---|
| Linear, m = a + b·t | a steady flow | the slope b |
| Curve (quadratic), m = a + b·t + c·t² | a flow that speeds up or slows down evenly | the mean slope |
| Approach to steady flow, m = m0 + Q·(t − τ·(1 − e^(−t/τ))) | the start of a run, as the flow rises to steady | Q |
| Custom equation | anything else: type it, e.g. `m0 + Q*t + A*exp(-t/k)` | the mean slope |

A custom equation may use + − * / ^, ( ), exp, log (ln), log10, sqrt, abs, sin, cos, tan, tanh,
pi and e; every other name is a parameter, fitted from a start of 1.

Set the stretch by typing it, with **📐 Box on chart** (drag across the chart), or with
**🔎 Find steady flow**, which picks the longest stretch where the flow stays within the given ±
(5% by default) for at least the given time (2 min) and fits it. Each fit goes in the **Fits**
table, labelled with the tab's **Cartridge Label** token (double-click to change it), with its
flow, how far that is from the **Flow set** token (mL/min, using the density given; more than 5% shows
in orange), R², the stretch, and the mean ± SD of the smoothed flow there. Click a row to see its
stretch on the chart; **Copy** puts the table on the clipboard. Save to Excel adds a **Fits** sheet
with every fit, its parameters and errors. Clear Data clears the fits with the readings.

## Sharing: the lab computer's tabs from another computer

The computer cabled to the balances keeps running Balance Streamer as usual. Your other computers
(a laptop, an office PC) can show its balance tabs in their own copy of the app and, if you allow
it, press their buttons. That computer then does it, exactly as if someone pressed the button there,
so only one app ever talks to a balance. Both computers need [Tailscale](https://tailscale.com).

1. **On the lab computer**: Settings → **Sharing** → Access: **Other computers can watch**, or
   **…watch and control**. It listens on its Tailscale address only (port 8652). Press **Pair a
   computer...**: it shows a 6-digit code for 10 minutes. (On Windows, allow the app through the
   firewall the first time.)
2. **On the other computer**: in the **Computer** box beside + New Tab, choose **Pair another
   computer...**, type the lab computer's Tailscale name (e.g. `continuous-column`) and the code.
   Pairing is once per computer; **Unpair** on the lab computer takes it back.
3. Pick the lab computer in the **Computer** box: its tabs take the place of this computer's own
   (which keep running), with the live readings, the chart and the buttons. **+ New Tab** and
   **Load Tab Configuration** add tabs there. Each tab's Connection and This tab panels connect a
   balance, rename, save its configuration or close it. Stop, Clear Data, Disconnect and Close Tab
   ask "Are you sure?" first. Pick **This computer** to go back.

**Save to Excel** and **Save Graph PNG** save on the lab computer, in its data folder under the
usual file name (never over another file); with the data folder in Syncthing they show up on your
other computers by themselves. The Record, Chart, Analysis and Saving settings, Detect and Recover
Session are changed on the lab computer itself. Settings → Sharing there lists what other computers
did, and its status bar shows who is watching. See [SECURITY.md](SECURITY.md) for how pairing works.

### Settings shared by several computers

With the settings in Syncthing, each copy of the app saves only what changed on its own computer
and keeps the rest of config.json as the other computers left it; their changes show up in the
open tabs within a few seconds. A tab's settings are saved a moment after each change. When the
same setting was changed on two computers before they synced, the computer that saved last wins.

## Where files go

The app keeps its code and its data apart:

- **Data folder**: `Documents/Balance Streamer/` by default. The app works inside this folder, so
  exports land in `Data/` and backups in `Data Backups/`. Settings → Application Settings → Data Folder
  shows where it is and opens it.
  **Sharing it between computers with [Syncthing](https://syncthing.net/):** share a folder named
  `Balance Streamer Application` inside `SyncThing` in your home folder
  (`~/SyncThing/Balance Streamer Application`, on Windows `C:\Users\<you>\SyncThing\...`) on each
  computer. When that folder exists the app uses it instead, from its next start; move anything you
  want to keep from `Documents/Balance Streamer` into it.
  Set the `UAKRON_APP_DATA_DIR` environment variable to use another folder (or `UAKRON_DATA_DIR`
  to move the parent folder).
- **Settings** (`config.json`): in the app's own folder by default. In
  **Settings → Application Settings → Settings Folder** you can move them, for example into the data
  folder so several computers share them. `UAKRON_SETTINGS_DIR` overrides this.
- **Window size, position, dividers and each balance's port**: kept per computer in
  `window_state.json` in the app's own folder (gitignored). They never move to the settings folder,
  because each computer has its own screens and port names.
- **Log**: `logs/<computer name>/balance_streamer.log` in the data folder (three files of up to 1 MB
  are kept). Each computer has its own folder, so SyncThing never has two computers writing the same
  file. Errors at start-up go there too, and a hard crash (in a driver or in Qt) leaves
  `balance_streamer.fatal.log` next to it. On Windows that file sometimes also gets a report for an
  error Windows handled itself (for example `code 0x8001010d`); if a later line says
  `exited normally`, the app didn't crash. If the data folder can't be written to, the logs go to
  `%LOCALAPPDATA%\Balance Streamer\logs` (Windows) or `~/Library/Logs/Balance Streamer` (Mac).
  **Open Log Folder** in Settings → Application Settings → Troubleshooting opens the right folder.
  If `config.json` can't be read, it is kept as `config.json.unreadable` and the app starts with
  default settings.

Neither data nor settings are ever stored in the repository; both are in `.gitignore`.

## Build a standalone app

```bash
python build_app.py
```

This installs PyInstaller (the everyday install doesn't include it) and uses it to make
`dist/Balance_Streamer/`, which runs without Python installed.
Build on the system you want to run it on (Windows for an `.exe`, macOS for a Mac app).

## Good to know

- The flow rate assumes the liquid is collected on the balance. It is reported in g/min; convert
  to mL/min with your liquid's density.
- A balance tab only records while you press ▶. Being connected isn't enough.
- Closing a tab forgets its saved connection settings.
- Closing the window while a balance is recording, or has readings not saved to Excel, asks first.
  If you close anyway, the readings stay in the backup file and **Recover Session** brings them back.
- Readings are timed when they arrive from the balance, so a busy window can't shift their times.
- The app only goes online to ask GitHub for the latest release: at startup (unless you turn that off) and when you press **Check for Updates**.

## Development

```bash
python -m pip install -e ".[dev]"
pytest              # headless Qt tests: parsers, flow rates, ports, export, errors, updater
ruff check .
ruff format .
python -m balance_streamer   # run from source
```

The code is in the `balance_streamer` package:

| Module | What's in it |
|---|---|
| `app.py` | `main()`: starts the log, moves into the data folder, makes sure only one copy runs, sets up the theme, opens the window |
| `paths.py` | Where data and settings live |
| `main_window.py` | The window: a Settings tab plus one tab per balance |
| `balance_tab.py` | One balance tab (layout, connection, recording, chart and table) |
| `flow.py`, `export.py`, `recovery.py`, `tab_config.py` | The balance tab's flow maths, saving, crash recovery and saved tab settings |
| `serial_worker.py`, `parsers.py` | Reading a balance in a background thread and decoding its lines |
| `detect.py`, `cables.py` | The Detect button (which balance is on a port) and cable memory (finding a balance's cable again) |
| `settings_tab.py`, `widgets.py` | The Settings tab and small shared widgets |
| `guides.py` | Settings → Balance Guides: set-up, calibration and troubleshooting for each brand |
| `updater.py`, `update_panel.py` | Checking GitHub and updating a git copy |
| `shortcut.py`, `shortcut_panel.py` | Desktop icon: create it, offer it on first start, refresh it after updates |
| `diagnostics_panel.py` | The Troubleshooting box: Open Log Folder and Copy Diagnostics |
| `theme.py`, `logs.py` | Dark/light theme and the error log |

`multi_balance_stream.py` only starts the app; it stays for the launchers and `build_app.py`.
`settings_location.py` (settings folder), `crash_log.py` (log file and error handling),
`single_instance.py` (one copy at a time) and `diagnostics.py` (Copy Diagnostics) are shared,
unchanged, with the other UAkron lab apps.

The tests point the app at a temporary data folder, so they never touch your real data. CI runs
them on Windows, macOS and Linux with Python 3.11 to 3.13, and scans the history for secrets.

The version number lives in one place: `__version__` in `balance_streamer/__init__.py`. Changes are
listed in [CHANGELOG.md](CHANGELOG.md). Updates find new versions through GitHub releases, so each
release needs an `vX.Y.Z` tag and a published release.

## How this was built

Balance Streamer is written and maintained by Brandon T. McReynolds with the help of AI coding
assistants. Earlier versions (before October 10, 2026) were co-developed with Google Gemini in
Antigravity. Later versions were co-developed with Claude (Anthropic); those commits list Claude as a
co-author. Brandon directs the work, reviews and tests the changes, and is responsible for the
project.

## License

[MIT](LICENSE)
