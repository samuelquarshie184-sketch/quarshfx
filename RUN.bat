@echo off
title QUARSHFX Intelligence - Running
color 0B
echo.
echo  ============================================================
echo           QUARSHFX INTELLIGENCE - STARTING...
echo  ============================================================
echo.
echo  Your forex bot is starting up.
echo  In a few seconds, your web browser will open automatically.
echo.
echo  ------------------------------------------------------------
echo  IF THIS IS YOUR FIRST TIME: close this window, run SETUP.bat first.
echo  ------------------------------------------------------------
echo.
echo  Starting the bot...
echo  (Do NOT close this black window while using the bot!
echo   This window MUST stay open for the bot to run.)
echo.

:: Start the app in the background, then open browser
start "" http://localhost:8000

:: Run the app (this keeps the window open)
python -m uvicorn main:app --host 0.0.0.0 --port 8000

:: If we get here, the app stopped
echo.
echo  The bot has stopped.
echo  To start it again, double-click RUN.bat
echo.
pause
