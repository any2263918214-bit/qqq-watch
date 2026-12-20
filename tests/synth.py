"""测试用合成行情：固定、确定性，不包含任何真实市场数据。"""
from datetime import date, timedelta
from engine.strategy import Bar


def weekdays(start: date, count: int):
    out = []
    d = start
    while len(out) < count:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def bars_from_closes(closes, start=date(2020, 1, 2)):
    dates = weekdays(start, len(closes))
    bars = []
    prev = closes[0]
    for d, c in zip(dates, closes):
        o = prev
        bars.append(Bar(date=d, open=round(o, 4), high=round(max(o, c) * 1.004, 4),
                        low=round(min(o, c) * 0.996, 4), close=round(c, 4), volume=1000000.0))
        prev = c
    return bars


def piecewise_closes(segments):
    closes = []
    for n, a, b in segments:
        for k in range(n):
            closes.append(a + (b - a) * k / n)
    return closes


def scenario_closes():
    """约 800 个交易日的合成走势：上涨→回落→急跌→反弹→…→再上涨。"""
    return piecewise_closes([
        (260, 100, 260),
        (70, 260, 205),
        (30, 205, 150),
        (60, 150, 200),
        (30, 200, 165),
        (90, 165, 250),
        (60, 250, 205),
        (50, 205, 150),
        (80, 150, 230),
        (40, 230, 200),
        (70, 200, 280),
    ])


def scenario_bars():
    return bars_from_closes(scenario_closes())
