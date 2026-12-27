import importlib
import os
import sqlite3
import tempfile
import unittest

tmp = tempfile.mkdtemp()
os.environ["SGP30_DATA"] = tmp + "/data"
os.environ["SGP30_RUN"] = tmp + "/run"
from sgp30app import logger, sensor, store, ui


class Clock:
    t = 1_800_000_000.0
    def now(self): return self.t
    def sleep(self, s): self.t += s


class FakeGrove:
    powered = False
    def on(self): self.powered = True
    def off(self): self.powered = False


class FakeSensor:
    dead = False
    baseline_set = None
    def close(self): pass
    def serial(self): return "00000166abcd"
    def init(self): pass
    def measure(self):
        if FakeSensor.dead: raise OSError(5, "EIO")
        return 450, 20
    def raw(self): return 13000, 18000
    def get_baseline(self): return 0x8a01, 0x8b02
    def set_baseline(self, e, t): FakeSensor.baseline_set = (e, t)


class LoggerTest(unittest.TestCase):
    def setUp(self):
        for f in (store.DB, store.BASELINE, store.PAUSED, store.STATE):
            if os.path.exists(f): os.remove(f)
        FakeSensor.dead, FakeSensor.baseline_set = False, None
        self.c, self.g = Clock(), FakeGrove()
        self.lg = logger.Logger(FakeSensor, self.g, self.c.now, self.c.now, self.c.sleep)
        self.addCleanup(self.lg.db.close)

    def run_for(self, sec, hook=None):
        end, sleep = self.c.t + sec, self.c.sleep
        def s(x):
            sleep(x)
            if hook: hook(self.c.t - (end - sec))
            if self.c.t >= end: self.lg.stop()
        self.lg.sleep = s
        self.lg.run()

    def rows(self):
        return self.lg.db.execute("SELECT * FROM samples ORDER BY ts").fetchall()

    def test_warmup_not_recorded_and_stop_flushes(self):
        self.run_for(10)
        self.assertEqual(self.rows(), [])
        self.lg.running = True
        self.run_for(60)
        self.assertGreaterEqual(len(self.rows()), 4)
        self.assertEqual(self.rows()[0][1:3], (450, 20))
        self.assertFalse(self.g.powered)

    def test_baseline_only_after_12h(self):
        self.run_for(3600)
        self.assertIsNone(store.read_json(store.BASELINE))
        self.lg.running = True
        self.run_for(12 * 3600 + 60)
        self.assertEqual(store.read_json(store.BASELINE)["eco2"], 0x8a01)

    def test_baseline_restore_respects_age(self):
        store.write_json(store.BASELINE, {"ts": self.c.t - 8 * 86400, "eco2": 1, "tvoc": 2})
        self.run_for(5)
        self.assertIsNone(FakeSensor.baseline_set)
        store.write_json(store.BASELINE, {"ts": self.c.t - 86400, "eco2": 1, "tvoc": 2})
        self.lg.running = True
        self.run_for(5)
        self.assertEqual(FakeSensor.baseline_set, (1, 2))

    def test_pause_cuts_power_and_resumes(self):
        seen = {}
        def hook(t):
            if 30 <= t < 40: open(store.PAUSED, "w").close()
            elif t >= 40 and os.path.exists(store.PAUSED):
                seen["paused"] = (self.g.powered, store.read_json(store.STATE)["heater"])
                os.remove(store.PAUSED)
            elif t > 60: seen["later"] = store.read_json(store.STATE)["status"]
        self.run_for(70, hook)
        self.assertEqual(seen, {"paused": (False, "off"), "later": "ok"})

    def test_dead_sensor_recovers(self):
        seen = set()
        def hook(t):
            FakeSensor.dead = 30 < t < 60
            seen.add((store.read_json(store.STATE) or {}).get("status"))
        self.run_for(120, hook)
        self.assertIn("error", seen)
        self.assertGreaterEqual(self.lg.restarts, 1)
        self.assertGreater(self.rows()[-1][0], self.c.t - 30)


class StoreUiTest(unittest.TestCase):
    def test_history_merges_pending(self):
        path = tmp + "/h.db"
        db = store.open_writer(path)
        store.insert(db, [(1000, 400, 10, 1, 1), (1010, 500, 30, 1, 1)], 1000)
        db.close()
        h = store.history(path, 1000, 1100, 10, [(1015, 600, 80, 1, 1)])
        self.assertEqual(h["tvoc"]["cols"][0], (10, 10, 10))
        self.assertEqual(h["tvoc"]["cols"][1], (55, 30, 80))
        self.assertEqual(h["eco2"]["stats"], (400, 500, 600))

    def test_missing_db(self):
        self.assertIsNone(store.history(tmp + "/none", 0, 100, 10)["tvoc"]["stats"])

    def test_crc_and_axis(self):
        self.assertEqual(sensor.crc8([0xBE, 0xEF]), 0x92)
        self.assertEqual(ui.nice_top(0, 0, 50), 50)
        self.assertEqual(ui.nice_top(57330, 400, 200), 100400)
        self.assertEqual(ui.nice_top(730, 400, 200), 900)


if __name__ == "__main__":
    unittest.main()
