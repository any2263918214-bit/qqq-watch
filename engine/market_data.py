"""日线数据源：Twelve Data（主源，免费层 800 次/天）+ Yahoo Finance 公开接口（兜底，无需 key）。

- Twelve Data: GET https://api.twelvedata.com/time_series?symbol=QQQ&interval=1day&start_date=2016-01-01...
- Yahoo Finance: GET https://query1.finance.yahoo.com/v8/finance/chart/QQQ?period1=...&interval=1d
返回统一为按日期升序的 Bar 列表（口径：拆股调整、不含股息再投资；QQQ 自 2000-03 后无拆股）。
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from .strategy import Bar

TWELVE_BASE = "https://api.twelvedata.com/time_series"
YAHOO_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def _get_json(url: str, timeout: int = 40):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_twelve_data(payload: Dict) -> List[Bar]:
    """解析 Twelve Data time_series 响应；status=error 时抛出 RuntimeError。"""
    if not isinstance(payload, dict):
        raise RuntimeError("Twelve Data 返回格式异常")
    if payload.get("status") == "error" or "values" not in payload:
        raise RuntimeError("Twelve Data error: %s" % (payload.get("message") or str(payload)[:200]))
    bars: List[Bar] = []
    for row in payload.get("values") or []:
        try:
            bars.append(Bar(
                date=str(row["datetime"])[:10],
                open=float(row["open"]), high=float(row["high"]),
                low=float(row["low"]), close=float(row["close"]),
                volume=float(row.get("volume") or 0.0),
            ))
        except (KeyError, TypeError, ValueError):
            continue
    dedup = {b.date: b for b in bars}
    return [dedup[d] for d in sorted(dedup)]


def fetch_twelve_data(symbol: str, api_key: str, start: str = "2016-01-01") -> List[Bar]:
    params = {
        "symbol": symbol,
        "interval": "1day",
        "start_date": start,
        "outputsize": "5000",
        "order": "ASC",
        "apikey": api_key,
    }
    url = "%s?%s" % (TWELVE_BASE, urllib.parse.urlencode(params))
    return parse_twelve_data(_get_json(url))


def parse_yahoo(payload: Dict) -> List[Bar]:
    """解析 Yahoo Finance chart 响应（跳过 close 为 null 的行）。"""
    try:
        result = payload["chart"]["result"][0]
        ts = result["timestamp"]
        q = result["indicators"]["quote"][0]
        opens, highs = q.get("open") or [], q.get("high") or []
        lows, closes = q.get("low") or [], q.get("close") or []
        vols = q.get("volume") or []
    except (KeyError, IndexError, TypeError):
        err = None
        if isinstance(payload, dict):
            err = ((payload.get("chart") or {}).get("error"))
        raise RuntimeError("Yahoo Finance 返回格式异常: %s" % (err or str(payload)[:200]))
    bars: List[Bar] = []
    for i, t in enumerate(ts):
        c = closes[i] if i < len(closes) else None
        if c is None:
            continue
        o = opens[i] if i < len(opens) and opens[i] is not None else c
        h = highs[i] if i < len(highs) and highs[i] is not None else max(o, c)
        l = lows[i] if i < len(lows) and lows[i] is not None else min(o, c)
        v = vols[i] if i < len(vols) and vols[i] is not None else 0
        d = datetime.fromtimestamp(int(t), timezone.utc).strftime("%Y-%m-%d")
        bars.append(Bar(date=d, open=float(o), high=float(h), low=float(l),
                        close=float(c), volume=float(v or 0.0)))
    dedup = {b.date: b for b in bars}
    return [dedup[d] for d in sorted(dedup)]


def fetch_yahoo(symbol: str, start: str = "2016-01-01") -> List[Bar]:
    p1 = int(datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    p2 = int((datetime.now(timezone.utc) + timedelta(days=1)).timestamp())
    qs = urllib.parse.urlencode({"period1": p1, "period2": p2, "interval": "1d", "events": "div,split"})
    url = "%s/%s?%s" % (YAHOO_BASE, urllib.parse.quote(symbol), qs)
    return parse_yahoo(_get_json(url))


def fetch_daily(symbol: str, twelve_key: Optional[str] = None, start: str = "2016-01-01"
                ) -> Tuple[List[Bar], str, List[str]]:
    """返回 (bars, source, warnings)。

    主源 Twelve Data（需 TWELVE_DATA_API_KEY）；未配置或失败时自动回退 Yahoo Finance 公开接口。
    两者都失败时抛 RuntimeError。
    """
    warnings: List[str] = []
    if twelve_key:
        try:
            bars = fetch_twelve_data(symbol, twelve_key, start)
            if bars:
                return bars, "Twelve Data 日线（收盘）", warnings
            warnings.append("Twelve Data 返回空数据，已改用 Yahoo Finance")
        except Exception as e:  # noqa: BLE001
            warnings.append("Twelve Data 失败（%s），已改用 Yahoo Finance" % str(e)[:160])
    try:
        bars = fetch_yahoo(symbol, start)
        if not bars:
            raise RuntimeError("返回空数据")
        return bars, "Yahoo Finance 日线（兜底）", warnings
    except Exception as e:  # noqa: BLE001
        warnings.append("Yahoo Finance 失败（%s）" % str(e)[:160])
        raise RuntimeError("; ".join(warnings))
