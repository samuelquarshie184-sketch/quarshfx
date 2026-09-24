"""
AI Chat Assistant — a rule-based support bot for the QUARSHFX dashboard.

Answers common questions about: pricing, signals, subscription, market hours,
copy cards, CSV export, account tiers, etc. When it can't answer, it offers
to escalate to email or WhatsApp (click-to-chat link, no API needed).

Design:
  - No external AI API key required (free, instant).
  - Keyword matching with confidence scoring. If no good match, it gracefully
    offers the human contact options.
  - Responses include helpful links (WhatsApp wa.me, mailto:) inline.
  - Stateless: each message is handled independently (no conversation memory
    needed for rule-based FAQ matching).

To upgrade to OpenAI/ChatGPT later: add an /api/chat endpoint that forwards
to the OpenAI API when settings.openai_api_key is set, and falls back to this
rule-based engine when it isn't. The frontend won't need to change.
"""
from __future__ import annotations

from .config import get_settings, subscription_plans

settings = get_settings()


def _whatsapp_link(message: str = "") -> str:
    """Generate a wa.me click-to-chat link with an optional pre-filled message."""
    num = settings.support_whatsapp.replace("+", "").replace(" ", "")
    msg = message.replace(" ", "%20") if message else ""
    return f"https://wa.me/{num}" + (f"?text={msg}" if msg else "")


def _email_link(subject: str = "") -> str:
    return f"mailto:{settings.support_email}" + (f"?subject={subject}" if subject else "")


def _email_link_html(subject: str, text: str) -> str:
    """Return an HTML <a> mailto link."""
    return f"<a href='mailto:{settings.support_email}?subject={subject}' style='color:#5aa2ff'>{text}</a>"


def _whatsapp_link_html(message: str, text: str) -> str:
    """Return an HTML <a> wa.me click-to-chat link."""
    num = settings.support_whatsapp.replace("+", "").replace(" ", "")
    msg = message.replace(" ", "%20") if message else ""
    url = f"https://wa.me/{num}" + (f"?text={msg}" if msg else "")
    return f"<a href='{url}' style='color:#34D399' target='_blank'>{text}</a>"


