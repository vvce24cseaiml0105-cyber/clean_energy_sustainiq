"""SatyaLedger application service: organisations, sites, users, ingestion, and everything the API exposes."""
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import time

import numpy as np

from . import checks, claims, datagen, gaps, planner, proof
from .config import (APP_NAME, CEA_FACTORS, DEFAULT_FY, DEFAULT_PRICES, DIESEL_KG_CO2_PER_L, DIESEL_KWH_PER_L,
                     GRID_MIX_SOURCE, METHOD_VERSION, hourly_factor_profile)
from .db import DB
from .engine import Ledger
from .hashing import canonical, reading_hash, sha256
from .ingest import FORMATS, parse

ROLES = {"viewer": 1, "auditor": 2, "admin": 3}

METHODOLOGY = {
    "version": METHOD_VERSION,
    "time_basis": "1 row per hour (8,760 per year), IST",
    "solar_used": "min(solar made, site load) each hour; exported solar never counted",
    "load": "solar made - solar exported + grid import + diesel kWh",
    "grid_co2": "grid kWh x hourly factor; hourly factor = CEA annual factor x Grid-India hour-of-day profile "
                "(thermal 0.97, gas 0.45 t/MWh), normalised so its daily mean equals the CEA factor",
    "diesel_co2": f"litres x {DIESEL_KG_CO2_PER_L} kg/L; kWh = litres x {DIESEL_KWH_PER_L}",
    "gaps": "LightGBM q10/q50/q90 estimate, capped at clear-sky physics; human approval required; undecided = rejected",
    "cea": CEA_FACTORS,
}

DEMO_USERS = [("admin", "Sustainability Officer", "admin", "admin123"),
              ("auditor", "External Auditor", "auditor", "audit123"),
              ("viewer", "Campus Viewer", "viewer", "view123")]


