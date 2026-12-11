# SatyaLedger · Campus Carbon Ledger

**SustainIQ 2026 · CE 05.** One sealed, hourly ledger for solar, grid and diesel. Every number on screen can be clicked back to the meter reading, hash and seal behind it.

```bash
pip install -r requirements.txt
python run.py            # opens http://localhost:8000 (next free port if 8000 is busy)
                         # 3D campus digital twin: http://localhost:8000/3d/
python run.py --reset    # wipe and rebuild the demo year
python -m unittest -v    # 9 end-to-end tests, at least one per problem (~20 s)
```

The first start builds one financial year (FY25-26, 8,760 hours) for two sites in about 30 s.
Demo logins: **admin / admin123** · **auditor / audit123** · **viewer / view123**.

## The six problems → where they are solved

| # | Problem | How SatyaLedger solves it | Screen |
|---|---|---|---|
| 1 | Scattered data, different intervals | Adapters for 15-min solar, 30-min grid (import/export), diesel logbook (date, start, stop, litres) or one combined CSV. Type detected from columns. Everything becomes 1 row per hour; each row keeps its raw-row count, so partial hours show. | Data & upload |
| 2 | Exported solar claimed as used | `solar_used = min(solar, load)` every hour. Exports are shown but never counted. Bill view (29.1%) vs hourly truth (27.2%) on the demo campus. | Overview |
| 3 | Monthly averages hide hourly carbon | Grid CO₂ = kWh × hourly factor (CEA annual × Grid-India hour-of-day mix, thermal 0.97 / gas 0.45 t/MWh, mean = CEA). Diesel = litres × 2.68. "CO₂ hidden by yearly averaging" = hourly − flat. | Overview |
| 4 | Meter gaps | LightGBM quantile models (q10/q50/q90) from sunshine, temperature and hour. pvlib clear-sky physics cap. Rules: solar at night, stuck meter. Isolation Forest ranks the strangest readings. A human approves or rejects each estimate; undecided = rejected. 1,000-run Monte Carlo range. Materiality vs 5%. | Gap filling |
| 5 | Double counting | used + exported ≤ made · export not counted · no hour from two uploads (100 → 130 re-upload blocked) · certificate sold twice · ledger vs DISCOM bill ±2%. | Double counting |
| 6 | Records edited later | DB triggers refuse UPDATE/DELETE · SHA-256 per reading · day/month/year Merkle seals · original files kept and hashed · hash-chained action log · year seal + QR on the report. **Verify names the exact reading** and recovers its original value. | Proof & verify |

Plus: **A** calculator · **B** efficiency ranking + 5 tips · **G** claim checker · **H** reduction planner · **I** roadmap · **J** enforced carbon limits.

## 5-minute demo

1. **Sign in as Admin → Overview.** The bill view says 29.1% solar; the hourly ledger says 27.2%, because 6.5% of solar was exported. Hourly factors add CO₂ that a flat average hides. Click **Total CO₂**: the formula, source files and hashes open.
2. **Any day, hour by hour.** Click an hour to see its meter readings, each SHA-256, and the day, month and year seals.
3. **Gap filling.** 100 suspect hours: a 3-day logger outage, partial hours, solar at night, a stuck meter. Each has an estimate band capped by physics. Isolation Forest finds the stuck meter on its own. Approve all → Monte Carlo range and materiality update.
4. **Double counting.** A re-upload claimed 130 for hours that made 100: blocked. One certificate was sold to two buyers. January's bill is 3.9% off the meter.
5. **Proof & verify → Edit a value.** A normal UPDATE is refused by the trigger. As a DB superuser the edit goes through: that hour jumps from about 40% to 80% solar. **Verify** → red. It names reading #, hour, the sealed original and the new value. Try **Edit value + rewrite its hash**: the day seal still catches it. **Restore**, then verify green.
6. **Claim checker.** "We are 60% solar" → Not supported, with a sentence the campus *can* publish.
7. **Planner → Roadmap → Limits.** Sliders re-simulate 8,760 hours. The battery shows pink: it loses money at today's prices. Set a yearly CO₂ limit: grid and diesel switch off at a named hour, and the energy-not-supplied chart shows the cost.
8. **Open sealed report** (auditor/admin): printable, with year seal and a QR code that re-verifies.

## Roles and organisations

| Role | Can |
|---|---|
| Viewer | All dashboards, calculator, planner, claim checker, click-through trails |
| Auditor | + Verify, action log, sealed report |
| Admin | + Upload, approve/reject estimates, set limits, add sites, demo tamper/restore |

An organisation holds many sites (the demo has a college campus with separate meter files and a factory with one combined CSV). Admins add sites from *Data & upload*.

## Architecture

```
CSV upload ─► ingest.py ─► readings (hourly, SHA-256, append-only) ─► proof.py seals + action chain
                                       │
weather (NASA POWER format) ─► engine.py hourly ledger (8,760 rows) ─► checks.py · claims.py
                                       │                                planner.py (dispatch loop)
                              gaps.py LightGBM · IsolationForest · pvlib
api.py (FastAPI) ─► web/ (vanilla JS + Chart.js, vendored, works offline)
```

* Storage: SQLite (`store/satya.db`). Triggers make `readings`, `uploads`, `audit_log`, `seals`, `reports`, `estimates`, `decisions` and `limits` append-only.
* Decisions, limit changes, uploads, verifications and claim checks are all entries in the hash-chained action log.
* Optional: set `GROQ_API_KEY` to let an LLM *parse* claim sentences; judging is always rule-based on ledger numbers. Admins can pull real NASA POWER weather for a site's coordinates (needs internet).

## Assumptions (editable in the planner, tagged in the UI)

Grid ₹8.5/kWh · solar IPP ₹6.2/kWh (no capex) · export credit ₹3.5/kWh · diesel ₹90/L, 3.57 kWh/L · battery ₹20,000/kWh, 90% round trip, 40% outage reserve, 0.5C, discharges 17–23 h · efficiency ₹15 per kWh/yr saved · green power +₹0.75/kWh premium. CEA factors FY22-23 0.7167, FY23-24 0.727, FY24-25 0.710, FY25-26 0.675.

## Honest limits

* **Demo data is synthetic** but physically consistent: pvlib clear-sky × weather, realistic campus and factory loads, outages covered by diesel. The faults are planted on purpose so every check has something to catch.
* **The hour-of-day grid mix is an illustrative Grid-India-shaped profile.** Production should load the daily PSP / hourly generation data.
* **A hash chain proves records weren't changed after sealing, not that the meter was right.** Cross-checks (bill match, physics cap, anomaly ranking) and, in production, signed meter readings cover that gap. The year seal is only tamper-evident if a copy lives outside the server: the printed report and QR are that copy.
* Verdicts and reports say **"consistent with this ledger"**: not certified, not third-party assured.
