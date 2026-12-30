# M1 Owner Notes & Reminders

**Last Updated:** 2026-12-28 UTC / 2026-12-28 SGT (UTC+8)  
**System:** M1: BTC Master Data Packet Hub & MCP (`master_packet_v1`, v1.0.0 — Footprint-free)  
**Current Reference State:** Cloud `Pack #41` (`eb1ee82`, `414` indexed metrics, `hub_status = OK`, `172` automated tests passing)

Keep this file handy as a quick, plain-English checklist of how to operate M1 day-to-day and what quirks to expect.

---

## 1. Quick Reference URLs & Paths

- **GitHub Repository:** `https://github.com/aikeluargalee-tech/M1-btc-master-data-packet-hub` (`main`)
- **Live Pages Viewer:** `https://aikeluargalee-tech.github.io/M1-btc-master-data-packet-hub/`
- **Live Public JSON Feed:** `https://aikeluargalee-tech.github.io/M1-btc-master-data-packet-hub/data/master_packet_v1.json`
- **Live JSON Schema:** `https://aikeluargalee-tech.github.io/M1-btc-master-data-packet-hub/schema/master_packet_v1.schema.json`
- **Manual Refresh (`build.yml`):** `https://github.com/aikeluargalee-tech/M1-btc-master-data-packet-hub/actions/workflows/build.yml`
- **Local Folder:** `C:\Users\aikel\.gemini\antigravity\scratch\M1-btc-master-data-packet-hub`

*(Note: The repo was renamed on 2026-12-26 from `btc-master-data-packet-hub` to `M1-btc-master-data-packet-hub`. Update any old bookmarks/prompts pointing at the old GitHub Pages URL.)*

---

## 2. How to Refresh Data Anytime

- **No laptop or VPS is needed** — GitHub Actions builds and publishes M1 automatically.
- **Local Portal (optional):** Double-click `launch_m1_portal.bat` (or run `PYTHONPATH=src python -m btc_packet_hub portal --port 8788`) to open `http://127.0.0.1:8788/` with a one-click **Rebuild Live Now** button (pure Python stdlib, loopback-only; button stays hidden on GitHub Pages).
- **Important reality of GitHub's free cron:** `build.yml` requests `:41 UTC` (`:41 SGT`) hourly, but GitHub skips triggers under load and only fires ~**4–6 times per day** (observed `4–7h` gaps).
- **Whenever you want fresh data before an analysis:**
  1. Open `actions/workflows/build.yml`.
  2. Click **Run workflow** → **Run workflow** (~**60–85 seconds** to run all 172 tests, build, validate, and publish).
- **Optional (unused):** A ready-to-deploy Cloudflare Worker dispatcher exists inside `scheduler/cloudflare-worker/` if you ever want automatic `24/24` hourly updates later — **not required** as long as manual **Run workflow** works for you.

---

## 3. Which Copy Button to Use in AI Chats

| Button | Best For | Size / Safety |
| :--- | :--- | :--- |
| **Copy data packet** | Everyday AI chat analysis | Small curated Markdown summary — always safe to paste. |
| **Copy Compact JSON (LLM)** | Deeper structured AI chat analysis | **`171,269 B` (`167.3 KiB`)** fresh UTF-8 / `184,999 B` (`180.7 KiB`) stale 6h (well below the `180,000 B` / `205,000 B` caps after M1 omitted `.profile.*.history` and legacy `sr.(h1|d1).(pivot|crossed)_*` raw arrays from the compact derivative; 100% preserved in `master_packet_v1.json` & MCP). Explicitly labeled `INCOMPLETE_COMPACT_DERIVATIVE`. Safe for AI chat boxes. |
| **Copy JSON** | Scripts, files, or downloading | Full pretty canonical JSON (`~848 KB` / `887 KB` raw file) — **can get silently clipped** if pasted directly into AI chat boxes. |

---

## 4. Why You Might See `DEGRADED`, `OBSERVATORY_ONLY`, or `COLLECTION DELAYED`

These alerts are **M1 being honest**, not broken:

- **`OBSERVATORY_ONLY`:** Automatic safety state triggered when the 60-minute Event-Anchored Clock (EAC) sees active volatility/anomaly events (e.g., `Pack #35` had active anomaly events; `Pack #41` is `NORMAL` with `3` historical `eac_events`).
- **`DEGRADED` from `onchain.coinmetrics.*` or holiday `tradfi_bday` lag:** The free CoinMetrics Community API occasionally times out or returns gaps (seen in `Pack #40`: `5 MISSING`; recovered cleanly in `Pack #41`: **`hub_status = OK`, `0 MISSING`**), and US market holidays/weekends can push FRED / ETF `tradfi_bday` series past their `120h` (`240h` weekly) thresholds (seen in `Pack #41`: `6 STALE` FRED + `8 STALE` optional ETF metrics while all 7 spokes reported `OK` and `completeness_status = COMPLETE`). M1 refuses to substitute `0` — missing metrics stay `null` (`MISSING`).
- **`COLLECTION DELAYED` banner:** Appears on the viewer whenever the latest build is > **`2.0h`** old. Click **Run workflow** on GitHub to refresh. *(Network refresh failures appear separately in `#error-host` and never wipe out `#collection-health-host`.)*

