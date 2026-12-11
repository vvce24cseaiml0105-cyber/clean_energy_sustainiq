import hashlib
import json


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha256(data):
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def reading_hash(site_id, ts, source, kwh, litres, n_raw, status, upload_sha):
    """The fingerprint of one hourly reading. Any change to any field changes it."""
    return sha256(canonical({
        "site": site_id, "ts": ts, "source": source,
        "kwh": round(float(kwh), 4), "litres": None if litres is None else round(float(litres), 4),
        "n_raw": int(n_raw), "status": status, "upload": upload_sha,
    }))


def row_hash(r, upload_sha):
    return reading_hash(r["site_id"], r["ts"], r["source"], r["kwh"], r["litres"], r["n_raw"], r["status"],
                        upload_sha)


def merkle_root(hashes):
    level = list(hashes) or [sha256("")]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [sha256(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]
