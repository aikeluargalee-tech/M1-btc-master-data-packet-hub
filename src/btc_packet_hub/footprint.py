"""Closed UTC 5m Spot Footprint from Binance Vision public aggTrades (pure stdlib).

Zero judgement words: uses strictly neutral execution labels (bid_exec_btc,
ask_exec_btc, ask_dominant, bid_dominant, bpoc_rel_pos).
Optional capability: pagination caps or transient fetch errors fail closed inside
structure.binance.footprint.m5.* without breaking required binance_spot telemetry.
"""

from __future__ import annotations

import math
from typing import Any

from btc_packet_hub.fetcher import fetch_json_with_meta

STEP = 300  # 5-minute closed UTC bars
DEFAULT_BARS = 6  # last 6 completed 5m bars = 30 min
DEFAULT_BIN_WIDTH = 10.0  # 10 USDT price buckets
DEFAULT_IMB_RATIO = 3.0  # >= 3:1 diagonal ratio
DEFAULT_IMB_MIN_BTC = 0.25  # minimum dominant-bin BTC to filter dust noise
DEFAULT_STACK_MIN = 3  # >= 3 consecutive imbalanced bins
DEFAULT_LADDER_BARS = 2  # full ladder published for newest 2 closed bars
MAX_PAGES = 35  # hard pagination cap (35 * 1000 = 35k aggTrades max per build)
AGG_TRADES_BASE = "https://data-api.binance.vision/api/v3/aggTrades?symbol=BTCUSDT"
DETAIL = "structure.binance.footprint.m5."


