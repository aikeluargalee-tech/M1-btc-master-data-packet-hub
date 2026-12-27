"""Optional zero-API-key US Spot BTC ETF holdings & flows collector (CryptoKeyhole CC BY 4.0).

Sources (verified free, keyless, allowed by robots.txt, CC BY 4.0 under cryptokeyhole.com/terms/):
  - https://cryptokeyhole.com/api/v1/etfs/latest?asset=BTC
  - https://cryptokeyhole.com/api/v1/etfs/flows?asset=BTC&unit=usd
  - https://cryptokeyhole.com/api/v1/etfs/funds?asset=BTC
"""

from __future__ import annotations

from typing import Any

from btc_packet_hub.envelope import make_metric
from btc_packet_hub.fetcher import fetch_json_with_meta
from btc_packet_hub.timefmt import is_finite_number, num_or_none, parse_iso_utc

URL_LATEST = "https://cryptokeyhole.com/api/v1/etfs/latest?asset=BTC"
URL_FLOWS_USD = "https://cryptokeyhole.com/api/v1/etfs/flows?asset=BTC&unit=usd"
URL_FUNDS = "https://cryptokeyhole.com/api/v1/etfs/funds?asset=BTC"
PAGE_URL = "https://cryptokeyhole.com/etf-flows/"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
SOURCE = "cryptokeyhole:" + PAGE_URL
ETF_NOTES = [
    "CryptoKeyhole " + PAGE_URL,
    "CC BY 4.0 " + LICENSE,
    "US spot BTC ETF daily holdings and flows compiled from issuer files.",
]


def _parse_flow_series_usd(
    raw_flows: Any,
    now_ts: float,
) -> tuple[float | None, float | None, float | None, float | None, float | None, int | None, str | None]:
    """Return (latest_day_ts, flow_1d, flow_5d, flow_20d, flow_cum, streak_days, error_reason)."""
    if raw_flows is None:
        return None, None, None, None, None, None, "source_unavailable"
    if not isinstance(raw_flows, dict):
        return None, None, None, None, None, None, "invalid_schema"
    if raw_flows.get("a") != "BTC":
        return None, None, None, None, None, None, "asset_mismatch"
    t0 = raw_flows.get("t0")
    vals = raw_flows.get("v")
    if not isinstance(t0, (int, float)) or isinstance(t0, bool) or not is_finite_number(t0) or not isinstance(vals, list):
        return None, None, None, None, None, None, "invalid_schema"
    if str(raw_flows.get("unit") or "").upper() != "USD":
        return None, None, None, None, None, None, "unit_mismatch"

    days: list[tuple[float, float]] = []
    for idx, raw_v in enumerate(vals):
        if raw_v is None:
            continue
        v = num_or_none(raw_v)
        if v is None:
            return None, None, None, None, None, None, "invalid_number"
        day_ts = float(int(t0) + idx * 86400)
        if day_ts <= now_ts + 86400:
            days.append((day_ts, v))

    if not days:
        return None, None, None, None, None, None, "empty_series"

    latest_ts, last_v = days[-1]
    flow_1d = round(last_v, 2)
    flow_5d = round(sum(v for _, v in days[-5:]), 2) if len(days) >= 5 else None
    flow_20d = round(sum(v for _, v in days[-20:]), 2) if len(days) >= 20 else None
    flow_cum = round(sum(v for _, v in days), 2)

    if last_v == 0:
        streak = 0
    else:
        sign = 1 if last_v > 0 else -1
        count = 0
        for _, v in reversed(days):
            if (sign > 0 and v > 0) or (sign < 0 and v < 0):
                count += 1
            else:
                break
        streak = sign * count

    return latest_ts, flow_1d, flow_5d, flow_20d, flow_cum, streak, None


