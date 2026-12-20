"""策略引擎单元测试（使用合成数据，确定性）。"""
import json
import unittest
from pathlib import Path

from engine.indicators import sma, wilder_rsi, provisional_rsi, solve_rsi_price
from engine.intraday import evaluate_alerts
from engine.payload import build_payload
from engine.strategy import evaluate, compute_watch, compute_indicators
from tests.synth import bars_from_closes, scenario_bars

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


class IndicatorTests(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(sma([1, 2, 3, 4, 5], 3), [None, None, 2.0, 3.0, 4.0])

    def test_rsi_wilder_known_example(self):
        closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84,
                  46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46.00, 46.03, 46.41,
                  46.22, 45.64, 46.21]
        rsi, _, _ = wilder_rsi(closes, 14)
        self.assertTrue(all(v is None for v in rsi[:14]))
        # 经典 Wilder 示例：第 15 个交易日 RSI ≈ 70.46
        self.assertAlmostEqual(rsi[14], 70.46, delta=0.5)

    def test_rsi_extremes(self):
        up, _, _ = wilder_rsi([100 + i for i in range(30)], 14)
        dn, _, _ = wilder_rsi([100 - i for i in range(30)], 14)
        self.assertEqual(up[-1], 100.0)
        self.assertEqual(dn[-1], 0.0)

    def test_solve_rsi_price(self):
        x = solve_rsi_price(100.0, 1.0, 2.0, 14, 30.0)
        self.assertIsNotNone(x)
        self.assertAlmostEqual(provisional_rsi(100.0, 1.0, 2.0, x, 14), 30.0, places=4)
        self.assertLess(provisional_rsi(100.0, 1.0, 2.0, x - 0.01, 14), 30.0)
        self.assertGreater(provisional_rsi(100.0, 1.0, 2.0, x + 0.01, 14), 30.0)


class StateMachineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = scenario_bars()
        cls.ev = evaluate(cls.bars, CFG)
        cls.closes = [b.close for b in cls.bars]
        cls.ma = cls.ev["ind"]["ma"]
        cls.rsi = cls.ev["ind"]["rsi"]

    def test_scenario_produces_both_buy_types(self):
        types = [t["entry_type"] for t in self.ev["trades"]]
        self.assertTrue(any("right" in t for t in types), "应产生右侧趋势买入")
        self.assertTrue(any("left" in t for t in types), "应产生左侧超跌抄底")
        self.assertGreaterEqual(len([t for t in self.ev["trades"] if t["status"] == "closed"]), 3)

    def test_trade_rules_hold(self):
        b, ma, rsi = self.bars, self.ma, self.rsi
        trades = self.ev["trades"]
        # 不重叠
        for a, c in zip(trades, trades[1:]):
            self.assertEqual(a["status"], "closed")
            self.assertGreater(c["entry_index"], a["exit_index"])
        for t in trades:
            i = t["entry_index"]
            if "right" in t["entry_type"]:
                self.assertGreater(b[i].close, ma[i])
                self.assertGreater(b[i - 1].close, ma[i - 1])
                self.assertGreater(ma[i], ma[i - 1])
            if "left" in t["entry_type"]:
                self.assertLess(rsi[i], CFG["rsi_buy_below"])
            if t["status"] == "closed":
                j = t["exit_index"]
                if "left" in t["entry_type"]:
                    self.assertGreaterEqual(j - i, CFG["left_min_hold_days"])
                self.assertLess(b[j].close, ma[j])
                self.assertLess(b[j - 1].close, ma[j - 1])
                self.assertGreater(rsi[j], CFG["rsi_exit_above"])
                expect = round((b[j].close / b[i].close - 1) * 100, 2)
                self.assertAlmostEqual(t["return_pct"], expect, places=2)

    def test_no_exit_while_left_min_hold(self):
        for t in self.ev["trades"]:
            if "left" in t["entry_type"] and t["status"] == "closed":
                self.assertGreaterEqual(t["exit_index"] - t["entry_index"], 2)

    def test_equity_shape(self):
        eq = self.ev["equity"]
        self.assertEqual(len(eq["dates"]), len(eq["strategy"]))
        self.assertEqual(len(eq["dates"]), len(eq["buyhold"]))
        self.assertEqual(eq["strategy"][0], 1.0)
        self.assertEqual(eq["buyhold"][0], 1.0)

    def test_deterministic(self):
        ev2 = evaluate(self.bars, CFG)
        self.assertEqual(self.ev["signals"], ev2["signals"])
        self.assertEqual(self.ev["trades"], ev2["trades"])


class WatchThresholdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = scenario_bars()
        cls.ev = evaluate(cls.bars, CFG)
        cls.closes = [b.close for b in cls.bars]
        cls.ma = cls.ev["ind"]["ma"]

    def test_right_buy_trigger_simulation(self):
        # 在场景里找一个「空仓 且 明日可触发右侧买入」的交易日
        held = set()
        for t in self.ev["trades"]:
            for k in range(t["entry_index"], t.get("exit_index", len(self.bars) - 1) + 1):
                held.add(k)
        cand = None
        for i in range(len(self.bars) - 1, 150, -1):
            if i in held:
                continue
            w = compute_watch(self.bars[:i + 1], evaluate(self.bars[:i + 1], CFG), CFG)
            if w["right_buy"]["possible"]:
                cand = i
                break
        self.assertIsNotNone(cand, "场景中应存在空仓且右侧买入可触发的交易日")
        T = cand
        sub = self.bars[:T + 1]
        ev_sub = evaluate(sub, CFG)
        self.assertIsNone(ev_sub["position"])
        watch = compute_watch(sub, ev_sub, CFG)
        tp = watch["right_buy"]["trigger_price"]

        bases = self.closes[:T + 1]
        bars_up = bars_from_closes(bases + [tp + 0.05])
        ev_up = evaluate(bars_up, CFG)
        last = [s for s in ev_up["signals"] if s["index"] == T + 1]
        self.assertEqual(len(last), 1)
        self.assertEqual(last[0]["type"], "buy")
        self.assertIn("right", last[0]["subtype"])

        bars_dn = bars_from_closes(bases + [tp - 0.05])
        ev_dn = evaluate(bars_dn, CFG)
        self.assertEqual([s for s in ev_dn["signals"] if s["index"] == T + 1], [])

    def test_left_buy_trigger_simulation(self):
        # 取一次清仓后的空仓日 E，验证「明日 RSI 跌破 30」的触发价
        closed = [t for t in self.ev["trades"] if t["status"] == "closed"]
        E = closed[0]["exit_index"]
        sub = self.bars[:E + 1]
        ev_sub = evaluate(sub, CFG)
        self.assertIsNone(ev_sub["position"])
        watch = compute_watch(sub, ev_sub, CFG)
        lb = watch["left_buy"]
        self.assertTrue(lb["possible"])
        tp = lb["trigger_price"]

        bases = self.closes[:E + 1]
        bars_dn = bars_from_closes(bases + [tp - 0.01])
        ev_dn = evaluate(bars_dn, CFG)
        last = [s for s in ev_dn["signals"] if s["index"] == E + 1]
        self.assertEqual(len(last), 1)
        self.assertIn("left", last[0]["subtype"])

        bars_up = bars_from_closes(bases + [tp + 0.5])
        ev_up = evaluate(bars_up, CFG)
        self.assertEqual([s for s in ev_up["signals"] if s["index"] == E + 1], [])

    def test_exit_interval_simulation(self):
        bars, ev = self.bars, self.ev
        closes, ma = self.closes, self.ma
        # 找：持仓中、收盘 < MA150、且明日离场区间可触发的一天
        hit = None
        for t in ev["trades"]:
            start = t["entry_index"] + 1
            end = t.get("exit_index", len(bars) - 1)
            for i in range(start, end):
                if closes[i] >= ma[i]:
                    continue
                sub = bars[:i + 1]
                ev_sub = evaluate(sub, CFG)
                if ev_sub["position"] is None:
                    continue
                w = compute_watch(sub, ev_sub, CFG)
                if w["exit"].get("possible"):
                    hit = i
                    break
            if hit is not None:
                break
        self.assertIsNotNone(hit, "场景中应存在「持仓中、收盘<MA150、明日离场区间可触发」的交易日")

        sub = bars[:hit + 1]
        ev_sub = evaluate(sub, CFG)
        self.assertIsNotNone(ev_sub["position"])
        watch = compute_watch(sub, ev_sub, CFG)
        ex = watch["exit"]
        self.assertTrue(ex["applicable"])
        self.assertTrue(ex["possible"], ex.get("note"))
        low, high = ex["low"], ex["high"]
        self.assertLess(low, high)

        bases = closes[:hit + 1]
        mid = (low + high) / 2.0
        bars_mid = bars_from_closes(bases + [mid])
        ev_mid = evaluate(bars_mid, CFG)
        last = [s for s in ev_mid["signals"] if s["index"] == hit + 1]
        self.assertEqual(len(last), 1)
        self.assertEqual(last[0]["type"], "sell")

        bars_hi = bars_from_closes(bases + [high + 5])
        ev_hi = evaluate(bars_hi, CFG)
        self.assertEqual([s for s in ev_hi["signals"] if s["index"] == hit + 1], [])


