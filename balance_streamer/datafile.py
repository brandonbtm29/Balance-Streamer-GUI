"""Reading readings back from a file (the Load Data button). No Qt here.

Reads the app's own Excel files (their Data sheet), its backup CSV files, and other CSV or Excel
files with a time column and a mass column. Columns are found by their headers: a Timestamp, a
Duration or elapsed time (minutes, or seconds when the header says so), a Mass or Weight, and a Flow
(optional). With no duration column the time comes from the timestamps.
"""

import csv
import datetime
import os
import re
from dataclasses import dataclass, field

import openpyxl

MAX_ROWS = 2_000_000


class DataFileError(ValueError):
    """A file that can't be read as readings, in words for the person loading it."""


@dataclass
class Readings:
    timestamps: list = field(default_factory=list)  # "YYYY-MM-DD HH:MM:SS.mmm" or "" when unknown
    minutes: list = field(default_factory=list)
    masses: list = field(default_factory=list)
    flows: list = field(default_factory=list)  # None where the file has none
    skipped: int = 0  # rows without a number where one was needed

    def __len__(self):
        return len(self.minutes)

    def start(self):
        """When the readings began, if the timestamps say so."""
        return parse_time(self.timestamps[0]) if self.timestamps else None


def parse_time(value):
    if isinstance(value, datetime.datetime):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        pass
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")  # 0,80 written with a decimal comma
    match = re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text)
    return float(text) if match else None


def _stamp(value):
    if isinstance(value, datetime.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    return str(value).strip() if value is not None else ""


def find_columns(header):
    """Which column holds what, from a header row: a dict with keys timestamp, duration (and
    duration_seconds), mass and flow; missing ones are absent."""
    cols = {}
    for i, cell in enumerate(header):
        h = str(cell or "").strip().lower()
        if not h:
            continue
        if "flow" in h:
            cols.setdefault("flow", i)
        elif "mass" in h or "weight" in h:
            cols.setdefault("mass", i)
        elif (
            "duration" in h
            or "elapsed" in h
            or h in ("minutes", "min", "time (min)", "time (s)", "seconds", "sec")
        ):
            if "duration" not in cols:
                cols["duration"] = i
                cols["duration_seconds"] = bool(re.search(r"\(s\)|\bsec|second", h))
        elif "timestamp" in h or "date" in h or h == "time":
            cols.setdefault("timestamp", i)
    return cols


def _from_rows(rows, where):
    """Readings from rows (a list or an iterator) whose first non-empty row is the header."""
    rows = iter(rows)
    header = None
    for row in rows:
        if row and any(str(c or "").strip() for c in row):
            header = list(row)
            break
    if header is None:
        raise DataFileError(f"{where} is empty.")
    cols = find_columns(header)
    if "mass" not in cols:
        raise DataFileError(f"{where} has no Mass or Weight column (its columns: {_names(header)}).")
    if "duration" not in cols and "timestamp" not in cols:
        raise DataFileError(f"{where} has no Duration or Timestamp column (its columns: {_names(header)}).")

    out = Readings()
    first_time = None
    for row in rows:
        if len(out) >= MAX_ROWS:
            break
        row = list(row)

        def get(key, row=row):
            i = cols.get(key)
            return row[i] if i is not None and i < len(row) else None

        mass = _number(get("mass"))
        stamp = get("timestamp")
        if "duration" in cols:
            minutes = _number(get("duration"))
            if minutes is not None and cols.get("duration_seconds"):
                minutes /= 60.0
        else:
            when = parse_time(stamp)
            if when is not None and first_time is None:
                first_time = when
            minutes = (when - first_time).total_seconds() / 60.0 if when is not None else None
        if mass is None or minutes is None:
            if any(str(c or "").strip() for c in row):
                out.skipped += 1
            continue
        out.timestamps.append(_stamp(stamp))
        out.minutes.append(minutes)
        out.masses.append(mass)
        out.flows.append(_number(get("flow")) if "flow" in cols else None)
    if not len(out):
        raise DataFileError(f"{where} has no readings (rows with a time and a mass).")
    return out


def _names(header):
    return ", ".join(str(c) for c in header if str(c or "").strip()) or "none"


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        return _from_rows(csv.reader(f, dialect), os.path.basename(path))


def read_excel(path):
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # not a workbook, or damaged
        raise DataFileError(f"Couldn't open {os.path.basename(path)} as an Excel file ({e}).") from None
    try:
        names = wb.sheetnames
        order = (["Data"] if "Data" in names else []) + [n for n in names if n != "Data"]
        problems = []
        for name in order:  # the app's Data sheet first, then any sheet that has readings
            try:
                return _from_rows(
                    wb[name].iter_rows(values_only=True), f'{os.path.basename(path)} (sheet "{name}")'
                )
            except DataFileError as e:
                problems.append(str(e))
        raise DataFileError(
            problems[0] if len(problems) == 1 else f"No sheet with readings in {os.path.basename(path)}."
        )
    finally:
        wb.close()


def read_data_file(path):
    """Readings from an .xlsx or .csv file (other extensions are tried as CSV)."""
    if not os.path.isfile(path):
        raise DataFileError(f"{path} isn't a file.")
    if path.lower().endswith((".xlsx", ".xlsm")):
        return read_excel(path)
    try:
        return read_csv(path)
    except UnicodeDecodeError:
        raise DataFileError(f"{os.path.basename(path)} isn't a text (CSV) file.") from None
