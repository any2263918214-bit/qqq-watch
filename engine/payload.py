"""把评估结果打包成 docs/data.json（前端唯一数据契约）。"""
import math
from typing import List, Optional

from .strategy import evaluate_history


def _r(v, nd=2):
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return round(v, nd)


def _slim_signal(sig):
    if not sig:
        return None
    d = {
        "date": sig["date"], "type": sig["type"], "reason": sig["reason"],
        "label": sig["label"], "price": _r(sig["price"]),
        "ma150": _r(sig.get("ma150")), "rsi14": _r(sig.get("rsi14"), 1),
    }
    return d


def build_payload(bars, cfg, generated_at: str, source: str = "日线收盘",
                  warnings: Optional[List[str]] = None):
    res = evaluate_history(bars, cfg)
    i = res["last"]
    n = len(bars)
    s = res["stats"]

    pos = None
    if res["position"] is not None:
        p = res["position"]
        entry = res["bars"][p["entry_index"]]
        pos = {
            "holding": True,
            "entry_type": p["type"],
            "entry_label": p["label"],
            "entry_date": entry.date,
            "entry_price": _r(p["entry_price"]),
            "entry_index": p["entry_index"],
            "days_held": (n - 1) - p["entry_index"],
            "unrealized_pct": _r(res["unrealized_pct"]),
        }
    else:
        pos = {"holding": False}

    today_sig = _slim_signal(res["today_signal"])

    c0 = max(0, n - 120)
    chart = {
        "dates": [b.date for b in bars[c0:]],
        "close": [_r(b.close) for b in bars[c0:]],
        "ma150": [_r(res["ma150"][k]) if k >= c0 else None for k in range(c0, n)],
        "rsi14": [_r(res["rsi14"][k], 1) if k >= c0 else None for k in range(c0, n)],
        "buy_marks": [{"date": t["entry_date"], "price": t["entry_price"],
                       "type": t["entry_type"], "label": t["entry_label"]}
                      for t in res["trades"] if t["entry_date"] >= bars[c0].date],
        "sell_marks": [{"date": t["exit_date"], "price": t["exit_price"],
                        "reason": t["exit_reason"]}
                       for t in res["trades"] if t["exit_date"] and t["exit_date"] >= bars[c0].date],
    }

    trades = []
    for t in reversed(res["trades"]):
        trades.append({k: _r(t[k]) if isinstance(t[k], float) else t[k] for k in (
            "entry_date", "entry_price", "entry_type", "entry_label",
            "exit_date", "exit_price", "exit_reason", "exit_label",
            "return_pct", "days_held", "status")})

    recent = [_slim_signal(x) for x in reversed(res["recent_signals"])]

    latest = {
        "date": bars[-1].date,
        "close": _r(bars[-1].close),
        "prev_close": _r(bars[-2].close) if n >= 2 else None,
        "change_pct": _r((bars[-1].close / bars[-2].close - 1) * 100) if n >= 2 and bars[-2].close else None,
        "ma150": _r(res["ma150"][i]), "ma150_prev": _r(res["ma150"][i - 1]) if i >= 1 else None,
        "slope_up": (res["ma150"][i] > res["ma150"][i - 1]) if i >= 1 and res["ma150"][i] is not None and res["ma150"][i - 1] is not None else False,
        "rsi14": _r(res["rsi14"][i], 1),
        "close_gt_ma": (res["ma150"][i] is not None and bars[-1].close > res["ma150"][i]),
        "prev_close_gt_ma": (i >= 1 and res["ma150"][i - 1] is not None and res["ma150"][i - 1] is not None and res["bars"][i - 1].close > res["ma150"][i - 1]),
        "two_days_below": (res["ma150"][i] is not None and res["ma150"][i - 1] is not None and res["bars"][i - 1].close < res["ma150"][i - 1] and bars[-1].close < res["ma150"][i]),
        "dist_ma_pct": _r((bars[-1].close / res["ma150"][i] - 1) * 100) if res["ma150"][i] else None,
    }

    out_stats = {k: _r(v) if isinstance(v, float) else v for k, v in s.items() if k != "curve"}
    out_stats["equity"] = {k: _r(v, 1) for k, v in s["curve"].items()}

    return {
        "meta": {
            "status": "ok", "symbol": cfg["symbol"], "data_date": bars[-1].date,
            "generated_at": generated_at, "bars": n, "source": source,
            "warnings": list(warnings or []),
            "disclaimer": "仅供个人研究参考，不构成投资建议",
        },
        "config": cfg,
        "latest": latest,
        "position": pos,
        "today": {"signal": today_sig},
        "watch": res["watch"],
        "chart": chart,
        "stats": out_stats,
        "trades": trades,
        "recent_signals": recent,
    }
