"""盘中实时预警判断（纯函数，供 Finnhub WebSocket 监听调用）。"""
from typing import Dict, List, Tuple

from .indicators import provisional_rsi


def estimate_rsi(price: float, engine: Dict) -> float:
    return provisional_rsi(
        engine["prev_close"], engine["avg_gain"], engine["avg_loss"],
        price, int(engine["period"]),
    )


def estimate_ma(price: float, engine: Dict) -> float:
    return (engine["ma_sum_tail"] + price) / int(engine["ma_period"])


def evaluate_alerts(price: float, watch: Dict, sent: Dict) -> List[Tuple[str, str, List[str], str]]:
    """根据最新价判断是否触发盘中预警。

    sent 为当日已发送标记（会被就地更新）；返回 [(key, title, lines, template)]。
    """
    out: List[Tuple[str, str, List[str], str]] = []
    near_pct = float(watch.get("near_alert_pct", 0.5))
    eng = watch.get("engine") or {}

    # 1) 右侧趋势买入：站上触发价 / 接近触发价
    rb = watch.get("right_buy") or {}
    tp = rb.get("trigger_price")
    if rb.get("possible") and tp:
        if price >= tp and not sent.get("right_hit"):
            sent["right_hit"] = True
            out.append(("right_hit", "右侧趋势买入 · 盘中触及触发价", [
                "**QQQ 现价**：$%.2f" % price,
                "**触发价**：$%.2f（盘中已站上）" % tp,
                "若**今日收盘**保持在触发价之上 → 收盘确认「右侧趋势买入」信号。",
                "仅为盘中预警，以收盘评估为准；本工具不自动下单。",
            ], "orange"))
        elif (not sent.get("right_hit") and price >= tp * (1.0 - near_pct / 100.0)
              and price < tp and not sent.get("right_near")):
            sent["right_near"] = True
            out.append(("right_near", "右侧趋势买入 · 接近触发价", [
                "**QQQ 现价**：$%.2f" % price,
                "**触发价**：$%.2f（还差 %.2f%%）" % (tp, (tp / price - 1.0) * 100.0),
                "站上触发价并保持到收盘 → 触发「右侧趋势买入」。",
            ], "blue"))

    # 2) 左侧超跌抄底：盘中预估 RSI 跌破阈值 / 接近阈值
    if eng:
        rsi_est = estimate_rsi(price, eng)
        buy_below = float(eng.get("rsi_buy_below", 30))
        if rsi_est < buy_below and not sent.get("left_hit"):
            sent["left_hit"] = True
            out.append(("left_hit", "左侧超跌抄底 · 盘中预估 RSI 跌破 30", [
                "**QQQ 现价**：$%.2f" % price,
                "**预估 RSI(14)**：%.1f（阈值 < %.0f）" % (rsi_est, buy_below),
                "若**今日收盘** RSI 仍低于 %.0f → 收盘确认「左侧超跌抄底」信号。" % buy_below,
                "注意：左侧买入至少持有至 T+2 收盘。",
            ], "orange"))
        elif (not sent.get("left_hit") and rsi_est < buy_below + 2
              and not sent.get("left_near")):
            sent["left_near"] = True
            out.append(("left_near", "左侧超跌抄底 · 接近 RSI 阈值", [
                "**QQQ 现价**：$%.2f" % price,
                "**预估 RSI(14)**：%.1f（阈值 < %.0f）" % (rsi_est, buy_below),
                "RSI 再跌一点就会进入超跌区。",
            ], "blue"))

    # 3) 统一离场清仓：现价落在离场区间内
    ex = watch.get("exit") or {}
    if ex.get("applicable") and ex.get("possible"):
        low, high = ex.get("low"), ex.get("high")
        if low is not None and high is not None and low < price < high and not sent.get("exit_hit"):
            sent["exit_hit"] = True
            lines = ["**QQQ 现价**：$%.2f" % price]
            if eng:
                lines.append("**预估 RSI(14)**：%.1f" % estimate_rsi(price, eng))
            lines.append("**触发区间**：$%.2f – $%.2f" % (low, high))
            lines.append("连续两日收盘 < MA150 且 RSI > 30；若**今日收盘**仍在该区间 → 收盘确认「统一离场清仓」。")
            out.append(("exit_hit", "统一离场清仓 · 盘中满足条件", lines, "red"))

    return out
