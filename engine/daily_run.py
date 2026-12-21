"""每日收盘后评估：拉日线（Twelve Data 主源 / Yahoo 兜底）-> 计算策略 -> 写 docs/data.json -> 飞书推送。

环境变量：
  TWELVE_DATA_API_KEY   Twelve Data 免费 API key（主数据源；不配时自动用 Yahoo Finance 兜底）
  FEISHU_WEBHOOK        飞书自定义机器人 webhook（可选）
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .market_data import fetch_daily
from .notify import send_feishu
from .payload import build_payload

ROOT = Path(__file__).resolve().parent.parent
HKT = ZoneInfo("Asia/Hong_Kong")
DATA_PATH = ROOT / "docs" / "data.json"
CONFIG_PATH = ROOT / "config.json"


def _load_prev():
    if DATA_PATH.exists():
        try:
            return json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None
    return None


def _fmt_pct(v):
    return ("%+.2f%%" % v) if v is not None else "—"


def build_daily_brief(data):
    """返回 (title, lines, template)。有新信号时是信号提醒，否则是每日简报。"""
    L = data["latest"]
    P = data["position"]
    W = data["watch"]
    sig = data["today"]["signal"]
    cfg = data["config"]

    if sig and sig["type"] == "buy":
        return ("📈 买入信号 · %s" % sig["label"], [
            "**信号日**：%s 收盘" % sig["date"],
            "**信号价（收盘）**：$%.2f" % sig["price"],
            "**依据**：MA150 $%.2f · RSI14 %s" % (sig["ma150"], sig["rsi14"]),
            "**执行**：按策略于下一交易日操作；本工具只提醒，不自动下单。",
        ], "green")

    if sig and sig["type"] == "sell":
        return ("📉 清仓信号 · 统一离场清仓", [
            "**信号日**：%s 收盘" % sig["date"],
            "**信号价（收盘）**：$%.2f" % sig["price"],
            "**依据**：连续两日收盘 < MA150，且 RSI14 %s > %.0f" % (sig["rsi14"], cfg["rsi_exit_above"]),
            "**执行**：按策略清仓；本工具只提醒，不自动下单。",
        ], "red")

    if P.get("holding"):
        status = "持仓中 · %s（%s 入场 $%.2f，浮动 %s）" % (
            P["entry_label"], P["entry_date"], P["entry_price"], _fmt_pct(P["unrealized_pct"]))
    else:
        status = "空仓"

    lines = [
        "**状态**：%s" % status,
        "**收盘**：$%.2f（%s）｜ **MA150** $%.2f（斜率%s）｜ **RSI14** %.1f" % (
            L["close"], _fmt_pct(L["change_pct"]), L["ma150"],
            "↑" if L["slope_up"] else "↓", L["rsi14"]),
        "**下一交易日触发价**",
    ]
    rb = W.get("right_buy") or {}
    lb = W.get("left_buy") or {}
    ex = W.get("exit") or {}
    lines.append("· 右侧趋势买入：%s" % (
        "收盘 > $%.2f" % rb["trigger_price"] if rb.get("possible")
        else "前提不满足（今日收盘未站上 MA150）"))
    lines.append("· 左侧超跌抄底：%s" % (
        "收盘 < $%.2f（RSI14 < %.0f）" % (lb["trigger_price"], cfg["rsi_buy_below"])
        if lb.get("possible") else "无可行触发价"))
    if not ex.get("applicable"):
        lines.append("· 统一离场清仓：空仓，不适用")
    elif ex.get("possible"):
        lines.append("· 统一离场清仓：收盘落在 $%.2f – $%.2f 区间内" % (ex["low"], ex["high"]))
    else:
        lines.append("· 统一离场清仓：%s" % ex.get("note", "暂不可触发"))
    lines.append("_数据：%s（%s）· 仅供个人参考，不构成投资建议_" % (
        data["meta"].get("source", "日线"), data["meta"]["data_date"]))
    return ("QQQ 每日盯盘 · %s 收盘" % L["date"], lines, "blue")


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    twelve_key = (os.getenv("TWELVE_DATA_API_KEY") or "").strip()
    webhook = (os.getenv("FEISHU_WEBHOOK") or "").strip()
    if not twelve_key:
        print("TWELVE_DATA_API_KEY 未配置，本次直接使用 Yahoo Finance 兜底数据源")

    try:
        bars, source, warnings = fetch_daily(cfg["symbol"], twelve_key or None)
    except Exception as e:  # noqa: BLE001
        print("fetch daily bars failed:", e)
        return 1
    for w in warnings:
        print("warning:", w)

    prev = _load_prev()
    payload = build_payload(bars, cfg, datetime.now(HKT).isoformat(timespec="seconds"),
                            source=source, warnings=warnings)
    DATA_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("data.json updated: data_date=%s bars=%d source=%s closed_trades=%s" % (
        payload["meta"]["data_date"], payload["meta"]["bars"], source,
        payload["stats"]["closed_trades"]))

    prev_date = None
    if prev and prev.get("meta", {}).get("status") == "ok":
        prev_date = prev["meta"].get("data_date")
    if prev_date == payload["meta"]["data_date"]:
        print("no new bar (data_date unchanged: %s), skip notify" % prev_date)
        return 0
    if not webhook:
        print("FEISHU_WEBHOOK 未配置，跳过推送")
        return 0

    title, lines, template = build_daily_brief(payload)
    ok = send_feishu(webhook, title, lines, template)
    print("notify:", "sent" if ok else "failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
