"""Deterministic unit tests for CryptoKeyhole BTC Spot ETF collector and enhanced keyhole bundle."""

from __future__ import annotations

import json
from pathlib import Path

from btc_packet_hub import keyhole as ck, normalize
from btc_packet_hub.cli import validate_packet
from btc_packet_hub.collectors import etf
from btc_packet_hub.neutrality import scan_packet_neutrality

T = 1798081200  # 2026-12-24 03:00:00 UTC
DAY0 = 1797724800  # 2026-12-20 00:00:00 UTC
S = dict(p=47523, u=9518035, s="S", d=.86)
L = dict(p=46364, u=3925004, s="L", d=-1.59)


def _etf_bundle() -> dict:
    # 22 UTC days with 2 weekend nulls -> 20 trading days
    vals: list[float | None] = [100.0] * 14 + [None, None] + [-50.0, -25.0, 10.0, 20.0, 30.0, 40.0]
    return {
        "latest": {
            "asset": "BTC",
            "day": "2026-12-23",
            "total": 949022.98459,
            "netFlow": 1240.81357,
            "netFlowDay": "2026-12-23",
            "openDay": {
                "day": "2026-12-24",
                "netFlow": 5725.567,
                "netFlowUsd": 282081507.985,
                "reported": 6,
                "funds": 7,
            },
            "rows": [
                {"ticker": f"ETF{i}", "holdings": 1000.0 * (10 - i), "flow": 10.0 * i, "asOf": "2026-12-23"}
                for i in range(10)
            ],
        },
        "flows_usd": {
            "a": "BTC",
            "unit": "USD",
            "t0": DAY0 - 17 * 86400,
            "v": vals,
        },
        "funds": {
            "funds": [
                {"ticker": "IBIT", "netAssets": 33835833561.13, "netAssetsDay": "2026-12-24"},
                {"ticker": "FBTC", "netAssets": 10000000000.00, "netAssetsDay": "2026-12-23"},
            ]
        },
    }


def _heatmap_html(*, ev=None) -> str:
    j = dict(
        coin="BTC",
        range="24h",
        t=T,
        price=47116,
        near=[S, L],
        far=[],
        big=dict(S=[S], L=[L]),
        tot=dict(S=S["u"], L=L["u"]),
    )
    j["from"] = T - 86400
    if ev is not None:
        j["ev"] = ev
    return '<ct-updated>24 Dec 2026, 03:00 UTC</ct-updated><script class="lq-scene">' + json.dumps(j) + "</script>"


def _levels_json(asset="BTC") -> str:
    return json.dumps({
        "asOf": T,
        "assets": [{
            "asset": asset,
            "accuracy": {
                "trailing30d": {
                    "realisedUsd60": 1145448859,
                    "estimateUsd60": 872383655,
                    "calibrated60": 1.214348,
                    "calibrated15": 1.139501,
                    "coverage60": 0.924858,
                    "windows60": 719,
                }
            },
        }],
    })


def test_etf_collector_metrics_and_attribution() -> None:
    cfg = normalize.load_contract()
    res = etf.collect_cryptokeyhole_etf(T + 60, cfg, raw_override=_etf_bundle())
    assert res["flows.cryptokeyhole.btc_etf_total_holdings_btc"]["status"] == "OK"
    assert res["flows.cryptokeyhole.btc_etf_total_holdings_btc"]["value"] == 949022.9846
    assert res["flows.cryptokeyhole.btc_etf_total_aum_usd"]["value"] == 43835833561.13
    assert res["flows.cryptokeyhole.btc_etf_net_flow_1d_btc"]["value"] == 1240.8136
    assert res["flows.cryptokeyhole.btc_etf_net_flow_1d_usd"]["value"] == 40.0
    assert res["flows.cryptokeyhole.btc_etf_net_flow_5d_usd"]["value"] == 75.0  # -25+10+20+30+40
    assert res["flows.cryptokeyhole.btc_etf_net_flow_20d_usd"]["value"] == 1425.0  # 1400 - 75 + 100
    assert res["flows.cryptokeyhole.btc_etf_net_flow_cum_usd"]["value"] == 1425.0
    assert res["flows.cryptokeyhole.btc_etf_flow_streak_days"]["value"] == 4  # 10,20,30,40
    assert res["flows.cryptokeyhole.btc_etf_open_day_provisional"]["epistemic_class"] == "ESTIMATED"
    assert res["flows.cryptokeyhole.btc_etf_open_day_provisional"]["value"][0] == "2026-12-24"
    top = res["flows.cryptokeyhole.btc_etf_top_funds"]["value"]
    assert len(top) == 8 and top[0][0] == "ETF0"
    assert any("CC BY 4.0" in n for n in res["flows.cryptokeyhole.btc_etf_total_holdings_btc"]["notes"])


