"""MA150 + RSI14 策略：日线收盘评估、状态机回放、回测统计、下一交易日触发价。

策略规则（来自用户定义）：
1. 右侧趋势买入（3 项同满足）：T 日收盘 > MA150、T-1 日收盘 > MA150、MA150 斜率向上。
2. 左侧超跌抄底（无视均线）：T 日收盘 RSI(14) < 30 即买，至少持有至 T+2 收盘。
3. 统一离场清仓（2 项同满足）：连续两日收盘 < MA150 且 T 日 RSI(14) > 30
   （若仍 <= 30 则继续死拿至 > 30 再卖）。

实现口径（默认值，可通过 config.json 调整）：
- MA150 / RSI14 均含当日收盘；RSI 采用 Wilder 平滑。
- MA150 斜率向上 = 今日 MA150 > 昨日 MA150（ma_slope_lookback = 1）。
- 左侧买入后最早在 entry_index + left_min_hold_days 当日收盘评估离场（即持有至 T+2 收盘）。
- 同一时间最多持有一档仓位；买入/卖出价按信号日收盘价记录。
- 离场按“2 项同满足”的字面口径：离场当日需同时满足 连续两日收盘 < MA150 与 RSI > 30。
"""
from dataclasses import dataclass
from typing import Dict, List, Optional

from .indicators import sma, wilder_rsi, solve_rsi_price


@dataclass
class Bar:
    date: str          # YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


def compute_indicators(closes: List[float], cfg: Dict) -> Dict[str, list]:
    ma = sma(closes, int(cfg["ma_period"]))
    rsi, avg_gain, avg_loss = wilder_rsi(closes, int(cfg["rsi_period"]))
    return {"ma": ma, "rsi": rsi, "avg_gain": avg_gain, "avg_loss": avg_loss}


def _entry_label(btype: str) -> str:
    return {
        "right": "右侧趋势买入",
        "left": "左侧超跌抄底",
        "both": "右侧 + 左侧同触发",
    }[btype]


def evaluate(bars: List[Bar], cfg: Dict) -> Dict:
    """从第一根可用 K 线开始确定性回放状态机。

    返回：
      signals  逐条信号（buy/sell）
      trades   交易回合（含未平仓的 open）
      position 当前持仓（None 或持仓 dict）
      equity   逐日净值（策略跟随 / 买入持有）
    """
    n = len(bars)
    if n == 0:
        return {"signals": [], "trades": [], "position": None,
                "equity": {"dates": [], "strategy": [], "buyhold": []}, "ind": {}}

    closes = [b.close for b in bars]
    ma_p = int(cfg["ma_period"])
    rsi_p = int(cfg["rsi_period"])
    buy_below = float(cfg["rsi_buy_below"])
    exit_above = float(cfg["rsi_exit_above"])
    min_hold_left = int(cfg["left_min_hold_days"])
    slope_lb = int(cfg.get("ma_slope_lookback", 1))

    ind = compute_indicators(closes, cfg)
    ma, rsi = ind["ma"], ind["rsi"]

    start = max(ma_p - 1 + slope_lb, rsi_p + 1)
    if start >= n:
        return {"signals": [], "trades": [], "position": None,
                "equity": {"dates": [], "strategy": [], "buyhold": []}, "ind": ind}

    signals: List[Dict] = []
    trades: List[Dict] = []
    position: Optional[Dict] = None
    equity_dates: List[str] = []
    eq_strat: List[float] = []
    eq_hold: List[float] = []
    strat_eq = 1.0
    base_close: Optional[float] = None

    for i in range(start, n):
        c = closes[i]
        m = ma[i]
        m_prev = ma[i - 1]
        m_lb = ma[i - slope_lb]
        slope_up = m > m_lb
        c_prev = closes[i - 1]
        r = rsi[i]
        was_holding = position is not None

        if position is None:
            right = (c > m) and (c_prev > m_prev) and slope_up
            left = (r is not None) and (r < buy_below)
            if right or left:
                if right and left:
                    btype = "both"
                elif right:
                    btype = "right"
                else:
                    btype = "left"
                position = {
                    "entry_index": i,
                    "entry_date": bars[i].date,
                    "entry_price": c,
                    "entry_type": btype,
                    "entry_label": _entry_label(btype),
                    "entry_ma150": round(m, 2),
                    "entry_rsi14": round(r, 1) if r is not None else None,
                    "min_hold_until_index": i + (min_hold_left if left else 0),
                    "status": "open",
                }
                trades.append(position)
                signals.append({
                    "index": i, "date": bars[i].date, "type": "buy", "subtype": btype,
                    "label": position["entry_label"], "price": round(c, 2),
                    "ma150": round(m, 2),
                    "rsi14": round(r, 1) if r is not None else None,
                })
        else:
            can_exit = i >= position["min_hold_until_index"]
            two_below = (c < m) and (c_prev < m_prev)
            exit_now = can_exit and two_below and (r is not None) and (r > exit_above)
            if exit_now:
                ret = (c / position["entry_price"] - 1.0) * 100.0
                position.update({
                    "exit_date": bars[i].date,
                    "exit_index": i,
                    "exit_price": round(c, 2),
                    "return_pct": round(ret, 2),
                    "days": i - position["entry_index"],
                    "exit_reason": "统一离场清仓",
                    "status": "closed",
                })
                signals.append({
                    "index": i, "date": bars[i].date, "type": "sell", "subtype": "exit",
                    "label": "统一离场清仓", "price": round(c, 2),
                    "ma150": round(m, 2),
                    "rsi14": round(r, 1) if r is not None else None,
                })
                position = None

        if base_close is None:
            base_close = c
        if was_holding:
            strat_eq *= c / closes[i - 1]
        equity_dates.append(bars[i].date)
        eq_strat.append(round(strat_eq, 6))
        eq_hold.append(round(c / base_close, 6))

    # 前瞻收益（信号后 5 / 10 / 20 个交易日）
    for t in trades:
        i0 = t["entry_index"]
        for h in (5, 10, 20):
            t["fwd%d" % h] = (round((closes[i0 + h] / t["entry_price"] - 1.0) * 100.0, 2)
                              if i0 + h < n else None)

    # 未平仓头寸的浮动收益
    if position is not None:
        position["unrealized_pct"] = round((closes[-1] / position["entry_price"] - 1.0) * 100.0, 2)

    return {
        "signals": signals,
        "trades": trades,
        "position": position,
        "equity": {"dates": equity_dates, "strategy": eq_strat, "buyhold": eq_hold},
        "ind": ind,
        "start_index": start,
    }


