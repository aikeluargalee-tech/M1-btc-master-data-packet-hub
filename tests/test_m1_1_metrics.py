"""Tests for M1.1 fast neutral metrics (volatility, spread, flow, USDT peg) and zero footprint."""

from __future__ import annotations

from test_collectors import _build

from btc_packet_hub.neutrality import scan_packet_neutrality


def test_m1_1_metrics_neutrality_and_no_footprint(primary_bundle: dict) -> None:
    pkt = _build(primary_bundle)
    assert scan_packet_neutrality(pkt) == []

    st = pkt["sections"]["structure"]
    sf = pkt["sections"]["spot_flow"]

    # Confirm M1 stays strictly free of footprint metrics (owned by M2)
    assert not any("footprint" in k.lower() for k in pkt["metrics_index"])

    for key in (
        "structure.binance.h4_atr14_pct",
        "structure.binance.h4_atr14_pctl_120b",
        "structure.binance.m15_atr14_usd",
    ):
        assert key in st, f"Missing {key}"
        assert st[key]["status"] == "OK", f"{key} status={st[key]['status']}"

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
