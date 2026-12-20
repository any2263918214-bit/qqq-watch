"""技术指标：SMA 与 Wilder RSI，以及按假设收盘价推算 RSI 的辅助函数。"""
from typing import List, Optional


def sma(values: List[float], period: int) -> List[Optional[float]]:
    """简单移动平均（含当日）。返回与 values 等长的数组，预热期为 None。"""
    if period <= 0:
        raise ValueError("period must be > 0")
    out: List[Optional[float]] = [None] * len(values)
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= period:
            total -= values[i - period]
        if i >= period - 1:
            out[i] = total / period
    return out


def _rsi_from(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def wilder_rsi(closes: List[float], period: int = 14):
    """Wilder 平滑 RSI。返回 (rsi, avg_gain, avg_loss) 三个等长数组。"""
    n = len(closes)
    rsi: List[Optional[float]] = [None] * n
    avg_gains: List[Optional[float]] = [None] * n
    avg_losses: List[Optional[float]] = [None] * n
    if n <= period:
        return rsi, avg_gains, avg_losses

    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        d = closes[i] - closes[i - 1]
        if d > 0:
            gains[i] = d
        elif d < 0:
            losses[i] = -d

    g = sum(gains[1:period + 1]) / period
    l = sum(losses[1:period + 1]) / period
    rsi[period] = _rsi_from(g, l)
    avg_gains[period] = g
    avg_losses[period] = l

    for i in range(period + 1, n):
        g = (g * (period - 1) + gains[i]) / period
        l = (l * (period - 1) + losses[i]) / period
        rsi[i] = _rsi_from(g, l)
        avg_gains[i] = g
        avg_losses[i] = l

    return rsi, avg_gains, avg_losses


def provisional_rsi(prev_close: float, prev_avg_gain: float, prev_avg_loss: float,
                    price: float, period: int = 14) -> float:
    """把 price 当作当日收盘价，按 Wilder 平滑估算当日 RSI（用于盘中预估）。"""
    d = price - prev_close
    g = d if d > 0 else 0.0
    l = -d if d < 0 else 0.0
    ag = (prev_avg_gain * (period - 1) + g) / period
    al = (prev_avg_loss * (period - 1) + l) / period
    return _rsi_from(ag, al)


def solve_rsi_price(prev_close: float, prev_avg_gain: float, prev_avg_loss: float,
                    period: int, target: float) -> Optional[float]:
    """求使 provisional_rsi(price) == target 的收盘价（RSI 对价格单调递增，二分求解）。

    无解（区间内达不到目标 RSI）时返回 None。
    """
    lo = prev_close * 0.4
    hi = prev_close * 1.6
    f_lo = provisional_rsi(prev_close, prev_avg_gain, prev_avg_loss, lo, period) - target
    f_hi = provisional_rsi(prev_close, prev_avg_gain, prev_avg_loss, hi, period) - target
    if f_lo > 0 or f_hi < 0:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2.0
        f_mid = provisional_rsi(prev_close, prev_avg_gain, prev_avg_loss, mid, period) - target
        if f_mid < 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0