# The knowledge base: keyword patterns -> response (HTML allowed).
def _build_kb() -> list[tuple[list[str], str, list[str]]]:
    """Returns a list of (keywords, response_html, suggested_followups)."""
    plans = subscription_plans()
    pro_price = plans["pro"]["price"]
    elite_price = plans["elite"]["price"]
    return [
        (["price", "pricing", "cost", "how much", "subscription", "plan", "tier", "pay", "payment"],
         f"<b>📊 Subscription Plans</b><br>"
         f"• <b>Starter (Free)</b> — live signals, copy cards, CSV export<br>"
         f"• <b>Pro Trader (${pro_price}/mo)</b> — alerts, hybrid risk control, backtester<br>"
         f"• <b>Elite (${elite_price}/mo)</b> — OANDA bridge, trailing stops, priority support<br><br>"
         f"Pay securely via Paystack (cards, mobile money, bank transfer). "
         f"Scroll to the <b>Subscription</b> card to upgrade.",
         ["How do signals work?", "What payment methods?", "Contact support"]),

        (["signal", "buy", "sell", "trade", "entry", "stop loss", "sl", "tp", "take profit", "direction"],
         "<b>📋 How Signals Work</b><br>"
         "Each signal shows: <b>Direction</b> (BUY/SELL), <b>Entry</b>, <b>Stop-Loss</b>, and "
         "<b>TP1/TP2/TP3</b> (take-profit targets).<br><br>"
         "• Signals use 12 indicators + SMC/ICT Smart Money analysis<br>"
         "• Every signal is graded <b>A+ / A / B / C</b> — only trade A+ and A<br>"
         "• <b>OTE entry zones</b> show the ideal pullback entry price<br>"
         "• Stop-losses placed at <b>structural swing levels</b><br>"
         "• R:R is minimum <b>1:1 / 1:2 / 1:3</b><br>"
         "• Use the <b>📋 Copy</b> button or <b>💾 Download CSV</b> to trade on FTMO/MT4/MT5<br><br>"
         "⚠ Signals are decision support, NOT guaranteed profit.",
         ["What is A+ grade?", "What are copy cards?", "How does auto-trade work?"]),

        (["copy", "card", "csv", "export", "download", "manual"],
         "<b>📋 Copy Cards & CSV Export</b><br>"
         "• Click <b>📋 Copy Trade</b> on any signal card to copy Entry/SL/TP to clipboard<br>"
         "• Click <b>💾 Download All (CSV)</b> to export all signals as a spreadsheet<br>"
         "• The CSV works in Excel and can be uploaded to any trading platform<br>"
         "• Each card shows TP1, TP2, TP3 and the current trend",
         ["How do signals work?", "What is Hybrid mode?", "Contact support"]),

        (["hybrid", "auto trade", "blocked", "extreme", "overbought", "oversold", "rsi"],
         "<b>🛡️ Hybrid Mode</b><br>"
         "Hybrid mode shows ALL signals (even at RSI extremes) but <b>blocks auto-trade</b> "
         "when the market is overbought/oversold.<br><br>"
         "• ⚠ icon = auto-trade blocked (you can still copy manually)<br>"
         "• This protects your win rate from risky extreme entries<br>"
         "• Manual copy cards always work regardless",
         ["How do signals work?", "What are guardrails?", "Contact support"]),

        (["trend", "icon", "arrow", "divergence", "ema", "filter"],
         "<b>📈 Signal Icons Explained</b><br>"
         "• <span style='color:#34D399'>▲</span> = Uptrend (EMA50 above EMA200)<br>"
         "• <span style='color:#F24B5A'>▼</span> = Downtrend (EMA50 below EMA200)<br>"
         "• <span style='color:#34D399'>↗</span> = Bullish RSI divergence (reversal up)<br>"
         "• <span style='color:#F24B5A'>↘</span> = Bearish RSI divergence (reversal down)<br>"
         "• ⚠ = Auto-trade blocked (Hybrid mode, RSI extreme)<br>"
         "• <b>A+ / A</b> badge = Professional-grade signal (trade with confidence)",
         ["How do signals work?", "What is Hybrid mode?", "Contact support"]),

        (["grade", "a+", "a plus", "quality", "pro", "best trade", "ranking", "abc", "a b c"],
         "<b>⭐ Signal Grading (A+ / A / B / C)</b><br>"
         "Every signal is graded by professional criteria:<br><br>"
         "• <b style='color:#34D399'>A+</b> (Elite): Trend aligned + structure + correct zone + confirmation — TRADE<br>"
         "• <b style='color:#F7D774'>A</b> (Good): Trend aligned + strong enough — TRADE<br>"
         "• <b style='color:#F5A623'>B</b> (Marginal): Missing key factors — manual only<br>"
         "• <b style='color:#5E6F8C'>C</b> (Weak): Don't trade<br><br>"
         "Use <b>PRO mode</b> to see only A+ and A signals. Toggle 'ALL' to compare.",
         ["How do signals work?", "What is SMC?", "Contact support"]),

        (["smc", "smart money", "ict", "structure", "order block", "fvg", "ote", "premium", "discount"],
         "<b>🧠 SMC / ICT Smart Money Concepts</b><br>"
         "Our bot uses institutional-grade analysis:<br><br>"
         "• <b>Market Structure</b> (BOS/CHoCH) — detects trend breaks<br>"
         "• <b>OTE Entry Zones</b> — ideal pullback entry (62-79% Fib)<br>"
         "• <b>Premium/Discount</b> — only buys in discount, sells in premium<br>"
         "• <b>Liquidity Sweeps</b> — stop-hunt detection (high probability)<br>"
         "• <b>Order Blocks</b> — institutional entry zones<br>"
         "• <b>Structural SL</b> — stop-loss at swing level, not random ATR",
         ["How do signals work?", "What is A+ grade?", "Contact support"]),

        (["scalp", "scalping", "deriv", "call", "put", "15 min", "30 min", "options"],
         "<b>⚡ Scalping Engine</b><br>"
         "• Scans all instruments for short-term momentum setups<br>"
         "• Durations: <b>5min / 15min / 30min</b><br>"
         "• Auto-trades on Deriv as CALL/PUT contracts (LIVE mode + token required)<br>"
         "• Each scalp shows Entry, SL, TP1, TP2 + grade badge<br>"
         "• Cooldown prevents duplicate trades on same symbol<br>"
         "• Copy cards work even on closed markets (crypto 24/7)",
         ["How does auto-trade work?", "How do signals work?", "Contact support"]),

        (["scaling", "position size", "scale in", "cooldown", "loss cooldown"],
         "<b>📊 Position Scaling & Loss Cooldown</b><br>"
         "Professional risk management built-in:<br><br>"
         "• <b>Position Scaling:</b> Enter 50% at start → add 30% at +1R → add 20% at +2R<br>"
         "• <b>Loss Cooldown:</b> After a stop-loss hit, that symbol is blocked for 12 bars<br>"
         "• Prevents revenge trading and maximizes winning positions<br>"
         "• Fully automatic — no manual intervention needed",
         ["How do signals work?", "What is A+ grade?", "Contact support"]),

        (["market", "open", "closed", "hours", "session", "weekend", "time"],
         "<b>🌐 Market Hours</b><br>"
         "• <b>Crypto</b> (BTC, ETH, SOL): open 24/7<br>"
         "• <b>Forex</b> (EUR/USD etc.): open Mon-Fri, closed weekends<br>"
         "• <b>Metals</b> (Gold, Silver): open Mon-Fri, closed weekends<br>"
         "• Closed markets show a 🔒 CLOSED tag and greyed-out signals<br>"
         "• Sydney opens Sunday 22:00 UTC; full session Mon-Fri",
         ["How do signals work?", "Contact support"]),

        (["guardrail", "safety", "risk", "limit", "cap", "protection", "daily loss"],
         "<b>🛡️ Guardrails & Risk Control</b><br>"
         "• <b>6 trades/day cap</b> on live auto-trade<br>"
         "• <b>65% minimum strength</b> for auto-trades<br>"
         "• <b>5% daily loss limit</b> — auto-trade halts if hit<br>"
         "• <b>3 consecutive losses</b> = circuit breaker halt<br>"
         "• <b>Economic news blackout</b> pauses around high-impact events<br>"
         "• <b>Trailing stop-loss</b> locks in profits automatically",
         ["What is Hybrid mode?", "How do signals work?", "Contact support"]),

        (["backtest", "back test", "walk forward", "overfit", "validate", "strategy"],
         "<b>🔬 Backtesting & Validation</b><br>"
         "• <b>Run Backtest</b> replays real OHLC history through the live strategy<br>"
         "• <b>🛡 Validate (Anti-Overfit)</b> runs walk-forward analysis: splits data "
         "into train/test windows to check if the strategy is real or curve-fitted<br>"
         "• A <b>Robustness Score (0-100)</b> tells you if the edge is genuine<br>"
         "• Always check this before trusting any strategy with real money",
         ["How do signals work?", "Contact support"]),

        (["admin", "elite", "owner", "upgrade", "set email", "administrator"],
         "<b>👑 Admin Elite Access</b><br>"
         "If you're the platform owner:<br>"
         "1. Register / login<br>"
         "2. Go to the <b>Subscription</b> card<br>"
         "3. Click <b>'set email for admin'</b><br>"
         "4. Enter the owner email to claim Elite tier<br><br>"
         "Only the exact owner email triggers the upgrade (secure).",
         ["What are the plans?", "Contact support"]),

        (["oanda", "broker", "connect", "live trade", "mt4", "mt5", "ftmo"],
         "<b>🔌 Broker Connections</b><br>"
         "• <b>OANDA</b>: REST API bridge is built (needs your API token + account ID in Render)<br>"
         "• <b>FTMO / MT4 / MT5</b>: no API available — use Copy Cards / CSV manually<br>"
         "• Copy Cards are designed for manual execution on any platform",
         ["How to use copy cards?", "Contact support"]),

        (["email", "mail", "contact", "support", "help", "whatsapp", "phone", "reach"],
         "<b>📞 Contact Support</b><br>"
         "We're here to help! Reach us via:<br>"
         "<b>📧 Email:</b> " + _email_link_html("QUARSHFX Support", settings.support_email) + "<br>"
         "<b>💬 WhatsApp:</b> " + _whatsapp_link_html("Hello QUARSHFX, I need help", "+" + settings.support_whatsapp) + "<br><br>"
         "Owner: <b>" + settings.support_owner_name + "</b><br>"
         "Response time: usually within a few hours.",
         []),

        (["hello", "hi ", "hey", "greetings", "good morning", "good afternoon", "good evening", "start"],
         f"<b>👋 Welcome to QUARSHFX Intelligence!</b><br>"
         f"I'm your AI assistant. How may we help you?<br><br>"
         f"Ask me about: <b>pricing</b>, <b>signals</b>, <b>copy cards</b>, "
         f"<b>market hours</b>, <b>guardrails</b>, <b>backtesting</b>, or anything else.",
         ["What are the plans?", "How do signals work?", "Contact support"]),

        (["thank", "thanks", "appreciate", "great", "awesome", "good job"],
         "You're welcome! 😊<br>Is there anything else I can help you with?",
         ["How do signals work?", "Contact support"]),

        (["who", "what is quarshfx", "about", "company", "founder"],
         f"<b>About QUARSHFX Intelligence</b><br>"
         f"An AI-driven forex, metals & crypto signal platform built by "
         f"<b>{settings.support_owner_name}</b> in Accra, Ghana 🇬🇭.<br><br>"
         f"We provide professional signals with Entry/SL/TP copy cards, "
         f"real-time market data, AI modeling, and risk guardrails.<br><br>"
         f"⚠ Decision support, not guaranteed profit.",
         ["What are the plans?", "How do signals work?", "Contact support"]),
    ]


