# 📘 QUARSHFX Intelligence — The Complete Beginner's Guide
### (Read this like a story. Zero technical knowledge needed.)

**Built by:** Samuel Kwame Quarshie
**Email:** Samuelquarshie184@gmail.com · **Phone:** +233 558 103 988 · **Location:** Accra, Ghana

---

## 📖 PART 1 — What Did We Actually Build? (In Plain Words)

Imagine you have a **very fast, never-sleeping assistant** who:

1. 📡 **Watches 9 money-markets all day and night** — every 10 seconds, like a security guard checking cameras.
2. 🧮 **Does the math** that professional traders do (is the price going up or down? is it too high? too low? how strong is the move?).
3. 🎯 **Writes you a trading idea** — *"I think EUR/USD will go DOWN. If you want to trade: enter here, protect yourself here (stop-loss), take profit here."*
4. 🔔 **Rings a bell** when it sees a really strong opportunity.
5. ✉️ **Can send you messages** on Email, Telegram, or WhatsApp.
6. 🤖 **Can even place trades automatically** for you (if you connect it to a real broker and turn that on).
7. 📊 **Keeps a record** of every trade — wins, losses, your money balance — so you can see how you're doing.
8. 🧠 **Learns over time** — it remembers which trades won and lost, and slowly gets smarter.
9. 🔬 **Can test itself on old data** — like a student doing past exam papers to see how good their strategy is.
10. 📱 **Installs on your phone** like a real app.

That's QUARSHFX Intelligence. It is **real, working software** — not a fake demo.

### Is it guaranteed to make you money?
**No. And nobody honest will promise that.** Trading is risky. This tool gives you *information and ideas* (we call it "decision support"). The disclaimer is built into the app itself. Never trade money you cannot afford to lose.

---

## 💱 PART 2 — The Currencies & Markets We Are Looking At

The bot watches **9 things** (we call them "instruments"). Here they are, explained simply:

### 🏦 The 6 Forex Majors (currency pairs)
A "currency pair" means: *"how much of the second money do I need to buy one of the first money?"*

| Pair | What it means | Why it matters |
|------|----------------|----------------|
| **EUR/USD** | Euro vs US Dollar | The **#1 most traded pair in the world**. Europe + USA economy. |
| **GBP/USD** | British Pound vs US Dollar | Called "Cable". Big, popular, moves a lot. |
| **USD/JPY** | US Dollar vs Japanese Yen | Asia's biggest. Yen is a "safe haven" — people rush to it in fear. |
| **USD/CHF** | US Dollar vs Swiss Franc | Switzerland's money. Another safe-haven currency. |
| **AUD/USD** | Australian Dollar vs US Dollar | Tied to gold and commodities. Reflects Asia-Pacific trade. |
| **USD/CAD** | US Dollar vs Canadian Dollar | Called "Loonie". Tied to oil prices (Canada sells lots of oil). |

> These 6 are the "majors" because they make up about **80% of all forex trading on Earth**. They have the most buyers and sellers, so they are the most predictable and have the lowest costs to trade.

### 🥇 Gold (XAU/USD)
The symbol "XAU" is the chemical code for gold. This tracks the **price of gold in US dollars**. Gold is the oldest "safe" money in human history. When people are scared (wars, crashes, inflation), gold usually goes **up**.

### 🥈 Silver (XAG/USD)
"XAG" is silver's chemical code. Silver is like gold's little brother — it also holds value, but it moves faster and is used in industry (electronics, solar panels).

### ₿ Bitcoin (BTC/USD)
The most famous cryptocurrency. It trades **24 hours a day, 7 days a week** — it never sleeps, even on weekends. Very volatile (big swings up and down), which means big opportunities AND big risks.

### Where does the live price data come from? (All FREE)
| Market | Live data source | Real? |
|--------|------------------|-------|
| Forex (6 pairs) | **European Central Bank** (via Frankfurter API) | ✅ Real, official bank rates |
| Gold & Silver | **Yahoo Finance** (COMEX futures) | ✅ Real market prices |
| Bitcoin | **CoinGecko** | ✅ Real exchange prices |