def compute_watch(bars: List[Bar], ev: Dict, cfg: Dict) -> Dict:
    """基于最后一根已收盘 K 线，推算下一个交易日的触发价。"""
    n = len(bars)
    closes = [b.close for b in bars]
    ind = ev["ind"]
    ma, rsi, avg_gain, avg_loss = ind["ma"], ind["rsi"], ind["avg_gain"], ind["avg_loss"]
    ma_p = int(cfg["ma_period"])
    rsi_p = int(cfg["rsi_period"])
    buy_below = float(cfg["rsi_buy_below"])
    exit_above = float(cfg["rsi_exit_above"])

    T = n - 1
    c_T = closes[T]
    ma_T = ma[T]
    ma_prev = ma[T - 1]
    r_T = rsi[T]

    # 明日 MA150(U) = (sum(closes[T-(ma_p-2) .. T]) + x) / ma_p
    # 记 S149 = closes[T-148 .. T] 之和（ma_p-1 个收盘价）
    s_tail = sum(closes[T - (ma_p - 2): T + 1])
    x_ma = s_tail / (ma_p - 1)          # 明日收盘 > 明日 MA150  ⟺  x > x_ma
    slope_ref = closes[T - (ma_p - 1)]  # 明日 MA150 > 今日 MA150  ⟺  x > slope_ref
    x_right = max(x_ma, slope_ref)

    right_possible = c_T > ma_T
    right_buy = {
        "possible": bool(right_possible),
        "trigger_price": round(x_right, 2) if right_possible else None,
        "conditions": [
            {"label": "T-1 日收盘 > MA150", "ok": bool(c_T > ma_T),
             "value": "%.2f %s %.2f" % (c_T, ">" if c_T > ma_T else "≤", ma_T)},
            {"label": "MA150 斜率向上", "ok": bool(ma_T > ma_prev),
             "value": "%.2f → %.2f" % (ma_prev, ma_T)},
        ],
        "note": ("收盘价 > 触发价 → 明日触发右侧趋势买入（前提已满足）"
                 if right_possible else
                 "今日收盘未站上 MA150，明日右侧买入前提不成立"),
    }

    # 左侧：明日收盘价 < x_rsi30 时 RSI14 < 30
    x_rsi30 = solve_rsi_price(c_T, avg_gain[T], avg_loss[T], rsi_p, buy_below)
    left_buy = {
        "possible": x_rsi30 is not None,
        "trigger_price": round(x_rsi30, 2) if x_rsi30 is not None else None,
        "current_rsi": round(r_T, 1) if r_T is not None else None,
        "note": ("收盘价 < 触发价 → RSI(14) 跌破 30 → 触发左侧超跌抄底"
                 if x_rsi30 is not None else
                 "即使大幅下跌，单日收盘也无法让 RSI 跌破阈值"),
    }

    # 离场：仅持仓时适用
    pos = ev["position"]
    if pos is None:
        exit_watch = {"applicable": False, "possible": False,
                      "note": "当前空仓，统一离场规则不适用"}
    else:
        u_index = n
        can_exit = u_index >= pos["min_hold_until_index"]
        # 还需要经过多少个收盘才允许评估离场（0 = 下一交易日收盘即可评估）
        remaining = max(0, pos["min_hold_until_index"] - u_index)
        static_ok = c_T < ma_T
        x_rsi_exit = solve_rsi_price(c_T, avg_gain[T], avg_loss[T], rsi_p, exit_above)
        possible = bool(can_exit and static_ok and x_rsi_exit is not None and x_rsi_exit < x_ma)

        if not can_exit:
            note = "最少持有至 T+2 收盘，还需 %d 个交易日才可评估离场" % remaining
        elif not static_ok:
            note = "今日收盘未在 MA150 下方，明日不可能形成「连续两日跌破」"
        elif x_rsi_exit is None or x_rsi_exit >= x_ma:
            note = "明日无法同时满足「连续两日收盘 < MA150」与「RSI > 30」"
        else:
            note = "收盘价落在区间内 → 触发统一离场清仓"

        exit_watch = {
            "applicable": True,
            "possible": possible,
            "low": round(x_rsi_exit, 2) if (x_rsi_exit is not None) else None,
            "high": round(x_ma, 2),
            "min_hold_remaining": remaining,
            "note": note,
        }

    return {
        "from_date": bars[-1].date,
        "right_buy": right_buy,
        "left_buy": left_buy,
        "exit": exit_watch,
        # 供盘中 Finnhub 实时预估使用（Wilder 递推 + MA150 求和）
        "engine": {
            "prev_close": c_T,
            "avg_gain": avg_gain[T],
            "avg_loss": avg_loss[T],
            "period": rsi_p,
            "rsi_buy_below": buy_below,
            "rsi_exit_above": exit_above,
            "ma_sum_tail": s_tail,
            "ma_period": ma_p,
        },
        "near_alert_pct": float(cfg.get("near_alert_pct", 0.5)),
    }