def pw_hash(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()


def pw_ok(pw, stored):
    salt = stored.split("$")[0]
    return hmac.compare_digest(pw_hash(pw, salt), stored)


class Forbidden(Exception):
    pass


class App:
    def __init__(self, root):
        self.root = root
        self.store = os.path.join(root, "store")
        os.makedirs(self.store, exist_ok=True)
        self.db_path = os.path.join(self.store, "satya.db")
        self.data_dir = os.path.join(root, "data")
        secret_file = os.path.join(self.store, "secret.key")
        if not os.path.exists(secret_file):
            with open(secret_file, "w") as f:
                f.write(secrets.token_hex(32))
        with open(secret_file) as f:
            self.secret = f.read().strip().encode()
        self.db = DB(self.db_path)
        self._ledgers = {}
        self._version = 0
        self._last_verify = {}
        self._anoms = {}

    # ---------------------------------------------------------------------------------------- auth
    def login(self, username, password):
        u = self.db.one("SELECT * FROM users WHERE username=?", (username,))
        if not u or not pw_ok(password, u["pw_hash"]):
            raise Forbidden("Wrong username or password")
        exp = int(time.time()) + 12 * 3600
        msg = f"{u['id']}.{exp}"
        sig = hmac.new(self.secret, msg.encode(), "sha256").hexdigest()[:32]
        proof.audit(self.db, u["username"], u["role"], "LOGIN")
        return {"token": f"{msg}.{sig}", "user": self.public_user(u)}

    def public_user(self, u):
        org = self.db.one("SELECT name FROM orgs WHERE id=?", (u["org_id"],))
        return {"id": u["id"], "username": u["username"], "name": u["name"], "role": u["role"],
                "org_id": u["org_id"], "org": org["name"] if org else ""}

    def user_from_token(self, token):
        try:
            uid, exp, sig = token.split(".")
            good = hmac.new(self.secret, f"{uid}.{exp}".encode(), "sha256").hexdigest()[:32]
            if not hmac.compare_digest(sig, good) or int(exp) < time.time():
                return None
            return self.db.one("SELECT * FROM users WHERE id=?", (int(uid),))
        except Exception:
            return None

    @staticmethod
    def need(user, role):
        if ROLES[user["role"]] < ROLES[role]:
            raise Forbidden(f"This needs the {role} role (you are {user['role']})")

    def site(self, user, site_id):
        s = self.db.one("SELECT * FROM sites WHERE id=? AND org_id=?", (site_id, user["org_id"]))
        if not s:
            raise Forbidden("Site not in your organisation")
        return s

    # ---------------------------------------------------------------------------------------- seed
    def is_seeded(self):
        return self.db.one("SELECT COUNT(*) AS n FROM sites")["n"] > 0

    def seed(self, log=print):
        if self.is_seeded():
            return
        if not os.path.exists(os.path.join(self.data_dir, "campus", "solar_inverter_15min.csv")):
            log("  generating one year of demo meter data ...")
            datagen.main(self.data_dir)
        org = self.db.x("INSERT INTO orgs(name) VALUES (?)", ("Demo Sustainability Group",))
        for username, name, role, pw in DEMO_USERS:
            self.db.x("INSERT INTO users(org_id, username, name, role, pw_hash) VALUES (?,?,?,?,?)",
                      (org, username, name, role, pw_hash(pw)))
        proof.audit(self.db, "system", "admin", "GENESIS", None, {"app": APP_NAME, "methodology": METHODOLOGY})
        sysuser = {"username": "system", "role": "admin", "org_id": org}
        for s in datagen.SITES:
            sid = self.db.x("INSERT INTO sites(org_id, name, kind, lat, lon, kwp, fy, input_format) VALUES (?,?,?,?,?,?,?,?)",
                            (org, s["name"], s["kind"], s["lat"], s["lon"], s["kwp"], DEFAULT_FY, s["format"]))
            proof.audit(self.db, "system", "admin", "SITE_CREATED", sid, {k: s[k] for k in ("name", "kind", "lat", "lon", "kwp")})
            d = os.path.join(self.data_dir, s["key"])
            order = ["weather_hourly.csv", "solar_inverter_15min.csv", "grid_meter_30min.csv", "diesel_logbook.csv",
                     "energy_combined_hourly.csv", "grid_bills.csv", "certificates.csv", "solar_inverter_patch.csv"]
            for fn in order:
                p = os.path.join(d, fn)
                if os.path.exists(p):
                    log(f"  {s['name']}: ingest {fn}")
                    with open(p, "rb") as f:
                        self.upload(sysuser, sid, fn, f.read(), reseal=False)
            log(f"  {s['name']}: seal + gap model")
            proof.seal(self.db, sid, "system", "admin", METHODOLOGY)
            self.rerun_gaps(sysuser, sid)

    # ----------------------------------------------------------------------------------- ingestion
    def upload(self, user, site_id, filename, content, reseal=True):
        if isinstance(content, str):
            content = content.encode()
        text = content.decode("utf-8-sig")
        sha = sha256(content)
        site = self.db.one("SELECT * FROM sites WHERE id=?", (site_id,))
        if self.db.one("SELECT id FROM uploads WHERE site_id=? AND sha256=?", (site_id, sha)):
            proof.audit(self.db, user["username"], user["role"], "UPLOAD_REJECTED_DUPLICATE", site_id, {"file": filename, "sha256": sha})
            raise ValueError(f"'{filename}' was already ingested (identical SHA-256). Nothing added.")
        header = [h.strip().lower() for h in next(csv.reader(io.StringIO(text)))]
        kind = None
        if {"ghi_wm2", "temp_c"} <= set(header):
            kind = "weather"
        elif {"month", "kwh"} <= set(header):
            kind = "bills"
        elif "cert_id" in header:
            kind = "certificates"
        rows = list(csv.DictReader(io.StringIO(text)))
        if kind:
            uid = self.db.x("INSERT INTO uploads(site_id, kind, filename, sha256, n_rows, content, uploaded_by, uploaded_at) "
                            "VALUES (?,?,?,?,?,?,?,?)", (site_id, kind, filename, sha, len(rows), content, user["username"], proof.now()))
            if kind == "weather":
                self.db.many("INSERT INTO weather(site_id, ts, ghi, temp, source) VALUES (?,?,?,?,?)",
                             [(site_id, r["timestamp"][:13] + ":00", float(r["ghi_wm2"]), float(r["temp_c"]),
                               r.get("source") or "NASA POWER format (demo)") for r in rows])
            elif kind == "bills":
                self.db.many("INSERT INTO bills(site_id, month, kwh, amount) VALUES (?,?,?,?)",
                             [(site_id, r["month"], float(r["kwh"]), float(r.get("amount_inr") or 0)) for r in rows])
            else:
                self.db.many("INSERT INTO certificates(site_id, cert_id, month, mwh, status, buyer) VALUES (?,?,?,?,?,?)",
                             [(site_id, r["cert_id"], r["month"], float(r["mwh"]), r["status"], r["buyer"]) for r in rows])
            proof.audit(self.db, user["username"], user["role"], "UPLOAD", site_id,
                        {"file": filename, "sha256": sha, "kind": kind, "rows": len(rows), "upload_id": uid})
            self.invalidate()
            return {"kind": kind, "rows": len(rows), "file": filename, "sha256": sha}

        kind, hourly = parse(text)
        hours = set(Ledger_hours(site))
        inside = [r for r in hourly if r["ts"] in hours]
        existing = {(r["ts"], r["source"]) for r in self.db.q(
            "SELECT ts, source FROM readings WHERE site_id=? AND status!='duplicate'", (site_id,))}
        uid = self.db.x("INSERT INTO uploads(site_id, kind, filename, sha256, n_rows, content, uploaded_by, uploaded_at) "
                        "VALUES (?,?,?,?,?,?,?,?)", (site_id, kind, filename, sha, len(rows), content, user["username"], proof.now()))
        out, dups, partial = [], 0, 0
        for r in inside:
            st = r["status"]
            if (r["ts"], r["source"]) in existing:
                st = "duplicate"
                dups += 1
            partial += st == "partial"
            h = reading_hash(site_id, r["ts"], r["source"], r["kwh"], r["litres"], r["n_raw"], st, sha)
            out.append((site_id, r["ts"], r["source"], r["kwh"], r["litres"], r["n_raw"], uid, st, h))
        self.db.many("INSERT INTO readings(site_id, ts, source, kwh, litres, n_raw, upload_id, status, hash) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", out)
        summary = {"file": filename, "sha256": sha, "kind": kind, "raw_rows": len(rows), "hourly_rows": len(out),
                   "outside_fy": len(hourly) - len(inside), "duplicates_blocked": dups, "partial_hours": partial,
                   "upload_id": uid}
        proof.audit(self.db, user["username"], user["role"], "UPLOAD", site_id, summary)
        if reseal:
            proof.seal(self.db, site_id, user["username"], user["role"], METHODOLOGY)
        self.invalidate()
        return summary

    def invalidate(self, readings=True):
        """Drop cached ledgers. Anomaly ranks depend only on readings, so decisions keep them."""
        self._version += 1
        if readings:
            self._anoms.clear()

    def ledger(self, site):
        c = self._ledgers.get(site["id"])
        if c and c[0] == self._version:
            return c[1]
        L = Ledger(self.db, site)
        self._ledgers[site["id"]] = (self._version, L)
        return L

    # ------------------------------------------------------------------------------------ views
    def sites(self, user):
        out = []
        for s in self.db.q("SELECT * FROM sites WHERE org_id=? ORDER BY id", (user["org_id"],)):
            n = self.db.one("SELECT COUNT(*) AS n FROM readings WHERE site_id=?", (s["id"],))["n"]
            out.append({**s, "readings": n})
        return out

    def create_site(self, user, body):
        self.need(user, "admin")
        sid = self.db.x("INSERT INTO sites(org_id, name, kind, lat, lon, kwp, fy, input_format) VALUES (?,?,?,?,?,?,?,?)",
                        (user["org_id"], body["name"], body.get("kind", "college"), float(body["lat"]), float(body["lon"]),
                         float(body["kwp"]), body.get("fy", DEFAULT_FY), "separate"))
        proof.audit(self.db, user["username"], user["role"], "SITE_CREATED", sid, body)
        return {"id": sid}

    def overview(self, user, site_id):
        site = self.site(user, site_id)
        L = self.ledger(site)
        s = L.summary()
        s["uploads"] = self.db.q("SELECT id, kind, filename, sha256, n_rows, uploaded_by, uploaded_at FROM uploads "
                                 "WHERE site_id=? ORDER BY id", (site_id,))
        s["factors"] = {"profile": hourly_factor_profile(site["fy"]).round(4).tolist(), "source": GRID_MIX_SOURCE}
        y = proof.latest_seals(self.db, site_id, "year").get("FY")
        s["year_seal"] = y["root"] if y else None
        s["last_verify"] = self._last_verify.get(site_id)
        s["formats"] = FORMATS
        return s

    def coverage(self, user, site_id):
        """One character per hour per source: m=meter e=estimated p=partial x=missing n=night-zero f=flagged."""
        L = self.ledger(self.site(user, site_id))
        code = {"meter": "m", "estimated": "e", "partial": "p", "missing": "x", "night-zero": "n"}
        out = {}
        for src in ("solar", "grid_import"):
            o = [code.get(v, "m") for v in L.origin[src]]
            if src == "solar":
                for i in L.flags:
                    if o[i] == "x":
                        o[i] = "f"
            out[src] = "".join(o)
        out["start"] = L.hours[0].strftime("%Y-%m-%d")
        return out

    def day(self, user, site_id, date):
        return self.ledger(self.site(user, site_id)).day(date)

    # ------------------------------------------------------------------------------------- gaps
    def gaps_view(self, user, site_id):
        site = self.site(user, site_id)
        L = self.ledger(site)
        est = L.estimates
        if site_id not in self._anoms:
            self._anoms[site_id] = gaps.anomalies(L) if L.window.get("solar") else []
        mc = L.monte_carlo()
        counts = {"approve": 0, "reject": 0, None: 0}
        for e in est:
            counts[e["decision"]] = counts.get(e["decision"], 0) + 1
        reasons = {}
        for e in est:
            reasons[e["reason"].split(" (")[0]] = reasons.get(e["reason"].split(" (")[0], 0) + 1
        s = L.summary()
        return {"estimates": est, "anomalies": self._anoms[site_id], "monte_carlo": mc,
                "counts": {"approved": counts["approve"], "rejected": counts["reject"], "undecided": counts[None]},
                "reasons": reasons, "quality": s["quality"], "co2_t": s["totals"]["co2_t"], "method": gaps.METHOD,
                "physics": "pvlib clear-sky (Ineichen)" if gaps_have_pvlib() else "Haurwitz clear-sky"}

    def decide(self, user, site_id, ids, decision, note=""):
        self.need(user, "admin")
        self.site(user, site_id)
        if decision not in ("approve", "reject"):
            raise ValueError("decision must be approve or reject")
        t = proof.now()
        self.db.many("INSERT INTO decisions(estimate_id, decision, actor, at, note) VALUES (?,?,?,?,?)",
                     [(int(i), decision, user["username"], t, note) for i in ids])
        proof.audit(self.db, user["username"], user["role"], "GAP_" + decision.upper(), site_id,
                    {"estimate_ids": [int(i) for i in ids][:50], "n": len(ids), "note": note})
        self.invalidate(readings=False)
        return {"n": len(ids)}

    def rerun_gaps(self, user, site_id):
        self.need(user, "admin")
        site = self.db.one("SELECT * FROM sites WHERE id=?", (site_id,))
        L = self.ledger(site)
        if not L.window.get("solar") and not L.window.get("grid_import"):
            return {"n": 0}
        run_id, rows = gaps.run(self.db, L, user["username"])
        proof.audit(self.db, user["username"], user["role"], "GAP_ESTIMATES", site_id,
                    {"run_id": run_id, "n": len(rows), "method": gaps.METHOD})
        self.invalidate(readings=False)
        return {"run_id": run_id, "n": len(rows)}

    def fetch_nasa(self, user, site_id):
        """Pull hourly GHI + temperature from NASA POWER for the site's coordinates (needs internet)."""
        self.need(user, "admin")
        site = self.site(user, site_id)
        import requests
        y = 2000 + int(site["fy"][2:4])
        r = requests.get("https://power.larc.nasa.gov/api/temporal/hourly/point", timeout=60, params={
            "parameters": "ALLSKY_SFC_SW_DWN,T2M", "community": "RE", "latitude": site["lat"],
            "longitude": site["lon"], "start": f"{y}0401", "end": f"{y + 1}0331", "format": "JSON",
            "time-standard": "LST"})
        p = r.json()["properties"]["parameter"]
        ghi, tmp = p["ALLSKY_SFC_SW_DWN"], p["T2M"]
        lines = ["timestamp,ghi_wm2,temp_c,source"]
        for k in sorted(ghi):
            ts = f"{k[:4]}-{k[4:6]}-{k[6:8]} {k[8:10]}:00"
            lines.append(f"{ts},{max(ghi[k], 0)},{tmp.get(k, 25)},NASA POWER")
        return self.upload(user, site_id, f"nasa_power_{site['lat']}_{site['lon']}.csv", "\n".join(lines))

    # ----------------------------------------------------------------------------------- checks
    def checks(self, user, site_id):
        site = self.site(user, site_id)
        return checks.run(self.db, self.ledger(site))

    # ------------------------------------------------------------------------------------ proof
    def verify(self, user, site_id):
        self.need(user, "auditor")
        self.site(user, site_id)
        v = proof.verify(self.db, site_id)
        v["at"] = proof.now()
        v["by"] = user["username"]
        self._last_verify[site_id] = {"ok": v["ok"], "at": v["at"], "n": len(v["changed"])}
        proof.audit(self.db, user["username"], user["role"], "VERIFY", site_id,
                    {"ok": v["ok"], "changed": [c["reading_id"] for c in v["changed"]], "bad_days": v["bad_days"][:10]})
        return v

    def tamper(self, user, site_id, mode, ts=None):
        """DEMO: an insider shrinks one hour's grid reading so a 40%-solar hour reads 80% solar."""
        self.need(user, "admin")
        site = self.site(user, site_id)
        L = self.ledger(site)
        d = L.df
        if not ts:
            share = d["solar_used"] / d["load"].where(d["load"] > 0)
            ok = ((share > 0.38) & (share < 0.42) & (d["imp"] > 20) & (d["diesel_kwh"] == 0)
                  & (np.array(L.origin["solar"]) == "meter") & (np.array(L.origin["grid_import"]) == "meter")
                  & (d.index.hour >= 10) & (d.index.hour <= 14))
            cand = d.index[ok]
            if not len(cand):
                raise ValueError("No suitable hour found for the demo")
            ts = cand[len(cand) // 2].strftime("%Y-%m-%d %H:00")
        r = self.db.one("SELECT * FROM readings WHERE site_id=? AND ts=? AND source='grid_import' AND status!='duplicate'", (site_id, ts))
        if not r:
            raise ValueError("No grid reading at that hour")
        before = L.hour(ts)
        target = 0.8
        new_imp = max(0.0, before["solar_used"] / target - before["solar_used"] - before["diesel_kwh"])
        res = proof.tamper(self.db, site_id, r, mode, new_imp)
        self.invalidate()
        after = self.ledger(site).hour(ts)
        res["share_before"] = before["solar_used"] / before["load"] if before["load"] else 0
        res["share_after"] = after["solar_used"] / after["load"] if after["load"] else 0
        res["co2_before_kg"], res["co2_after_kg"] = before["co2"], after["co2"]
        return res

    def restore(self, user, site_id):
        self.need(user, "admin")
        self.site(user, site_id)
        n = proof.restore(self.db, site_id)
        proof.audit(self.db, user["username"], user["role"], "DEMO_RESTORE", site_id, {"readings_restored": n})
        self.invalidate()
        return {"restored": n}

    def audit_log(self, user, site_id, limit=200):
        self.need(user, "auditor")
        rows = self.db.q("SELECT * FROM audit_log WHERE site_id=? OR site_id IS NULL ORDER BY id DESC LIMIT ?", (site_id, limit))
        return {"entries": rows, "chain": proof.verify_chain(self.db)}

    def trace(self, user, site_id, kind, key):
        site = self.site(user, site_id)
        L = self.ledger(site)
        uploads = {u["id"]: u for u in self.db.q("SELECT id, filename, sha256, kind, uploaded_by, uploaded_at FROM uploads WHERE site_id=?", (site_id,))}
        year = proof.latest_seals(self.db, site_id, "year").get("FY")
        out = {"kind": kind, "key": key, "site": site["name"], "year_seal": year["root"] if year else None,
               "last_verify": self._last_verify.get(site_id)}
        if kind == "hour":
            h = L.hour(key)
            rs = self.db.q("SELECT * FROM readings WHERE site_id=? AND ts=? ORDER BY id", (site_id, key))
            for r in rs:
                u = uploads[r["upload_id"]]
                r["file"] = u["filename"]
                r["upload_sha"] = u["sha256"]
                r["hash_ok"] = reading_hash(site_id, r["ts"], r["source"], r["kwh"], r["litres"], r["n_raw"], r["status"], u["sha256"]) == r["hash"]
            ests = [e for e in L.estimates if e["ts"] == key]
            for e in ests:
                e["history"] = self.db.q("SELECT decision, actor, at FROM decisions WHERE estimate_id=? ORDER BY id", (e["id"],))
            ds = proof.latest_seals(self.db, site_id, "day").get(key[:10])
            ms = proof.latest_seals(self.db, site_id, "month").get(key[:7])
            out.update({"hour": h, "readings": rs, "estimates": ests, "day_seal": ds, "month_seal": ms,
                        "formula": [
                            f"load = solar {h['solar']:.1f} − export {h['exp']:.1f} + grid {h['imp']:.1f} + diesel {h['diesel_kwh']:.1f} = {h['load']:.1f} kWh",
                            f"solar used = min({h['solar']:.1f}, {h['load']:.1f}) = {h['solar_used']:.1f} kWh",
                            f"grid CO₂ = {h['imp']:.1f} kWh × {h['factor']:.3f} kg/kWh (hour {key[11:13]}) = {h['grid_co2']:.1f} kg",
                            f"diesel CO₂ = {h['diesel_l']:.1f} L × 2.68 = {h['diesel_co2']:.1f} kg"]})
        elif kind == "month":
            d = L.df.loc[key]
            ms = proof.latest_seals(self.db, site_id, "month").get(key)
            bill = self.db.one("SELECT kwh FROM bills WHERE site_id=? AND month=?", (site_id, key))
            n = self.db.one("SELECT COUNT(*) AS n FROM readings WHERE site_id=? AND ts LIKE ?", (site_id, key + "%"))["n"]
            out.update({"month_seal": ms, "n_readings": n, "formula": [
                f"grid CO₂ = Σ {len(d)} hours × hourly factor = {d['grid_co2'].sum()/1000:,.2f} t",
                f"diesel CO₂ = {d['diesel_l'].sum():,.0f} L × 2.68 = {d['diesel_co2'].sum()/1000:,.2f} t",
                f"flat-factor view would say {d['flat_grid_co2'].sum()/1000:,.2f} t grid CO₂",
                f"grid kWh {d['imp'].sum():,.0f} vs bill {bill['kwh']:,.0f} ({(d['imp'].sum()-bill['kwh'])/bill['kwh']*100:+.1f}%)" if bill else "no bill on record"],
                "audit": self.db.q("SELECT id, at, actor, role, action, hash FROM audit_log WHERE site_id=? ORDER BY id DESC LIMIT 6", (site_id,))})
        else:
            s = L.summary()
            t = s["totals"]
            f = {
                "co2": [f"Σ grid kWh × hourly factor = {t['grid_co2_t']:,.1f} t", f"Σ diesel L × 2.68 = {t['diesel_co2_t']:,.1f} t",
                        f"total = {t['co2_t']:,.1f} t CO₂ over {s['hours']:,} hours"],
                "solar_share": [f"Σ min(solar, load) = {t['solar_used_kwh']:,.0f} kWh", f"Σ load = {t['load_kwh']:,.0f} kWh",
                                f"share = {s['shares']['hourly_solar']*100:.1f}% (bill view {s['shares']['bill_view_solar']*100:.1f}%)"],
                "hidden": [f"hourly grid CO₂ {t['grid_co2_t']:,.1f} t − flat (× {s['cea_factor']}) {t['flat_grid_co2_t']:,.1f} t",
                           f"= {t['hidden_co2_t']:,.1f} t hidden by yearly averaging"],
            }.get(key, [f"{key}: derived from {s['hours']:,} hourly ledger rows"])
            n = self.db.one("SELECT COUNT(*) AS n FROM readings WHERE site_id=?", (site_id,))["n"]
            out.update({"formula": f, "n_readings": n, "uploads": list(uploads.values()),
                        "audit": self.db.q("SELECT id, at, actor, role, action, hash FROM audit_log WHERE site_id=? ORDER BY id DESC LIMIT 8", (site_id,)),
                        "months": len(proof.latest_seals(self.db, site_id, "month"))})
        return out

    # ------------------------------------------------------------------------------- claims/plan
    def claim(self, user, site_id, text):
        site = self.site(user, site_id)
        sold = next((c.get("sold_mwh", 0) for c in checks.run(self.db, self.ledger(site)) if c["id"] == "certs"), 0)
        r = claims.judge(text, self.ledger(site), sold)
        proof.audit(self.db, user["username"], user["role"], "CLAIM_CHECK", site_id, {"text": text[:300], "verdict": r["verdict"]})
        return r

    def plan(self, user, site_id, levers, prices):
        L = self.ledger(self.site(user, site_id))
        return planner.plan(planner.base_arrays(L), levers, prices)

    def roadmap(self, user, site_id, levers, prices, campuses=100):
        L = self.ledger(self.site(user, site_id))
        return planner.roadmap(planner.base_arrays(L), levers, prices, campuses)

    def efficiency(self, user, site_id):
        L = self.ledger(self.site(user, site_id))
        B = planner.base_arrays(L)
        base = planner.dispatch(B)
        tips = [
            ("Shift 100 kW of evening load (18–21 h) to noon", dict(shift_kw=100)),
            ("LED + HVAC tune-up: 10% efficiency", dict(eff=0.10)),
            ("Add 150 kWp rooftop solar (IPP)", dict(extra_kwp=150)),
            ("300 kWh battery: store noon surplus, cover outages", dict(batt_kwh=300)),
            ("Green power tariff for remaining grid", dict(green=True)),
        ]
        out = []
        for label, kw in tips:
            r = planner.dispatch(B, **kw)
            out.append({"tip": label, "t_saved": base["co2_t"] - r["co2_t"], "inr_saved": base["cost"] - r["cost"]})
        out.sort(key=lambda x: -x["t_saved"])
        return {"tips": out, "base_co2_t": base["co2_t"]}

    def limits_sim(self, user, site_id, body):
        L = self.ledger(self.site(user, site_id))
        g = lambda k: float(body[k]) if body.get(k) not in (None, "", 0, "0") else None
        return planner.limits(planner.base_arrays(L), g("co2_limit_t"), g("grid_cap_t"), g("diesel_cap_l"),
                              float(body.get("battery_kwh") or 0))

    def limits_get(self, user, site_id):
        self.site(user, site_id)
        r = self.db.one("SELECT * FROM limits WHERE site_id=? ORDER BY id DESC LIMIT 1", (site_id,))
        return {**json.loads(r["payload"]), "set_by": r["actor"], "at": r["at"]} if r else None

    def limits_set(self, user, site_id, body):
        self.need(user, "admin")
        self.site(user, site_id)
        payload = {k: body.get(k) for k in ("co2_limit_t", "grid_cap_t", "diesel_cap_l", "battery_kwh")}
        self.db.x("INSERT INTO limits(site_id, payload, actor, at) VALUES (?,?,?,?)",
                  (site_id, canonical(payload), user["username"], proof.now()))
        proof.audit(self.db, user["username"], user["role"], "LIMITS_SET", site_id, payload)
        return payload

    # ----------------------------------------------------------------------------------- report
    def report(self, user, site_id):
        self.need(user, "auditor")
        site = self.site(user, site_id)
        s = self.overview(user, site_id)
        v = proof.verify(self.db, site_id)
        payload = {"site": site["name"], "fy": site["fy"], "totals": s["totals"], "shares": s["shares"],
                   "quality": s["quality"], "verified": v["ok"], "year_seal": s["year_seal"]}
        rid = self.db.x("INSERT INTO reports(site_id, period, payload, seal, at) VALUES (?,?,?,?,?)",
                        (site_id, site["fy"], canonical(payload), s["year_seal"], proof.now()))
        proof.audit(self.db, user["username"], user["role"], "REPORT_ISSUED", site_id, {"report_id": rid, "year_seal": s["year_seal"]})
        return {"id": rid, **payload, "monthly": s["monthly"], "checks": checks.run(self.db, self.ledger(site)),
                "methodology": METHODOLOGY}

    def public_seal_check(self, site_id, seal):
        v = proof.verify(self.db, site_id)
        site = self.db.one("SELECT name, fy FROM sites WHERE id=?", (site_id,))
        return {"site": site["name"] if site else "?", "fy": site["fy"] if site else "?",
                "seal_on_report": seal, "current_seal": v["year_seal"],
                "match": seal == v["year_seal"] and v["ok"], "ledger_intact": v["ok"],
                "changed": len(v["changed"])}

    def export_csv(self, user, site_id):
        L = self.ledger(self.site(user, site_id))
        d = L.df.copy()
        d["origin_solar"] = L.origin["solar"]
        d["origin_grid"] = L.origin["grid_import"]
        return d.round(4).to_csv(index_label="hour")

    def reset(self, user):
        self.need(user, "admin")
        self.db.conn.close()
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(self.db_path + ext):
                os.remove(self.db_path + ext)
        proof._raw_cache.clear()
        self.db = DB(self.db_path)
        self._ledgers.clear()
        self._last_verify.clear()
        self.invalidate()
        self.seed(log=lambda *_: None)
        return {"ok": True}


def Ledger_hours(site):
    from .config import fy_hours
    return fy_hours(site["fy"]).strftime("%Y-%m-%d %H:00")


def gaps_have_pvlib():
    from .sun import HAVE_PVLIB
    return HAVE_PVLIB
