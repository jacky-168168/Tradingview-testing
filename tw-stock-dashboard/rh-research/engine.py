#!/usr/bin/env python3
"""Reversal Hunter v3.3.7 B-mode: audited CSV-only, simulation-only research.
All timestamps are Asia/Taipei. No TradingView scraping, brokerage orders, or Pine reimplementation.
"""
import argparse
import csv
import datetime as dt
import json
import math
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Taipei")
BASE_ATR = 1.5
BASE_RR = 2.0
SHARES = 1000
ENTRY_START = "09:00"
ENTRY_END = "10:30"
FORCED_EXIT = "13:20"
FEE_RATE = 0.001425
DAYTRADE_TAX_RATE = 0.0015
START_CAPITAL = 1_000_000
VERSION = "rh-daytrade-research-1.0"


def number(value, default=0.0):
    if value is None or str(value).strip() == "":
        return default
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Nonfinite numeric field")
    return value


def timestamp(row):
    if row.get("datetime"):
        value = row["datetime"].strip().replace("T", " ")
        value = dt.datetime.fromisoformat(value)
        return value.astimezone(TZ) if value.tzinfo else value.replace(tzinfo=TZ)
    value = str(row.get("time", "")).strip()
    if not value:
        raise ValueError("CSV requires time (epoch seconds) or datetime (Taiwan time)")
    if value.isdecimal():
        return dt.datetime.fromtimestamp(int(value), TZ)
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(TZ) if parsed.tzinfo else parsed.replace(tzinfo=TZ)


def load_bars(path, require_mode_b=True):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        needed = {"open", "high", "low", "close", "RH_LONG", "RH_SHORT", "RH_ATR14"}
        if not needed.issubset(fields):
            raise ValueError("Missing columns: " + ", ".join(sorted(needed.difference(fields))))
        mode_field = next((c for c in fields if "計算模式 A=1 B=2" in c), None)
        if require_mode_b and not mode_field:
            raise ValueError("B-mode evidence missing: export the original TradingView CSV with A=1 B=2 column")
        bars = []
        for line, row in enumerate(reader, 2):
            if not any(row.values()):
                continue
            try:
                at = timestamp(row)
                o, h, l, c = [number(row[x]) for x in ("open", "high", "low", "close")]
                if min(o, h, l, c) <= 0 or l > min(o, c) or h < max(o, c):
                    raise ValueError("Invalid OHLC")
                if mode_field and number(row[mode_field], -1) != 2:
                    raise ValueError("Expected Reversal Hunter B=2 at every bar")
                long = number(row["RH_LONG"]) > 0
                short = number(row["RH_SHORT"]) > 0
                atr = number(row["RH_ATR14"], None)
                if long and short:
                    raise ValueError("Conflicting LONG/SHORT at the same bar")
                if (long or short) and (atr is None or atr <= 0):
                    raise ValueError("Signal without positive exported ATR")
                if "09:00" <= at.strftime("%H:%M") <= "13:30":
                    bars.append(dict(at=at, date=at.date().isoformat(), time=at.strftime("%H:%M"),
                                     open=o, high=h, low=l, close=c,
                                     volume=number(row.get("Volume", row.get("volume", ""))),
                                     long=long, short=short, atr=atr))
            except (ValueError, TypeError, OverflowError) as exc:
                raise ValueError(f"CSV line {line}: {exc}") from exc
    bars.sort(key=lambda x: x["at"])
    if len({x["at"] for x in bars}) != len(bars):
        raise ValueError("Duplicate timestamps")
    if not bars:
        raise ValueError("No regular-session 1-minute bars")
    return bars


def is_complete(day):
    # 09:00-09:04 and 13:20+ evidence; bars may be absent because no trade.
    return day[0]["time"] <= "09:04" and day[-1]["time"] >= "13:20"


def cost(entry, exit_, side, qty, fee, tax):
    entry_cash = entry * qty
    exit_cash = exit_ * qty
    # Both opening and closing executions incur a commission; the SELL incurs stock daytrade tax.
    commissions = (entry_cash + exit_cash) * fee
    sale_value = exit_cash if side == "LONG" else entry_cash
    taxes = sale_value * tax
    gross = (exit_ - entry) * qty * (1 if side == "LONG" else -1)
    return gross, commissions, taxes, gross - commissions - taxes


