"""Offline unit tests covering all 7 Option A factual metric upgrades in M1."""

from __future__ import annotations

import copy
import datetime as dt
import math
import time
from typing import Any

from conftest import NOW_TS

from btc_packet_hub.indicators import compute_deribit_gex
from btc_packet_hub.neutrality import scan_packet_neutrality
from btc_packet_hub.normalize import build_master_packet, load_contract


def _build_from_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    onm = dict(bundle["onchain_macro"])
    for fk in ("fred_dfii10", "fred_walcl", "fred_tga", "fred_rrp", "fred_hy", "fred_t10y2y", "fred_unrate"):
        if isinstance(onm.get(fk), str):
            onm[fk] = onm[fk].encode("utf-8")
    news_raw = {k: v.encode("utf-8") if isinstance(v, str) else None for k, v in bundle["news_rss"].items()}
    return build_master_packet(
        binance_raw=bundle["binance_spot"],
        spot_venues_raw=bundle["spot_venues"],
        okx_raw=bundle["okx_market"],
        deribit_raw=bundle["deribit_options"],
        network_raw=bundle["bitcoin_network"],
        onchain_macro_raw=onm,
        news_raw=news_raw,
        now_ts=NOW_TS,
    )


def _yahoo_chart(start_day_ts: int, closes: list[float], vols: list[float] | None = None) -> dict[str, Any]:
    ts = [start_day_ts + i * 86400 for i in range(len(closes))]
    v = vols if vols is not None else [1000.0] * len(closes)
    return {"chart": {"result": [{"timestamp": ts, "indicators": {"quote": [{"close": closes, "volume": v}]}}]}}


