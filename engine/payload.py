"""把评估结果组装成前端 docs/data.json 需要的结构。"""
from typing import Dict, List, Optional

from .strategy import Bar, evaluate, compute_watch


def _downsample(dates, strat, hold, max_points=400):
    npts = len(dates)
    if npts == 0:
        return {"dates": [], "strategy": [], "buyhold": []}
    step = max(1, npts // max_points)
    idx = list(range(0, npts, step))
    if idx[-1] != npts - 1:
        idx.append(npts - 1)
    return {
        "dates": [dates[i] for i in idx],
        "strategy": [strat[i] for i in idx],
        "buyhold": [hold[i] for i in idx],
    }


def build_payload(bars: List[Bar], cfg: Dict, generated_at: str,
                  source: str = "日线收盘", warnings: Optional[List[str]] = None) -> Dict:
    if len(bars) < int(cfg["ma_period"]) + 5:
        raise ValueError("not enough daily bars: %d" % len(bars))

    ev = evaluate(bars, cfg)
    watch = compute_watch(bars, ev, cfg)
    closes = [b.close for b in bars]
    ind = ev["ind"]
    ma, rsi = ind["ma"], ind["rsi"]
    T = len(bars) - 1
    if ma[T] is None or rsi[T] is None:
        raise ValueError("indicators not ready at last bar")
    c, c_prev = closes[T], closes[T - 1]
    m, m_prev = ma[T], ma[T - 1]

    latest = {
        "date": bars[T].date,
        "close": round(c, 2),
        "prev_close": round(c_prev, 2),
        "change_pct": round((c / c_prev - 1.0) * 100.0, 2),
        "ma150": round(m, 2),
        "ma150_prev": round(m_prev, 2),
        "slope_up": bool(m > m_prev),
        "rsi14": round(rsi[T], 1),
        "close_gt_ma": bool(c > m),
        "prev_close_gt_ma": bool(c_prev > m_prev),
        "two_days_below": bool(c < m and c_prev < m_prev),
        "dist_ma_pct": round((c / m - 1.0) * 100.0, 2),
    }

    pos = ev["position"]
    if pos is None:
        position = {"holding": False}
    else:
        position = {
            "holding": True,
            "entry_date": pos["entry_date"],
            "entry_label": pos["entry_label"],
            "entry_type": pos["entry_type"],
            "entry_price": round(pos["entry_price"], 2),
            "days_held": T - pos["entry_index"],
            "unrealized_pct": pos.get("unrealized_pct"),
            "min_hold_remaining": max(0, pos["min_hold_until_index"] - (T + 1)),
        }

    today_sigs = [s for s in ev["signals"] if s["index"] == T]
    today_signal = None
    if today_sigs:
        s = today_sigs[0]
        today_signal = {
            "date": s["date"], "type": s["type"], "subtype": s["subtype"],
            "label": s["label"], "price": s["price"],
            "ma150": s["ma150"], "rsi14": s["rsi14"],
        }

    # 图表：最近 120 个交易日
    s0 = max(ev["start_index"], T - 119)
    chart = {
        "dates": [bars[i].date for i in range(s0, T + 1)],
        "close": [round(closes[i], 2) for i in range(s0, T + 1)],
        "ma150": [round(ma[i], 2) if ma[i] is not None else None for i in range(s0, T + 1)],
    }

    recent = [{
        "date": s["date"], "type": s["type"], "label": s["label"],
        "price": s["price"], "rsi14": s["rsi14"],
    } for s in ev["signals"][-6:]][::-1]

    trades_view = []
    for t in reversed(ev["trades"]):
        trades_view.append({
            "entry_date": t["entry_date"],
            "entry_label": t["entry_label"],
            "entry_type": t["entry_type"],
            "entry_price": round(t["entry_price"], 2),
            "exit_date": t.get("exit_date"),
            "exit_price": t.get("exit_price"),
            "return_pct": t.get("return_pct", t.get("unrealized_pct")),
            "days": t.get("days", T - t["entry_index"]),
            "status": t["status"],
            "fwd10": t.get("fwd10"),
        })

    closed = [t for t in ev["trades"] if t["status"] == "closed"]
    wins = [t for t in closed if t["return_pct"] > 0]
    losses = [t for t in closed if t["return_pct"] <= 0]
    eq = ev["equity"]

    stats = {
        "closed_trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(closed) * 100.0, 1) if closed else None,
        "avg_return_pct": round(sum(t["return_pct"] for t in closed) / len(closed), 2) if closed else None,
        "avg_days": round(sum(t["days"] for t in closed) / len(closed), 1) if closed else None,
        "best_pct": max((t["return_pct"] for t in closed), default=None),
        "worst_pct": min((t["return_pct"] for t in closed), default=None),
        "cum_strategy_pct": round((eq["strategy"][-1] - 1.0) * 100.0, 1) if eq["strategy"] else None,
        "cum_buyhold_pct": round((eq["buyhold"][-1] - 1.0) * 100.0, 1) if eq["buyhold"] else None,
        "start_date": eq["dates"][0] if eq["dates"] else None,
        "equity": _downsample(eq["dates"], eq["strategy"], eq["buyhold"]),
    }

    return {
        "meta": {
            "status": "ok",
            "symbol": cfg.get("symbol", "QQQ"),
            "generated_at": generated_at,
            "data_date": bars[T].date,
            "source": source,
            "bars": len(bars),
            "warnings": list(warnings or []),
        },
        "config": cfg,
        "latest": latest,
        "position": position,
        "today": {"date": bars[T].date, "signal": today_signal},
        "watch": watch,
        "chart": chart,
        "recent_signals": recent,
        "trades": trades_view,
        "stats": stats,
    }
