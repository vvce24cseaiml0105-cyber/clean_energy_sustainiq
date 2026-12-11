"""Synthetic but physically consistent demo data for one financial year, two sites.

Every one of the six problems is planted on purpose so the app has something real to catch:
  solar logger outage (3 days), scattered missing & partial hours, grid meter gap, solar-at-night glitch,
  stuck meter, an overlapping re-upload (+30%), a bill mismatch, a certificate sold twice.
"""
import os

import numpy as np
import pandas as pd

from .config import DIESEL_KWH_PER_L, fy_hours
from .sun import clearsky_ghi

SITES = [
    {"key": "campus", "name": "Demo College Campus", "kind": "college", "lat": 18.52, "lon": 73.85,
     "kwp": 650.0, "format": "separate"},
    {"key": "factory", "name": "Demo Factory Unit", "kind": "factory", "lat": 23.03, "lon": 72.58,
     "kwp": 1600.0, "format": "combined"},
]
PR = 0.78


def _weather(hours, lat, lon, rng):
    cs = clearsky_ghi(hours + pd.Timedelta(minutes=30), lat, lon)
    month = hours.month.values
    monsoon = np.isin(month, [6, 7, 8, 9])
    days = hours.normalize()
    uniq = days.unique()
    kd = pd.Series(np.where(np.isin(uniq.month, [6, 7, 8, 9]), rng.beta(4, 3.2, len(uniq)),
                            rng.beta(12, 2.2, len(uniq))), index=uniq)
    k = kd.reindex(days).values * rng.uniform(0.85, 1.05, len(hours))
    ghi = np.clip(cs * k, 0, None)
    base = np.array([0, 21, 23, 27, 30, 32, 27, 25, 24, 24, 23, 21, 22])[month]
    temp = base + 5.5 * np.sin((hours.hour.values - 9) / 24 * 2 * np.pi) - 2 * monsoon + rng.normal(0, 0.8, len(hours))
    return pd.DataFrame({"ghi": ghi.round(1), "temp": temp.round(1)}, index=hours)


def _load(hours, kind, rng):
    h = hours.hour.values
    dow = hours.dayofweek.values
    month = hours.month.values
    if kind == "college":
        occ = np.where((h >= 8) & (h <= 17), 1.0, 0.0) * np.where(dow < 5, 1.0, np.where(dow == 5, 0.35, 0.0))
        hostel = np.where((h >= 18) & (h <= 23), 1.0, 0.15)
        load = 130 + 380 * occ + 190 * hostel
        load *= np.where(np.isin(month, [3, 4, 5]), 1.28, np.where(np.isin(month, [12, 1]), 0.9, 1.0))
        dd = hours.day.values
        vac = (month == 5) | ((month == 6) & (dd <= 20)) | ((month == 12) & (dd >= 22)) | ((month == 1) & (dd <= 3))
        load *= np.where(vac, 0.5, 1.0)
    else:
        shift = np.where((h >= 6) & (h < 22), 1.0, 0.72)
        load = 1500 * shift * np.where(dow == 6, 0.3, 1.0)
        load *= np.where(np.isin(month, [4, 5]), 1.12, 1.0)
    return load * rng.normal(1, 0.05, len(hours))


def _outages(hours, rng, per_month=3):
    out = np.zeros(len(hours), bool)
    for m in range(12):
        for _ in range(rng.poisson(per_month)):
            day = rng.integers(0, 28)
            start = rng.choice([7, 10, 14, 18, 19, 20, 21])
            dur = rng.integers(1, 4)
            idx = np.where((hours.month == ((m + 3) % 12 + 1)) & (hours.day == day + 1) & (hours.hour == start))[0]
            if len(idx):
                out[idx[0]: idx[0] + dur] = True
    return out


def truth(site, seed=7):
    """Ground-truth hourly physics for a site (before any meter faults)."""
    rng = np.random.default_rng(seed + (0 if site["kind"] == "college" else 100))
    hours = fy_hours()
    w = _weather(hours, site["lat"], site["lon"], rng)
    load = _load(hours, site["kind"], rng)
    temp_derate = 1 - 0.004 * np.clip(w["temp"].values + 0.03 * w["ghi"].values - 25, 0, None)
    solar = site["kwp"] * w["ghi"].values / 1000 * PR * temp_derate
    outage = _outages(hours, rng)
    deficit = np.clip(load - solar, 0, None)
    diesel = np.where(outage, deficit, 0.0)
    imp = np.where(outage, 0.0, deficit)
    exp = np.where(outage, 0.0, np.clip(solar - load, 0, None))
    solar = np.where(outage & (solar > load), load, solar)   # curtailed during outage (no export path)
    litres = diesel / DIESEL_KWH_PER_L * rng.uniform(1.0, 1.08, len(hours))
    return pd.DataFrame({"solar": solar, "imp": imp, "exp": exp, "diesel": diesel, "litres": litres,
                         "load": load, "outage": outage, "ghi": w["ghi"], "temp": w["temp"]}, index=hours), rng


def _split(values, parts, rng):
    w = rng.uniform(0.8, 1.2, (len(values), parts))
    w /= w.sum(1, keepdims=True)
    return values[:, None] * w


