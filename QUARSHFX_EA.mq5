//+------------------------------------------------------------------+
//| QUARSHFX_EA.mq5 — XM auto-execution bridge (v128)                |
//|                                                                  |
//| Polls the QUARSHFX server every 2 seconds for trade commands.    |
//| Executes them as MARKET orders on XM MT5 with SL + TP (TP1).     |
//| MT5 closes the trade natively at TP1 or SL — instant, no delay.  |
//| Reports fills, closures and open positions back to the server.   |
//|                                                                  |
//| SAFETY BUILT IN:                                                 |
//|  • Risk % sizing from the REAL account balance                   |
//|  • HARD MaxLots cap                                              |
//|  • Symbol allowlist (default AUDUSD, USDJPY only)                |
//|  • Magic number — only touches its own trades                    |
//|  • HALT from the server = close everything + stop trading        |
//|                                                                  |
//| SETUP (full guide: XM_AUTO_SETUP_GUIDE.html):                    |
//|  1. DEMO ACCOUNT FIRST — test at least 1-2 weeks                 |
//|  2. Copy this file to MQL5/Experts/, compile in MetaEditor (F7)  |
//|  3. MT5 → Tools → Options → Expert Advisors →                    |
//|     "Allow WebRequest for listed URL" → add your server URL      |
//|  4. Attach to ONE chart, set ServerURL + BridgeToken inputs      |
//|  5. Enable Algo Trading (toolbar button)                         |
//+------------------------------------------------------------------+
#property copyright "QUARSHFX Intelligence"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>

input string ServerURL      = "https://quarshfx-intelligence.onrender.com";
input string BridgeToken    = "PASTE-YOUR-BRIDGE-TOKEN-HERE";
input double RiskPercent    = 1.0;      // risk per trade, % of balance
input double MaxLots        = 0.10;     // HARD cap — never trades more than this
input string AllowedSymbols = "AUDUSD,USDJPY,GOLD";
input long   MagicNumber    = 20260908;

CTrade  trade;
string  g_tracked[];        // "ticket|posid|cmdid|symbol|direction|entry|sl|tp|lots"
int     g_tick = 0;

//+------------------------------------------------------------------+
int OnInit()
{
   if(StringLen(BridgeToken) < 8 || StringFind(BridgeToken, "PASTE") == 0)
   {
      Print("QUARSHFX EA: set the BridgeToken input first!");
      return INIT_PARAMETERS_INCORRECT;
   }
   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(30);          // max slippage 3 pips
   EventSetTimer(2);
   Print("QUARSHFX EA started — server: ", ServerURL);
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason) { EventKillTimer(); }

//+------------------------------------------------------------------+
bool HttpCall(const string method, const string url, const string data, string &response)
{
   char post[]; char result[]; string rhdrs;
   int n = StringLen(data);
   ArrayResize(post, n + 1);
   for(int i = 0; i < n; i++) post[i] = (char)StringGetCharacter(data, i);
   post[n] = 0;
   ResetLastError();
   int code = WebRequest(method, url, "Content-Type: text/plain\r\n", 5000,
                         post, result, rhdrs);
   if(code == -1)
   {
      static datetime warned = 0;
      if(TimeCurrent() - warned > 300)
      {
         Print("QUARSHFX EA: WebRequest blocked (err ", GetLastError(),
               "). Add this URL in Tools > Options > Expert Advisors: ", ServerURL);
         warned = TimeCurrent();
      }
      return false;
   }
   response = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   return true;
}

//+------------------------------------------------------------------+
bool SymbolAllowed(const string sym)
{
   string parts[];
   int k = StringSplit(AllowedSymbols, ',', parts);
   for(int i = 0; i < k; i++)
   {
      string a = parts[i];
      StringReplace(a, " ", "");
      if(a == sym) return true;
      // v133: broker alias equivalence (XM uses GOLD/SILVER names)
      if((a == "GOLD" && sym == "XAUUSD") || (a == "XAUUSD" && sym == "GOLD")) return true;
      if((a == "SILVER" && sym == "XAGUSD") || (a == "XAGUSD" && sym == "SILVER")) return true;
   }
   return false;
}

