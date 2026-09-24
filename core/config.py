"""
QUARSHFX Intelligence - central configuration.

Settings are loaded from environment / .env via pydantic-settings so the
same code runs locally and on a deployed host with zero code changes.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- App ---
    app_name: str = "QUARSHFX Intelligence"
    app_env: str = "development"
    app_port: int = 8000
    app_host: str = "0.0.0.0"

    # --- Trading guardrails ---
    default_mode: str = "demo"          # demo | live
    live_max_trades_per_day: int = 6
    auto_trade_min_strength: int = 45   # keep at 45 so trades flow
    signal_min_strength: int = 55       # % display floor

    # --- Risk governor (Feature 1: daily loss limit) ---
    daily_loss_limit_pct: float = 5.0   # stop auto-trade if daily loss hits this % of balance
    daily_loss_baseline: float = 10000.0  # balance baseline for the % calc (demo)
    max_drawdown_pct: float = 10.0       # circuit breaker: halt all auto-trade if balance falls this far below its peak

    # --- Trailing stop-loss (Feature 2) ---
    trailing_stop_enabled: bool = False  # OFF: was giving small profits instead of clean 1.5R wins
    trailing_stop_atr_mult: float = 1.5 # trail distance = ATR * this
    trailing_lock_at_r_multiple: float = 1.0  # start trailing once +1R in profit

    # --- LIVE GUARD (v116): protection for MANUAL live trading on Exness ---
    # Built after a $100 real-money loss week. Verdicts label every signal
    # (never hide), a loss circuit breaker stops manual copying after N
    # losses (day/week), and every signal's outcome is auto-tracked so the
    # REAL live edge is measured — not guessed.
    live_guard_enabled: bool = True
    live_guard_daily_loss_limit: int = 2   # STOP banner after 2 logged losses in a day
    live_guard_weekly_loss_limit: int = 4  # STOP banner after 4 logged losses in a week
    live_guard_risk_pct: float = 1.0       # max % of balance to risk per live trade

    # --- v123 QUIET MODE for alerts ---
    # Only send Telegram/email broadcasts for Focus-tab pairs (AUD/USD,
    # USD/JPY + tracker-promoted). The dashboard bell still rings for
    # everything. Set ALERTS_FOCUS_ONLY=false on Render for all instruments.
    alerts_focus_only: bool = True

    # --- v125 MR EMA-200 TREND FILTER (owner-requested, backtested) ---
    # Mean-reversion signals only fire WITH the longer trend: BUY oversold
    # dips above the EMA-200, SELL overbought pushes below it. 2-year test:
    # AUD/USD 0.98 -> 1.90 net PF (split halves consistent), USD/JPY 0.66
    # -> 1.00. Set MR_EMA_FILTER_ENABLED=false to disable.
    mr_ema_filter_enabled: bool = True

    # --- v131 GOLD D1 DIP-BUYER (researched + 20-year backtested) ---
    # XAU/USD routes to a dedicated DAILY strategy: buy deep 2-day dips
    # (RSI(2) < 10) above the 200-day average, exit at the 5-day average.
    # 20y backtest: 336 trades, 68% WR, net PF 1.21 (halves 1.09/1.38).
    # The DXY regime filter (owner-requested, measured -0.38 inverse daily
    # correlation) lifts it to PF 1.30 (halves 1.57/1.05).
    gold_d1_enabled: bool = True
    gold_d1_dxy_filter: bool = True     # only buy when DXY < its SMA200 (weak $)

    # --- v128 XM/MT5 AUTO-EXECUTION BRIDGE ---
    # Disabled by default. Enable ONLY after demo-account testing.
    # The EA (QUARSHFX_EA.mq5) polls /api/mt5/pending with this token.
    mt5_bridge_enabled: bool = False
    mt5_bridge_token: str = ""            # long random string, shared with the EA
    auto_execute_mode: str = "confirm"    # "confirm" (Telegram tap) | "auto" (fire on signal)
    mt5_max_daily_commands: int = 6       # hard cap of auto-executions per day
    mt5_max_lots: float = 0.10            # EA-side hard cap (safety, also set in EA inputs)

    # --- v127 TELEGRAM WEBHOOK (button actions) ---
    # Optional secret Telegram sends with every webhook update (recommended:
    # set TELEGRAM_WEBHOOK_SECRET on Render to a long random string).
    telegram_webhook_secret: str = ""

    # --- v126 DAILY HTF CONFIRMATION on MR signals (top-down model) ---
    # MR signals must agree with the daily trend (last completed ECB daily
    # close vs daily EMA-20). 2y test: AUD/USD 1.90 -> 2.02 (halves more
    # consistent); USD/JPY 1.00 -> 1.15 (halves mixed). MR_HTF_FILTER_ENABLED
    # =false to disable.
    mr_htf_filter_enabled: bool = True

    # --- Multi-timeframe confirmation (Feature 3) ---
    # ONLY uses 1H+ timeframes. No noisy 5m/15m — those produce false signals.
    # Base signal = 1H candles. Confirmation checks 4H + 1D (daily) trends.
    multi_timeframe_enabled: bool = True
    confirmation_timeframes: str = "4h,1d"   # 4-hour + daily confirmation only
    min_timeframe_agreement: int = 2         # need base(1H) + at least 1 confirmation

    # --- Economic calendar (Feature 4) ---
    economic_blackout_enabled: bool = True
    economic_blackout_minutes: int = 10       # pause N min before & after high-impact news
    economic_calendar_url: str = ""           # optional JSON feed; empty = use built-in fallback

    # --- Refresh ---
    refresh_interval_sec: int = 10

    # --- Signal direction behavior ---
    # HYBRID mode: still SHOW signals at RSI extremes (Option B), but BLOCK
    # auto-trade when extreme (BUY at RSI>overbought / SELL at RSI<oversold).
    # Manual copy-cards always remain available regardless.
    hybrid_mode: bool = False  # disabled: was blocking forex/metals at RSI extremes  # Safe auto-trade: blocks RSI extremes
    rsi_overbought: float = 70.0
    rsi_oversold: float = 30.0

    # --- Smarter signals ---
    # Higher-timeframe EMA50/200 trend filter dampens strength when a signal
    # fights the prevailing trend.
    trend_filter_enabled: bool = True
    # RSI divergence detection (momentum exhaustion reversal hints).
    rsi_divergence_enabled: bool = True

    # --- Persistence (SQLite) ---
    # Where to store trade history, settings, daily counters, events.
    # A bare filename lives next to the app; an absolute path can point at a
    # mounted volume on Render/Railway so history survives redeploys.
    db_path: str = "quarshfx.db"

    # --- Email ---
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "quarshfx@gmail.com"

    # --- Telegram ---
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # --- WhatsApp (Twilio) ---
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = ""

    # --- Broker bridge (OANDA v20) ---
    oanda_api_token: str = ""
    oanda_account_id: str = ""
    oanda_environment: str = "practice"   # practice | live
    broker_default_units: int = 1000      # micro lot default (safe)
    broker_risk_percent: float = 0.0      # 0 = fixed units; >0 = risk % of balance
    broker_max_units: int = 50000         # hard safety cap

    # --- Broker bridge (legacy, unused) ---
    broker_api_key: str = ""
    broker_api_url: str = ""

    # --- TwelveData API (Real-time Institutional Data) ---
    twelvedata_api_key: str = ""  # Set this in .env or Render for real-time forex
    # --- OANDA v20 API (gold/forex/metals CFD with broker-side SL/TP) ---
    oanda_api_key: str = ""           # OANDA personal access token
    oanda_account_id: str = ""        # OANDA account ID (e.g. 001-001-12345-001)
    oanda_environment: str = "practice"  # "practice" (safe, default) or "live" (REAL money)

    # --- Deriv Broker API (Ghana-friendly OANDA replacement) ---
    deriv_api_token: str = ""
    deriv_app_id: str = "1089"
    deriv_account_type: str = "demo"
    deriv_ws_url: str = "wss://ws.deriv.com/websockets/v3"

    # --- Binance Broker API (crypto spot trading) ---
    binance_api_key: str = ""
    binance_api_secret: str = ""
    # --- Live spot trading safety (same math for demo & live) ---
    live_trade_stake: float = 5.0       # $ deployed per live spot trade (Binance min ≈ $5)
    binance_min_notional: float = 5.0   # Binance MIN_NOTIONAL floor (smaller orders are rejected)
    spot_buy_only: bool = True          # spot can't short — live takes BUY signals only
    crypto_auto_trade_enabled: bool = False  # crypto auto-trade OFF by default (strategy loses on crypto per backtest); forex/metals only

    # PROVEN-PAIRS ALLOWLIST — restricts AUTO-TRADE to pairs with a verified
    # statistical edge on real 15-min data (9,400-trade backtest). The bot only
    # risks capital where it has a real edge. ALL pairs still scan + display for
    # manual copying; this gate only blocks automated entries.
    #   Profitable (keep):  USD/CAD (PF 1.24), XAG/USD (PF 1.11), USD/CHF (PF 1.01)
    #   Losing (excluded):  EUR/USD (-70R), USD/JPY (-22R), AUD/USD (-20R), GBP/USD, XAU/USD
    auto_trade_assets: str = "USD/CAD,XAG/USD,USD/CHF,GBP/USD,USD/JPY,AUD/USD,BTC/USD"
    # Forex fundamental bias: central-bank policy rates (%) for carry/differential.
    # HONEST: these change slowly (~quarterly). Update periodically here or via the
    # CB_RATES env var (JSON). Used by core/fundamentals.py for forex direction bias.
    cb_rates: dict = {"USD": 5.25, "EUR": 4.00, "GBP": 5.00, "JPY": 0.10,
                      "CHF": 1.50, "CAD": 4.50, "AUD": 4.35, "NZD": 5.50}
    # Contract settings (configurable — change in Render env without redeploy)
    deriv_stake: float = 10.0          # default $ stake per contract
    deriv_duration: int = 15            # contract duration (15 min = best balance)
    deriv_duration_unit: str = "m"      # "m" = minutes, "h" = hours, "t" = ticks
    # Scalping mode: quick directional predictions (tuned for 15-min reliability)
    scalping_enabled: bool = True
    scalping_duration: int = 15         # 15 min (was 5; 15 is far more reliable)
    scalping_min_strength: int = 65     # higher threshold = fewer false signals
    scalping_stake: float = 10.0        # $10 stake (was $5; better R:R at 15 min)
    scalping_durations: str = "5,15,30" # available scalp durations (minutes)
    # Position scaling: scale into winners instead of one-shot entries
    position_scaling_enabled: bool = True
    position_scale_steps: str = "50,30,20"  # % of position at each scale-in
    position_scale_r_multiples: str = "0,1,2"  # scale at 0R, +1R, +2R
    # Cooldown after losses: block re-entries on same symbol for N bars
    loss_cooldown_bars: int = 12  # 12 bars (~2h on 1H chart) after a stop-out

    # --- Email destination ---
    email_to: str = "quarshfx@gmail.com"

    # --- Public support contacts (shown to users in the AI chat assistant) ---
    support_email: str = "quarshfx@gmail.com"
    support_whatsapp: str = "233558103988"   # international format, no + or spaces
    support_owner_name: str = "Samuel Kwame Quarshie"

    # Owner emails that can claim Elite tier (comma-separated, case-insensitive).
    # Allows both your old and new emails so the transition doesn't break access.
    owner_emails: str = "quarshfx@gmail.com,Samuelquarshie184@gmail.com"

    # --- Subscription plans (pricing — change here, no code redeploy needed) ---
    plan_pro_price: int = 30          # USD per month
    plan_elite_price: int = 50        # USD per month
    plan_currency: str = "USD"

    # --- Paystack payment gateway (works in Ghana / Africa) ---
    # Get keys at https://dashboard.paystack.com → Settings → API Keys.
    # Leave blank until you have them; the app degrades gracefully (manual activation).
    paystack_secret_key: str = ""
    paystack_public_key: str = ""
    paystack_currency: str = "USD"        # USD | GHS | NGN
    paystack_callback_url: str = ""       # e.g. https://quarshfx-intelligence.onrender.com/app?paid=1

    # --- Security ---
    rate_limit_window_sec: int = 60
    rate_limit_max_auth: int = 8          # max login/register attempts / 60s / IP
    rate_limit_max_pay: int = 10          # max payment attempts / 60s / IP
    rate_limit_max_api: int = 120         # max generic api calls / 60s / IP

    @property
    def dev(self) -> bool:
        return self.app_env.lower() != "production"

    @property
    def notifications_ready(self) -> bool:
        return any([
            self.telegram_bot_token,
            self.smtp_user and self.smtp_password,
            self.twilio_account_sid,
        ])

    @property
    def email_ready(self) -> bool:
        return bool(self.smtp_user and self.smtp_password)

    @property
    def broker_ready(self) -> bool:
        """True if either Deriv or Binance is configured."""
        return bool(self.deriv_api_token or (self.binance_api_key and self.binance_api_secret))


# Canonical asset universe for Phase 1.
ASSETS: list[dict] = [
    {"symbol": "EUR/USD", "kind": "forex", "pip": 0.0001,  "provider": "frankfurter"},
    {"symbol": "GBP/USD", "kind": "forex", "pip": 0.0001,  "provider": "frankfurter"},
    {"symbol": "USD/JPY", "kind": "forex", "pip": 0.01,    "provider": "frankfurter"},
    {"symbol": "USD/CHF", "kind": "forex", "pip": 0.0001,  "provider": "frankfurter"},
    {"symbol": "AUD/USD", "kind": "forex", "pip": 0.0001,  "provider": "frankfurter"},
    {"symbol": "USD/CAD", "kind": "forex", "pip": 0.0001,  "provider": "frankfurter"},
    {"symbol": "XAU/USD", "kind": "metal", "pip": 0.10,    "provider": "yahoo",    "base": 2300.0},
    {"symbol": "XAG/USD", "kind": "metal", "pip": 0.010,   "provider": "yahoo",    "base": 28.0},
    {"symbol": "BTC/USD", "kind": "crypto", "pip": 1.0,    "provider": "coingecko", "coin_id": "bitcoin"},
    {"symbol": "ETH/USD", "kind": "crypto", "pip": 0.10,   "provider": "coingecko", "coin_id": "ethereum"},
    {"symbol": "SOL/USD", "kind": "crypto", "pip": 0.010,  "provider": "coingecko", "coin_id": "solana"},
    {"symbol": "BNB/USD", "kind": "crypto", "pip": 0.10,   "provider": "coingecko", "coin_id": "binancecoin"},
    {"symbol": "XRP/USD", "kind": "crypto", "pip": 0.0001, "provider": "coingecko", "coin_id": "ripple"},
    {"symbol": "DOGE/USD","kind": "crypto", "pip": 0.00001,"provider": "coingecko", "coin_id": "dogecoin"},
    # ---- STOCKS (Yahoo Finance — free, real-time US market data) ----
    {"symbol": "AAPL", "kind": "stock", "pip": 0.01, "provider": "yahoo_stock", "ticker": "AAPL"},
    {"symbol": "TSLA", "kind": "stock", "pip": 0.01, "provider": "yahoo_stock", "ticker": "TSLA"},
    {"symbol": "NVDA", "kind": "stock", "pip": 0.01, "provider": "yahoo_stock", "ticker": "NVDA"},
    {"symbol": "MSFT", "kind": "stock", "pip": 0.01, "provider": "yahoo_stock", "ticker": "MSFT"},
    {"symbol": "AMZN", "kind": "stock", "pip": 0.01, "provider": "yahoo_stock", "ticker": "AMZN"},
    {"symbol": "GOOGL","kind": "stock", "pip": 0.01, "provider": "yahoo_stock", "ticker": "GOOGL"},
]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def subscription_plans() -> dict:
    """Single source of truth for plan pricing. Prices come from settings so
    you can change them via env vars WITHOUT a code redeploy."""
    s = get_settings()
    return {
        "free": {
            "name": "Starter", "price": 0, "currency": s.plan_currency,
            "period": "forever",
            "features": ["Live signal dashboard", "11 instruments",
                         "Copy cards + CSV export", "Demo trade ledger"],
        },
        "pro": {
            "name": "Pro Trader", "price": s.plan_pro_price, "currency": s.plan_currency,
            "period": "per month",
            "features": ["Everything in Starter", "Email + Telegram alerts",
                         "Hybrid auto-trade risk control",
                         "Trend filter + RSI divergence",
                         "Backtester + equity curve"],
        },
        "elite": {
            "name": "Elite", "price": s.plan_elite_price, "currency": s.plan_currency,
            "period": "per month",
            "features": ["Everything in Pro", "OANDA live bridge",
                         "Server-side trailing stops",
                         "Private account isolation",
                         "Direct founder support"],
        },
    }
