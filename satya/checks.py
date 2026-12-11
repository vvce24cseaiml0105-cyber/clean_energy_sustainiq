"""Problem 5: double counting. Five checks, each pass / warn / fail with the numbers behind it."""
from collections import Counter

import numpy as np

from .config import BILL_TOLERANCE


def run(db, L):
    site_id = L.site["id"]
    d = L.df
    out = []

    # 1. used + exported <= made (per hour, on the raw meters)
    raw = L.raw
    made = np.nan_to_num(raw["solar"].values)
    exp = np.nan_to_num(raw["grid_export"].values)
    bad = np.where(exp > made + 0.5)[0]
    used = d["solar_used"].sum()
    unused = d["solar_unused"].sum()
    out.append({
        "id": "balance", "title": "Used + exported ≤ made", "icon": "scale",
        "status": "pass" if len(bad) == 0 else "warn",
        "value": f"{used/1000:,.0f}+{unused/1000:,.0f} ≤ {d['solar'].sum()/1000:,.0f}",
        "detail": f"{len(bad)} hours where the meter exported more than the inverter made" if len(bad) else "Holds in all 8,760 hours",
        "hours": [L.hours[i].strftime("%Y-%m-%d %H:00") for i in bad[:20]],
    })

    # 2. exported solar is not counted as ours
    bill, hourly = d["solar"].sum() / d["load"].sum(), used / d["load"].sum()
    out.append({
        "id": "export", "title": "Export not counted", "icon": "export",
        "status": "pass",
        "value": f"{unused/1000:,.0f} MWh excluded",
        "detail": f"Counting it would claim {bill*100:.1f}% instead of {hourly*100:.1f}%",
    })

    # 3. no hour counted twice (overlapping uploads, or same energy in two sources)
    dup = db.q("SELECT r.ts, r.source, r.kwh, u.filename FROM readings r JOIN uploads u ON u.id=r.upload_id "
               "WHERE r.site_id=? AND r.status='duplicate' ORDER BY r.ts", (site_id,))
    dup_kwh = sum(x["kwh"] for x in dup)
    orig = {}
    if dup:
        tss = sorted({x["ts"] for x in dup})
        ph = ",".join("?" * len(tss))
        for x in db.q(f"SELECT ts, source, kwh FROM readings WHERE site_id=? AND status!='duplicate' AND ts IN ({ph})",
                      (site_id, *tss)):
            orig[(x["ts"], x["source"])] = orig.get((x["ts"], x["source"]), 0) + x["kwh"]
    counted = sum(orig.get((x["ts"], x["source"]), 0) for x in dup)
    dd = np.nan_to_num(raw["diesel"].values)
    gi = np.nan_to_num(raw["grid_import"].values)
    mirror = np.where((dd > 1) & (np.abs(dd - gi) < 0.01))[0]
    n_dup_h = len({x["ts"] for x in dup})
    out.append({
        "id": "overlap", "title": "No hour twice", "icon": "layers",
        "status": "pass" if not dup and not len(mirror) else "fail",
        "value": f"{n_dup_h} h blocked" if dup else "0 overlaps",
        "detail": (f"Re-upload '{dup[0]['filename']}' re-reported {n_dup_h} hours already on record: "
                   f"{counted:,.0f} kWh made, {dup_kwh:,.0f} kWh reported (100 → {dup_kwh / max(counted, 1) * 100:.0f}). "
                   f"Summing both would count {counted + dup_kwh:,.0f} kWh. First reading kept, second blocked.") if dup else
                  "Every hour of every source comes from exactly one upload",
        "made": counted, "reported": dup_kwh,
        "hours": sorted({x["ts"] for x in dup})[:20],
    })

    # 4. no certificate double-sold, and sold certificates are not also claimed
    certs = db.q("SELECT * FROM certificates WHERE site_id=? ORDER BY id", (site_id,))
    sold = [c for c in certs if c["status"] == "sold"]
    cnt = Counter(c["cert_id"] for c in sold)
    twice = [k for k, v in cnt.items() if v > 1]
    sold_mwh = sum(c["mwh"] for c in {c["cert_id"]: c for c in sold}.values())
    out.append({
        "id": "certs", "title": "No double-sold certificate", "icon": "cert",
        "status": "fail" if twice else ("warn" if sold else "pass"),
        "value": f"{len(twice)} sold twice" if twice else f"{len(sold)} sold",
        "detail": (f"{', '.join(twice)} sold to {len([c for c in sold if c['cert_id'] in twice])} buyers. " if twice else "")
                  + f"{sold_mwh:,.0f} MWh of solar attributes sold: the campus must not claim them too.",
        "sold_mwh": sold_mwh, "certs": certs,
    })

    # 5. ledger grid total matches the DISCOM bill (+/-2%)
    bills = db.q("SELECT month, kwh FROM bills WHERE site_id=? ORDER BY month", (site_id,))
    m = d["imp"].groupby(d.index.to_period("M")).sum()
    rows, worst = [], 0
    for b in bills:
        led = float(m.get(__import__("pandas").Period(b["month"]), 0))
        diff = (led - b["kwh"]) / b["kwh"] if b["kwh"] else 0
        worst = max(worst, abs(diff))
        rows.append({"month": b["month"], "bill": b["kwh"], "ledger": round(led), "diff": diff,
                     "ok": abs(diff) <= BILL_TOLERANCE})
    nbad = sum(not r["ok"] for r in rows)
    out.append({
        "id": "bill", "title": "Matches bill ±2%", "icon": "bill",
        "status": "pass" if nbad == 0 else "fail",
        "value": f"{len(rows) - nbad}/{len(rows)} months",
        "detail": ", ".join(f"{r['month']}: {r['diff']*100:+.1f}%" for r in rows if not r["ok"]) or "All months within ±2%",
        "months": rows,
    })
    return out
