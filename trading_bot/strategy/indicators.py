"""Các chỉ báo kỹ thuật thuần Python (EMA, ATR, RSI, ADX, Bollinger, Supertrend)."""
import math


def ema_series(values, period):
    if len(values) < period:
        return [None] * len(values)
    k = 2 / (period + 1)
    out = [None] * (period - 1)
    cur = sum(values[:period]) / period
    out.append(cur)
    for v in values[period:]:
        cur = (v - cur) * k + cur
        out.append(cur)
    return out


def atr_series(bars, period=14):
    if len(bars) < period + 1:
        return [None] * len(bars)
    trs = [bars[0]["h"] - bars[0]["l"]]
    for prev, cur in zip(bars, bars[1:]):
        trs.append(max(cur["h"] - cur["l"], abs(cur["h"] - prev["c"]), abs(cur["l"] - prev["c"])))
    out = [None] * (period - 1)
    cur_atr = sum(trs[:period]) / period
    out.append(cur_atr)
    for tr in trs[period:]:
        cur_atr = (cur_atr * (period - 1) + tr) / period
        out.append(cur_atr)
    return out


def rsi_series(values, period=6):
    out = [None] * len(values)
    if len(values) <= period:
        return out
    gains, losses = [], []
    for i in range(1, period + 1):
        d = values[i] - values[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag, al = sum(gains) / period, sum(losses) / period
    out[period] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(period + 1, len(values)):
        d = values[i] - values[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def adx_series(bars, period=14):
    """Chỉ số sức mạnh xu hướng ADX (Wilder)."""
    n = len(bars)
    out = [None] * n
    if n < period * 2 + 1:
        return out
    trs, pdms, mdms = [0.0], [0.0], [0.0]
    for i in range(1, n):
        h, l = bars[i]["h"], bars[i]["l"]
        ph, pl, pc = bars[i - 1]["h"], bars[i - 1]["l"], bars[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, dn = h - ph, pl - l
        pdms.append(up if up > dn and up > 0 else 0.0)
        mdms.append(dn if dn > up and dn > 0 else 0.0)
    atr = sum(trs[1:period + 1])
    pdm = sum(pdms[1:period + 1])
    mdm = sum(mdms[1:period + 1])
    dxs = []
    for i in range(period, n):
        if i > period:
            atr = atr - atr / period + trs[i]
            pdm = pdm - pdm / period + pdms[i]
            mdm = mdm - mdm / period + mdms[i]
        pdi = 100.0 * pdm / atr if atr > 0 else 0.0
        mdi = 100.0 * mdm / atr if atr > 0 else 0.0
        dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > 0 else 0.0
        dxs.append((i, dx))
    if len(dxs) >= period:
        adx = sum(x[1] for x in dxs[:period]) / period
        out[dxs[period - 1][0]] = adx
        for i, dx in dxs[period:]:
            adx = (adx * (period - 1) + dx) / period
            out[i] = adx
    return out


def bollinger_series(values, period=20, num_std=2.0):
    """Dải Bollinger (upper, lower, relative_width)."""
    n = len(values)
    hi, lo, width = [None] * n, [None] * n, [None] * n
    for i in range(period - 1, n):
        w = values[i - period + 1:i + 1]
        m = sum(w) / period
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / period)
        hi[i] = m + num_std * sd
        lo[i] = m - num_std * sd
        width[i] = (2.0 * num_std * sd) / m if m > 0 else 0.0
    return hi, lo, width


def supertrend_series(bars, period=10, mult=3.0):
    """Chỉ báo Supertrend trả về hướng (1 = tăng, -1 = giảm, 0 = chưa đủ nến)."""
    n = len(bars)
    atr = atr_series(bars, period)
    dirs = [0] * n
    upper, lower = [None] * n, [None] * n
    for i in range(period, n):
        if atr[i] is None:
            continue
        hl2 = (bars[i]["h"] + bars[i]["l"]) / 2.0
        bu = hl2 + mult * atr[i]
        bl = hl2 - mult * atr[i]
        if upper[i - 1] is None:
            upper[i], lower[i], dirs[i] = bu, bl, 1
            continue
        upper[i] = bu if (bu < upper[i - 1] or bars[i - 1]["c"] > upper[i - 1]) else upper[i - 1]
        lower[i] = bl if (bl > lower[i - 1] or bars[i - 1]["c"] < lower[i - 1]) else lower[i - 1]
        if dirs[i - 1] == 1:
            dirs[i] = -1 if bars[i]["c"] < lower[i] else 1
        else:
            dirs[i] = 1 if bars[i]["c"] > upper[i] else -1
    return dirs


def compute_indicators(bars):
    closes = [b["c"] for b in bars]
    bb_hi, bb_lo, bb_w = bollinger_series(closes, 20, 2.0)
    return {
        "ema50": ema_series(closes, 50),
        "ema200": ema_series(closes, 200),
        "atr14": atr_series(bars, 14),
        "rsi6": rsi_series(closes, 6),
        "adx14": adx_series(bars, 14),
        "bb_hi": bb_hi,
        "bb_lo": bb_lo,
        "bb_w": bb_w,
        "supertrend": supertrend_series(bars, 10, 3.0),
    }
