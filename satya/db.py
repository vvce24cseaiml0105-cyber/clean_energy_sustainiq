"""SQLite store. Evidence tables are append-only: database triggers ABORT any UPDATE or DELETE."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sites (
  id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, name TEXT, kind TEXT,
  lat REAL, lon REAL, kwp REAL, fy TEXT, input_format TEXT);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, org_id INTEGER, username TEXT UNIQUE, name TEXT, role TEXT, pw_hash TEXT);

CREATE TABLE IF NOT EXISTS uploads (
  id INTEGER PRIMARY KEY, site_id INTEGER, kind TEXT, filename TEXT, sha256 TEXT, n_rows INTEGER,
  content BLOB, uploaded_by TEXT, uploaded_at TEXT);
CREATE TABLE IF NOT EXISTS readings (
  id INTEGER PRIMARY KEY, site_id INTEGER, ts TEXT, source TEXT, kwh REAL, litres REAL,
  n_raw INTEGER, upload_id INTEGER, status TEXT, hash TEXT);
CREATE INDEX IF NOT EXISTS ix_readings ON readings(site_id, ts, source);
CREATE TABLE IF NOT EXISTS weather (site_id INTEGER, ts TEXT, ghi REAL, temp REAL, source TEXT);
CREATE INDEX IF NOT EXISTS ix_weather ON weather(site_id, ts);
CREATE TABLE IF NOT EXISTS bills (site_id INTEGER, month TEXT, kwh REAL, amount REAL);
CREATE TABLE IF NOT EXISTS certificates (
  id INTEGER PRIMARY KEY, site_id INTEGER, cert_id TEXT, month TEXT, mwh REAL, status TEXT, buyer TEXT);

CREATE TABLE IF NOT EXISTS estimates (
  id INTEGER PRIMARY KEY, site_id INTEGER, run_id TEXT, ts TEXT, source TEXT, kwh REAL, low REAL, high REAL,
  cap REAL, reason TEXT, method TEXT, anomaly REAL, hash TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY, estimate_id INTEGER, decision TEXT, actor TEXT, at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS limits (
  id INTEGER PRIMARY KEY, site_id INTEGER, payload TEXT, actor TEXT, at TEXT);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY, at TEXT, actor TEXT, role TEXT, action TEXT, site_id INTEGER,
  payload TEXT, prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS seals (
  id INTEGER PRIMARY KEY, site_id INTEGER, level TEXT, period TEXT, root TEXT, n INTEGER, at TEXT);
CREATE INDEX IF NOT EXISTS ix_seals ON seals(site_id, level, period);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY, site_id INTEGER, period TEXT, payload TEXT, seal TEXT, at TEXT);
"""

PROTECTED = ["readings", "uploads", "audit_log", "seals", "reports", "estimates", "decisions", "limits"]


def trigger_sql(table):
    return (f"CREATE TRIGGER IF NOT EXISTS no_update_{table} BEFORE UPDATE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, 'append-only: UPDATE on {table} is blocked'); END;\n"
            f"CREATE TRIGGER IF NOT EXISTS no_delete_{table} BEFORE DELETE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, 'append-only: DELETE on {table} is blocked'); END;")


class DB:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        for t in PROTECTED:
            self.conn.executescript(trigger_sql(t))

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql, args=()):
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid

    def many(self, sql, rows):
        with self.lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany(sql, rows)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def bypass_triggers(self, table, fn):
        """DEMO ONLY: simulates a DB superuser who drops the guard triggers, edits, and restores them.
        This is exactly the attack the hash seals exist to catch."""
        with self.lock:
            self.conn.execute(f"DROP TRIGGER IF EXISTS no_update_{table}")
            try:
                return fn(self.conn)
            finally:
                self.conn.executescript(trigger_sql(table))