def simulate(bars, atr_mult=BASE_ATR, rr=BASE_RR, fee=FEE_RATE,
             tax=DAYTRADE_TAX_RATE, qty=SHARES, capital=START_CAPITAL,
             valid_dates=None):
    if atr_mult <= 0 or rr <= 0 or fee < 0 or tax < 0 or qty <= 0:
        raise ValueError("Invalid strategy configuration")
    days = defaultdict(list)
    for row in bars:
        days[row["date"]].append(row)
    cash_pnl = 0.0
    realized_curve = [capital]
    mark_curve = [capital]
    trades = []
    warnings = []
    used_days = []
    counted = {"raw": 0, "outside_window": 0, "while_holding": 0, "entries": 0}
    for date in sorted(days):
        if valid_dates is not None and date not in valid_dates:
            continue
        series = days[date]
        if not is_complete(series):
            warnings.append({"date": date, "reason": "Incomplete opening or 13:20 bar; excluded"})
            continue
        used_days.append(date)
        pos = None
        pending = None
        for bar in series:
            minute = bar["time"]
            # Scheduled forced liquidation at the first available bar >= 13:20.
            if pos and minute >= FORCED_EXIT:
                gross, commission, taxes, net = cost(pos["price"], bar["open"], pos["side"], qty, fee, tax)
                cash_pnl += net
                trades.append({**pos, "exit_time": bar["at"].isoformat(), "exit": bar["open"],
                               "exit_reason": "13:20_FORCE", "gross": round(gross, 2),
                               "fees": round(commission, 2), "tax": round(taxes, 2),
                               "net": round(net, 2)})
                realized_curve.append(capital + cash_pnl)
                pos = None
            if pending:
                if not pos and ENTRY_START <= minute <= ENTRY_END and minute < FORCED_EXIT:
                    direction = pending["direction"]
                    price = bar["open"]
                    distance = pending["atr"] * atr_mult
                    stop = price - distance if direction == "LONG" else price + distance
                    target = price + distance * rr if direction == "LONG" else price - distance * rr
                    pos = {"date": date, "side": direction, "signal_time": pending["time"],
                           "entry_time": bar["at"].isoformat(), "price": price, "atr": pending["atr"],
                           "stop": stop, "target": target, "qty": qty}
                    counted["entries"] += 1
                elif not (ENTRY_START <= minute <= ENTRY_END):
                    counted["outside_window"] += 1
                else:
                    counted["while_holding"] += 1
                pending = None
            if pos:
                long = pos["side"] == "LONG"
                stop, target = pos["stop"], pos["target"]
                # Gap through stop fills at OPEN (worse); simultaneous intrabar stop/TP uses STOP.
                stop_gap = bar["open"] <= stop if long else bar["open"] >= stop
                target_gap = bar["open"] >= target if long else bar["open"] <= target
                hit_stop = bar["low"] <= stop if long else bar["high"] >= stop
                hit_tp = bar["high"] >= target if long else bar["low"] <= target
                price, reason = None, None
                if stop_gap:
                    price, reason = bar["open"], "STOP_GAP"
                elif target_gap:
                    price, reason = target, "2R_TARGET_GAP"
                elif hit_stop:
                    price, reason = stop, "ATR_STOP"
                elif hit_tp:
                    price, reason = target, "2R_TARGET"
                if reason:
                    gross, commission, taxes, net = cost(pos["price"], price, pos["side"], qty, fee, tax)
                    cash_pnl += net
                    trades.append({**pos, "exit_time": bar["at"].isoformat(), "exit": price,
                                   "exit_reason": reason, "gross": round(gross, 2),
                                   "fees": round(commission, 2), "tax": round(taxes, 2),
                                   "net": round(net, 2)})
                    realized_curve.append(capital + cash_pnl)
                    pos = None
            # Mark-to-market with expected liquidation cost on each bar for drawdown calculation.
            mark = capital + cash_pnl
            if pos:
                _, _, _, hypothetical = cost(pos["price"], bar["close"], pos["side"], qty, fee, tax)
                mark += hypothetical
            mark_curve.append(mark)
            # The signal is determined only AFTER the bar has closed, never filled here.
            if bar["long"] or bar["short"]:
                counted["raw"] += 1
                if minute >= FORCED_EXIT:
                    counted["outside_window"] += 1
                elif pos:
                    counted["while_holding"] += 1
                else:
                    pending = {"direction": "LONG" if bar["long"] else "SHORT",
                               "atr": bar["atr"], "time": bar["at"].isoformat()}
        # A missing 13:20 liquidation would indicate a bug or nonstandard input.
        if pos:
            raise ValueError("Unclosed position at day end: " + date)
    winners = [x["net"] for x in trades if x["net"] > 0]
    losers = [x["net"] for x in trades if x["net"] < 0]
    equity_peak = mark_curve[0]
    max_dd = 0.0
    for value in mark_curve:
        equity_peak = max(equity_peak, value)
        max_dd = max(max_dd, equity_peak - value)
    profit_factor = (sum(winners) / abs(sum(losers))) if losers else (None if not winners else None)
    return {
        "trades": trades, "days": used_days, "warnings": warnings,
        "signals": counted, "stats": {
            "trades": len(trades), "net_pnl": round(sum(x["net"] for x in trades), 2),
            "gross_pnl": round(sum(x["gross"] for x in trades), 2),
            "costs": round(sum(x["fees"] + x["tax"] for x in trades), 2),
            "win_rate": round(len(winners) / len(trades) * 100, 2) if trades else None,
            "profit_factor": round(profit_factor, 3) if profit_factor is not None else None,
            "max_drawdown_nTWD": round(max_dd, 2), "return_pct": round(cash_pnl / capital * 100, 4)
        }
    }


