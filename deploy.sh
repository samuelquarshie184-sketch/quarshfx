#!/usr/bin/env bash
# QUARSHFX Intelligence — one-command deploy helper.
# Runs a local preflight (does the app boot in production mode?) then prints
# the exact commands for the cloud platform of your choice.
set -e

cd "$(dirname "$0")"
echo "============================================================"
echo "  QUARSHFX INTELLIGENCE — DEPLOY PREFLIGHT"
echo "============================================================"
echo ""

# 1. Verify imports
echo "[1/4] Import check..."
python -c "import main; print('  ✅', len(main.app.routes), 'routes load')" || { echo "  ❌ import failed"; exit 1; }

# 2. Boot in production mode
echo "[2/4] Booting in production mode (APP_ENV=production)..."
APP_ENV=production uvicorn main:app --host 127.0.0.1 --port 8123 --no-access-log > /tmp/qfx_preflight.log 2>&1 &
PID=$!
sleep 14

# 3. Health + key endpoints
echo "[3/4] Endpoint checks..."
curl -sf http://127.0.0.1:8123/api/health > /dev/null && echo "  ✅ /api/health" || { echo "  ❌ health"; kill $PID 2>/dev/null; exit 1; }
curl -sf -o /dev/null http://127.0.0.1:8123/ && echo "  ✅ dashboard" || echo "  ⚠️ dashboard"
curl -sf -o /dev/null http://127.0.0.1:8123/manifest.json && echo "  ✅ manifest.json (PWA)" || echo "  ⚠️ manifest"
curl -sf -o /dev/null http://127.0.0.1:8123/sw.js && echo "  ✅ sw.js (PWA)" || echo "  ⚠️ service worker"
curl -sf -o /dev/null http://127.0.0.1:8123/static/icon-512.png && echo "  ✅ app icon" || echo "  ⚠️ icon"

kill $PID 2>/dev/null; sleep 1

echo ""
echo "[4/4] Preflight passed ✅"
echo ""
echo "============================================================"
echo "  CHOOSE YOUR DEPLOY PLATFORM (free tier):"
echo "============================================================"
echo ""
echo "▶ RENDER (recommended, easiest):"
echo "   1. Push this repo to GitHub"
echo "   2. render.com → New → Blueprint → select the repo"
echo "      (it reads render.yaml automatically)"
echo "   3. Add secrets in dashboard: OANDA_API_TOKEN, OANDA_ACCOUNT_ID,"
echo "      SMTP_USER, SMTP_PASSWORD"
echo "   4. Deploy → live URL in ~2 min"
echo ""
echo "▶ RAILWAY:"
echo "   railway login && railway init && railway up"
echo "   (reads railway.json; add secrets: railway variables set OANDA_API_TOKEN=...)"
echo ""
echo "▶ FLY.IO (gives a persistent disk so SQLite/ML survive):"
echo "   fly launch --no-deploy  (answer prompts)"
echo "   fly secrets set OANDA_API_TOKEN=... OANDA_ACCOUNT_ID=..."
echo "   fly deploy"
echo ""
echo "▶ DOCKER (any host with Docker):"
echo "   docker build -t quarshfx ."
echo "   docker run -p 8000:8000 -v \$(pwd)/data:/app/data \\"
echo "     -e OANDA_API_TOKEN=... quarshfx"
echo ""
echo "⚠️  Production checklist:"
echo "   - [ ] HTTPS enabled (platform handles this)"
echo "   - [ ] Secrets set as env vars (never commit .env)"
echo "   - [ ] Persistent volume mounted at /app/data (paid plan) for DB+ML"
echo "   - [ ] OANDA_ENVIRONMENT=practice until ready for real money"
echo ""
