"""Reduction planner (H), roadmap (I) and limit enforcement (J).

One dispatch loop re-simulates all 8,760 hours for any combination of levers, prices and limits, so every
figure on those three screens comes from the same physics.
"""
import numpy as np

from .config import BATTERY_RESERVE, DEFAULT_PRICES, DIESEL_KG_CO2_PER_L, EXPORT_WARN

EVENING = set(range(17, 24))
SHIFT_FROM, SHIFT_TO = (18, 19, 20), (11, 12, 13)
ETA = 0.95                     # one-way battery efficiency (round trip ~90%)
LIFE = {"efficiency": 10, "shift": 25, "solar": 25, "battery": 10}


def base_arrays(L):
    d = L.df
    dk = d["diesel_kwh"].values
    litres_per_kwh = d["diesel_l"].sum() / max(dk.sum(), 1e-9) if dk.sum() else 1 / 3.57
    return {"load": d["load"].values.copy(), "solar": d["solar"].values.copy(), "factor": d["factor"].values,
            "outage": dk > 0.01, "hod": L.hours.hour.values, "kwp": L.site["kwp"], "lpk": litres_per_kwh,
            "dates": L.hours, "n": len(d)}


def dispatch(B, eff=0.0, shift_kw=0.0, extra_kwp=0.0, batt_kwh=0.0, green=False, prices=None,
             co2_limit_t=None, grid_cap_t=None, diesel_cap_l=None, series=False):
    P = {**DEFAULT_PRICES, **(prices or {})}
    n = B["n"]
    load = B["load"] * (1 - eff)
    if shift_kw:
        days = load[: n - n % 24].reshape(-1, 24)
        moved = np.minimum(days[:, list(SHIFT_FROM)], shift_kw)
        days[:, list(SHIFT_FROM)] -= moved
        days[:, list(SHIFT_TO)] += moved
        load[: n - n % 24] = days.ravel()
    solar = B["solar"] * (1 + extra_kwp / B["kwp"])
    factor = (B["factor"] * 0.0) if green else B["factor"]
    if not batt_kwh and not (co2_limit_t or grid_cap_t or diesel_cap_l) and not series:
        return _fast(B, load, solar, factor, eff, green, P)
    load_l, solar_l, f_l, out_l, hod = load.tolist(), solar.tolist(), factor.tolist(), B["outage"].tolist(), B["hod"].tolist()
    cap = float(batt_kwh)
    pw = cap / 2
    soc = cap * BATTERY_RESERVE
    lim = co2_limit_t * 1000 if co2_limit_t else None
    gcap = grid_cap_t * 1000 if grid_cap_t else None
    dcap = diesel_cap_l if diesel_cap_l else None
    lpk = B["lpk"]
    imp = exp = dsl = used = ens = co2 = gco2 = 0.0
    curt = 0.0
    grid_on = diesel_on = True
    breach = {"total": None, "grid": None, "diesel": None}
    ens_hours = 0
    cum = [] if series else None
    ens_h = [] if series else None
    for i in range(n):
        L, S = load_l[i], solar_l[i]
        su = S if S < L else L
        used += su
        net = L - S
        outage = out_l[i]
        e_unmet = 0.0
        if net < 0:                                           # surplus solar: battery first, then export
            sur = -net
            ch = min(sur, pw, (cap - soc) / ETA) if cap else 0.0
            soc += ch * ETA
            if outage or not grid_on:
                curt += sur - ch
            else:
                exp += sur - ch
            if series:
                cum.append(co2); ens_h.append(0.0)
            continue
        need = net
        if cap:
            floor = 0.1 * cap if (outage or not grid_on) else cap * BATTERY_RESERVE
            if outage or not grid_on or hod[i] in EVENING:
                dis = min(need, pw, max(0.0, (soc - floor) * ETA))
                soc -= dis / ETA
                need -= dis
        if need > 0:
            if outage:
                if diesel_on:
                    lit = need * lpk
                    dsl += lit
                    co2 += lit * DIESEL_KG_CO2_PER_L
                else:
                    e_unmet = need
            elif grid_on:
                imp += need
                c = need * f_l[i]
                co2 += c
                gco2 += c
            else:
                e_unmet = need
        if e_unmet:
            ens += e_unmet
            ens_hours += 1
        if lim is not None and grid_on and co2 >= lim:
            grid_on = diesel_on = False
            breach["total"] = i
        if gcap is not None and grid_on and gco2 >= gcap:
            grid_on = False
            breach["grid"] = i
        if dcap is not None and diesel_on and dsl >= dcap:
            diesel_on = False
            breach["diesel"] = i
        if series:
            cum.append(co2); ens_h.append(e_unmet)
    solar_tot = float(solar.sum())
    cost = (imp * (P["grid_per_kwh"] + (P["green_power_premium_per_kwh"] if green else 0))
            + solar_tot * P["solar_ipp_per_kwh"] + dsl * P["diesel_per_l"] - exp * P["export_credit_per_kwh"])
    res = {"co2_t": co2 / 1000, "cost": cost, "grid_kwh": imp, "export_kwh": exp, "curtailed_kwh": curt,
           "diesel_l": dsl, "solar_kwh": solar_tot, "solar_used_kwh": used, "load_kwh": float(load.sum()),
           "export_pct": (exp + curt) / solar_tot if solar_tot else 0.0, "ens_kwh": ens, "ens_hours": ens_hours,
           "eff_saved_kwh": float(B["load"].sum() * eff),
           "breach": {k: (None if v is None else B["dates"][v].strftime("%Y-%m-%d %H:00")) for k, v in breach.items()}}
    if series:
        res["cum_co2"] = cum
        res["ens_series"] = ens_h
    return res