def write_site(site, root):
    d = os.path.join(root, site["key"])
    os.makedirs(d, exist_ok=True)
    t, rng = truth(site)
    hours = t.index
    files = {}

    # Satellite weather (NASA POWER style) is coarse: it disagrees with the on-site meter hour to hour.
    days = hours.normalize()
    day_err = pd.Series(rng.normal(1, 0.10, len(days.unique())), index=days.unique())
    sat_ghi = t["ghi"].values * day_err.reindex(days).values * rng.lognormal(0, 0.16, len(hours))
    sat_ghi = np.clip(pd.Series(sat_ghi).rolling(2, min_periods=1).mean().values, 0, 1100)
    pd.DataFrame({"timestamp": hours.strftime("%Y-%m-%d %H:%M"), "ghi_wm2": sat_ghi.round(1),
                  "temp_c": (t["temp"].values + rng.normal(0, 1.2, len(hours))).round(1)}) \
        .to_csv(os.path.join(d, "weather_hourly.csv"), index=False)

    if site["format"] == "separate":
        # --- solar inverter, 15-min -------------------------------------------------------------
        sol = _split(t["solar"].values, 4, rng)
        ts15 = np.array([hours + pd.Timedelta(minutes=15 * k) for k in range(4)]).T
        keep = np.ones_like(sol, bool)
        H = pd.Series(np.arange(len(hours)), index=hours)
        keep[H["2025-07-14":"2025-07-16 23:00"].values] = False                 # 3-day logger outage
        day = np.where((t["ghi"].values > 200))[0]
        keep[rng.choice(day, 30, replace=False)] = False                         # scattered missing hours
        for i in rng.choice(day, 15, replace=False):                              # partial hours
            keep[i, rng.integers(0, 4)] = False
        night = H["2025-09-03 02:00"]
        sol[night] = 8.75                                                         # solar-at-night glitch
        stuck = H["2025-11-20 10:00":"2025-11-20 14:00"].values
        sol[stuck] = 30.85                                                        # stuck meter
        df = pd.DataFrame({"timestamp": pd.DatetimeIndex(ts15[keep]).strftime("%Y-%m-%d %H:%M"),
                           "solar_kwh": sol[keep].round(3)})
        files["solar_inverter_15min.csv"] = df
        # overlapping re-upload: same 3 days, inflated (100 made -> 130 reported)
        p = H["2025-12-01":"2025-12-03 23:00"].values
        files["solar_inverter_patch.csv"] = pd.DataFrame({
            "timestamp": pd.DatetimeIndex(ts15[p].ravel()).strftime("%Y-%m-%d %H:%M"),
            "solar_kwh": (sol[p] * 1.3).ravel().round(3)})
        # --- grid meter, 30-min -------------------------------------------------------------------
        imp, exp = _split(t["imp"].values, 2, rng), _split(t["exp"].values, 2, rng)
        ts30 = np.array([hours + pd.Timedelta(minutes=30 * k) for k in range(2)]).T
        keepg = np.ones_like(imp, bool)
        keepg[H["2025-10-06 08:00":"2025-10-06 17:00"].values] = False            # grid meter gap
        files["grid_meter_30min.csv"] = pd.DataFrame({
            "timestamp": pd.DatetimeIndex(ts30[keepg]).strftime("%Y-%m-%d %H:%M"),
            "import_kwh": imp[keepg].round(3), "export_kwh": exp[keepg].round(3)})
        # --- diesel logbook ----------------------------------------------------------------------
        runs, i = [], 0
        dmask = t["diesel"].values > 0
        while i < len(hours):
            if dmask[i]:
                j = i
                while j < len(hours) and dmask[j]:
                    j += 1
                stop = hours[j - 1] + pd.Timedelta(hours=1)
                runs.append({"date": hours[i].strftime("%Y-%m-%d"), "start": hours[i].strftime("%H:%M"),
                             "stop": stop.strftime("%H:%M"),
                             "litres": round(t["litres"].values[i:j].sum(), 1)})
                i = j
            else:
                i += 1
        files["diesel_logbook.csv"] = pd.DataFrame(runs)
    else:
        cdf = pd.DataFrame({"timestamp": hours.strftime("%Y-%m-%d %H:%M"), "solar_kwh": t["solar"].values.round(2),
                            "grid_import_kwh": t["imp"].values.round(2), "grid_export_kwh": t["exp"].values.round(2),
                            "diesel_kwh": t["diesel"].values.round(2)})
        H = pd.Series(np.arange(len(hours)), index=hours)
        cdf.loc[H["2025-08-10 09:00":"2025-08-10 14:00"].values, ["grid_import_kwh", "grid_export_kwh"]] = np.nan
        cdf.loc[H["2026-01-12":"2026-01-12 23:00"].values, "solar_kwh"] = np.nan
        files["energy_combined_hourly.csv"] = cdf

    # --- monthly grid bills (DISCOM) and renewable certificates -------------------------------------
    m = t["imp"].groupby(t.index.to_period("M")).sum()
    bill = m * rng.uniform(0.997, 1.006, len(m))
    if site["kind"] == "college":
        bill.iloc[9] *= 1.04                                                     # Jan: bill vs meter +4%
    pd.DataFrame({"month": [str(p) for p in m.index], "kwh": bill.round(0), "amount_inr": (bill * 8.5).round(0)}) \
        .to_csv(os.path.join(d, "grid_bills.csv"), index=False)
    sm = (t["solar"] - t["exp"]).groupby(t.index.to_period("M")).sum() / 1000
    certs = []
    for k, (p, mwh) in enumerate(sm.items()):
        certs.append({"cert_id": f"REC-{site['key'][:3].upper()}-{p}", "month": str(p), "mwh": round(mwh, 1),
                      "status": "sold" if k in (2,) else "retained",
                      "buyer": "Third-party buyer A" if k in (2,) else "self"})
    if site["kind"] == "college":                                                # Oct certificate sold twice
        certs[6] = {**certs[6], "status": "sold", "buyer": "Third-party buyer B"}
        certs.append({**certs[6], "buyer": "Third-party buyer C"})
    pd.DataFrame(certs).to_csv(os.path.join(d, "certificates.csv"), index=False)

    for name, df in files.items():
        df.to_csv(os.path.join(d, name), index=False)
    return d


def main(root):
    for s in SITES:
        write_site(s, root)
