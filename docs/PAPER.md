# M1: BTC Master Data Packet Hub & MCP — All About M1 (Architecture & Contract Paper)

**Document Type:** Technical Architecture & Specification Paper  
**System:** M1: BTC Master Data Packet Hub & MCP (`master_packet_v1`, v1.0.0)  
**Repository:** `https://github.com/aikeluargalee-tech/M1-btc-master-data-packet-hub`  
**Live Viewer:** `https://aikeluargalee-tech.github.io/M1-btc-master-data-packet-hub/`  
**Live JSON Feed:** `https://aikeluargalee-tech.github.io/M1-btc-master-data-packet-hub/data/master_packet_v1.json`  
**Live JSON Schema:** `https://aikeluargalee-tech.github.io/M1-btc-master-data-packet-hub/schema/master_packet_v1.schema.json`  
**Reference Cloud Snapshot:** `Pack #40` (`7d22e29`, `2026-12-28 02:31:13 UTC` / `2026-12-28 10:31:13 SGT`, `414` indexed metrics, Footprint-free M1.1)  
**Date:** 2026-12-28 UTC / 2026-12-28 SGT (UTC+8)  
**Author:** Aikeluargalee  

---

## Abstract

**M1: BTC Master Data Packet Hub & MCP** (`M1-btc-master-data-packet-hub`) is a standalone, zero-API-key, pure Python 3.11+ standard-library telemetry collector, normalizer, static GitHub Pages viewer, and read-only Model Context Protocol (MCP) facade for Bitcoin spot structure, order-flow context, derivatives, options, US spot BTC ETFs, on-chain metrics, stablecoin flows, macro indicators, network health, and regulatory/technical RSS feeds. Designed as the canonical data packet backbone (`master_packet_v1`) for downstream analytical workflows and AI prompts, M1 separates *data acquisition and normalization* from *discretionary interpretation*. Every metric emitted by M1 is enclosed in a strict envelope recording value, unit, source, epistemic classification (`OBSERVED`, `DERIVED`, or `ESTIMATED`), dual `UTC` and `SGT (UTC+8)` timestamps, age in hours, and fail-closed health status (`OK`, `STALE`, `MISSING`, or `CONFLICT`). M1 prohibits silent vendor averaging, missing-value zero substitution, judgemental market labels inside telemetry, and dependence on external intermediate dashboard projects.

---

## 1. Purpose & Non-Negotiable Architectural Constraints

Quantitative and AI-assisted BTC analysis routinely degrades when data collection, cross-vendor reconciliation, timezone handling, and interpretive commentary are tangled inside ad-hoc scripts. M1 resolves this by establishing a deterministic, schema-validated telemetry layer governed by six invariant rules:

1. **100% Standalone Direct Collection (Zero Intermediate Dependencies):**
   M1 collects telemetry directly from public HTTPS primary APIs and RSS/Atom feeds with zero API keys and zero dependency on upstream dashboard repositories (`test_zero_upstream_project_dependencies` enforces absence of external intermediate project identifiers across runtime code, config, schema, CI, and UI).
2. **Pure Python 3 Stdlib Core Runtime:**
   `pyproject.toml` declares `requires-python = ">=3.11"` and `dependencies = []`. All HTTP fetches (`fetcher.py`), closed-bar indicators (`indicators.py`), intraday `1m` aggregation (`intraday.py`), XML/RSS parsing (`news.py`), ETF & liquidation collectors (`etf.py`, `keyhole.py`), schema assembly (`normalize.py`), read-time projection (`freshness.py`), cross-checks (`crosscheck.py`), neutrality scanning (`neutrality.py`), and CLI commands (`cli.py`) run strictly on the Python 3 standard library. Optional extras are isolated to `[project.optional-dependencies]` (`mcp = ["mcp>=1.12,<2"]` and `dev = ["pytest>=8", "jsonschema>=4.21"]`).
3. **Standardized Metric Envelope (`master_packet_v1`):**
   Every metric conforms to `$defs/metric_envelope` in `schema/master_packet_v1.schema.json`, carrying `value`, `unit`, `source`, `epistemic_class`, `as_of_utc`, `as_of_sgt`, `age_h`, and `status`, plus optional `scope`, `cadence`, `reason`, `reason_detail`, `notes`, and `verbatim_upstream_text`.
4. **Fail-Closed Semantics & Strict Non-Blending:**
   Multi-venue values (Binance, OKX, Deribit, Coinbase, Kraken; `mempool.space` vs `blockstream.info`) stay strictly separated in distinct keys (`non_blending_policy: "STRICT_SEPARATE_VENDORS"`). Missing or out-of-bounds values remain `null` (`MISSING` or `CONFLICT`) rather than defaulting to `0`, and stale metrics remain flagged `STALE`. Faults are isolated per spoke so unaffected spokes continue reporting `OK`.
