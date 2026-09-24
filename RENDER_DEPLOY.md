# 🚀 Render Deploy — SUPER SIMPLE Guide for Beginners

## You're about to put QUARSHFX on the internet permanently (24/7)!

**Time needed:** 15–20 minutes
**Cost:** FREE (paid option available later for no-sleep + data saving)

---

## WHAT YOU NEED (3 free accounts):
1. ✅ **GitHub** account (code storage website) — github.com
2. ✅ **Render** account (the host that runs your app 24/7) — render.com
3. ✅ Your `quarshfx.zip` file (already on your computer)

---

## STEP 1: Put your code on GitHub (5 minutes)

### 1a. Create a GitHub account
1. Go to **github.com**
2. Click **Sign up** (top right)
3. Fill in your email, make a password, choose a username
4. Verify your email (check your inbox for a code from GitHub)

### 1b. Create a new repository (a folder on GitHub)
1. Once logged in, click the **+** icon (top right) → **New repository**
2. In "Repository name" type: `quarshfx`
3. Scroll down, click **Create repository** (green button)
4. You now see a page with instructions — **ignore them**, go to step 1c

### 1c. Upload your code using GitHub Desktop (EASIEST way)
1. Go to **desktop.github.com** → download and install GitHub Desktop
2. Open it, sign in with your GitHub account
3. Click **"Add" → "Clone repository"**
4. Find `quarshfx` in the list → click it → **Clone**
5. Remember the "Local path" it shows (like `C:\Users\You\Documents\quarshfx`)
6. **Now open that folder on your computer** and DELETE everything inside
7. **Extract your `quarshfx.zip`** and copy ALL the files into that folder
8. Go back to GitHub Desktop — you'll see lots of files listed as "changed"
9. At the bottom-left, in the "Summary" box, type: `my forex bot`
10. Click **"Commit to main"** (blue button)
11. Click **"Push origin"** (top right, blue button)
12. ✅ Your code is now on GitHub!

### Alternative: Upload files directly on GitHub's website
If GitHub Desktop doesn't work for you:
1. Go to your repository page on github.com
2. Click **"uploading an existing file"** (look for this link)
3. Drag ALL your quarshfx files into the box
4. Click **"Commit changes"**
5. ✅ Done (you may need to create the folders `core`, `static`, `templates` first)

---

## STEP 2: Deploy on Render (10 minutes)

### 2a. Create a Render account
1. Go to **render.com**
2. Click **Sign Up** (top right)
3. Choose **"GitHub"** to sign up (connects your accounts)
4. Authorize Render to access your GitHub

### 2b. Create your app
1. Once logged in, click **"New +"** (top right) → **"Blueprint"**
2. Select your `quarshfx` repository
3. Render reads your `render.yaml` file automatically!
4. You'll see it created a service called **"quarshfx-intelligence"**
5. Click **"Apply"** (or "Create")
6. ⏳ **Wait 2–3 minutes.** Render is installing and starting your app.

### 2c. Get your LIVE URL!
1. On your Render dashboard, click your service name
2. At the top, you'll see a URL like:
   ```
   https://quarshfx-intelligence.onrender.com
   ```
3. **CLICK IT — YOUR APP IS NOW LIVE ON THE INTERNET!** 🎉🌍

### 2d. Add your secrets (optional but recommended)
1. In Render, click your service → **"Environment"** tab (left menu)
2. Click **"Add Environment Variable"** for each secret:
   - Key: `OANDA_API_TOKEN` → Value: your-token (for real trades)
   - Key: `OANDA_ACCOUNT_ID` → Value: your-account-id
   - Key: `OANDA_ENVIRONMENT` → Value: `practice`
   - Key: `SMTP_USER` → Value: your-email@gmail.com (for email alerts)
   - Key: `SMTP_PASSWORD` → Value: your-app-password
   - Key: `EMAIL_TO` → Value: your-email@gmail.com
3. After adding all secrets, Render auto-restarts your app
4. Now your live site has broker + email connected!

---

## STEP 3: Install on your phone 📱
1. Open your Render URL on your phone's browser
2. **Android:** tap ⋮ → "Install app"
3. **iPhone:** tap Share → "Add to Home Screen"
4. ✅ QUARSHFX is now a real app on your phone!

---

## ⚠️ HONEST NOTES about the FREE Render tier:

| Feature | Free Tier | Starter ($7/mo) |
|---------|-----------|-----------------|
| **Uptime** | Sleeps after 15 min idle (30s to wake) | Runs 24/7, never sleeps |
| **Data persistence** | Resets on each deploy (SQLite wipes) | Add a disk → data survives |
| **Speed** | Good | Faster |

**My honest recommendation:** Start on FREE to confirm it works. Once you're happy, upgrade to **Starter ($7/mo)** + add a 1GB disk so your trades and AI model survive restarts. That's the setup for a serious platform.

---

## 🆘 IF SOMETHING GOES WRONG:

**"Build failed"** → Check your GitHub repo has `requirements.txt` at the top level

**"Deploy failed / health check failed"** → Your app took too long to start. Wait 5 min and Render will retry.

**"Page shows error"** → Check Render → your service → "Logs" tab. Look for red error text.

**Email me the error:** Samuelquarshie184@gmail.com or call +233 558 103 988

---

## ✅ AFTER DEPLOY — VERIFY IT WORKS:
Open your Render URL and add `/api/health` to the end:
```
https://quarshfx-intelligence.onrender.com/api/health
```
You should see:
```json
{"status":"ok","app":"QUARSHFX Intelligence","env":"production","phase":7}
```

**That means your app is LIVE on the internet, 24/7!** 🚀

---
Built by **Samuel Kwame Quarshie** · Accra, Ghana 🇬🇭
