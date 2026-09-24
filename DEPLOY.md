# 🚀 Deploy QUARSHFX Intelligence to the Internet

This app is **deploy-ready**. Two real deploy bugs were caught & fixed in this phase:
1. ~~gunicorn missing from requirements.txt~~ → fixed
2. ~~multi-worker breaking the scheduler~~ → switched to single-worker uvicorn (correct for this architecture)

A clean-room test passed: all 22 endpoints HTTP 200, 9/9 instruments live, zero errors.

---

## Prerequisites
- A **GitHub account** (free)
- The code pushed to a GitHub repo
- For live trading/email (optional): OANDA token + Gmail app password

---

## Option A — Render (easiest, recommended)

1. **Push to GitHub**
   ```bash
   cd quarshfx
   git init && git add . && git commit -m "QUARSHFX Intelligence — deploy ready"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/quarshfx.git
   git push -u origin main
   ```

2. **Connect Render**
   - Go to **[render.com](https://render.com)** → sign up (free)
   - **New +** → **Blueprint**
   - Select your GitHub repo → Render reads `render.yaml` automatically
   - It creates a **free web service** named `quarshfx-intelligence`

3. **Add secrets** (Environment tab → add each):
   ```
   OANDA_API_TOKEN=your-token          (optional — for real trades)
   OANDA_ACCOUNT_ID=001-001-...        (optional)
   OANDA_ENVIRONMENT=practice
   SMTP_USER=you@gmail.com             (optional — for email alerts)
   SMTP_PASSWORD=xxxx-xxxx-xxxx-xxxx   (Gmail app password)
   EMAIL_TO=you@gmail.com
   ```

4. **Deploy** → click **Create** → live in ~2 min at `https://quarshfx-intelligence.onrender.com`

> ⚠️ Free Render tier **sleeps after 15 min idle** and has no persistent disk (SQLite/ML reset on redeploy). Upgrade to **Starter ($7/mo)** for no-sleep + a 1GB disk so trades/model persist.

---

## Option B — Railway

```bash
npm i -g @railway/cli          # or: brew install railway
railway login
cd quarshfx
railway init                   # links to a Railway project (reads railway.json)
railway variables set OANDA_API_TOKEN=your-token   # repeat for each secret
railway up                     # deploys → live URL printed
```

Railway gives you a live URL immediately. Add a **volume** (Settings → Volumes → `/app/data`) for SQLite persistence.

---

## Option C — Fly.io (free persistent volume)

```bash
curl -L https://fly.io/install.sh | sh
fly launch --no-deploy        # reads fly.toml
fly secrets set OANDA_API_TOKEN=xxx OANDA_ACCOUNT_ID=xxx
fly deploy                    # live at https://quarshfx-intelligence.fly.dev
```
Fly.io includes a 1GB persistent volume (in `fly.toml`) so SQLite + ML model survive deploys.

---

## Install as a Mobile App (PWA)

Once deployed, open the live URL on your phone:
- **Android (Chrome):** menu (⋮) → **Install app**
- **iPhone (Safari):** Share → **Add to Home Screen**

It launches full-screen like a native app with the gold QUARSHFX icon, works offline (cached shell + last data), and updates itself.

---

## Verify the deploy worked
```bash
curl https://YOUR-APP_URL/api/health
# → {"status":"ok","app":"QUARSHFX Intelligence","env":"production","phase":7}
```

## Production checklist
- [ ] HTTPS (Render/Railway/Fly all provide this automatically — required for PWA)
- [ ] Secrets set as env vars (never commit `.env`)
- [ ] Persistent volume at `/app/data` for SQLite + ML (paid plan)
- [ ] `OANDA_ENVIRONMENT=practice` until you've tested thoroughly
- [ ] The `.gitignore` excludes `.env`, `quarshfx.db`, `ml_model.json`

---
Built by **Samuel Kwame Quarshie** · Samuelquarshie184@gmail.com · +233 558 103 988 · Accra, Ghana
