"""Paths, SQLite history and the live-state file shared by logger and viewer."""
import json
import os
import sqlite3

DATA = os.environ.get("SGP30_DATA", os.path.expanduser("~/.local/share/sgp30"))
RUN = os.environ.get("SGP30_RUN", os.path.join(
    os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid()), "sgp30"))
DB = os.path.join(DATA, "history.db")
BASELINE = os.path.join(DATA, "baseline.json")
PAUSED = os.path.join(DATA, "paused")
STATE = os.path.join(RUN, "state.json")
KEEP_DAYS = 31


def write_json(path, obj, sync=False):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
        if sync:
            f.flush()
            os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def open_writer(path=DB):
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("CREATE TABLE IF NOT EXISTS samples("
               "ts INTEGER PRIMARY KEY, eco2 REAL, tvoc REAL, h2 INTEGER, eth INTEGER)")
    db.commit()
    return db


def insert(db, rows, now):
    db.executemany("INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?)", rows)
    db.execute("DELETE FROM samples WHERE ts < ?", (int(now - KEEP_DAYS * 86400),))
    db.commit()


def history(path, start, end, width, pending=()):
    """Bucket [start, end] into `width` columns.

    Returns {"tvoc": s, "eco2": s} where s has "cols" (column -> avg, min, max)
    and "stats" (min, avg, max) or None when there is no data.
    """
    step = (end - start) / width
    rows = []
    if os.path.exists(path):
        db = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=2)
        try:
            rows = db.execute(
                "SELECT CAST((ts-?)/? AS INTEGER) b, COUNT(*), AVG(tvoc), MIN(tvoc), MAX(tvoc),"
                " AVG(eco2), MIN(eco2), MAX(eco2) FROM samples WHERE ts>=? AND ts<=? GROUP BY b",
                (start, float(step), start, end)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        finally:
            db.close()
    for ts, eco2, tvoc, *_ in pending:
        if start <= ts <= end:
            rows.append((int((ts - start) / step), 1, tvoc, tvoc, tvoc, eco2, eco2, eco2))
    out = {}
    for name, k in (("tvoc", 2), ("eco2", 5)):
        acc = {}
        for r in rows:
            b, n = min(r[0], width - 1), r[1]
            total, cnt, lo, hi = acc.get(b, (0, 0, r[k + 1], r[k + 2]))
            acc[b] = (total + r[k] * n, cnt + n, min(lo, r[k + 1]), max(hi, r[k + 2]))
        cols = {b: (t / n, lo, hi) for b, (t, n, lo, hi) in acc.items()}
        stats = None
        if acc:
            stats = (min(v[2] for v in acc.values()),
                     sum(v[0] for v in acc.values()) / sum(v[1] for v in acc.values()),
                     max(v[3] for v in acc.values()))
        out[name] = {"cols": cols, "stats": stats}
    return out
