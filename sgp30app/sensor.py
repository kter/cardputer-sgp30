"""SGP30 driver and Grove port power control."""
import time

ADDR = 0x58
BUS = 1
LED = "/sys/class/leds/%s/brightness"


def crc8(data):
    c = 0xFF
    for x in data:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x31 if c & 0x80 else c << 1) & 0xFF
    return c


class Grove:
    """The Grove port boots with 5V off and in UART mode."""

    @staticmethod
    def _set(name, value):
        with open(LED % name, "w") as f:
            f.write(str(value))

    def on(self):
        self._set("grove_5v_out", 1)
        time.sleep(0.5)
        self._set("grove_fun", 1)  # high = I2C1
        time.sleep(0.2)

    def off(self):
        # Detach from the shared I2C1 bus before removing power.
        self._set("grove_fun", 0)
        time.sleep(0.1)
        self._set("grove_5v_out", 0)


class SGP30:
    def __init__(self, bus=BUS):
        from smbus2 import SMBus, i2c_msg
        self._msg = i2c_msg
        self._bus = SMBus(bus)

    def close(self):
        self._bus.close()

    def _cmd(self, cmd, delay, words=0, args=()):
        out = [cmd >> 8, cmd & 0xFF]
        for w in args:
            b = [w >> 8, w & 0xFF]
            out += b + [crc8(b)]
        self._bus.i2c_rdwr(self._msg.write(ADDR, out))
        time.sleep(delay)
        if not words:
            return None
        m = self._msg.read(ADDR, words * 3)
        self._bus.i2c_rdwr(m)
        raw = bytes(m)
        res = []
        for i in range(0, len(raw), 3):
            if crc8(raw[i:i + 2]) != raw[i + 2]:
                raise OSError("SGP30 CRC mismatch")
            res.append(raw[i] << 8 | raw[i + 1])
        return res

    def serial(self):
        return "%04x%04x%04x" % tuple(self._cmd(0x3682, 0.01, 3))

    def init(self):
        self._cmd(0x2003, 0.02)

    def measure(self):
        """(eCO2 ppm, TVOC ppb)"""
        return tuple(self._cmd(0x2008, 0.02, 2))

    def raw(self):
        """(H2, ethanol) raw signals"""
        return tuple(self._cmd(0x2050, 0.03, 2))

    def get_baseline(self):
        """(eCO2, TVOC)"""
        return tuple(self._cmd(0x2015, 0.02, 2))

    def set_baseline(self, eco2, tvoc):
        # The write order is the reverse of the read order.
        self._cmd(0x201E, 0.02, args=(tvoc, eco2))
