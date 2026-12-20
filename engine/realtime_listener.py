"""Finnhub WebSocket 盘中实时监听（QQQ 单标的），接近/达到阈值时推送飞书。

运行方式：GitHub Actions（realtime.yml，两班 cron 接力覆盖美股时段）或任意常驻 Python。
只在美股常规时段（美东 9:25–16:05）工作；其余时间自动等待或退出。

环境变量：
  FINNHUB_TOKEN       Finnhub API key（必填）
  FEISHU_WEBHOOK      飞书自定义机器人 webhook（必填才推送）
  MAX_RUN_MINUTES     本次进程最长运行分钟数（默认 238）
  WATCH_DATA_FILE     阈值来源，默认 docs/data.json
  ALERT_STATE_FILE    当日去重状态文件，默认 .alerts_state.json
"""
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .intraday import evaluate_alerts
from .notify import send_feishu

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = Path(os.getenv("WATCH_DATA_FILE", str(ROOT / "docs" / "data.json")))
ALERT_STATE = Path(os.getenv("ALERT_STATE_FILE", str(ROOT / ".alerts_state.json")))
ET = ZoneInfo("America/New_York")


def _log(msg):
    print("[%s] %s" % (datetime.now(ET).strftime("%m-%d %H:%M:%S ET"), msg), flush=True)


def _load_state():
    try:
        return json.loads(ALERT_STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_state(st):
    try:
        ALERT_STATE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


class Listener:
    def __init__(self, token, symbol, watch, webhook, max_seconds):
        self.token = token
        self.symbol = symbol
        self.watch = watch
        self.webhook = webhook
        self.max_seconds = max_seconds
        self.started = time.time()
        self.et_date = datetime.now(ET).strftime("%Y-%m-%d")
        self.state = _load_state()
        if self.state.get("et_date") != self.et_date:
            self.state = {"et_date": self.et_date, "sent": {}}
        self.sent = self.state.setdefault("sent", {})
        self.last_price = None
        self.tick_count = 0
        self.ws = None
        self.ws_thread = None

    # ---------- WebSocket 回调 ----------
    def _on_open(self, ws):
        ws.send(json.dumps({"type": "subscribe", "symbol": self.symbol}))
        _log("WebSocket 已连接，已订阅 %s" % self.symbol)

    def _on_message(self, ws, message):
        try:
            obj = json.loads(message)
        except Exception:  # noqa: BLE001
            return
        mtype = obj.get("type")
        if mtype == "trade":
            for tr in obj.get("data", []):
                if tr.get("s") == self.symbol and tr.get("p") is not None:
                    self._handle_price(float(tr["p"]))
        elif mtype == "error":
            _log("Finnhub 返回错误: %s" % str(obj)[:200])

    def _on_error(self, ws, err):
        _log("WebSocket 错误: %s" % str(err)[:200])

    def _on_close(self, ws, code=None, msg=None):
        _log("WebSocket 关闭 (%s)" % code)

    def _handle_price(self, price):
        self.last_price = price
        self.tick_count += 1
        alerts = evaluate_alerts(price, self.watch, self.sent)
        for key, title, lines, template in alerts:
            _log("ALERT %s @ %.2f" % (key, price))
            send_feishu(self.webhook, title, lines, template)
            _save_state(self.state)

    # ---------- 连接管理 ----------
    def _connect(self):
        import websocket  # websocket-client，延迟导入
        url = "wss://ws.finnhub.io?token=%s" % self.token
        self.ws = websocket.WebSocketApp(
            url, on_open=self._on_open, on_message=self._on_message,
            on_error=self._on_error, on_close=self._on_close,
        )
        self.ws_thread = threading.Thread(
            target=lambda: self.ws.run_forever(ping_interval=20, ping_timeout=10),
            daemon=True,
        )
        self.ws_thread.start()

    def run(self):
        backoff = 5.0
        while True:
            et = datetime.now(timezone.utc).astimezone(ET)
            elapsed = time.time() - self.started
            if elapsed > self.max_seconds:
                _log("达到本次运行时长上限，退出")
                break
            if et.weekday() >= 5:
                _log("周末，退出")
                break
            open_wait = et.replace(hour=9, minute=25, second=0, microsecond=0)
            close_cut = et.replace(hour=16, minute=5, second=0, microsecond=0)
            if et >= close_cut:
                _log("已过收盘时间，退出")
                break
            if et < open_wait:
                wait = (open_wait - et).total_seconds()
                _log("等待美股时段开始（还有 %.0f 秒）" % wait)
                time.sleep(min(wait, 30))
                continue
            if self.ws_thread is None or not self.ws_thread.is_alive():
                if self.ws_thread is not None:
                    _log("连接断开，%.0f 秒后重连" % backoff)
                    time.sleep(backoff)
                    backoff = min(backoff * 2, 60)
                self._connect()
            time.sleep(1)
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:  # noqa: BLE001
                pass


def main() -> int:
    token = (os.getenv("FINNHUB_TOKEN") or "").strip()
    webhook = (os.getenv("FEISHU_WEBHOOK") or "").strip()
    max_minutes = float(os.getenv("MAX_RUN_MINUTES", "238"))
    if not token:
        print("FINNHUB_TOKEN 未配置，跳过实时监听")
        return 0
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("读取 data.json 失败: %s" % e)
        return 0
    if data.get("meta", {}).get("status") != "ok" or not data.get("watch"):
        print("data.json 尚未就绪（需先成功运行一次每日评估）")
        return 0

    watch = data["watch"]
    et_today = datetime.now(ET).strftime("%Y-%m-%d")
    if str(watch.get("from_date", "")) >= et_today:
        _log("注意：阈值基于 %s 收盘计算（>= 当前美东日期 %s），可能已过期" % (watch.get("from_date"), et_today))

    symbol = data.get("meta", {}).get("symbol", "QQQ")
    _log("启动盘中监听：symbol=%s max=%dmin webhook=%s" % (symbol, int(max_minutes), "yes" if webhook else "no"))
    Listener(token, symbol, watch, webhook, max_minutes * 60).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