def _fast(B, load, solar, factor, eff, green, P):
    """Vectorised dispatch when there is no battery state and no limit to track."""
    out = B["outage"]
    net = load - solar
    used = np.minimum(solar, load).sum()
    deficit = np.clip(net, 0, None)
    surplus = np.clip(-net, 0, None)
    imp = float(np.where(out, 0, deficit).sum())
    dsl = float(np.where(out, deficit, 0).sum() * B["lpk"])
    exp = float(np.where(out, 0, surplus).sum())
    curt = float(np.where(out, surplus, 0).sum())
    co2 = float((np.where(out, 0, deficit) * factor).sum() + dsl * DIESEL_KG_CO2_PER_L)
    solar_tot = float(solar.sum())
    cost = (imp * (P["grid_per_kwh"] + (P["green_power_premium_per_kwh"] if green else 0))
            + solar_tot * P["solar_ipp_per_kwh"] + dsl * P["diesel_per_l"] - exp * P["export_credit_per_kwh"])
    return {"co2_t": co2 / 1000, "cost": cost, "grid_kwh": imp, "export_kwh": exp, "curtailed_kwh": curt,
            "diesel_l": dsl, "solar_kwh": solar_tot, "solar_used_kwh": float(used), "load_kwh": float(load.sum()),
            "export_pct": (exp + curt) / solar_tot if solar_tot else 0.0, "ens_kwh": 0.0, "ens_hours": 0,
            "eff_saved_kwh": float(B["load"].sum() * eff), "breach": {"total": None, "grid": None, "diesel": None}}


def investment(eff_saved_kwh, batt_kwh, prices):
    P = {**DEFAULT_PRICES, **(prices or {})}
    return eff_saved_kwh * P["efficiency_per_kwh_yr"] + batt_kwh * P["battery_per_kwh"]


def plan(B, levers, prices=None):
    eff = levers.get("efficiency_pct", 0) / 100
    shift = levers.get("shift_kw", 0)
    kwp = levers.get("extra_kwp", 0)
    batt = levers.get("battery_kwh", 0)
    base = dispatch(B, prices=prices)
    new = dispatch(B, eff, shift, kwp, batt, prices=prices)
    inv = investment(new["eff_saved_kwh"], batt, prices)
    saved = base["cost"] - new["cost"]

    def option(label, key, **kw):
        r = dispatch(B, prices=prices, **kw)
        i = investment(r["eff_saved_kwh"], kw.get("batt_kwh", 0), prices)
        s = base["cost"] - r["cost"]
        pb = i / s if s > 0 and i > 0 else (0 if s > 0 else None)
        return {"label": label, "key": key, "co2_saved_t": base["co2_t"] - r["co2_t"], "inr_saved": s,
                "investment": i, "payback_yr": pb,
                "loses_money": s <= 0 or (pb is not None and pb > LIFE[key]), "export_pct": r["export_pct"]}

    o_eff = levers.get("efficiency_pct") or 10
    o_shift = levers.get("shift_kw") or 100
    o_kwp = levers.get("extra_kwp") or 150
    o_batt = levers.get("battery_kwh") or 500
    options = [
        option(f"Efficiency {o_eff:.0f}%", "efficiency", eff=o_eff / 100),
        option(f"Shift {o_shift:.0f} kW to noon", "shift", shift_kw=o_shift),
        option(f"+{o_kwp:.0f} kWp solar", "solar", extra_kwp=o_kwp),
        option(f"{o_batt:.0f} kWh battery", "battery", batt_kwh=o_batt),
    ]
    return {"base": base, "new": new, "co2_saved_t": base["co2_t"] - new["co2_t"], "inr_saved": saved,
            "investment": inv, "payback_yr": (inv / saved if saved > 0 else None) if inv else (0 if saved > 0 else None),
            "export_warn": new["export_pct"] > EXPORT_WARN, "options": options, "prices": {**DEFAULT_PRICES, **(prices or {})}}


