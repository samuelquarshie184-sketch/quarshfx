# QUARSHFX Intelligence

> A professional AI-driven forex & multi-asset signal engine with a live trading dashboard.
> Built by **Samuel Kwame Quarshie** — [Samuelquarshie184@gmail.com](mailto:Samuelquarshie184@gmail.com) · +233 558 103 988 · Accra, Ghana

---

## What this is

QUARSHFX Intelligence is a real, deployable platform that **scans live markets**, computes
technical signals (RSI, EMA/MACD momentum, volatility), and presents them on a professional
dashboard with entry, stop-loss, take-profit, signal strength, P&L, and market-session status.

This repository is the **Phase 1 foundation** of a multi-week build. It is designed so that
paid tick-level feeds, broker bridges (MetaTrader), and automated execution can be dropped in
without re-architecting anything.

## Phase roadmap

| Phase | Scope | Status |
|-------|-------|--------|
| **1 — Foundation** | Live scan engine, signal calc, professional dashboard, branding, sessions, notifications architecture, risk guardrails, demo/live modes | ✅ Shipped |
| **2 — Live trading + notifications** | OANDA v20 broker bridge (real orders + account sync), live SMTP email, notification dispatch log | ✅ Shipped |
| **3 — Persistence + metals** | SQLite write-through ledger (survives hard restart), equity curve + trade history, real gold/silver via Yahoo | ✅ Shipped |
| **4 — Learning AI model** | numpy logistic-regression signal model trained on real history, AI confidence blended into signals, auto-retrains from trade outcomes | ✅ Shipped |
| **5 — Backtesting** | Historical strategy backtester — replays real OHLC through the exact live signal engine, per-asset win rate / P&L / profit factor / max drawdown | ✅ Shipped |
| **6 — User accounts & auth** | PBKDF2 password hashing, session tokens, per-user trade isolation, register/login UI, demo fallback | ✅ Shipped |
| **7 — PWA + deployment** | Installable mobile PWA (manifest, service worker, offline shell, app icons), Dockerfile, Render/Railway/Fly configs, CI workflow | ✅ Shipped |

## Supported assets (Phase 1)

Forex majors + metals + crypto — the **6 majors** plus BTC, Gold, Silver:

`EUR/USD · GBP/USD · USD/JPY · USD/CHF · AUD/USD · USD/CAD · XAU/USD (Gold) · XAG/USD (Silver) · BTC/USD`

## Live data sources (free tier)

- **Crypto (BTC)**: Binance public REST (no key) → true live ticks, ~1s capable.
- **Forex**: Frankfurter.app (European Central Bank) → free, ~daily-ish granularity in Phase 1.
- **Gold / Silver**: configurable; uses a volatility-aware quote engine until a free live feed is bound.

> **Swap-in architecture:** each asset is resolved by a pluggable `provider`. Adding a paid
> feed (e.g. TwelveData, Alpha Vantage, Polygon) means adding one provider class — no rebuild.

## Run locally

```bash
cd quarshfx
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                 # edit values if you want notifications
uvicorn main:app --reload --port 8000
```

Open → http://localhost:8000

## 🚀 Go LIVE — broker + email (5 minutes)

This is what turns QUARSHFX from "showing signals" into "placing real orders."

### 1. Free OANDA practice account (real market data + fills, demo money)
1. Sign up at **oanda.com** → choose a **free Practice account**.
2. In the account dashboard open **Manage API Access (My Services)** → **Generate API Token**. Copy it.
3. Copy your **Account ID** (looks like `001-001-1234567-001`).
4. Put both in `.env`:
   ```env
   OANDA_API_TOKEN=your-copied-token
   OANDA_ACCOUNT_ID=001-001-1234567-001
   OANDA_ENVIRONMENT=practice        # keep this until you're ready for real money
   ```