5. **Zero Judgement Words in Telemetry:**
   M1 emits factual numbers and source-attributed headlines only. `neutrality.py` enforces zero directional/prescriptive terms across telemetry strings while preserving factual microstructure phrases (`taker buy`, `taker sell`) and verbatim RSS headlines marked `verbatim_upstream_text: true`.
6. **Mandatory Dual `UTC` and `SGT (UTC+8)` Timezone Pinning:**
   All machine and UI timestamps are explicitly pinned in `timefmt.py` (`UTC = dt.timezone.utc`, `SGT = dt.timezone(dt.timedelta(hours=8), name="SGT")`) and displayed in both `UTC` and `SGT` (`Asia/Singapore` / `UTC+8`). Generic OS/browser timezone labels and non-`UTC`/`SGT`/`MYT` zone abbreviations are forbidden.

---

## 2. System Architecture

M1 decouples automated collection, canonical validation, human copy-ready inspection, and agentic tool access:

```text
  Public HTTPS Primary Feeds (Zero API Keys)
  ├── Binance Vision Spot (data-api.binance.vision) ──────┐
  ├── OKX Spot (books-full sz=5000) + Swap/OI/Taker ──────┤
  ├── Deribit Perp, DVOL & Options Chain ─────────────────┤
  ├── Coinbase & Kraken Spot + USDT/USD Peg Canary ───────┼──► Core Collectors (7 spokes)
  ├── mempool.space + blockstream.info Tip Canaries ──────┤    + Companion 1m Archive (data/history_1m.json)
  ├── CoinMetrics, DeFiLlama, Alt.me, Yahoo, FRED CSV ────┤         │
  └── 6 Official & Market RSS/Atom Feeds ─────────────────┘         │
                                                                    ▼
  Optional CC BY 4.0 Feeds (exempt from required gaps)     indicators.py + intraday.py
  ├── CryptoKeyhole US Spot BTC ETFs (etf.py, 10 metrics)  zones.py + profiles.py + interactions.py
  └── CryptoKeyhole Liquidation Bundle (keyhole.py, 3)     confluence.py + levels.py + profile_links.py
                                                                    │
                                                                    ▼
                                                           normalize.py + freshness.py +
                                                           crosscheck.py + neutrality.py
                                                                    │
                                 ┌──────────────────────────────────┴───────────────────────────────┐
                                 ▼                                                                  ▼
                 data/master_packet_v1.json                                     schema/master_packet_v1.schema.json
                 (pack_no, sha256 content_hash, 8 sections, 414 metrics)        (JSON Schema Draft 2020-12)
                                 │
            ┌────────────────────┼────────────────────────┐
            ▼                    ▼                        ▼
     GitHub Actions         index.html              btc_packet_hub.mcp_server
     cron ":41 * * * *"     Pages Static UI         Read-only stdio FastMCP
     + workflow_dispatch    Copy data packet        get_snapshot / get_metric /
     (optional Worker in    Copy Compact JSON (LLM) get_health / list_metrics
      scheduler/ unused)    Copy JSON + Dual Alerts
```

---

## 3. Complete 8-Section & Collector Inventory (414 Indexed Metrics)

Verified against cloud `Pack #40` (`7d22e29`, `2026-12-28 02:31:13 UTC` / `2026-12-28 10:31:13 SGT`, `content_hash = sha256:afa2017714237f434d75fde22c33b9da0b5704507cb753a2ae074344ef280a57`, `hub_status = "DEGRADED"`, `operating_state = "NORMAL"`):

### 3.1 Seven Core Spokes

