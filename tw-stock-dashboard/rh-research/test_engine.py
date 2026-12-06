import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

import engine

TZ = ZoneInfo("Asia/Taipei")


def sample(day="2026-12-04"):
    start = dt.datetime.fromisoformat(day + " 09:00").replace(tzinfo=TZ)
    out = []
    for minute in range(261):
        at = start + dt.timedelta(minutes=minute)
        out.append({"at": at, "date": day, "time": at.strftime("%H:%M"),
                    "open": 100.0, "high": 100.1, "low": 99.9, "close": 100.0,
                    "volume": 1000.0, "long": False, "short": False, "atr": 1.0})
    return out


class EngineTests(unittest.TestCase):
    def test_signal_fill_next_bar_not_signal_bar(self):
        bars = sample()
        bars[59]["long"] = True
        bars[59]["high"] = 115  # extreme must not affect the future fill
        bars[60]["open"] = 101
        bars[60]["high"] = 101.2
        bars[60]["low"] = 100.9
        result = engine.simulate(bars)
        self.assertEqual(result["stats"]["trades"], 1)
        x = result["trades"][0]
        self.assertEqual(x["entry_time"][11:16], "10:00")
        self.assertEqual(x["price"], 101)
        self.assertEqual(x["exit_reason"], "13:20_FORCE")

    def test_1030_fill_allowed_1031_not(self):
        bars = sample()
        bars[89]["long"] = True    # 10:29 close -> 10:30 open
        out = engine.simulate(bars)
        self.assertEqual(out["stats"]["trades"], 1)
        self.assertEqual(out["trades"][0]["entry_time"][11:16], "10:30")
        bars = sample()
        bars[90]["short"] = True   # 10:30 close -> 10:31 is prohibited
        out = engine.simulate(bars)
        self.assertEqual(out["stats"]["trades"], 0)
        self.assertEqual(out["signals"]["outside_window"], 1)

    def test_stop_precedes_target_on_same_candle(self):
        bars = sample()
        bars[59]["long"] = True
        bars[60]["low"] = 98
        bars[60]["high"] = 104
        result = engine.simulate(bars)
        self.assertEqual(result["trades"][0]["exit_reason"], "ATR_STOP")
        self.assertEqual(result["trades"][0]["exit"], 98.5)

    def test_gap_stop_worse_than_stop_level(self):
        bars = sample()
        bars[59]["long"] = True
        bars[60]["open"] = 100
        bars[61]["open"] = 95
        bars[61]["high"] = 96
        bars[61]["low"] = 94
        result = engine.simulate(bars)
        self.assertEqual(result["trades"][0]["exit_reason"], "STOP_GAP")
        self.assertEqual(result["trades"][0]["exit"], 95)

    def test_short_costs_include_sell_tax(self):
        gross, fee, tax, net = engine.cost(100, 99, "SHORT", 1000, .001425, .0015)
        self.assertEqual(gross, 1000)
        self.assertAlmostEqual(tax, 150)
        self.assertAlmostEqual(net, gross-fee-tax)

    def test_partial_day_excluded(self):
        bars = sample()[30:]
        bars[0]["long"] = True
        result = engine.simulate(bars)
        self.assertEqual(result["stats"]["trades"], 0)
        self.assertEqual(len(result["warnings"]), 1)

    def test_b_mode_required(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "data.csv"
            with path.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["datetime", "open", "high", "low", "close",
                            "RH_LONG", "RH_SHORT", "RH_ATR14", "計算模式 A=1 B=2"])
                w.writerow(["2026-12-04 09:00", 100, 101, 99, 100, 1, 0, 1, 1])
            with self.assertRaisesRegex(ValueError, "Expected Reversal Hunter B"):
                engine.load_bars(path)
            with path.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["datetime", "open", "high", "low", "close",
                            "RH_LONG", "RH_SHORT", "RH_ATR14", "計算模式 A=1 B=2"])
                w.writerow(["2026-12-04 09:00", 100, 101, 99, 100, 1, 0, 1, 2])
            self.assertEqual(len(engine.load_bars(path)), 1)

    def test_walkforward_uses_train_before_oos(self):
        bars = sample("2026-12-01") + sample("2026-12-02") + sample("2026-12-03")
        for b in bars:
            if b["time"] == "09:30":
                b["long"] = True
        opt = engine.optimize(bars)
        self.assertEqual(opt["selection_uses"], "training_only")
        self.assertLess(max(opt["train_days"]), min(opt["oos_days"]))
        self.assertFalse(opt["recommended_for_live_trading"])
        self.assertEqual(opt["status"], "exploratory_insufficient_history")

    def test_raw_and_hold_same_bar_do_not_duplicate_trade(self):
        bars = sample()
        bars[59]["long"] = True
        bars[61]["short"] = True  # already holding
        result = engine.simulate(bars)
        self.assertEqual(result["stats"]["trades"], 1)
        self.assertEqual(result["signals"]["while_holding"], 1)


if __name__ == "__main__":
    unittest.main()
