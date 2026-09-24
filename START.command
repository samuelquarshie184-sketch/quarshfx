#!/bin/bash
# QUARSHFX Intelligence - Mac/Linux one-click setup + run
# Open Terminal, drag this file into it, press Enter.
echo ""
echo "  ============================================================"
echo "         QUARSHFX INTELLIGENCE - SETUP & RUN"
echo "  ============================================================"
echo ""

# Check python
if ! command -v python3 &> /dev/null; then
    echo "  ERROR: Python 3 is not installed."
    echo "  Install it from https://www.python.org/downloads then run again."
    exit 1
fi
echo "  [1/2] Python found: $(python3 --version)"

# Install dependencies
echo "  [2/2] Installing ingredients (3-5 minutes, first time only)..."
pip3 install -q -r requirements.txt 2>/dev/null || pip install -q -r requirements.txt

echo ""
echo "  ✅ Starting your forex bot..."
echo "  Your browser will open at http://localhost:8000"
echo "  (Press Ctrl+C in this window to stop the bot)"
echo ""

# Open browser after a short delay
(sleep 4 && (open http://localhost:8000 2>/dev/null || xdg-open http://localhost:8000 2>/dev/null)) &

python3 -m uvicorn main:app --host 0.0.0.0 --port 8000
