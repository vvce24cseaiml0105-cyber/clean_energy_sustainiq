"""The hourly ledger: 8,760 rows per year, one per hour, every number derived from sealed readings.

Problems 2 and 3:
  solar_used = min(solar_made, load)       exported solar is never counted as ours
  grid_co2   = grid_import x hourly factor (CEA annual x Grid-India hour-of-day profile)
  diesel_co2 = litres x 2.68
"""
import numpy as np
import pandas as pd

from .config import (CEA_FACTORS, DIESEL_KG_CO2_PER_L, DIESEL_KWH_PER_L, EXPECTED_ROWS, MATERIALITY_THRESHOLD,
                     fy_hours, hourly_factor_profile)
from .sun import clearsky_ghi, elevation

SOURCES = ["solar", "grid_import", "grid_export", "diesel"]


def readings_frame(db, site_id):
    rows = db.q("SELECT id, ts, source, kwh, litres, n_raw, status FROM readings WHERE site_id=? "
                "AND status != 'duplicate' ORDER BY id", (site_id,))
    return pd.DataFrame(rows, columns=["id", "ts", "source", "kwh", "litres", "n_raw", "status"])


def weather_frame(db, site_id, hours):
    w = pd.DataFrame(db.q("SELECT ts, ghi, temp, source FROM weather WHERE site_id=? ORDER BY rowid", (site_id,)))
    if w.empty:
        return pd.DataFrame({"ghi": 0.0, "temp": 25.0}, index=hours)
    w = w.drop_duplicates("ts", keep="last")
    w.index = pd.to_datetime(w["ts"])
    return w[["ghi", "temp"]].reindex(hours).interpolate().bfill().ffill()


_GEO = {}


def geometry(site, hours):
    key = (site["lat"], site["lon"], hours[0], len(hours))
    if key not in _GEO:
        mid = hours + pd.Timedelta(minutes=30)
        _GEO[key] = (elevation(mid, site["lat"], site["lon"]), clearsky_ghi(mid, site["lat"], site["lon"]))
    return _GEO[key]


def rule_flags(site, wide, hours):
    """Physics & sanity rules on the raw solar meter. Returns dict hour_index -> reason."""
    solar = wide["solar"].values
    el, cs = geometry(site, hours)
    cap = site["kwp"] * cs / 1000 * 1.05 + 1.0
    flags = {}
    for i in np.where((solar > 0.5) & (el < -2))[0]:
        flags[i] = "solar at night"
    run_start = 0
    for i in range(1, len(solar) + 1):
        if i == len(solar) or not (solar[i] == solar[i - 1] and solar[i] > 0 and not np.isnan(solar[i])):
            if i - run_start >= 3:
                for k in range(run_start, i):
                    flags[k] = "stuck meter (same value %d h)" % (i - run_start)
            run_start = i
    for i in np.where(solar > cap)[0]:
        flags.setdefault(i, "above clear-sky physics cap")
    return flags, cap, el