| Spoke Key | Upstream Primary Source(s) | Verified `Pack #40` Counts | Core Telemetry Scope |
| :--- | :--- | :---: | :--- |
| `binance_spot` | `data-api.binance.vision` | `255 OK` | Closed `1m`/`15m`/`1h`/`4h`/`1d`/`1w` OHLCV, SMA/EMA, Wilder RSI/ATR/ADX, `1D`/`1W` MACD & regular divergences, 30d realized vol, rolling VWAP, Spot CVD (`15m`–`30d`), rolling 24H summary, `interval_delta_24h`, L2 depth bands (`±0.5%`/`±1%`/`±2%`), spot-relative 5-TF S/R zones + `body_cross` interactions, 24H/7D/30D volume profiles, anchored profiles & confluence, closed `1m` engine, CCAM (`1h`/`4h`/`1d`), EAC, **plus 11 neutral M1.1 metrics**: `h4_atr14_pct`, `h4_atr14_pctl_120b`, `m15_atr14_usd`, `best_bid_usd`, `best_ask_usd`, `spread_usd`, `spread_bps`, `m15_delta_zscore_20b`, `m15_body_to_atr_ratio`, `usdc_usdt_price`, `usdt_peg_deviation_bps` (zero Footprint keys). |
| `okx_market` | OKX Public v5 REST API | `42 OK` | `BTC-USDT` spot + full L2 depth via `/api/v5/market/books-full?instId=BTC-USDT&sz=5000` (`±0.5%`/`±1%`/`±2%` complete), `BTC-USDT-SWAP` ticker, OI + `5m`/`1h`/`4h`/`24h` deltas, funding + percentile, Perp CVD (`5m`–`30d`), L/S account ratio, matched positioning summary (`15m`/`1h`/`4h`/`24h`), and closed `1m` swap bars (`trades: null`, never fabricated `0`). |
| `deribit_options` | Deribit Public v2 JSON-RPC | `24 OK` | `BTC-PERPETUAL` ticker/funding, DVOL 1D index + 1y percentile + IV-RV spread, ~25-delta Black-Scholes wing skew (`opt_25d_wing_skew_vol_pts` / detail), per-expiry options summary, aggregate put/call OI & ratio, ATM IV, max pain, largest expiry. |
| `spot_venues` | Coinbase Exchange & Kraken Public APIs | `11 OK` | Coinbase `BTC-USD` ticker + 24h rolling 1h-candle premium vs Binance, Kraken `XBTUSD` spot ticker, and Coinbase/Kraken USDT/USD peg stability canary (`spot_flow.stable_peg.usdt_status`). |
| `bitcoin_network` | `mempool.space` & `blockstream.info` | `19 OK` | Fee estimates, mempool tx/vbyte backlog, difficulty adjustment progress, network hashrate, and Blockstream tip height/hash dual canary. |
| `onchain_macro` | CoinMetrics Community, DeFiLlama, Alternative.me, Yahoo Finance, FRED CSV | `31 OK / 6 STALE / 5 MISSING` | CoinMetrics MVRV, derived realized price, active addresses, daily issuance *(intermittent upstream API gaps fail closed as `MISSING`)*; DeFiLlama stablecoins; Alternative.me numeric Fear & Greed only; Yahoo `DXY`/`US10Y`/`VIX`/`SPX`/`Gold` + 60d corr + 252d Z52; FRED public CSV (`DFII10`, `WALCL`, `WTREGEN`, `RRPONTSYD`, `BAMLH0A0HYM2`, `ECBDFR`, Fed target lower/upper, CPI MoM/YoY/prior YoY, PCE YoY, Core PCE YoY; weekend/holiday `tradfi_bday` lag surfaces transparently as `STALE`). |
| `news_rss` | 6 Public RSS/Atom Feeds | `7 OK` (`25` recent, `6` future-scheduled) | `fed_press`, `sec_press`, `bitcoin_core`, `bitcoin_optech`, `cloudflare_status`, `coindesk_rss` parsed via stdlib XML; headlines marked `NOT_VERIFIED_BY_COLLECTOR` and separated from future-dated scheduled items. |

### 3.2 Optional CC BY 4.0 CryptoKeyhole Modules (Exempt from Required Hub Gaps)

Both modules cite CryptoKeyhole under **CC BY 4.0** (`https://cryptokeyhole.com/terms/`, updated 22 Dec 2026) and fail closed without degrading required hub status:

* **US Spot BTC ETF Collector (`src/btc_packet_hub/collectors/etf.py`, `2 OK / 8 STALE` in `Pack #40`):**
  Emits `flows.cryptokeyhole.btc_etf_*` in `sections.flows` from `/api/v1/etfs/{latest,flows,funds}?asset=BTC`:
  `total_holdings_btc`, `total_aum_usd`, `net_flow_1d_btc`, `net_flow_1d_usd`, `net_flow_5d_usd`, `net_flow_20d_usd`, `net_flow_cum_usd`, signed `flow_streak_days`, `open_day_provisional` (`ESTIMATED`, partial fund reporting), and `top_funds` (top 8 funds by holdings BTC). Holiday/weekend gaps beyond `120h` (`tradfi_bday`) mark daily series `STALE` transparently without affecting required spoke health.
* **Liquidation Bundle (`src/btc_packet_hub/keyhole.py`, `3/3 OK` in `Pack #40`):**
  * `derivs.cryptokeyhole.btc_model`: current BTC perpetual OI model (`11` levels in `Pack #40`, ±15% around provider reference, 15-min expiry, quarantine & revision protection, machine-readable `reason_detail` codes on `invalid_model`).
  * `derivs.cryptokeyhole.btc_liq_summary`: totals, short/long ratio, nearest & largest cluster per side, `reported_events_24h`, and explicit `timeframe_scope: "current_oi_identical_across_24h_3d_7d_30d"`. Fail-closed: returns `value=None` whenever `btc_model` is `CONFLICT`/`STALE`/`MISSING`.
  * `derivs.cryptokeyhole.btc_model_accuracy_30d`: trailing 30d realized vs estimated calibration from free keyless `/api/v1/liquidation-levels?asset=BTC`.
  * *Verified empirical timeframe truth:* Live comparison of CryptoKeyhole `24h`, `3d`, `7d`, and `30d` responses confirmed `near`, `far`, `big`, `tot`, `cum`, and `odds` are **100% identical** (`3d`/`7d`/`30d` only widen historical chart lookback). `90d`/`1y` and multi-day realized liquidation series require a paid Plus plan; M1 never fabricates duplicate `7D`/`30D` cluster keys.