---

## 5. CryptoKeyhole & Liquidation Reminders

- **License:** Free CryptoKeyhole endpoints used by M1 are **CC BY 4.0** — keep the attribution and source links intact if redistributing.
- **15-minute expiry:** `derivs.cryptokeyhole.btc_model` and `btc_liq_summary` expire 15 minutes after the provider snapshot. They are **expected** to turn `STALE` between scheduled/manual builds — click **Run workflow** when you want fresh clusters.
- **Intermittent `aggregate_mismatch`:** CryptoKeyhole occasionally publishes a self-inconsistent snapshot. M1 automatically quarantines it as `CONFLICT / invalid_model / aggregate_mismatch` without affecting required hub status.
- **No separate `7D` / `30D` magnet books on the free tier:** Verified live on `2026-12-27` — CryptoKeyhole `24h`, `3d`, `7d`, and `30d` views return **100% identical** current OI clusters (`±15%`). The `3d`/`7d`/`30d` buttons only widen historical chart lookback. `90d`/`1y` and multi-day realized liquidation series require a paid Plus plan.
- **Hyperliquid exposure stays disabled:** `derivs.hyperliquid.btc_liquidation_exposure_usd` remains intentionally disabled until a verified, redistributable source exists.
- **Modeled, not guaranteed:** Liquidation clusters are conditional OI estimates, not actual pending orders or guaranteed price targets.

---

## 6. US Spot BTC ETF Reminders (`flows.cryptokeyhole.btc_etf_*`)

- **Trading-day cadence:** Uses `tradfi_bday` (`120h` max age) so weekends and US market holidays do not trigger false staleness.
- **Partial day warning:** `btc_etf_open_day_provisional` is marked `epistemic_class: "ESTIMATED"` and shows `[day, net_flow_btc, net_flow_usd, reported_funds, total_funds]` until all issuers finish reporting.
- **10/10 metrics are optional** (`source` starts with `cryptokeyhole:`), so an upstream outage never breaks required hub health.

---

## 7. Core Boundaries & Maintenance Reminders

- **Keep M1 100% standalone:** Never couple M1 to `P02` (`BTC-AI-Navigator`) or `P16.0 Order Flow Master`.
- **M1 vs. M2 boundary (Strictly Footprint-Free):** **M1** is strictly the slow, hourly canonical backbone (`master_packet_v1`, `414` neutral metrics, **zero Footprint keys** — enforced by `tests/test_m1_1_metrics.py`). Real-time `1m / 5m / 15m / 30m / 1H` WebSocket tick/aggTrade Footprint ladders belong exclusively in the separate sibling hub **`M2-btc-footprint-hub`**.
- **11 neutral fast metrics added to M1 (`403 → 414`):** `structure.binance.h4_atr14_pct`, `h4_atr14_pctl_120b`, `m15_atr14_usd`; `spot_flow.binance.best_bid_usd`, `best_ask_usd`, `spread_usd`, `spread_bps`; `spot_flow.binance.m15_delta_zscore_20b`, `m15_body_to_atr_ratio`; `spot_flow.binance.usdc_usdt_price`, `usdt_peg_deviation_bps`.
- **Know M1's lane:** M1 is a **REST snapshot canonical backbone** (`master_packet_v1`), not a 24/7 WebSocket tick-by-tick/footprint recorder.
- **Security hygiene:** Never commit `.env` files, GitHub PATs, or raw rejected upstream payloads to this public repository.
- **Timezone rule:** Always display and format timestamps in **`UTC` and `SGT (UTC+8)`** only (or `MYT` when referring to Malaysian context).
- **Backup rule:** Before creating any recovery ZIP/bundle: commit all approved changes → push to `origin` → verify `git status -sb` shows zero `[ahead]`/`[behind]` drift → record branch & commit SHA inside `MANIFEST.json`.
- **Optional local MCP server:** Running `btc-packet-mcp` locally requires `pip install -e ".[mcp]"` (`mcp>=1.12,<2`) and reads a synced `data/master_packet_v1.json`. Core CLI and builds use pure Python 3.11+ stdlib (`dependencies = []`).