ROADMAP_DEFAULT = {"efficiency_pct": 10, "shift_kw": 100, "extra_kwp": 150, "battery_kwh": 300}


def roadmap(B, levers=None, prices=None, campuses=100):
    lv = {**ROADMAP_DEFAULT, **{k: v for k, v in (levers or {}).items() if v}}
    e, s, k, b = lv["efficiency_pct"] / 100, lv["shift_kw"], lv["extra_kwp"], lv["battery_kwh"]
    stages = [
        ("Today", "today", {}),
        ("Y1 · shift + efficiency", "y1", dict(eff=e, shift_kw=s)),
        (f"Y2 · +{k:.0f} kWp solar", "y2", dict(eff=e, shift_kw=s, extra_kwp=k)),
        (f"Y3 · {b:.0f} kWh battery", "y3", dict(eff=e, shift_kw=s, extra_kwp=k, batt_kwh=b)),
        ("Y4+ · green power", "y4", dict(eff=e, shift_kw=s, extra_kwp=k, batt_kwh=b, green=True)),
    ]
    base = dispatch(B, prices=prices)
    out = []
    for label, key, kw in stages:
        r = dispatch(B, prices=prices, **kw)
        out.append({"label": label, "key": key, "co2_t": r["co2_t"], "inr_saved": base["cost"] - r["cost"],
                    "investment": investment(r["eff_saved_kwh"], kw.get("batt_kwh", 0), prices),
                    "solar_share": r["solar_used_kwh"] / r["load_kwh"], "export_pct": r["export_pct"]})
    # 25-year view: stage n is live from year n (Y4+ from year 4 onward); battery replaced at year 11 and 21
    cum, yearly = 0.0, []
    for y in range(1, 26):
        st = out[min(y, 4)]
        cash = st["inr_saved"]
        if y == 1:
            cash -= out[1]["investment"]
        if y == 3:
            cash -= out[3]["investment"] - out[1]["investment"]
        if y in (11, 21):
            cash -= out[3]["investment"] - out[1]["investment"]
        cum += cash
        yearly.append({"year": y, "cum_inr": cum, "co2_t": st["co2_t"]})
    co2_saved_25 = sum(out[0]["co2_t"] - out[min(y, 4)]["co2_t"] for y in range(1, 26))
    final = out[-1]
    return {"stages": out, "years": yearly, "savings_25y_inr": cum, "co2_saved_25y_t": co2_saved_25,
            "levers": lv, "campuses": campuses,
            "scale": {"co2_t_per_yr": (out[0]["co2_t"] - final["co2_t"]) * campuses,
                      "inr_per_yr": final["inr_saved"] * campuses, "co2_t_25y": co2_saved_25 * campuses}}


def limits(B, co2_limit_t=None, grid_cap_t=None, diesel_cap_l=None, battery_kwh=0, prices=None):
    base = dispatch(B, prices=prices, series=True)
    r = dispatch(B, batt_kwh=battery_kwh, prices=prices, co2_limit_t=co2_limit_t, grid_cap_t=grid_cap_t,
                 diesel_cap_l=diesel_cap_l, series=True)
    cum_b = np.array(base["cum_co2"]) / 1000
    cum = np.array(r["cum_co2"]) / 1000
    ens = np.array(r["ens_series"])
    days = len(cum) // 24
    dates = [B["dates"][d * 24].strftime("%Y-%m-%d") for d in range(days)]
    need_cut = None
    if co2_limit_t and base["co2_t"] > co2_limit_t:
        need_cut = 1 - co2_limit_t / base["co2_t"]
    return {
        "dates": dates,
        "cum_unlimited_t": cum_b[23::24][:days].round(2).tolist(),
        "cum_limited_t": cum[23::24][:days].round(2).tolist(),
        "ens_daily_kwh": ens[: days * 24].reshape(days, 24).sum(1).round(1).tolist(),
        "breach": r["breach"], "ens_kwh": r["ens_kwh"], "ens_hours": r["ens_hours"],
        "ens_pct": r["ens_kwh"] / max(r["load_kwh"], 1), "co2_t": r["co2_t"], "unlimited_co2_t": base["co2_t"],
        "limit_t": co2_limit_t, "grid_cap_t": grid_cap_t, "diesel_cap_l": diesel_cap_l, "battery_kwh": battery_kwh,
        "need_cut": need_cut,
    }