### 3.3 The Eight Packet Sections

`structure`, `spot_flow`, `derivs`, `onchain`, `flows`, `macro`, `network`, and `news` — indexed under `metrics_index` as JSON Pointers (`/sections/<section>/<key>`). Order-flow context intentionally stays split across `spot_flow` (spot CVD, L2 depth, absorption, `1m`/CCAM/EAC) and `derivs` (perp CVD, OI deltas, funding, positioning summary) rather than blending spot and perpetuals into one combined section.

---

## 4. Microstructure, Intraday `1m` Archive & Closed-Bar Computations

* **Closed-Bar Enforcement (`indicators.py`, `intraday.py`):** Candlestick parsers discard any in-flight candle where `close_ts > int(now_ts)`, preventing intra-bar repainting.
* **Spot & Perp CVD Without Silent Blending:** Binance Spot CVD (`15m`–`30d`) and OKX `BTC-USDT-SWAP` Perp CVD (`5m`–`30d` via `taker-volume-contract?unit=0`) stay strictly separate.
* **Companion Rolling `1m` Archive (`data/history_1m.json`):** Stores rolling 48h closed `1m` bars (`2,696` Binance + `1,796` OKX bars in `Pack #40`) plus `3` persisted `eac_events`, powering `3m`/`5m`/`15m` aggregation (`dropped_edge_partial` vs `dropped_internal_gap`), Close-Window Anomaly Monitor (**CCAM**: `1h`, `4h`, `1d`), and 60-minute Event-Anchored Clock (**EAC** → `operating_state: "OBSERVATORY_ONLY"` when unresolved events exist).
* **Technical & Macro Statistics:** Pure-Python `sma`, `ema`, `wilder_rsi`, `wilder_atr`, `wilder_adx`, MACD (`12/26/9`), regular divergences, `realized_vol_30d`, `rolling_vwap`, `absorption_proxies`, `percentile_rank`, `pearson_corr`, and `z_score_last`. See the deep-dive sections below and [LEVELS.md](LEVELS.md), [ZONES.md](ZONES.md), [INTERACTIONS.md](INTERACTIONS.md), and [CONFLUENCE.md](CONFLUENCE.md).

---

## 5. Contract (`master_packet_v1`), Health Rollup & Cross-Checks

### 5.1 Envelope, Precedence & Read-Time Freshness

In `src/btc_packet_hub/envelope.py`, `make_metric` evaluates status in strict fail-closed precedence:

$$\text{CONFLICT} \;\longrightarrow\; \text{MISSING} \;\longrightarrow\; \text{STALE} \;\longrightarrow\; \text{OK}$$

* `CONFLICT`: Domain bounds failure (`normalize.py`), dual-source contradiction, future skew > `future_skew_s = 600` seconds, or invalid model validation (with `reason_detail` in `keyhole.py`).
* `MISSING`: `value` is `None` or non-finite (`is_finite_number` / `num_or_none`).
* `STALE`: `age_h` exceeds `config/contract_v1.json` `metric_max_age_h` (`ck_model: 0.25`, `closed_1m: 0.5`, `closed_3m: 0.5`, `closed_5m: 0.75`, `closed_15m: 1.5`, `live_snapshot: 2.0`, `news_cycle: 2.0`, `closed_1h: 4.0`, `closed_4h: 10.0`, `closed_1d: 52.0`, `onchain_daily: 96.0`, `tradfi_bday: 120.0`, `weekly: 240.0`, `monthly: 1800.0`).
* **Read-Time Projection (`freshness.py`):** CLI, MCP, and the browser dashboard re-evaluate age at read time without rewriting or rehashing the saved packet. `tests/test_viewer_freshness.py` enforces exact parity between `index.html` expiry limits and `config/contract_v1.json`.

### 5.2 Spoke Health Rollup

`normalize.py` separates **collection success** (`collection_status`: `OK|DEGRADED|OFFLINE`) from **data completeness** (`completeness_status`: `COMPLETE|INCOMPLETE`) on every `spokes.<name>`. Required metric gaps (`MISSING`/`STALE`/`CONFLICT`) downgrade `spokes.<name>.status` to `DEGRADED` with `required_metric_gaps:<n>`. Explicitly optional metrics (`source` starting with `cryptokeyhole:`, disabled `derivs.hyperliquid.*`, and empty legacy fractals) remain exempt.

### 5.3 Deterministic Hashing, Observation Bounds & Cross-Checks

* `content_hash` (`sha256:...`): hashes normalized metric content excluding volatile wall-clock fields. `pack_no` increments only when `content_hash` changes (`upstream_unchanged: false`).
* `observation_time_range`: scans all 8 sections for true oldest/newest observation timestamps (`UTC`/`SGT`).
* `crosscheck.py`: runs 5 non-blending checks (`spot_binance_vs_okx`, `spot_binance_vs_coinbase`, `spot_binance_vs_kraken`, `funding_okx_vs_deribit`, `spot_cvd_1h_15m_vs_1h`), surfacing divergences under `cross_checks` without averaging primary values.

