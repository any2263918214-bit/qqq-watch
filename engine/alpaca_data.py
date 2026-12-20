"""Alpaca 日线数据（免费层：2016 年至今，feed=sip 取 15 分钟前的官方合并日线）。"""
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import List

from .strategy import Bar

BASE = "https://data.alpaca.markets/v2/stocks"


def _fetch_page(symbol: str, key_id: str, secret: str, feed: str,
                start: str, end: str, page_token):
    params = {
        "timeframe": "1Day",
        "start": start,
        "end": end,
        "adjustment": "split",
        "feed": feed,
        "limit": "10000",
    }
    if page_token:
        params["next_page_token"] = page_token
    url = "%s/%s/bars?%s" % (BASE, symbol, urllib.parse.urlencode(params))
    req = urllib.request.Request(url, headers={
        "APCA-API-KEY-ID": key_id,
        "APCA-API-SECRET-KEY": secret,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_daily_bars(symbol: str, key_id: str, secret: str,
                     start: str = "2016-01-01", feed: str = "sip") -> List[Bar]:
    """拉取日线。end 取当前时间 - 16 分钟，保证免费层可读（最近 15 分钟受限）。"""
    end = (datetime.now(timezone.utc) - timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")
    bars: List[Bar] = []
    page_token = None
    while True:
        data = _fetch_page(symbol, key_id, secret, feed, start, end, page_token)
        for b in data.get("bars") or []:
            bars.append(Bar(
                date=str(b["t"])[:10],
                open=float(b["o"]), high=float(b["h"]), low=float(b["l"]),
                close=float(b["c"]), volume=float(b.get("v") or 0.0),
            ))
        page_token = data.get("next_page_token")
        if not page_token:
            break
    # 去重 + 按日期排序（防分页边界重复）
    dedup = {b.date: b for b in bars}
    return [dedup[d] for d in sorted(dedup)]


def fetch_with_fallback(symbol: str, key_id: str, secret: str) -> List[Bar]:
    """优先 SIP（全市场官方合并日线），失败时退回 IEX。"""
    try:
        bars = fetch_daily_bars(symbol, key_id, secret, feed="sip")
        if bars:
            return bars
    except urllib.error.HTTPError as e:
        print("SIP feed failed (HTTP %s), fallback to IEX" % e.code)
    except Exception as e:  # noqa: BLE001
        print("SIP feed failed (%s), fallback to IEX" % e)
    return fetch_daily_bars(symbol, key_id, secret, feed="iex")
