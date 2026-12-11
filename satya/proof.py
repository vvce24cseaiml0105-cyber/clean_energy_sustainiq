"""Problem 6: manipulation. Make every change visible, and name the exact reading that changed.

Layers of defence (each catches what the previous one can't):
  1. DB triggers      - UPDATE / DELETE on evidence tables is refused by the database itself.
  2. Reading hash     - SHA-256 of every hourly reading; an edited value no longer matches its hash.
  3. Day/month/year   - Merkle seals over reading hashes; an insider who also rewrites the hash breaks the seal.
     seals
  4. Raw re-derivation - the original upload file is stored (and hashed); re-parsing it recovers the true value.
  5. Hash-chained audit log - every action links to the previous one; a removed or edited action breaks the chain.
  6. Year seal on the report + QR - an external copy anyone can compare against.
"""
from collections import defaultdict
from datetime import datetime

from .hashing import canonical, merkle_root, row_hash, sha256
from .ingest import parse

GENESIS = "0" * 64


def now():
    return datetime.now().isoformat(timespec="seconds")


def audit(db, actor, role, action, site_id=None, payload=None):
    with db.lock:
        last = db.one("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1")
        prev = last["hash"] if last else GENESIS
        entry = {"at": now(), "actor": actor, "role": role, "action": action, "site_id": site_id,
                 "payload": payload or {}}
        h = sha256(prev + canonical(entry))
        db.x("INSERT INTO audit_log(at, actor, role, action, site_id, payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?,?)",
             (entry["at"], actor, role, action, site_id, canonical(entry["payload"]), prev, h))
        return h


def verify_chain(db):
    prev = GENESIS
    rows = db.q("SELECT * FROM audit_log ORDER BY id")
    for r in rows:
        import json
        entry = {"at": r["at"], "actor": r["actor"], "role": r["role"], "action": r["action"],
                 "site_id": r["site_id"], "payload": json.loads(r["payload"])}
        if r["prev_hash"] != prev or sha256(prev + canonical(entry)) != r["hash"]:
            return {"ok": False, "n": len(rows), "broken_at": r["id"], "action": r["action"]}
        prev = r["hash"]
    return {"ok": True, "n": len(rows), "head": prev}


# --------------------------------------------------------------------------------------------- seals
def _day_hashes(db, site_id):
    days = defaultdict(list)
    for r in db.q("SELECT id, ts, hash FROM readings WHERE site_id=? ORDER BY ts, source, id", (site_id,)):
        days[r["ts"][:10]].append(r["hash"])
    return days


def seal(db, site_id, actor, role, methodology):
    """Seal every day, month and the year. New seals are appended; the latest seal of a period is authoritative."""
    days = _day_hashes(db, site_id)
    t = now()
    day_roots = {d: merkle_root(h) for d, h in sorted(days.items())}
    months = defaultdict(list)
    for d, root in day_roots.items():
        months[d[:7]].append(root)
    month_roots = {m: merkle_root(r) for m, r in sorted(months.items())}
    year_root = merkle_root(list(month_roots.values()) + [sha256(canonical(methodology))])
    rows = [(site_id, "day", d, r, len(days[d]), t) for d, r in day_roots.items()]
    rows += [(site_id, "month", m, r, len(months[m]), t) for m, r in month_roots.items()]
    rows.append((site_id, "year", "FY", year_root, len(month_roots), t))
    db.many("INSERT INTO seals(site_id, level, period, root, n, at) VALUES (?,?,?,?,?,?)", rows)
    audit(db, actor, role, "SEAL", site_id, {"days": len(day_roots), "months": len(month_roots), "year_seal": year_root})
    return year_root


def latest_seals(db, site_id, level):
    return {r["period"]: r for r in db.q(
        "SELECT * FROM seals WHERE id IN (SELECT MAX(id) FROM seals WHERE site_id=? AND level=? GROUP BY period)",
        (site_id, level))}


# ------------------------------------------------------------------------------------------- verify
_raw_cache = {}


def raw_values(db, upload_id):
    """Re-derive hourly values from the stored original upload file."""
    if upload_id not in _raw_cache:
        u = db.one("SELECT content, sha256, kind FROM uploads WHERE id=?", (upload_id,))
        content = u["content"]
        ok = sha256(content) == u["sha256"]
        if u["kind"] in ("weather", "bills", "certificates"):
            _raw_cache[upload_id] = ({}, ok)
            return _raw_cache[upload_id]
        _, rows = parse(content.decode("utf-8-sig") if isinstance(content, bytes) else content)
        _raw_cache[upload_id] = ({(r["ts"], r["source"]): r for r in rows}, ok)
    return _raw_cache[upload_id]


