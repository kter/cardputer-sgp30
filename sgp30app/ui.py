"""Pure drawing code: state + history in, 320x170 image out."""
import math
import time

from PIL import Image, ImageDraw, ImageFont

W, H = 320, 170
CJK = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
NUM = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
BG, PANEL, GRID = (12, 15, 20), (21, 26, 34), (44, 52, 64)
FG, DIM = (236, 240, 245), (150, 160, 175)
TVOC, ECO2 = (64, 200, 190), (120, 165, 255)
OK, WARN, BAD, HOT = (90, 210, 120), (240, 190, 70), (245, 100, 90), (255, 145, 60)
RANGES = [("10分", 600), ("1時間", 3600), ("6時間", 21600), ("24時間", 86400),
          ("7日", 604800), ("30日", 2592000)]
GX, GW = 130, 184
_fonts = {}


def font(size, path=CJK):
    if (size, path) not in _fonts:
        _fonts[size, path] = ImageFont.truetype(path, size)
    return _fonts[size, path]


def tvoc_level(v):
    for lim, name, col in ((65, "とても良い", OK), (220, "良い", OK), (660, "やや高い", WARN),
                           (2200, "高い", BAD)):
        if v < lim:
            return name, col
    return "非常に高い", BAD


def eco2_level(v):
    for lim, name, col in ((1000, "良い", OK), (1500, "換気推奨", WARN)):
        if v < lim:
            return name, col
    return "要換気", BAD


def nice_top(value, floor, span):
    """Round the axis top up to 1/2/2.5/5 x 10^n above floor."""
    need = max(value - floor, span)
    mag = 10 ** math.floor(math.log10(need))
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= need:
            return floor + m * mag
    return floor + 10 * mag


def heater_label(state):
    h = state.get("heater")
    if h == "warmup":
        return "ヒーター 予熱%d秒" % state.get("warm_left", 0), WARN
    return ("ヒーター ON", HOT) if h == "on" else ("ヒーター OFF", DIM)


def status_label(state):
    return {"ok": ("計測中", OK), "warmup": ("予熱中", WARN), "paused": ("停止中", DIM),
            "error": ("センサー無応答", BAD), "starting": ("起動中", WARN)}.get(
                state.get("status"), ("サービス停止", BAD))


def header(d, state, batt, now):
    text, col = status_label(state)
    d.ellipse((5, 6, 11, 12), fill=col)
    d.text((16, 9), "SGP30  " + text, FG, font(11), "lm")
    x = 315
    clock = time.strftime("%H:%M", time.localtime(now))
    d.text((x, 9), clock, FG, font(11), "rm")
    x -= d.textlength(clock, font(11)) + 8
    if batt:
        t = ("充電 " if batt[1] else "電池 ") + "%d%%" % batt[0]
        d.text((x, 9), t, BAD if batt[0] < 15 and not batt[1] else DIM, font(10), "rm")
        x -= d.textlength(t, font(10)) + 8
    t, c = heater_label(state)
    d.text((x, 9), t, c, font(10), "rm")


