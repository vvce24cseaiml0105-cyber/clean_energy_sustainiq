"""Problem 4: missing records. Estimate, never invent.

* LightGBM quantile models (q10 / q50 / q90) from sunshine (NASA POWER GHI), temperature and hour.
* Physics cap: estimate can never exceed pvlib clear-sky output of the installed kWp.
* Isolation Forest ranks the strangest *measured* hours for a human to look at.
* Every estimate waits for a human Approve / Reject. Undecided counts as rejected.
"""
import uuid
from datetime import datetime

import numpy as np
import pandas as pd

from .hashing import canonical, sha256

try:
    import lightgbm as lgb
    HAVE_LGBM = True
except Exception:  # pragma: no cover
    HAVE_LGBM = False


def _model(alpha):
    if HAVE_LGBM:
        return lgb.LGBMRegressor(objective="quantile", alpha=alpha, n_estimators=250, learning_rate=0.05,
                                 num_leaves=31, min_child_samples=10, n_jobs=1, verbose=-1)
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(loss="quantile", quantile=alpha, max_iter=250)


METHOD = ("LightGBM" if HAVE_LGBM else "HistGradientBoosting") + " quantile q10/q50/q90"


def features(L, src):
    h = L.hours
    w = L.weather
    X = pd.DataFrame({"ghi": w["ghi"].values, "temp": w["temp"].values, "hour": h.hour, "doy": h.dayofyear})
    if src == "grid_import":
        X["dow"] = h.dayofweek
        X["month"] = h.month
        X["solar"] = np.nan_to_num(L.raw["solar"].values)
    return X


def fit_predict(L, src):
    X = features(L, src)
    y = L.raw[src].values
    bad = np.zeros(len(y), bool)
    for (i, s) in L.gaps:
        if s == src:
            bad[i] = True
    train = ~np.isnan(y) & ~bad
    if src == "grid_import":
        train &= np.nan_to_num(L.raw["diesel"].values) == 0      # outage hours are not normal grid behaviour
    preds = {}
    for a in (0.1, 0.5, 0.9):
        m = _model(a)
        m.fit(X[train], y[train])
        preds[a] = m.predict(X)
    return preds, X, train


def anomalies(L, top=12):
    """Isolation Forest over measured solar hours: rank the strangest readings."""
    from sklearn.ensemble import IsolationForest
    y = L.raw["solar"].values
    ok = ~np.isnan(y) & ((L.weather["ghi"].values > 20) | (y > 0.5))
    if ok.sum() < 50:
        return []
    kwp = L.site["kwp"]
    # Feature = how far each reading sits from what the weather says it should be (median model residual)
    Xf = features(L, "solar")
    train = ok & ~np.array([(i, "solar") in L.gaps for i in range(len(y))])
    pred = _model(0.5).fit(Xf[train], y[train]).predict(Xf)
    X = np.column_stack([(y[ok] - pred[ok]) / kwp, y[ok] / kwp])
    iso = IsolationForest(n_estimators=200, contamination="auto", random_state=0).fit(X)
    score = -iso.score_samples(X)
    idx = np.where(ok)[0]
    order = np.argsort(-score)[:top]
    lo, hi = score.min(), score.max()
    return [{"ts": L.hours[idx[k]].strftime("%Y-%m-%d %H:00"), "solar_kwh": round(float(y[idx[k]]), 1), "expected_kwh": round(float(pred[idx[k]]), 1),
             "ghi": round(float(L.weather["ghi"].values[idx[k]]), 0),
             "score": round(float((score[k] - lo) / (hi - lo + 1e-9)), 3),
             "flag": L.flags.get(int(idx[k]))} for k in order]


def run(db, L, actor):
    """Create a new estimate run for every gap candidate. Returns the number of estimates."""
    run_id = uuid.uuid4().hex[:10]
    now = datetime.now().isoformat(timespec="seconds")
    rows = []
    iso_rank = {a["ts"]: a["score"] for a in anomalies(L, top=200)}
    for src in ("solar", "grid_import"):
        if not any(s == src for (_, s) in L.gaps):
            continue
        p, X, _ = fit_predict(L, src)
        for (i, s), why in sorted(L.gaps.items()):
            if s != src:
                continue
            ts = L.hours[i].strftime("%Y-%m-%d %H:00")
            q10, q50, q90 = (float(p[a][i]) for a in (0.1, 0.5, 0.9))
            cap = float(L.cap[i]) if src == "solar" else None
            if src == "solar":
                if L.elev[i] < -2:
                    q10 = q50 = q90 = 0.0
                q10, q50, q90 = (float(np.clip(v, 0, cap)) for v in (q10, q50, q90))
            else:
                q10, q50, q90 = (max(0.0, v) for v in (q10, q50, q90))
            q10, q90 = min(q10, q50), max(q90, q50)
            rec = {"site_id": L.site["id"], "run_id": run_id, "ts": ts, "source": src, "kwh": round(q50, 3),
                   "low": round(q10, 3), "high": round(q90, 3), "cap": None if cap is None else round(cap, 3),
                   "reason": why, "method": METHOD, "anomaly": iso_rank.get(ts)}
            rec["hash"] = sha256(canonical(rec))
            rows.append(rec)
    db.many("INSERT INTO estimates(site_id, run_id, ts, source, kwh, low, high, cap, reason, method, anomaly, hash, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(r["site_id"], r["run_id"], r["ts"], r["source"], r["kwh"], r["low"], r["high"], r["cap"], r["reason"],
              r["method"], r["anomaly"], r["hash"], now) for r in rows])
    return run_id, rows