class Ledger:
    """Builds and caches the hourly ledger for one site."""

    def __init__(self, db, site):
        self.db, self.site = db, site
        self.hours = fy_hours(site["fy"])
        self.idx = {t.strftime("%Y-%m-%d %H:00"): i for i, t in enumerate(self.hours)}
        self._build()

    # ------------------------------------------------------------------------------------------ build
    def _build(self):
        db, site, hours = self.db, self.site, self.hours
        r = readings_frame(db, site["id"])
        n = len(hours)
        wide = {s: np.full(n, np.nan) for s in SOURCES}
        status = {s: np.array([""] * n, dtype=object) for s in SOURCES}
        litres = np.zeros(n)
        r["pos"] = r["ts"].map(self.idx)
        r = r.dropna(subset=["pos"])
        r["pos"] = r["pos"].astype(int)
        g = r.groupby(["source", "pos"], sort=False).agg(kwh=("kwh", "sum"), litres=("litres", "sum"),
                                                         status=("status", "first")).reset_index()
        for src, part in g.groupby("source"):
            if src not in wide:
                continue
            pos = part["pos"].values
            wide[src][pos] = part["kwh"].values
            status[src][pos] = part["status"].values
            if src == "diesel":
                litres[pos] = np.nan_to_num(part["litres"].values.astype(float))
        raw = pd.DataFrame(wide, index=hours)
        self.raw = raw
        self.weather = weather_frame(db, site["id"], hours)
        self.flags, self.cap, self.elev = rule_flags(site, raw, hours)

        # gap candidates: missing, partial, rule-flagged
        gaps = []
        self.window = {}
        for src in ("solar", "grid_import"):
            v = raw[src].values
            have = np.where(~np.isnan(v))[0]
            if not len(have):
                continue
            self.window[src] = (int(have[0]), int(have[-1]))
            for i in np.where(np.isnan(v))[0]:
                if have[0] <= i <= have[-1]:
                    gaps.append((i, src, "meter gap"))
            for i in np.where(status[src] == "partial")[0]:
                gaps.append((i, src, "partial hour"))
        for i, why in self.flags.items():
            gaps.append((i, "solar", why))
        self.gaps = {(i, s): why for i, s, why in gaps}

        est = self._approved_estimates()
        solar = raw["solar"].values.copy()
        imp = raw["grid_import"].values.copy()
        exp = raw["grid_export"].values.copy()
        dkwh = np.nan_to_num(raw["diesel"].values)
        origin = {"solar": np.array(["meter"] * n, dtype=object), "grid_import": np.array(["meter"] * n, dtype=object)}
        missing = {"solar": np.zeros(n, bool), "grid_import": np.zeros(n, bool)}
        for (i, src), why in self.gaps.items():
            arr = solar if src == "solar" else imp
            if (i, src) in est:
                arr[i] = est[(i, src)]["kwh"]
                origin[src][i] = "estimated"
            elif why == "partial hour":
                origin[src][i] = "partial"
            else:
                arr[i] = np.nan if why == "meter gap" else 0.0
                if why == "meter gap" and src == "solar" and self.elev[i] < -2:
                    arr[i] = 0.0                    # night: physics says zero, not a gap
                    origin[src][i] = "night-zero"
                else:
                    origin[src][i] = "missing"
                    missing[src][i] = True
        night_gap = [(k) for k, w in self.gaps.items() if w == "meter gap" and k[1] == "solar" and self.elev[k[0]] < -2]
        for k in night_gap:
            self.gaps.pop(k)

        exp = np.where(np.isnan(raw["grid_import"].values) & np.isnan(exp), 0.0, exp)
        self.missing = missing
        self.origin = origin
        solar0, imp0, exp0 = np.nan_to_num(solar), np.nan_to_num(imp), np.nan_to_num(exp)
        load = np.clip(solar0 - exp0, 0, None) + imp0 + dkwh
        used = np.minimum(solar0, load)
        f = hourly_factor_profile(site["fy"])[hours.hour.values]
        self.df = pd.DataFrame({
            "solar": solar0, "imp": imp0, "exp": exp0, "diesel_kwh": dkwh, "diesel_l": litres,
            "load": load, "solar_used": used, "solar_unused": solar0 - used, "factor": f,
            "grid_co2": imp0 * f, "diesel_co2": litres * DIESEL_KG_CO2_PER_L,
            "flat_grid_co2": imp0 * CEA_FACTORS[site["fy"]],
        }, index=hours)
        self.df["co2"] = self.df["grid_co2"] + self.df["diesel_co2"]
        self.estimated_mask = (origin["solar"] == "estimated") | (origin["grid_import"] == "estimated")

    def _approved_estimates(self):
        rows = self.db.q("""
            SELECT e.*, (SELECT d.decision FROM decisions d WHERE d.estimate_id=e.id ORDER BY d.id DESC LIMIT 1) AS decision
            FROM estimates e WHERE e.site_id=? AND e.run_id=(SELECT run_id FROM estimates WHERE site_id=? ORDER BY id DESC LIMIT 1)
        """, (self.site["id"], self.site["id"]))
        self.estimates = rows
        return {(self.idx[r["ts"]], r["source"]): r for r in rows if r["decision"] == "approve" and r["ts"] in self.idx}

    # ------------------------------------------------------------------------------------------ views
    def summary(self):
        d = self.df
        fy = self.site["fy"]
        tot = d[["solar", "imp", "exp", "diesel_kwh", "diesel_l", "load", "solar_used", "grid_co2", "diesel_co2",
                 "flat_grid_co2", "co2"]].sum()
        load = tot["load"] or 1
        co2 = tot["co2"] or 1
        hourly_share = tot["solar_used"] / load
        bill_share = tot["solar"] / load
        by_month = d.groupby(d.index.to_period("M")).agg(
            grid_co2=("grid_co2", "sum"), diesel_co2=("diesel_co2", "sum"), solar_used=("solar_used", "sum"),
            imp=("imp", "sum"), diesel_kwh=("diesel_kwh", "sum"), load=("load", "sum"), solar=("solar", "sum"),
            exp=("exp", "sum"), flat=("flat_grid_co2", "sum"))
        avg = d.groupby(d.index.hour).agg(solar_used=("solar_used", "mean"), imp=("imp", "mean"),
                                         diesel=("diesel_kwh", "mean"), unused=("solar_unused", "mean"),
                                         factor=("factor", "mean"), load=("load", "mean"))
        n_est = int(self.estimated_mask.sum())
        est_co2 = float(d.loc[self.origin["grid_import"] == "estimated", "grid_co2"].sum())
        missing_h = int(self.missing["solar"].sum() + self.missing["grid_import"].sum())
        return {
            "site": self.site, "fy": fy, "cea_factor": CEA_FACTORS[fy], "hours": len(d),
            "totals": {
                "co2_t": tot["co2"] / 1000, "grid_co2_t": tot["grid_co2"] / 1000, "diesel_co2_t": tot["diesel_co2"] / 1000,
                "solar_made_kwh": tot["solar"], "solar_used_kwh": tot["solar_used"], "solar_unused_kwh": tot["solar"] - tot["solar_used"],
                "meter_export_kwh": tot["exp"], "grid_kwh": tot["imp"], "diesel_kwh": tot["diesel_kwh"], "diesel_l": tot["diesel_l"],
                "load_kwh": tot["load"], "flat_grid_co2_t": tot["flat_grid_co2"] / 1000,
                "hidden_co2_t": (tot["grid_co2"] - tot["flat_grid_co2"]) / 1000,
                "intensity_kg_per_kwh": tot["co2"] / load,
            },
            "shares": {
                "energy": {"solar": hourly_share, "grid": tot["imp"] / load, "diesel": tot["diesel_kwh"] / load},
                "carbon": {"solar": 0.0, "grid": tot["grid_co2"] / co2, "diesel": tot["diesel_co2"] / co2},
                "bill_view_solar": bill_share, "hourly_solar": hourly_share,
                "export_pct": (tot["solar"] - tot["solar_used"]) / (tot["solar"] or 1),
            },
            "avg_day": {k: avg[k].round(2).tolist() for k in avg.columns},
            "monthly": {"month": [str(p) for p in by_month.index],
                        **{k: (by_month[k] / (1000 if k in ("grid_co2", "diesel_co2", "flat") else 1)).round(3).tolist()
                           for k in by_month.columns}},
            "quality": {"estimated_hours": n_est, "missing_hours": missing_h,
                        "estimated_co2_t": est_co2 / 1000,
                        "materiality": est_co2 / co2, "material": est_co2 / co2 > MATERIALITY_THRESHOLD,
                        "gap_candidates": len(self.gaps)},
        }

    def hour(self, ts):
        i = self.idx[ts]
        row = self.df.iloc[i]
        return {"ts": ts, "index": i, **{k: float(v) for k, v in row.items()},
                "origin_solar": self.origin["solar"][i], "origin_grid": self.origin["grid_import"][i],
                "flag": self.flags.get(i), "cap": float(self.cap[i]),
                "ghi": float(self.weather["ghi"].iloc[i]), "temp": float(self.weather["temp"].iloc[i])}

    def day(self, date):
        d = self.df.loc[date]
        return {"ts": [t.strftime("%Y-%m-%d %H:00") for t in d.index],
                **{k: d[k].round(3).tolist() for k in ("solar_used", "solar_unused", "imp", "diesel_kwh", "factor", "co2", "load")},
                "origin_solar": [self.origin["solar"][self.idx[t.strftime('%Y-%m-%d %H:00')]] for t in d.index],
                "origin_grid": [self.origin["grid_import"][self.idx[t.strftime('%Y-%m-%d %H:00')]] for t in d.index]}

    def monte_carlo(self, runs=1000, seed=1):
        """Draw every approved estimate from its q10-q90 band; return CO2 and solar-share ranges."""
        rng = np.random.default_rng(seed)
        d = self.df
        ests = [e for e in self.estimates if e.get("decision") == "approve" and e["ts"] in self.idx]
        base_co2 = d["co2"].sum()
        base_used, base_load = d["solar_used"].sum(), d["load"].sum()
        if not ests:
            return {"runs": runs, "co2_t": [base_co2 / 1000] * 3, "solar_share": [base_used / base_load] * 3, "n": 0}
        z = 1.2816
        co2 = np.full(runs, base_co2)
        used = np.full(runs, base_used)
        load = np.full(runs, base_load)
        for e in ests:
            i = self.idx[e["ts"]]
            sd = max((e["high"] - e["low"]) / (2 * z), 1e-6)
            s = np.clip(rng.normal(e["kwh"], sd, runs), 0, e["cap"] if e["cap"] else None)
            delta = s - e["kwh"]
            if e["source"] == "grid_import":
                co2 += delta * d["factor"].iloc[i]
                load += delta
            else:
                row = d.iloc[i]
                new_load = np.clip(s - row["exp"], 0, None) + row["imp"] + row["diesel_kwh"]
                used += np.minimum(s, new_load) - row["solar_used"]
                load += new_load - row["load"]
        q = lambda a: [float(np.percentile(a, 5)), float(np.median(a)), float(np.percentile(a, 95))]
        return {"runs": runs, "co2_t": [x / 1000 for x in q(co2)], "solar_share": q(used / load), "n": len(ests)}