def _parse_latest_and_funds(
    raw_latest: Any,
    raw_funds: Any,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "latest_err": None,
        "latest_conflict": False,
        "day_ts": None,
        "total_btc": None,
        "net_flow_btc": None,
        "net_flow_day_ts": None,
        "open_day": None,
        "open_day_ts": None,
        "top_funds": None,
        "aum_usd": None,
        "aum_ts": None,
        "funds_err": None,
        "funds_conflict": False,
    }

    if raw_latest is None:
        out["latest_err"] = "source_unavailable"
    elif not isinstance(raw_latest, dict):
        out["latest_err"] = "invalid_schema"
        out["latest_conflict"] = True
    elif raw_latest.get("asset") != "BTC":
        out["latest_err"] = "asset_mismatch"
        out["latest_conflict"] = True
    else:
        day_ts = parse_iso_utc(raw_latest.get("day")) if isinstance(raw_latest.get("day"), str) else None
        nf_day_ts = parse_iso_utc(raw_latest.get("netFlowDay")) if isinstance(raw_latest.get("netFlowDay"), str) else day_ts
        total_btc = num_or_none(raw_latest.get("total"))
        nf_btc = num_or_none(raw_latest.get("netFlow"))
        if total_btc is not None and total_btc <= 0:
            out["latest_err"] = "invalid_holdings"
            out["latest_conflict"] = True
        else:
            out["day_ts"] = day_ts
            out["net_flow_day_ts"] = nf_day_ts
            out["total_btc"] = round(total_btc, 4) if total_btc is not None else None
            out["net_flow_btc"] = round(nf_btc, 4) if nf_btc is not None else None

            od = raw_latest.get("openDay")
            if isinstance(od, dict) and isinstance(od.get("day"), str):
                od_ts = parse_iso_utc(od.get("day"))
                od_btc = num_or_none(od.get("netFlow"))
                od_usd = num_or_none(od.get("netFlowUsd"))
                od_rep = od.get("reported") if isinstance(od.get("reported"), int) and not isinstance(od.get("reported"), bool) else None
                od_tot = od.get("funds") if isinstance(od.get("funds"), int) and not isinstance(od.get("funds"), bool) else None
                if od_btc is not None or od_usd is not None:
                    out["open_day"] = [
                        od["day"],
                        round(od_btc, 4) if od_btc is not None else None,
                        round(od_usd, 2) if od_usd is not None else None,
                        od_rep,
                        od_tot,
                    ]
                    out["open_day_ts"] = od_ts

            rows = raw_latest.get("rows")
            if isinstance(rows, list):
                parsed_rows: list[tuple[float, list[Any]]] = []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    ticker = str(row.get("ticker") or "").strip().upper()
                    h_btc = num_or_none(row.get("holdings"))
                    f_btc = num_or_none(row.get("flow"))
                    as_of_s = str(row.get("asOf")) if isinstance(row.get("asOf"), str) else None
                    if not ticker or h_btc is None or h_btc < 0:
                        continue
                    parsed_rows.append(
                        (
                            h_btc,
                            [
                                ticker,
                                round(h_btc, 4),
                                round(f_btc, 4) if f_btc is not None else None,
                                as_of_s,
                            ],
                        )
                    )
                if parsed_rows:
                    parsed_rows.sort(key=lambda item: item[0], reverse=True)
                    out["top_funds"] = [item[1] for item in parsed_rows[:8]]

    if raw_funds is None:
        out["funds_err"] = "source_unavailable"
    elif not isinstance(raw_funds, dict) or not isinstance(raw_funds.get("funds"), list):
        out["funds_err"] = "invalid_schema"
        out["funds_conflict"] = True
    else:
        aum_sum = 0.0
        aum_count = 0
        aum_days: list[float] = []
        bad_aum = False
        for fund in raw_funds["funds"]:
            if not isinstance(fund, dict):
                continue
            na = num_or_none(fund.get("netAssets"))
            if na is None:
                continue
            if na < 0:
                bad_aum = True
                break
            if na > 0:
                aum_sum += na
                aum_count += 1
                dts = parse_iso_utc(fund.get("netAssetsDay")) if isinstance(fund.get("netAssetsDay"), str) else None
                if dts is not None:
                    aum_days.append(dts)
        if bad_aum:
            out["funds_err"] = "invalid_aum"
            out["funds_conflict"] = True
        elif aum_count > 0:
            out["aum_usd"] = round(aum_sum, 2)
            out["aum_ts"] = max(aum_days) if aum_days else out["day_ts"]
        else:
            out["funds_err"] = "empty_funds"

    return out