def get_response(user_message: str) -> dict:
    """Match the user's message against the knowledge base and return a response.

    Returns: {reply, suggestions, whatsapp_link, email_link, escalated}
    """
    msg = (user_message or "").lower().strip()

    # Always-available contact links
    base = {
        "whatsapp_link": _whatsapp_link("Hello QUARSHFX, I need help with: " + user_message[:80]),
        "email_link": _email_link("QUARSHFX Support Request"),
        "support_email": settings.support_email,
        "support_whatsapp": "+" + settings.support_whatsapp,
    }

    if not msg:
        return {**base, "reply": "👋 Welcome! How may I help you today?", "suggestions": ["What are the plans?", "How do signals work?", "Contact support"]}

    kb = _build_kb()
    best_match = None
    best_score = 0
    for keywords, response, suggestions in kb:
        score = sum(1 for kw in keywords if kw in msg)
        # weight longer keyword matches higher (more specific)
        if score > best_score:
            best_score = score
            best_match = (response, suggestions)

    if best_match and best_score > 0:
        response, suggestions = best_match
        return {**base, "reply": response, "suggestions": suggestions}

    # No match — offer human escalation
    wa = _whatsapp_link_html("Hello QUARSHFX, I have a question", "Chat on WhatsApp (+" + settings.support_whatsapp + ")")
    em = _email_link_html("QUARSHFX Support Request", "Email " + settings.support_email)
    return {**base,
            "reply": ("I'm not sure about that one. Let me connect you with our team 👇<br><br>"
                      "<b>💬</b> " + wa + "<br>"
                      "<b>📧</b> " + em + "<br><br>"
                      "Or try asking about: <b>pricing</b>, <b>signals</b>, <b>copy cards</b>, "
                      "<b>market hours</b>, <b>guardrails</b>, or <b>backtesting</b>."),
            "suggestions": ["What are the plans?", "How do signals work?", "Contact support"]}
