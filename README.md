# cropcast — Kerala crop price forecaster

[![daily pipeline](https://github.com/sayandp/kerala-crop-forecaster/actions/workflows/daily_pipeline.yml/badge.svg)](https://github.com/sayandp/kerala-crop-forecaster/actions/workflows/daily_pipeline.yml)
[![ci](https://github.com/sayandp/kerala-crop-forecaster/actions/workflows/ci.yml/badge.svg)](https://github.com/sayandp/kerala-crop-forecaster/actions/workflows/ci.yml)
[![p10–p90 coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fcropcast-api-21tx.onrender.com%2Fbadge%2Fcoverage.json)](https://kerala-crop-forecaster.vercel.app/accuracy)
[![Telegram subscribers](https://img.shields.io/endpoint?url=https%3A%2F%2Fcropcast-api-21tx.onrender.com%2Fbadge%2Fsubscribers.json)](https://kerala-crop-forecaster.vercel.app/health)
[![bot users (30 d)](https://img.shields.io/endpoint?url=https%3A%2F%2Fcropcast-api-21tx.onrender.com%2Fbadge%2Fbot-users.json)](https://t.me/keralacropprices_bot)

A self-retraining MLOps system for daily mandi prices of five Kerala crops: Nendran banana,
coconut, black pepper, rubber RSS-4 and tapioca. It runs every morning (05:00 IST, on the previous day's prices) on free tiers (₹0). It
publishes today's price and the range expected in 7 days, in Malayalam first, on a dashboard,
an API and a Telegram channel.

**[Dashboard](https://kerala-crop-forecaster.vercel.app)** ·
**[API docs](https://cropcast-api-21tx.onrender.com/docs)** ·
**[Telegram channel](https://t.me/keralavipanivila)** ·
**[Telegram bot](https://t.me/keralacropprices_bot)** ·
**[MLflow on DagsHub](https://dagshub.com/sayandp/kerala-crop-forecaster.mlflow)** ·
**[Phase 2.5 report](reports/phase2_5_signal_hunt.md)** ·
**[Pre-registration](reports/preregistration_e4a.md)**

<img src="docs/dashboard.webp" alt="Home screen in Malayalam: crop cards with today's price, 7-day change, sparkline and best market" width="320">
<img src="docs/screens/desktop-dark-en-crop.webp" alt="Crop page in dark mode: today's price, 7-day range, percentile badge" width="560">

More screenshots (mobile / desktop, Malayalam / English, light / dark): [`docs/screens/`](docs/screens/).

### Demo video (94 s)

[![Demo video: dashboard, Telegram bot, how it works](docs/demo-video.jpg)](https://github.com/sayandp/kerala-crop-forecaster/releases/download/demo-video-2026-10-10/kerala-crop-horizontal.mp4)

[Horizontal, English (94 s)](https://github.com/sayandp/kerala-crop-forecaster/releases/download/demo-video-2026-10-10/kerala-crop-horizontal.mp4) ·
[vertical for WhatsApp, Malayalam (59 s)](https://github.com/sayandp/kerala-crop-forecaster/releases/download/demo-video-2026-10-10/kerala-crop-vertical.mp4).
Nothing in either video was recorded by hand or typed in. Playwright captured the production
dashboard. The bot replies come from the bot's own handlers, run against the live database with
sending stubbed and a fake chat (its rows deleted afterwards). The channel post is the `notify`
step's own rendering. [Remotion](https://www.remotion.dev) animates it all. Sources, captures and
the one-command re-render: [`video/`](video/README.md).

## Key findings

- **"Last price" is hard to beat.** Over a 52-fold walk-forward test (about 2 years, 11,579
  forecasts at h = 7), LightGBM scored 5.13 % MAPE against 5.11 % for naive (DM p = 0.75). Adding
  arrivals, Tamil Nadu and Karnataka markets, or per-series blends did not help. So the
  **published forecast is naive**, and LightGBM quantiles only supply the p10–p90 band.
- **First LightGBM promotion (2026-10-09):** with the 15 Phase 6b series added, LightGBM beat naive at the
  14-day horizon (+3.7 % MAPE, DM p = 7×10⁻⁵, 52-fold) and became the h = 14 champion; h = 1 and h = 7
  remain naive. From 11 Oct a per-crop guard keeps naive for any crop where a promoted model is
  significantly worse.
- **Pepper is where models do harm.** LightGBM was significantly *worse* than naive for pepper
  (−6.3 %, p = 0.009).
- **The `market` feature was memorisation.** Removing it gave exactly naive's error, and feature
  importance moved to volatility.
- **The one robust signal is the direction of large (> 3 %) weekly moves.** Macro-F1 was 0.52,
  against 0.24 for always-flat and 0.41 for trend persistence. It now runs **in shadow** under a
  [pre-registered](reports/preregistration_e4a.md) live test and is never shown to users until
  it passes.
- **Drift is the normal state.** The first weekly Evidently report flagged 74 % of model inputs
  (lags and rolling statistics of a seasonal price), with no drift in weekly price changes
  (p = 0.12). The escalation rule fires and is tracked in an open issue, not hidden.

## Architecture

```mermaid
flowchart LR
  subgraph sources[Sources]
    AG[Agmarknet 2.0 API<br/>CAPTCHA-blocked, backup]
    DG[data.gov.in]
    OM[Open-Meteo]
  end
  subgraph gha["GitHub Actions — daily 05:00 IST"]
    I[ingest → validate<br/>Pandera contract] --> C[clean]
    C --> P[predict<br/>naive + LGBM band]
    P --> S[shadow<br/>move classifier]
    S --> E[evaluate<br/>live MAPE vs naive]
    E --> N[notify<br/>Telegram post]
    N --> R[revalidate<br/>dashboard ISR]
    C -. Sunday .-> RT[retrain → registry gate]
    E -. Sunday .-> D[drift<br/>Evidently]
  end
  sources --> I
  RT <--> ML[(MLflow registry<br/>DagsHub)]
  P <--> ML
  I & C & P & S & E & D --> DB[(Neon Postgres)]
  D --> GH[GitHub release + issue]
  DB -- read-only role --> API[FastAPI · Render]
  DB -- read-only role --> WEB[Next.js · Vercel ISR]
  N --> TG[Telegram channel]
  P --> UA[user_alerts<br/>crossings + digests]
  UA --> BOT
  BOT[Telegram bot<br/>webhook on Render] <--> API
  R --> WEB
```

- **Batch serving, not online inference.** Forecasts are written to Postgres each night.
- **Read-only serving.** The API and the dashboard connect as `cropcast_ro` (SELECT only).
- **Honest promotion.** A challenger replaces the champion only with at least 3 % lower MAPE
  **and** a Diebold–Mariano p < 0.05. Every decision is logged in `promotion_log` and shown on
  [/models](https://kerala-crop-forecaster.vercel.app/models).

## Serving

| | Where | Notes |
|---|---|---|
| API | Render free (Singapore), `docker/api.Dockerfile` | `/health /crops /markets /forecast /history /metrics /badge/*.json`. 10-min cache, 60 req/min/IP. Image 186 MB; `/health` answers 0.8 s after start at 512 MB. |
| Dashboard | Vercel Hobby, `web/` | Farmer-first PWA: "Is this a good price?" and "Where should I sell?". Malayalam at `/`, English at `/en`. ISR every 6 h + `POST /api/revalidate` after each daily run. Lighthouse mobile (median of 3, production build): home 96, crop page 95; accessibility 100; CLS 0. |
| Telegram | one public channel | Daily post: latest ₹/kg and the 7-day p10–p90 per crop. Stale (> 3 days) and implausible markets are left out. |
| Telegram bot | [@keralacropprices_bot](https://t.me/keralacropprices_bot), webhook on the Render API | Malayalam first. Prices on demand, price alerts on real prices, daily digests; see below. |
| Drift | GitHub releases `reports-<date>` | Weekly Evidently HTML; summary in `drift_reports`. |

## Dashboard

[kerala-crop-forecaster.vercel.app](https://kerala-crop-forecaster.vercel.app) is an installable web app
(PWA) built for farmers. It answers two questions: *is today's price a good one?* and *where should I sell?*

- **Home:** one card per crop with today's ₹/kg at its lead market, ▲/▼ versus 7 days ago, a 90-day
  sparkline, the price date and the best market today.
- **Crop pages** (`/crop/banana`, `/crop/banana/Kayamkulam`):
  - price history (90 days / 1 year / 5 years) with the 7-day forecast band
  - "Is this price high?": this year, last year and the 5-year average by week, plus "higher than X% of
    October prices since 2018"
  - a sortable market table and a Kerala district map coloured by price
  - "Set a price alert" (opens the Telegram bot on that market) and "Share on WhatsApp", with a price-card
    image in Malayalam
- **Navigation:** Home · Crops · Alerts · How it works. The accuracy, model, challenger, drift and health
  pages sit under "How it works".
- **Design:** an original style inspired by Apple's "Liquid Glass", with no Apple fonts, icons or assets.
  - Blur only on the nav bar, the tab bar and an open sheet (at most 3 layers); data sits on near-opaque
    surfaces.
  - Solid fallbacks for reduced transparency, higher contrast and missing `backdrop-filter`; no motion for
    reduced motion.
  - Light and dark are designed separately.
- **Tests:** Playwright and axe (WCAG 2.1 AA) on mobile and desktop, Malayalam and English, light and
  dark: `cd web && npm run test:e2e`.
- **Credits:** district boundaries © geoBoundaries (ODbL 1.0). Noto Sans Malayalam (SIL OFL 1.1).

**Vercel environment** (Production + Preview), nothing else:

| Variable | Kind | Used by |
|---|---|---|
| `DATABASE_URL_RO` | secret | server-side queries (`web/lib/db.ts`), read-only role `cropcast_ro` |
| `REVALIDATE_SECRET` | secret | `POST /api/revalidate` (`x-revalidate-secret` header) |
| `NEXT_PUBLIC_TELEGRAM_CHANNEL_URL` | config | channel links (`https://t.me/keralavipanivila`) |

Set by the platform, not configured: `VERCEL_PROJECT_PRODUCTION_URL` (canonical / OG URLs) and `NODE_ENV`.
Test-only (local shell / `.env`, never on Vercel): `BASE_URL`, `PW_CHANNEL`, `SHOTS_DIR`, and
`VERCEL_AUTOMATION_BYPASS_SECRET` (sent as `x-vercel-protection-bypass` to reach protected previews).

## Telegram bot

Talk to [@keralacropprices_bot](https://t.me/keralacropprices_bot). It answers in Malayalam by
default; `/lang en` switches to English. Typing a crop name works too ("നേന്ത്രൻ", "kappa"). Sending
just `/price` or `/alert` gives buttons, so nothing has to be typed.

| Command | What it does |
|---|---|
| `/price <crop> [market]` | Latest price, its date and the range expected in 7 days; stale markets are flagged |
| `/markets <crop>` | Markets with a price from the last 3 days |
| `/alert <crop> <market> above\|below <₹/kg>` | Message when the **real** price crosses the level: once per crossing, re-arms after it crosses back (max 5) |
| `/alerts`, `/stop <id>`, `/stopall` | List or stop alerts |
| `/subscribe <crop>`, `/unsubscribe <crop>` | Daily personal price message |
| `/lang en\|ml`, `/help`, `/about` | Language, commands, how it works and its limits |
| `/deletedata` | Deletes everything stored about you |

- **Privacy.** Per chat the bot stores only the chat id, language, alerts, digest crops and
  created/last-active times. It stores no names, usernames, phone numbers or message text. The
  database role the bot uses can write only its own four tables.
- **Honesty.** Every price message ends with "ഉറവിടം: Agmarknet · ഉറപ്പല്ല / not a guarantee".
  Alerts never use the model. Model move alerts stay off until the pre-registered live test passes
  for that crop.
- **Metrics.** Active users (7 and 30 days), alerts created and triggered: `/badge/bot-users.json`,
  the dashboard's `/health` page, and a Sunday admin summary.

## Quickstart

```bash
uv sync
cp .env.example .env                                   # fill in secrets
docker compose -f docker/docker-compose.yml up -d      # or: .\scripts\pg_local.ps1 start
uv run python -m cropcast.pipeline --steps ingest,validate,weather --dry-run
uv run pytest -q
uv run uvicorn cropcast.api.main:app --reload          # API on :8000 (needs DATABASE_URL_RO)

cd web && npx -y pnpm@12.9.1 install && npx -y pnpm@12.9.1 dev   # dashboard on :3000
```

**Neon is the source of truth.** The `DATABASE_URL` GitHub secret points to it, and the daily job
writes there. The local Postgres (`D:\pg`, `scripts/pg_local.ps1`) is for development only.

## Data sources

| Data | Source | Notes |
|---|---|---|
| Daily mandi prices | data.gov.in daily resource (Agmarknet data); the Agmarknet 2.0 report API, used until 2026-10-09, now requires a CAPTCHA | Current publication only. |
| History 2018→ | Agmarknet 2.0 date-wise prices | `scripts/backfill.py`, cached and checkpointed. |
| Weather | Open-Meteo | District HQ coordinates in `src/cropcast/ingest/districts.yaml`. |

- **Units.** Prices are ₹/quintal; ₹/kg = ÷ 100. Per-crop plausibility bands live in
  `config/units.yaml`.
- **Polite requests.** Calls are rate-limited to 2 s per host, retried 3× with backoff, and
  cached in `data/cache/`.
- **Archive.** Rows older than 90 days in `prices_raw` move monthly to verified GitHub Releases.

## GitHub secrets

| Secret | Used by |
|---|---|
| `DATABASE_URL` | daily pipeline (Neon, read-write) |
| `DATABASE_URL_RO` | read-only role (reference copy; the API reads it on Render, the dashboard on Vercel) |
| `MLFLOW_TRACKING_URI`, `MLFLOW_TRACKING_USERNAME`, `MLFLOW_TRACKING_PASSWORD` | retrain, predict, shadow (DagsHub) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`, `TELEGRAM_ADMIN_CHAT_ID` | channel post, bot alerts and digests, admin alerts (without them: dry-run logs) |
| `VERCEL_REVALIDATE_URL`, `REVALIDATE_SECRET` | `revalidate` step (warning only if missing or failing) |
| `RENDER_DEPLOY_HOOK` | `deploy.yml` after CI passes on main |
| `DATAGOV_API_KEY` | daily prices from data.gov.in (**required**) |

## Monitoring the API (UptimeRobot)

1. Add a free **HTTP(s)** monitor on `https://cropcast-api-21tx.onrender.com/health` at a 10-minute
   interval.
2. Use keyword monitoring for `"db_ok":true`. `/health` always returns 200 so Render's own check
   passes; a Neon outage shows as `"db_ok":false` (logged with the cause).
3. Alert contact: your email or Telegram.

`/health` reuses a successful DB probe for 6 hours (`API_HEALTH_TTL_S`), so the pings do not keep Neon awake
and burn its free compute; a DB outage can therefore take up to 6 hours to show.

A 10-minute ping keeps the free instance awake (744 h/month fits the 750 free instance-hours).
Otherwise expect a 30–60 s wake-up on the first request after Render's free instance has slept; the
dashboard does not depend on the API.

See [`CLAUDE.md`](CLAUDE.md) for the full design rules.
