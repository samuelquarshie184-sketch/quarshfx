@echo off
title QUARSHFX Intelligence - Setup
color 0A
echo.
echo  ============================================================
echo            QUARSHFX INTELLIGENCE - ONE CLICK SETUP
echo  ============================================================
echo.
echo  This will install everything your forex bot needs.
echo  Just wait. It takes about 3-5 minutes.
echo  You only need to do this ONE time.
echo.
echo  ------------------------------------------------------------
pause
echo.
echo  [Step 1 of 3] Checking if Python is installed...
echo  ------------------------------------------------------------
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo.
    echo  ERROR: Python is NOT installed!
    echo.
    echo  Please do this first:
    echo    1. Go to https://www.python.org/downloads
    echo    2. Download Python 3.12
    echo    3. When installing, CHECK the box "Add Python to PATH"
    echo    4. Run this file again
    echo.
    pause
    exit
)
echo  Python is installed. Good!
python --version
echo.
echo  ------------------------------------------------------------
echo  [Step 2 of 3] Installing the app's ingredients...
echo  ------------------------------------------------------------
echo  (This downloads helper tools. Lots of text will scroll.
echo   That is normal. Just wait.)
echo.
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo.
    echo  Something went wrong installing. Try:
    echo    pip install --upgrade pip
    echo  Then run this file again.
    pause
    exit
)
echo.
echo  ------------------------------------------------------------
echo  [Step 3 of 3] Setup complete!
echo  ------------------------------------------------------------
echo.
echo                SETUP IS DONE!
echo.
echo  Now close this window and DOUBLE-CLICK:
echo.
echo                >>>  RUN.bat  <<<
echo.
echo  That will start your forex bot and open it in your browser.
echo.
pause
