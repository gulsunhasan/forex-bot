"""
Teknik göstergeler — saf Python (ek kütüphane yok), Termux'ta çalışır.

Her fonksiyon girdiyle aynı uzunlukta liste döndürür; hesaplanamayan
başlangıç değerleri None olur.
"""
from __future__ import annotations

from typing import Optional

L = list[Optional[float]]


def sma(x: list[float], n: int) -> L:
    out: L = [None] * len(x)
    s = 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(x: list[float], n: int) -> L:
    out: L = [None] * len(x)
    if len(x) < n:
        return out
    k = 2 / (n + 1)
    e = sum(x[:n]) / n
    out[n - 1] = e
    for i in range(n, len(x)):
        e = x[i] * k + e * (1 - k)
        out[i] = e
    return out


def _wilder(x: list[float], n: int, start: int) -> L:
    """Wilder yumuşatması; x[start:] üzerinde çalışır."""
    out: L = [None] * len(x)
    if len(x) - start < n:
        return out
    a = sum(x[start:start + n]) / n
    out[start + n - 1] = a
    for i in range(start + n, len(x)):
        a = (a * (n - 1) + x[i]) / n
        out[i] = a
    return out


def rsi(close: list[float], n: int = 14) -> L:
    kazanc = [0.0] + [max(close[i] - close[i - 1], 0) for i in range(1, len(close))]
    kayip = [0.0] + [max(close[i - 1] - close[i], 0) for i in range(1, len(close))]
    ak, ay = _wilder(kazanc, n, 1), _wilder(kayip, n, 1)
    out: L = [None] * len(close)
    for i in range(len(close)):
        if ak[i] is None:
            continue
        out[i] = 100.0 if ay[i] == 0 else 100 - 100 / (1 + ak[i] / ay[i])
    return out


def macd(close: list[float], hizli=12, yavas=26, sinyal=9) -> tuple[L, L, L]:
    eh, ey = ema(close, hizli), ema(close, yavas)
    hat: L = [a - b if a is not None and b is not None else None for a, b in zip(eh, ey)]
    ilk = next((i for i, v in enumerate(hat) if v is not None), len(hat))
    sig_kisa = ema([v for v in hat[ilk:]], sinyal)  # type: ignore[misc]
    sig: L = [None] * ilk + sig_kisa
    hist: L = [a - b if a is not None and b is not None else None for a, b in zip(hat, sig)]
    return hat, sig, hist


def atr(high: list[float], low: list[float], close: list[float], n: int = 14) -> L:
    tr = [high[0] - low[0]] + [
        max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        for i in range(1, len(close))
    ]
    return _wilder(tr, n, 1)


def adx(high: list[float], low: list[float], close: list[float], n: int = 14) -> L:
    """Trend gücü: 20 altı yatay piyasa, 25 üstü güçlü trend."""
    m = len(close)
    pdm, ndm, tr = [0.0] * m, [0.0] * m, [0.0] * m
    for i in range(1, m):
        yukari, asagi = high[i] - high[i - 1], low[i - 1] - low[i]
        pdm[i] = yukari if yukari > asagi and yukari > 0 else 0.0
        ndm[i] = asagi if asagi > yukari and asagi > 0 else 0.0
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    s_tr, s_p, s_n = _wilder(tr, n, 1), _wilder(pdm, n, 1), _wilder(ndm, n, 1)
    dx = [0.0] * m
    ilk = None
    for i in range(m):
        if s_tr[i] is None or s_tr[i] == 0:
            continue
        pdi, ndi = 100 * s_p[i] / s_tr[i], 100 * s_n[i] / s_tr[i]
        dx[i] = 0.0 if pdi + ndi == 0 else 100 * abs(pdi - ndi) / (pdi + ndi)
        if ilk is None:
            ilk = i
    if ilk is None:
        return [None] * m
    return _wilder(dx, n, ilk)
