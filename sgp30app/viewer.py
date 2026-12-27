"""Foreground app started by APPLaunch: draws to the LCD and reads the keyboard."""
import glob
import os
import select
import signal
import sqlite3
import time

import numpy as np
from evdev import InputDevice, ecodes as e

from . import store, ui

FB = os.environ.get("APPLAUNCH_LINUX_FBDEV_DEVICE", "/dev/fb_lcd")
KBD = os.environ.get("APPLAUNCH_LINUX_KEYBOARD_DEVICE",
                     "/dev/input/by-path/platform-3f804000.i2c-event")
LEFT = {e.KEY_LEFT, e.KEY_COMMA, e.KEY_Z}
RIGHT = {e.KEY_RIGHT, e.KEY_SLASH, e.KEY_C, e.KEY_TAB}


def to_rgb565(im):
    a = np.asarray(im).astype(np.uint16)
    return ((a[..., 0] >> 3 << 11) | (a[..., 1] >> 2 << 5) | (a[..., 2] >> 3)).astype("<u2").tobytes()


def battery():
    for p in glob.glob("/sys/class/power_supply/*/capacity"):
        try:
            with open(p) as f, open(os.path.join(os.path.dirname(p), "status")) as g:
                return int(f.read()), g.read().strip() in ("Charging", "Full")
        except (OSError, ValueError):
            pass
    return None


def db_info():
    try:
        db = sqlite3.connect("file:%s?mode=ro" % store.DB, uri=True, timeout=2)
        try:
            n = db.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        finally:
            db.close()
        return {"rows": n, "bytes": os.path.getsize(store.DB)}
    except (sqlite3.Error, OSError):
        return {"rows": 0, "bytes": 0}


def toggle_pause():
    if os.path.exists(store.PAUSED):
        os.remove(store.PAUSED)
    else:
        os.makedirs(store.DATA, exist_ok=True)
        open(store.PAUSED, "w").close()


class Viewer:
    def __init__(self):
        self.ri, self.detail, self.running = 1, False, True
        self.cache_key, self.hist, self.info = None, None, None

    def key(self, code):
        if code == e.KEY_ESC:
            self.running = False
        elif code in LEFT:
            self.ri = (self.ri - 1) % len(ui.RANGES)
        elif code in RIGHT:
            self.ri = (self.ri + 1) % len(ui.RANGES)
        elif code in (e.KEY_I, e.KEY_ENTER):
            self.detail = not self.detail
        elif code == e.KEY_H:
            toggle_pause()

    def frame(self):
        now = time.time()
        state = store.read_json(store.STATE) or {}
        if now - state.get("ts", 0) > 6:
            state = {"status": "stopped", "heater": "off"}
        span = ui.RANGES[self.ri][1]
        # Long ranges move slowly, so refresh them less often.
        key = (self.ri, self.detail, int(now // max(5, min(60, span / 600))))
        if key != self.cache_key:
            self.hist = store.history(store.DB, now - span, now, ui.GW, state.get("pending", ()))
            self.info = db_info() if self.detail else None
            self.cache_key = key
        return ui.render(state, self.hist, self.ri, now, battery(), self.detail, self.info)

    def run(self):
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "running", False))
        kbd = InputDevice(KBD)  # not grabbed: APPLaunch watches for a held ESC
        with open(FB, "r+b", buffering=0) as fb:
            while self.running:
                fb.seek(0)
                fb.write(to_rgb565(self.frame()))
                if select.select([kbd], [], [], 1 - time.time() % 1)[0]:
                    for ev in kbd.read():
                        if ev.type == e.EV_KEY and ev.value == 1:
                            self.key(ev.code)


def main():
    Viewer().run()


if __name__ == "__main__":
    main()