5. Restart the app, click **"Re-read .env"** on the dashboard → the Broker panel turns green.
6. On the dashboard, set mode to **LIVE** and enable **Auto-Trade**. Strong signals (≥65%) will now place **real orders on your OANDA practice account** — real fills, real prices, demo money, capped at 6/day.

> To trade **real money**: verify a live OANDA account, generate a *live* token, and set `OANDA_ENVIRONMENT=live`. The same code then moves real funds. Only do this once you've proven the strategy on practice.

### 2. Live email alerts (Gmail)
1. Google Account → **Security** → turn ON **2-Step Verification**.
2. Search **"App passwords"** → create one named `QUARSHFX`.
3. Put the 16-char code in `.env`:
   ```env
   SMTP_USER=Samuelquarshie184@gmail.com
   SMTP_PASSWORD=xxxx-xxxx-xxxx-xxxx     # the App Password, NOT your normal password
   EMAIL_TO=Samuelquarshie184@gmail.com
   ```
4. Restart, click **"Send Test Email"** on the dashboard — you'll get a styled HTML signal email, and the **Dispatch Log** will show `✅ email` confirming it really sent.

### Why OANDA and not MetaTrader for v1
The official `MetaTrader5` Python library runs **only on Windows** with the MT5 terminal open — it cannot run on a free Linux cloud box (Render/Railway/Fly). OANDA is pure HTTPS: runs anywhere, free practice account, real API, and supports all 9 instruments (incl. XAU/XAG). The bridge is abstract enough that an MT5/MT4 relay (an EA exposing a REST endpoint) can be added later without changing the engine.

## 📱 Install as a mobile app (PWA)

QUARSHFX is now an installable **Progressive Web App**:
- **Android (Chrome):** open the URL → menu → "Install app" → it appears on the home screen as a standalone app.
- **iOS (Safari):** open the URL → Share → "Add to Home Screen".
- **Desktop (Chrome/Edge):** the address bar shows an install icon.

It caches the app shell so the UI loads instantly and works offline (live API data needs a connection, but the last-viewed signals persist in cache). A real PNG app icon is generated from the logo.

## ☁️ Deploy to the internet (free tier)

The app is fully deploy-ready. Run the preflight, then choose a platform:

```bash
bash deploy.sh     # boots in production mode + checks all endpoints
```

**Render (recommended — easiest):**
1. Push to GitHub → render.com → New → **Blueprint** → pick the repo (reads `render.yaml`)
2. Add secrets: `OANDA_API_TOKEN`, `OANDA_ACCOUNT_ID`, `SMTP_USER`, `SMTP_PASSWORD`
3. Live URL in ~2 minutes

**Railway:** `railway login && railway init && railway up`

**Fly.io (gives a persistent disk so SQLite + ML model survive deploys):**
`fly launch --no-deploy && fly secrets set OANDA_API_TOKEN=... && fly deploy`

**Docker (any host):**
```bash
docker build -t quarshfx .
docker run -p 8000:8000 -v $(pwd)/data:/app/data -e OANDA_API_TOKEN=... quarshfx
```

> ⚠️ On a **free** Render/Railway plan there is no persistent disk — the SQLite
> DB and ML model reset on each redeploy/sleep. Mount a 1GB disk (paid) or use
> Fly.io (which has a free-tier volume) for persistence. GitHub Actions CI
> (`.github/workflows/ci.yml`) runs the smoke test on every push.

## Deploy (free tier)

- **Render**: `web` service, build = `pip install -r requirements.txt`, start = `Procfile`.
- **Railway** / **Fly.io**: auto-detects. Set `PORT` env var.
- Frontend is static + vanilla JS → also hostable on any static host if you only want the UI demo.

## Risk disclaimer

> **Signals are decision support, not guaranteed profit.** Past performance and signal strength
> are not a promise of results. Trading foreign exchange / CFDs carries substantial risk of loss.
> This software does not constitute financial advice. Never trade money you cannot afford to lose.

## License & ownership

© Samuel Kwame Quarshie. All rights reserved.