**You are not seeing fake numbers.** These are the actual live prices from real financial institutions.

---

## 🧩 PART 3 — What Each Piece Does (The "Org Chart")

Think of the app like a company with different departments:

```
┌─────────────────────────────────────────────────────┐
│           QUARSHFX INTELLIGENCE (the company)        │
├─────────────────────────────────────────────────────┤
│                                                      │
│  📡 DATA ENGINE     = the "eyes"                     │
│     Watches the 9 markets, fetches live prices       │
│                                                      │
│  🧮 SIGNAL ENGINE   = the "brain"                    │
│     Does the math: RSI, EMA, MACD, strength score    │
│     Decides BUY / SELL / WAIT                        │
│     Calculates Entry, Stop-Loss, Take-Profit         │
│                                                      │
│  🤖 AI MODEL        = the "student"                  │
│     A machine-learning brain trained on real history │
│     Gets smarter as it sees more trade results       │
│                                                      │
│  🔌 BROKER BRIDGE   = the "hands"                    │
│     Connects to OANDA (a real broker) to place       │
│     actual trades when you allow it                  │
│                                                      │
│  💾 PERSISTENCE     = the "memory"                   │
│     Saves everything (trades, balance, settings)     │
│     in a database so nothing is lost on restart      │
│                                                      │
│  🔔 NOTIFIER        = the "messenger"                │
│     Sends alerts via Email / Telegram / WhatsApp     │
│                                                      │
│  🔬 BACKTESTER      = the "historian"                │
│     Tests the strategy on old data to prove if it    │
│     would have made money                            │
│                                                      │
│  🔐 AUTH SYSTEM     = the "bouncer"                  │
│     Gives each trader their own private account      │
│     so nobody sees anyone else's trades              │
│                                                      │
│  📱 DASHBOARD       = the "control room"              │
│     The beautiful screen you look at — shows         │
│     signals, prices, your money, charts              │
│                                                      │
└─────────────────────────────────────────────────────┘
```

---

## 🚀 PART 4 — Build & Deploy, Step by Step (From Zero)

> **Read carefully.** I will explain EVERY word. Do not skip steps. Each step is small.

### What you will need before you start (all free):
1. A **computer** (Windows, Mac, or Linux — any works)
2. An **internet connection**
3. A **phone number** (for some free accounts)
4. About **1–2 hours** of your time
5. **Patience** — if something goes wrong, re-read the step

---

### STEP 1: Install Python (the language the app speaks)

Python is like a translator — it reads the code and makes the computer do things.

**For Windows:**
1. Go to 👉 **python.org/downloads**
2. Click the big yellow button **"Download Python 3.12"**
3. Open the file you downloaded
4. ⚠️ **IMPORTANT:** At the very bottom of the installer, there is a checkbox that says **"Add Python to PATH"**. **CHECK THIS BOX.** (If you forget, nothing will work later.)
5. Click **"Install Now"** and wait.
6. When it says "Setup was successful," click **Close**.

**For Mac:**
1. Same — go to **python.org/downloads**, download, install.

**To check it worked:**
- Windows: press the **Windows key**, type `cmd`, press Enter. A black box opens.
- Mac: press **Command + Space**, type `Terminal`, press Enter.
- Type this and press Enter:
  ```
  python --version
  ```
- If you see `Python 3.12.x` — **success!** 🎉

---

### STEP 2: Get the QUARSHFX code onto your computer

Your app code is in a folder. You need that folder on your computer.

**If you received the code as a ZIP file:**
1. Find the ZIP file (probably called `quarshfx.zip`)
2. Right-click it → **"Extract All"** (Windows) or double-click (Mac)
3. You now have a folder called `quarshfx`

**If it's on GitHub (a code-storage website):**
1. Go to the GitHub page
2. Click the green **"<> Code"** button → **"Download ZIP"**
3. Extract it as above

