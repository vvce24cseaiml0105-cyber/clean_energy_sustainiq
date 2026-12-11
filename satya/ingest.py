"""Adapters: any meter file, any interval -> one row per source per hour.

Problem 1 (scattered data, different intervals) is solved here. Each output row remembers how many raw
rows built it, so a partial hour (meter dropped out for 20 minutes) is visible, never silently summed.
"""
import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta

from .config import DIESEL_KWH_PER_L

FORMATS = {
    "solar": "timestamp, solar_kwh  (any interval: 5/15/30/60 min)",
    "grid": "timestamp, import_kwh, export_kwh  (any interval)",
    "diesel": "date, start, stop, litres  (one row per generator run)",
    "combined": "timestamp, solar_kwh, grid_import_kwh, grid_export_kwh, diesel_kwh  (hourly)",
}


def _norm(h):
    return h.strip().lower().replace(" ", "_")


def detect_kind(header):
    h = set(map(_norm, header))
    if {"grid_import_kwh", "solar_kwh"} <= h:
        return "combined"
    if {"date", "start", "stop", "litres"} <= h:
        return "diesel"
    if {"import_kwh", "export_kwh"} <= h:
        return "grid"
    if "solar_kwh" in h or "generation_kwh" in h:
        return "solar"
    raise ValueError("Unrecognised columns: " + ", ".join(header) + ". Expected one of: "
                     + " | ".join(FORMATS.values()))


def _ts(s):
    s = s.strip().replace("T", " ")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s[:19] if fmt.endswith("%S") else s[:16], fmt)
        except ValueError:
            continue
    raise ValueError(f"Bad timestamp: {s!r}")


def _hour(dt):
    return dt.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%d %H:00")


def _rows_per_hour(times):
    if len(times) < 3:
        return 1
    diffs = sorted((b - a).total_seconds() / 60 for a, b in zip(times, times[1:]) if b > a)
    step = diffs[len(diffs) // 2] if diffs else 60
    return max(1, int(round(60 / max(step, 1))))


def _interval_series(rows, cols):
    """Generic interval meter -> {(hour, col): [sum, count]} + expected rows/hour."""
    times = [_ts(r["timestamp"]) for r in rows]
    per_hour = _rows_per_hour(times)
    acc = defaultdict(lambda: [0.0, 0])
    for t, r in zip(times, rows):
        for col, source in cols.items():
            v = r.get(col, "")
            if v is None or str(v).strip() == "":
                continue
            a = acc[(_hour(t), source)]
            a[0] += float(v)
            a[1] += 1
    return acc, per_hour


def parse(text):
    """Return (kind, hourly_rows). hourly row = {ts, source, kwh, litres, n_raw, status}."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    reader.fieldnames = [_norm(f) for f in reader.fieldnames or []]
    kind = detect_kind(reader.fieldnames)
    rows = list(reader)
    out = []
    if kind == "diesel":
        acc = defaultdict(lambda: [0.0, 0])
        for r in rows:
            start = _ts(f"{r['date']} {r['start']}")
            stop = _ts(f"{r['date']} {r['stop']}")
            if stop <= start:
                stop += timedelta(days=1)
            litres = float(r["litres"])
            minutes = (stop - start).total_seconds() / 60
            t = start
            while t < stop:
                nxt = min(stop, t.replace(minute=0, second=0) + timedelta(hours=1))
                share = (nxt - t).total_seconds() / 60 / minutes
                a = acc[_hour(t)]
                a[0] += litres * share
                a[1] += 1
                t = nxt
        for ts, (litres, n) in sorted(acc.items()):
            out.append({"ts": ts, "source": "diesel", "kwh": litres * DIESEL_KWH_PER_L, "litres": litres,
                        "n_raw": n, "status": "measured"})
        return kind, out

    if kind == "solar":
        col = "solar_kwh" if "solar_kwh" in reader.fieldnames else "generation_kwh"
        cols = {col: "solar"}
    elif kind == "grid":
        cols = {"import_kwh": "grid_import", "export_kwh": "grid_export"}
    else:
        cols = {"solar_kwh": "solar", "grid_import_kwh": "grid_import", "grid_export_kwh": "grid_export",
                "diesel_kwh": "diesel"}
    acc, per_hour = _interval_series(rows, cols)
    for (ts, source), (kwh, n) in sorted(acc.items()):
        litres = None
        if source == "diesel":
            if kwh <= 0:
                continue
            litres = kwh / DIESEL_KWH_PER_L
        status = "measured" if n >= per_hour else "partial"
        out.append({"ts": ts, "source": source, "kwh": kwh, "litres": litres, "n_raw": n, "status": status})
    return kind, out
