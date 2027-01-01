"""Direct zero-API-key On-Chain, Flows & Macro collectors:
CoinMetrics Community, DeFiLlama Stablecoins, Alternative.me, Yahoo Finance, optional FRED CSV.
"""

from __future__ import annotations

import csv
import io
import math
from typing import Any

from btc_packet_hub.envelope import count_statuses, make_metric, make_spoke_health
from btc_packet_hub.fetcher import combine_digests, fetch_bytes_with_meta, fetch_json_with_meta
from btc_packet_hub.indicators import KlineBar, pearson_corr, z_score_last
from btc_packet_hub.timefmt import epoch_seconds, num_or_none, parse_iso_utc


def _yahoo_series(raw: Any) -> tuple[list[tuple[int, float]], bool]:
    """Return sorted closed daily/session [(date_utc_ts, close)] and provisional flag."""
    res_list = ((raw or {}).get("chart") or {}).get("result") if isinstance(raw, dict) else None
    if not isinstance(res_list, list) or not res_list or not isinstance(res_list[0], dict):
        return [], False
    res = res_list[0]
    ts_list = res.get("timestamp") or []
    quote_list = (res.get("indicators") or {}).get("quote") or []
    closes = quote_list[0].get("close") if (quote_list and isinstance(quote_list[0], dict)) else []
    pairs: list[tuple[int, float]] = []
    for t, c in zip(ts_list, closes):
        if t is not None and c is not None:
            v = num_or_none(c)
            if v is not None:
                # Normalize Yahoo daily timestamps to 00:00Z UTC date for clean cross-asset alignment.
                day_ts = (int(t) // 86400) * 86400
                pairs.append((day_ts, v))
    dedup: dict[int, float] = {}
    for dts, v in pairs:
        dedup[dts] = v
    ordered = sorted(dedup.items())
    return ordered, False


def _yahoo_ohlcv_series(raw: Any) -> list[tuple[int, float, float]]:
    """Return sorted closed daily/session [(day_utc_ts, close, volume)]."""
    res_list = ((raw or {}).get("chart") or {}).get("result") if isinstance(raw, dict) else None
    if not isinstance(res_list, list) or not res_list or not isinstance(res_list[0], dict):
        return []
    res = res_list[0]
    ts_list = res.get("timestamp") or []
    quote_list = (res.get("indicators") or {}).get("quote") or []
    q0 = quote_list[0] if (quote_list and isinstance(quote_list[0], dict)) else {}
    closes = q0.get("close") or []
    vols = q0.get("volume") or []
    dedup: dict[int, tuple[float, float]] = {}
    for idx, (t, c) in enumerate(zip(ts_list, closes)):
        if t is None or c is None:
            continue
        cv = num_or_none(c)
        if cv is None or cv <= 0.0:
            continue
        vv = num_or_none(vols[idx]) if idx < len(vols) and vols[idx] is not None else 0.0
        day_ts = (int(t) // 86400) * 86400
        dedup[day_ts] = (cv, vv if (vv is not None and vv >= 0.0) else 0.0)
    return [(dts, cv, vv) for dts, (cv, vv) in sorted(dedup.items())]


def _fred_csv_series(raw_bytes: bytes | str | None) -> list[tuple[float, float]]:
    if not raw_bytes:
        return []
    text = raw_bytes if isinstance(raw_bytes, str) else raw_bytes.decode("utf-8", "replace")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or len(header) < 2:
        return []
    out: list[tuple[float, float]] = []
    for row in reader:
        if len(row) < 2 or row[1] in ("", "."):
            continue
        ts = parse_iso_utc(row[0])
        val = num_or_none(row[1])
        if ts is not None and val is not None:
            out.append((ts, val))
    out.sort(key=lambda x: x[0])
    return out


def _fred_csv_last(raw_bytes: bytes | None) -> tuple[float | None, float | None]:
    ser = _fred_csv_series(raw_bytes)
    return ser[-1] if ser else (None, None)


def _fred_inflation_stats(raw_bytes: bytes | None) -> tuple[float | None, float | None, float | None, float | None]:
    """Return (latest_ts, mom_pct, yoy_pct, prior_yoy_pct) from a monthly FRED index CSV."""
    ser = _fred_csv_series(raw_bytes)
    if not ser:
        return None, None, None, None
    ts_c, v_c = ser[-1]
    mom = round(((v_c / ser[-2][1]) - 1.0) * 100.0, 2) if len(ser) >= 2 and ser[-2][1] else None
    yoy = round(((v_c / ser[-13][1]) - 1.0) * 100.0, 2) if len(ser) >= 13 and ser[-13][1] else None
    prior_yoy = round(((ser[-2][1] / ser[-14][1]) - 1.0) * 100.0, 2) if len(ser) >= 14 and ser[-14][1] else None
    return ts_c, mom, yoy, prior_yoy


def collect_onchain_macro(
    now_ts: float,
    cfg: dict[str, Any],
    binance_ctx: dict[str, Any],
    *,
    raw_override: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]]]:
    src_cfg = cfg["sources"]["onchain_macro"]
    max_age_h = float(cfg["spoke_max_age_h"]["onchain_macro"])
    m_ages = cfg["metric_max_age_h"]
    skew_s = float(cfg.get("future_skew_s", 600.0))

    raw: dict[str, Any] = {}
    errors: list[str] = []
    digests: list[str | None] = []

    if raw_override is not None:
        raw = raw_override
    else:
        json_urls = {
            "coinmetrics": "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?assets=btc&metrics=PriceUSD,CapMVRVCur,AdrActCnt,IssTotUSD&frequency=1d&limit_per_asset=35",
            "stablecoins": "https://stablecoins.llama.fi/stablecoincharts/all",
            "fear_greed": "https://api.alternative.me/fng/?limit=2&format=json",
            "yf_dxy": "https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB?range=1mo&interval=1d",
            "yf_tnx": "https://query1.finance.yahoo.com/v8/finance/chart/%5ETNX?range=1mo&interval=1d",
            "yf_vix": "https://query1.finance.yahoo.com/v8/finance/chart/%5EVIX?range=1mo&interval=1d",
            "yf_spx": "https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=6mo&interval=1d",
            "yf_gold": "https://query1.finance.yahoo.com/v8/finance/chart/GC%3DF?range=2y&interval=1d",
            "yf_nqf": "https://query1.finance.yahoo.com/v8/finance/chart/NQ%3DF?range=1mo&interval=1d",
            "yf_jpy": "https://query1.finance.yahoo.com/v8/finance/chart/JPY%3DX?range=1mo&interval=1d",
            "yf_cl": "https://query1.finance.yahoo.com/v8/finance/chart/CL%3DF?range=1mo&interval=1d",
            # Option A #5 & #7 (M4 contagion breadth, correlation, AI infra, MSTR & ETF proxies)
            "yf_ndx": "https://query1.finance.yahoo.com/v8/finance/chart/%5ENDX?range=1y&interval=1d",
            "yf_qqq": "https://query1.finance.yahoo.com/v8/finance/chart/QQQ?range=1y&interval=1d",
            "yf_qqqe": "https://query1.finance.yahoo.com/v8/finance/chart/QQQE?range=1y&interval=1d",
            "yf_rsp": "https://query1.finance.yahoo.com/v8/finance/chart/RSP?range=1y&interval=1d",
            "yf_ibit": "https://query1.finance.yahoo.com/v8/finance/chart/IBIT?range=1y&interval=1d",
            "yf_fbtc": "https://query1.finance.yahoo.com/v8/finance/chart/FBTC?range=1y&interval=1d",
            "yf_mstr": "https://query1.finance.yahoo.com/v8/finance/chart/MSTR?range=1y&interval=1d",
            "yf_nvda": "https://query1.finance.yahoo.com/v8/finance/chart/NVDA?range=1y&interval=1d",
            "yf_crwv": "https://query1.finance.yahoo.com/v8/finance/chart/CRWV?range=1y&interval=1d",
            "yf_orcl": "https://query1.finance.yahoo.com/v8/finance/chart/ORCL?range=1y&interval=1d",
            "yf_nbis": "https://query1.finance.yahoo.com/v8/finance/chart/NBIS?range=1y&interval=1d",
        }
        for k, url in json_urls.items():
            t_out = 8 if k in ("yf_ndx", "yf_qqq", "yf_qqqe", "yf_rsp", "yf_ibit", "yf_fbtc", "yf_mstr", "yf_nvda", "yf_crwv", "yf_orcl", "yf_nbis") else 10
            data, err, dig = fetch_json_with_meta(url, timeout_s=t_out)
            raw[k] = data
            if dig:
                digests.append(dig)
            if err:
                errors.append(f"{k}:{err}")
        # Best-effort short-timeout FRED public CSVs (never blocks build if FRED stalls).
        for fk, fid in (
            ("fred_dfii10", "DFII10"), ("fred_walcl", "WALCL"), ("fred_tga", "WTREGEN"),
            ("fred_rrp", "RRPONTSYD"), ("fred_hy", "BAMLH0A0HYM2"), ("fred_ecbdfr", "ECBDFR"),
            ("fred_fed_lo", "DFEDTARL"), ("fred_fed_hi", "DFEDTARU"),
            ("fred_cpi", "CPIAUCSL"), ("fred_pce", "PCEPI"), ("fred_cpce", "PCEPILFE"),
            ("fred_t10y2y", "T10Y2Y"), ("fred_unrate", "UNRATE"),
        ):
            b, err, dig = fetch_bytes_with_meta(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={fid}", timeout_s=5, max_attempts=1)
            raw[fk] = b
            if dig:
                digests.append(dig)
            if err:
                errors.append(f"{fk}:{err}")

    sections: dict[str, dict[str, dict[str, Any]]] = {"onchain": {}, "flows": {}, "macro": {}}

    def put(sec: str, key: str, val: Any, unit: str, up_path: str, epi: str, ts: float | None, cadence: str, scope: str, notes: list[str] | None = None) -> None:
        sections[sec][key] = make_metric(
            value=val,
            unit=unit,
            source=f"onchain_macro:{up_path}",
            epistemic_class=epi,
            as_of_ts=ts,
            now_ts=now_ts,
            max_age_h=float(m_ages[cadence]),
            future_skew_s=skew_s,
            scope=scope,
            cadence=cadence,
            notes=notes,
        )

    # --- CoinMetrics Community ---
    cm_rows = (raw.get("coinmetrics") or {}).get("data") if isinstance(raw.get("coinmetrics"), dict) else []
    daily = {}
    for row in cm_rows or []:
        if not isinstance(row,dict):
            continue
        t = parse_iso_utc(row.get("time"))
        if t is not None and t%86400==0 and t<=now_ts:
            daily[t] = row if daily.get(t,row)==row else {}
    cm_ts = max(daily,default=None)
    cm_last = daily.get(cm_ts,{})
    cm_30 = daily.get(cm_ts-30*86400,{}) if cm_ts and all(
        daily.get(cm_ts-i*86400) for i in range(31)) else {}

    cm_px = num_or_none(cm_last.get("PriceUSD"))
    cm_mvrv = num_or_none(cm_last.get("CapMVRVCur"))
    cm_adr = num_or_none(cm_last.get("AdrActCnt"))
    cm_iss = num_or_none(cm_last.get("IssTotUSD"))
    rp_derived = round(cm_px / cm_mvrv, 2) if (cm_px and cm_mvrv and cm_mvrv > 0) else None
    live_px = binance_ctx.get("live_px")

    def pct30(cur: float | None, old_raw: Any) -> float | None:
        old = num_or_none(old_raw)
        if cur is None or old is None or old == 0:
            return None
        return round(((cur / old) - 1.0) * 100.0, 2)

    cm_sc = "coinmetrics_btc"
    put("onchain", "onchain.coinmetrics.price_usd", round(cm_px, 2) if cm_px else None, "USD", "coinmetrics.PriceUSD", "OBSERVED", cm_ts, "onchain_daily", cm_sc)
    put("onchain", "onchain.coinmetrics.mvrv", round(cm_mvrv, 4) if cm_mvrv else None, "ratio", "coinmetrics.CapMVRVCur", "OBSERVED", cm_ts, "onchain_daily", cm_sc)
    put("onchain", "onchain.coinmetrics.mvrv_30d_pct", pct30(cm_mvrv, cm_30.get("CapMVRVCur")), "pct", "derived:coinmetrics.mvrv_30d_pct", "DERIVED", cm_ts, "onchain_daily", cm_sc)
    put("onchain", "onchain.coinmetrics.realised_price_derived_usd", rp_derived, "USD", "derived:PriceUSD/CapMVRVCur", "DERIVED", cm_ts, "onchain_daily", cm_sc)
    put("onchain", "onchain.coinmetrics.live_spot_to_realised_ratio", round(live_px / rp_derived, 4) if (live_px and rp_derived) else None, "ratio", "derived:binance_spot/realised", "DERIVED", now_ts if (live_px and rp_derived) else cm_ts, "live_snapshot", cm_sc)
    put("onchain", "onchain.coinmetrics.live_spot_vs_realised_pct", round(((live_px / rp_derived) - 1.0) * 100.0, 2) if (live_px and rp_derived) else None, "pct", "derived:binance_vs_realised_pct", "DERIVED", now_ts if (live_px and rp_derived) else cm_ts, "live_snapshot", cm_sc)
    put("onchain", "onchain.coinmetrics.active_addresses", round(cm_adr, 0) if cm_adr is not None else None, "count", "coinmetrics.AdrActCnt", "OBSERVED", cm_ts, "onchain_daily", cm_sc)
    put("onchain", "onchain.coinmetrics.active_addresses_30d_pct", pct30(cm_adr, cm_30.get("AdrActCnt")), "pct", "derived:coinmetrics.adr_30d_pct", "DERIVED", cm_ts, "onchain_daily", cm_sc)
    put("onchain", "onchain.coinmetrics.miner_issuance_usd", round(cm_iss, 2) if cm_iss is not None else None, "USD", "coinmetrics.IssTotUSD", "OBSERVED", cm_ts, "onchain_daily", cm_sc)
    put("onchain", "onchain.coinmetrics.miner_issuance_30d_pct", pct30(cm_iss, cm_30.get("IssTotUSD")), "pct", "derived:coinmetrics.iss_30d_pct", "DERIVED", cm_ts, "onchain_daily", cm_sc)

    # --- DeFiLlama Stablecoins ---
    sc_rows = raw.get("stablecoins") if isinstance(raw.get("stablecoins"), list) else []
    stable = {}
    for r in sc_rows:
        if not isinstance(r,dict):
            continue
        t = num_or_none(r.get("date"))
        if t is None or t>now_ts:
            continue
        value = None
        for field in ("totalCirculatingUSD","totalCirculating"):
            row = r.get(field)
            if isinstance(row,dict) and "peggedUSD" in row:
                value = num_or_none(row["peggedUSD"])
                break
        stable[t] = value if stable.get(t,value)==value else None
    sc_ts = max(stable,default=None)
    sc_cur = stable.get(sc_ts)

    def previous(days):
        if sc_ts and all(stable.get(sc_ts-i*86400) is not None for i in range(days+1)):
            return stable[sc_ts-days*86400]
        return None

    sc_7, sc_30 = previous(7), previous(30)
    sc_scope = "all_stablecoins_pegged"
    put("flows", "flows.defillama.stablecoin_pegged_usd", sc_cur, "USD", "defillama.totalCirculatingUSD.peggedUSD", "OBSERVED", sc_ts, "onchain_daily", sc_scope)
    put("flows", "flows.defillama.stablecoin_change_7d_usd", round(sc_cur - sc_7, 2) if sc_cur is not None and sc_7 is not None else None, "USD", "derived:defillama.chg_7d_usd", "DERIVED", sc_ts, "onchain_daily", sc_scope)
    put("flows", "flows.defillama.stablecoin_change_7d_pct", round(((sc_cur / sc_7) - 1.0) * 100.0, 3) if sc_cur is not None and sc_7 else None, "pct", "derived:defillama.chg_7d_pct", "DERIVED", sc_ts, "onchain_daily", sc_scope)
    put("flows", "flows.defillama.stablecoin_change_30d_usd", round(sc_cur - sc_30, 2) if sc_cur is not None and sc_30 is not None else None, "USD", "derived:defillama.chg_30d_usd", "DERIVED", sc_ts, "onchain_daily", sc_scope)
    put("flows", "flows.defillama.stablecoin_change_30d_pct", round(((sc_cur / sc_30) - 1.0) * 100.0, 3) if sc_cur is not None and sc_30 else None, "pct", "derived:defillama.chg_30d_pct", "DERIVED", sc_ts, "onchain_daily", sc_scope)
    if raw_override is None or len(stable) >= 91:
        sc_90 = previous(90)
        put("flows", "flows.defillama.stablecoin_change_90d_usd", round(sc_cur - sc_90, 2) if sc_cur is not None and sc_90 is not None else None, "USD", "derived:defillama.chg_90d_usd", "DERIVED", sc_ts if sc_90 is not None else None, "onchain_daily", sc_scope)
        put("flows", "flows.defillama.stablecoin_change_90d_pct", round(((sc_cur / sc_90) - 1.0) * 100.0, 3) if sc_cur is not None and sc_90 else None, "pct", "derived:defillama.chg_90d_pct", "DERIVED", sc_ts if sc_90 is not None else None, "onchain_daily", sc_scope)

    # --- Alternative.me Fear & Greed (numeric only) ---
    fg_rows = (raw.get("fear_greed") or {}).get("data") if isinstance(raw.get("fear_greed"), dict) else []
    fg_row = fg_rows[0] if isinstance(fg_rows, list) and fg_rows else {}
    fg_val = num_or_none(fg_row.get("value"))
    fg_ts = epoch_seconds(fg_row.get("timestamp"))
    put("macro", "macro.altme.fear_greed_index", int(fg_val) if fg_val is not None else None, "index_0_100", "alternative_me.fng.value", "ESTIMATED", fg_ts, "onchain_daily", "alternative_me")

    # --- Yahoo Finance Macro + 60d Corr + 252d BTC/Gold Z52 ---
    btc_bars: list[KlineBar] = binance_ctx.get("bars_1d") or []
    btc_by_day = {b.open_ts: b.close for b in btc_bars}

    for rkey, mkey, unit, scope in (
        ("yf_dxy", "dxy", "index_pts", "yahoo_dxy"),
        ("yf_tnx", "us10y_pct", "pct", "yahoo_tnx"),
        ("yf_vix", "vix", "index_pts", "yahoo_vix"),
        ("yf_spx", "spx", "index_pts", "yahoo_spx"),
        ("yf_gold", "gold_usd", "USD", "yahoo_gold"),
        ("yf_nqf", "nq_fut", "index_pts", "yahoo_nq_fut"),
        ("yf_jpy", "usdjpy", "fx_rate", "yahoo_usdjpy"),
        ("yf_cl", "wti_oil_usd", "USD", "yahoo_wti_oil"),
    ):
        if raw_override is not None and rkey in ("yf_nqf", "yf_jpy", "yf_cl") and rkey not in raw_override:
            continue
        series, _ = _yahoo_series(raw.get(rkey))
        yts = float(series[-1][0]) if series else None
        yval = round(series[-1][1], 2) if series else None
        ychg = round(((series[-1][1] / series[-6][1]) - 1.0) * 100.0, 2) if len(series) >= 6 and series[-6][1] != 0 else None
        put("macro", f"macro.yahoo.{mkey}", yval, unit, f"yahoo({rkey}).close", "OBSERVED", yts, "tradfi_bday", scope)
        put("macro", f"macro.yahoo.{mkey}_chg_5d_pct", ychg, "pct", f"derived:yahoo({rkey}).chg_5d", "DERIVED", yts, "tradfi_bday", scope)

        if rkey == "yf_spx":
            aligned_b, aligned_s = [], []
            for dts, sv in series:
                if dts in btc_by_day and sv > 0 and btc_by_day[dts] > 0:
                    aligned_b.append(btc_by_day[dts])
                    aligned_s.append(sv)
            if len(aligned_b) >= 61:
                rb = [math.log(aligned_b[i] / aligned_b[i - 1]) for i in range(1, len(aligned_b))][-60:]
                rs = [math.log(aligned_s[i] / aligned_s[i - 1]) for i in range(1, len(aligned_s))][-60:]
                corr = pearson_corr(rb, rs)
            else:
                corr = None
            put("macro", "macro.yahoo.btc_spx_corr_60d", corr, "ratio", "derived:60_matched_session_returns", "DERIVED", yts, "tradfi_bday", "btc_vs_spx_60d")

        if rkey == "yf_gold":
            ratios = [btc_by_day[dts] / gv for dts, gv in series if dts in btc_by_day and gv > 0][-252:]
            z52 = z_score_last(ratios) if len(ratios)==252 else None
            put("macro", "macro.yahoo.btc_gold_z52", z52, "z_score", "derived:252_matched_session_ratios", "DERIVED", yts, "tradfi_bday", "derived_btc_yahoo_gold")

    # Option A #5 & #7: Yahoo equity breadth, 30d BTC-QQQ corr, AI infra basket, MSTR & IBIT/FBTC ETF proxy
    m4_eq_keys = ("yf_ndx", "yf_qqq", "yf_qqqe", "yf_rsp", "yf_ibit", "yf_fbtc", "yf_mstr", "yf_nvda", "yf_crwv", "yf_orcl", "yf_nbis")
    if raw_override is None or any(k in raw_override for k in m4_eq_keys):
        def _dd_52w_and_ret(ser: list[tuple[int, float, float]], lookback_ret: int = 20) -> tuple[float | None, float | None, float | None, float | None]:
            if not ser:
                return None, None, None, None
            ts_l = float(ser[-1][0])
            c_l = ser[-1][1]
            tail = ser[-252:]
            hi = max(x[1] for x in tail)
            dd = round(((c_l / hi) - 1.0) * 100.0, 2) if hi > 0.0 else None
            ret = round(((c_l / ser[-(lookback_ret + 1)][1]) - 1.0) * 100.0, 2) if len(ser) >= lookback_ret + 1 and ser[-(lookback_ret + 1)][1] > 0.0 else None
            return ts_l, round(c_l, 2), dd, ret

        ndx_ser = _yahoo_ohlcv_series(raw.get("yf_ndx"))
        ndx_ts, ndx_val, ndx_dd, ndx_20d = _dd_52w_and_ret(ndx_ser, 20)
        put("macro", "macro.yahoo.ndx", ndx_val, "index_pts", "yahoo(yf_ndx).close", "OBSERVED", ndx_ts, "tradfi_bday", "yahoo_ndx")
        put("macro", "macro.yahoo.ndx_dd_52w_pct", ndx_dd, "pct", "derived:yahoo(yf_ndx).dd_52w", "DERIVED", ndx_ts, "tradfi_bday", "yahoo_ndx")
        put("macro", "macro.yahoo.ndx_chg_20d_pct", ndx_20d, "pct", "derived:yahoo(yf_ndx).chg_20d", "DERIVED", ndx_ts, "tradfi_bday", "yahoo_ndx")

        qqqe_ts, _, qqqe_dd, _ = _dd_52w_and_ret(_yahoo_ohlcv_series(raw.get("yf_qqqe")), 20)
        rsp_ts, _, rsp_dd, _ = _dd_52w_and_ret(_yahoo_ohlcv_series(raw.get("yf_rsp")), 20)
        put("macro", "macro.yahoo.qqqe_dd_52w_pct", qqqe_dd, "pct", "derived:yahoo(yf_qqqe).dd_52w", "DERIVED", qqqe_ts, "tradfi_bday", "yahoo_qqqe")
        put("macro", "macro.yahoo.rsp_dd_52w_pct", rsp_dd, "pct", "derived:yahoo(yf_rsp).dd_52w", "DERIVED", rsp_ts, "tradfi_bday", "yahoo_rsp")

        qqq_ser = _yahoo_ohlcv_series(raw.get("yf_qqq"))
        ab_q_dates, ab_q, aq = [], [], []
        for dts, qv, _ in qqq_ser:
            if dts in btc_by_day and qv > 0.0 and btc_by_day[dts] > 0.0:
                ab_q_dates.append(dts)
                ab_q.append(btc_by_day[dts])
                aq.append(qv)
        if len(ab_q) >= 31:
            rb_q = [math.log(ab_q[i] / ab_q[i - 1]) for i in range(1, len(ab_q))][-30:]
            rq = [math.log(aq[i] / aq[i - 1]) for i in range(1, len(aq))][-30:]
            corr_qqq30 = pearson_corr(rb_q, rq)
        else:
            corr_qqq30 = None
        corr_qqq_ts = float(ab_q_dates[-1]) if (corr_qqq30 is not None and ab_q_dates) else None
        put("macro", "macro.yahoo.btc_qqq_corr_30d", corr_qqq30, "ratio", "derived:30_matched_session_returns", "DERIVED", corr_qqq_ts, "tradfi_bday", "btc_vs_qqq_30d")

        # AI Infra Basket proxy (NVDA, CRWV, ORCL, NBIS)
        ai_dds: list[float] = []
        ai_r20s: list[float] = []
        ai_ts_list: list[float] = []
        ai_used: list[str] = []
        for tk, rk in (("NVDA", "yf_nvda"), ("CRWV", "yf_crwv"), ("ORCL", "yf_orcl"), ("NBIS", "yf_nbis")):
            t_ts, _, t_dd, t_r20 = _dd_52w_and_ret(_yahoo_ohlcv_series(raw.get(rk)), 20)
            if t_dd is not None:
                ai_dds.append(t_dd)
                ai_used.append(tk)
            if t_r20 is not None:
                ai_r20s.append(t_r20)
            if t_ts is not None:
                ai_ts_list.append(t_ts)
        ai_ts = min(ai_ts_list) if ai_ts_list else None
        ai_note = [f"[PROXY] equal-weight basket ({','.join(ai_used) if ai_used else 'none'})"]
        put("macro", "macro.yahoo.ai_infra_avg_dd_52w_pct", round(sum(ai_dds) / len(ai_dds), 2) if ai_dds else None, "pct", "derived:yahoo(ai_infra).avg_dd_52w", "ESTIMATED", ai_ts if ai_dds else None, "tradfi_bday", "yahoo_ai_infra_proxy", notes=ai_note)
        put("macro", "macro.yahoo.ai_infra_avg_chg_20d_pct", round(sum(ai_r20s) / len(ai_r20s), 2) if ai_r20s else None, "pct", "derived:yahoo(ai_infra).avg_chg_20d", "ESTIMATED", ai_ts if ai_r20s else None, "tradfi_bday", "yahoo_ai_infra_proxy", notes=ai_note)

        # MSTR drawdown & 30d lag vs BTC
        mstr_ser = _yahoo_ohlcv_series(raw.get("yf_mstr"))
        mstr_ts, _, mstr_dd, _ = _dd_52w_and_ret(mstr_ser, 30)
        mstr_vs_btc_30d: float | None = None
        m_aligned = [(dts, cv, btc_by_day[dts]) for dts, cv, _ in mstr_ser if dts in btc_by_day and cv > 0.0 and btc_by_day[dts] > 0.0]
        if len(m_aligned) >= 31:
            m_ret30 = (m_aligned[-1][1] / m_aligned[-31][1] - 1.0) * 100.0
            b_ret30 = (m_aligned[-1][2] / m_aligned[-31][2] - 1.0) * 100.0
            mstr_vs_btc_30d = round(m_ret30 - b_ret30, 2)
        put("macro", "macro.yahoo.mstr_dd_52w_pct", mstr_dd, "pct", "derived:yahoo(yf_mstr).dd_52w", "DERIVED", mstr_ts, "tradfi_bday", "yahoo_mstr")
        mstr_matched_ts = float(m_aligned[-1][0]) if (mstr_vs_btc_30d is not None and m_aligned) else None
        put("macro", "macro.yahoo.mstr_vs_btc_30d_pp", mstr_vs_btc_30d, "pp", "derived:yahoo(yf_mstr)_minus_btc_30d", "DERIVED", mstr_matched_ts, "tradfi_bday", "yahoo_mstr", notes=["30 matched trading-session return spread (MSTR pct minus BTC pct)"])

        # Option A #7: Fresh Yahoo ETF flow proxy (IBIT/FBTC 20d return + up/down volume ratio)
        ibit_ser = _yahoo_ohlcv_series(raw.get("yf_ibit"))
        fbtc_ser = _yahoo_ohlcv_series(raw.get("yf_fbtc"))
        ibit_ts, _, _, ibit_20d = _dd_52w_and_ret(ibit_ser, 20)
        fbtc_ts, _, _, fbtc_20d = _dd_52w_and_ret(fbtc_ser, 20)
        up_vol = 0.0
        dn_vol = 0.0
        for s_etf in (ibit_ser, fbtc_ser):
            if len(s_etf) >= 21:
                sub = s_etf[-21:]
                for idx in range(1, len(sub)):
                    usd_vol = sub[idx][1] * sub[idx][2]
                    if sub[idx][1] > sub[idx - 1][1]:
                        up_vol += usd_vol
                    elif sub[idx][1] < sub[idx - 1][1]:
                        dn_vol += usd_vol
        ud_ratio = round(up_vol / dn_vol, 3) if dn_vol > 0.0 else None
        etf_p_ts = min([x for x in (ibit_ts, fbtc_ts) if x is not None], default=None)
        etf_p_note = ["[PROXY] Yahoo IBIT/FBTC price and 20-session USD dollar-volume fallback when exact daily USD ETF flows are stale or unavailable"]
        put("flows", "flows.yahoo_proxy.ibit_chg_20d_pct", ibit_20d, "pct", "derived:yahoo(yf_ibit).chg_20d", "ESTIMATED", ibit_ts if ibit_20d is not None else None, "tradfi_bday", "yahoo_etf_proxy", notes=etf_p_note)
        put("flows", "flows.yahoo_proxy.fbtc_chg_20d_pct", fbtc_20d, "pct", "derived:yahoo(yf_fbtc).chg_20d", "ESTIMATED", fbtc_ts if fbtc_20d is not None else None, "tradfi_bday", "yahoo_etf_proxy", notes=etf_p_note)
        put("flows", "flows.yahoo_proxy.etf_proxy_up_down_vol_ratio_20d", ud_ratio, "ratio", "derived:yahoo(ibit_fbtc).up_down_vol_20d", "ESTIMATED", etf_p_ts if ud_ratio is not None else None, "tradfi_bday", "yahoo_etf_proxy", notes=etf_p_note)

    # --- Optional FRED CSV ---
    dfii_ts, dfii_v = _fred_csv_last(raw.get("fred_dfii10"))
    walcl_ts, walcl_v = _fred_csv_last(raw.get("fred_walcl"))
    tga_ts, tga_v = _fred_csv_last(raw.get("fred_tga"))
    rrp_ts, rrp_v = _fred_csv_last(raw.get("fred_rrp"))
    hy_ser = _fred_csv_series(raw.get("fred_hy"))
    hy_ts, hy_v = hy_ser[-1] if hy_ser else (None, None)

    def _fred_delta_days(ser: list[tuple[float, float]], days: int) -> float | None:
        if len(ser) < 2:
            return None
        cur_t, cur_v = ser[-1]
        cutoff = cur_t - days * 86400.0
        prior = next(((t, v) for t, v in reversed(ser) if t <= cutoff), None)
        if prior is None:
            return None
        return round(cur_v - prior[1], 2)

    walcl_b = round(walcl_v / 1000.0, 2) if walcl_v is not None else None  # Millions -> Billions
    tga_b = round(tga_v / 1000.0, 2) if tga_v is not None else None
    rrp_b = round(rrp_v, 2) if rrp_v is not None else None  # RRPONTSYD is already Billions
    net_liq = round(walcl_b - tga_b - rrp_b, 2) if (walcl_b is not None and tga_b is not None and rrp_b is not None) else None
    net_liq_ts = min([x for x in (walcl_ts, tga_ts, rrp_ts) if x is not None], default=None)

    put("macro", "macro.fred.real10y_pct", round(dfii_v, 2) if dfii_v is not None else None, "pct", "fred.DFII10", "OBSERVED", dfii_ts, "tradfi_bday", "fred_dfii10")
    put("macro", "macro.fred.walcl_usd_b", walcl_b, "usd_b", "fred.WALCL/1000", "OBSERVED", walcl_ts, "weekly", "fred_walcl")
    put("macro", "macro.fred.tga_usd_b", tga_b, "usd_b", "fred.WTREGEN/1000", "OBSERVED", tga_ts, "weekly", "fred_wtregen")
    put("macro", "macro.fred.rrp_usd_b", rrp_b, "usd_b", "fred.RRPONTSYD", "OBSERVED", rrp_ts, "tradfi_bday", "fred_rrpontsyd")
    put("macro", "macro.fred.net_liquidity_usd_b", net_liq, "usd_b", "derived:WALCL-TGA-RRP", "DERIVED", net_liq_ts, "weekly", "fred_us_net_liquidity")
    put("macro", "macro.fred.hy_oas_pct", round(hy_v, 2) if hy_v is not None else None, "pct", "fred.BAMLH0A0HYM2", "OBSERVED", hy_ts, "tradfi_bday", "fred_hy_oas")
    if raw_override is None or len(hy_ser) >= 2:
        hy_14d = _fred_delta_days(hy_ser, 14)
        hy_30d = _fred_delta_days(hy_ser, 30)
        put("macro", "macro.fred.hy_oas_chg_14d_pp", hy_14d, "pp", "derived:fred.BAMLH0A0HYM2.chg_14d_pp", "DERIVED", hy_ts if hy_14d is not None else None, "tradfi_bday", "fred_hy_oas")
        put("macro", "macro.fred.hy_oas_chg_30d_pp", hy_30d, "pp", "derived:fred.BAMLH0A0HYM2.chg_30d_pp", "DERIVED", hy_ts if hy_30d is not None else None, "tradfi_bday", "fred_hy_oas")

    if raw_override is None or "fred_t10y2y" in raw_override:
        yc_ts, yc_v = _fred_csv_last(raw.get("fred_t10y2y"))
        put("macro", "macro.fred.yield_curve_10y2y_pct", round(yc_v, 2) if yc_v is not None else None, "pct", "fred.T10Y2Y", "OBSERVED", yc_ts, "tradfi_bday", "fred_t10y2y")
    if raw_override is None or "fred_unrate" in raw_override:
        ur_ser = _fred_csv_series(raw.get("fred_unrate"))
        ur_ts, ur_v = ur_ser[-1] if ur_ser else (None, None)
        put("macro", "macro.fred.unrate_pct", round(ur_v, 2) if ur_v is not None else None, "pct", "fred.UNRATE", "OBSERVED", ur_ts, "monthly", "fred_unrate")
        ur_diff: float | None = None
        if len(ur_ser) >= 12:
            avg3 = sum(v for _, v in ur_ser[-3:]) / 3.0
            low12 = min(v for _, v in ur_ser[-12:])
            ur_diff = round(avg3 - low12, 2)
        put("macro", "macro.fred.unrate_3m_vs_12m_low_pp", ur_diff, "pp", "derived:fred.UNRATE.sahm_proxy_pp", "DERIVED", ur_ts if ur_diff is not None else None, "monthly", "fred_unrate")

    # B4: Key-free FRED policy rates & inflation actuals (no consensus on free FRED CSV)
    ecb_ts, ecb_v = _fred_csv_last(raw.get("fred_ecbdfr"))
    fl_ts, fl_v = _fred_csv_last(raw.get("fred_fed_lo"))
    fh_ts, fh_v = _fred_csv_last(raw.get("fred_fed_hi"))
    cpi_ts, cpi_mom, cpi_yoy, cpi_pyoy = _fred_inflation_stats(raw.get("fred_cpi"))
    pce_ts, _, pce_yoy, _ = _fred_inflation_stats(raw.get("fred_pce"))
    cpce_ts, _, cpce_yoy, _ = _fred_inflation_stats(raw.get("fred_cpce"))
    infl_note = ["FRED published actuals; consensus forecasts unavailable on free CSV."]
    put("macro", "macro.fred.ecb_dfr_pct", round(ecb_v, 2) if ecb_v is not None else None, "pct", "fred.ECBDFR", "OBSERVED", ecb_ts, "tradfi_bday", "fred_ecbdfr")
    put("macro", "macro.fred.fed_target_lower_pct", round(fl_v, 2) if fl_v is not None else None, "pct", "fred.DFEDTARL", "OBSERVED", fl_ts, "tradfi_bday", "fred_fed_target")
    put("macro", "macro.fred.fed_target_upper_pct", round(fh_v, 2) if fh_v is not None else None, "pct", "fred.DFEDTARU", "OBSERVED", fh_ts, "tradfi_bday", "fred_fed_target")
    put("macro", "macro.fred.cpi_mom_pct", cpi_mom, "pct", "derived:fred.CPIAUCSL.mom", "DERIVED", cpi_ts, "monthly", "fred_cpi", notes=infl_note)
    put("macro", "macro.fred.cpi_yoy_pct", cpi_yoy, "pct", "derived:fred.CPIAUCSL.yoy", "DERIVED", cpi_ts, "monthly", "fred_cpi", notes=infl_note)
    put("macro", "macro.fred.cpi_prior_yoy_pct", cpi_pyoy, "pct", "derived:fred.CPIAUCSL.prior_yoy", "DERIVED", cpi_ts, "monthly", "fred_cpi", notes=infl_note)
    put("macro", "macro.fred.pce_yoy_pct", pce_yoy, "pct", "derived:fred.PCEPI.yoy", "DERIVED", pce_ts, "monthly", "fred_pce", notes=infl_note)
    put("macro", "macro.fred.pce_core_yoy_pct", cpce_yoy, "pct", "derived:fred.PCEPILFE.yoy", "DERIVED", cpce_ts, "monthly", "fred_pce_core", notes=infl_note)

    all_m = {**sections["onchain"], **sections["flows"], **sections["macro"]}
    counts = count_statuses(all_m)
    has_any = any(e["status"] != "MISSING" for e in all_m.values())
    if not has_any:
        status = "OFFLINE"
    elif errors:
        status = "DEGRADED"
    else:
        status = "OK"

    built_candidates = [x for x in (cm_ts, sc_ts, fg_ts) if x is not None]
    health = make_spoke_health(
        spoke_id="onchain_macro",
        name=src_cfg["name"],
        enabled=True,
        required=bool(src_cfg.get("required", False)),
        status=status,
        fetch_error="; ".join(errors) if errors else None,
        urls=src_cfg["urls"],
        upstream_schema_version="direct_public_v1",
        built_ts=max(built_candidates) if built_candidates else (now_ts if has_any else None),
        now_ts=now_ts,
        max_age_h=max_age_h,
        upstream_complete=(status == "OK"),
        upstream_gaps=errors,
        payload_sha256=combine_digests(digests),
        metrics_counts=counts,
        reasons=errors,
    )
    return health, sections