class PayloadTests(unittest.TestCase):
    def test_payload_smoke(self):
        bars = scenario_bars()
        p = build_payload(bars, CFG, "2026-12-20T07:00:00+08:00")
        self.assertEqual(p["meta"]["status"], "ok")
        for k in ("latest", "position", "today", "watch", "chart", "recent_signals", "trades", "stats"):
            self.assertIn(k, p)
        self.assertLessEqual(len(p["chart"]["dates"]), 120)
        self.assertEqual(len(p["chart"]["dates"]), len(p["chart"]["close"]))
        # 可 JSON 序列化
        s = json.dumps(p, ensure_ascii=False)
        self.assertLess(len(s), 400_000)
        self.assertIn("right_buy", p["watch"])
        self.assertIn("equity", p["stats"])


class IntradayAlertTests(unittest.TestCase):
    def _watch(self):
        return {
            "near_alert_pct": 0.5,
            "right_buy": {"possible": True, "trigger_price": 105.0},
            "left_buy": {"possible": True, "trigger_price": 90.0},
            "exit": {"applicable": False, "possible": False},
            "engine": {"prev_close": 100.0, "avg_gain": 1.0, "avg_loss": 2.0, "period": 14,
                       "rsi_buy_below": 30.0, "rsi_exit_above": 30.0,
                       "ma_sum_tail": 15000.0, "ma_period": 150},
        }

    def test_right_near_then_hit_no_duplicate(self):
        w = self._watch()
        sent = {}
        a1 = evaluate_alerts(104.7, w, sent)   # 距 105 还差 0.29% -> 接近
        self.assertEqual([x[0] for x in a1], ["right_near"])
        a2 = evaluate_alerts(104.8, w, sent)
        self.assertEqual(a2, [])
        a3 = evaluate_alerts(105.2, w, sent)   # 站上 -> 触发
        self.assertEqual([x[0] for x in a3], ["right_hit"])
        a4 = evaluate_alerts(105.5, w, sent)
        self.assertEqual(a4, [])

    def test_left_hit(self):
        w = self._watch()
        sent = {}
        alerts = evaluate_alerts(40.0, w, sent)   # 极低价 -> 预估 RSI 远低于 30
        self.assertIn("left_hit", [x[0] for x in alerts])
        self.assertEqual(evaluate_alerts(39.0, w, sent), [])

    def test_exit_interval(self):
        w = self._watch()
        w["exit"] = {"applicable": True, "possible": True, "low": 95.0, "high": 100.0}
        sent = {}
        alerts = evaluate_alerts(97.0, w, sent)
        self.assertIn("exit_hit", [x[0] for x in alerts])
        self.assertEqual(evaluate_alerts(97.0, w, sent), [])


if __name__ == "__main__":
    unittest.main()