> 📍 **Remember where this folder is.** For example: `C:\Users\Samuel\Desktop\quarshfx` or Mac `~/Desktop/quarshfx`. This location is important.

---

### STEP 3: Open the command line in that folder

The "command line" is how you talk to the computer in text instead of clicking.

1. Open your folder `quarshfx` in your file explorer
2. **Windows:** Click the address bar at the top (where it shows the folder path), type `cmd`, press Enter. A black window opens **inside your folder.**
3. **Mac:** Open Terminal, type `cd ` (with a space after), then drag your `quarshfx` folder into the window, press Enter.

**Check you're in the right place** — type:
```
dir
```
(Windows) or `ls` (Mac). You should see files like `main.py`, `requirements.txt`, and folders like `core` and `static`. If yes — **you're in the right place.** ✅

---

### STEP 4: Install the app's ingredients (dependencies)

Your app needs some helper-tools to run. We install them all at once.

In that same black/terminal window, type:
```
pip install -r requirements.txt
```
Press Enter. **Wait 2–5 minutes.** You'll see lots of text scrolling — that's normal. It's downloading things like FastAPI (the web framework), numpy (math), httpx (internet fetching).

When it finishes and shows your folder path again — **done.** ✅

> ⚠️ If you see red error text: re-read Step 1 (did you check "Add to PATH"?). Try again.

---

### STEP 5: Run the app on YOUR computer! 🎉

In the same window, type:
```
uvicorn main:app --reload --port 8000
```
Press Enter. You'll see text like:
```
INFO:     Uvicorn running on http://127.0.0.1:8000
```

**Now open your internet browser** (Chrome, Safari, Edge — any) and type in the address bar:
```
http://localhost:8000
```
Press Enter.

### 🎉🎉🎉 YOU SHOULD SEE YOUR DASHBOARD!

The gold QUARSHFX logo, live prices moving, signals appearing. **This is your app, running on your computer.** Be proud — you did this.

> To **stop** the app: go back to the black window and press **Ctrl + C** (Windows) or **Command + C** (Mac).

---

### STEP 6: (Optional but powerful) Connect a real broker to trade

This is how the bot can place **real trades**. We use **OANDA** — a trusted, regulated broker with a **free practice account** (real prices, real trades, but fake money — so you can learn with zero risk).

1. Go to 👉 **oanda.com**
2. Sign up — choose **"Try a free practice account"** (it costs nothing)
3. Verify your email
4. Once logged in, find **"Manage API Access"** (sometimes under "My Services" or "Tools")
5. Click **"Generate API Token"** — copy the long code it gives you (save it somewhere safe!)
6. Copy your **Account ID** (looks like `001-001-1234567-001` — shown on your account page)
7. Now open the file called **`.env`** in your `quarshfx` folder (use Notepad / TextEdit)
   - If you only see `.env.example`, copy it and rename the copy to `.env`
8. Find these lines and fill them in:
   ```
   OANDA_API_TOKEN= paste-your-token-here
   OANDA_ACCOUNT_ID= paste-your-account-id-here
   OANDA_ENVIRONMENT=practice
   ```
9. Save the file. Restart the app (Step 5).
10. On the dashboard, click **"Re-read .env"** — the Broker panel turns green!