def test_gap1_and_gap4_fx_adj_premium_and_synthetic_usdt_rail(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    b["binance_spot"]["usdc_usdt"] = {"price": "1.0200"}
    b["spot_venues"]["cb_usdt"] = {"price": "0.9800"}
    b["spot_venues"]["kr_usdt"] = {"result": {"USDTZUSD": {"c": ["0.9800", "1.0"]}}}
    b["spot_venues"]["kr_usdc"] = {"result": {"USDCUSD": {"c": ["1.0000", "1.0"]}}}

    pkt = _build_from_bundle(b)
    sf = pkt["sections"]["spot_flow"]
    assert sf["spot_flow.coinbase_vs_binance.premium_fx_adj_bps"]["status"] == "OK"
    assert sf["spot_flow.kraken.usdc_usd_price"]["value"] == 1.0
    # Synthetic USDT/USD = 1.0000 / 1.0200 = 0.980392 -> -196.08 bps -> DEPEG_WARNING
    assert sf["spot_flow.stable_peg.usdt_synth_price"]["value"] == round(1.0 / 1.02, 6)
    assert sf["spot_flow.stable_peg.usdt_synth_dev_bps"]["value"] < -190.0
    assert sf["spot_flow.stable_peg.rail_dispersion_bps"]["value"] >= 0.0
    assert sf["spot_flow.stable_peg.usdt_status"]["value"] == "DEPEG_WARNING"
    assert scan_packet_neutrality(pkt) == []


def test_gap2_deribit_net_gex_and_gamma_flip() -> None:
    ref_ts = NOW_TS
    exp_s = "31DEC26"

    def _exp_ts(s: str) -> int | None:
        return int(NOW_TS + 30 * 86400) if s == exp_s else None

    rows = [
        {"instrument_name": f"BTC-{exp_s}-60000-C", "open_interest": 100.0, "mark_iv": 55.0},
        {"instrument_name": f"BTC-{exp_s}-40000-P", "open_interest": 100.0, "mark_iv": 55.0},
    ]
    res = compute_deribit_gex(rows, 50000.0, ref_ts, _exp_ts)
    assert res is not None
    assert res["contracts_used"] == 2
    assert res["call_gex_usd_per_1pct"] > 0.0
    assert res["put_gex_usd_per_1pct"] < 0.0
    assert res["gamma_flip_usd"] is not None
    assert 40000.0 <= res["gamma_flip_usd"] <= 60000.0


def test_gap3_okx_7d_oi_and_funding_metrics(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    end4 = int(NOW_TS) // 14400 * 14400
    oi_rows = []
    # 44 closed 4H slots ending at end4 - 14400
    for i in range(44):
        t = end4 - (i + 1) * 14400
        btc_val = 10000.0 + (44 - i) * 10.0  # rising +420 BTC over 42 intervals (7d)
        oi_rows.append([str(t * 1000), "0", str(btc_val), str(btc_val * 50000.0)])
    b["okx_market"]["oi_4h"] = {"data": oi_rows}
    b["okx_market"]["funding"]["data"][0]["nextFundingRate"] = "0.00012"
    last_fr_ms = int(NOW_TS) // 28800 * 28800000
    b["okx_market"]["funding_hist"] = {
        "data": [
            {"fundingTime": str(last_fr_ms - i * 28800000), "realizedRate": f"{0.0001 * (i + 1):.6f}"}
            for i in range(4)
        ]
    }

    pkt = _build_from_bundle(b)
    dv = pkt["sections"]["derivs"]
    assert dv["derivs.okx.oi_7d_delta_btc"]["value"] == 420.0
    assert dv["derivs.okx.oi_7d_delta_pct"]["status"] == "OK"
    assert dv["derivs.okx.funding_8h_next_pct"]["value"] == 0.012
    assert dv["derivs.okx.funding_8h_settled_last_pct"]["status"] == "OK"
    assert dv["derivs.okx.funding_8h_settled_avg3_pct"]["status"] == "OK"
    assert scan_packet_neutrality(pkt) == []


def test_gap5_and_gap7_m4_velocity_equities_and_etf_proxy(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    day_now = (int(NOW_TS) // 86400) * 86400
    # 95 days of DeFiLlama stablecoins rising from 100B to 109.5B
    b["onchain_macro"]["stablecoins"] = [
        {"date": day_now - (94 - i) * 86400, "totalCirculatingUSD": {"peggedUSD": 100e9 + i * 0.1e9}}
        for i in range(95)
    ]
    # FRED HY OAS (45 days), T10Y2Y, UNRATE (15 months)
    hy_lines = ["observation_date,BAMLH0A0HYM2"]
    for i in range(45):
        d_s = dt.datetime.fromtimestamp(day_now - (44 - i) * 86400, tz=dt.timezone.utc).strftime("%Y-%m-%d")
        hy_lines.append(f"{d_s},{3.0 + i * 0.02:.2f}")
    b["onchain_macro"]["fred_hy"] = "\n".join(hy_lines)
    d_cur = dt.datetime.fromtimestamp(day_now, tz=dt.timezone.utc).strftime("%Y-%m-%d")
    b["onchain_macro"]["fred_t10y2y"] = f"observation_date,T10Y2Y\n{d_cur},0.42"
    now_dt = dt.datetime.fromtimestamp(NOW_TS, tz=dt.timezone.utc).date()
    ur_lines = ["observation_date,UNRATE"]
    for back in range(14, -1, -1):
        tot_m = now_dt.year * 12 + (now_dt.month - 1) - back
        y, mo = divmod(tot_m, 12)
        ur_lines.append(f"{y}-{mo + 1:02d}-01,{4.0 + (0.05 if back <= 4 else 0.0):.2f}")
    b["onchain_macro"]["fred_unrate"] = "\n".join(ur_lines)

    # Yahoo equity series aligned with BTC daily bars
    start_ts = day_now - 49 * 86400
    closes_up = [100.0 + i * 0.5 + math.sin(i) for i in range(50)]
    closes_dn = [120.0 - i * 0.4 for i in range(50)]
    vols_etf = [1000.0 if i % 2 == 0 else 500.0 for i in range(50)]
    for tk in ("yf_ndx", "yf_qqq", "yf_qqqe", "yf_rsp", "yf_nvda", "yf_crwv", "yf_orcl", "yf_nbis"):
        b["onchain_macro"][tk] = _yahoo_chart(start_ts, closes_dn)
    b["onchain_macro"]["yf_mstr"] = _yahoo_chart(start_ts, closes_dn)
    b["onchain_macro"]["yf_ibit"] = _yahoo_chart(start_ts, closes_up, vols_etf)
    b["onchain_macro"]["yf_fbtc"] = _yahoo_chart(start_ts, closes_dn, vols_etf)

    pkt = _build_from_bundle(b)
    fl = pkt["sections"]["flows"]
    mc = pkt["sections"]["macro"]
    assert fl["flows.defillama.stablecoin_change_90d_pct"]["value"] > 0.0
    assert fl["flows.yahoo_proxy.ibit_chg_20d_pct"]["status"] == "OK"
    assert fl["flows.yahoo_proxy.fbtc_chg_20d_pct"]["status"] == "OK"
    assert fl["flows.yahoo_proxy.etf_proxy_up_down_vol_ratio_20d"]["status"] == "OK"
    assert mc["macro.fred.hy_oas_chg_14d_pp"]["value"] > 0.0
    assert mc["macro.fred.hy_oas_chg_30d_pp"]["value"] > 0.0
    assert mc["macro.fred.yield_curve_10y2y_pct"]["value"] == 0.42
    assert mc["macro.fred.unrate_pct"]["status"] == "OK"
    assert mc["macro.yahoo.ndx"]["status"] == "OK"
    assert mc["macro.yahoo.ndx_dd_52w_pct"]["value"] < 0.0
    assert mc["macro.yahoo.qqqe_dd_52w_pct"]["status"] == "OK"
    assert mc["macro.yahoo.rsp_dd_52w_pct"]["status"] == "OK"
    assert mc["macro.yahoo.ai_infra_avg_dd_52w_pct"]["status"] == "OK"
    assert mc["macro.yahoo.mstr_dd_52w_pct"]["status"] == "OK"
    assert scan_packet_neutrality(pkt) == []


def test_gap6_expanded_rss_contract_has_15_feeds() -> None:
    cfg = load_contract()
    feeds = cfg["rss_feeds"]
    sids = {f["source_id"] for f in feeds}
    assert len(feeds) == 15
    for req in (
        "fed_press", "fed_monetary_policy", "sec_press",
        "cftc_press_releases", "doj_press", "bitcoin_core", "bitcoin_optech",
        "nist_news", "coinbase_status", "kraken_status",
        "cloudflare_status", "aws_health_status", "gcp_status", "coindesk_rss", "theblock_all",
    ):
        assert req in sids
    assert cfg["news_recent_limit"] == 40


def test_audit_fix1_no_zero_crossing_gex_does_not_degrade_deribit(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    idx_px = float(b["deribit_options"]["perp"]["result"]["index_price"])
    exp_s = dt.datetime.fromtimestamp(NOW_TS + 30 * 86400, tz=dt.timezone.utc).strftime("%d%b%y").upper()
    c_strike = int(round(idx_px, -3))
    p_strike = int(round(idx_px * 0.5, -3))
    b["deribit_options"]["options"] = {
        "result": [
            {"instrument_name": f"BTC-{exp_s}-{c_strike}-C", "open_interest": 5000.0, "mark_iv": 55.0},
            {"instrument_name": f"BTC-{exp_s}-{p_strike}-P", "open_interest": 0.1, "mark_iv": 55.0},
        ]
    }
    pkt = _build_from_bundle(b)
    dv = pkt["sections"]["derivs"]
    assert dv["derivs.deribit.opt_gamma_flip_usd"]["status"] == "MISSING"
    assert dv["derivs.deribit.opt_gamma_flip_usd"]["reason"] == "no_zero_crossing_in_spot_grid"
    assert dv["derivs.deribit.opt_gamma_flip_dist_pct"]["status"] == "MISSING"
    assert dv["derivs.deribit.opt_gamma_flip_dist_pct"]["reason"] == "no_zero_crossing_in_spot_grid"
    assert "derivs.deribit.opt_gamma_flip_usd:MISSING" not in pkt["gaps"]
    assert "derivs.deribit.opt_gamma_flip_dist_pct:MISSING" not in pkt["gaps"]
    # Only the fixture's short DVOL history (pre-existing) may remain as a gap.
    assert [g for g in pkt["gaps"] if g.startswith("derivs.deribit.")] == ["derivs.deribit.opt_dvol_pctl_1y:MISSING"]
    assert scan_packet_neutrality(pkt) == []


def test_audit_fix2_offline_fetch_and_build_handles_fred_strings(primary_bundle: dict[str, Any], tmp_path) -> None:
    import json
    from btc_packet_hub.normalize import fetch_and_build

    b = copy.deepcopy(primary_bundle)
    day_now = (int(NOW_TS) // 86400) * 86400
    d_cur = dt.datetime.fromtimestamp(day_now, tz=dt.timezone.utc).strftime("%Y-%m-%d")
    b["onchain_macro"]["fred_t10y2y"] = f"observation_date,T10Y2Y\n{d_cur},0.31"
    now_dt = dt.datetime.fromtimestamp(NOW_TS, tz=dt.timezone.utc).date()
    ur_lines = ["observation_date,UNRATE"]
    for back in range(14, -1, -1):
        tot_m = now_dt.year * 12 + (now_dt.month - 1) - back
        y, mo = divmod(tot_m, 12)
        ur_lines.append(f"{y}-{mo + 1:02d}-01,4.10")
    b["onchain_macro"]["fred_unrate"] = "\n".join(ur_lines)
    (tmp_path / "primary_bundle.json").write_text(json.dumps(b), encoding="utf-8")

    pkt = fetch_and_build(offline_dir=tmp_path, now_ts=NOW_TS)
    assert pkt["spokes"]["onchain_macro"]["status"] == "OK"
    assert pkt["sections"]["macro"]["macro.fred.yield_curve_10y2y_pct"]["value"] == 0.31
    assert pkt["sections"]["macro"]["macro.fred.unrate_pct"]["value"] == 4.1


def test_audit_fix3_corrupted_usdc_usdt_blocked_from_synth_rail(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    b["binance_spot"]["usdc_usdt"] = {"price": "0.001"}
    b["spot_venues"]["cb_usdt"] = {"price": "1.0000"}
    b["spot_venues"]["kr_usdt"] = {"result": {"USDTZUSD": {"c": ["1.0000", "1.0"]}}}
    b["spot_venues"]["kr_usdc"] = {"result": {"USDCUSD": {"c": ["1.0000", "1.0"]}}}

    pkt = _build_from_bundle(b)
    sf = pkt["sections"]["spot_flow"]
    assert sf["spot_flow.binance.usdc_usdt_price"]["status"] in ("MISSING", "CONFLICT")
    assert sf["spot_flow.binance.usdc_usdt_price"]["value"] is None or sf["spot_flow.binance.usdc_usdt_price"]["status"] == "CONFLICT"
    assert sf["spot_flow.stable_peg.usdt_synth_price"]["value"] is None
    assert sf["spot_flow.stable_peg.usdt_synth_price"]["status"] == "MISSING"
    assert sf["spot_flow.stable_peg.usdt_status"]["value"] == "OK"


def test_audit_fix_funding_next_requires_verified_8h_interval(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    fr0 = b["okx_market"]["funding"]["data"][0]
    fr0["nextFundingRate"] = "0.00012"
    fr0["nextFundingTime"] = str(int(fr0["fundingTime"]) + 4 * 3600 * 1000)

    pkt = _build_from_bundle(b)
    dv = pkt["sections"]["derivs"]
    assert dv["derivs.okx.funding_8h_pct"]["status"] == "MISSING"
    assert "derivs.okx.funding_8h_next_pct" not in dv


def test_audit_fix4_etf_proxy_uses_usd_dollar_volume(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    day_now = (int(NOW_TS) // 86400) * 86400
    start_ts = day_now - 20 * 86400
    ibit_closes = [100.0 + i for i in range(21)]
    fbtc_closes = [40.0 - i for i in range(21)]
    b["onchain_macro"]["yf_ibit"] = _yahoo_chart(start_ts, ibit_closes, [10.0] * 21)
    b["onchain_macro"]["yf_fbtc"] = _yahoo_chart(start_ts, fbtc_closes, [20.0] * 21)

    pkt = _build_from_bundle(b)
    env = pkt["sections"]["flows"]["flows.yahoo_proxy.etf_proxy_up_down_vol_ratio_20d"]
    expected_up = sum((100.0 + i) * 10.0 for i in range(1, 21))
    expected_dn = sum((40.0 - i) * 20.0 for i in range(1, 21))
    assert env["status"] == "OK"
    assert env["value"] == round(expected_up / expected_dn, 3)
    assert scan_packet_neutrality(pkt) == []


def test_audit_fix5_matched_session_as_of_dates(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    # Find last closed Binance daily open_ts
    closed_days = [int(k[0]) // 1000 for k in b["binance_spot"]["k1d"] if int(k[0]) // 1000 + 86400 <= NOW_TS]
    last_matched_ts = max(closed_days)
    start_ts = last_matched_ts - 49 * 86400
    # Add an extra unmatched future-relative day (still <= now) after last closed BTC 1d bar
    closes = [100.0 + i * 0.5 + math.sin(i) for i in range(51)]
    b["onchain_macro"]["yf_qqq"] = _yahoo_chart(start_ts, closes)
    b["onchain_macro"]["yf_mstr"] = _yahoo_chart(start_ts, closes)

    pkt = _build_from_bundle(b)
    mc = pkt["sections"]["macro"]
    want_utc = dt.datetime.fromtimestamp(last_matched_ts, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert mc["macro.yahoo.btc_qqq_corr_30d"]["status"] == "OK"
    assert mc["macro.yahoo.btc_qqq_corr_30d"]["as_of_utc"] == want_utc
    assert mc["macro.yahoo.mstr_vs_btc_30d_pp"]["status"] == "OK"
    assert mc["macro.yahoo.mstr_vs_btc_30d_pp"]["as_of_utc"] == want_utc
    assert scan_packet_neutrality(pkt) == []


def test_audit_fix6_viewer_copy_packet_includes_option_a_keys() -> None:
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")
    for key in (
        "spot_flow.coinbase_vs_binance.premium_fx_adj_bps",
        "spot_flow.stable_peg.usdt_synth_price",
        "spot_flow.stable_peg.rail_dispersion_bps",
        "derivs.okx.oi_7d_delta_btc",
        "derivs.okx.funding_8h_settled_last_pct",
        "derivs.deribit.opt_net_gex_usd_per_1pct",
        "derivs.deribit.opt_gamma_flip_usd",
    ):
        assert f'"{key}"' in html, f"Missing {key} in index.html formatAiDataPacket"


def test_p08_macro_tickers_nq_usdjpy_wti_oil(primary_bundle: dict[str, Any]) -> None:
    b = copy.deepcopy(primary_bundle)
    day_now = (int(NOW_TS) // 86400) * 86400
    start_ts = day_now - 9 * 86400
    b["onchain_macro"]["yf_nqf"] = _yahoo_chart(start_ts, [27000.0 + i * 50.0 for i in range(10)])
    b["onchain_macro"]["yf_jpy"] = _yahoo_chart(start_ts, [160.0 + i * 0.2 for i in range(10)])
    b["onchain_macro"]["yf_cl"] = _yahoo_chart(start_ts, [78.0 + i * 0.3 for i in range(10)])

    pkt = _build_from_bundle(b)
    mc = pkt["sections"]["macro"]
    assert mc["macro.yahoo.nq_fut"]["value"] == 27450.0
    assert mc["macro.yahoo.nq_fut_chg_5d_pct"]["status"] == "OK"
    assert mc["macro.yahoo.usdjpy"]["value"] == 161.8
    assert mc["macro.yahoo.usdjpy_chg_5d_pct"]["status"] == "OK"
    assert mc["macro.yahoo.wti_oil_usd"]["value"] == 80.7
    assert mc["macro.yahoo.wti_oil_usd_chg_5d_pct"]["status"] == "OK"
    assert scan_packet_neutrality(pkt) == []

    # Omitting optional keys in raw_override must stay clean (backward compatible)
    pkt_base = _build_from_bundle(primary_bundle)
    assert "macro.yahoo.nq_fut" not in pkt_base["sections"]["macro"]