def verify(db, site_id):
    t0 = datetime.now()
    uploads = {u["id"]: u for u in db.q("SELECT id, sha256, filename FROM uploads WHERE site_id=?", (site_id,))}
    readings = db.q("SELECT * FROM readings WHERE site_id=? ORDER BY ts, source, id", (site_id,))
    changed, by_day = [], defaultdict(list)
    for r in readings:
        by_day[r["ts"][:10]].append(r["hash"])
        if row_hash(r, uploads[r["upload_id"]]["sha256"]) != r["hash"]:
            changed.append(r)
    day_seals = latest_seals(db, site_id, "day")
    bad_days = [d for d, s in day_seals.items() if merkle_root(by_day.get(d, [])) != s["root"]]
    for d in by_day:
        if d not in day_seals:
            bad_days.append(d)
    # Pinpoint: for every bad day, compare each reading against the original upload file
    suspects = {r["id"]: r for r in changed}
    for d in bad_days:
        for r in readings:
            if r["ts"][:10] != d:
                continue
            raw, _ = raw_values(db, r["upload_id"])
            o = raw.get((r["ts"], r["source"]))
            if o is None or abs(o["kwh"] - r["kwh"]) > 1e-6:
                suspects[r["id"]] = r
    names = []
    for r in suspects.values():
        raw, _ = raw_values(db, r["upload_id"])
        o = raw.get((r["ts"], r["source"]))
        names.append({
            "reading_id": r["id"], "ts": r["ts"], "source": r["source"], "now_kwh": round(r["kwh"], 3),
            "original_kwh": None if o is None else round(o["kwh"], 3),
            "file": uploads[r["upload_id"]]["filename"],
            "hash_matches_fields": r["id"] not in {c["id"] for c in changed},
            "day_seal_broken": r["ts"][:10] in bad_days,
        })
    files_bad = [u["filename"] for uid, u in uploads.items() if not raw_values(db, uid)[1]]
    month_seals = latest_seals(db, site_id, "month")
    year = latest_seals(db, site_id, "year").get("FY")
    chain = verify_chain(db)
    published = db.one("SELECT payload FROM audit_log WHERE site_id=? AND action='SEAL' ORDER BY id DESC LIMIT 1", (site_id,))
    import json
    pub_root = json.loads(published["payload"])["year_seal"] if published else None
    ok = not names and not bad_days and not files_bad and chain["ok"] and year and year["root"] == pub_root
    return {
        "ok": bool(ok), "checked_readings": len(readings), "checked_days": len(day_seals),
        "checked_months": len(month_seals), "changed": sorted(names, key=lambda x: x["ts"]),
        "bad_days": sorted(bad_days), "files_bad": files_bad, "chain": chain,
        "year_seal": year["root"] if year else None, "published_year_seal": pub_root,
        "ms": int((datetime.now() - t0).total_seconds() * 1000),
    }


# ------------------------------------------------------------------------------------- tamper demo
def tamper(db, site_id, reading, mode, new_kwh):
    """DEMO: attack the evidence the way a real insider would, so 'Verify' can catch it."""
    blocked = None
    try:
        db.x("UPDATE readings SET kwh=? WHERE id=?", (new_kwh, reading["id"]))
    except Exception as e:                       # the trigger refuses the edit
        blocked = str(e)
    u = db.one("SELECT sha256 FROM uploads WHERE id=?", (reading["upload_id"],))
    new = dict(reading, kwh=round(new_kwh, 3))

    def edit(conn):
        if mode == "insider":                    # also rewrites the hash so the row looks self-consistent
            conn.execute("UPDATE readings SET kwh=?, hash=? WHERE id=?", (new["kwh"], row_hash(new, u["sha256"]), reading["id"]))
        else:
            conn.execute("UPDATE readings SET kwh=? WHERE id=?", (new["kwh"], reading["id"]))
    db.bypass_triggers("readings", edit)
    return {"trigger_blocked": blocked, "reading_id": reading["id"], "ts": reading["ts"], "source": reading["source"],
            "from_kwh": reading["kwh"], "to_kwh": new["kwh"], "mode": mode}


def restore(db, site_id):
    """DEMO: put every altered reading back to the value re-derived from its original upload file."""
    v = verify(db, site_id)
    uploads = {u["id"]: u["sha256"] for u in db.q("SELECT id, sha256 FROM uploads WHERE site_id=?", (site_id,))}
    fixed = 0
    for c in v["changed"]:
        r = db.one("SELECT * FROM readings WHERE id=?", (c["reading_id"],))
        if c["original_kwh"] is None:
            continue
        raw, _ = raw_values(db, r["upload_id"])
        o = raw[(r["ts"], r["source"])]
        good = dict(r, kwh=o["kwh"])
        h = row_hash(good, uploads[r["upload_id"]])
        db.bypass_triggers("readings", lambda conn: conn.execute("UPDATE readings SET kwh=?, hash=? WHERE id=?",
                                                                 (o["kwh"], h, r["id"])))
        fixed += 1
    return fixed