def collect_cryptokeyhole_etf(
    now_ts: float,
    cfg: dict[str, Any],
    *,
    raw_override: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Collect optional US spot BTC ETF metrics into sections['flows'] (fail-closed, zero keys)."""
    max_age_h = float(cfg["metric_max_age_h"]["tradfi_bday"])
    skew_s = float(cfg.get("future_skew_s", 600.0))

    if raw_override is not None:
        raw_latest = raw_override.get("latest")
        raw_flows = raw_override.get("flows_usd")
        raw_funds = raw_override.get("funds")
        err_latest = err_flows = err_funds = None
    else:
        raw_latest, err_latest, _ = fetch_json_with_meta(URL_LATEST, timeout_s=10)
        raw_flows, err_flows, _ = fetch_json_with_meta(URL_FLOWS_USD, timeout_s=10)
        raw_funds, err_funds, _ = fetch_json_with_meta(URL_FUNDS, timeout_s=10)

    lf = _parse_latest_and_funds(raw_latest, raw_funds)
    fl_ts, f1d_usd, f5d_usd, f20d_usd, fcum_usd, streak, fl_err = _parse_flow_series_usd(raw_flows, now_ts)

    def put(
        key: str,
        val: Any,
        unit: str,
        epi: str,
        ts: float | None,
        scope: str,
        *,
        missing_reason: str | None = None,
        conflict_reason: str | None = None,
        extra_notes: list[str] | None = None,
    ) -> dict[str, Any]:
        notes = ETF_NOTES + (extra_notes or [])
        return make_metric(
            value=val,
            unit=unit,
            source=SOURCE,
            epistemic_class=epi,
            as_of_ts=ts,
            now_ts=now_ts,
            max_age_h=max_age_h,
            future_skew_s=skew_s,
            scope=scope,
            cadence="tradfi_bday",
            missing_reason=missing_reason,
            conflict_reason=conflict_reason,
            notes=notes,
        )

    latest_conflict = lf["latest_err"] if lf["latest_conflict"] else None
    latest_missing = (f"source_unavailable:{err_latest}" if err_latest else lf["latest_err"] or "missing_value")
    funds_conflict = lf["funds_err"] if lf["funds_conflict"] else None
    funds_missing = (f"source_unavailable:{err_funds}" if err_funds else lf["funds_err"] or "missing_value")
    fl_is_conflict = fl_err in ("invalid_schema", "asset_mismatch", "unit_mismatch", "invalid_number")
    fl_conflict = fl_err if fl_is_conflict else None
    fl_missing = (f"source_unavailable:{err_flows}" if err_flows else fl_err or "missing_value")

    return {
        "flows.cryptokeyhole.btc_etf_total_holdings_btc": put(
            "flows.cryptokeyhole.btc_etf_total_holdings_btc",
            None if latest_conflict else lf["total_btc"],
            "BTC",
            "OBSERVED",
            lf["day_ts"],
            "us_spot_btc_etfs",
            missing_reason=latest_missing,
            conflict_reason=latest_conflict,
        ),
        "flows.cryptokeyhole.btc_etf_total_aum_usd": put(
            "flows.cryptokeyhole.btc_etf_total_aum_usd",
            None if funds_conflict else lf["aum_usd"],
            "USD",
            "OBSERVED",
            lf["aum_ts"],
            "us_spot_btc_etfs",
            missing_reason=funds_missing,
            conflict_reason=funds_conflict,
        ),
        "flows.cryptokeyhole.btc_etf_net_flow_1d_btc": put(
            "flows.cryptokeyhole.btc_etf_net_flow_1d_btc",
            None if latest_conflict else lf["net_flow_btc"],
            "BTC",
            "DERIVED",
            lf["net_flow_day_ts"],
            "us_spot_btc_etfs_complete_day",
            missing_reason=latest_missing,
            conflict_reason=latest_conflict,
        ),
        "flows.cryptokeyhole.btc_etf_net_flow_1d_usd": put(
            "flows.cryptokeyhole.btc_etf_net_flow_1d_usd",
            None if fl_conflict else f1d_usd,
            "USD",
            "DERIVED",
            fl_ts,
            "us_spot_btc_etfs_complete_day",
            missing_reason=fl_missing,
            conflict_reason=fl_conflict,
        ),
        "flows.cryptokeyhole.btc_etf_net_flow_5d_usd": put(
            "flows.cryptokeyhole.btc_etf_net_flow_5d_usd",
            None if fl_conflict else f5d_usd,
            "USD",
            "DERIVED",
            fl_ts,
            "us_spot_btc_etfs_5_trading_days",
            missing_reason=fl_missing,
            conflict_reason=fl_conflict,
        ),
        "flows.cryptokeyhole.btc_etf_net_flow_20d_usd": put(
            "flows.cryptokeyhole.btc_etf_net_flow_20d_usd",
            None if fl_conflict else f20d_usd,
            "USD",
            "DERIVED",
            fl_ts,
            "us_spot_btc_etfs_20_trading_days",
            missing_reason=fl_missing,
            conflict_reason=fl_conflict,
        ),
        "flows.cryptokeyhole.btc_etf_net_flow_cum_usd": put(
            "flows.cryptokeyhole.btc_etf_net_flow_cum_usd",
            None if fl_conflict else fcum_usd,
            "USD",
            "DERIVED",
            fl_ts,
            "us_spot_btc_etfs_since_launch",
            missing_reason=fl_missing,
            conflict_reason=fl_conflict,
        ),
        "flows.cryptokeyhole.btc_etf_flow_streak_days": put(
            "flows.cryptokeyhole.btc_etf_flow_streak_days",
            None if fl_conflict else streak,
            "days",
            "DERIVED",
            fl_ts,
            "us_spot_btc_etfs_trading_days",
            missing_reason=fl_missing,
            conflict_reason=fl_conflict,
            extra_notes=["Signed consecutive trading-day count ending at latest complete day."],
        ),
        "flows.cryptokeyhole.btc_etf_open_day_provisional": put(
            "flows.cryptokeyhole.btc_etf_open_day_provisional",
            None if latest_conflict else lf["open_day"],
            "summary",
            "ESTIMATED",
            lf["open_day_ts"],
            "us_spot_btc_etfs_partial_day",
            missing_reason="no_open_day_reported" if (err_latest is None and not latest_conflict and lf["open_day"] is None) else latest_missing,
            conflict_reason=latest_conflict,
            extra_notes=["Rows: [day_utc, net_flow_btc, net_flow_usd, reported_funds, total_funds]. Partial day until all funds report."],
        ),
        "flows.cryptokeyhole.btc_etf_top_funds": put(
            "flows.cryptokeyhole.btc_etf_top_funds",
            None if latest_conflict else lf["top_funds"],
            "rows",
            "OBSERVED",
            lf["day_ts"],
            "us_spot_btc_etfs_by_fund",
            missing_reason=latest_missing,
            conflict_reason=latest_conflict,
            extra_notes=["Top 8 funds by holdings BTC: [ticker, holdings_btc, flow_btc, as_of_day]."],
        ),
    }