def test_etf_collector_negative_streak_and_fail_closed() -> None:
    cfg = normalize.load_contract()
    offline = etf.collect_cryptokeyhole_etf(T + 60, cfg, raw_override={})
    for m in offline.values():
        assert m["status"] == "MISSING" and m["value"] is None

    bad = _etf_bundle()
    bad["latest"]["asset"] = "ETH"
    bad["funds"]["funds"][0]["netAssets"] = -1.0
    bad["flows_usd"]["v"] = [10.0, -5.0, -2.0]
    res = etf.collect_cryptokeyhole_etf(T + 60, cfg, raw_override=bad)
    assert res["flows.cryptokeyhole.btc_etf_total_holdings_btc"]["status"] == "CONFLICT"
    assert res["flows.cryptokeyhole.btc_etf_total_holdings_btc"]["value"] is None
    assert res["flows.cryptokeyhole.btc_etf_total_aum_usd"]["status"] == "CONFLICT"
    assert res["flows.cryptokeyhole.btc_etf_flow_streak_days"]["value"] == -2


def test_keyhole_bundle_summary_accuracy_and_fail_closed() -> None:
    ev = [
        [T - 300, 47000.0, "L", 100000.0],
        [T - 120, 47200.0, "S", 250000.0],
    ]
    bundle = ck.collect_bundle(
        reader=lambda: _heatmap_html(ev=ev),
        levels_reader=lambda: _levels_json("BTC"),
        clock=lambda: T + 60,
    )
    assert bundle[ck.KEY]["status"] == "OK"
    sm = bundle[ck.SUMMARY_KEY]
    assert sm["status"] == "OK"
    assert sm["value"]["tot_short_usd"] == float(S["u"])
    assert sm["value"]["tot_long_usd"] == float(L["u"])
    assert sm["value"]["nearest_short"][0] == S["p"]
    assert sm["value"]["largest_long"][0] == L["p"]
    assert sm["value"]["reported_events_24h"] == {
        "count": 2,
        "long_usd": 100000.0,
        "short_usd": 250000.0,
        "total_usd": 350000.0,
    }
    assert sm["value"]["timeframe_scope"] == "current_oi_identical_across_24h_3d_7d_30d"

    acc = bundle[ck.ACCURACY_KEY]
    assert acc["status"] == "OK"
    assert acc["value"]["windows60"] == 719
    assert acc["value"]["calibrated60"] == 1.214348

    # Invalid/stale model must NOT leak summary values
    bad = ck.collect_bundle(
        reader=lambda: "not-a-heatmap",
        levels_reader=lambda: _levels_json("ETH"),
        clock=lambda: T + 60,
    )
    assert bad[ck.KEY]["status"] == "CONFLICT" and bad[ck.KEY]["value"] is None
    assert bad[ck.SUMMARY_KEY]["status"] == "CONFLICT" and bad[ck.SUMMARY_KEY]["value"] is None
    assert bad[ck.ACCURACY_KEY]["status"] == "CONFLICT" and bad[ck.ACCURACY_KEY]["value"] is None

    stale = ck.collect_bundle(
        reader=lambda: _heatmap_html(ev=ev),
        levels_reader=lambda: _levels_json("BTC"),
        clock=lambda: T + 901,
    )
    assert stale[ck.KEY]["status"] == "STALE" and stale[ck.KEY]["value"] is None
    assert stale[ck.SUMMARY_KEY]["status"] == "STALE" and stale[ck.SUMMARY_KEY]["value"] is None


def test_integration_schema_neutrality_and_optional_gap_exemption() -> None:
    cfg = normalize.load_contract()
    raw_bundle = json.loads(Path("tests/fixtures/primary_bundle.json").read_text(encoding="utf-8"))
    pkt = normalize.build_master_packet(
        model_reader=lambda: ck.collect_bundle(
            reader=lambda: "corrupt",
            levels_reader=lambda: (_ for _ in ()).throw(RuntimeError("offline")),
            clock=lambda: T + 60,
        ),
        etf_reader=lambda: etf.collect_cryptokeyhole_etf(T + 60, cfg, raw_override=_etf_bundle()),
        binance_raw=raw_bundle["binance_spot"],
        spot_venues_raw={},
        okx_raw={},
        deribit_raw={},
        network_raw={},
        onchain_macro_raw={},
        news_raw={},
        now_ts=T + 60,
    )
    assert validate_packet(pkt) == []
    assert scan_packet_neutrality(pkt) == []
    assert not any("cryptokeyhole" in g for g in pkt["gaps"])
    assert pkt["sections"]["derivs"][ck.KEY]["status"] == "CONFLICT"
    assert pkt["sections"]["derivs"][ck.SUMMARY_KEY]["status"] == "CONFLICT"
    assert pkt["sections"]["derivs"][ck.ACCURACY_KEY]["status"] == "MISSING"
    assert pkt["sections"]["flows"]["flows.cryptokeyhole.btc_etf_total_holdings_btc"]["status"] == "OK"