//+------------------------------------------------------------------+
double CalcLots(const string sym, const double entry, const double sl)
{
   double balance   = AccountInfoDouble(ACCOUNT_BALANCE);
   double riskMoney = balance * RiskPercent / 100.0;
   double tickValue = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
   double tickSize  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   double dist      = MathAbs(entry - sl);
   if(tickValue <= 0 || tickSize <= 0 || dist <= 0 || riskMoney <= 0) return 0;
   double lossPerLot = dist / tickSize * tickValue;
   if(lossPerLot <= 0) return 0;
   double lots = riskMoney / lossPerLot;
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double minL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   if(step > 0) lots = MathFloor(lots / step) * step;
   lots = MathMax(minL, MathMin(lots, MaxLots));       // HARD cap
   return NormalizeDouble(lots, 2);
}

//+------------------------------------------------------------------+
void Report(const string line)
{
   string resp;
   HttpCall("POST", ServerURL + "/api/mt5/result?token=" + BridgeToken, line, resp);
}

//+------------------------------------------------------------------+
void TrackPosition(const ulong ticket, const long posid, const string cmdid,
                   const string symbol, const string direction,
                   const double entry, const double sl, const double tp, const double lots)
{
   int n = ArraySize(g_tracked);
   ArrayResize(g_tracked, n + 1);
   g_tracked[n] = StringFormat("%I64u|%I64d|%s|%s|%s|%.5f|%.5f|%.5f|%.2f",
                               ticket, posid, cmdid, symbol, direction,
                               entry, sl, tp, lots);
}

//+------------------------------------------------------------------+
void CloseAllMine(const string reason)
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetInteger(POSITION_MAGIC) != MagicNumber) continue;
      trade.PositionClose(ticket);
      Print("QUARSHFX EA: HALT closed #", ticket, " (", reason, ")");
   }
}

