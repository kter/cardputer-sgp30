"""Background service: owns the SGP30, samples at 1 Hz and records history."""
import os
import signal
import sys
import time

from . import store
from .sensor import SGP30, Grove

WARMUP = 15            # fixed 400/0 output after init (datasheet)
LEARN = 12 * 3600      # first baseline is trustworthy after 12 h
BASELINE_EVERY = 3600
BASELINE_MAX_AGE = 7 * 86400
BIN = 10               # seconds averaged into one row
FLUSH = 3              # rows per commit, to spare the SD card
MAX_FAILS = 5


class Logger:
    def __init__(self, sensor_factory=SGP30, grove=None, clock=time.time,
                 mono=time.monotonic, sleep=time.sleep):
        os.makedirs(store.DATA, exist_ok=True)
        os.makedirs(store.RUN, exist_ok=True)
        self.factory, self.grove = sensor_factory, grove or Grove()
        self.clock, self.mono, self.sleep = clock, mono, sleep
        self.db = store.open_writer(store.DB)
        self.pending, self.bin, self.bin_id = [], [], None
        self.sensor = None
        self.running = True
        self.powered = False
        self.errors = self.restarts = 0
        self.state = {"status": "starting", "heater": "off"}

    def stop(self, *_):
        self.running = False

    def paused(self):
        return os.path.exists(store.PAUSED)

    def publish(self, **kw):
        self.state.update(kw)
        self.state.update(ts=self.clock(), errors=self.errors, restarts=self.restarts,
                          pending=self.pending)
        store.write_json(store.STATE, self.state)

    def flush(self):
        if self.pending:
            store.insert(self.db, self.pending, self.clock())
            self.pending = []

    def close_bin(self):
        if self.bin:
            n = len(self.bin)
            self.pending.append((self.bin_id * BIN, round(sum(s[0] for s in self.bin) / n, 1),
                                 round(sum(s[1] for s in self.bin) / n, 1),
                                 self.state.get("h2"), self.state.get("eth")))
            self.bin = []
            if len(self.pending) >= FLUSH:
                self.flush()

    def add(self, eco2, tvoc):
        b = int(self.clock()) // BIN
        if b != self.bin_id:
            self.close_bin()
            self.bin_id = b
        self.bin.append((eco2, tvoc))

    def power_off(self):
        if self.sensor:
            self.sensor.close()
            self.sensor = None
        self.grove.off()
        self.powered = False

    def start_sensor(self):
        self.power_off()
        self.sleep(1)
        self.grove.on()
        self.powered = True
        self.sensor = self.factory()
        serial = self.sensor.serial()
        self.sensor.init()
        self.t0 = self.mono()
        self.restored = False
        saved = store.read_json(store.BASELINE)
        if saved and 0 <= self.clock() - saved["ts"] < BASELINE_MAX_AGE:
            self.sensor.set_baseline(saved["eco2"], saved["tvoc"])
            self.restored = True
        self.last_save = self.t0
        self.publish(status="warmup", heater="warmup", serial=serial, started=self.clock(),
                     baseline_ts=saved["ts"] if self.restored else None, eco2=None, tvoc=None,
                     h2=None, eth=None, warm_left=WARMUP, learn=0, learn_total=LEARN)

    def save_baseline(self):
        eco2, tvoc = self.sensor.get_baseline()
        if eco2 and tvoc:
            now = self.clock()
            store.write_json(store.BASELINE, {"ts": now, "eco2": eco2, "tvoc": tvoc}, sync=True)
            self.state["baseline_ts"] = now
        self.last_save = self.mono()

    def baseline_ready(self):
        return self.restored or self.mono() - self.t0 >= LEARN

    def tick(self, n):
        eco2, tvoc = self.sensor.measure()
        age = self.mono() - self.t0
        warm = age < WARMUP
        if not warm:
            if n % BIN == 0:
                h2, eth = self.sensor.raw()
                self.state.update(h2=h2, eth=eth)
            self.add(eco2, tvoc)
            if self.baseline_ready() and (
                    self.mono() - self.last_save >= BASELINE_EVERY or not self.state["baseline_ts"]):
                self.save_baseline()
        self.publish(status="warmup" if warm else "ok", heater="warmup" if warm else "on",
                     warm_left=max(0, int(WARMUP - age + 0.99)), eco2=eco2, tvoc=tvoc,
                     learn=int(age))

    def session(self):
        """Run until paused, stopped, or the sensor stops answering."""
        self.start_sensor()
        fails, n, due = 0, 0, self.mono()
        while self.running and not self.paused():
            due += 1
            self.sleep(max(0, due - self.mono()))
            if self.mono() - due > 5:
                due = self.mono()
            try:
                self.tick(n)
                fails = 0
            except OSError:
                self.errors += 1
                fails += 1
                if fails >= MAX_FAILS:
                    raise
            n += 1
        if self.baseline_ready():
            self.save_baseline()

    def run(self):
        backoff = 5
        while self.running:
            if self.paused():
                self.close_bin()
                self.flush()
                if self.powered or self.state["status"] != "paused":
                    self.power_off()
                self.publish(status="paused", heater="off", eco2=None, tvoc=None)
                self.sleep(1)
                continue
            began = self.mono()
            try:
                self.session()
            except OSError as e:
                print("sensor error:", e, file=sys.stderr, flush=True)
                self.restarts += 1
                self.close_bin()
                self.flush()
                self.power_off()
                backoff = 5 if self.mono() - began > 60 else min(backoff * 2, 60)
                until = self.mono() + backoff
                while self.running and not self.paused() and self.mono() < until:
                    self.publish(status="error", heater="off", error=str(e), eco2=None, tvoc=None,
                                 retry=int(until - self.mono() + 0.99))
                    self.sleep(1)
        self.close_bin()
        self.flush()
        self.power_off()
        self.publish(status="stopped", heater="off", eco2=None, tvoc=None)


def main():
    lg = Logger()
    signal.signal(signal.SIGTERM, lg.stop)
    signal.signal(signal.SIGINT, lg.stop)
    lg.run()


if __name__ == "__main__":
    main()