Now if you switch to **LIVE mode** and turn on **Auto-Trade**, strong signals place **real orders on your OANDA practice account**. (It's still fake money until you switch `OANDA_ENVIRONMENT=live` — only do that when fully ready and after much practice.)

---

### STEP 7: (Optional) Connect email alerts

So the bot can email you signals:

1. Go to your **Google Account** → **Security**
2. Turn ON **2-Step Verification** (it asks for your phone — say yes)
3. Search **"App passwords"** in Google (or go to myaccount.google.com/apppasswords)
4. Create a password named **"QUARSHFX"** — Google gives you a 16-letter code
5. In your `.env` file, fill in:
   ```
   SMTP_USER=your-email@gmail.com
   SMTP_PASSWORD=the-16-letter-code
   EMAIL_TO=your-email@gmail.com
   ```
6. Save, restart the app, click **"Send Test Email"** on the dashboard.
7. Check your inbox — you got a real signal email! ✉️

---

### STEP 8: Put it on the INTERNET (so anyone in the world can visit it)

Right now your app only works on **your computer**. To make it a real website (`https://something.com`), we "deploy" it. We use **Render** (free, easiest).

**Step 8a — Put your code on GitHub (a storage website for code):**
1. Go to 👉 **github.com** → sign up (free)
2. Click the **+** in the top-right → **"New repository"**
3. Name it `quarshfx` → click **"Create repository"**
4. GitHub shows you some commands. Instead, do this simpler way:
   - Download **GitHub Desktop** from desktop.github.com
   - Install it, sign in with your GitHub account
   - Click **"Add"** → **"Add existing repository** → choose your `quarshfx` folder
   - If it asks to "create a repository here," say yes
   - At the bottom-left, type a message like `"my forex bot"`, click **"Commit to main"**
   - Click **"Push origin"** (top right)
   - Your code is now on the internet (privately — only you can see it)

**Step 8b — Deploy on Render:**
1. Go to 👉 **render.com** → sign up (free)
2. Click **"New +"** → **"Blueprint"**
3. Connect your GitHub account (say yes to permissions)
4. Select your `quarshfx` repository
5. Render reads your `render.yaml` file automatically and knows what to do
6. It shows you the settings — click **"Apply"**
7. ⏳ Wait 2–3 minutes. Render is building your app.
8. When done, Render gives you a link like:
   ```
   https://quarshfx-intelligence.onrender.com
   ```
9. **CLICK IT. Your app is now LIVE ON THE INTERNET!** 🌍🎉

> Anyone in the world can now visit that link and see your forex dashboard.

**Step 8c — Add your secrets on Render:**
1. In Render, click your service → **"Environment"** tab
2. Add each secret (same as your `.env` file):
   - `OANDA_API_TOKEN`, `OANDA_ACCOUNT_ID`, `SMTP_USER`, `SMTP_PASSWORD`, etc.
3. Render restarts automatically. Now your live website has the broker + email connected.

> ⚠️ **Free Render note:** the website "sleeps" after 15 minutes of nobody visiting. The first visit after sleep takes ~30 seconds to wake up. For a permanent never-sleep site, upgrade to **Starter ($7/month)** — which also gives a disk so your trade history survives restarts.

---

### STEP 9: Install it on your PHONE as a real app 📱

Now that it's a live website:

**On Android (Chrome browser):**
1. Open your live link in Chrome
2. Tap the **three dots** (⋮) top-right
3. Tap **"Install app"** or **"Add to Home screen"**
4. QUARSHFX appears on your phone like a real app! 📲

**On iPhone (Safari):**
1. Open your live link in Safari
2. Tap the **Share** button (square with up-arrow, bottom of screen)
3. Tap **"Add to Home Screen"**
4. Tap **"Add"** — done!

It now launches full-screen like a native app, with the gold QUARSHFX icon. It even works offline (shows your last signals when no internet).

---

## ✅ PART 5 — Final Checklist (tick these off)

- [ ] Python installed (`python --version` works)
- [ ] Code folder on computer
- [ ] `pip install -r requirements.txt` completed
- [ ] App runs locally (`http://localhost:8000` shows dashboard)
- [ ] OANDA practice account + token connected (broker panel green)
- [ ] Email alerts working ("Send Test Email" succeeded)
- [ ] Code pushed to GitHub
- [ ] Deployed on Render (live URL works)
- [ ] Secrets added on Render
- [ ] Installed on phone as app
- [ ] Tested creating a user account (register)
- [ ] Ran a backtest to see strategy performance

---

## 💡 PART 6 — My Honest Recommendations to Finalize the Bot

Here is what I recommend you add, **in order of importance**:

### 🔴 HIGH PRIORITY (do these first)

**1. Telegram Bot** (2 hours to set up)
- Right now signals go to email. But traders want **instant** notifications on their phone.
- Telegram is free, instant, and used by every professional trader.
- Create a bot via **@BotFather** on Telegram (takes 5 minutes), paste the token into `.env`.
- This is the single biggest upgrade for daily usability.

**2. More Cryptocurrencies** (easy to add)
- Add **Ethereum (ETH)**, **Solana (SOL)**, **BNB**, **XRP** — all free via CoinGecko (already connected).
- Crypto trades 24/7, so your bot is never "bored."

**3. Daily Loss Limit (Risk Governor)**
- Add a rule: *"if I lose $X (or X%) in one day, STOP all trading automatically."*
- This is what separates professionals from gamblers. It protects your money.
- I can add a "max daily drawdown" kill-switch.

### 🟡 MEDIUM PRIORITY

**4. More Forex Pairs (Crosses)**
- Add popular "crosses" that don't include USD: **EUR/GBP, EUR/JPY, GBP/JPY, AUD/JPY**.
- These often have strong, clean trends and trade well in different time zones.

**5. Trailing Stop-Loss**
- Instead of a fixed take-profit, the stop "follows" the price as it moves in your favor — locking in profit while letting winners run.
- This dramatically improves the risk-reward.

**6. Multi-Timeframe Confirmation**
- Right now the bot looks at one timeframe. Pros check multiple (e.g., "is the 1-hour AND the 4-hour both pointing up?").
- Only give a signal when 2+ timeframes agree → fewer false signals.

**7. Economic Calendar Integration**
- Big news (interest rate decisions, jobs reports) causes wild price swings.
- Connect a free news feed and **pause auto-trading 15 minutes before/after major news.**

### 🟢 NICE TO HAVE (later)

**8. A Marketing/Landing Page**
- A beautiful public page explaining QUARSHFX, with the owner's contact, a "Sign Up" button, and screenshots.
- If you want students/customers, this is how people find you.

**9. Subscription / Payment Integration**
- If you want to charge for premium signals or training, integrate **Paystack** (works in Ghana 🇬🇭) or **Stripe**.
- Offer a free tier (delayed signals) and a paid tier (instant + auto-trade).

**10. Copy-Trading Leaderboard**
- Show top-performing traders (with their permission). New users can "copy" their best traders.
- This builds community and trust.

**11. Voice Alerts**
- The bell rings (audio). Add a spoken alert: *"Strong signal on Gold, buy now."*
- Great for traders who step away from the screen.

**12. AI Model Upgrade**
- The current AI is a simple linear model (honest ~52% accuracy). Later, upgrade to a neural network or gradient-boosted trees for better pattern recognition.
- Only worth doing once you have lots of real trade data to learn from.

---

## 🛡️ FINAL WORD — Stay Safe, Stay Honest

**This bot is a powerful tool, not a magic money machine.** Here is my honest advice:

1. **Start in DEMO mode.** Trade fake money for at least 1–2 months. If you can't make fake money, you won't make real money.
2. **Risk only 1–2% per trade.** Never bet your whole account on one signal.
3. **Always use a stop-loss.** The bot sets one automatically — never remove it.
4. **Respect the 6-trades-per-day limit.** It exists to protect you from over-trading.
5. **Past performance ≠ future results.** A good backtest does not guarantee future profit.
6. **Never trade money you cannot afford to lose.** This is the golden rule.

---

**You now have a real, professional, AI-powered forex signal platform — built from nothing, ready for the world.**

If you get stuck on any step, re-read it slowly. If still stuck, email me: **Samuelquarshie184@gmail.com** or call **+233 558 103 988**.

Go make Samuel Quarshie proud. 🚀🇬🇭

---

*© QUARSHFX Intelligence · Built by Samuel Kwame Quarshie · Accra, Ghana*
