"""Tests for M1.1 closed UTC 5m Spot Footprint and neutral high-reuse metrics."""

from __future__ import annotations

from test_collectors import _build

from btc_packet_hub.footprint import build_footprint_m5, publish_footprint
from btc_packet_hub.neutrality import scan_packet_neutrality


def test_footprint_windowing_dedup_stacks_and_ladder() -> None:
    start_s = 1_797_946_200  # divisible by 300
    end_s = start_s + 600    # 2 closed 5m bars: [start_s, start_s+300) and [start_s+300, end_s)

    trades = [
        # Bar 0 (low activity)
        {"a": 1, "T": (start_s + 10) * 1000, "p": "50000.0", "q": "1.0", "m": True},
        {"a": 1, "T": (start_s + 10) * 1000, "p": "50000.0", "q": "99.0", "m": True},  # duplicate ID ignored
        {"a": 2, "T": (start_s + 20) * 1000, "p": "50010.0", "q": "0.5", "m": False},
        # Bar 1: strong ask_dominant diagonal stack across bins 50010, 50020, 50030
        {"a": 10, "T": (start_s + 310) * 1000, "p": "50000.0", "q": "0.10", "m": True},
        {"a": 11, "T": (start_s + 320) * 1000, "p": "50010.0", "q": "1.50", "m": False},
        {"a": 12, "T": (start_s + 325) * 1000, "p": "50010.0", "q": "0.10", "m": True},
        {"a": 13, "T": (start_s + 330) * 1000, "p": "50020.0", "q": "2.00", "m": False},
        {"a": 14, "T": (start_s + 335) * 1000, "p": "50020.0", "q": "0.10", "m": True},
        {"a": 15, "T": (start_s + 340) * 1000, "p": "50030.0", "q": "3.00", "m": False},
        # Forming bar trade at exact end_s MUST be discarded
        {"a": 99, "T": end_s * 1000, "p": "99999.0", "q": "500.0", "m": False},
    ]

    fp = build_footprint_m5(trades, start_s, end_s, bin_width=10.0, imb_ratio=3.0, imb_min_btc=0.25, stack_min=3, ladder_bars=1)
    assert fp["expected_bars"] == 2
    assert fp["complete_bars"] == 2
    assert fp["valid_trades"] == 8  # duplicate id=1 and forming id=99 excluded

    bar0, bar1 = fp["bars"]
    assert bar0[7] == 1.0 and bar0[8] == 0.5  # bid_exec_btc=1.0, ask_exec_btc=0.5
    assert bar0[9] == -0.5  # delta_btc = ask - bid
    assert bar1[11] == 50035.0  # bPOC midpoint of 50030-50040 bin (3.00 BTC)
    assert 0.0 <= bar1[13] <= 1.0  # bpoc_rel_pos bounded
    assert bar1[16] >= 3  # max_ask_stack >= 3

    ask_stacks = [s for s in fp["stacked_imbalances"] if s[1] == "ask_dominant"]
    assert len(ask_stacks) >= 1
    assert ask_stacks[0][4] >= 3

    # ladder_bars=1 -> only newest bar (bar1) included in latest_ladder
    assert all(row[0] == start_s + 300 for row in fp["latest_ladder"])


def test_footprint_partial_capped_state() -> None:
    emitted: dict[str, dict] = {}

    def put(sec, key, val, unit, src, epi, ts, cad, **kw):
        emitted[key] = {"value": val, "unit": unit, "source": src, "status": "OK" if val is not None else "MISSING", **kw}

    start_s = 1_797_946_200
    end_s = start_s + 300
    sample = [{"a": 1, "T": (start_s + 1) * 1000, "p": "50000.0", "q": "1.0", "m": True}]
    publish_footprint(put, sample, start_s, end_s, pages_used=35, capped=True)
    cov = emitted["structure.binance.footprint.m5.coverage"]["value"]
    assert cov[7] == "partial_capped"


def test_m1_1_metrics_and_neutrality(primary_bundle: dict) -> None:
    pkt = _build(primary_bundle)
    assert scan_packet_neutrality(pkt) == []

    st = pkt["sections"]["structure"]
    sf = pkt["sections"]["spot_flow"]

    for key in (
        "structure.binance.h4_atr14_pct",
        "structure.binance.h4_atr14_pctl_120b",
        "structure.binance.m15_atr14_usd",
        "structure.binance.footprint.m5.coverage",
        "structure.binance.footprint.m5.bars",
        "structure.binance.footprint.m5.stacked_imbalances",
        "structure.binance.footprint.m5.latest_ladder",
    ):
        assert key in st, f"Missing {key}"
        assert st[key]["status"] == "OK", f"{key} status={st[key]['status']}"

    assert st["structure.binance.footprint.m5.coverage"]["value"][7] == "complete"
    assert len(st["structure.binance.footprint.m5.bars"]["value"]) == 6
    assert len(st["structure.binance.footprint.m5.stacked_imbalances"]["value"]) >= 1

    for key in (
        "spot_flow.binance.best_bid_usd",
        "spot_flow.binance.best_ask_usd",
        "spot_flow.binance.spread_usd",
        "spot_flow.binance.spread_bps",
        "spot_flow.binance.m15_delta_zscore_20b",
        "spot_flow.binance.m15_body_to_atr_ratio",
        "spot_flow.binance.usdc_usdt_price",
        "spot_flow.binance.usdt_peg_deviation_bps",
    ):
        assert key in sf, f"Missing {key}"
        assert sf[key]["status"] == "OK", f"{key} status={sf[key]['status']}"

    assert sf["spot_flow.binance.spread_usd"]["value"] == 20.0
    assert sf["spot_flow.binance.usdc_usdt_price"]["value"] == 1.0002
    assert sf["spot_flow.binance.usdt_peg_deviation_bps"]["value"] == 2.0