def optimize(bars, fee=FEE_RATE, tax=DAYTRADE_TAX_RATE):
    days = defaultdict(list)
    for bar in bars:
        days[bar["date"]].append(bar)
    eligible = sorted(day for day, series in days.items() if is_complete(series))
    if len(eligible) < 2:
        return {"status": "insufficient_days", "candidates": [], "validation": None}
    split = max(1, min(len(eligible) - 1, int(math.floor(len(eligible) * .7))))
    train_dates, test_dates = set(eligible[:split]), set(eligible[split:])
    candidates = []
    for mult in (1.0, 1.25, 1.5, 1.75, 2.0):
        for rr in (1.5, 2.0, 2.5, 3.0):
            result = simulate(bars, mult, rr, fee=fee, tax=tax, valid_dates=train_dates)
            s = result["stats"]
            score = s["net_pnl"] - 1.5 * s["max_drawdown_nTWD"]
            # Avoid selecting zero-trade parameter sets over genuine outcomes.
            if s["trades"] < 3:
                score -= 1_000_000
            candidates.append({"atr_mult": mult, "rr": rr,
                               "train_score": round(score, 2), "train": s})
    candidates.sort(key=lambda row: (-row["train_score"], row["atr_mult"], row["rr"]))
    best = candidates[0]
    oos = simulate(bars, best["atr_mult"], best["rr"], fee=fee, tax=tax, valid_dates=test_dates)
    qualified = len(eligible) >= 30 and best["train"]["trades"] >= 30 and oos["stats"]["trades"] >= 15
    return {"status": "oos_candidate_review" if qualified else "exploratory_insufficient_history",
            "train_days": sorted(train_dates), "oos_days": sorted(test_dates),
            "selection_uses": "training_only",
            "recommended_for_live_trading": False,
            "selected_by_training": {"atr_mult": best["atr_mult"], "rr": best["rr"]},
            "validation": oos["stats"], "candidates": candidates}


def report(path, symbol="UNKNOWN"):
    bars = load_bars(path, require_mode_b=True)
    base = simulate(bars)
    opt = optimize(bars)
    return {
        "version": VERSION, "strategy": "Extreme Reversal Hunter v3.3.7 B original, 1m",
        "source": "user-exported TradingView CSV; original confirmed events, NOT Python-derived signals",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "symbol": symbol, "first_date": bars[0]["date"], "last_date": bars[-1]["date"],
        "total_bars": len(bars),
        "rules": {"long": "RH_LONG formal BOTTOM", "short": "RH_SHORT formal TOP",
                  "entry_execution": "next available bar OPEN", "entry_window": "09:00-10:30 Asia/Taipei",
                  "stop": "exported ATR*1.5", "target": "2R", "force_exit": "13:20 open",
                  "sl_tp_same_bar": "STOP first", "qty": SHARES, "fee_rate": FEE_RATE,
                  "daytrade_tax_rate": DAYTRADE_TAX_RATE, "shorts": "hypothetical; no borrow constraints"},
        "baseline": base, "optimization": opt,
        "limitations": ["Historical OHLC lacks tick ordering and order book",
                        "TradingView B-mode calculation is not reproduced; exported signals are source of truth",
                        "Only validated trading days included; first partial date excluded",
                        "Training candidates are NOT authorized to replace the baseline strategy",
                        "Results must not be interpreted as live-trading fill guarantees"]
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", required=True, help="Original TradingView CSV with B-mode evidence")
    parser.add_argument("--output", required=True)
    parser.add_argument("--symbol", default="UNKNOWN", help="Stock ticker (e.g. 6488)")
    args = parser.parse_args()
    result = report(args.csv, args.symbol)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"symbol": result["symbol"], "days": len(result["baseline"]["days"]),
                      "trades": result["baseline"]["stats"]["trades"],
                      "pnl": result["baseline"]["stats"]["net_pnl"],
                      "optimization": result["optimization"]["status"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