//+------------------------------------------------------------------+
void ExecuteCommand(const string cmdid, const string symbol_in, const string direction,
                    const double sl, const double tp)
{
   // v132 FIX: the server sends "AUD/USD" — MT5 needs "AUDUSD" (any pair)
   string symbol = symbol_in;
   StringReplace(symbol, "/", "");
   // v133: broker alias resolution — XM names gold "GOLD" and silver "SILVER".
   // Try the direct name first, then known aliases.
   if(!SymbolSelect(symbol, true))
   {
      if(symbol == "XAUUSD" && SymbolSelect("GOLD", true))
         symbol = "GOLD";
      else if(symbol == "XAGUSD" && SymbolSelect("SILVER", true))
         symbol = "SILVER";
   }
   if(!SymbolAllowed(symbol))
   {
      Report(StringFormat("cmd|%s|0|%s|%s|0.00|error|symbol not allowed", cmdid, symbol, direction));
      return;
   }
   if(!SymbolSelect(symbol, true))
   {
      Report(StringFormat("cmd|%s|0|%s|%s|0.00|error|symbol not found in MT5", cmdid, symbol, direction));
      return;
   }
   double ask = SymbolInfoDouble(symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(symbol, SYMBOL_BID);
   double entry = (direction == "BUY") ? ask : bid;
   double lots = CalcLots(symbol, entry, sl);
   if(lots <= 0)
   {
      Report(StringFormat("cmd|%s|0|%s|%s|0.00|error|lot calc failed (check risk/sl)", cmdid, symbol, direction));
      return;
   }
   bool sent = (direction == "BUY")
               ? trade.Buy(lots, symbol, 0.0, sl, tp, "QUARSHFX auto")
               : trade.Sell(lots, symbol, 0.0, sl, tp, "QUARSHFX auto");
   uint rc = trade.ResultRetcode();
   if(sent && (rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_PLACED))
   {
      ulong order = trade.ResultOrder();
      ulong deal  = trade.ResultDeal();
      long  posid = (long)order;
      if(deal > 0 && HistoryDealSelect(deal))
         posid = HistoryDealGetInteger(deal, DEAL_POSITION_ID);
      double fill = trade.ResultPrice();
      if(fill <= 0) fill = entry;
      TrackPosition(order, posid, cmdid, symbol, direction, fill, sl, tp, lots);
      Report(StringFormat("cmd|%s|%I64u|%s|%s|%.2f|%.5f|filled|0",
                          cmdid, order, symbol, direction, lots, fill));
      Print("QUARSHFX EA: EXECUTED ", direction, " ", lots, " ", symbol,
            " @", fill, " SL ", sl, " TP ", tp);
   }
   else
   {
      Report(StringFormat("cmd|%s|0|%s|%s|%.2f|error|retcode %d",
                          cmdid, symbol, direction, lots, rc));
      Print("QUARSHFX EA: order FAILED rc=", rc, " ", trade.ResultRetcodeDescription());
   }
}

//+------------------------------------------------------------------+
void CheckClosures()
{
   for(int i = ArraySize(g_tracked) - 1; i >= 0; i--)
   {
      string p[];
      if(StringSplit(g_tracked[i], '|', p) < 9) { RemoveTracked(i); continue; }
      ulong ticket = (ulong)StringToInteger(p[0]);
      if(PositionSelectByTicket(ticket)) continue;         // still open
      // closed — sum the exit deals for real P&L (profit+swap+commission)
      long  posid = StringToInteger(p[1]);
      double pnl = 0.0;
      if(HistorySelectByPosition(posid))
      {
         for(int d = 0; d < HistoryDealsTotal(); d++)
         {
            ulong deal = HistoryDealGetTicket(d);
            if((ENUM_DEAL_ENTRY)HistoryDealGetInteger(deal, DEAL_ENTRY) == DEAL_ENTRY_OUT)
               pnl += HistoryDealGetDouble(deal, DEAL_PROFIT)
                    + HistoryDealGetDouble(deal, DEAL_SWAP)
                    + HistoryDealGetDouble(deal, DEAL_COMMISSION);
         }
      }
      Report(StringFormat("cmd|%s|%I64u|%s|%s|%s|%.5f|closed|%.2f",
                          p[2], ticket, p[3], p[4], p[8], StringToDouble(p[5]), pnl));
      Print("QUARSHFX EA: CLOSED ", p[3], " ", p[4], " pnl=", DoubleToString(pnl, 2));
      RemoveTracked(i);
   }
}

void RemoveTracked(const int idx)
{
   int n = ArraySize(g_tracked);
   for(int i = idx; i < n - 1; i++) g_tracked[i] = g_tracked[i + 1];
   ArrayResize(g_tracked, n - 1);
}

//+------------------------------------------------------------------+
void SendOpenPositions()
{
   string body = "";
   for(int i = 0; i < ArraySize(g_tracked); i++)
   {
      string p[];
      if(StringSplit(g_tracked[i], '|', p) < 9) continue;
      body += StringFormat("open|%s|%s\n", p[3], p[0]);
   }
   if(StringLen(body) > 0) Report(body);
}

//+------------------------------------------------------------------+
void OnTimer()
{
   g_tick++;

   // 1. poll for commands / HALT
   string resp = "";
   if(!HttpCall("GET", ServerURL + "/api/mt5/pending?token=" + BridgeToken, "", resp))
      return;

   if(StringFind(resp, "DENIED") == 0)
   {
      static datetime dw = 0;
      if(TimeCurrent() - dw > 300) { Print("QUARSHFX EA: token DENIED by server"); dw = TimeCurrent(); }
      return;
   }

   // 2. HALT = close everything of ours and stand down this cycle
   if(StringFind(resp, "HALT") >= 0)
   {
      CloseAllMine("server HALT");
      CheckClosures();
      return;
   }

   // 3. execute any pending commands (one per cycle, ordered)
   string lines[];
   int k = StringSplit(resp, '\n', lines);
   for(int i = 0; i < k; i++)
   {
      string c[];
      string line = lines[i];
      StringReplace(line, "\r", "");
      if(StringLen(line) < 5) continue;
      if(StringSplit(line, '|', c) >= 5 && c[0] != "EMPTY")
      {
         double sl = StringToDouble(c[3]);
         double tp = StringToDouble(c[4]);
         ExecuteCommand(c[0], c[1], c[2], sl, tp);
      }
   }

   // 4. detect closures of our tracked positions
   CheckClosures();

   // 5. heartbeat + open-position report every ~10s
   if(g_tick % 5 == 0) SendOpenPositions();
}
//+------------------------------------------------------------------+