---

## 6. Operational Surfaces: Security, CLI, Pages UI, CI & Read-Only MCP

### 6.1 Transport & Network Security Hardening (`fetcher.py`)

`validate_public_https_url` rejects non-HTTPS schemes, credentials in URLs, loopback/link-local/private hosts, and malformed destinations. HTTP fetches enforce `HTTP_TIMEOUT_S = 12`, `MAX_RESPONSE_BYTES = 8_000_000`, `MAX_ATTEMPTS = 3`, and bounded retries on `{429, 500, 502, 503, 504}`. Files persist safely via `write_json_atomic`.

### 6.2 CLI & GitHub Actions Automation

* CLI entrypoint (`btc-packet-hub` / `PYTHONPATH=src python -m btc_packet_hub`): `build`, `validate`, `health`, `get-metric`.
* `.github/workflows/build.yml`: Runs on `ubuntu-latest` (Python `3.11`) via `cron: "41 * * * *"` (best-effort on GitHub's free schedule queue — observed ~4–6 runs/day) and manual `workflow_dispatch` (~50–70s runtime), committing `data/master_packet_v1.json` and `data/history_1m.json` with rebase-and-retry push. An optional, unactivated Cloudflare Worker hourly dispatcher lives in `scheduler/cloudflare-worker/` for users who ever want guaranteed 24/24 hourly cadence.

### 6.3 Static Pages UI (`index.html`) & Copy Layer

* **Three Copy Modes:** `Copy data packet` (curated Markdown summary), **`Copy Compact JSON (LLM)`** (minified `INCOMPLETE_COMPACT_DERIVATIVE` with lossless `meta_legend` + `note_text` interning, exact UTF-8 byte counter, `< 180,000 B` fresh / `< 205,000 B` stale 6h — `Pack #40` measures **`171,648 B` (`167.6 KiB`)** fresh / **`185,293 B` (`181.0 KiB`)** stale 6h after M1.1 updated `isBloatedStructureKey()` to omit `structure.binance.profile.*.history` and legacy `structure.binance.sr.(h1|d1).(pivot|crossed)_(high|low)` raw arrays from the compact derivative while preserving 100% in `master_packet_v1.json` & MCP), and `Copy JSON` (canonical full pretty JSON for scripts/files).
* **Auto-Refresh & Isolated Warnings:** Visible tabs auto-refresh every 5 minutes and on tab return without replacing newer packets with older ones. `#collection-health-host` (`COLLECTION DELAYED` when age > `2.0h`) and `#error-host` (HTTP/network/parse failures) persist independently.

### 6.4 Phase 2 Read-Only MCP Server (`mcp_server.py`)

`PacketService` and `build_mcp_server` expose read-only `stdio` `FastMCP` bindings annotated with `ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)`, logging diagnostics strictly to `stderr`:
* Tools: `get_snapshot(section=None)`, `get_metric(key)`, `get_health()`, `list_metrics(section=None, prefix=None, status=None)`
* Resources: `packet://master/v1`, `packet://master/v1/health`

---

## 7. Verification Summary & Known Scope Boundaries

* **Automated Test Suite (`tests/`):** **`172` pytest tests** covering collectors, M1.1 neutral metrics & zero-Footprint regression (`tests/test_m1_1_metrics.py`), ETF & liquidation bundles, multi-TF S/R zones/interactions/confluence, volume profiles/distribution/migration, intraday `1m`/CCAM/EAC, integrity/freshness parity, banner isolation, compact JSON UTF-8 & lossless legend round-trip, fail-closed isolation, security hardening, MCP service, neutrality lint, zero upstream project dependencies, JSON Schema Draft 2020-12, and pinned `UTC`/`SGT` formatting.
* **Known Scope Boundaries (Current Release `v1.0.0` / M1.1):**
  1. **REST Snapshot Backbone — Intentionally Footprint-Free (`M1` vs `M2`):** M1 captures slow hourly & snapshot context (`414` metrics: `5m`–`30d` CVD, L2 bands, `1m` OHLCV, volatility, top-of-book spread, and `USDC/USDT` peg). Real-time `1m / 5m / 15m / 30m / 1H` WebSocket `aggTrade` Footprint ladders and continuous DOM pulling/reloading are intentionally delegated to the dedicated sibling hub **`M2` (`M2-btc-footprint-hub`)**, keeping M1 clean, fast (`~1m21s` Actions runtime), and strictly hourly.
  2. **No Longitudinal Time-Series Query API (`get_history`):** Exposes point-in-time `master_packet_v1.json` snapshots plus 48h `data/history_1m.json` and Git commit history.
  3. **GitHub Actions Free Cron Cadence:** Built-in `schedule` runs best-effort (~4–6 runs/day, `4–7h` gaps observed); use manual `workflow_dispatch` for immediate fresh builds (or activate the optional Cloudflare Worker).
  4. **External Optional API Variability:** CryptoKeyhole's 15-min liquidation model expires between hourly/manual builds and occasionally returns `aggregate_mismatch` (`CONFLICT`, safely quarantined). Free CoinMetrics Community API occasionally returns timeouts (`onchain.coinmetrics.*` `MISSING`). Hyperliquid exposure remains intentionally disabled.
  5. **Optional MCP Extra:** `PacketService` runs in pure stdlib; launching the live `btc-packet-mcp` `stdio` server requires `pip install -e ".[mcp]"` (`mcp>=1.12,<2`).
  6. **RSS Headline Grounding:** News items remain `NOT_VERIFIED_BY_COLLECTOR` verbatim feed text.

### Advanced S/R structural snapshots

The Binance collector adds [five-timeframe zone evidence](ZONES.md) using the
existing requests. The clock-gated constructor in `zones.py` separates frozen
closed versions from live ranking. See the linked field definitions for the
input budgets, aggregation, volatility formula, coverage and replay limits.

### Advanced S/R interactions

[Bounded chronological replay](INTERACTIONS.md) reconstructs independent frame
observations using frozen pre-open zone versions and no persisted counters.

### Advanced S/R source attribution

[Source groups and delivery](CONFLUENCE.md) link shared candle extrema and
flag uncertain attribution. Summary and expanded rows use the existing
packet, Pages and read-only service. No scheduled retrieval changes.

### Rolling volume profile coverage

The Binance BTCUSDT collector now requires every UTC hour in [cutoff − N hours,
cutoff), with cutoff the build clock floored to the hour and N of 24, 168 or
720. It reuses S/R slot validation and the existing volume allocation, 100 USD
bins and 70% value area. Legacy POC, VAH and VAL keys remain DERIVED USD
scalars. As-of now uses the exclusive last covered end instead of bar open.
Partial profiles are null with reasons. Missing the latest hour never shifts
the window. Invalid slots or contradictory duplicate rows conflict only where
required. Profiles and S/R share the same exact-repeat
policy. Identical copies count once. Zero BTC is a usable observation, but zero total BTC leaves
levels undefined.

Each structure.binance.vp24h_coverage, vp7d_coverage or vp30d_coverage list
contains expected count, usable count, first usable open, last usable end,
requested end, resolution seconds, identical repeats, zero-volume slots and
result. Times are UTC epoch seconds with exclusive ends. Null means no
covered time. The coverage envelope dates the latest valid input and uses
the existing closed_1h freshness threshold, even when the requested levels
are MISSING. Inspect the result independently of input freshness. Archived
packets without these rows cannot establish coverage.

### Rolling distribution and volume nodes

The same bounded allocation primitive serves the legacy levels, S/R and new
`structure.binance.profile.{vp24h,vp7d,vp30d}.` rows. All are DERIVED
candle approximations. Individual trade prices are unknown. Each new group
uses the exact window, source, cutoff and validation policy above.

* `stats` is [method, UTC start, exclusive end, resolution seconds, width
  USDT, target fraction, input BTC, allocated BTC, allocated minus input BTC,
  value-area BTC, achieved fraction]. Times are epoch seconds. Method
  `binance_hourly_uniform_v1` allocates each candle's BTC equally across
  integer indices floor(low/100) through floor(high/100), inclusive.
  An exact high edge enters the next bin and a zero range occupies one.
  Reject spans above 2,048 bins including gaps or more than 250,000 total
  candle-bin updates before allocating. These caps bound serialized size
  and repeated replay work. Require finite nonnegative BTC and conservation
  within max(1e-12 BTC, 1e-10 × larger total).
* `bins` lists [lower, exclusive upper, BTC, fraction, state] in ascending
  order. State is allocated, zero for only zero-volume observations, or
  gap for no candle touching that bin. Only positive bins enter selection.
  Lower wins equal POC maxima. Expand from POC to the larger adjacent
  populated bin, upper on ties, until at least 70% is covered. Keep whole
  bins. POC is the midpoint, VAL and VAH the outer edges. Retain binary64
  calculation precision and round published levels to cents using Python
  round. The 100 USDT grid yields integral endpoints and midpoints.
* `nodes` lists [HVN or LVN, lower, exclusive upper, midpoint, BTC,
  window fraction, contains POC]. Merge consecutive exactly equal bins
  into one plateau. Compare with one immediate positive bin on each side,
  without smoothing. A peak requires both neighbors at most 80% of its
  height. A trough requires its height at most 80% of each neighbor.
  This symmetric 20% contrast suppresses minor ripples. Separate same-kind
  extrema require at least one intervening bin. Exclude edges, zero bins
  and gap-adjacent candidates. Return all qualifying plateaus in price order,
  including [] if none. This is an engineering convention, without calibration
  to historical outcomes.

Zero-total windows retain measured zero totals and bin states with null
fractions, levels and node result. Missing or conflicting windows have no
distribution. Inspect the details through Copy JSON or PacketService using
`list_metrics(prefix="structure.binance.profile.")` and
`get_metric("structure.binance.profile.vp7d.nodes")`.

### Same-window migration and anchored volume profiles

For each rolling group under `structure.binance.profile.`, `history` contains
25 chronological rows [exclusive UTC end, POC USDT or null, usable hours,
result]. Rebuild from the same deduplicated hourly observations at each of
the last 25 hourly boundaries, never using a later bar. Each observation
uses the same window length, method and grid. The envelope dates the latest
input for the current calculation. Check each row's result separately.
`move_1h` and `move_24h` give [earlier end, current end, earlier POC,
current POC, signed USDT change, percent, signed bins]. Use current minus
earlier, 100 times that difference divided by positive earlier POC, and
difference divided by the 100 USDT grid width. Missing comparison inputs
do not invalidate today's profile. The longest pair requires 744 hours,
within the existing 750-row request. No history is appended or persisted.

`anchor_4h_high`, `anchor_4h_low`, `anchor_1d_high` and `anchor_1d_low`
under the same prefix use the latest eligible confirmed pivot of that side
from `structure.binance.sr.zones.points`. Preserve every tied centre's identity,
selecting latest confirmation then latest origin. A pivot is eligible at
the exclusive close of its third right-hand bar. Begin at the pivot candle's
open, with native 4h or 1d origin precision. Include every hourly candle
from that open to the common closed cutoff. This is a distribution, separate
from anchored VWAP. A changed ID starts a distinct measurement.

* `anchor` gives [frame, side, ID, pivot USDT, origin/profile start,
  confirmation, requested end, step seconds, hourly coverage, result].
  Times are UTC epoch seconds. Hourly coverage uses the rolling layout.
  Metadata records the latest contributing boundary. Check result and
  dependent envelopes for availability.
* `levels` contains [POC, VAH, VAL] in USDT. The same `stats`, `bins` and
  `nodes` layouts apply, including total base BTC, method and limits.
* No confirmed pivot in a complete search yields empty lists. A missing
  or conflicting native search, unavailable hourly origin, gap or invalid
  volume leaves dependent measurements unavailable with reasons. Preserve
  identified pivot metadata even when the data does not reach its origin.
  No fallback, truncation, extra requests or substitution.

### Volume profile links to frozen S/R versions

`structure.binance.overlap.` has seven lists keyed by vp24h, vp7d, vp30d
and the four anchor tags. Each row is [profile tag, pivot ID or null,
POC/VAH/VAL/HVN/LVN, lower, upper, profile start, profile exclusive end,
zone version ID, zone lower, zone upper, zone evaluation, distance, relation].
Times are UTC epoch seconds. Join to `structure.binance.sr.zones.bounds`
by version. Use `structure.binance.profile.` for bin and anchor provenance.
A point has identical edges. For price proximity only, touching edges count
as contact. Distance in USDT is max(0, zone low − band high, band low − zone
high). Zero means overlap. A positive separation through 100 USDT means
near, one native bin. Retain every qualifying pair. Price rounding to cents
follows the comparison. Results are ESTIMATED because zones include
candle-derived approximations. Check zone completeness in notes and read
the underlying input statuses. [] means no qualifying pair among available
inputs or no confirmed anchor. Null indicates unavailable dependent evidence.

All profiles share Binance BTCUSDT hourly inputs. Overlapping input seconds
are max(0, min(end times) − max(start times)). Equal POCs retain their
separate labels and times. Never sum shared volume or count these references
as independent evidence. No additional zones or event counters are created.

For historical comparison set the collector clock to the event bar's **open**.
Use the latest completed UTC quarter-hour for zones and the hour containing
that cutoff for the exclusive profile end. Thus the profile ends 0, 15, 30 or
45 minutes before zone evaluation. No other skew is accepted. Reconstruct
from retained primary candles with original warm-up coverage. Never join
today's profile to a historical visit. With a captured Binance raw dictionary
and UTC epoch seconds t, the following requires no network.

```python
from btc_packet_hub.collectors.spot import collect_binance_spot
from btc_packet_hub.normalize import load_contract
metrics = collect_binance_spot(t, load_contract(), raw_override=raw)[1]["structure"]
links = {k: v for k, v in metrics.items() if k.startswith("structure.binance.overlap.")}
```

### Optional 15-minute resolution comparison

From the repository root run `PYTHONPATH=src python tools/profile_study.py --capture ../vp4-raw.json > ../vp4-study.json`
once or use `--replay ../vp4-raw.json` without network access. The study is
outside the collector and workflow. It uses one 40-day UTC range, one 960-row
hourly page and four contiguous 960-row 15m pages. Check every opening and
inclusive closing millisecond against the requested slots. Retry one failed
page once, then exclude it from coverage. Three cutoffs spaced five days
apart share some history. For each cutoff compare the same 24H, 7D and 30D
periods. Differences are 15m minus 1h. Node overlap reports intersection,
union and Jaccard fraction of matching price bins separately by node type.
An empty union has no fraction. Detail bytes measure compact JSON for bins,
nodes and levels only. Compute times exclude retrieval. Missing rates refer
to scheduled comparisons, including failures.

The 23 December 2026 02:00 UTC / 10:00 SGT capture had 9/9 matched pairs,
no BTC total differences and two POC differences. The latest 24H POC rose
three bins and the latest 30D POC fell two bins when using 15m candles.
The samples measure sensitivity, without a trade-level benchmark. Retain the
hourly default for comparability and bounded production retrieval.

### Profile summary and quality

Legacy price envelopes retain the USD label for BTCUSDT. All new price
coordinates and distances are USDT. Profile end is exclusive. Compare
the last usable input with the required cutoff. Anchor origin and
confirmation describe historical events, while hourly coverage describes
freshness. A stale dependency withholds links as MISSING with its original
clock and reason. CONFLICT takes priority over MISSING, then STALE.
Incomplete zone catalogues withhold all dependent links. Independent
shorter profiles remain visible. Inspect sr.zones.missing for the causes.

Viewer and compact export select up to three available nodes and three
links independently across the seven profiles. Links prioritize actual
overlaps before nearby bands. Within each group use ascending distance from
OK spot to profile band (zero inside). Equal distances retain rolling
24H/7D/30D then 4H high/low and 1D high/low order and packet row order.
Omissions count only available rows. Without OK spot all available rows
are omitted. For old packets, coverage is unverified. Expand the metric
lists or use raw JSON or MCP to inspect every bin, history and version.

### Optional BTC liquidation exposure disabled

`derivs.hyperliquid.btc_liquidation_exposure_usd` is an indexed MISSING
capability marker. DERIVED describes M1's local availability decision.
The USD value, observation clocks and age are null. No provider is queried.
Only the disabled marker from `m1:optional_capability_disabled` with reason
`optional_disabled_no_verified_redistributable_market_wide_source` is
excluded from required gaps. Check the metric even when the hub is OK.

CoinMarketCap describes a current [map](https://coinmarketcap.com/charts/liquidation-map/?type=exact&coin=bitcoin)
and [history](https://coinmarketcap.com/charts/liquidation-heatmap/?type=exact&coin=bitcoin)
of conditional Hyperliquid exposure. Its [keyless reference](https://coinmarketcap.com/api/documentation/pro-api-reference/keyless-public-api)
does not list either distribution. [Website terms](https://coinmarketcap.com/legal/terms/)
restrict extraction and redistribution. Hyperliquid's
[account state](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals)
and [archives](https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data)
do not establish bounded synchronized market-wide coverage.
Reopen source review before enabling any numerical data. Require explicit
automation and republication permission, market identifiers, source time,
reference price, both sides, magnet selection, totals, and reconciled bands
and intervals in all three histories. Never infer exposure from Binance
prices, traded volume, order books or executed liquidations.

### Integrity and effective health

The canonical packet is a build snapshot. CLI health, get-metric and MCP
add a read-time `current` projection. Use its hub_status, complete and
required_issues for effective health. Cross-checks are at-build comparisons only. MCP list_metrics filters
and returns effective status, retaining the original in build_status. The viewer refreshes the projection each minute and on
summary copy. Copy JSON preserves the downloaded text. Collection is the
collector's common cycle clock, also used as observation for untimestamped
ticker/book snapshots. Expiry is observation plus metric_max_age_h, or
built_at plus max_age_h for spokes. Equality is still valid. Fresh reads
never clear an existing fault. Optional disabled exposure remains MISSING.
Read-time expiry never changes sequencing or the stored hash.

Binance legacy scalar candle observations use the exclusive close boundary.
The rolling four-quarter CVD stays independent. Only spot_cvd_1h_aligned_btc
uses the four slots ending at the native closed UTC hour for reconciliation.
OKX uses BTC-USDT-SWAP contract taker volume in crypto (unit 0), with 1D
opening at midnight SGT. A missing four-quarter series may use an explicitly
labelled native 1H fallback. Never compare this to Binance spot.
Book coverage rows list reference mid, two edges, outer bid and ask, and
independent reach flags. Insufficient sides and full-band imbalance are
null. Zero denominator has no defined imbalance. Missing bands can degrade
the build even when ticker collection succeeds.

Coinbase premium needs 24 matched UTC hours. RV needs 31 closes and yearly
rank needs 395 for 365 rolling samples. DVOL uses 365 closed UTC days for
rank. Funding requires verified 8h spacing and 100 consecutive settled
observations for percentile. Compare the upcoming OKX fundingRate forecast
with historical realizedRate only. Missing actuals break coverage. CoinMetrics and stablecoin changes require
calendar slots through both endpoints. Macro correlation and gold ratios
require 60 returns and 252 ratios respectively on matched session dates.
Options coverage validates returned unique instruments, both sides and OI.
It cannot establish exchange-wide completeness without an instrument roster.
