"""End-to-end tests: one or more per problem. Builds a fresh demo year in a temp folder (~30 s).

    python -m unittest -v
"""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from satya import planner  # noqa: E402
from satya.config import CEA_FACTORS, hourly_factor_profile  # noqa: E402
from satya.ingest import parse  # noqa: E402
from satya.service import App, Forbidden  # noqa: E402


class SatyaLedgerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="satya_test_")
        cls.app = App(cls.tmp)
        cls.app.seed(log=lambda *_: None)
        cls.admin = cls.app.db.one("SELECT * FROM users WHERE username='admin'")
        cls.viewer = cls.app.db.one("SELECT * FROM users WHERE username='viewer'")
        cls.auditor = cls.app.db.one("SELECT * FROM users WHERE username='auditor'")

    @classmethod
    def tearDownClass(cls):
        cls.app.db.conn.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def L(self, sid=1):
        return self.app.ledger(self.app.site(self.admin, sid))

    # ---------------------------------------------------------------- Problem 1: scattered data
    def test_p1_any_interval_becomes_hourly(self):
        kind, rows = parse("timestamp,solar_kwh\n2025-06-01 10:00,1\n2025-06-01 10:15,2\n2025-06-01 10:30,3\n2025-06-01 10:45,4\n")
        self.assertEqual(kind, "solar")
        self.assertEqual(rows[0]["kwh"], 10)
        self.assertEqual(rows[0]["n_raw"], 4)
        kind, rows = parse("date,start,stop,litres\n2025-06-01,18:30,20:00,30\n")
        self.assertEqual(kind, "diesel")
        self.assertEqual([round(r["litres"], 3) for r in rows], [10.0, 20.0])   # 30 min + 60 min split
        kind, rows = parse("timestamp,solar_kwh,grid_import_kwh,grid_export_kwh,diesel_kwh\n2025-06-01 10:00,5,7,0,0\n")
        self.assertEqual(kind, "combined")
        self.assertEqual(len(self.L().df), 8760)
        self.assertEqual(len(self.L(2).df), 8760)

    # ---------------------------------------------------------------- Problem 2: solar used, not made
    def test_p2_exported_solar_not_counted(self):
        d = self.L().df
        self.assertTrue(np.all(d["solar_used"] <= d["solar"] + 1e-9))
        self.assertTrue(np.all(d["solar_used"] <= d["load"] + 1e-9))
        s = self.L().summary()["shares"]
        self.assertGreater(s["bill_view_solar"], s["hourly_solar"])
        self.assertGreater(s["export_pct"], 0.02)

    # ---------------------------------------------------------------- Problem 3: hourly carbon
    def test_p3_hourly_factor_and_hidden_co2(self):
        for fy, f in CEA_FACTORS.items():
            self.assertAlmostEqual(hourly_factor_profile(fy).mean(), f, places=6)
        prof = hourly_factor_profile()
        self.assertGreater(prof[20], prof[12])        # evening dirtier than noon
        t = self.L().summary()["totals"]
        self.assertAlmostEqual(t["hidden_co2_t"], t["grid_co2_t"] - t["flat_grid_co2_t"], places=6)
        d = self.L().df
        self.assertAlmostEqual(d["diesel_co2"].sum(), d["diesel_l"].sum() * 2.68, places=3)

    # ---------------------------------------------------------------- Problem 4: gaps
    def test_p4_gaps_need_human_approval(self):
        L = self.L()
        reasons = {why.split(" (")[0] for why in L.gaps.values()}
        self.assertTrue({"meter gap", "partial hour", "solar at night", "stuck meter"} <= reasons)
        self.assertEqual(L.summary()["quality"]["estimated_hours"], 0)          # undecided = rejected
        for e in L.estimates:
            if e["cap"] is not None:
                self.assertLessEqual(e["kwh"], e["cap"] + 1e-6)                    # physics cap
            self.assertLessEqual(e["low"], e["kwh"])
            self.assertLessEqual(e["kwh"], e["high"])
        night = [e for e in L.estimates if e["reason"] == "solar at night"]
        self.assertEqual(night[0]["kwh"], 0.0)
        ids = [e["id"] for e in L.estimates if e["source"] == "grid_import"]
        self.app.decide(self.admin, 1, ids, "approve")
        L2 = self.L()
        self.assertEqual(L2.summary()["quality"]["estimated_hours"], len(ids))
        mc = L2.monte_carlo()
        self.assertLessEqual(mc["co2_t"][0], mc["co2_t"][2])
        self.assertGreater(mc["co2_t"][2] - mc["co2_t"][0], 0)
        self.app.decide(self.admin, 1, ids, "reject")
        self.assertEqual(self.L().summary()["quality"]["estimated_hours"], 0)

    # ---------------------------------------------------------------- Problem 5: double counting
    def test_p5_double_counting_caught(self):
        checks = {c["id"]: c for c in self.app.checks(self.admin, 1)}
        self.assertEqual(checks["overlap"]["status"], "fail")
        self.assertAlmostEqual(checks["overlap"]["reported"] / checks["overlap"]["made"], 1.3, delta=0.02)
        self.assertEqual(checks["certs"]["status"], "fail")
        self.assertEqual(checks["bill"]["status"], "fail")
        self.assertIn("2026-01", checks["bill"]["detail"])
        with self.assertRaises(ValueError):                                        # exact re-upload
            with open(os.path.join(self.tmp, "data", "campus", "diesel_logbook.csv"), "rb") as f:
                self.app.upload(self.admin, 1, "again.csv", f.read())
        factory = {c["id"]: c for c in self.app.checks(self.admin, 2)}
        self.assertEqual(factory["overlap"]["status"], "pass")

    # ---------------------------------------------------------------- Problem 6: manipulation
    def test_p6_triggers_hashes_seals(self):
        db = self.app.db
        with self.assertRaises(sqlite3.DatabaseError):
            db.x("UPDATE readings SET kwh=0 WHERE id=1")
        with self.assertRaises(sqlite3.DatabaseError):
            db.x("DELETE FROM audit_log WHERE id=1")
        self.assertTrue(self.app.verify(self.auditor, 1)["ok"])

        r = self.app.tamper(self.admin, 1, "naive")
        self.assertIn("append-only", r["trigger_blocked"])
        self.assertAlmostEqual(r["share_after"], 0.8, places=2)
        v = self.app.verify(self.auditor, 1)
        self.assertFalse(v["ok"])
        self.assertEqual(len(v["changed"]), 1)
        c = v["changed"][0]
        self.assertEqual((c["ts"], c["source"]), (r["ts"], "grid_import"))
        self.assertAlmostEqual(c["original_kwh"], r["from_kwh"], places=2)
        self.app.restore(self.admin, 1)
        self.assertTrue(self.app.verify(self.auditor, 1)["ok"])

        r = self.app.tamper(self.admin, 1, "insider", "2025-11-03 12:00")      # also rewrites the hash
        v = self.app.verify(self.auditor, 1)
        self.assertFalse(v["ok"])
        self.assertIn("2025-11-03", v["bad_days"])
        self.assertTrue(v["changed"][0]["hash_matches_fields"])
        self.app.restore(self.admin, 1)
        v = self.app.verify(self.auditor, 1)
        self.assertTrue(v["ok"])
        self.assertTrue(v["chain"]["ok"])
        seal = self.app.public_seal_check(1, v["year_seal"])
        self.assertTrue(seal["match"])

    # ---------------------------------------------------------------- G: claims
    def test_claims(self):
        self.assertEqual(self.app.claim(self.viewer, 1, "We are 60% solar")["verdict"], "Not supported")
        self.assertEqual(self.app.claim(self.viewer, 1, "We are carbon neutral")["verdict"], "Not supported")
        self.assertEqual(self.app.claim(self.viewer, 1, "We cut emissions by 20%")["verdict"], "Cannot check")
        real = self.L().summary()["totals"]["co2_t"]
        self.assertEqual(self.app.claim(self.viewer, 1, f"We emitted {real:.0f} tonnes of CO2")["verdict"], "Supported")
        bill = self.L().summary()["shares"]["bill_view_solar"] * 100
        self.assertEqual(self.app.claim(self.viewer, 1, f"We are {bill:.0f}% solar")["verdict"], "Partly true")

    # ---------------------------------------------------------------- H / I / J
    def test_planner_roadmap_limits(self):
        B = planner.base_arrays(self.L())
        for kw in ({}, {"eff": 0.1}, {"shift_kw": 100}, {"extra_kwp": 150}):
            fast = planner.dispatch(B, **kw)
            loop = planner.dispatch(B, series=True, **kw)
            self.assertAlmostEqual(fast["co2_t"], loop["co2_t"], places=6)
        base = planner.dispatch(B)
        self.assertAlmostEqual(base["co2_t"], self.L().summary()["totals"]["co2_t"], delta=0.5)
        p = planner.plan(B, {"efficiency_pct": 10, "battery_kwh": 300})
        self.assertGreater(p["co2_saved_t"], 0)
        self.assertTrue(next(o for o in p["options"] if o["key"] == "battery")["loses_money"])
        self.assertTrue(planner.plan(B, {"extra_kwp": 400})["export_warn"])
        rm = planner.roadmap(B)
        co2 = [s["co2_t"] for s in rm["stages"]]
        self.assertEqual(co2, sorted(co2, reverse=True))
        lim = planner.limits(B, co2_limit_t=base["co2_t"] * 0.85)
        self.assertIsNotNone(lim["breach"]["total"])
        self.assertGreater(lim["ens_kwh"], 0)
        self.assertLessEqual(lim["co2_t"], base["co2_t"] * 0.85 + 1)
        free = planner.limits(B, co2_limit_t=base["co2_t"] * 2)
        self.assertIsNone(free["breach"]["total"])
        self.assertEqual(free["ens_kwh"], 0)

    # ---------------------------------------------------------------- roles
    def test_roles(self):
        with self.assertRaises(Forbidden):
            self.app.verify(self.viewer, 1)
        with self.assertRaises(Forbidden):
            self.app.decide(self.auditor, 1, [1], "approve")
        with self.assertRaises(Forbidden):
            self.app.need(self.viewer, "admin")
        with self.assertRaises(Forbidden):
            self.app.site(self.admin, 999)


if __name__ == "__main__":
    unittest.main()