def panel(d, y, h, name, unit, value, level, color, series, floor, span):
    d.rectangle((3, y, 316, y + h - 1), fill=PANEL)
    d.text((8, y + 3), name, color, font(10))
    big = "--" if value is None else str(value)
    f = font(25 if len(big) < 5 else 20, NUM)
    d.text((8, y + 40), big, FG, f, "ls")
    d.text((8 + d.textlength(big, f) + 3, y + 40), unit, DIM, font(9), "ls")
    if value is not None:
        d.text((8, y + 43), level(value)[0], level(value)[1], font(10))
    top, bot = y + 6, y + h - 6
    hi = nice_top(series["stats"][2] if series["stats"] else 0, floor, span)
    for frac in (0, 0.5, 1):
        gy = round(bot - (bot - top) * frac)
        d.line((GX, gy, GX + GW - 1, gy), fill=GRID)
        if frac != 0.5:
            d.text((GX - 4, gy), "%d" % (floor + (hi - floor) * frac), DIM, font(9), "rm")
    if not series["cols"]:
        d.text((GX + GW // 2, (top * 3 + bot) // 4), "データなし", DIM, font(10), "mm")
        return
    def py(v):
        return round(bot - (bot - top) * min(1, max(0, (v - floor) / (hi - floor))))
    band = tuple((a + 2 * b) // 3 for a, b in zip(color, PANEL))
    prev = None
    for b in sorted(series["cols"]):
        avg, lo, top_v = series["cols"][b]
        x = GX + b
        if top_v > lo:
            d.line((x, py(lo), x, py(top_v)), fill=band)
        # Bridge small sampling holes only, so real outages stay visible.
        if prev and b - prev[0] <= series["gap"]:
            d.line((GX + prev[0], prev[1], x, py(avg)), fill=color)
        else:
            d.point((x, py(avg)), fill=color)
        prev = (b, py(avg))
    d.ellipse((GX + prev[0] - 1, prev[1] - 1, GX + prev[0] + 1, prev[1] + 1), fill=color)


def main_page(d, state, hist, ri, now):
    live = state.get("status") == "ok"
    for s in hist.values():
        s["gap"] = max(1, math.ceil(25 * GW / RANGES[ri][1]))
    panel(d, 19, 61, "TVOC", "ppb", state.get("tvoc") if live else None, tvoc_level, TVOC,
          hist["tvoc"], 0, 50)
    panel(d, 82, 61, "eCO2（推定）", "ppm", state.get("eco2") if live else None, eco2_level, ECO2,
          hist["eco2"], 400, 200)
    fmt = "%H:%M" if RANGES[ri][1] <= 86400 else "%m/%d"
    for frac, anchor in ((0, "lm"), (0.5, "mm"), (1, "rm")):
        t = time.localtime(now - RANGES[ri][1] * (1 - frac))
        d.text((GX + (GW - 1) * frac, 149), time.strftime(fmt, t), DIM, font(9), anchor)
    x = 4
    for i, (name, _) in enumerate(RANGES):
        w = d.textlength(name, font(10)) + 6
        if i == ri:
            d.rounded_rectangle((x, 156, x + w, 169), 3, fill=GRID)
        d.text((x + w / 2, 162), name, FG if i == ri else DIM, font(10), "mm")
        x += w + 1
    d.text((315, 162), "I:詳細  H:%s" % ("開始" if state.get("status") == "paused" else "停止"),
           DIM, font(10), "rm")


def hms(sec):
    return "%d:%02d:%02d" % (sec // 3600, sec // 60 % 60, sec % 60)


def detail_page(d, state, hist, ri, now, info):
    s = state.get
    if s("baseline_ts"):
        base = "保存済み " + time.strftime("%m/%d %H:%M", time.localtime(s("baseline_ts")))
    elif s("heater") in ("on", "warmup"):
        base = "学習中 %.1f / 12時間" % (s("learn", 0) / 3600)
    else:
        base = "未取得"
    heater = heater_label(state)[0][5:]
    if s("heater") in ("on", "warmup") and s("started"):
        heater += "（連続 %s）" % hms(int(max(0, now - s("started"))))
    def stat(k, unit):
        v = hist[k]["stats"]
        return "%d / %d / %d %s" % (*v, unit) if v else "データなし"
    rows = [("ヒーター", heater), ("基準値", base),
            ("TVOC 最小/平均/最大", stat("tvoc", "ppb")), ("eCO2 最小/平均/最大", stat("eco2", "ppm")),
            ("生信号 H2 / エタノール", "%s / %s" % (s("h2") or "--", s("eth") or "--")),
            ("湿度補正", "なし（既定値で計算）"),
            ("通信エラー / センサー復旧", "%d回 / %d回" % (s("errors", 0), s("restarts", 0))),
            ("記録", "%s件  %.1fMB（31日保存）" % (format(info["rows"], ","), info["bytes"] / 1e6))]
    d.rectangle((3, 19, 316, 153), fill=PANEL)
    for i, (k, v) in enumerate(rows):
        y = 28 + i * 16.3
        d.text((9, y), k, DIM, font(10), "lm")
        d.text((311, y), v, FG, font(10), "rm")
    d.text((5, 162), "集計: %s（10秒平均）" % RANGES[ri][0], DIM, font(10), "lm")
    d.text((315, 162), "I:グラフに戻る  ESC:終了", DIM, font(10), "rm")


def render(state, hist, ri, now, batt=None, detail=False, info=None):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    header(d, state, batt, now)
    if detail:
        detail_page(d, state, hist, ri, now, info or {"rows": 0, "bytes": 0})
    else:
        main_page(d, state, hist, ri, now)
    return im