def fetch_closed_agg_trades(
    now_ts: float,
    *,
    bars_count: int = DEFAULT_BARS,
    max_pages: int = MAX_PAGES,
) -> tuple[list[dict[str, Any]], int, int, int, list[str], list[str | None], bool]:
    """Fetch closed UTC [start_s, end_s) Binance Vision aggTrades with hard page cap."""
    end_s = (int(now_ts) // STEP) * STEP
    start_s = end_s - bars_count * STEP
    end_ms = end_s * 1000 - 1
    start_ms = start_s * 1000

    trades: list[dict[str, Any]] = []
    errors: list[str] = []
    digests: list[str | None] = []
    pages_used = 0
    capped = False

    url = f"{AGG_TRADES_BASE}&startTime={start_ms}&endTime={end_ms}&limit=1000"
    seen_ids: set[int] = set()
    next_from_id: int | None = None

    while pages_used < max_pages:
        if next_from_id is not None:
            url = f"{AGG_TRADES_BASE}&fromId={next_from_id}&limit=1000"
        data, err, dig = fetch_json_with_meta(url)
        pages_used += 1
        if dig:
            digests.append(dig)
        if err:
            errors.append(f"aggTrades_p{pages_used}:{err}")
            break
        if not isinstance(data, list) or not data:
            break

        reached_end = False
        last_id: int | None = None
        for row in data:
            if not isinstance(row, dict):
                continue
            try:
                t_ms = int(row["T"])
            except (KeyError, TypeError, ValueError):
                continue
            if t_ms > end_ms:
                reached_end = True
                continue
            if t_ms < start_ms:
                continue
            aid_raw = row.get("a")
            if aid_raw is not None:
                try:
                    aid = int(aid_raw)
                except (TypeError, ValueError):
                    aid = None
                if aid is not None:
                    last_id = aid
                    if aid in seen_ids:
                        continue
                    seen_ids.add(aid)
            trades.append(row)

        if reached_end or len(data) < 1000:
            break
        if last_id is None:
            try:
                last_t = int(data[-1]["T"])
            except (KeyError, TypeError, ValueError):
                break
            if last_t >= end_ms:
                break
            url = f"{AGG_TRADES_BASE}&startTime={last_t + 1}&endTime={end_ms}&limit=1000"
            next_from_id = None
        else:
            next_from_id = last_id + 1

        if pages_used >= max_pages:
            capped = True

    return trades, start_s, end_s, pages_used, errors, digests, capped


def _find_stacks(
    idxs: list[int],
    flags: set[int],
    bins: dict[int, list[float]],
    bin_width: float,
    bar_open_ts: int,
    side: str,
    stack_min: int,
    vol_slot: int,
) -> tuple[list[list[Any]], int]:
    """Find contiguous runs of imbalanced price bins and max run length."""
    if not flags:
        return [], 0
    sorted_flags = sorted(flags)
    stacks: list[list[Any]] = []
    max_len = 0
    run_start = run_prev = sorted_flags[0]
    run_vol = bins[run_start][vol_slot]
    run_len = 1

    def _flush() -> None:
        nonlocal max_len
        if run_len > max_len:
            max_len = run_len
        if run_len >= stack_min:
            lo_usd = round(run_start * bin_width, 2)
            hi_usd = round((run_prev + 1) * bin_width, 2)
            stacks.append([bar_open_ts, side, lo_usd, hi_usd, run_len, round(run_vol, 4)])

    for idx in sorted_flags[1:]:
        if idx == run_prev + 1:
            run_prev = idx
            run_vol += bins[idx][vol_slot]
            run_len += 1
        else:
            _flush()
            run_start = run_prev = idx
            run_vol = bins[idx][vol_slot]
            run_len = 1
    _flush()
    return stacks, max_len


def build_footprint_m5(
    trades: list[dict[str, Any]],
    start_s: int,
    end_s: int,
    *,
    bin_width: float = DEFAULT_BIN_WIDTH,
    imb_ratio: float = DEFAULT_IMB_RATIO,
    imb_min_btc: float = DEFAULT_IMB_MIN_BTC,
    stack_min: int = DEFAULT_STACK_MIN,
    ladder_bars: int = DEFAULT_LADDER_BARS,
) -> dict[str, Any]:
    """Aggregate closed-window aggTrades into 5m footprint summaries, stacks, and ladder."""
    start_ms = start_s * 1000
    end_ms = end_s * 1000
    seen_ids: set[int] = set()
    by_slot: dict[int, list[tuple[int, int, float, float, bool]]] = {}
    valid_trades = 0

    for row in trades if isinstance(trades, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            t_ms = int(row["T"])
            px = float(row["p"])
            qty = float(row["q"])
            is_buyer_maker = bool(row["m"])
        except (KeyError, TypeError, ValueError):
            continue
        if t_ms < start_ms or t_ms >= end_ms:
            continue
        if not (math.isfinite(px) and math.isfinite(qty) and px > 0 and qty > 0):
            continue
        aid_raw = row.get("a")
        aid_val = 0
        if aid_raw is not None:
            try:
                aid_val = int(aid_raw)
            except (TypeError, ValueError):
                aid_val = 0
            else:
                if aid_val in seen_ids:
                    continue
                seen_ids.add(aid_val)
        slot = ((t_ms // 1000) // STEP) * STEP
        by_slot.setdefault(slot, []).append((t_ms, aid_val, px, qty, is_buyer_maker))
        valid_trades += 1

    slots = list(range(start_s, end_s, STEP))
    bar_rows: list[list[Any]] = []
    stacked_rows: list[list[Any]] = []
    ladder_by_slot: dict[int, list[list[Any]]] = {}

    for slot in slots:
        slot_trades = by_slot.get(slot)
        if not slot_trades:
            continue
        slot_trades.sort(key=lambda x: (x[0], x[1]))
        o = slot_trades[0][2]
        c = slot_trades[-1][2]
        hi = max(x[2] for x in slot_trades)
        lo = min(x[2] for x in slot_trades)

        # bins[idx] = [bid_exec_btc, ask_exec_btc]
        bins: dict[int, list[float]] = {}
        bid_total = 0.0
        ask_total = 0.0
        for _, _, px, qty, is_buyer_maker in slot_trades:
            idx = int(math.floor(px / bin_width))
            bucket = bins.get(idx)
            if bucket is None:
                bucket = [0.0, 0.0]
                bins[idx] = bucket
            if is_buyer_maker:
                # Aggressive taker hitting resting bid
                bucket[0] += qty
                bid_total += qty
            else:
                # Aggressive taker lifting resting ask
                bucket[1] += qty
                ask_total += qty

        total_btc = bid_total + ask_total
        delta_btc = ask_total - bid_total
        delta_pct = (delta_btc / total_btc * 100.0) if total_btc > 0 else 0.0

        sorted_idxs = sorted(bins)
        bpoc_idx = max(sorted_idxs, key=lambda i: bins[i][0] + bins[i][1])
        bpoc_usd = (bpoc_idx + 0.5) * bin_width
        bpoc_btc = bins[bpoc_idx][0] + bins[bpoc_idx][1]
        if hi > lo:
            bpoc_rel_pos = max(0.0, min(1.0, (bpoc_usd - lo) / (hi - lo)))
        else:
            bpoc_rel_pos = 0.5

        ask_flags: set[int] = set()
        bid_flags: set[int] = set()
        for i in sorted_idxs:
            ask_v = bins[i][1]
            bid_below = bins[i - 1][0] if (i - 1) in bins else 0.0
            if ask_v >= imb_min_btc and ask_v >= imb_ratio * max(bid_below, 1e-9):
                ask_flags.add(i)
            bid_v = bins[i][0]
            ask_above = bins[i + 1][1] if (i + 1) in bins else 0.0
            if bid_v >= imb_min_btc and bid_v >= imb_ratio * max(ask_above, 1e-9):
                bid_flags.add(i)

        ask_stacks, max_ask_stack = _find_stacks(sorted_idxs, ask_flags, bins, bin_width, slot, "ask_dominant", stack_min, 1)
        bid_stacks, max_bid_stack = _find_stacks(sorted_idxs, bid_flags, bins, bin_width, slot, "bid_dominant", stack_min, 0)
        stacked_rows.extend(ask_stacks)
        stacked_rows.extend(bid_stacks)

        top_bid_btc = bins[sorted_idxs[-1]][0]
        bot_ask_btc = bins[sorted_idxs[0]][1]

        bar_rows.append([
            slot,
            slot + STEP,
            round(o, 2),
            round(hi, 2),
            round(lo, 2),
            round(c, 2),
            round(total_btc, 4),
            round(bid_total, 4),
            round(ask_total, 4),
            round(delta_btc, 4),
            round(delta_pct, 2),
            round(bpoc_usd, 2),
            round(bpoc_btc, 4),
            round(bpoc_rel_pos, 3),
            len(ask_flags),
            len(bid_flags),
            max_ask_stack,
            max_bid_stack,
            round(top_bid_btc, 4),
            round(bot_ask_btc, 4),
        ])

        l_rows: list[list[Any]] = []
        for i in sorted_idxs:
            b_v, a_v = bins[i]
            flag = "ask_dominant" if i in ask_flags else ("bid_dominant" if i in bid_flags else "none")
            l_rows.append([
                slot,
                round(i * bin_width, 2),
                round((i + 1) * bin_width, 2),
                round(b_v, 4),
                round(a_v, 4),
                round(a_v - b_v, 4),
                flag,
            ])
        ladder_by_slot[slot] = l_rows

    newest_slots = sorted(ladder_by_slot)[-ladder_bars:] if ladder_bars > 0 else []
    latest_ladder: list[list[Any]] = []
    for s in newest_slots:
        latest_ladder.extend(ladder_by_slot[s])

    return {
        "expected_bars": len(slots),
        "complete_bars": len(bar_rows),
        "valid_trades": valid_trades,
        "bin_width_usd": bin_width,
        "bars": bar_rows,
        "stacked_imbalances": stacked_rows,
        "latest_ladder": latest_ladder,
    }


def publish_footprint(
    put: Any,
    trades: list[dict[str, Any]] | None,
    start_s: int,
    end_s: int,
    *,
    pages_used: int = 0,
    capped: bool = False,
    fetch_errors: list[str] | None = None,
    bin_width: float = DEFAULT_BIN_WIDTH,
) -> None:
    """Publish neutral closed-5m footprint metrics under structure.binance.footprint.m5.*."""
    scope = "binance_btcusdt_closed_utc"
    errs = list(fetch_errors or [])
    if not trades:
        state = "fetch_error" if errs else "no_trades"
        cov = [max(0, (end_s - start_s) // STEP), 0, 0, pages_used, bin_width, start_s, end_s, state]
        put("structure", DETAIL + "coverage", cov, "rows", "aggTrades.m5.coverage", "DERIVED", float(end_s), "closed_5m",
            scope=scope, notes=["expected_bars, complete_bars, trades_count, pages_used, bin_width_usd, start_utc_ts, end_utc_ts, result"])
        for suffix in ("bars", "stacked_imbalances", "latest_ladder"):
            put("structure", DETAIL + suffix, None, "rows", f"derived:aggTrades.m5.{suffix}", "DERIVED", float(end_s), "closed_5m",
                scope=scope, missing_reason=state, notes=["Optional closed-5m aggTrades footprint."])
        return

    fp = build_footprint_m5(trades, start_s, end_s, bin_width=bin_width)
    if errs:
        state = "partial_error"
    elif capped:
        state = "partial_capped"
    elif fp["complete_bars"] == fp["expected_bars"]:
        state = "complete"
    else:
        state = "partial_window"

    cov = [
        fp["expected_bars"],
        fp["complete_bars"],
        fp["valid_trades"],
        pages_used,
        fp["bin_width_usd"],
        start_s,
        end_s,
        state,
    ]
    put("structure", DETAIL + "coverage", cov, "rows", "aggTrades.m5.coverage", "DERIVED", float(end_s), "closed_5m",
        scope=scope, notes=["expected_bars, complete_bars, trades_count, pages_used, bin_width_usd, start_utc_ts, end_utc_ts, result"])
    put("structure", DETAIL + "bars", fp["bars"], "rows", "derived:aggTrades.m5.bars", "DERIVED", float(end_s), "closed_5m",
        scope=scope, notes=["open_ts, close_ts, o, h, l, c, total_btc, bid_exec_btc, ask_exec_btc, delta_btc, delta_pct, bpoc_usd, bpoc_btc, bpoc_rel_pos, ask_imb_cnt, bid_imb_cnt, max_ask_stack, max_bid_stack, top_bid_btc, bot_ask_btc"])
    put("structure", DETAIL + "stacked_imbalances", fp["stacked_imbalances"], "rows", "derived:aggTrades.m5.stacked_imbalances", "DERIVED", float(end_s), "closed_5m",
        scope=scope, notes=["bar_open_ts, side(ask_dominant|bid_dominant), lo_usd, hi_usd, stack_len, total_btc; >=3:1 diagonal across >=3 bins; [] means none found"])
    put("structure", DETAIL + "latest_ladder", fp["latest_ladder"], "rows", "derived:aggTrades.m5.latest_ladder", "DERIVED", float(end_s), "closed_5m",
        scope=scope, notes=["bar_open_ts, bin_lo, bin_hi, bid_exec_btc, ask_exec_btc, delta_btc, imb_flag; newest 2 closed 5m bars"])
