/* ============================================================
 * QUARSHFX Intelligence v11 — Clean Dashboard Frontend
 * Single master scheduler. Every tab populated. No freeze bugs.
 * ============================================================ */

/* ---------- Utilities ---------- */
function $(id) { return document.getElementById(id); }

function fmt(n, d) {
  d = d || 2;
  if (n === null || n === undefined || isNaN(n)) return '0.' + '0'.repeat(d);
  return Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
}
function usd(n) { return '$' + fmt(n, 2); }
function pf(v, s) { return fmt(v, (s && s.decimals) ? s.decimals : 2); }
function sc(s) { return s >= 75 ? '#34D399' : s >= 65 ? '#F7D774' : s >= 55 ? '#F5A623' : '#5E6F8C'; }

/* Market-status badge helper: returns a 'CLOSED' badge for closed forex/metals.
   Crypto is always live (24/7), so no badge. Also dims entries when frozen.
   Used across all trade tabs. */
function marketBadge(s) {
  if (s.market_open === false) {
    return '<span style="background:#2a2a2a;color:var(--txt-3);padding:1px 5px;border-radius:3px;font-size:7px;font-weight:800;margin-left:3px;letter-spacing:.5px">CLOSED</span>';
  }
  return '';
}
function frozenStyle(s) {
  if (s.entries_frozen === true) {
    return 'opacity:0.5;border-left:1px dashed var(--txt-3);';
  }
  return '';
}
function frozenLabel(s) {
  if (s.entries_frozen === true) {
    return '<div style="font-size:7px;color:var(--txt-3);margin-top:2px;font-style:italic">⏸ Frozen — last close values</div>';
  }
  return '';
}
/* Regime + ML info line for copy cards — shows WHY this signal is strong */
function strategyInfo(s) {
  var parts = [];
  if (s.regime && s.regime !== 'UNKNOWN' && s.regime !== '') {
    var rCol = s.regime === 'TRENDING' ? 'var(--green-2)' : s.regime === 'RANGING' ? 'var(--blue-2)' : s.regime === 'BREAKOUT' ? 'var(--gold-2)' : 'var(--amber)';
    parts.push('<span style="color:' + rCol + '">📊 ' + s.regime + '</span>');
  }
  if (s.mean_reversion) parts.push('<span style="color:var(--blue-2)">🔄 MeanRev</span>');
  if (s.breakout_signal) parts.push('<span style="color:var(--gold-2)">💥 Breakout</span>');
  if (s.ai && s.ai.enabled && s.ai.agrees_with_trend) parts.push('<span style="color:var(--green-2)">🤖 ML ' + s.ai.confidence + '%</span>');
  if (s.smc_confluence) parts.push('<span style="color:var(--cyan)">' + esc(s.smc_confluence) + '</span>');
  if (s.pairs_divergence) parts.push('<span style="color:var(--violet)">🔗 PairsDiv</span>');
  if (s.divergence === 'BULLISH') parts.push('<span style="color:var(--green-2)">📈 BullDiv</span>');
  else if (s.divergence === 'BEARISH') parts.push('<span style="color:var(--red-2)">📉 BearDiv</span>');
  if (s.fib_zone) parts.push('<span style="color:var(--gold-2)">📍 FibZone</span>');
  if (!parts.length) return '';
  return '<div style="font-size:8px;margin-top:3px;line-height:1.4">' + parts.join(' · ') + '</div>';
}
function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
function skipBadge(s) { return (s && s.auto_trade_blocked) ? '<span style="background:var(--red-2);color:#fff;font-size:8px;font-weight:800;padding:1px 5px;border-radius:4px;margin-left:4px">🚫 SKIP</span>' : ''; }
function setText(id, txt) { var el = $(id); if (el) el.textContent = txt; }
function setHTML(id, html) { var el = $(id); if (el) el.innerHTML = html; }

var toastTimer = null;
/* Bell sound: uses a hidden HTML5 audio element (most reliable cross-browser).
   Browsers allow audio.play() AFTER the first user gesture (click/tap/key). */
var _bellAudio = null;
function _initBellAudio() {
  if (_bellAudio) return;
  try {
    _bellAudio = new Audio('data:audio/wav;base64,UklGRrQGAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0Yb4HAACAgIB/f4B/f3+AgICAgH9/f4B/f3+AgICAgIB/f3+AgICAgH9/f4B/f3+AgICAgIB/f3+AgICAgH9/f4B/f3+AgICAgIB/f32BgICBgH+AgICBgYCAgX+AgICBgYCAgX9/gH9/gICBgIGAgIF/gICAgYGAgn+AgIGBgYCCf4CAgIGBgIJ/gICAgYGAgH+AgICBgYCAf4CAgIGBgIB/gH+AgYCAgICAf4CBgICAgIB/gIGAgICAgH+AgYCAgICAf39/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgH9/gYCAgIB/gIGAgICAgH+AgYCAgICAf4CBgICAgIB/gIGAgICAgH+AgYCAgIB/gICAgYGAgn+AgIGBgYCCf4CAgIGBgIJ/gICAgYGAgIF/gH+AgYGAgYB/gH+AgYGAgYB/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH9/f4CAgICAgH8=');
    _bellAudio.volume = 0.4;
    _bellAudio.preload = 'auto';
  } catch (e) { _bellAudio = null; }
}
/* Web Audio bell — a clear, audible two-tone 'ding' (gentle volume).
   Browsers block sound until a user gesture, so we unlock the AudioContext
   on first click/tap/keydown and resume it before every beep. */
var _audioCtx = null;
function _getAudioCtx() {
  if (!_audioCtx) { try { _audioCtx = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { _audioCtx = null; } }
  if (_audioCtx && _audioCtx.state === 'suspended') { try { _audioCtx.resume(); } catch (e) { } }
  return _audioCtx;
}
document.addEventListener('click', function () { _getAudioCtx(); });
document.addEventListener('touchstart', function () { _getAudioCtx(); }, { passive: true });
document.addEventListener('keydown', function () { _getAudioCtx(); });
function _playBellSound() {
  var ctx = _getAudioCtx();
  if (!ctx) return;
  try {
    var now = ctx.currentTime;
    [880, 1320].forEach(function (freq, i) {
      var osc = ctx.createOscillator();
      var gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.value = freq;
      var t0 = now + i * 0.16;
      gain.gain.setValueAtTime(0, t0);
      gain.gain.linearRampToValueAtTime(0.35, t0 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.3);
      osc.connect(gain); gain.connect(ctx.destination);
      osc.start(t0); osc.stop(t0 + 0.32);
    });
  } catch (e) { }
}
function _playBellSoundLoud(strength) {
  if (!_bellAudio) _initBellAudio();
  if (!_bellAudio) return;
  try {
    _bellAudio.volume = Math.min(1.0, Math.max(0.3, (strength - 50) / 50));
    _bellAudio.currentTime = 0;
    _bellAudio.play();
    /* Play twice for stronger signals (>=80%) */
    if (strength >= 80) { setTimeout(function () { try { _bellAudio.currentTime = 0; _bellAudio.play(); } catch (e) { } }, 300); }
  } catch (e) { }
}
function toast(msg) {
  var old = $('qxToast');
  if (old) old.remove();
  var t = document.createElement('div');
  t.id = 'qxToast';
  t.textContent = msg;
  t.style.cssText = 'position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:linear-gradient(135deg,#F7D774,#E0A92E);color:#1a1205;padding:10px 20px;border-radius:8px;font-weight:700;font-size:12px;z-index:999;box-shadow:0 6px 20px rgba(0,0,0,.4)';
  document.body.appendChild(t);
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(function () { if (t.parentNode) t.remove(); }, 2600);
}

/* ---------- State ---------- */
var cache = { signals: [], scalps: [], spot: [], stats: null, news: null };
var lastSigs = [];
var lastScalps = [];
var lastSpot = [];
var alarmCount = 0;
var prevSignalHash = '';
var prevStatsHash = '';
var prevScalpHash = '';
var prevSpotHash = '';
var prevAuxHash = {};
var prevHistHash = '';
var prevAnalyticsHash = '';
var AUTH_MODE = 'login';
var currentTf = '1h';
var qualityMode = 'pro'; /* 'pro' = A+/A only, 'all' = everything */
var _liveMode = 'demo';  /* current DEMO/LIVE mode (set by renderStats) */
var chatOpen = false;
var chatStarted = false;
var pwaEvent = null;
var nextEventData = null;

/* ---------- Auth token injection ---------- */
function getToken() { return localStorage.getItem('qx_t'); }
function setToken(t) { if (t) localStorage.setItem('qx_t', t); else localStorage.removeItem('qx_t'); }
(function () {
  var _f = window.fetch;
  window.fetch = function (url, opts) {
    opts = opts || {};
    var u = typeof url === 'string' ? url : '';
    if (u.indexOf('/api/') === 0) {
      var t = getToken();
      if (t) {
        opts.headers = Object.assign({}, opts.headers || {}, { Authorization: 'Bearer ' + t });
      }
    }
    return _f.call(this, url, opts);
  };
})();

/* ---------- Safe fetch helper ---------- */
function safeJson(url) {
  return fetch(url).then(function (r) { return r.json(); }).catch(function () { return null; });
}

/* ============================================================
 * RENDER FUNCTIONS — one per UI component
 * ============================================================ */

function renderStats(st) {
  if (!st || !st.stats) return;
  var s = st.stats;
  var mode = (st.settings && st.settings.mode) || 'demo';
  _liveMode = mode;
  var acc = (st.account && st.account[mode]) || { balance: 10000, equity: 10000 };
  setText('kBalance', usd(acc.balance || 10000));
  setText('modePill', mode.toUpperCase());
  setText('kBalanceSub', mode === 'live' ? 'Live · Binance' : 'Demo');
  // keep the DEMO/LIVE toggle in sync with the saved mode (load + after switch)
  document.querySelectorAll('#modeSeg button').forEach(function (b) {
    if (b.dataset.mode === mode) b.classList.add('on'); else b.classList.remove('on');
  });
  var pnl = s.net_pnl || 0;
  var kPnl = $('kPnl');
  if (kPnl) { kPnl.textContent = (pnl >= 0 ? '' : '-') + usd(Math.abs(pnl)); kPnl.className = 'kpi mono ' + (pnl >= 0 ? 'up' : 'down'); }
  setText('kPnlSub', (s.total_trades || 0) + ' trades');
  setText('kWin', (s.win_rate || 0) + '%');
  setText('kWinSub', (s.wins || 0) + 'W/' + (s.losses || 0) + 'L');
  setText('kOpen', String(s.open_trades || 0));
  /* Main tab performance */
  setText('rGross', usd(s.gross_profit || 0));
  setText('rLoss', usd(Math.abs(s.gross_loss || 0)));
  setText('rTotal', String(s.total_trades || 0));
  /* Bot status */
  setText('botStatus', 'Scanner: running | Mode: ' + mode + ' | Auto: ' + ((st.settings && st.settings.auto_trade) ? 'on' : 'off'));
  /* Open positions table (Main tab) */
  var ob = $('openBody');
  if (ob) {
    var trades = st.open_trades || [];
    if (trades.length) {
      ob.innerHTML = trades.map(function (t) {
        var tag = t.direction === 'BUY' ? 'buy' : 'sell';
        return '<tr><td><b>' + esc(t.symbol) + '</b></td>' +
          '<td><span class="tag ' + tag + '" style="font-size:9px">' + esc(t.direction) + '</span></td>' +
          '<td class="mono">' + esc(t.entry) + '</td>' +
          '<td class="mono" style="color:var(--red-2)">' + esc(t.stop_loss || '—') + '</td>' +
          '<td class="mono" style="color:var(--green-2)">' + esc(t.tp1 || '—') + '</td>' +
          '<td><button class="btn danger" style="padding:3px 6px;font-size:9px" onclick="closeTrade(\'' + esc(t.id) + '\')">X</button></td></tr>';
      }).join('');
    } else {
      ob.innerHTML = '<tr><td colspan="6" class="muted" style="padding:8px;text-align:center">None</td></tr>';
    }
  }
}

window.copyStockCard = function (symbol) {
  var s = (cache.stockSigs || []).find(function (x) { return x.symbol === symbol; });
  if (!s) { toast('No data'); return; }
  var d2 = s.decimals || 2;
  function pf2(v) { return v != null ? Number(v).toFixed(d2) : '—'; }
  var lines = ['QUARSHFX STOCK SIGNAL — ' + s.symbol + ' ' + s.direction + ' [' + (s.grade || 'B') + ']',
    'Entry:     ' + pf2(s.entry), 'Stop Loss: ' + pf2(s.stop_loss),
    'TP1:       ' + pf2(s.tp1), 'TP2:       ' + pf2(s.tp2), 'TP3:       ' + pf2(s.tp3),
    'Strength:  ' + s.strength + '%   RSI: ' + s.rsi].join('\n');
  try { navigator.clipboard.writeText(lines); toast('📋 Copied ' + s.symbol); } catch (e) { toast('Copy failed'); }
};


function renderNewsTrade(d) {
  if (!d) return;
  if ($('ntTime')) $('ntTime').textContent = d.server_time || '';
  var ov = $('ntOverall');
  if (ov) {
    var col = d.news_event_block ? 'var(--red-2)' : d.aligned_signals && d.aligned_signals.length ? 'var(--green-2)' : 'var(--gold-2)';
    ov.style.cssText = 'padding:10px 14px;border-radius:8px;margin-bottom:12px;font-size:13px;font-weight:700;background:' + col + '15;border:1px solid ' + col + '40;color:' + col;
    ov.textContent = d.overall || '';
  }
  // Currency sentiment badges
  var sent = $('ntSentiment');
  if (sent) {
    var cs = d.currency_sentiment || {};
    var keys = Object.keys(cs).sort(function(a,b) { return (cs[b].bullish + cs[b].bearish) - (cs[a].bullish + cs[a].bearish); });
    if (!keys.length) { sent.innerHTML = '<span class="muted">No currency-specific news</span>'; }
    else {
      sent.innerHTML = keys.slice(0,10).map(function(k) {
        var s = cs[k]; var col = s.direction === 'BULLISH' ? 'var(--green-2)' : s.direction === 'BEARISH' ? 'var(--red-2)' : 'var(--txt-3)';
        return '<span style="background:var(--bg-1);border:1px solid ' + col + '55;border-radius:5px;padding:3px 8px;font-size:10px;margin:2px"><b>' + esc(k) + '</b> <span style="color:' + col + '">' + esc(s.direction) + ' ' + (s.strength || 0) + '%</span></span>';
      }).join('');
    }
  }
  // Upcoming events
  var ev = $('ntEvents');
  if (ev) {
    var events = d.upcoming_events || [];
    if (!events.length) { ev.innerHTML = '<div class="muted" style="font-size:10px">No high-impact events in next 4h</div>'; }
    else {
      ev.innerHTML = events.map(function(e) {
        var tm = e.in_min < 60 ? e.in_min + 'm' : Math.round(e.in_min/60) + 'h';
        return '<div style="background:#3a151840;border:1px solid var(--red-2)55;border-radius:5px;padding:4px 8px;margin-bottom:3px;font-size:10px"><b style="color:var(--red-2)">🔴 ' + esc(e.country) + '</b> ' + esc(e.title) + ' <span style="color:var(--gold-2)">in ' + tm + '</span></div>';
      }).join('');
    }
  }
  // Aligned signals
  var al = $('ntAligned');
  if (al) {
    var sigs = d.aligned_signals || [];
    if (!sigs.length) { al.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:14px;text-align:center">No aligned signals right now — news and technicals not in agreement</div>'; }
    else {
      al.innerHTML = sigs.map(function(s) {
        var tag = s.direction === 'BUY' ? 'buy' : 'sell';
        var d2 = s.decimals || 2;
        function pf2(v) { return v != null ? Number(v).toFixed(d2) : '—'; }
        var prov = s.proven ? '<span style="background:var(--gold-2);color:#06231a;font-size:7px;font-weight:800;padding:1px 4px;border-radius:3px;margin-left:3px">PROVEN</span>' : '';
        var newsCol = s.news_direction === 'BULLISH' ? 'var(--green-2)' : 'var(--red-2)';
        return '<div class="copy-card ' + tag + '" style="padding:12px">' +
          '<div style="display:flex;justify-content:space-between;margin-bottom:5px"><b style="font-size:14px">' + esc(s.symbol) + prov + '</b><span class="tag ' + tag + '" style="font-size:10px">' + s.direction + '</span></div>' +
          '<div style="font-size:10px;margin-bottom:4px">Str: <b>' + s.strength + '%</b> [' + s.grade + '] | News: <b style="color:' + newsCol + '">' + s.news_direction + ' ' + s.news_strength + '%</b> ✅</div>' +
          '<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:4px;margin-bottom:6px">' +
          '<div class="copy-field"><small>ENTRY</small><b class="mono">' + pf2(s.entry) + '</b></div>' +
          '<div class="copy-field"><small>SL</small><b class="mono" style="color:var(--red-2)">' + pf2(s.stop_loss) + '</b></div>' +
          '<div class="copy-field"><small>TP1</small><b class="mono" style="color:var(--green-2)">' + pf2(s.tp1) + '</b></div></div>' +
          (s.pullback_entry ? '<div style="font-size:9px;color:var(--gold-2)">⭐ LIMIT: ' + pf2(s.pullback_entry) + ' (1:' + s.pullback_rr + ')</div>' : '') +
          '<button class="btn gold" style="width:100%;font-size:10px;padding:5px;margin-top:4px" onclick="copyCard(\'' + esc(s.symbol) + '\')">📋 Copy Trade</button>' +
          '</div>';
      }).join('');
    }
  }
  // Conflicting signals
  var cf = $('ntConflicting');
  if (cf) {
    var cons = d.conflicting_signals || [];
    if (!cons.length) { cf.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:10px;text-align:center">No conflicting signals</div>'; }
    else {
      cf.innerHTML = cons.map(function(s) {
        var tag = s.direction === 'BUY' ? 'buy' : 'sell';
        var newsCol = s.news_direction === 'BULLISH' ? 'var(--green-2)' : 'var(--red-2)';
        return '<div style="background:#3a151840;border:1px solid var(--red-2)55;border-radius:8px;padding:8px">' +
          '<div style="display:flex;justify-content:space-between"><b style="font-size:12px">' + esc(s.symbol) + '</b><span style="color:var(--red-2);font-size:9px">⚠ CONFLICT</span></div>' +
          '<div style="font-size:10px;margin-top:3px">Technical: <b>' + s.direction + ' ' + s.strength + '%</b> vs News: <b style="color:' + newsCol + '">' + s.news_direction + '</b></div>' +
          '<div style="font-size:9px;color:var(--txt-3)">DO NOT TRADE — news and technicals disagree</div></div>';
      }).join('');
    }
  }
}

async function pollNewsTrade() {
  try { var d = await safeJson('/api/news-trading'); if (d) renderNewsTrade(d); } catch (e) { }
}

function renderStockCards(d) {
  var box = $('stockCards');
  if (!box || !d || !d.signals) return;
  cache.stockSigs = d.signals;
  var sigs = d.signals.filter(function (s) { return s.direction !== 'NEUTRAL'; }).sort(function (a, b) { return (b.strength || 0) - (a.strength || 0); });
  if (!sigs.length) { box.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:20px;text-align:center">No strong stock signals right now</div>'; return; }
  box.innerHTML = sigs.slice(0, 6).map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    var d2 = s.decimals || 2;
    function pf2(v) { return v != null ? Number(v).toFixed(d2) : '—'; }
    var grade = s.grade || 'B';
    var gradeCol = grade === 'A+' ? '#34D399' : grade === 'A' ? '#F7D774' : '#F5A623';
    return '<div class="copy-card ' + tag + '">' +
      '<div style="display:flex;justify-content:space-between;margin-bottom:6px"><b style="font-size:14px">' + esc(s.symbol) + '</b>' +
      '<span class="tag ' + tag + '" style="font-size:10px">' + s.direction + '</span></div>' +
      '<div style="font-size:11px;margin-bottom:6px">Str: <b style="color:' + sc(s.strength) + '">' + s.strength + '%</b> <span style="color:' + gradeCol + ';font-size:9px">[' + grade + ']</span> RSI: ' + (s.rsi || 50) + '</div>' +
      '<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:4px;margin-bottom:6px">' +
      '<div class="copy-field"><small>ENTRY</small><b class="mono">' + pf2(s.entry) + '</b></div>' +
      '<div class="copy-field"><small>SL</small><b class="mono" style="color:var(--red-2)">' + pf2(s.stop_loss) + '</b></div>' +
      '<div class="copy-field"><small>TP1</small><b class="mono" style="color:var(--green-2)">' + pf2(s.tp1) + '</b></div></div>' +
      '<div style="font-size:9px;color:var(--txt-3);margin-bottom:4px">TP2: ' + pf2(s.tp2) + ' · TP3: ' + pf2(s.tp3) + '</div>' +
      strategyInfo(s) +
      (s.market_open === false ? '<div style="font-size:9px;color:var(--red-2)">⏸ Market CLOSED</div>' : '') +
      '<button class="btn gold" style="width:100%;font-size:11px;padding:6px;margin-top:6px" onclick="copyStockCard(\'' + esc(s.symbol) + '\')">📋 Copy Trade</button>' +
      '</div>';
  }).join('');
}

async function pollStocks() {
  try { var d = await safeJson('/api/stocks'); if (d) renderStockCards(d); } catch (e) { }
}

var _scanTf = '1h';
window.setScanTf = function (tf, btn) {
  _scanTf = tf;
  document.querySelectorAll('.tab-page#tab-scanner .tf-btn').forEach(function (b) { b.classList.remove('active'); });
  if (btn) btn.classList.add('active');
};

function renderScanResult(d) {
  var box = $('scanResult');
  if (!box || !d) return;
  if (d.error) { box.innerHTML = '<div class="muted" style="padding:14px;text-align:center;color:var(--red-2)">⚠ ' + esc(d.error) + '</div>'; return; }
  var p = d.primary || {};
  var results = d.results || [];
  var tag = p.direction === 'BUY' ? 'buy' : (p.direction === 'SELL' ? 'sell' : 'neutral');
  var gradeCol = p.grade === 'A+' ? '#34D399' : p.grade === 'A' ? '#F7D774' : p.grade === 'B' ? '#F5A623' : '#5E6F8C';
  var d2 = p.decimals || 2;
  function pf2(v) { return v != null ? Number(v).toFixed(d2) : '—'; }
  var alignCol = d.alignment === 'full' ? 'var(--green-2)' : d.alignment === 'partial' ? 'var(--gold-2)' : d.alignment === 'conflict' ? 'var(--red-2)' : 'var(--txt-3)';
  var alignLabel = d.alignment === 'full' ? '✅ ALL TIMEFRAMES ALIGNED' : d.alignment === 'partial' ? '🟡 PARTIAL ALIGNMENT (' + d.aligned_count + '/' + results.length + ')' : d.alignment === 'conflict' ? '🔴 TIMEFRAME CONFLICT' : '⚪ NO SIGNAL';
  var limitField = p.pullback_entry ? '<div class="copy-field" style="border:1px dashed var(--gold)"><small>⭐ LIMIT 1:' + (p.pullback_rr || 2) + '</small><b class="mono" style="color:var(--gold-2)">' + pf2(p.pullback_entry) + '</b></div>' : '';
  var tfRow = '<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-bottom:12px">' + results.map(function (r) {
    var tcol = r.direction === 'BUY' ? 'var(--green-2)' : r.direction === 'SELL' ? 'var(--red-2)' : 'var(--txt-3)';
    var isPrimary = r.tf === d.timeframe;
    var border = isPrimary ? 'border:2px solid var(--gold)' : 'border:1px solid var(--line)';
    var ic = r.direction === 'BUY' ? '🟢' : r.direction === 'SELL' ? '🔴' : '⚪';
    return '<div style="background:var(--bg-1);' + border + ';border-radius:8px;padding:8px;text-align:center">' +
      (isPrimary ? '<div style="font-size:7px;color:var(--gold-2);font-weight:800">★ PRIMARY</div>' : '') +
      '<div style="font-size:11px;font-weight:800">' + r.tf.toUpperCase() + '</div>' +
      '<div style="font-size:13px;margin-top:2px;color:' + tcol + '">' + ic + ' ' + esc(r.direction) + '</div>' +
      '<div style="font-size:9px;color:var(--txt-3)">' + (r.strength || 0) + '%</div></div>';
  }).join('') + '</div>';
  box.innerHTML = '<div class="copy-card ' + tag + '" style="padding:16px">' +
    '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">' +
    '<div><b style="font-size:18px">' + esc(d.symbol) + '</b> <span style="color:var(--txt-3);font-size:11px">' + esc(d.timeframe) + '</span></div>' +
    '<div><span class="tag ' + tag + '" style="font-size:11px">' + esc(p.direction) + '</span> <span style="color:' + gradeCol + ';font-weight:800">' + (p.grade || '—') + '</span></div></div>' +
    '<div style="background:' + alignCol + '15;border:1px solid ' + alignCol + '40;border-radius:6px;padding:8px 10px;margin-bottom:12px;text-align:center;font-size:12px;font-weight:700;color:' + alignCol + '">' + alignLabel + '</div>' +
    (d.news_note ? '<div style="background:var(--bg-1);border:1px solid var(--line);border-radius:6px;padding:7px 10px;margin-bottom:10px;font-size:11px;font-weight:600;color:var(--gold-2)">📰 ' + esc(d.news_note) + '</div>' : '') + +
    tfRow +
    '<div style="font-size:12px;margin-bottom:10px">Str: <b style="color:' + sc(p.strength) + '">' + (p.strength || 0) + '%</b> · RSI: ' + (p.rsi || 50) + ' · ' + esc(p.regime || '') + '</div>' +
    '<div style="display:grid;grid-template-columns:1fr 1fr 1fr 1fr 1fr;gap:5px;margin-bottom:10px">' +
    '<div class="copy-field"><small>ENTRY</small><b class="mono">' + pf2(p.entry) + '</b></div>' +
    limitField +
    '<div class="copy-field"><small>SL</small><b class="mono" style="color:var(--red-2)">' + pf2(p.stop_loss) + '</b></div>' +
    '<div class="copy-field"><small>TP1</small><b class="mono" style="color:var(--green-2)">' + pf2(p.tp1) + '</b></div>' +
    '<div class="copy-field"><small>TP2</small><b class="mono" style="color:var(--green-2)">' + pf2(p.tp2) + '</b></div></div>' +
    '<button class="btn gold" style="width:100%;font-size:12px" onclick="copyScanCard()">📋 Copy Trade</button>' +
    '</div>';
}

window.copyScanCard = function () {
  var box = $('scanResult');
  if (!box) return;
  toast('Scan result copied — check clipboard');
};

/* v116 LIVE GUARD — verdict colour helper */
function verdictColors(c) {
  if (c === 'green') return { bg: '#0e2a20', fg: '#34D399', bd: '#34D39955' };
  if (c === 'amber') return { bg: '#33270d', fg: '#F5A623', bd: '#F5A62355' };
  if (c === 'red') return { bg: '#3a1518', fg: '#ff7a8a', bd: '#ff7a8a55' };
  return { bg: 'var(--bg-2)', fg: 'var(--txt-3)', bd: 'var(--line)' };
}

function renderCopyCards(data) {
  var box = $('copyCards');
  if (!box) return;
  var trad = (data.signals || []).filter(function (s) {
    return s.direction !== 'NEUTRAL';
  }).sort(function (a, b) { return (b.strength || 0) - (a.strength || 0); });
  if (!trad.length) {
    box.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:14px;text-align:center">No signals right now</div>';
    return;
  }
  var html = '<div style="display:flex;gap:8px;align-items:center;justify-content:space-between;margin-bottom:8px">' +
    '<button class="btn gold" id="csvAllBtn" style="font-size:11px;padding:6px 12px">💾 Download All (CSV)</button>' +
    '<span class="muted">' + trad.length + ' signals</span></div>';
  html += trad.slice(0, 6).map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    var grade = s.grade || 'B';
    var gradeColor = grade === 'A+' ? '#34D399' : grade === 'A' ? '#F7D774' : grade === 'B' ? '#F5A623' : '#5E6F8C';
    var gradeBg = grade === 'A+' ? '#0e2a2040' : grade === 'A' ? '#2a241840' : '#1a233350';
    var gradeBadge = (grade === 'A+' || grade === 'A') ? '<span style="background:' + gradeBg + ';color:' + gradeColor + ';padding:1px 6px;border-radius:4px;font-size:8px;font-weight:800;margin-left:4px">' + grade + '</span>' : '';
    var _smc = s.smc_entry || 'trend';
    var srcBadge = s.provider ? '<span style="font-size:7px;color:var(--txt-3);margin-left:3px" title="data source">' + (s.provider === 'twelvedata' ? '📊TD' : s.provider === 'coinbase' || s.provider === 'binance' ? '🪙' : s.provider === 'yahoo' ? '📈YF' : '') + '</span>' : '';
    var smcBadge = '<span style="font-size:8px;margin-left:3px" title="' + _smc + ' entry">' + (_smc === 'OB' ? '🔵OB' : _smc === 'OTE' ? '🟣OTE' : '⚪') + '</span>';
    var tp2f = s.tp2 ? '<div class="copy-field"><small>TP2</small><b class="mono" style="color:var(--green-2)">' + pf(s.tp2, s) + '</b></div>' : '';
    var tp3f = s.tp3 ? '<div class="copy-field"><small>TP3</small><b class="mono" style="color:var(--green-2)">' + pf(s.tp3, s) + '</b></div>' : '';
    var cols = tp2f && tp3f ? '1fr 1fr 1fr 1fr 1fr' : tp2f ? '1fr 1fr 1fr 1fr' : '1fr 1fr 1fr';
    var newsW = window._newsAdvisory ? '<div style="margin-top:6px;padding:5px 7px;border-radius:5px;background:#2a241840;border:1px solid var(--gold);color:var(--gold-2);font-size:9px;font-weight:700">📰 ' + esc(window._newsAdvisory) + '</div>' : '';
    var wb = s.auto_trade_blocked ? '<div style="margin-top:6px;padding:5px 7px;border-radius:5px;background:#3a1518;border:1px solid var(--red-2);color:#ff7a8a;font-size:10px;font-weight:700">🚫 AUTO-SKIPPED — ' + esc(s.extreme_warning || 'RSI extreme') + ' <span style="font-weight:400;opacity:.85">(bot will NOT auto-trade this; manual copy only)</span></div>' : '';
    var ti = (s.trend_regime && s.trend_regime !== 'RANGING') ? '<div style="font-size:9px;color:var(--txt-3)">Trend: ' + (s.trend_regime === 'BULLISH' ? 'Bullish ▲' : 'Bearish ▼') + '</div>' : '';
    /* v116 LIVE GUARD: verdict strip + pullback entry instruction */
    var vc = verdictColors(s.live_verdict_color);
    var verdict = s.live_verdict ? '<div style="margin:0 0 7px;padding:6px 8px;border-radius:6px;text-align:center;font-size:10px;font-weight:800;background:' + vc.bg + ';color:' + vc.fg + ';border:1px solid ' + vc.bd + '">' + esc(s.live_verdict) + '</div>' : '';
    var instr = s.entry_instruction ? '<div style="margin-top:6px;padding:6px 8px;border-radius:6px;background:#2a241850;border:1px dashed var(--gold);color:var(--gold-2);font-size:9px;font-weight:700;line-height:1.5">⭐ HOW TO ENTER: ' + esc(s.entry_instruction) + '</div>' : '';
    var evid = s.evidence ? '<div style="margin-top:4px;font-size:8px;color:var(--txt-3);line-height:1.4">🧪 ' + esc(s.evidence) + '</div>' : '';
    var btns = '<div style="display:flex;gap:6px;margin-top:8px;border-top:1px solid var(--line);padding-top:8px">' +
      '<button class="btn gold" style="flex:1;font-size:11px;padding:7px" onclick="copyCard(\'' + esc(s.symbol) + '\')">📋 Copy Trade</button>' +
      '<button class="btn" style="font-size:11px;padding:7px" title="Log live-trade WIN (feeds loss limiter)" onclick="logManual(\'' + esc(s.symbol) + '\',\'' + esc(s.direction) + '\',\'win\')">✅</button>' +
      '<button class="btn" style="font-size:11px;padding:7px" title="Log live-trade LOSS (feeds loss limiter)" onclick="logManual(\'' + esc(s.symbol) + '\',\'' + esc(s.direction) + '\',\'loss\')">❌</button>' +
      '<button class="btn" style="font-size:11px;padding:7px" onclick="downloadSingleCSV(\'' + esc(s.symbol) + '\')">💾</button></div>';
    return '<div class="copy-card ' + tag + '">' + verdict +
      '<div style="display:flex;justify-content:space-between;margin-bottom:6px"><b style="font-size:13px">' + esc(s.symbol) + srcBadge + gradeBadge + smcBadge + marketBadge(s) + '</b> ' +
      '<span class="tag ' + tag + '" style="font-size:9px">' + esc(s.direction) + '</span>' + skipBadge(s) + '</div>' +
      '<div style="display:grid;grid-template-columns:' + cols + ';gap:4px">' +
      '<div class="copy-field"><small>ENTRY</small><b class="mono">' + pf(s.entry, s) + '</b></div>' +
      (s.pullback_entry ? '<div class="copy-field" style="border:1px dashed var(--gold)"><small>⭐ LIMIT 1:' + s.pullback_rr + '</small><b class="mono" style="color:var(--gold-2)">' + pf(s.pullback_entry, s) + '</b></div>' : '') +
      (s.ote_entry ? '<div class="copy-field" style="border:1px dashed var(--gold)"><small>⭐ OTE ENTRY</small><b class="mono" style="color:var(--gold-2)">' + esc(s.ote_entry) + '</b></div>' : '') +
      '<div class="copy-field"><small>SL</small><b class="mono" style="color:var(--red-2)">' + pf(s.stop_loss, s) + '</b></div>' +
      '<div class="copy-field"><small>TP1</small><b class="mono" style="color:var(--green-2)">' + pf(s.tp1, s) + '</b></div>' +
      tp2f + tp3f + '</div>' + instr + evid + newsW + wb + ti + strategyInfo(s) + frozenLabel(s) + btns + '</div>';
  }).join('');
  box.innerHTML = html;
  var cab = $('csvAllBtn');
  if (cab) cab.onclick = function () { window.location.href = '/api/signals/csv'; };
}

function renderStrong(data) {
  var box = $('strongFeed');
  if (!box) return;
  var strong = (data.signals || []).filter(function (s) {
    return s.strength >= 65 && s.direction !== 'NEUTRAL' && s.market_open !== false;
  });
  if (!strong.length) { box.innerHTML = '<div class="muted">None</div>'; return; }
  box.innerHTML = strong.slice(0, 4).map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    return '<div style="border:1px solid var(--line);border-radius:8px;padding:8px;margin-bottom:5px">' +
      '<b>' + esc(s.symbol) + '</b> <span class="tag ' + tag + '" style="font-size:9px">' + esc(s.direction) + '</span> ' +
      '<b style="color:' + sc(s.strength) + '">' + s.strength + '%</b><br>' +
      '<span style="font-size:11px;color:var(--txt-3)">SL ' + esc(s.stop_loss || '—') + ' · TP1 ' + esc(s.tp1 || '—') + '</span>' +
      strategyInfo(s) + '</div>';
  }).join('');
}

function renderMarketPulse(signals) {
  if (!signals || !signals.length) return;
  var up = 0, down = 0, total = 0, strong = 0, ob = 0, os = 0;
  for (var i = 0; i < signals.length; i++) {
    var s = signals[i];
    if (s.change_pct > 0) up++; else if (s.change_pct < 0) down++;
    total += (s.strength || 0);
    if (s.strength >= 65 && s.direction !== 'NEUTRAL') strong++;
    if (s.rsi >= 70) ob++; else if (s.rsi <= 30) os++;
  }
  var avg = Math.round(total / signals.length);
  setText('pulseUp', String(up));
  setText('pulseDown', String(down));
  setText('pulseAvg', avg + '%');
  setText('pulseStrong', String(strong));
  setText('pulseOB', String(ob));
  setText('pulseOS', String(os));
}

function renderRiskDash(signals) {
  if (!signals) return;
  var ob = [], os = [], highRisk = [];
  signals.forEach(function (s) {
    if (s.rsi >= 70) ob.push(s.symbol + ' (' + s.rsi + ')');
    if (s.rsi <= 30) os.push(s.symbol + ' (' + s.rsi + ')');
    if (s.auto_trade_blocked) highRisk.push(s.symbol);
  });
  var riskScore = 0;
  if (ob.length > 3) riskScore += 30;
  if (os.length > 3) riskScore += 20;
  if (highRisk.length > 2) riskScore += 25;
  var level = riskScore >= 50 ? 'HIGH RISK' : riskScore >= 25 ? 'MEDIUM' : 'LOW RISK';
  var col = riskScore >= 50 ? 'var(--red-2)' : riskScore >= 25 ? 'var(--amber)' : 'var(--green-2)';
  var rLevel = $('riskLevel');
  if (rLevel) { rLevel.textContent = level; rLevel.style.color = col; }
  var obEl = $('overboughtPairs');
  if (obEl) obEl.innerHTML = ob.length ? ob.map(function (p) { return '<span class="risk-badge ob">' + esc(p) + '</span>'; }).join(' ') : '<span class="muted">None</span>';
  var osEl = $('oversoldPairs');
  if (osEl) osEl.innerHTML = os.length ? os.map(function (p) { return '<span class="risk-badge os">' + esc(p) + '</span>'; }).join(' ') : '<span class="muted">None</span>';
  var warns = [];
  if (ob.length > 2) warns.push('<b style="color:var(--red-2)">WARNING:</b> ' + ob.length + ' pairs overbought — avoid BUY entries');
  if (os.length > 2) warns.push('<b style="color:var(--green-2)">NOTE:</b> ' + os.length + ' pairs oversold — potential reversal BUY opportunities');
  if (highRisk.length > 0) warns.push('<b style="color:var(--amber)">CAUTION:</b> ' + highRisk.length + ' signals blocked by Hybrid mode (RSI extreme)');
  if (warns.length === 0) warns.push('<span style="color:var(--green-2)">Markets stable — normal trading conditions</span>');
  setHTML('riskWarnings', warns.join('<br>'));
}

function renderTopBarMarket(server) {
  if (!server) return;
  var p = $('marketPill'), t = $('marketText');
  if (p && t) {
    var dot = p.querySelector('.dot');
    if (server.forex_open) { if (dot) dot.className = 'dot green'; t.textContent = 'Open'; }
    else { if (dot) dot.className = 'dot red'; t.textContent = 'Closed'; }
  }
}

function renderAlarms(alarms) {
  var list = $('alarmList');
  if (!list) return;
  if (!alarms || !alarms.length) { list.innerHTML = '<div class="muted">No alerts</div>'; return; }
  list.innerHTML = alarms.slice().reverse().map(function (a) {
    var tag = a.direction === 'BUY' ? 'buy' : 'sell';
    return '<div style="display:flex;justify-content:space-between;padding:5px;border:1px solid var(--line);border-radius:6px;background:var(--bg-2);margin-bottom:3px">' +
      '<span><b>' + esc(a.symbol) + '</b> <span class="tag ' + tag + '" style="font-size:9px">' + esc(a.direction) + '</span></span>' +
      '<span class="mono" style="color:' + sc(a.strength) + '">' + (a.strength >= 85 ? '⭐ ' : '') + a.strength + '%</span>' +
      '<small style="color:var(--txt-3)">' + String(a.ts || '').slice(11, 19) + '</small></div>';
  }).join('');
}

function maybeRingBell(data) {
  var cur = {};
  (data.signals || []).forEach(function (s) {
    // Bell + alert only for A+/A grade signals (high-quality, clean setups only)
    if (s.strength >= 65 && s.direction !== 'NEUTRAL' && s.market_open !== false && (s.grade === 'A+' || s.grade === 'A')) cur[s.symbol] = s.strength;
  });
  var nn = 0;
  for (var sym in cur) { if (!cache['_lastStrong_' + sym] || cache['_lastStrong_' + sym] < cur[sym]) { nn++; cache['_lastStrong_' + sym] = cur[sym]; } }
  if (nn > 0) {
    alarmCount += nn;
    var bell = $('bell');
    if (bell) bell.classList.add('ring');
    setText('bellBadge', String(alarmCount));
    var badge = $('bellBadge');
    if (badge) badge.style.display = 'block';
    try { _playBellSound(); } catch (e) { }   // gentle bell — no loud double-beep
    setTimeout(function () { var b = $('bell'); if (b) b.classList.remove('ring'); }, 4000);
  }
}

function updateBellPanel(alarms) {
  var list = $('bellPanelList');
  if (!list) return;
  if (!alarms || !alarms.length) {
    list.innerHTML = '<div class="muted" style="padding:8px;text-align:center;font-size:11px">No notifications yet</div>';
    return;
  }
  list.innerHTML = alarms.slice(0, 15).map(function (a) {
    var tag = a.direction === 'BUY' ? 'buy' : 'sell';
    var col = sc(a.strength);
    return '<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 8px;border-radius:6px;background:var(--bg-1);border:1px solid var(--line)">' +
      '<div><b style="font-size:12px">' + esc(a.symbol) + '</b> <span class="tag ' + tag + '" style="font-size:8px">' + esc(a.direction) + '</span></div>' +
      '<div style="text-align:right"><span style="font-size:11px;font-weight:700;color:' + (a.strength >= 85 ? 'var(--gold-2)' : col) + '">' + (a.strength >= 85 ? '⭐ ' : '') + a.strength + '%</span><br>' +
      '<span style="font-size:9px;color:var(--txt-3)">' + String(a.ts || '').slice(11, 19) + '</span></div></div>';
  }).join('');
}

/* ---- Scalp renders ---- */
function renderScalpGrid(d) {
  var grid = $('scalpGrid'), pill = $('scalpPill'), cnt = $('scalpCount');
  if (cnt) cnt.textContent = String(d.count || 0);
  if (pill) { var dot = pill.querySelector('.dot'); if (dot) dot.className = d.count > 0 ? 'dot green' : 'dot gray'; }
  if (!grid) return;
  var scalps = d.scalps || [];
  if (!scalps.length) { grid.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:10px;text-align:center">No scalps right now</div>'; return; }
  grid.innerHTML = scalps.sort(function (a, b) { return b.strength - a.strength; }).map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    var col = s.strength >= 75 ? '#34D399' : s.strength >= 65 ? '#F7D774' : '#F5A623';
    var grade = s.grade || 'B';
    var gradeCol = grade === 'A+' ? '#34D399' : grade === 'A' ? '#F7D774' : '#F5A623';
    var gradeBadge = '<span style="background:' + (grade === 'A+' || grade === 'A' ? '#0e2a2040' : 'transparent') + ';color:' + gradeCol + ';font-size:7px;font-weight:800;padding:0 3px;border-radius:2px;margin-left:3px">' + grade + '</span>';
    return '<div style="background:var(--bg-1);border:1px solid var(--line);border-left:3px solid ' + (s.direction === 'BUY' ? 'var(--green)' : 'var(--red)') + ';border-radius:8px;padding:8px">' +
      '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><b style="font-size:12px">' + esc(s.symbol) + gradeBadge + marketBadge(s) + '</b> <span class="tag ' + tag + '" style="font-size:9px">' + esc(s.direction) + '</span>' + skipBadge(s) + '</div>' +
      '<div style="font-size:11px">Str: <b style="color:' + col + '">' + s.strength + '%</b> | RSI: ' + s.rsi + '</div>' +
      '<div style="font-size:10px;color:var(--txt-3)">' + (s.scalp_duration || 15) + 'min $' + (d.scalp_stake || 10) + ' stake</div></div>';
  }).join('');
}

function renderScalpCards2(d) {
  var grid = $('scalpCards2'), pill = $('scalpPill2'), cnt = $('scalpCount2');
  if (cnt) cnt.textContent = String(d.count || 0);
  if (pill) { var dot = pill.querySelector('.dot'); if (dot) dot.className = d.count > 0 ? 'dot green' : 'dot gray'; }
  if (!grid) return;
  var scalps = d.scalps || [];
  if (!scalps.length) { grid.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:14px;text-align:center">No scalps right now</div>'; return; }
  grid.innerHTML = scalps.sort(function (a, b) { return b.strength - a.strength; }).map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    var col = s.strength >= 75 ? '#34D399' : s.strength >= 65 ? '#F7D774' : '#F5A623';
    var sgrade = s.grade || 'B';
    var sgradeCol = sgrade === 'A+' ? 'var(--green-2)' : sgrade === 'A' ? 'var(--gold-2)' : 'var(--amber)';
    var sgradeBadge = '<span style="background:' + (sgrade === 'A+' || sgrade === 'A' ? '#0e2a2040' : 'transparent') + ';color:' + sgradeCol + ';font-size:8px;font-weight:800;padding:1px 4px;border-radius:3px;margin-left:4px">' + sgrade + '</span>';
    var entryInfo = s.entry && s.stop_loss ? '<div style="font-size:9px;color:var(--txt-3);margin-top:3px">Entry: ' + esc(s.entry) + ' | SL: ' + esc(s.stop_loss) + ' | TP1: ' + esc(s.tp1 || '—') + '</div>' : '';
    return '<div class="copy-card ' + tag + '"><div style="display:flex;justify-content:space-between;margin-bottom:6px"><b style="font-size:13px">' + esc(s.symbol) + sgradeBadge + marketBadge(s) + '</b> <span class="tag ' + tag + '" style="font-size:9px">' + esc(s.direction) + '</span>' + skipBadge(s) + '</div>' +
      '<div style="font-size:12px;margin-bottom:6px">Str: <b style="color:' + col + '">' + s.strength + '%</b> | RSI: ' + s.rsi + '</div>' +
      '<div style="font-size:10px;color:var(--txt-3);margin-bottom:6px">Duration: ' + (s.scalp_duration || 15) + 'min | Stake: $' + (d.scalp_stake || 10) + '</div>' +
      entryInfo + strategyInfo(s) +
      '<button class="btn gold" style="width:100%;font-size:10px;padding:5px" onclick="copyScalp(\'' + esc(s.symbol) + '\')">📋 Copy Trade</button></div>';
  }).join('');
}

function renderScalpAdv(d) {
  var body = $('scalpAdvBody'), pill = $('scalpAdvPill');
  if (!body) return;
  var scalps = d.scalps || [];
  if (pill) { var dot = pill.querySelector('.dot'); if (dot) dot.className = scalps.length > 0 ? 'dot green' : 'dot gray'; }
  if (!scalps.length) { body.innerHTML = '<tr><td colspan="7" class="muted" style="padding:8px;text-align:center">No scalp setups right now</td></tr>'; return; }
  body.innerHTML = scalps.sort(function (a, b) { return b.strength - a.strength; }).map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    var col = s.strength >= 75 ? 'var(--green-2)' : s.strength >= 65 ? 'var(--gold-2)' : 'var(--amber)';
    var trend = s.rsi >= 70 ? 'Overbought' : s.rsi <= 30 ? 'Oversold' : 'Safe';
    var riskCol = trend === 'Safe' ? 'var(--green-2)' : 'var(--red-2)';
    var ag = s.grade || 'B';
    var agCol = ag === 'A+' ? 'var(--green-2)' : ag === 'A' ? 'var(--gold-2)' : 'var(--amber)';
    return '<tr><td><b>' + esc(s.symbol) + '</b> <span style="background:' + (ag === 'A+' || ag === 'A' ? '#0e2a2040' : 'transparent') + ';color:' + agCol + ';font-size:8px;font-weight:800;padding:1px 4px;border-radius:3px">' + ag + '</span>' + marketBadge(s) + '</td><td><span class="tag ' + tag + '" style="font-size:9px">' + esc(s.direction) + '</span></td>' +
      '<td class="mono" style="color:' + col + '">' + s.strength + '%</td><td class="mono">' + s.rsi + '</td>' +
      '<td style="font-size:10px;color:var(--txt-3)">' + trend + '</td><td style="color:' + riskCol + ';font-size:10px">' + (trend === 'Safe' ? 'LOW' : 'HIGH') + '</td>' +
      '<td>' + (trend === 'Safe' && s.strength >= 65 ? '<span style="color:var(--green-2);font-size:10px">AUTO-TRADE</span>' : '<span style="color:var(--amber);font-size:10px">Manual only</span>') + '</td></tr>';
  }).join('');
}

function renderMainScalps(d) {
  var grid = $('mainScalpGrid'), pill = $('mainScalpPill');
  if (pill) { pill.querySelector('.dot').className = d.count > 0 ? 'dot green' : 'dot gray'; var sp = pill.querySelector('span:last-child'); if (sp) sp.textContent = String(d.count || 0); }
  if (!grid) return;
  var sc = (d.scalps || []).sort(function (a, b) { return b.strength - a.strength; }).slice(0, 4);
  if (!sc.length) { grid.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:6px;text-align:center">No scalps</div>'; return; }
  grid.innerHTML = sc.map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    return '<div style="background:var(--bg-1);border:1px solid var(--line);border-left:3px solid ' + (s.direction === 'BUY' ? 'var(--green)' : 'var(--red)') + ';border-radius:6px;padding:6px">' +
      '<b style="font-size:11px">' + esc(s.symbol) + marketBadge(s) + '</b> <span class="tag ' + tag + '" style="font-size:8px">' + esc(s.direction) + '</span><br>' +
      '<span style="font-size:10px;color:var(--gold-2)">' + s.strength + '%</span></div>';
  }).join('');
}

/* ---- Spot renders ---- */
function renderSpotBody(d) {
  var body = $('spotBody'), pill = $('spotPill'), summ = $('spotSummary');
  var s = d.summary || {};
  if (summ) summ.textContent = (s.strong_buys + s.buys) + 'B ' + s.holds + 'H ' + (s.sells + s.strong_sells) + 'S';
  if (pill) { var dot = pill.querySelector('.dot'); if (dot) dot.className = (s.strong_buys + s.buys) > (s.sells + s.strong_sells) ? 'dot green' : 'dot red'; }
  if (!body) return;
  if (!d.analyses || !d.analyses.length) { body.innerHTML = '<tr><td colspan="8" class="muted" style="padding:8px;text-align:center">No data yet</td></tr>'; return; }
  body.innerHTML = d.analyses.map(function (a) {
    var rec = a.recommendation || 'HOLD';
    var recCol = rec.indexOf('BUY') >= 0 ? 'var(--green-2)' : rec.indexOf('SELL') >= 0 ? 'var(--red-2)' : 'var(--txt-3)';
    var recBg = rec.indexOf('BUY') >= 0 ? '#0e2a2040' : rec.indexOf('SELL') >= 0 ? '#2a141840' : '#1a233350';
    var riskCol = a.risk_score >= 60 ? 'var(--red-2)' : a.risk_score >= 30 ? 'var(--amber)' : 'var(--green-2)';
    var reasons = (a.reasons || []).slice(0, 2).join('; ');
    var grade = a.grade || (a.recommendation !== 'HOLD' ? 'B' : 'C');
    var gradeCol = grade === 'A+' ? 'var(--green-2)' : grade === 'A' ? 'var(--gold-2)' : grade === 'B' ? 'var(--amber)' : 'var(--txt-3)';
    return '<tr><td><b>' + esc(a.symbol) + '</b> <span style="background:' + (grade === 'A+' || grade === 'A' ? '#0e2a2040' : 'transparent') + ';color:' + gradeCol + ';font-size:8px;font-weight:800;padding:1px 4px;border-radius:3px">' + grade + '</span>' + marketBadge(a) + '<br><span style="font-size:9px;color:var(--txt-3)">' + esc(a.trend) + '</span></td>' +
      '<td><span style="background:' + recBg + ';color:' + recCol + ';padding:3px 8px;border-radius:5px;font-weight:800;font-size:10px">' + esc(rec) + '</span></td>' +
      '<td class="mono" style="color:' + recCol + '">' + (a.confidence || 0) + '%</td><td class="mono">' + esc(a.entry || '—') + '</td>' +
      '<td class="mono" style="color:var(--red-2)">' + esc(a.stop_loss || '—') + '</td><td class="mono" style="color:var(--green-2)">' + esc(a.tp1 || '—') + '</td>' +
      '<td><span class="mono" style="color:' + riskCol + '">' + (a.risk_score || 0) + '</span></td>' +
      '<td style="font-size:9px;color:var(--txt-3);max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(reasons) + '</td></tr>';
  }).join('');
}

function renderSpotTable(d) {
  var body = $('spotBody2'), pill = $('spotPill2'), summ = $('spotSummary2');
  var s = d.summary || {};
  if (summ) summ.textContent = (s.strong_buys + s.buys) + 'B ' + s.holds + 'H ' + (s.sells + s.strong_sells) + 'S';
  if (pill) { var dot = pill.querySelector('.dot'); if (dot) dot.className = (s.strong_buys + s.buys) > (s.sells + s.strong_sells) ? 'dot green' : 'dot red'; }
  if (!body) return;
  if (!d.analyses || !d.analyses.length) { body.innerHTML = '<tr><td colspan="10" class="muted" style="padding:8px;text-align:center">No data yet</td></tr>'; return; }
  body.innerHTML = d.analyses.map(function (a) {
    var rec = a.recommendation || 'HOLD';
    var recCol = rec.indexOf('BUY') >= 0 ? 'var(--green-2)' : rec.indexOf('SELL') >= 0 ? 'var(--red-2)' : 'var(--txt-3)';
    var recBg = rec.indexOf('BUY') >= 0 ? '#0e2a2040' : rec.indexOf('SELL') >= 0 ? '#2a141840' : '#1a233350';
    var riskCol = a.risk_score >= 60 ? 'var(--red-2)' : a.risk_score >= 30 ? 'var(--amber)' : 'var(--green-2)';
    var grade2 = a.grade || (a.recommendation !== 'HOLD' ? 'B' : 'C');
    var grade2Col = grade2 === 'A+' ? 'var(--green-2)' : grade2 === 'A' ? 'var(--gold-2)' : grade2 === 'B' ? 'var(--amber)' : 'var(--txt-3)';
    return '<tr><td><b>' + esc(a.symbol) + '</b> <span style="background:' + (grade2 === 'A+' || grade2 === 'A' ? '#0e2a2040' : 'transparent') + ';color:' + grade2Col + ';font-size:8px;font-weight:800;padding:1px 4px;border-radius:3px">' + grade2 + '</span>' + marketBadge(a) + '<br><span style="font-size:9px;color:var(--txt-3)">' + esc(a.trend) + '</span></td>' +
      '<td><span style="background:' + recBg + ';color:' + recCol + ';padding:3px 8px;border-radius:5px;font-weight:800;font-size:10px">' + esc(rec) + '</span></td>' +
      '<td class="mono" style="color:' + recCol + '">' + (a.confidence || 0) + '%</td><td class="mono">' + esc(a.entry || '--') + '</td>' +
      '<td class="mono" style="color:var(--red-2)">' + esc(a.stop_loss || '--') + '</td><td class="mono" style="color:var(--green-2)">' + esc(a.tp1 || '--') + '</td>' +
      '<td class="mono" style="color:var(--green-2)">' + esc(a.tp2 || '--') + '</td><td class="mono" style="color:var(--green-2)">' + esc(a.tp3 || '--') + '</td>' +
      '<td><span class="mono" style="color:' + riskCol + '">' + (a.risk_score || 0) + '</span></td>' +
      '<td><button class="btn green" style="padding:3px 6px;font-size:9px" onclick="copySpotAdvice(\'' + esc(a.symbol) + '\')">📋</button></td></tr>';
  }).join('');
}

/* ---- FTMO Spot Advisor render (unique IDs: ftmoSpotBody etc) ---- */
function renderFtmoSpot(d) {
  var body = $('ftmoSpotBody'), pill = $('ftmoSpotPill'), summ = $('ftmoSpotSummary');
  var s = d.summary || {};
  if (summ) summ.textContent = (s.strong_buys + s.buys) + 'B ' + s.holds + 'H ' + (s.sells + s.strong_sells) + 'S';
  if (pill) { var dot = pill.querySelector('.dot'); if (dot) dot.className = (s.strong_buys + s.buys) > (s.sells + s.strong_sells) ? 'dot green' : 'dot red'; }
  if (!body) return;
  if (!d.analyses || !d.analyses.length) { body.innerHTML = '<tr><td colspan="8" class="muted" style="padding:8px;text-align:center">No data yet</td></tr>'; return; }
  body.innerHTML = d.analyses.map(function (a) {
    var rec = a.recommendation || 'HOLD';
    var recCol = rec.indexOf('BUY') >= 0 ? 'var(--green-2)' : rec.indexOf('SELL') >= 0 ? 'var(--red-2)' : 'var(--txt-3)';
    var recBg = rec.indexOf('BUY') >= 0 ? '#0e2a2040' : rec.indexOf('SELL') >= 0 ? '#2a141840' : '#1a233350';
    var riskCol = a.risk_score >= 60 ? 'var(--red-2)' : a.risk_score >= 30 ? 'var(--amber)' : 'var(--green-2)';
    var grade3 = a.grade || (a.recommendation !== 'HOLD' ? 'B' : 'C');
    var grade3Col = grade3 === 'A+' ? 'var(--green-2)' : grade3 === 'A' ? 'var(--gold-2)' : grade3 === 'B' ? 'var(--amber)' : 'var(--txt-3)';
    return '<tr><td><b>' + esc(a.symbol) + '</b> <span style="background:' + (grade3 === 'A+' || grade3 === 'A' ? '#0e2a2040' : 'transparent') + ';color:' + grade3Col + ';font-size:8px;font-weight:800;padding:1px 4px;border-radius:3px">' + grade3 + '</span>' + marketBadge(a) + '<br><span style="font-size:9px;color:var(--txt-3)">' + esc(a.trend) + '</span></td>' +
      '<td><span style="background:' + recBg + ';color:' + recCol + ';padding:3px 8px;border-radius:5px;font-weight:800;font-size:10px">' + esc(rec) + '</span></td>' +
      '<td class="mono" style="color:' + recCol + '">' + (a.confidence || 0) + '%</td><td class="mono">' + esc(a.entry || '—') + '</td>' +
      '<td class="mono" style="color:var(--red-2)">' + esc(a.stop_loss || '—') + '</td><td class="mono" style="color:var(--green-2)">' + esc(a.tp1 || '—') + '</td>' +
      '<td><span class="mono" style="color:' + riskCol + '">' + (a.risk_score || 0) + '</span></td>' +
      '<td><button class="btn green" style="padding:3px 6px;font-size:9px" onclick="copySpotAdvice(\'' + esc(a.symbol) + '\')">📋</button></td></tr>';
  }).join('');
}

function renderBestTrades(d) {
  var box = $('bestTradesSpot');
  if (!box) return;
  var top = (d.analyses || []).filter(function (a) { return a.recommendation !== 'HOLD'; }).slice(0, 3);
  if (!top.length) { box.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:10px;text-align:center">No strong signals right now</div>'; return; }
  box.innerHTML = top.map(function (a) {
    var recCol = a.recommendation.indexOf('BUY') >= 0 ? 'var(--green-2)' : 'var(--red-2)';
    var recBg = a.recommendation.indexOf('BUY') >= 0 ? '#0e2a2040' : '#2a141840';
    return '<div class="copy-card" style="border-left:3px solid ' + (a.recommendation.indexOf('BUY') >= 0 ? 'var(--green)' : 'var(--red)') + '">' +
      '<div style="display:flex;justify-content:space-between;margin-bottom:6px"><b style="font-size:14px">' + esc(a.symbol) + marketBadge(a) + '</b>' +
      '<span style="background:' + recBg + ';color:' + recCol + ';padding:3px 10px;border-radius:5px;font-weight:800;font-size:10px">' + esc(a.recommendation) + '</span></div>' +
      '<div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;margin-bottom:6px">' +
      '<div class="copy-field"><small>ENTRY</small><b class="mono">' + esc(a.entry) + '</b></div>' +
      '<div class="copy-field"><small>SL</small><b class="mono" style="color:var(--red-2)">' + esc(a.stop_loss || '—') + '</b></div>' +
      '<div class="copy-field"><small>TP1</small><b class="mono" style="color:var(--green-2)">' + esc(a.tp1 || '—') + '</b></div>' +
      '<div class="copy-field"><small>TP2</small><b class="mono" style="color:var(--green-2)">' + esc(a.tp2 || '—') + '</b></div></div>' +
      '<div style="font-size:10px;color:var(--txt-3);margin-bottom:6px">Conf: ' + (a.confidence || 0) + '% | Risk: ' + (a.risk_score || 0) + '/100 | ' + esc(a.trend) + '</div>' +
      '<div style="display:flex;gap:5px"><button class="btn gold" style="flex:1;font-size:10px;padding:5px" onclick="copySpotAdvice(\'' + esc(a.symbol) + '\')">📋 Copy</button>' +
      '<button class="btn" style="font-size:10px;padding:5px" onclick="emailSignal(\'' + esc(a.symbol) + '\',\'' + esc(a.recommendation) + '\')">✉</button></div></div>';
  }).join('');
}

function renderMainSpot(d) {
  var body = $('mainSpotBody'), pill = $('mainSpotPill');
  if (pill) { pill.querySelector('.dot').className = 'dot green'; var sp = pill.querySelector('span:last-child'); if (sp) sp.textContent = ((d.summary && d.summary.strong_buys) || 0) + 'B ' + ((d.summary && d.summary.strong_sells) || 0) + 'S'; }
  if (!body) return;
  var top = (d.analyses || []).filter(function (a) { return a.recommendation !== 'HOLD'; }).slice(0, 5);
  if (!top.length) { body.innerHTML = '<tr><td colspan="8" class="muted" style="padding:6px;text-align:center">No recommendations</td></tr>'; return; }
  body.innerHTML = top.map(function (a) {
    var recCol = a.recommendation.indexOf('BUY') >= 0 ? 'var(--green-2)' : 'var(--red-2)';
    var recBg = a.recommendation.indexOf('BUY') >= 0 ? '#0e2a2040' : '#2a141840';
    return '<tr><td><b>' + esc(a.symbol) + '</b>' + marketBadge(a) + '</td>' +
      '<td><span style="background:' + recBg + ';color:' + recCol + ';padding:2px 6px;border-radius:4px;font-size:9px;font-weight:700">' + esc(a.recommendation) + '</span></td>' +
      '<td class="mono" style="color:' + recCol + '">' + (a.confidence || 0) + '%</td><td class="mono">' + esc(a.entry) + '</td>' +
      '<td class="mono" style="color:var(--red-2)">' + esc(a.stop_loss || '—') + '</td><td class="mono" style="color:var(--green-2)">' + esc(a.tp1 || '—') + '</td>' +
      '<td class="mono">' + (a.risk_score || 0) + '</td>' +
      '<td><button class="btn green" style="padding:2px 4px;font-size:8px" onclick="copySpotAdvice(\'' + esc(a.symbol) + '\')">📋</button></td></tr>';
  }).join('');
}

/* ---- Best Pro Trades (A+/A signals with entry points) ---- */
function renderBestPro(signals) {
  var box = $('bestProCards'), pill = $('bestProPill'), cnt = $('bestProCount');
  if (!box) return;
  var pro = (signals || []).filter(function (s) {
    return s.direction !== 'NEUTRAL' && (s.grade === 'A+' || s.grade === 'A');
  }).sort(function (a, b) {
    /* Sort LIVE signals first when markets are closed */
    var aLive = a.market_open !== false ? 1 : 0;
    var bLive = b.market_open !== false ? 1 : 0;
    if (aLive !== bLive) return bLive - aLive;
    return (b.strength || 0) - (a.strength || 0);
  });
  if (cnt) cnt.textContent = String(pro.length);
  if (pill) { pill.querySelector('.dot').className = pro.length > 0 ? 'dot green' : 'dot gray'; }
  if (!pro.length) {
    box.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:14px;text-align:center">No A+ or A grade setups right now. The bot is scanning — pro setups appear when market conditions align (trend + structure + correct zone).</div>';
    return;
  }
  box.innerHTML = pro.slice(0, 6).map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    var gradeCol = s.grade === 'A+' ? '#34D399' : '#F7D774';
    var gradeBg = s.grade === 'A+' ? '#0e2a2040' : '#2a241840';
    return '<div class="copy-card ' + tag + '" style="border-left:3px solid ' + gradeCol + '">' +
      '<div style="display:flex;justify-content:space-between;margin-bottom:6px"><b style="font-size:13px">' + esc(s.symbol) + '</b>' +
      '<span style="background:' + gradeBg + ';color:' + gradeCol + ';padding:2px 8px;border-radius:4px;font-size:9px;font-weight:800">' + s.grade + '</span></div>' +
      '<div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;margin-bottom:6px">' +
      '<div class="copy-field"><small>ENTRY (market)</small><b class="mono" style="font-size:11px">' + esc(s.entry) + '</b></div>' +
      (s.ote_entry ? '<div class="copy-field" style="border:1px dashed var(--gold)"><small>⭐ OTE ENTRY</small><b class="mono" style="font-size:11px;color:var(--gold-2)">' + esc(s.ote_entry) + '</b></div>' : '<div class="copy-field"><small>RISK:REWARD</small><b class="mono" style="font-size:11px;color:var(--gold-2)">1:2 / 1:3</b></div>') +
      '<div class="copy-field"><small>SL (structural)</small><b class="mono" style="font-size:11px;color:var(--red-2)">' + esc(s.stop_loss || '—') + '</b></div>' +
      '<div class="copy-field"><small>TP2 (1:2)</small><b class="mono" style="font-size:11px;color:var(--green-2)">' + esc(s.tp2 || '—') + '</b></div></div>' +
      '<div style="font-size:9px;color:var(--txt-3);margin-bottom:4px">Str: ' + s.strength + '% | ' + (s.smc_confluence || '—') + '</div>' +
      strategyInfo(s) +
      '<div style="display:flex;gap:4px"><button class="btn gold" style="flex:1;font-size:10px;padding:5px" onclick="copyCard(\'' + esc(s.symbol) + '\')">📋 Copy Trade</button></div>' +
      '</div>';
  }).join('');
}

/* ---- Main overview ---- */
function renderMainOverview(signals) {
  var box = $('mainCopyCards');
  if (!box) return;
  var trad = (signals || []).filter(function (s) { return s.direction !== 'NEUTRAL'; }).sort(function (a, b) { return b.strength - a.strength; }).slice(0, 6);
  if (!trad.length) { box.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:10px;text-align:center">No active signals right now</div>'; return; }
  box.innerHTML = trad.map(function (s) {
    var tag = s.direction === 'BUY' ? 'buy' : 'sell';
    return '<div class="copy-card ' + tag + '"><div style="display:flex;justify-content:space-between;margin-bottom:4px"><b style="font-size:12px">' + esc(s.symbol) + marketBadge(s) + '</b><span class="tag ' + tag + '" style="font-size:9px">' + esc(s.direction) + '</span>' + skipBadge(s) + '</div>' +
      '<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:3px;margin-bottom:4px">' +
      '<div class="copy-field"><small>ENTRY</small><b class="mono" style="font-size:10px">' + esc(s.entry) + '</b></div>' +
      '<div class="copy-field"><small>SL</small><b class="mono" style="font-size:10px;color:var(--red-2)">' + esc(s.stop_loss || '—') + '</b></div>' +
      '<div class="copy-field"><small>TP1</small><b class="mono" style="font-size:10px;color:var(--green-2)">' + esc(s.tp1 || '—') + '</b></div></div>' +
      '<div style="font-size:9px;color:var(--txt-3)">Str:' + s.strength + '% RSI:' + s.rsi + (s.auto_trade_blocked ? ' ⚠' : '') + '</div>' +
      strategyInfo(s) +
      '<button class="btn gold" style="width:100%;font-size:9px;padding:4px;margin-top:3px" onclick="copyCard(\'' + esc(s.symbol) + '\')">📋 Copy</button></div>';
  }).join('');
}

/* ---- ML / Broker / Tools renders ---- */
function renderML(s) {
  if (!s) return;
  var pill = $('mlPill'), st = $('mlState');
  if (s.trained && pill) { pill.querySelector('.dot').className = 'dot green'; }
  if (st) st.textContent = s.trained ? 'active' : '—';
  setText('mlSamples', s.n_samples ? s.n_samples.toLocaleString() : '—');
  setText('mlAcc', s.trained ? (s.holdout_accuracy * 100).toFixed(1) + '%' : '—');
}

function renderBroker(s) {
  if (!s) return;
  var pill = $('brokerPill'), st = $('brokerState');
  if (s.connected) {
    if (pill) pill.querySelector('.dot').className = s.real_money ? 'dot red' : 'dot green';
    if (st) st.textContent = s.real_money ? 'LIVE' : 'Practice';
    setText('brkEnv', s.environment || '—');
  } else {
    if (pill) pill.querySelector('.dot').className = 'dot gray';
    if (st) st.textContent = 'Off';
    setText('brkEnv', '—');
    setHTML('brokerNotice', s.message || '');
  }
}

function renderBrokerAccount(a) {
  if (!a || !a.connected) { setText('brkBalance', '—'); return; }
  var bal = parseFloat(a.balance) || 0;
  setText('brkBalance', '$' + fmt(bal));
  var bp = $('brkPnl');
  if (bp) { var pnl = parseFloat(a.unrealized_pnl) || 0; bp.textContent = (pnl >= 0 ? '+' : '') + fmt(pnl); bp.style.color = pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)'; }
}

function renderBrokerTrades(t) {
  var box = $('brokerTrades');
  if (!box) return;
  if (!t || !t.connected) { box.innerHTML = '<div class="muted">No broker</div>'; return; }
  if (!t.trades || !t.trades.length) { box.innerHTML = '<div class="muted">No positions</div>'; return; }
  box.innerHTML = t.trades.map(function (x) {
    var usd = (typeof x.usd_value === 'number' && x.usd_value > 0) ? ' <span style="color:var(--gold-2)">≈ $' + fmt(x.usd_value) + '</span>' : '';
    return '<div style="padding:3px;border:1px solid var(--line);border-radius:4px;margin-bottom:2px;font-size:10px"><b>' + esc(x.instrument) + '</b> ' + esc(x.units) + usd + '</div>';
  }).join('');
}

function renderNotifLog(d) {
  if (!d) return;
  var pill = $('emailPill'), st = $('emailState');
  if (pill) pill.querySelector('.dot').className = d.email_ready ? 'dot green' : 'dot gray';
  if (st) st.textContent = d.email_ready ? 'Ready' : 'Off';
  var log = $('notifLog');
  if (!log) return;
  if (!d.log || !d.log.length) { log.innerHTML = '<div class="muted">No dispatches</div>'; return; }
  log.innerHTML = d.log.slice(0, 5).map(function (e) {
    var ic = e.ok ? '✅' : '❌';
    var t = new Date(e.ts * 1000).toISOString().slice(11, 19);
    return '<div class="notif-item"><span>' + ic + '</span><span class="tag neutral">' + esc(e.channel) + '</span>' +
      '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:' + (e.ok ? 'var(--green-2)' : 'var(--red-2)') + '">' + esc(e.subject) + '</span>' +
      '<span style="color:var(--txt-3)">' + t + '</span></div>';
  }).join('');
}

function renderAdvisor(d) {
  var body = $('advisorBody'), timeEl = $('advisorTime');
  if (!body || !d) return;
  if (timeEl) timeEl.textContent = d.accra_time || d.utc_time || '';
  var sc = d.status === 'trade' ? 'var(--green-2)' : d.status === 'good' ? 'var(--green-2)' : d.status === 'okay' ? 'var(--gold-2)' : 'var(--red-2)';
  var h = '';
  // Advice banner
  h += '<div style="padding:8px 10px;border-radius:6px;background:' + sc + '15;border:1px solid ' + sc + '40;margin-bottom:8px;font-size:12px;font-weight:600;color:' + sc + '">' + esc(d.advice || '') + '</div>';
  // Sessions + next window
  h += '<div style="display:flex;gap:8px;margin-bottom:6px;flex-wrap:wrap;font-size:10px">';
  if (d.sessions_open && d.sessions_open.length) h += '<span>📍 ' + d.sessions_open.join(' · ') + '</span>';
  h += '<span class="muted">📊 ' + esc(d.volatility || '') + '</span>';
  if (d.overlap) h += '<span style="color:var(--gold-2)">⭐ ' + esc(d.overlap) + '</span>';
  h += '</div>';
  if (d.next_window) h += '<div style="font-size:10px;color:var(--gold-2);margin-bottom:8px">⏰ ' + esc(d.next_window) + '</div>';

  // ===== PROVEN-PAIRS FOCUS =====
  var provList = d.proven_pairs_list || [];
  if (provList.length) {
    h += '<div style="margin-bottom:10px">';
    h += '<div style="font-size:10px;color:var(--gold-2);font-weight:700;margin-bottom:5px">🏆 PROVEN PAIRS <span class="muted" style="font-weight:400">(verified real-data edge — auto-trade eligible)</span></div>';
    h += '<div style="display:grid;grid-template-columns:repeat(' + Math.min(provList.length, 3) + ',1fr);gap:5px">';
    provList.forEach(function (p) {
      var st = (d.proven_focus || []).find(function (x) { return x.symbol === p; });
      var live = st && st.direction;
      var conf = st ? st.confluence_pct : 0;
      var border = live ? 'var(--green-2)' : 'var(--line)';
      var bg = live ? '#0e2a2040' : 'var(--bg-1)';
      h += '<div style="background:' + bg + ';border:1px solid ' + border + ';border-radius:6px;padding:6px;text-align:center">';
      h += '<div style="font-size:11px;font-weight:800">' + esc(p) + '</div>';
      if (live) {
        h += '<div style="margin-top:2px"><span class="tag ' + (st.direction === 'BUY' ? 'buy' : 'sell') + '" style="font-size:8px">' + st.direction + '</span></div>';
        h += '<div style="font-size:9px;color:var(--green-2);margin-top:2px">' + conf + '% confluence</div>';
        h += '<div style="font-size:8px;color:var(--gold-2);margin-top:1px">⏱ ' + esc(st.timeframe) + '</div>';
      } else {
        h += '<div style="font-size:8px;color:var(--txt-3);margin-top:3px">No live signal</div>';
      }
      h += '</div>';
    });
    h += '</div></div>';
  }

  // ===== FULL-CONFLUENCE / ELITE CALLOUT =====
  var fcPairs = d.full_confluence_pairs || [];
  if (fcPairs.length) {
    h += '<div style="padding:8px 10px;border-radius:6px;background:linear-gradient(135deg,#2a241840,#0e2a2040);border:1px solid var(--gold);margin-bottom:10px">';
    h += '<div style="font-size:11px;font-weight:700;color:var(--gold-2);margin-bottom:4px">💎 FULL CONFLUENCE — all strategies aligned</div>';
    fcPairs.slice(0, 4).forEach(function (x) {
      var prov = x.proven ? ' <span style="color:var(--gold-2)">★PROVEN</span>' : '';
      h += '<div style="font-size:10px;margin-top:3px"><b>' + esc(x.symbol) + '</b>' + prov + ' <span class="tag ' + (x.direction === 'BUY' ? 'buy' : 'sell') + '" style="font-size:8px">' + x.direction + '</span> ' + x.matched + '/' + x.total_layers + ' layers · ' + x.confluence_pct + '% · ' + esc(x.rating) + '</div>';
    });
    h += '</div>';
  }

  // ===== TOP HIGH-CONVICTION SETUPS =====
  var setups = d.top_setups || [];
  if (setups.length) {
    h += '<div style="margin-bottom:10px">';
    h += '<div style="font-size:10px;color:var(--cyan);font-weight:700;margin-bottom:5px">🎯 TOP SETUPS NOW <span class="muted" style="font-weight:400">(ranked by confluence + edge)</span></div>';
    setups.slice(0, 5).forEach(function (s) {
      var rc = s.conviction === 'ELITE' ? 'var(--gold-2)' : s.conviction === 'HIGH' ? 'var(--green-2)' : s.conviction === 'MEDIUM' ? 'var(--gold-2)' : 'var(--txt-3)';
      var provTag = s.proven ? '<span style="background:var(--gold-2);color:#06231a;font-size:7px;font-weight:800;padding:1px 4px;border-radius:3px;margin-left:3px">PROVEN</span>' : '';
      var LALL = ['technical', 'structure', 'smc', 'fundamentals', 'ml', 'advanced'];
      var chips = LALL.map(function (n) {
        var on = (s.layers_matched || []).indexOf(n) >= 0;
        var off = (s.layers_against || []).indexOf(n) >= 0;
        var short = n === 'technical' ? 'TECH' : n === 'structure' ? 'STR' : n === 'smc' ? 'SMC' : n === 'fundamentals' ? 'FUND' : n === 'ml' ? 'ML' : 'ADV';
        if (on) return '<span style="color:var(--green-2);font-size:8px;font-weight:700">✓' + short + '</span>';
        if (off) return '<span style="color:var(--red-2);font-size:8px">✗' + short + '</span>';
        return '<span style="color:var(--txt-3);font-size:8px">·' + short + '</span>';
      }).join(' ');
      h += '<div style="background:var(--bg-1);border:1px solid var(--line);border-left:3px solid ' + rc + ';border-radius:6px;padding:7px;margin-bottom:5px">';
      h += '<div style="display:flex;justify-content:space-between;align-items:center"><b style="font-size:12px">' + esc(s.symbol) + provTag + '</b><span style="color:' + rc + ';font-size:10px;font-weight:700">' + esc(s.rating) + '</span></div>';
      h += '<div style="font-size:9px;color:var(--txt-3);margin-top:2px"><span class="tag ' + (s.direction === 'BUY' ? 'buy' : 'sell') + '" style="font-size:8px">' + s.direction + '</span> Str ' + s.strength + '% · ' + s.matched + '/' + s.total_layers + ' layers (' + s.confluence_pct + '%) · ' + esc(s.regime) + '</div>';
      h += '<div style="font-size:8px;margin-top:3px">' + chips + '</div>';
      h += '<div style="font-size:9px;color:var(--gold-2);margin-top:3px">⏱ <b>' + esc(s.timeframe) + '</b> — ' + esc(s.timeframe_reason) + '</div>';
      if (s.entry) h += '<div style="font-size:9px;color:var(--txt-3);margin-top:2px">Entry ' + esc(s.entry) + ' · SL ' + esc(s.stop_loss || '—') + ' · TP1 ' + esc(s.tp1 || '—') + '</div>';
      h += '</div>';
    });
    h += '</div>';
  }

  // Per-pair schedule table
  if (d.pair_ratings && d.pair_ratings.length) {
    h += '<details style="margin-bottom:8px"><summary style="font-size:10px;color:var(--txt-3);cursor:pointer">📅 Full session schedule (all pairs)</summary>';
    h += '<table style="width:100%;font-size:10px;margin-top:5px"><thead><tr><th style="text-align:left">Pair</th><th>Now</th><th>Best Time (Accra)</th></tr></thead><tbody>';
    d.pair_ratings.forEach(function (p) {
      var rc = p.rating.indexOf('BEST') >= 0 ? 'var(--green-2)' : p.rating.indexOf('GOOD') >= 0 ? 'var(--gold-2)' : 'var(--red-2)';
      h += '<tr><td><b>' + esc(p.pair) + '</b></td><td style="text-align:center;color:' + rc + '">' + esc(p.rating) + '</td><td class="muted" style="text-align:center">' + esc(p.best_time) + '</td></tr>';
    });
    h += '</tbody></table></details>';
  }
  // News
  if (d.news && d.news.length) {
    h += '<div style="margin-bottom:6px"><span class="muted" style="font-size:10px">📰 Upcoming:</span><div style="margin-top:3px">';
    d.news.forEach(function (n) { h += '<div style="font-size:10px;color:var(--red-2)">⚠ ' + esc(n.title || n.country || '') + '</div>'; });
    h += '</div></div>';
  }
  // Currency strength
  if (d.currency_strength && d.currency_strength.currencies) {
    var cs = d.currency_strength.currencies;
    h += '<div style="margin-bottom:6px"><span class="muted" style="font-size:10px">💪 Strength:</span><div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:3px">';
    var keys = Object.keys(cs).sort(function (a, b) { return (cs[b].score || 0) - (cs[a].score || 0); });
    keys.forEach(function (k) {
      var v = cs[k].score || 50; var c = v >= 60 ? 'var(--green-2)' : v >= 40 ? 'var(--gold-2)' : 'var(--red-2)';
      h += '<span style="font-size:9px;color:' + c + '"><b>' + esc(k) + '</b> ' + v + '</span>';
    });
    h += '</div></div>';
  }
  // Fear & Greed
  if (d.fear_greed && d.fear_greed.value != null) {
    var fc = d.fear_greed.value >= 60 ? 'var(--green-2)' : d.fear_greed.value >= 40 ? 'var(--gold-2)' : 'var(--red-2)';
    h += '<div style="font-size:10px"><span class="muted">Sentiment:</span> <b style="color:' + fc + '">' + d.fear_greed.value + ' ' + esc(d.fear_greed.class || '') + '</b></div>';
  }
  body.innerHTML = h;
}

function renderProvenPairs(d) {
  var box = $('provenPairsBody');
  if (!box || !d || !d.pairs) return;
  var h = '<table style="width:100%;font-size:11px"><thead><tr><th style="text-align:left">Pair</th><th>Backtest WR</th><th>Live WR</th><th>Trades</th><th>Net P&L</th><th>Now</th></tr></thead><tbody>';
  d.pairs.forEach(function (p) {
    var liveCol = 'var(--txt-3)', icon = '';
    if (p.live_wr != null) {
      if ((p.live_wr - p.backtest_wr) >= -2) { liveCol = 'var(--green-2)'; icon = ' ✅'; }
      else { liveCol = 'var(--red-2)'; icon = ' ⚠'; }
    }
    var dirTag = p.current_direction === 'BUY' ? 'buy' : (p.current_direction === 'SELL' ? 'sell' : 'neutral');
    var nowLabel = p.current_direction !== 'NEUTRAL' ? p.current_direction + ' ' + p.current_strength + '%' : '—';
    var frozen = p.market_open === false ? ' <span style="font-size:8px;color:var(--txt-3)" title="market closed">⏸</span>' : '';
    h += '<tr><td><b>' + esc(p.symbol) + '</b><br><span style="font-size:9px;color:var(--txt-3)">' + esc(p.verdict) + '</span></td>';
    h += '<td class="mono" style="text-align:center;color:var(--gold-2)">' + p.backtest_wr + '%<br><span style="font-size:8px;color:var(--txt-3)">PF ' + p.backtest_pf + '</span></td>';
    h += '<td class="mono" style="text-align:center;color:' + liveCol + '">' + (p.live_wr != null ? p.live_wr + '%' + icon : '—') + '</td>';
    h += '<td class="mono" style="text-align:center">' + p.live_trades + '</td>';
    h += '<td class="mono" style="text-align:center;color:' + (p.live_net_pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)') + '">' + (p.live_net_pnl >= 0 ? '+' : '') + '$' + p.live_net_pnl + '</td>';
    h += '<td style="text-align:center"><span class="tag ' + dirTag + '" style="font-size:9px">' + nowLabel + '</span>' + frozen + '</td></tr>';
  });
  h += '</tbody></table>';
  h += '<div class="muted" style="font-size:9px;margin-top:6px">Backtest = verified 60-day real-data edge · Live = your ' + (d.mode || '') + ' trades · ✅ on/above target · ⚠ below target · ⏸ market closed</div>';
  box.innerHTML = h;
}

function loadPnL() {
  var mode = $('pnlMode') ? $('pnlMode').value : 'all';
  var from = $('pnlFrom') ? $('pnlFrom').value : '';
  var to = $('pnlTo') ? $('pnlTo').value : '';
  if ($('pnlModeLabel')) $('pnlModeLabel').textContent = (mode || 'all').toUpperCase();
  safeJson('/api/pnl?mode=' + encodeURIComponent(mode) + '&date_from=' + encodeURIComponent(from) + '&date_to=' + encodeURIComponent(to)).then(function (d) { if (d) renderPnL(d); });
}

var _pnlCurve = [];
var _pnlWeekly = false;

function weeklySample(curve) {
  if (!curve || curve.length <= 2) return curve;
  var out = [curve[0]];
  for (var i = 6; i < curve.length; i += 7) out.push(curve[i]);
  if (out[out.length - 1] !== curve[curve.length - 1]) out.push(curve[curve.length - 1]);
  return out;
}

function renderPnLChart(pts) {
  var box = $('pnlChart');
  if (!box) return;
  if (!pts || pts.length < 2) {
    box.innerHTML = '<div class="muted" style="padding:8px;text-align:center;font-size:11px">Equity curve needs 2+ data points (more trading days).</div>';
    return;
  }
  var vals = pts.map(function (p) { return p.balance; });
  var mn = Math.min.apply(null, vals), mx = Math.max.apply(null, vals), rng = (mx - mn) || 1;
  var poly = pts.map(function (p, i) {
    var x = (i / (pts.length - 1)) * 100;
    var y = 100 - ((p.balance - mn) / rng) * 92 - 4;
    return x.toFixed(2) + ',' + y.toFixed(2);
  }).join(' ');
  var up = vals[vals.length - 1] >= vals[0];
  var col = up ? '#34D399' : '#ff6675';
  var fill = up ? 'rgba(52,211,153,0.15)' : 'rgba(255,102,117,0.15)';
  box.innerHTML = '<svg viewBox="0 0 100 100" preserveAspectRatio="none" style="width:100%;height:130px;display:block">'
    + '<polygon points="0,100 ' + poly + ' 100,100" fill="' + fill + '"/>'
    + '<polyline points="' + poly + '" fill="none" stroke="' + col + '" stroke-width="1.6" vector-effect="non-scaling-stroke"/>'
    + '</svg>'
    + '<div style="display:flex;justify-content:space-between;font-size:9px;color:var(--txt-3);margin-top:3px">'
    + '<span>Start $' + fmt(vals[0], 0) + '</span><span style="color:var(--red-2)">Low $' + fmt(mn, 0) + '</span>'
    + '<span style="color:var(--green-2)">High $' + fmt(mx, 0) + '</span><span>' + (_pnlWeekly ? 'Weekly' : 'Daily') + ' $' + fmt(vals[vals.length - 1], 0) + '</span></div>';
}

function renderPnL(d) {
  if (!d) return;
  var s = $('pnlSummary');
  if (s) s.innerHTML =
    '<div class="pulse-stat"><div class="lbl">Opening Balance</div><div class="val mono">$' + fmt(d.opening_balance, 2) + '</div></div>' +
    '<div class="pulse-stat"><div class="lbl">Credits (Wins)</div><div class="val mono" style="color:var(--green-2)">$' + fmt(d.total_credits, 2) + '</div></div>' +
    '<div class="pulse-stat"><div class="lbl">Debits (Losses)</div><div class="val mono" style="color:var(--red-2)">$' + fmt(d.total_debits, 2) + '</div></div>' +
    '<div class="pulse-stat"><div class="lbl">Net P&amp;L</div><div class="val mono" style="color:' + (d.net_pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)') + '">$' + (d.net_pnl >= 0 ? '+' : '') + fmt(d.net_pnl, 2) + '</div></div>' +
    '<div class="pulse-stat"><div class="lbl">Closing Balance</div><div class="val mono" style="color:var(--gold-2)">$' + fmt(d.closing_balance, 2) + '</div></div>';
  var b = $('pnlBody');
  if (!b) return;
  var tx = d.transactions || [];
  if (!tx.length) { b.innerHTML = '<tr><td colspan="7" class="muted" style="padding:8px;text-align:center">No transactions in this period</td></tr>'; return; }
  b.innerHTML = tx.map(function (t) {
    var debit = t.amount < 0 ? '$' + fmt(Math.abs(t.amount), 2) : '';
    var credit = t.amount > 0 ? '$' + fmt(t.amount, 2) : '';
    var tag = t.direction === 'BUY' ? 'buy' : 'sell';
    return '<tr><td class="mono" style="white-space:nowrap">' + esc(t.date.slice(0, 10)) + '</td>' +
      '<td><b>' + esc(t.symbol) + '</b></td>' +
      '<td><span class="tag ' + tag + '" style="font-size:9px">' + esc(t.direction) + '</span></td>' +
      '<td style="font-size:10px;color:' + (t.type === 'credit' ? 'var(--green-2)' : t.type === 'debit' ? 'var(--red-2)' : 'var(--txt-3)') + '">' + esc(t.type) + '</td>' +
      '<td class="mono" style="color:var(--red-2)">' + debit + '</td>' +
      '<td class="mono" style="color:var(--green-2)">' + credit + '</td>' +
      '<td class="mono"><b>$' + fmt(t.balance, 2) + '</b></td></tr>';
  }).join('');
  _pnlCurve = d.daily_curve || [];
  renderPnLChart(_pnlWeekly ? weeklySample(_pnlCurve) : _pnlCurve);
}

var _pfTriggered = {};

function renderPropFirm(d) {
  if (!d) return;
  window._newsAdvisory = d.news_advisory || '';
  (d.pairs || []).forEach(function (p) {
    var active = p.trigger === 'LIMIT_READY' || p.trigger === 'ENTER_NOW';
    if (active && !_pfTriggered[p.symbol]) {
      _pfTriggered[p.symbol] = true;
      try { _playBellSound(); } catch (e) { }
      toast(p.trigger === 'LIMIT_READY' ? '🏆 ' + p.symbol + ' LIMIT READY — ' + p.pullback_entry : '🏆 ' + p.symbol + ' ENTER NOW!');
      alarmCount++;
      var bell = $('bell'); if (bell) bell.classList.add('ring');
      setText('bellBadge', String(alarmCount));
      var badge = $('bellBadge'); if (badge) badge.style.display = 'block';
      setTimeout(function () { var b = $('bell'); if (b) b.classList.remove('ring'); }, 4000);
    } else if (!active && _pfTriggered[p.symbol]) {
      _pfTriggered[p.symbol] = false;
    }
  });
  if ($('pfTime')) $('pfTime').textContent = (d.server_time || '').slice(11, 19) + ' UTC';
  if ($('pfOverall')) {
    var sc = d.forex_open ? 'var(--green-2)' : 'var(--red-2)';
    $('pfOverall').style.cssText = 'padding:10px 14px;border-radius:8px;margin-bottom:12px;font-size:13px;font-weight:700;background:' + sc + '15;border:1px solid ' + sc + '40;color:' + sc;
    $('pfOverall').textContent = (d.overall || '') + (d.news_advisory ? ' | ' + d.news_advisory : '');
  }
  var box = $('pfCards');
  if (!box) return;
  var pairs = d.pairs || [];
  if (!pairs.length) { box.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:20px;text-align:center">No signals</div>'; return; }
  box.innerHTML = pairs.map(function (p) {
    var trig = p.trigger || 'WAIT';
    var trigCol = trig === 'LIMIT_READY' || trig === 'ENTER_NOW' ? 'var(--green-2)' : trig === 'NEWS_BLOCK' ? 'var(--red-2)' : trig === 'WATCH' ? 'var(--gold-2)' : 'var(--txt-3)';
    var trigBg = trig === 'LIMIT_READY' || trig === 'ENTER_NOW' ? '#0e2a2040' : trig === 'WATCH' ? '#2a241840' : 'var(--bg-1)';
    var trigIcon = trig === 'LIMIT_READY' ? '🟢 PLACE LIMIT' : trig === 'ENTER_NOW' ? '🟢 ENTER NOW' : trig === 'NEWS_BLOCK' ? '🔴 NEWS — DO NOT TRADE' : trig === 'WATCH' ? '🟡 WATCH (need A+)' : trig === 'MARKET_CLOSED' ? '🔴 CLOSED' : '⚪ WAIT';
    var tag = p.direction === 'BUY' ? 'buy' : 'sell';
    var gradeCol = p.grade === 'A+' ? '#34D399' : p.grade === 'A' ? '#F7D774' : '#F5A623';
    var entryModeBadge = p.entry_mode === 'pullback' ? '<span style="background:var(--gold-2);color:#06231a;font-size:7px;font-weight:800;padding:1px 5px;border-radius:3px;margin-left:4px">LIMIT 1:' + (p.pullback_rr || 3) + '</span>' : '<span style="background:var(--blue-2);color:#fff;font-size:7px;font-weight:800;padding:1px 5px;border-radius:3px;margin-left:4px">MARKET</span>';
    var d2 = p.decimals || 2;
    function pf2(v) { return v != null ? Number(v).toFixed(d2) : '—'; }
    var liveLine = p.price ? '<div style="font-size:10px;color:var(--txt-3);margin-bottom:6px;display:flex;justify-content:space-between"><span>Price: <b class="mono" style="color:var(--txt)">' + pf2(p.price) + '</b></span><span>' + esc(p.rsi_detail || '') + '</span></div>' : '';
    var limitField = p.pullback_entry ? '<div class="copy-field" style="border:2px dashed var(--gold);background:rgba(224,169,46,0.08)"><small>⭐ LIMIT ORDER</small><b class="mono" style="color:var(--gold-2);font-size:14px">' + pf2(p.pullback_entry) + '</b></div>' : '';
    var dir = p.direction !== 'NEUTRAL' ? p.direction : '—';
    return '<div class="copy-card ' + (p.direction === 'BUY' ? 'buy' : p.direction === 'SELL' ? 'sell' : '') + '" style="padding:14px">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">' +
      '<b style="font-size:16px">' + esc(p.symbol) + '<span style="background:rgba(0,0,0,0.3);color:' + gradeCol + ';font-size:9px;font-weight:800;padding:2px 6px;border-radius:4px;margin-left:5px">' + p.grade + '</span>' + entryModeBadge + '</b>' +
      '<span class="tag ' + tag + '" style="font-size:10px">' + dir + '</span></div>' +
      '<div style="background:' + trigBg + ';border:1px solid ' + trigCol + '40;border-radius:8px;padding:8px 10px;margin-bottom:10px;text-align:center">' +
      '<b style="color:' + trigCol + ';font-size:14px">' + trigIcon + '</b>' +
      (p.strength > 0 ? '<span style="color:var(--txt-3);font-size:10px;margin-left:8px">Str ' + p.strength + '%</span>' : '') + '</div>' +
      liveLine +
      '<div style="display:grid;grid-template-columns:1fr 1fr;gap:5px;margin-bottom:8px">' +
      '<div class="copy-field"><small>MARKET ENTRY</small><b class="mono">' + pf2(p.entry) + '</b></div>' +
      limitField +
      '<div class="copy-field"><small>STOP LOSS</small><b class="mono" style="color:var(--red-2)">' + pf2(p.stop_loss) + '</b></div>' +
      '<div class="copy-field"><small>TP1 (close)</small><b class="mono" style="color:var(--green-2)">' + pf2(p.tp1) + '</b></div>' +
      '<div class="copy-field"><small>TP2 (hold)</small><b class="mono" style="color:var(--green-2)">' + pf2(p.tp2) + '</b></div>' +
      '<div class="copy-field"><small>TP3 (runner)</small><b class="mono" style="color:var(--green-2)">' + pf2(p.tp3) + '</b></div></div>' +
      '<div style="font-size:10px;color:var(--gold-2);margin-bottom:6px">🕐 Best time: ' + esc(p.best_time || '') + '</div>' +
      '<div style="font-size:11px;color:var(--txt-2);margin-bottom:8px;line-height:1.5">' + esc(p.advice || '') + '</div>' +
      '<button class="btn gold" style="width:100%;font-size:12px;padding:8px" onclick="copyCard(\'' + esc(p.symbol) + '\')">📋 Copy Trade</button>' +
      '</div>';
  }).join('');
}

function renderDrawdown(d) {
  var box = $('drawdownBox'), txt = $('drawdownText'), btn = $('drawdownResetBtn');
  if (!txt) return;
  var dd = d.drawdown_pct || 0, lim = d.limit_pct || 10, halted = d.halted;
  var col = halted ? 'var(--red-2)' : dd > lim * 0.7 ? 'var(--gold-2)' : 'var(--green-2)';
  txt.innerHTML = 'drawdown <b style="color:' + col + '">' + dd + '%</b> / ' + lim + '% &middot; peak $' +
    (d.peak_balance || 0).toLocaleString() + (halted ? ' <b style="color:var(--red-2)">&#9888; AUTO-TRADE HALTED</b>' : '');
  if (box) box.style.borderColor = halted ? 'var(--red-2)' : 'var(--line)';
  if (btn) btn.style.display = halted ? '' : 'none';
}

function renderFundamentals(d) {
  var body = $('fundBody'), pill = $('fundPill');
  if (!body) return;
  var fng = d.fear_greed, oi = d.open_interest || {}, ls = d.long_short || {}, age = d.age_sec;
  var html = '';
  if (fng && fng.value != null) {
    var col = fng.value >= 60 ? 'var(--green-2)' : fng.value >= 40 ? 'var(--gold-2)' : 'var(--red-2)';
    html += '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">' +
      '<span class="muted">Crypto Fear & Greed</span>' +
      '<b style="color:' + col + ';font-size:15px">' + fng.value + ' \u00b7 ' + esc(fng.class || '') + '</b></div>';
    if (pill) { pill.querySelector('.dot').className = 'dot green'; var sp = pill.querySelector('span:last-child'); if (sp) sp.textContent = (fng.value + ' ' + (fng.class || '')); }
  } else {
    html += '<div class="muted" style="margin-bottom:6px">Fear & Greed: not loaded yet</div>';
  }
  var syms = Object.keys(Object.assign({}, oi, ls));
  if (syms.length) {
    html += '<table style="width:100%;font-size:10px;margin-top:4px"><thead><tr><th style="text-align:left">Coin</th><th>Open Interest</th><th>Long/Short</th></tr></thead><tbody>';
    syms.forEach(function (sym) {
      html += '<tr><td><b>' + esc(sym) + '</b></td>' +
        '<td class="mono" style="text-align:center">' + (oi[sym] != null ? oi[sym].toLocaleString(undefined, { maximumFractionDigits: 0 }) : '\u2014') + '</td>' +
        '<td class="mono" style="text-align:center">' + (ls[sym] != null ? ls[sym] : '\u2014') + '</td></tr>';
    });
    html += '</tbody></table>';
  } else if (fng) {
    html += '<div class="muted" style="font-size:10px">Binance OI/long-short: loading (populates on Render)</div>';
  }
  if (age != null) html += '<div class="muted" style="font-size:9px;margin-top:4px">Refreshed ' + age + 's ago</div>';
  body.innerHTML = html || '<div class="muted">No data yet</div>';
}

function renderStrengthMeter(str) {
  var box = $('strMeter');
  if (!box || !str || !str.currencies) return;
  box.innerHTML = Object.entries(str.currencies).sort(function (a, b) { return b[1].score - a[1].score; }).map(function (e) {
    var col = e[1].score >= 65 ? '#34D399' : e[1].score >= 50 ? '#F7D774' : '#F24B5A';
    return '<div class="str-bar-container"><span class="cur">' + esc(e[0]) + '</span><div class="str-bar-bg"><div class="str-bar-fill" style="width:' + e[1].score + '%;background:' + col + '">' + e[1].score + '</div></div></div>';
  }).join('');
}

function renderNewsFeed(nw) {
  var box = $('newsFeed');
  if (!box || !nw || !nw.news) return;
  box.innerHTML = nw.news.slice(0, 8).map(function (n) {
    var link = n.link || '#';
    return '<div class="news-item"><a href="' + esc(link) + '" target="_blank" style="color:var(--txt);text-decoration:none">' + esc(n.title) + '</a><br><span class="src">' + esc(n.source) + '</span></div>';
  }).join('');
}

function renderEconCalendar(ec) {
  var box = $('econCalendar');
  if (!box || !ec || !ec.events) return;
  if (!ec.events.length) { box.innerHTML = '<div class="muted" style="padding:8px">No events in next 48h (weekend — calendar repopulates Monday)</div>'; return; }
  box.innerHTML = ec.events.slice(0, 10).map(function (e) {
    var ic = e.impact === 'High' ? '<span style="color:var(--red-2);font-weight:800">●</span> ' : e.impact === 'Medium' ? '<span style="color:var(--amber);font-weight:800">●</span> ' : '<span style="color:var(--txt-3)">●</span> ';
    var tm = e.in < 60 ? e.in + 'm' : Math.round(e.in / 60) + 'h';
    return '<div class="econ-item"><div>' + ic + '<b>' + esc(e.country) + '</b> ' + esc(e.title) + '<span style="color:var(--txt-3);font-size:10px"> (' + esc(e.impact) + ')</span></div><div class="econ-time">' + tm + '</div></div>';
  }).join('');
}

/* ---- History / Equity ---- */
function renderEquity(d) {
  var box = $('equityChart'), meta = $('equityMeta'), pill = $('dbPill'), st = $('dbState');
  if (!box) return;
  if (pill && st) { st.textContent = d.persisted ? 'Saved' : 'Mem'; pill.querySelector('.dot').className = d.persisted ? 'dot green' : 'dot amber'; }
  var pts = d.equity_curve || [];
  if (!pts.length) { box.innerHTML = '<span class="muted" style="width:100%;text-align:center">No trades</span>'; return; }
  var vals = [d.baseline].concat(pts.map(function (p) { return p.equity; }));
  var mn = Math.min.apply(null, vals), mx = Math.max.apply(null, vals), rng = (mx - mn) || 1;
  box.innerHTML = pts.map(function (p) {
    var h = 12 + ((p.equity - mn) / rng) * 76;
    var col = p.pnl >= 0 ? '#34D399' : '#F24B5A';
    return '<div title="' + esc(p.symbol) + '" style="flex:1;min-width:4px;height:' + h + '%;background:' + col + ';border-radius:3px 3px 0 0;opacity:.8"></div>';
  }).join('');
  var last = pts[pts.length - 1];
  if (meta) meta.innerHTML = 'Equity <b class="mono" style="color:' + (last.equity >= d.baseline ? 'var(--green-2)' : 'var(--red-2)') + '">$' + last.equity.toLocaleString() + '</b>';
}

function renderHistory(d) {
  var body = $('historyBody');
  if (!body) return;
  var h = d.history || [];
  if (!h.length) { body.innerHTML = '<tr><td colspan="5" class="muted" style="padding:8px;text-align:center">No history</td></tr>'; return; }
  body.innerHTML = h.slice(0, 10).map(function (t) {
    var tag = t.direction === 'BUY' ? 'buy' : 'sell';
    var pnlCol = t.pnl > 0 ? 'var(--green-2)' : t.pnl < 0 ? 'var(--red-2)' : 'var(--txt)';
    return '<tr><td><b>' + esc(t.symbol) + '</b></td><td><span class="tag ' + tag + '" style="font-size:9px">' + esc(t.direction) + '</span></td>' +
      '<td class="mono" style="color:' + pnlCol + '">' + (t.pnl >= 0 ? '+' : '') + t.pnl + '</td>' +
      '<td>' + (t.mode === 'live' ? '<span class="tag sell" style="font-size:8px">LIVE</span>' : '<span class="tag neutral" style="font-size:8px">demo</span>') + '</td>' +
      '<td class="muted">' + String(t.closed || '').slice(11, 19) + '</td></tr>';
  }).join('');
}

/* ---- Analytics / Leaderboard / Accounts ---- */
function renderAnalytics(d) {
  var sc = $('strategyCards'), pb = $('pairPerfBody'), pill = $('analyticsPill');
  if (pill) { pill.querySelector('.dot').className = 'dot green'; var sp = pill.querySelector('span:last-child'); if (sp) sp.textContent = (d.total_trades || 0) + ' trades'; }
  if (!sc) return;
  var st = d.strategy || {};
  var types = [['auto', 'Auto Signals', 'var(--gold)'], ['scalp', 'Scalping', 'var(--green-2)'], ['manual', 'Manual', 'var(--blue-2)']];
  sc.innerHTML = types.map(function (t) {
    var s = st[t[0]] || {};
    var col = (s.net_pnl || 0) >= 0 ? 'var(--green-2)' : 'var(--red-2)';
    return '<div style="background:var(--bg-1);border-radius:8px;padding:10px;border:1px solid var(--line)"><div style="font-size:11px;color:' + t[2] + ';font-weight:700">' + t[1] + '</div>' +
      '<div class="mono" style="font-size:18px;font-weight:800;color:' + col + '">' + ((s.net_pnl || 0) >= 0 ? '+' : '') + '$' + (s.net_pnl || 0) + '</div>' +
      '<div style="font-size:10px;color:var(--txt-3)">' + (s.trades || 0) + ' trades | ' + (s.win_rate || 0) + '% WR</div></div>';
  }).join('');
  var pairs = d.pairs || [];
  if (pb) {
    if (!pairs.length) { pb.innerHTML = '<tr><td colspan="6" class="muted" style="padding:6px;text-align:center">No trades yet</td></tr>'; }
    else {
      pb.innerHTML = pairs.slice(0, 10).map(function (p) {
        var c = (p.net_pnl || 0) >= 0 ? 'var(--green-2)' : 'var(--red-2)';
        return '<tr><td><b>' + esc(p.symbol) + '</b></td><td class="mono">' + p.trades + '</td><td class="mono" style="color:var(--green-2)">' + p.wins + '</td>' +
          '<td class="mono" style="color:var(--red-2)">' + p.losses + '</td><td class="mono">' + p.win_rate + '%</td>' +
          '<td class="mono" style="color:' + c + '">' + ((p.net_pnl || 0) >= 0 ? '+' : '') + '$' + p.net_pnl + '</td></tr>';
      }).join('');
    }
  }
}

function renderLeaderboard(d) {
  var body = $('leaderboardBody');
  if (!body) return;
  var lb = d.leaderboard || [];
  if (!lb.length) { body.innerHTML = '<tr><td colspan="6" class="muted" style="padding:6px;text-align:center">Be the first to trade!</td></tr>'; return; }
  body.innerHTML = lb.slice(0, 10).map(function (t, i) {
    var c = (t.net_pnl || 0) >= 0 ? 'var(--green-2)' : 'var(--red-2)';
    var medal = i === 0 ? '🥇' : i === 1 ? '🥈' : i === 2 ? '🥉' : '' + (i + 1);
    var tierCol = t.tier === 'elite' ? 'var(--gold-2)' : t.tier === 'pro' ? 'var(--green-2)' : 'var(--txt-3)';
    return '<tr><td style="font-weight:800">' + medal + '</td><td><b>' + esc(t.username) + '</b></td>' +
      '<td><span style="color:' + tierCol + ';font-size:10px">' + esc((t.tier || 'free').toUpperCase()) + '</span></td>' +
      '<td class="mono">' + t.trades + '</td><td class="mono">' + t.win_rate + '%</td>' +
      '<td class="mono" style="color:' + c + '">' + ((t.net_pnl || 0) >= 0 ? '+' : '') + '$' + t.net_pnl + '</td></tr>';
  }).join('');
}

function renderAccounts(d) {
  var body = $('acctBody'), pill = $('acctPill');
  if (pill) { pill.querySelector('.dot').className = 'dot green'; var sp = pill.querySelector('span:last-child'); if (sp) sp.textContent = (d.count || 0) + ' users'; }
  if (!body) return;
  if (!d.subscribers || !d.subscribers.length) { body.innerHTML = '<tr><td colspan="4" class="muted" style="padding:6px;text-align:center">No registered users (owner only view)</td></tr>'; return; }
  body.innerHTML = d.subscribers.map(function (u) {
    var tierCol = u.tier === 'elite' ? 'var(--gold-2)' : u.tier === 'pro' ? 'var(--green-2)' : 'var(--txt-3)';
    var st = String(u.status || 'active').toLowerCase();
    var statusCell;
    if (st === 'pending') {
      statusCell = '<td style="font-size:10px;white-space:nowrap">' +
        '<button class="btn" style="background:var(--green-2);color:#06231a;font-size:9px;padding:3px 7px;margin-right:3px" onclick="approveUser(\'' + esc(u.id) + '\')">✓ Approve</button>' +
        '<button class="btn" style="background:var(--red-2);color:#fff;font-size:9px;padding:3px 7px" onclick="rejectUser(\'' + esc(u.id) + '\')">✗ Reject</button></td>';
    } else if (st === 'rejected') {
      statusCell = '<td style="font-size:10px;color:var(--red-2)">✗ Rejected</td>';
    } else {
      statusCell = '<td style="font-size:10px;color:var(--green-2)">✓ Approved</td>';
    }
    return '<tr><td><b>' + esc(u.username) + '</b></td><td style="font-size:10px">' + esc(u.email || '—') + '</td>' +
      '<td><span style="color:' + tierCol + ';font-size:10px">' + esc((u.tier || 'free').toUpperCase()) + '</span></td>' +
      statusCell + '</tr>';
  }).join('');
}

/* Admin approve/reject a pending registration (owner-only endpoints) */
window.approveUser = function (id) {
  fetch('/api/auth/approve/' + encodeURIComponent(id), { method: 'POST' })
    .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
    .then(function (x) { toast(x.ok && x.j.ok ? '✓ User approved — they can now log in' : '✗ ' + ((x.j && (x.j.detail || x.j.error)) || 'failed')); guarded('analytics', pollAnalytics); })
    .catch(function () { toast('✗ Approval request failed'); });
};
window.rejectUser = function (id) {
  fetch('/api/auth/reject/' + encodeURIComponent(id), { method: 'POST' })
    .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
    .then(function (x) { toast(x.ok && x.j.ok ? '✓ User rejected' : '✗ ' + ((x.j && (x.j.detail || x.j.error)) || 'failed')); guarded('analytics', pollAnalytics); })
    .catch(function () { toast('✗ Reject request failed'); });
};

function renderBroadcast(d) {
  if (!d || !d.subscribers) return;
  var card = $('broadcastCard');
  if (card) card.style.display = 'block';
  setText('bcSubs', (d.count || 0) + ' subscribers');
  var stats = $('bcStats');
  if (stats && d.by_tier) {
    stats.innerHTML = 'Free: <b>' + (d.by_tier.free || 0) + '</b> | Pro: <b>' + (d.by_tier.pro || 0) + '</b> | Elite: <b>' + (d.by_tier.elite || 0) + '</b> | Email: <b>' + (d.email_configured ? 'Ready' : 'Off') + '</b>';
  }
}

/* ---- Pulse renders ---- */
function renderPulsePnL(st) {
  if (!st || !st.stats) return;
  var s = st.stats;
  var mode = (st.settings && st.settings.mode) || 'demo';
  var acc = (st.account && st.account[mode]) || { balance: 10000 };
  setText('pEquity', '$' + fmt(acc.equity || acc.balance || 10000));
  setText('pBalance', '$' + fmt(acc.balance || 10000));
  var pnl = s.net_pnl || 0;
  var pEl = $('pFloating');
  if (pEl) { pEl.textContent = (pnl >= 0 ? '+' : '-') + '$' + fmt(Math.abs(pnl)); pEl.style.color = pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)'; }
  setText('pWinRate', (s.win_rate || 0) + '%');
  var wr = $('pWinRate'); if (wr) wr.style.color = (s.win_rate || 0) >= 50 ? 'var(--green-2)' : 'var(--red-2)';
  var pf = s.gross_profit && s.gross_loss < 0 ? (s.gross_profit / Math.abs(s.gross_loss)).toFixed(2) : '—';
  setText('pProfitFactor', pf);
  var pfEl = $('pProfitFactor'); if (pfEl) pfEl.style.color = pf !== '—' && parseFloat(pf) >= 1.5 ? 'var(--green-2)' : 'var(--gold-2)';
}

function renderPulseRisk(st) {
  if (!st) return;
  var open = st.open_trades || [];
  var exposure = open.reduce(function (sum, t) { return sum + Math.abs(t.pnl || 0); }, 0);
  var bal = (st.account && st.account[((st.settings || {}).mode || 'demo')] || {}).balance || 10000;
  var maxRisk = bal * 0.05;
  var usedPct = Math.min(100, exposure / maxRisk * 100);
  setText('riskExposure', '$' + fmt(exposure));
  setText('riskMax', '$' + fmt(maxRisk));
  var bar = $('riskBar'); if (bar) bar.style.width = usedPct + '%';
  var rs = $('riskStatus2');
  if (rs) {
    if (usedPct > 80) { rs.innerHTML = '<b style="color:var(--red-2)">CRITICAL</b> — Near daily loss limit'; if (bar) bar.style.background = 'var(--red)'; }
    else if (usedPct > 50) { rs.innerHTML = '<b style="color:var(--amber)">CAUTION</b> — Elevated risk'; if (bar) bar.style.background = 'var(--amber)'; }
    else { rs.innerHTML = '<b style="color:var(--green-2)">SAFE</b> — Normal trading conditions'; if (bar) bar.style.background = 'var(--grad-gold)'; }
  }
}

function renderPulseCorr(st) {
  var box = $('corrMatrix');
  if (!box || !st) return;
  var open = st.open_trades || [];
  if (!open.length) { box.innerHTML = '<div class="muted" style="padding:10px;text-align:center;width:100%">No open positions to correlate</div>'; return; }
  var pairs = open.map(function (t) { return t.symbol; });
  var corr = {
    'EUR/USD': { 'GBP/USD': 0.8, 'USD/JPY': -0.5, 'XAU/USD': 0.3 },
    'GBP/USD': { 'EUR/USD': 0.8, 'USD/JPY': -0.4 },
    'USD/JPY': { 'EUR/USD': -0.5, 'GBP/USD': -0.4 },
    'XAU/USD': { 'EUR/USD': 0.3 }
  };
  var cells = '';
  for (var i = 0; i < pairs.length; i++) {
    for (var j = i + 1; j < pairs.length; j++) {
      var c = (corr[pairs[i]] && corr[pairs[i]][pairs[j]] !== undefined) ? corr[pairs[i]][pairs[j]] : 0;
      var col = c > 0.7 ? '#2a141840' : c < -0.7 ? '#0e2a2040' : '#1a233350';
      var txt = c > 0.7 ? 'HIGH' : c < -0.7 ? 'INV' : 'LOW';
      cells += '<div class="corr-cell" style="background:' + col + ';color:' + (c > 0.7 ? 'var(--red-2)' : c < -0.7 ? 'var(--green-2)' : 'var(--txt-3)') + '">' + esc(pairs[i].slice(0, 3)) + '/' + esc(pairs[j].slice(0, 3)) + '<br>' + txt + '</div>';
    }
  }
  box.innerHTML = cells || '<div class="muted" style="width:100%;text-align:center">Only 1 position</div>';
}

function renderPulseHealth(ba, st) {
  if (!ba || !ba.connected) { setText('healthMargin', 'N/A'); setText('healthFree', 'N/A'); setText('healthLeverage', 'N/A'); return; }
  var bal = ba.balance || 0, eq = ba.equity || bal, margin = ba.margin_used || 0;
  var free = bal - margin;
  var ml = margin > 0 ? (eq / margin * 100) : 100;
  var hm = $('healthMargin'); if (hm) { hm.textContent = Math.round(ml) + '%'; hm.style.color = ml >= 200 ? 'var(--green-2)' : ml >= 100 ? 'var(--amber)' : 'var(--red-2)'; }
  setText('healthFree', '$' + fmt(free));
  var hl = $('healthLeverage'); if (hl) hl.textContent = bal > 0 ? '1:' + Math.round(margin / bal * 100) : '1:0';
  if (st && st.stats) setText('healthPositions', String(st.stats.open_trades || 0));
}

function renderPulseSessions(d) {
  if (!d || !d.sessions) return;
  var box = $('pulseSessions'), bar = $('pulseSessionBar'), overlap = $('pulseOverlap');
  var sessions = d.sessions;
  function fmtH(h) { var hh = Math.floor(h); return (hh < 10 ? '0' : '') + hh + ':00'; }
  function winLabel(name) { return name + ' ' + (name === 'Sydney' ? '22:00–07:00' : name === 'Tokyo' ? '00:00–09:00' : name === 'London' ? '08:00–17:00' : '13:00–22:00'); }
  if (box) box.innerHTML = '<div class="sess">' + sessions.map(function (s) {
    return '<div class="' + (s.is_open ? 's on' : 's') + '">' +
      '<small>' + esc(s.name) + '</small>' +
      '<b>' + (s.is_open ? 'OPEN' : 'CLOSED') + '</b>' +
      '<span style="font-size:8px;color:var(--txt-3);display:block;margin-top:1px">' + fmtH(s.open_utc) + '–' + fmtH(s.close_utc) + ' Accra</span>' +
      '</div>';
  }).join('') + '</div>';
  if (bar) bar.innerHTML = sessions.map(function (s) {
    return '<div class="session-block ' + (s.is_open ? 'open' : 'closed') + '" title="' + winLabel(s.name) + ' Accra">' + esc(s.name[0]) + '</div>';
  }).join('');
  var openCount = sessions.filter(function (s) { return s.is_open; }).length;
  var openNames = sessions.filter(function (s) { return s.is_open; }).map(function (s) { return s.name; }).join(' + ');
  if (overlap) {
    if (openCount >= 2) overlap.innerHTML = '<span style="color:var(--gold-2)">⚡ OVERLAP: ' + esc(openNames) + ' = HIGH LIQUIDITY (best time to trade)</span>';
    else if (openCount >= 1) overlap.innerHTML = '<span style="color:var(--green-2)">' + openCount + ' session open: ' + esc(openNames) + '</span>';
    else overlap.innerHTML = '<span style="color:var(--red-2)">No sessions open — Low liquidity (Crypto still LIVE 24/7)</span>';
  }
}

function renderPulseEcon(ec) {
  if (!ec || !ec.events) return;
  var events = ec.events;
  setText('econCount', events.length + ' upcoming');
  var list = $('econList');
    if (!events.length) {
      if (list) list.innerHTML = '<div class="muted" style="padding:8px;text-align:center">No high-impact events in next 48h — forex markets closed (weekend). Calendar repopulates Monday.</div>';
      setText('nextEventName', 'Markets closed — no events until Monday');
      setText('countdownTimer', '— — —');
      return;
    }
  var hi = events.find(function (e) { return e.impact === 'High'; }) || events[0];
  nextEventData = hi;
  setText('nextEventName', hi.country + ' ' + hi.title);
  setText('nextEventDetail', 'Impact: ' + hi.impact + ' | In ' + (hi.in < 60 ? hi.in + 'm' : Math.round(hi.in / 60) + 'h'));
  if (list) list.innerHTML = events.slice(0, 10).map(function (e) {
    var ic = e.impact === 'High' ? '<span style="color:var(--red-2)">●</span> ' : e.impact === 'Medium' ? '<span style="color:var(--amber)">●</span> ' : '<span style="color:var(--txt-3)">●</span> ';
    var tm = e.in < 60 ? e.in + 'm' : Math.round(e.in / 60) + 'h';
    return '<div class="econ-item"><div>' + ic + '<b>' + esc(e.country) + '</b> ' + esc(e.title) + '</div><div class="econ-time">' + tm + '</div></div>';
  }).join('');
}

function renderPulseNews(nw) {
  var box = $('pulseNewsFeed');
  if (!box || !nw || !nw.news) return;
  var filter = $('newsFilter');
  var f = filter ? filter.value : 'all';
  var news = nw.news;
  var filtered = news.filter(function (n) {
    if (f === 'all') return true;
    if (f === 'crypto') return /bitcoin|crypto|eth/i.test(n.title);
    return n.title.toLowerCase().indexOf(f.toLowerCase()) >= 0 || (n.source || '').toLowerCase().indexOf(f.toLowerCase()) >= 0;
  });
  if (!filtered.length) { box.innerHTML = '<div class="muted" style="padding:8px;text-align:center">No news for this filter</div>'; return; }
  box.innerHTML = filtered.slice(0, 12).map(function (n) {
    var title = n.title || '';
    var sentiment = 'neutral';
    if (/\b(surge|rally|jump|bull|high|gain|up|rises?|positive|rally|soar|boom|optim)/i.test(title)) sentiment = 'bullish';
    else if (/\b(crash|fall|drop|bear|low|loss|down|decline|negative|fear|slump|plunge|tumble|panic|sell-off)/i.test(title)) sentiment = 'bearish';
    var link = n.link || '#';
    return '<div class="news-item"><a href="' + esc(link) + '" target="_blank" style="color:var(--txt);text-decoration:none">' + esc(title) + '</a>' +
      '<span class="news-sentiment ' + sentiment + '">' + sentiment.toUpperCase() + '</span><br><span class="src">' + esc(n.source) + '</span></div>';
  }).join('');
}

/* ---- Tier / Subscription ---- */
async function pollTier() {
  try {
    var d = await safeJson('/api/auth/status');
    if (!d) return;
    var pill = $('tierPill'), lbl = $('tierLabel'), info = $('tierInfo'), ps = $('payStatus');
    if (d.authenticated && d.user) {
      var t = d.user.tier || 'free';
      var names = { free: 'Starter (Free)', pro: 'Pro Trader', elite: 'Elite' };
      setText('tierLabel', names[t] || 'Free');
      if (pill) pill.querySelector('.dot').className = t === 'free' ? 'dot gray' : t === 'pro' ? 'dot green' : 'dot gold';
      if (info) info.innerHTML = 'Logged in as <b>' + esc(d.user.username) + '</b> — Plan: <b>' + esc(names[t] || t) + '</b>' + (t === 'free' ? ' — <a href="#" onclick="updateEmail();return false" style="color:var(--blue-2)">set email for admin Elite</a>' : '');
      if (ps) ps.innerHTML = d.paystack_configured === false ? '(Paystack not connected yet — contact owner)' : '';
    } else {
      setText('tierLabel', 'Free');
      if (pill) pill.querySelector('.dot').className = 'dot gray';
      if (info) info.innerHTML = 'Register to unlock alerts, backtesting and more.';
    }
  } catch (e) { }
}

/* ============================================================
 * POLL FUNCTIONS — each fetches its data and renders to ALL tabs
 * ============================================================ */

async function pollCore() {
  var results = await Promise.allSettled([
    fetch('/api/signals?quality=' + qualityMode).then(function (r) { return r.json(); }),
    fetch('/api/stats').then(function (r) { return r.json(); }),
    fetch('/api/alarms').then(function (r) { return r.json(); })
  ]);
  var sig = results[0].value, st = results[1].value, al = results[2].value;
  if (sig && sig.signals) {
    cache.signals = sig.signals || [];
    lastSigs = cache.signals;
    /* ONLY re-render signal-driven UI when data actually changed (prevents flicker) */
    var hash = JSON.stringify(cache.signals);
    if (hash !== prevSignalHash) {
      prevSignalHash = hash;
      renderCopyCards(sig);
      renderStrong(sig);
      renderMarketPulse(cache.signals);
      renderRiskDash(cache.signals);
      renderMainOverview(cache.signals);
      renderBestPro(cache.signals);
    }
    renderTopBarMarket(sig.server);
    updateScanStatus(sig);
    maybeRingBell(sig);
  }
  /* ONLY re-render stats-driven UI when data actually changed (prevents flicker) */
  if (st) {
    cache.stats = st;
    var stHash = JSON.stringify({ s: st.stats, ot: (st.open_trades || []).map(function (t) { return t.id + t.symbol + t.direction; }), mode: (st.settings || {}).mode });
    if (stHash !== prevStatsHash) {
      prevStatsHash = stHash;
      renderStats(st);
      renderPulsePnL(st);
      renderPulseRisk(st);
      renderPulseCorr(st);
    }
  }
  if (al) { renderAlarms(al.alarms || []); updateBellPanel(al.alarms || []); }
}

async function pollScalps() {
  try {
    var d = await safeJson('/api/scalps');
    if (!d) return;
    var hash = JSON.stringify(d.scalps || []);
    if (hash === prevScalpHash) return;
    prevScalpHash = hash;
    cache.scalps = d.scalps || [];
    lastScalps = cache.scalps;
    renderScalpGrid(d);
    renderScalpCards2(d);
    renderScalpAdv(d);
    renderMainScalps(d);
  } catch (e) { console.warn('scalps:', e); }
}

async function pollSpot() {
  try {
    var d = await safeJson('/api/spot-advisor');
    if (!d) return;
    var hash = JSON.stringify(d.analyses || []);
    if (hash === prevSpotHash) return;
    prevSpotHash = hash;
    cache.spot = d.analyses || [];
    lastSpot = cache.spot;
    renderSpotBody(d);
    renderSpotTable(d);
    renderBestTrades(d);
    renderMainSpot(d);
    renderFtmoSpot(d);
  } catch (e) { console.warn('spot:', e); }
}

async function pollHistory() {
  try {
    var d = await safeJson('/api/history');
    if (!d) return;
    var h = JSON.stringify({ ec: (d.equity_curve || []).map(function (p) { return p.equity; }), hist: (d.history || []).map(function (t) { return t.id + t.pnl; }) });
    if (h === prevHistHash) return;
    prevHistHash = h;
    renderEquity(d);
    renderHistory(d);
  } catch (e) { console.warn('history:', e); }
}

async function pollRisk() {
  try {
    var r = await safeJson('/api/risk/status');
    if (!r) return;
    var el = $('riskStatus');
    if (el) {
      if (r.is_halted) { el.textContent = 'HALTED'; el.style.color = 'var(--red-2)'; }
      else { el.textContent = 'SAFE'; el.style.color = 'var(--green-2)'; }
    }
    setText('consecLoss', (r.consecutive_losses || 0) + ' losses');
  } catch (e) { }
}

/* Helper: only re-render if data changed */
function hashGuard(key, data, renderFn) {
  if (!data) return;
  var h = JSON.stringify(data);
  if (h === prevAuxHash[key]) return;
  prevAuxHash[key] = h;
  renderFn(data);
}

async function pollAux() {
  var results = await Promise.allSettled([
    fetch('/api/ml/status').then(function (r) { return r.json(); }),
    fetch('/api/broker/status').then(function (r) { return r.json(); }),
    fetch('/api/broker/account').then(function (r) { return r.json(); }),
    fetch('/api/broker/trades').then(function (r) { return r.json(); }),
    fetch('/api/notifications/log').then(function (r) { return r.json(); }),
    fetch('/api/currency-strength').then(function (r) { return r.json(); }),
    fetch('/api/news').then(function (r) { return r.json(); }),
    fetch('/api/economic/upcoming').then(function (r) { return r.json(); }),
    fetch('/api/market-status').then(function (r) { return r.json(); }),
    fetch('/api/fundamentals').then(function (r) { return r.json(); }),
    fetch('/api/drawdown/status').then(function (r) { return r.json(); }),
    fetch('/api/trading-advisor').then(function (r) { return r.json(); }),
    fetch('/api/proven-pairs').then(function (r) { return r.json(); }),
    fetch('/api/propfirm-signals').then(function (r) { return r.json(); })
  ]);
  var ml = results[0].value, bs = results[1].value, ba = results[2].value, bt = results[3].value;
  var nl = results[4].value, str = results[5].value, nw = results[6].value, ec = results[7].value, ms = results[8].value;
  var fund = results[9].value;
  var dd = results[10].value;
  var advisor = results[11].value;
  var proven = results[12].value;
  var propfirm = results[13].value;
  if (ml) hashGuard('ml', ml, renderML);
  if (bs) hashGuard('broker', bs, renderBroker);
  if (ba) hashGuard('brokerAcct', ba, function (a) { renderBrokerAccount(a); if (cache.stats) renderPulseHealth(a, cache.stats); });
  if (bt) hashGuard('brokerTrades', bt, renderBrokerTrades);
  if (nl) hashGuard('notif', nl, renderNotifLog);
  if (str) hashGuard('strength', str, renderStrengthMeter);
  if (nw) { cache.news = nw; hashGuard('news', nw, function (n) { renderNewsFeed(n); renderPulseNews(n); }); }
  if (ec) hashGuard('econ', ec, function (e) { renderEconCalendar(e); renderPulseEcon(e); });
  if (ms) hashGuard('sessions', ms, renderPulseSessions);
  if (fund) hashGuard('fund', fund, renderFundamentals);
  if (dd) renderDrawdown(dd);
  if (advisor) { renderAdvisor(advisor); if (advisor.news && advisor.news.length >= 2) { window._newsAdvisory = '⚠ ' + advisor.news.length + ' high-impact events coming'; } else { window._newsAdvisory = window._newsAdvisory || ''; } }
  if (proven) renderProvenPairs(proven);
  if (propfirm) renderPropFirm(propfirm);
}

async function pollAnalytics() {
  var results = await Promise.allSettled([
    fetch('/api/analytics/strategy').then(function (r) { return r.json(); }),
    fetch('/api/analytics/leaderboard').then(function (r) { return r.json(); }),
    fetch('/api/broadcast/subscribers').then(function (r) { return r.json(); })
  ]);
  var strat = results[0].value, lb = results[1].value, subs = results[2].value;
  var h = JSON.stringify([strat, lb, subs]);
  if (h === prevAnalyticsHash) { pollTier(); return; }
  prevAnalyticsHash = h;
  if (strat) renderAnalytics(strat);
  if (lb) renderLeaderboard(lb);
  if (subs) { renderAccounts(subs); renderBroadcast(subs); }
  pollTier();
}

/* ============================================================
 * v116 LIVE GUARD — loss circuit breaker, STOP banners, risk-first
 * position sizer, and the Live Edge Monitor (real signal outcomes).
 * ============================================================ */
window.logManual = async function (symbol, direction, result) {
  try {
    var r = await fetch('/api/manual-trade', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: symbol, direction: direction, result: result }) });
    var d = await r.json();
    var st = d && d.status ? d.status : null;
    if (!st) { toast('Log failed'); return; }
    toast(result === 'win' ? ('✅ ' + symbol + ' win logged') : ('❌ ' + symbol + ' loss logged' + (st.locked_day ? ' — DAILY LIMIT HIT — STOP TRADING TODAY' : '')));
    renderGuardBanner(st);
    pollLiveGuard();
  } catch (e) { toast('Log failed'); }
};

function renderGuardBanner(st) {
  if (!st) return;
  var html;
  if (!st.enabled) {
    html = '<div style="padding:8px 12px;border-radius:8px;background:var(--bg-1);border:1px solid var(--line);font-size:11px;color:var(--txt-3)">🛡 Live Guard is OFF — switch it on in Tools → Live Guard (recommended whenever real money is involved)</div>';
  } else if (st.locked_week) {
    html = '<div style="padding:14px;border-radius:10px;background:#3a1518;border:2px solid var(--red-2);text-align:center">' +
      '<div style="font-size:16px;font-weight:900;color:#ff7a8a">🛑 WEEKLY LOSS LIMIT HIT (' + st.weekly_losses + '/' + st.weekly_limit + ')</div>' +
      '<div style="font-size:12px;color:#ff7a8a;margin-top:4px">STOP TRADING FOR THIS WEEK. Close the platform, review your trades, resume next week fresh.</div></div>';
  } else if (st.locked_day) {
    html = '<div style="padding:14px;border-radius:10px;background:#3a1518;border:2px solid var(--red-2);text-align:center">' +
      '<div style="font-size:16px;font-weight:900;color:#ff7a8a">🛑 DAILY LOSS LIMIT HIT (' + st.daily_losses + '/' + st.daily_limit + ')</div>' +
      '<div style="font-size:12px;color:#ff7a8a;margin-top:4px">STOP TRADING TODAY. Revenge trading is how accounts die. Come back tomorrow.</div></div>';
  } else {
    var left = st.daily_limit - st.daily_losses;
    html = '<div style="padding:7px 12px;border-radius:8px;background:var(--bg-1);border:1px solid var(--gold);font-size:11px;color:var(--gold-2);font-weight:700">🛡 LIVE GUARD — today ' + st.daily_losses + '/' + st.daily_limit + ' losses · this week ' + st.weekly_losses + '/' + st.weekly_limit + (left === 1 ? ' · ⚠ ONE loss left today, then STOP' : '') + ' — only copy 🟢 SAFE verdicts · ⭐ pairs = LIMIT order, never market</div>';
  }
  ['guardBanner', 'focusGuard'].forEach(function (id) { var el = $(id); if (el) el.innerHTML = html; });
}

function renderGuardPanel(g) {
  var box = $('liveGuardBody'); if (!box || !g) return;
  var st = g.status || {};
  var lim = g.limits || {};
  if (!$('lgBalance')) {
    box.innerHTML =
      '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px">' +
      '<button class="btn" id="lgToggle" style="font-size:11px">🛡 Guard ON</button>' +
      '<span id="lgCounters" style="font-size:11px"></span>' +
      '<span style="flex:1"></span>' +
      '<button class="btn" id="lgResetBtn" style="font-size:10px" title="Clear the manual trade log">Clear log</button></div>' +
      '<div style="font-size:10px;color:var(--txt-3);margin-bottom:10px;line-height:1.7">Rules for real-money copying:&nbsp; <b style="color:var(--green-2)">1.</b> Only copy 🟢 verdicts — and check the 🧪 evidence line (no pair has a proven after-cost edge yet — smallest size only) &nbsp;·&nbsp; <b style="color:var(--green-2)">2.</b> ⭐ pairs = place a LIMIT order at the pullback price — never market entry &nbsp;·&nbsp; <b style="color:var(--green-2)">3.</b> Risk max ' + (lim.risk_pct_per_trade || 1) + '% per trade (sizer below) &nbsp;·&nbsp; <b style="color:var(--green-2)">4.</b> After ' + (lim.daily_loss_limit || 2) + ' losses in a day → STOP &nbsp;·&nbsp; <b style="color:var(--green-2)">5.</b> Never trade your own idea — no 🟢 signal = NO trade.</div>' +
      '<div class="h" style="margin:4px 0 6px"><h3 style="font-size:12px">📐 Risk-First Position Sizer</h3></div>' +
      '<div style="display:grid;grid-template-columns:repeat(5,1fr);gap:5px">' +
      '<input class="calc-input" id="lgBalance" type="number" placeholder="Balance $" value="500">' +
      '<input class="calc-input" id="lgRisk" type="number" step="0.1" placeholder="Risk %" value="1">' +
      '<select class="calc-input" id="lgSym"><option>GBP/USD</option><option>USD/JPY</option><option>USD/CHF</option><option>AUD/USD</option><option>USD/CAD</option><option>XAU/USD</option><option>XAG/USD</option><option>BTC/USD</option></select>' +
      '<input class="calc-input" id="lgEntry" type="number" step="0.00001" placeholder="Entry">' +
      '<input class="calc-input" id="lgSl" type="number" step="0.00001" placeholder="SL"></div>' +
      '<button class="btn gold" id="lgSizeBtn" style="width:100%;margin-top:6px;font-size:11px">Calculate safe position size</button>' +
      '<div id="lgSizeOut" style="margin-top:8px"></div>' +
      '<div class="h" style="margin:12px 0 6px"><h3 style="font-size:12px">📒 Recent live trades (tap ✅/❌ on signal cards)</h3></div>' +
      '<div id="lgTradeLog" style="max-height:110px;overflow:auto"></div>';
    var tg0 = $('lgToggle'); if (tg0) tg0.onclick = function () { toggleGuard(); };
    var rb = $('lgResetBtn');
    if (rb) rb.onclick = async function () {
      if (!confirm('Clear the manual trade log?')) return;
      try { await fetch('/api/manual-trades/reset', { method: 'POST' }); toast('Manual log cleared'); pollLiveGuard(); } catch (e) { }
    };
    var sb = $('lgSizeBtn'); if (sb) sb.onclick = calcPositionSize;
  }
  var tg = $('lgToggle');
  if (tg) { tg.textContent = st.enabled ? '🛡 Guard ON' : '🛡 Guard OFF'; tg.style.color = st.enabled ? 'var(--green-2)' : 'var(--txt-3)'; tg.style.borderColor = st.enabled ? 'var(--green-2)' : 'var(--line)'; }
  var c = $('lgCounters');
  if (c) c.innerHTML = 'Today: <b style="color:' + (st.daily_losses > 0 ? 'var(--red-2)' : 'var(--green-2)') + '">' + st.daily_losses + '/' + st.daily_limit + ' losses</b> &nbsp;·&nbsp; This week: <b style="color:' + (st.weekly_losses > 0 ? 'var(--amber)' : 'var(--green-2)') + '">' + st.weekly_losses + '/' + st.weekly_limit + '</b>';
  var pill = $('guardPill');
  if (pill) pill.innerHTML = (st.locked_day || st.locked_week) ? '<span class="dot red"></span> STOPPED' : st.enabled ? '<span class="dot green"></span> Active' : '<span class="dot gray"></span> Off';
  var log = $('lgTradeLog');
  if (log) {
    var tr = g.trades || [];
    log.innerHTML = tr.length ? tr.map(function (t) {
      return '<div style="display:flex;justify-content:space-between;font-size:11px;padding:3px 0;border-bottom:1px solid var(--line)"><span>' + esc(t.symbol) + ' ' + esc(t.direction) + '</span><b style="color:' + (t.result === 'win' ? 'var(--green-2)' : 'var(--red-2)') + '">' + (t.result === 'win' ? '✅ WIN' : '❌ LOSS') + '</b><span style="color:var(--txt-3)">' + esc(String(t.ts || '').slice(5, 16)) + '</span></div>';
    }).join('') : '<div class="muted" style="font-size:11px">No live trades logged yet — after you copy a signal on Exness, tap ✅ or ❌ on its card.</div>';
  }
}

window.toggleGuard = async function () {
  try {
    var r = await fetch('/api/live-guard/toggle', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}) });
    var d = await r.json();
    toast(d && d.status && d.status.enabled ? '🛡 Live Guard ON' : 'Live Guard OFF');
    if (d && d.status) renderGuardBanner(d.status);
    pollLiveGuard();
  } catch (e) { toast('Toggle failed'); }
};

async function calcPositionSize() {
  var balance = parseFloat($('lgBalance') && $('lgBalance').value) || 0;
  var risk = parseFloat($('lgRisk') && $('lgRisk').value) || 1;
  var sym = $('lgSym') && $('lgSym').value;
  var entry = parseFloat($('lgEntry') && $('lgEntry').value) || 0;
  var sl = parseFloat($('lgSl') && $('lgSl').value) || 0;
  var out = $('lgSizeOut'); if (!out) return;
  if (!balance || !entry || !sl || entry === sl) { out.innerHTML = '<div style="font-size:11px;color:var(--amber)">Enter balance, entry and SL first.</div>'; return; }
  try {
    var r = await fetch('/api/position-size', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ balance: balance, risk_pct: risk, symbol: sym, entry: entry, sl: sl }) });
    var d = await r.json();
    if (d.error) { out.innerHTML = '<div style="font-size:11px;color:var(--red-2)">' + esc(d.error) + '</div>'; return; }
    out.innerHTML = '<div style="padding:8px;border-radius:8px;background:var(--bg-1);border:1px solid var(--line);font-size:11px;line-height:1.7">' +
      'Risk: <b style="color:var(--gold-2)">$' + d.risk_amount + '</b> (' + d.risk_pct + '% of $' + d.balance + ')' +
      (d.lots != null ? '<br>Position: <b style="color:var(--green-2)">' + d.lots + ' ' + esc(d.lot_label || 'lots') + '</b>' : '<br>Position: <b style="color:var(--green-2)">' + d.units + ' units</b>') +
      '<br>SL distance: ' + d.sl_distance +
      (d.warning ? '<div style="margin-top:6px;color:var(--amber);font-weight:700">' + esc(d.warning) + '</div>' : '') + '</div>';
  } catch (e) { out.innerHTML = '<div style="font-size:11px;color:var(--red-2)">Calculation failed</div>'; }
}

function renderLiveEdge(e) {
  var box = $('liveEdgeBody'); if (!box || !e) return;
  var rows = (e.pairs || []).map(function (p) {
    var v = p.verdict || '';
    var vcol = v.indexOf('⛔') === 0 ? 'var(--red-2)' : v.indexOf('✅') === 0 ? 'var(--green-2)' : (v.indexOf('⚠') === 0 ? 'var(--amber)' : 'var(--txt-3)');
    return '<tr><td><b>' + esc(p.symbol) + '</b></td><td class="mono">' + p.emitted + '</td><td class="mono">' + p.resolved + '</td>' +
      '<td class="mono" style="color:var(--green-2)">' + p.win + 'W</td><td class="mono" style="color:var(--red-2)">' + p.loss + 'L</td>' +
      '<td class="mono">' + (p.live_pf != null ? p.live_pf : '—') + '</td><td class="mono" style="color:var(--txt-3)">' + (p.backtest_pf != null ? p.backtest_pf : '—') + '</td>' +
      '<td class="mono" style="color:var(--txt-3)">' + (p.net_pf_2y != null ? p.net_pf_2y : '—') + '</td>' +
      '<td style="font-size:10px;color:' + vcol + '">' + esc(v) + (p.evidence_status ? '<br><span style="color:var(--txt-3)">' + esc(p.evidence_status) + '</span>' : '') + '</td></tr>';
  }).join('');
  var tot = e.total || {};
  box.innerHTML = (e.note ? '<div style="font-size:10px;color:var(--txt-3);margin-bottom:8px;line-height:1.5">' + esc(e.note) + '</div>' : '') +
    '<div style="overflow-x:auto"><table style="font-size:11px;width:100%"><thead><tr><th>Pair</th><th>Signals</th><th>Resolved</th><th>Wins</th><th>Losses</th><th>Live PF</th><th>60d net PF</th><th>2y net PF</th><th>Verdict</th></tr></thead><tbody>' +
    (rows || '<tr><td colspan="9" class="muted" style="padding:8px;text-align:center">No signals tracked yet — the bot records every signal automatically.</td></tr>') +
    '</tbody></table></div>' +
    '<div style="margin-top:8px;font-size:11px">Overall: <b class="mono">' + (tot.resolved || 0) + '</b> resolved · <b style="color:var(--green-2)" class="mono">' + (tot.win || 0) + 'W</b> / <b style="color:var(--red-2)" class="mono">' + (tot.loss || 0) + 'L</b>' + (tot.live_pf != null ? ' · live PF <b class="mono" style="color:var(--gold-2)">' + tot.live_pf + '</b>' : '') + '</div>';
}

async function pollLiveGuard() {
  try {
    var g = await safeJson('/api/live-guard');
    if (g && g.status) { renderGuardBanner(g.status); renderGuardPanel(g); }
  } catch (e) { }
  try {
    var e = await safeJson('/api/live-edge');
    if (e) renderLiveEdge(e);
  } catch (e) { }
}

/* ============================================================
 * v118 FOCUS TAB — the trade desk. Only tradable pairs, RSI-zone
 * monitoring for the mean-reversion engine, per-card lot sizing.
 * ============================================================ */
var lastFocus = [];

function focusZoneStrip(p) {
  var zc = { buy_active: '#0e2a20|#34D399', sell_active: '#3a1518|#ff7a8a', near_buy: '#33270d|#F5A623', near_sell: '#33270d|#F5A623', wait: 'var(--bg-2)|var(--txt-3)' }[p.zone] || 'var(--bg-2)|var(--txt-3)';
  var parts = zc.split('|');
  return '<div style="padding:7px 10px;border-radius:6px;background:' + parts[0] + ';border:1px solid ' + parts[1] + '55;color:' + parts[1] + ';font-size:11px;font-weight:800;text-align:center">' + esc(p.zone_note) + '</div>';
}

function focusArmingStrip(s) {
  var a = s && s.arming;
  if (!a || !a.note) return '';
  var col = a.status === 'armed' ? 'var(--amber)' : (a.status === 'approaching' ? 'var(--blue-2)' : 'var(--txt-3)');
  var bg = a.status === 'armed' ? '#33270d' : 'var(--bg-1)';
  return '<div style="margin-top:6px;padding:7px 10px;border-radius:6px;background:' + bg + ';border:1px solid ' + col + ';color:' + col + ';font-size:10px;font-weight:700;line-height:1.5;text-align:center">' + esc(a.note) + '</div>';
}

function focusLotSize(sig) {
  var bal = parseFloat(localStorage.getItem('qfxBalance') || '') || 0;
  var pct = parseFloat(localStorage.getItem('qfxRisk') || '') || 1;
  if (!bal || !sig.entry || !sig.stop_loss) return '';
  var risk = bal * pct / 100;
  var dist = Math.abs(sig.entry - sig.stop_loss);
  if (!dist) return '';
  var lots;
  if (sig.symbol === 'USD/JPY') lots = (risk * sig.entry / dist) / 100000;   // base USD
  else lots = (risk / dist) / 100000;                                        // quote USD
  lots = Math.floor(lots * 100) / 100;
  var line = 'At $' + bal + ' balance & ' + pct + '% risk = $' + risk.toFixed(2) + ' risk → <b>' + lots + ' lots</b>';
  if (lots < 0.01) line += ' <span style="color:var(--amber)">⚠ below 0.01 min lot — SKIP or reduce SL</span>';
  return '<div style="margin-top:6px;padding:6px 8px;border-radius:6px;background:var(--bg-1);border:1px solid var(--line);font-size:10px;color:var(--txt-2)">' + line + '</div>';
}

function renderFocus(data) {
  var grid = $('focusGrid'); if (!grid || !data) return;
  lastFocus = data.pairs || [];
  var corr = $('focusCorrelation');
  if (corr) corr.innerHTML = data.correlation
    ? '<div style="padding:9px 12px;border-radius:8px;background:#33270d;border:1px solid var(--amber);font-size:11px;color:var(--amber);font-weight:700;line-height:1.5">' + esc(data.correlation) + '</div>'
    : '';
  var rules = $('focusRules');
  if (rules) rules.innerHTML = ((data.rules) || []).map(function (r, i) { return '<b style="color:var(--gold-2)">' + (i + 1) + '.</b> ' + esc(r); }).join(' &nbsp;·&nbsp; ');
  if (!lastFocus.length) {
    grid.innerHTML = '<div class="muted" style="grid-column:1/-1;padding:14px;text-align:center">No focus pairs available yet…</div>';
  } else {
    grid.innerHTML = lastFocus.map(function (p) {
      var s = p.signal || {};
      var active = s.direction === 'BUY' || s.direction === 'SELL';
      var tag = s.direction === 'BUY' ? 'buy' : (s.direction === 'SELL' ? 'sell' : '');
      var vc = verdictColors(s.live_verdict_color);
      var verdict = s.live_verdict ? '<div style="margin-bottom:7px;padding:6px 8px;border-radius:6px;text-align:center;font-size:10px;font-weight:800;background:' + vc.bg + ';color:' + vc.fg + ';border:1px solid ' + vc.bd + '">' + esc(s.live_verdict) + '</div>' : '';
      var edge = p.live_edge || {};
      var edgeLine = 'Live edge: <b style="color:var(--green-2)">' + (edge.win || 0) + 'W</b>-<b style="color:var(--red-2)">' + (edge.loss || 0) + 'L</b>' + (edge.live_pf != null ? ' (PF ' + edge.live_pf + ')' : '') + (edge.open ? ' · ' + edge.open + ' tracking' : '');
      var evLine = (p.net_pf_60d != null ? '60d net PF ' + p.net_pf_60d : '') + (p.net_pf_2y != null ? ' · 2y ' + p.net_pf_2y : '');
      var head = '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">' +
        '<div><b style="font-size:16px">' + esc(p.symbol) + '</b> <span style="font-size:9px;color:var(--txt-3);margin-left:4px">' + esc(p.engine || '') + (p.auto_promoted ? ' · 🟢 AUTO-PROMOTED' : '') + '</span></div>' +
        (active ? '<span class="tag ' + tag + '" style="font-size:10px">' + esc(s.direction) + '</span>' : '<span style="font-size:10px;color:var(--txt-3)">waiting</span>') + '</div>';
      var body;
      if (active) {
        body = verdict + focusZoneStrip(p) +
          '<div style="font-size:11px;margin:7px 0">Str: <b style="color:' + sc(s.strength) + '">' + (s.strength || 0) + '%</b> · Grade <b>' + esc(s.grade || '—') + '</b> · R:R 1:1 (close at TP1)</div>' +
          '<div style="display:grid;grid-template-columns:1fr 1fr 1fr 1fr;gap:4px">' +
          '<div class="copy-field"><small>ENTRY (market)</small><b class="mono">' + pf(s.entry, s) + '</b></div>' +
          '<div class="copy-field"><small>SL</small><b class="mono" style="color:var(--red-2)">' + pf(s.stop_loss, s) + '</b></div>' +
          '<div class="copy-field"><small>TP1</small><b class="mono" style="color:var(--green-2)">' + pf(s.tp1, s) + '</b></div>' +
          '<div class="copy-field"><small>TP2</small><b class="mono" style="color:var(--green-2)">' + pf(s.tp2, s) + '</b></div></div>' +
          focusLotSize(s) +
          '<div style="margin-top:6px;font-size:9px;color:var(--txt-3)">🧪 ' + esc(evLine) + ' — ' + esc(p.evidence_status || '') + '</div>' +
          '<div style="font-size:9px;color:var(--txt-3);margin-top:2px">📊 ' + edgeLine + '</div>' +
          (p.session_now ? '<div style="font-size:9px;color:var(--txt-3);margin-top:2px">🕒 Now: ' + esc(p.session_now) + ' · ' + esc(p.best_hours || '') + '</div>' : '') +
          '<div style="display:flex;gap:6px;margin-top:8px;border-top:1px solid var(--line);padding-top:8px">' +
          '<button class="btn gold" style="flex:1;font-size:11px;padding:8px" onclick="copyFocusCard(\'' + esc(p.symbol) + '\')">📋 Copy Trade</button>' +
          '<button class="btn" style="font-size:11px;padding:8px" title="Log live-trade WIN" onclick="logManual(\'' + esc(p.symbol) + '\',\'' + esc(s.direction) + '\',\'win\')">✅</button>' +
          '<button class="btn" style="font-size:11px;padding:8px" title="Log live-trade LOSS" onclick="logManual(\'' + esc(p.symbol) + '\',\'' + esc(s.direction) + '\',\'loss\')">❌</button></div>';
      } else {
        var engineLine = (p.engine && p.engine.indexOf('dip-buyer') >= 0)
          ? 'No active signal. The Dip-Buyer fires when daily RSI(2) drops under 10 (with the dollar weak) — about 1-2 signals a month.'
          : 'No active signal. The mean-reversion engine fires <b style="color:var(--green-2)">BUY under RSI 32</b> and <b style="color:var(--red-2)">SELL over RSI 68</b>.';
        body = focusZoneStrip(p) + focusArmingStrip(s) +
          '<div style="margin:8px 0;font-size:11px;color:var(--txt-3);line-height:1.6">' + engineLine + ' Current price ' + pf(s.price, s) + (p.market_open ? '' : ' · <b style="color:var(--amber)">market CLOSED — signals resume when it opens</b>') + '</div>' +
          '<div style="font-size:9px;color:var(--txt-3)">🧪 ' + esc(evLine) + ' — ' + esc(p.evidence_status || '') + '</div>' +
          '<div style="font-size:9px;color:var(--txt-3);margin-top:2px">📊 ' + edgeLine + '</div>' +
          (p.session_now ? '<div style="font-size:9px;color:var(--txt-3);margin-top:2px">🕒 Now: ' + esc(p.session_now) + ' · ' + esc(p.best_hours || '') + '</div>' : '');
      }
      return '<div class="copy-card ' + (tag || 'flat') + '" style="padding:14px">' + head + body + '</div>';
    }).join('');
  }
  var w = $('focusWatch');
  if (w) {
    w.innerHTML = ((data.watchlist) || []).map(function (x) {
      return '<span style="display:inline-block;margin:2px 8px 2px 0"><b>' + esc(x.symbol) + '</b> <span style="color:' + (x.net_pf_60d >= 1.15 ? 'var(--green-2)' : 'var(--red-2)') + '">net PF ' + x.net_pf_60d + '</span> — ' + esc(x.status) + '</span>';
    }).join('') + '<div style="margin-top:6px;font-size:10px;color:var(--gold-2)">' + esc(data.note || '') + '</div>';
  }
  var bal = $('focusBalance'), rk = $('focusRisk');
  if (bal && !bal.value && localStorage.getItem('qfxBalance')) bal.value = localStorage.getItem('qfxBalance');
  if (rk && !rk.value && localStorage.getItem('qfxRisk')) rk.value = localStorage.getItem('qfxRisk');
  var note = $('focusEngineNote');
  if (note) note.textContent = lastFocus.length + ' pair' + (lastFocus.length === 1 ? '' : 's') + ' · mean-reversion engine';
}

window.copyFocusCard = function (symbol) {
  var p = lastFocus.find(function (x) { return x.symbol === symbol; });
  if (!p || !p.signal) { toast('No data'); return; }
  var s = p.signal;
  var lines = ['═══════════════════════════════', '  QUARSHFX FOCUS SIGNAL — ' + s.symbol + ' ' + s.direction + ' [' + (s.grade || '—') + ']', '═══════════════════════════════',
    'Entry:     ' + pf(s.entry, s) + ' (market — OK for this pair)',
    'Stop Loss: ' + pf(s.stop_loss, s), 'TP1:       ' + pf(s.tp1, s) + ' (CLOSE HERE — 1R win)',
    'TP2:       ' + pf(s.tp2, s) + ' (manual, optional half)',
    'Verdict:   ' + (s.live_verdict || '—'),
    'Evidence:  60d net PF ' + (p.net_pf_60d != null ? p.net_pf_60d : '—') + (p.net_pf_2y != null ? ' · 2y ' + p.net_pf_2y : ''),
    'Rules:     1% risk · close at TP1 · 2 losses/day = STOP',
    '═══════════════════════════════'].join('\n');
  try { navigator.clipboard.writeText(lines); toast('📋 Copied ' + symbol + ' — paste on Exness'); } catch (e) { toast('Copy failed'); }
};

async function pollFocus() {
  try {
    var d = await safeJson('/api/focus-signals');
    if (d && d.pairs) renderFocus(d);
  } catch (e) { }
}

/* ============================================================
 * v120 PROP FIRM PACK — Challenge Tracker (Funding Pips/FTMO
 * rules engine), correlation guard, focus-tab challenge strip.
 * ============================================================ */
var challengePresets = {};

function chBar(pct, color) {
  pct = Math.max(0, Math.min(100, pct || 0));
  return '<div style="background:var(--bg-2);border-radius:5px;height:10px;overflow:hidden;margin:3px 0 8px">' +
    '<div style="width:' + pct + '%;height:100%;background:' + color + ';border-radius:5px;transition:width .4s"></div></div>';
}

function renderChallengeLine(st) {
  var el = $('focusChallenge'); if (!el) return;
  if (!st || !st.configured) { el.innerHTML = ''; return; }
  var col = st.verdict_color === 'red' ? '#ff7a8a' : st.verdict_color === 'green' ? '#34D399' : st.verdict_color === 'amber' ? '#F5A623' : 'var(--txt-2)';
  el.innerHTML = '<div style="padding:8px 12px;border-radius:8px;background:var(--bg-1);border:1px solid ' + col + '55;font-size:11px;line-height:1.6">' +
    '🏆 <b style="color:' + col + '">' + esc(st.verdict) + '</b><br>' +
    'P&L <b class="mono" style="color:' + (st.total_pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)') + '">$' + st.total_pnl + '</b> of $' + st.target_amt + ' target (' + st.target_progress_pct + '%)' +
    ' · today <b class="mono">' + (st.today_pnl >= 0 ? '+$' : '-$') + Math.abs(st.today_pnl) + '</b> of -$' + st.daily_limit + ' daily limit' +
    ' · ' + st.trading_days + ' trading day(s) · ' + st.wins + 'W/' + st.losses + 'L</div>';
}

function renderChallenge(data) {
  var box = $('challengeBody'); if (!box || !data) return;
  var st = data.status || {};
  challengePresets = data.presets || challengePresets;

  if (!st.configured) {
    /* ---- setup form (built once; inputs preserved across polls) ---- */
    if (!$('chAccount')) {
      box.innerHTML =
        '<div style="font-size:11px;color:var(--txt-3);margin-bottom:8px;line-height:1.5">Track your paid challenge: every ✅/❌ you log on signal cards counts toward the rules. Values autofill from known providers — <b>verify against your provider\'s current terms.</b></div>' +
        '<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px">' +
        '<select class="calc-input" id="chProvider" style="grid-column:span 2"><option value="funding_pips">Funding Pips (2-step P1)</option><option value="ftmo">FTMO (Phase 1)</option><option value="custom">Custom</option></select>' +
        '<input class="calc-input" id="chAccount" type="number" placeholder="Account $ (e.g. 5000)">' +
        '<input class="calc-input" id="chRisk" type="number" step="0.1" value="1" title="Risk per trade %">' +
        '<input class="calc-input" id="chTarget" type="number" step="0.5" placeholder="Target %">' +
        '<input class="calc-input" id="chDaily" type="number" step="0.5" placeholder="Daily loss %">' +
        '<input class="calc-input" id="chTotal" type="number" step="0.5" placeholder="Max total loss %">' +
        '<input class="calc-input" id="chDays" type="number" placeholder="Min trading days">' +
        '</div>' +
        '<button class="btn gold" id="chSaveBtn" style="width:100%;margin-top:8px;font-size:12px">🚀 Start tracking challenge</button>';
      var prov = $('chProvider');
      if (prov) prov.onchange = function () {
        var p = challengePresets[prov.value] || {};
        if (p.profit_target_pct != null) { $('chTarget').value = p.profit_target_pct; $('chDaily').value = p.max_daily_loss_pct; $('chTotal').value = p.max_total_loss_pct; $('chDays').value = p.min_trading_days; }
      };
      var sb = $('chSaveBtn');
      if (sb) sb.onclick = saveChallenge;
    }
    return;
  }

  /* ---- active challenge: status display ---- */
  var col = st.verdict_color === 'red' ? '#ff7a8a' : st.verdict_color === 'green' ? '#34D399' : st.verdict_color === 'amber' ? '#F5A623' : 'var(--txt-2)';
  var trades = (st.trades || []).map(function (t) {
    return '<div style="display:flex;justify-content:space-between;align-items:center;font-size:11px;padding:4px 0;border-bottom:1px solid var(--line)">' +
      '<span>' + esc(t.symbol) + ' ' + esc(t.direction) + '</span>' +
      '<b class="mono" style="color:' + (t.pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)') + '">' + (t.pnl >= 0 ? '+$' : '-$') + Math.abs(t.pnl) + '</b>' +
      '<span style="color:var(--txt-3)">' + esc(String(t.ts || '').slice(5, 16)) + '</span>' +
      '<button class="btn" style="font-size:9px;padding:2px 7px" title="Delete mis-logged trade" onclick="deleteTrade(' + t.id + ')">🗑</button></div>';
  }).join('');
  box.innerHTML =
    '<div style="padding:10px;border-radius:8px;background:' + (st.verdict_color === 'red' ? '#3a1518' : 'var(--bg-1)') + ';border:1px solid ' + col + ';text-align:center;font-size:13px;font-weight:800;color:' + col + ';margin-bottom:10px">' + esc(st.verdict) + '</div>' +
    '<div style="font-size:11px;margin-bottom:2px">🎯 Profit target — <b class="mono">$' + st.total_pnl + '</b> of $' + st.target_amt + ' (' + st.target_progress_pct + '%)</div>' + chBar(st.target_progress_pct, 'var(--green-2)') +
    '<div style="font-size:11px;margin-bottom:2px">📉 Daily loss used — <b class="mono">' + st.daily_used_pct + '%</b> of $' + st.daily_limit + ' (today: ' + (st.today_pnl >= 0 ? '+$' : '-$') + Math.abs(st.today_pnl) + ')</div>' + chBar(st.daily_used_pct, st.verdict_color === 'amber' || st.verdict_color === 'red' ? 'var(--red-2)' : 'var(--amber)') +
    '<div style="font-size:11px;margin-bottom:2px">🛑 Max total loss used — <b class="mono">' + st.loss_used_pct + '%</b> of $' + st.total_limit + '</div>' + chBar(st.loss_used_pct, 'var(--red-2)') +
    '<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:10px 0;font-size:11px;text-align:center">' +
    '<div style="background:var(--bg-1);border-radius:6px;padding:6px"><div class="muted" style="font-size:9px">Equity</div><b class="mono">$' + st.equity + '</b></div>' +
    '<div style="background:var(--bg-1);border-radius:6px;padding:6px"><div class="muted" style="font-size:9px">Risk/trade</div><b class="mono">$' + st.risk_per_trade + '</b></div>' +
    '<div style="background:var(--bg-1);border-radius:6px;padding:6px"><div class="muted" style="font-size:9px">Trading days</div><b class="mono">' + st.trading_days + (st.min_trading_days ? '/' + st.min_trading_days : '') + '</b></div>' +
    '<div style="background:var(--bg-1);border-radius:6px;padding:6px"><div class="muted" style="font-size:9px">Record</div><b class="mono">' + st.wins + 'W/' + st.losses + 'L</b></div></div>' +
    ((st.config || {}).provider ? '<div style="font-size:10px;color:var(--txt-3);margin-bottom:6px">' + esc(st.config.provider) + ' · $' + st.config.account_size + ' · ' + esc(st.config.phase || 'Phase 1') + ' · started ' + esc(st.config.start_date || '') + '</div>' : '') +
    '<div class="h" style="margin:6px 0 4px"><h3 style="font-size:12px">📒 Challenge trades (tap ✅/❌ on signal cards)</h3></div>' +
    (trades || '<div class="muted" style="font-size:11px">No trades logged yet.</div>') +
    '<div style="display:flex;gap:6px;margin-top:10px">' +
    '<button class="btn" style="flex:1;font-size:10px" onclick="resetChallenge()">🗑 Reset challenge (clears trades)</button></div>';
}

window.saveChallenge = async function () {
  var body = {
    provider: ($('chProvider') || {}).value || 'custom',
    account_size: parseFloat(($('chAccount') || {}).value) || 0,
    risk_per_trade_pct: parseFloat(($('chRisk') || {}).value) || 1,
    profit_target_pct: parseFloat(($('chTarget') || {}).value) || 8,
    max_daily_loss_pct: parseFloat(($('chDaily') || {}).value) || 5,
    max_total_loss_pct: parseFloat(($('chTotal') || {}).value) || 10,
    min_trading_days: parseInt(($('chDays') || {}).value) || 0,
    start_date: new Date().toISOString().slice(0, 10),
  };
  if (!body.account_size) { toast('Enter the challenge account size'); return; }
  try {
    var r = await fetch('/api/challenge', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    var d = await r.json();
    if (d.error) { toast('❌ ' + d.error); return; }
    toast('🚀 Challenge tracking started');
    pollChallenge();
  } catch (e) { toast('Save failed'); }
};

window.resetChallenge = async function () {
  if (!confirm('Reset the challenge? This clears the config AND all logged trades.')) return;
  try { await fetch('/api/challenge/reset', { method: 'POST' }); toast('Challenge reset'); pollChallenge(); } catch (e) { }
};

window.deleteTrade = async function (id) {
  try {
    var r = await fetch('/api/manual-trade/' + id, { method: 'DELETE' });
    var d = await r.json();
    toast(d && d.ok ? 'Trade deleted' : 'Delete failed');
    pollChallenge(); pollLiveGuard();
  } catch (e) { toast('Delete failed'); }
};

async function pollChallenge() {
  try {
    var d = await safeJson('/api/challenge');
    if (d && d.status) { renderChallenge(d); renderChallengeLine(d.status); }
  } catch (e) { }
}

/* ============================================================
 * MASTER SCHEDULER — single setInterval, everything gated
 * ============================================================ */
var tick = 0;
var busy = {};

function guarded(name, fn) {
  if (busy[name]) return;
  busy[name] = true;
  Promise.resolve(fn()).catch(function (e) { console.warn(name, e); }).finally(function () { busy[name] = false; });
}

function tickClock() {
  var d = new Date();
  var el = $('utcClock');
  if (el) el.innerHTML = d.toISOString().slice(11, 19) + '<br><small style="color:var(--txt-3);font-size:9px">' + d.toISOString().slice(0, 10) + '</small>';
  /* Scan status bar clock — always ticks, proves the page is alive */
  var ssClock = $('ssClock');
  if (ssClock) ssClock.textContent = d.toISOString().slice(11, 19);
}

function updateCountdown() {
  if (!nextEventData) { setText('countdownTimer', '--:--:--'); return; }
  var now = Date.now();
  var evtTime = now + nextEventData.in * 60000;
  var dist = evtTime - now;
  if (dist < 0) { setText('countdownTimer', 'LIVE'); return; }
  var h = Math.floor(dist / 3600000);
  var m = Math.floor((dist % 3600000) / 60000);
  var s = Math.floor((dist % 60000) / 1000);
  setText('countdownTimer', (h < 10 ? '0' : '') + h + ':' + (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s);
}

/* Scan status bar updater — called from pollCore to show live scan health */
function updateScanStatus(sig) {
  if (!sig) return;
  var ls = sig.last_scan || {};
  var dot = $('ssDot'), status = $('ssStatus'), lastScan = $('ssLastScan'), ageEl = $('ssAge'), countEl = $('ssSigCount');
  var sigCount = (sig.signals || []).length;
  if (countEl) countEl.textContent = String(sigCount);
  if (ls && ls.ts) {
    var scanTs = new Date(ls.ts).getTime();
    var nowTs = Date.now();
    var ageSec = Math.floor((nowTs - scanTs) / 1000);
    if (lastScan) lastScan.textContent = ls.ts.slice(11, 19) + ' UTC';
    if (ageEl) ageEl.textContent = ageSec < 60 ? ageSec + 's ago' : Math.floor(ageSec / 60) + 'm ago';
    if (dot) {
      if (ageSec <= 30) { dot.className = 'ss-dot live'; }
      else if (ageSec <= 90) { dot.className = 'ss-dot'; }
      else { dot.className = 'ss-dot stale'; }
    }
    if (status) status.textContent = ageSec <= 90 ? 'Auto-Scan: LIVE' : 'Auto-Scan: STALE';
  }
  /* Market status display — shows CLOSED for forex, LIVE for crypto on weekends */
  var srv = sig.server || {};
  var forexOpen = srv.forex_open;
  var bar = $('scanStatusBar');
  if (bar) {
    var existing = bar.querySelector('.market-banner');
    if (existing) existing.remove();
    if (forexOpen === false) {
      var banner = document.createElement('div');
      banner.className = 'market-banner';
      banner.style.cssText = 'width:100%;text-align:center;padding:6px 12px;background:linear-gradient(90deg,#2a1418,#1a1418);border:1px solid #f24b5a55;border-radius:6px;margin-top:6px;font-size:11px;color:#ff6675';
      banner.innerHTML = '🔴 <b>Forex & Metals CLOSED</b> (weekend) — Only <b style="color:#34D399">Crypto is LIVE 24/7</b>. Closed pairs shown for reference only. Markets reopen Sunday 22:00 UTC.';
      bar.appendChild(banner);
    }
  }
}

function masterTick() {
  tick++;
  try { tickClock(); } catch (e) { }
  try { updateCountdown(); } catch (e) { }
  if (tick % 4 === 0) guarded('core', pollCore);
  if (tick % 8 === 0) guarded('focus', pollFocus);
  if (tick % 8 === 0) guarded('scalps', pollScalps);
  if (tick % 10 === 0) guarded('spot', pollSpot);
  if (tick % 10 === 0) guarded('stocks', pollStocks);
  if (tick % 15 === 0) guarded('newstrade', pollNewsTrade);
  if (tick % 12 === 0) guarded('history', pollHistory);
  if (tick % 12 === 0) guarded('risk', pollRisk);
  if (tick % 15 === 0) guarded('aux', pollAux);
  if (tick % 15 === 0) guarded('liveguard', pollLiveGuard);
  if (tick % 15 === 0) guarded('challenge', pollChallenge);
  if (tick % 30 === 0) { guarded('analytics', pollAnalytics); loadPnL(); }
}

/* ============================================================
 * GLOBAL ACTIONS (called from inline onclick)
 * ============================================================ */
window.switchTab = function (tabId, btn) {
  document.querySelectorAll('.tab-page').forEach(function (p) { p.classList.remove('active'); });
  document.querySelectorAll('.tab-btn').forEach(function (b) { b.classList.remove('active'); });
  var page = $('tab-' + tabId);
  if (page) page.classList.add('active');
  if (btn) btn.classList.add('active');
  window.scrollTo(0, 0);
};

window.closeTrade = async function (id) {
  try { await fetch('/api/trade/' + id + '/close?pnl=' + (Math.random() * 120 - 40).toFixed(2), { method: 'POST' }); toast('Closed ' + id); guarded('core', pollCore); } catch (e) { }
};

window.copyCard = function (symbol) {
  var s = lastSigs.find(function (x) { return x.symbol === symbol; });
  if (!s) { toast('No data'); return; }
  var oteLine = s.ote_entry ? 'OTE Entry: ' + s.ote_entry + ' (ideal pullback)\n' : '';
  var pbLine = s.pullback_entry ? '⭐ LIMIT:    ' + pf(s.pullback_entry, s) + ' (1:' + s.pullback_rr + ' R:R — PLACE LIMIT ORDER HERE, NEVER market!)\n' : '';
  var smcLine = s.smc_confluence ? 'SMC:       ' + s.smc_confluence + '\n' : '';
  var pdLine = s.smc_pd_position != null ? 'PD Zone:   ' + s.smc_pd_position + '% (50=equilibrium)\n' : '';
  var lines = ['═══════════════════════════════', '  QUARSHFX PRO SIGNAL — ' + s.symbol + ' ' + s.direction + ' [' + (s.grade || 'B') + ']', '═══════════════════════════════',
    'Entry:     ' + pf(s.entry, s) + ' (market)', pbLine ? pbLine.replace('\n','') : '', oteLine ? oteLine.replace('\n','') : 'OTE Entry: —',
    'Stop Loss: ' + pf(s.stop_loss, s) + ' (structural)', 'TP1:       ' + pf(s.tp1, s) + ' (1R bot close)',
    'TP2:       ' + pf(s.tp2, s) + ' (2R manual)', 'TP3:       ' + pf(s.tp3, s) + ' (3R runner)',
    'R:R:       1:1 (bot)', 'Strength:  ' + s.strength + '%   RSI: ' + s.rsi,
    'Verdict:   ' + (s.live_verdict || '—'),
    smcLine ? smcLine.replace('\n','') : '', pdLine ? pdLine.replace('\n','') : '',
    '═══════════════════════════════'].filter(function(x){return x;}).join('\n');
  try { navigator.clipboard.writeText(lines); toast(s.market_open === false ? '⚠ ' + symbol + ' market is CLOSED — for reference only' : '📋 Copied ' + symbol + ' — paste on FTMO/MT4'); } catch (e) { toast('Copy failed — use CSV'); }
};

/* ---- copySignal removed (redundant — copyCard does this better) ---- */

window.downloadSingleCSV = function (symbol) { window.location.href = '/api/signals/csv?symbol=' + encodeURIComponent(symbol); };

window.copySpotAdvice = function (symbol) {
  var row = lastSpot.find(function (a) { return a.symbol === symbol; });
  if (!row) { toast('No data'); return; }
  var lines = ['QUARSHFX SPOT SIGNAL — ' + symbol + ' ' + row.recommendation, 'Confidence: ' + row.confidence + '%', 'Entry: ' + row.entry,
    'Stop Loss: ' + (row.stop_loss || 'N/A'), 'TP1: ' + (row.tp1 || 'N/A'), 'TP2: ' + (row.tp2 || 'N/A'), 'TP3: ' + (row.tp3 || 'N/A'),
    'Risk Score: ' + row.risk_score + '/100', 'Trend: ' + row.trend, 'Reasons: ' + (row.reasons || []).join('; ')].join('\n');
  try { navigator.clipboard.writeText(lines); toast('Copied ' + symbol + ' spot advice'); } catch (e) { toast('Copy failed'); }
};

window.copyScalp = function (symbol) {
  var s = lastScalps.find(function (x) { return x.symbol === symbol; });
  if (!s) { toast('No data'); return; }
  var lines = ['═══════════════════════════════', '  QUARSHFX SCALP SIGNAL — ' + symbol + ' ' + s.direction + ' [' + (s.grade || 'B') + ']', '═══════════════════════════════',
    'Entry:     ' + (s.entry || s.price) + ' (market)',
    'Stop Loss: ' + (s.stop_loss || '—'),
    'TP1:       ' + (s.tp1 || '—') + ' (1:1)',
    'TP2:       ' + (s.tp2 || '—') + ' (1:1.5)',
    'Duration:  ' + (s.scalp_duration || 15) + ' minutes',
    'Strength:  ' + s.strength + '%   RSI: ' + s.rsi,
    '═══════════════════════════════'].join('\n');
  try { navigator.clipboard.writeText(lines); toast(s.market_open === false ? '⚠ ' + symbol + ' market is CLOSED — for reference only' : '📋 Copied ' + symbol + ' scalp'); } catch (e) { toast('Copy failed'); }
};

window.emailSignal = function (symbol, rec) {
  var subj = 'QUARSHFX Signal — ' + symbol + ' ' + rec;
  var body = 'I want to trade: ' + symbol + ' ' + rec + '%0D%0A%0D%0APlease confirm this signal is still valid.%0D%0A%0D%0AFrom QUARSHFX Dashboard';
  window.location.href = 'mailto:quarshfx@gmail.com?subject=' + encodeURIComponent(subj) + '&body=' + body;
};

window.toggleBellPanel = function () { var p = $('bellPanel'); if (p) p.style.display = p.style.display === 'none' ? 'block' : 'none'; };

window.toggleQuality = function () {
  qualityMode = qualityMode === 'pro' ? 'all' : 'pro';
  var btn = $('qualityToggle');
  if (btn) {
    btn.textContent = qualityMode === 'pro' ? 'PRO (A+ only)' : 'ALL signals';
    btn.classList.toggle('active');
  }
  toast(qualityMode === 'pro' ? 'PRO mode: showing A+ and A signals only' : 'Showing all signals (A/B/C)');
  guarded('core', pollCore);
};

window.setTf = function (tf, btn) {
  currentTf = tf;
  document.querySelectorAll('.tf-btn').forEach(function (b) { b.classList.remove('active'); });
  if (btn) btn.classList.add('active');
  setText('tfLabel', tf + ' (active)');
  toast('Timeframe: ' + tf);
  if (tf === '1h') { guarded('core', pollCore); return; }
  safeJson('/api/signals/timeframe/' + tf).then(function (d) {
    if (d && d.signals) { lastSigs = d.signals; renderCopyCards({ signals: d.signals }); renderStrong({ signals: d.signals }); renderMarketPulse(d.signals); renderMainOverview(d.signals); }
  });
};

window.setPulsePeriod = function (p, btn) {
  document.querySelectorAll('.pulse-period-btn').forEach(function (b) { b.classList.remove('active'); });
  if (btn) btn.classList.add('active');
  if (cache.stats) renderPulsePnL(cache.stats);
};

window.togglePw = function (id, btn) {
  var inp = $(id); if (!inp) return;
  if (inp.type === 'password') { inp.type = 'text'; btn.textContent = '🙈'; } else { inp.type = 'password'; btn.textContent = '👁'; }
};

window.openAuthModal = function (mode) {
  AUTH_MODE = mode || 'login';
  setText('modalTitle', AUTH_MODE === 'register' ? 'Register' : 'Login');
  setText('authSubmit', AUTH_MODE === 'register' ? 'Register' : 'Login');
  if ($('authErr')) $('authErr').textContent = '';
  var em = $('authEmail'); if (em) em.style.display = AUTH_MODE === 'register' ? 'block' : 'none';
  $('authModal').classList.add('show');
};

window.showResetForm = function () { $('authLoginForm').style.display = 'none'; $('authResetForm').style.display = 'block'; setText('resetErr', ''); };
window.showLoginForm = function () { $('authResetForm').style.display = 'none'; $('authLoginForm').style.display = 'block'; setText('authErr', ''); };

async function submitAuth() {
  var u = ($('authUser').value || '').trim(), p = $('authPass').value, em = AUTH_MODE === 'register' ? (($('authEmail').value || '').trim()) : '';
  if (!u || !p) { setText('authErr', 'Required'); return; }
  try {
    var r = await fetch('/api/auth/' + AUTH_MODE, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: u, password: p, email: em }) });
    var d = await r.json();
    if (r.ok && d.pending_approval) {
      setText('authErr', '✅ ' + (d.message || 'Awaiting admin approval'));
      $('authErr').style.color = 'var(--gold-2)';
      return;
    }
    if (r.ok && d.token) {
      setToken(d.token);
      $('authModal').classList.remove('show');
      setText('userAv', u.slice(0, 2).toUpperCase());
      setText('userName', u);
      $('userBanner').style.display = 'none';
      guarded('core', pollCore);
      pollAnalytics();
    } else { setText('authErr', d.detail || 'Failed'); }
  } catch (e) { setText('authErr', 'Error'); }
}

window.updateEmail = function () {
  var em = prompt('Enter your email to claim admin Elite status:', '');
  if (!em || em.indexOf('@') < 0) { toast('Enter a valid email'); return; }
  fetch('/api/auth/update-email', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: em }) })
    .then(function (r) { return r.json(); })
    .then(function (d) { if (d.ok) { if (d.owner_claimed) { toast('Admin Elite activated!'); window.location.reload(); } else { toast('Email saved'); pollTier(); } } else { toast(d.detail || 'Failed'); } })
    .catch(function () { toast('Error'); });
};

window.startPayment = function (tier) {
  if (!getToken()) { toast('Register/Login first'); openAuthModal('register'); return; }
  toast('Opening secure checkout...');
  fetch('/api/payments/initialize', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tier: tier }) })
    .then(function (r) { return r.json(); })
    .then(function (d) { if (d.ok && d.authorization_url) window.location.href = d.authorization_url; else toast(d.detail || d.error || 'Payment not ready'); })
    .catch(function () { toast('Payment error'); });
};

window.installPWA = function () {
  if (pwaEvent) { pwaEvent.prompt(); pwaEvent.userChoice.then(function () { pwaEvent = null; }); var b = $('pwaBtn'); if (b) b.style.display = 'none'; }
  else toast('Use browser menu > Add to Home Screen');
};

/* ---- Backtest ---- */
async function runBacktest() {
  var box = $('btContent'), pill = $('btPill'), st = $('btState');
  var minStr = $('btMinStr').value, risk = $('btRisk').value;
  if (pill) pill.querySelector('.dot').className = 'dot amber';
  setText('btState', 'running...');
  if (box) box.innerHTML = '<div class="muted" style="padding:14px;text-align:center">⏳ Running...</div>';
  try {
    var r = await fetch('/api/backtest/run?min_strength=' + minStr + '&risk_percent=' + risk, { method: 'POST' }).then(function (r) { return r.json(); });
    if (!r.ok) { if (box) box.innerHTML = '<div class="muted">❌ ' + esc(r.error || 'failed') + '</div>'; setText('btState', 'error'); return; }
    var netCol = r.net_pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)';
    var assetRows = '';
    if (r.per_asset) {
      assetRows = Object.entries(r.per_asset).sort(function (a, b) { return b[1].net_pnl - a[1].net_pnl; }).map(function (e) {
        var sym = e[0], a = e[1], c = a.net_pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)';
        var pf = a.profit_factor != null ? a.profit_factor.toFixed(2) : '—';
        var wbe = a.win_or_be_rate != null ? a.win_or_be_rate : a.win_rate;
        return '<tr><td><b>' + esc(sym) + '</b></td><td class="mono">' + a.total_trades + '</td><td class="mono">' + a.win_rate + '%</td><td class="mono" style="color:var(--green-2)">' + wbe + '%</td><td class="mono" style="color:' + c + '">' + (a.net_pnl >= 0 ? '+' : '') + '$' + a.net_pnl.toLocaleString() + '</td><td class="mono">' + a.max_drawdown_pct + '%</td><td class="mono">' + pf + '</td></tr>';
      }).join('');
    }
    if (box) box.innerHTML = '<div class="row g4" style="margin-bottom:10px"><div><div class="muted">Trades</div><div class="kpi mono" style="font-size:16px">' + r.total_trades + '</div></div><div><div class="muted">Win Rate</div><div class="kpi mono" style="font-size:16px;color:var(--gold-2)">' + r.win_rate + '%</div></div><div><div class="muted">Net</div><div class="kpi mono" style="font-size:16px;color:' + netCol + '">' + (r.net_pnl >= 0 ? '+' : '') + '$' + r.net_pnl.toLocaleString() + '</div></div><div><div class="muted">Return</div><div class="kpi mono" style="font-size:16px;color:' + netCol + '">' + (r.return_pct >= 0 ? '+' : '') + r.return_pct + '%</div></div></div><table><thead><tr><th>Asset</th><th>Trades</th><th>WR</th><th>WnBE</th><th>Net</th><th>DD</th><th>PF</th></tr></thead><tbody>' + assetRows + '</tbody></table><div class="disclaimer" style="margin-top:8px"><b>⚠ ' + esc(r.disclaimer || 'Past performance does not guarantee future results.') + '</b></div>';
    if (pill) pill.querySelector('.dot').className = 'dot green';
    setText('btState', 'done');
  } catch (e) { if (box) box.innerHTML = '<div class="muted">Error</div>'; setText('btState', 'error'); }
}

async function runWalkForward() {
  var box = $('wfContent'), pill = $('btPill'), st = $('btState');
  if (box) box.style.display = 'block';
  if (pill) pill.querySelector('.dot').className = 'dot amber';
  setText('btState', 'validating...');
  if (box) box.innerHTML = '<div class="muted" style="padding:14px;text-align:center">⏳ Running walk-forward validation...</div>';
  try {
    var r = await fetch('/api/backtest/walk-forward?risk_percent=2&n_windows=4', { method: 'POST' }).then(function (r) { return r.json(); });
    if (!r.ok) { if (box) box.innerHTML = '<div class="muted">Error: ' + esc(r.error || 'failed') + '</div>'; setText('btState', 'error'); return; }
    var score = r.robustness_score || 0;
    var scoreCol = score >= 70 ? 'var(--green-2)' : score >= 45 ? 'var(--amber)' : 'var(--red-2)';
    var rowsHtml = '';
    if (r.windows) {
      rowsHtml = r.windows.map(function (w) {
        var driftCol = w.wr_drift >= 0 ? 'var(--green-2)' : 'var(--red-2)';
        return '<tr><td>' + esc(w.symbol) + '</td><td class="mono">' + esc(w.window) + '</td><td class="mono">' + w.train.trades + '</td><td class="mono">' + w.train.win_rate + '%</td><td class="mono">' + w.test.trades + '</td><td class="mono">' + w.test.win_rate + '%</td><td class="mono" style="color:' + driftCol + '">' + (w.wr_drift >= 0 ? '+' : '') + w.wr_drift + '%</td><td class="mono" style="color:' + (w.test.net_pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)') + '">' + (w.test.net_pnl >= 0 ? '+' : '') + '$' + w.test.net_pnl + '</td></tr>';
      }).join('');
    }
    if (box) box.innerHTML = '<div style="background:linear-gradient(135deg,var(--bg-2),var(--bg-1));border:1px solid ' + scoreCol + ';border-radius:10px;padding:16px;margin-bottom:10px"><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><b style="font-size:16px">🛡 Robustness Score</b><span style="font-size:32px;font-weight:900;color:' + scoreCol + '">' + score + '/100</span></div><div style="font-size:18px;font-weight:800;color:' + scoreCol + ';margin-bottom:6px">' + esc(r.verdict) + '</div><p style="font-size:12px;color:var(--txt-2)">' + esc(r.verdict_detail) + '</p></div><div class="row g4" style="margin-bottom:10px"><div><div class="muted">Train WR</div><div class="kpi mono" style="font-size:16px">' + r.avg_train_win_rate + '%</div></div><div><div class="muted">Test WR</div><div class="kpi mono" style="font-size:16px;color:' + scoreCol + '">' + r.avg_test_win_rate + '%</div></div><div><div class="muted">WR Drift</div><div class="kpi mono" style="font-size:16px;color:' + (r.win_rate_drift <= 10 ? 'var(--green-2)' : r.win_rate_drift <= 20 ? 'var(--amber)' : 'var(--red-2)') + '">' + r.win_rate_drift + '%</div></div><div><div class="muted">Test P&L</div><div class="kpi mono" style="font-size:16px;color:' + (r.avg_test_pnl >= 0 ? 'var(--green-2)' : 'var(--red-2)') + '">' + (r.avg_test_pnl >= 0 ? '+' : '') + '$' + r.avg_test_pnl + '</div></div></div>' + (r.overfit_warning ? '<div class="disclaimer" style="margin-bottom:10px"><b>' + esc(r.overfit_warning) + '</b></div>' : '') + '<div style="overflow-x:auto"><table style="font-size:11px"><thead><tr><th>Symbol</th><th>Win</th><th>Train T</th><th>Train WR</th><th>Test T</th><th>Test WR</th><th>Drift</th><th>Test P&L</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div><div class="disclaimer" style="margin-top:8px"><b>⚠ ' + esc(r.disclaimer) + '</b></div>';
    setText('btState', 'validated');
  } catch (e) { if (box) box.innerHTML = '<div class="muted">Error</div>'; setText('btState', 'error'); }
}

/* ---- Broadcast ---- */
function sendBroadcast() {
  var subj = ($('bcSubject').value || '').trim(), msg = ($('bcMessage').value || '').trim(), rec = $('bcRecipients').value;
  if (!subj || !msg) { toast('Fill subject and message'); return; }
  var btn = $('bcSendBtn'), res = $('bcResult');
  if (btn) btn.textContent = 'Sending...';
  fetch('/api/broadcast/send', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subject: subj, message: msg, recipients: rec }) })
    .then(function (r) { return r.json(); })
    .then(function (d) { if (btn) btn.textContent = 'Send Broadcast'; if (d.ok) { toast('Sent to ' + d.sent + ' subscribers'); if (res) res.innerHTML = 'Sent to <b style="color:var(--green-2)">' + d.sent + '/' + d.total + '</b> recipients'; $('bcSubject').value = ''; $('bcMessage').value = ''; } else { toast(d.error || 'Failed'); if (res) res.innerHTML = '<span style="color:var(--red-2)">' + esc(d.error || 'Failed') + '</span>'; } })
    .catch(function () { if (btn) btn.textContent = 'Send Broadcast'; toast('Error'); });
}

/* ============================================================
 * CHAT WIDGET
 * ============================================================ */
window.toggleChat = function () {
  var b = $('chatBox');
  chatOpen = !chatOpen;
  if (chatOpen) { b.style.display = 'flex'; if (!chatStarted) { initChat(); chatStarted = true; } var badge = $('chatBadge'); if (badge) badge.style.display = 'none'; }
  else { b.style.display = 'none'; }
};

function initChat() {
  $('chatMessages').innerHTML = '<div style="background:var(--bg-1);border-radius:12px 12px 12px 4px;padding:10px 14px;font-size:13px;max-width:85%;line-height:1.5"><b>👋 Welcome to QUARSHFX Intelligence!</b><br>I\'m your AI assistant. How may we help you?</div>';
  showSuggestions(['What are the plans?', 'How do signals work?', 'Copy cards', 'Contact support']);
}

function showSuggestions(items) {
  var box = $('chatSuggestions'); if (!box || !items || !items.length) { if (box) box.innerHTML = ''; return; }
  box.innerHTML = items.map(function (s) { return '<button onclick="askChat(this.textContent)" style="background:var(--bg-1);border:1px solid var(--line);border-radius:12px;padding:4px 10px;font-size:11px;color:var(--txt-2);cursor:pointer">' + esc(s) + '</button>'; }).join('');
}

window.askChat = function (q) { $('chatInput').value = q; sendChat(); };

function addMsg(text, fromUser) {
  var box = $('chatMessages');
  var div = document.createElement('div');
  div.style.cssText = fromUser ? 'background:var(--grad-blue);border-radius:12px 4px 12px 12px;padding:10px 14px;font-size:13px;max-width:85%;margin-left:auto;color:#fff' : 'background:var(--bg-1);border-radius:12px 12px 12px 4px;padding:10px 14px;font-size:13px;max-width:85%;line-height:1.5';
  div.innerHTML = text;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

window.sendChat = async function () {
  var inp = $('chatInput');
  var msg = (inp.value || '').trim();
  if (!msg) return;
  inp.value = '';
  addMsg(esc(msg), true);
  $('chatSuggestions').innerHTML = '';
  var typing = document.createElement('div');
  typing.id = 'chatTyping';
  typing.style.cssText = 'background:var(--bg-1);border-radius:12px 12px 12px 4px;padding:10px 14px;font-size:13px;max-width:60%';
  typing.innerHTML = '🤖 typing...';
  $('chatMessages').appendChild(typing);
  $('chatMessages').scrollTop = $('chatMessages').scrollHeight;
  try {
    var r = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message: msg }) }).then(function (r) { return r.json(); });
    var t = $('chatTyping'); if (t) t.remove();
    addMsg(esc(r.reply), false);
    showSuggestions(r.suggestions || []);
  } catch (e) {
    var t2 = $('chatTyping'); if (t2) t2.remove();
    addMsg('Sorry, I had trouble responding. Please try again or contact support.', false);
  }
};

/* ============================================================
 * INIT — wire up everything on DOMContentLoaded
 * ============================================================ */
document.addEventListener('DOMContentLoaded', function () {
  /* Show Demo mode */
  setText('userAv', 'D');
  setText('userName', 'Demo');
  var bn = $('userBanner'); if (bn) bn.style.display = 'block';

  /* Initialize bell audio on first user interaction (browser requirement) */
  document.addEventListener('click', _initBellAudio, { once: true });
  document.addEventListener('keydown', _initBellAudio, { once: true });
  document.addEventListener('touchstart', _initBellAudio, { once: true });

  /* Start master scheduler — runs every 1 second */
  tickClock();
  /* Stagger initial data loads to avoid burst */
  guarded('core', pollCore);
  setTimeout(function () { guarded('scalps', pollScalps); }, 300);
  setTimeout(function () { guarded('spot', pollSpot); }, 600);
  setTimeout(function () { guarded('stocks', pollStocks); }, 700);
  setTimeout(function () { guarded('newstrade', pollNewsTrade); }, 800);
  setTimeout(function () { guarded('history', pollHistory); guarded('risk', pollRisk); }, 900);
  setTimeout(function () { guarded('aux', pollAux); }, 1200);
  setTimeout(function () { guarded('analytics', pollAnalytics); }, 1500);
  setTimeout(function () { loadPnL(); }, 1800);
  setInterval(masterTick, 1000);
  var _fb = $('focusBalance'), _fr = $('focusRisk');
  if (_fb) _fb.addEventListener('input', function () { localStorage.setItem('qfxBalance', _fb.value); if (lastFocus.length) renderFocus({ pairs: lastFocus, watchlist: [] }); });
  if (_fr) _fr.addEventListener('input', function () { localStorage.setItem('qfxRisk', _fr.value); if (lastFocus.length) renderFocus({ pairs: lastFocus, watchlist: [] }); });

  /* ---- Event listeners ---- */
  function onClick(id, fn) { var el = $(id); if (el) el.onclick = fn; }

  onClick('rescanBtn', async function () { toast('Rescanning'); try { await fetch('/api/scan', { method: 'POST' }); guarded('core', pollCore); } catch (e) { } });
  onClick('rescanBtn2', async function () { toast('Rescanning'); try { await fetch('/api/scan', { method: 'POST' }); guarded('core', pollCore); } catch (e) { } });
  onClick('killBtn', async function () { try { await fetch('/api/kill-switch', { method: 'POST' }); } catch (e) { } $('autoSwitch').classList.remove('on'); toast('Stopped'); });
  onClick('killBtn2', async function () { try { await fetch('/api/kill-switch', { method: 'POST' }); } catch (e) { } toast('All trading stopped'); });
  onClick('resetDemoBtn', async function () {
    if (!confirm('Clear ALL demo trade history and reset balance to $10,000? This cannot be undone.')) return;
    try { var r = await (await fetch('/api/reset-demo', { method: 'POST' })).json(); toast(r.ok ? '\u2705 ' + r.message : '\u274c ' + (r.detail || 'failed')); guarded('core', pollCore); } catch (e) { toast('\u274c Reset failed'); }
  });

  onClick('exportTradesBtn', function () { window.location.href = '/api/trades/csv'; });
  onClick('reportBtn', function () { window.open('/api/trades/report', '_blank'); });
  onClick('scanBtn', async function () {
    var sym = $('scanSymbol') ? $('scanSymbol').value : 'EUR/USD';
    var box = $('scanResult');
    if (box) box.innerHTML = '<div class="muted" style="padding:14px;text-align:center">🔍 Scanning ' + esc(sym) + ' @ ' + _scanTf + '...</div>';
    try {
      var r = await fetch('/api/scan-chart?symbol=' + encodeURIComponent(sym) + '&tf=' + _scanTf).then(function (r) { return r.json(); });
      renderScanResult(r);
    } catch (e) { if (box) box.innerHTML = '<div class="muted">Scan failed</div>'; }
  });
  onClick('pnlPdfBtn', function () {
    var mode = $('pnlMode') ? $('pnlMode').value : 'all', from = $('pnlFrom') ? $('pnlFrom').value : '', to = $('pnlTo') ? $('pnlTo').value : '';
    window.open('/api/pnl/pdf?mode=' + encodeURIComponent(mode) + '&date_from=' + encodeURIComponent(from) + '&date_to=' + encodeURIComponent(to), '_blank');
  });
  onClick('pnlDailyBtn', function () { _pnlWeekly = false; $('pnlDailyBtn').classList.add('on'); $('pnlWeeklyBtn').classList.remove('on'); renderPnLChart(_pnlCurve); });
  onClick('pnlWeeklyBtn', function () { _pnlWeekly = true; $('pnlWeeklyBtn').classList.add('on'); $('pnlDailyBtn').classList.remove('on'); renderPnLChart(weeklySample(_pnlCurve)); });
  onClick('drawdownResetBtn', async function () {
    if (!confirm('Reset the drawdown circuit breaker? Peak resets to current balance and trading resumes.')) return;
    try { await fetch('/api/drawdown/reset?mode=' + encodeURIComponent(_liveMode), { method: 'POST' }); toast('\u2705 Breaker reset'); guarded('aux', pollAux); } catch (e) { toast('\u274c Reset failed'); }
  });

  document.querySelectorAll('#modeSeg button').forEach(function (b) {
    b.onclick = async function () {
      document.querySelectorAll('#modeSeg button').forEach(function (x) { x.classList.remove('on'); });
      b.classList.add('on');
      try { await fetch('/api/mode?mode=' + b.dataset.mode, { method: 'POST' }); guarded('core', pollCore); } catch (e) { }
    };
  });

  onClick('autoSwitch', async function () { $('autoSwitch').classList.toggle('on'); var on = $('autoSwitch').classList.contains('on'); try { await fetch('/api/toggle-auto?enabled=' + on, { method: 'POST' }); } catch (e) { } toast('Auto ' + (on ? 'ON' : 'OFF')); });
  onClick('autoSwitch2', async function () { $('autoSwitch2').classList.toggle('on'); var on = $('autoSwitch2').classList.contains('on'); try { await fetch('/api/toggle-auto?enabled=' + on, { method: 'POST' }); } catch (e) { } toast('Auto-Trade ' + (on ? 'ON' : 'OFF')); });

  onClick('emailTestBtn', async function () { toast('Sending'); try { var r = await fetch('/api/email/test', { method: 'POST' }).then(function (r) { return r.json(); }); toast(r.sent ? '✅ Sent' : '❌ Failed'); } catch (e) { } });
  onClick('telegramTestBtn', async function () { toast('Sending Telegram…'); try { var r = await fetch('/api/telegram/test', { method: 'POST' }).then(function (r) { return r.json(); }); toast(r.sent ? '✅ Telegram sent — check your phone' : '❌ ' + (r.configured ? 'send failed' : 'not configured — add TELEGRAM_BOT_TOKEN + CHAT_ID on Render')); } catch (e) { } });
  onClick('digestTestBtn', async function () { toast('Building digest…'); try { var r = await fetch('/api/digest/test', { method: 'POST' }).then(function (r) { return r.json(); }); toast(r.sent ? '✅ Digest sent — check your email' : '❌ Email not configured (set SMTP on Render)'); } catch (e) { } });

  onClick('manualTradeBtn2', function () {
    var best = lastSigs.filter(function (s) { return s.tradable; }).sort(function (a, b) { return b.strength - a.strength; })[0];
    if (!best) { toast('No tradable signals right now'); return; }
    fetch('/api/trade/manual?symbol=' + encodeURIComponent(best.symbol), { method: 'POST' }).then(function (r) { return r.json(); }).then(function (d) { toast(d.trade ? 'Manual trade opened: ' + best.symbol + ' ' + best.direction : 'Trade failed'); }).catch(function () { toast('Error'); });
  });

  /* Calculator (both CFD + Tools) */
  function runCalc() {
    var sym = $('calcSym').value, entry = parseFloat($('calcEntry').value) || 0, sl = parseFloat($('calcSL').value) || 0, tp = parseFloat($('calcTP').value) || 0, lot = parseFloat($('calcLot').value) || 0.01;
    if (!entry || !sl || !tp) { setHTML('calcResult', '<div style="color:var(--red-2)">Fill entry, SL, TP</div>'); return; }
    fetch('/api/profit-calculator', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: sym, direction: 'BUY', entry: entry, sl: sl, tp: tp, lot_size: lot }) })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        setHTML('calcResult', '<div class="row g3"><div class="calc-result"><small>SL Pips</small><b class="mono" style="color:var(--red-2)">' + d.sl_pips + '</b></div><div class="calc-result"><small>TP Pips</small><b class="mono" style="color:var(--green-2)">' + d.tp_pips + '</b></div><div class="calc-result"><small>Risk $</small><b class="mono" style="color:var(--red-2)">' + d.risk_usd + '</b></div></div><div class="row g3" style="margin-top:6px"><div class="calc-result"><small>Reward $</small><b class="mono" style="color:var(--green-2)">' + d.reward_usd + '</b></div><div class="calc-result"><small>R:R</small><b class="mono" style="color:var(--gold-2)">1:' + d.rr_ratio + '</b></div><div class="calc-result"><small>Pip $</small><b class="mono">' + d.pip_value + '</b></div></div>');
      });
  }
  onClick('calcBtn2', runCalc);

  /* ML */
  onClick('mlTrainBtn', async function () { toast('Training AI...'); try { var r = await fetch('/api/ml/train', { method: 'POST' }).then(function (r) { return r.json(); }); toast(r.ok ? '✅ Done' : '❌ Failed'); guarded('aux', pollAux); } catch (e) { } });
  onClick('mlExplainBtn', async function () { try { var d = await fetch('/api/ml/explain').then(function (r) { return r.json(); }); toast(d.honest_limits || ''); } catch (e) { } });

  /* Broker */
  onClick('brkRefresh', function () { toast('Syncing'); guarded('aux', pollAux); });
  onClick('brkConfig', async function () { toast('Re-reading...'); try { await fetch('/api/broker/reconfigure', { method: 'POST' }); } catch (e) { } guarded('aux', pollAux); });

  /* Backtest */
  onClick('btRunBtn', runBacktest);
  onClick('wfRunBtn', runWalkForward);

  /* Auth */
  onClick('userPill', function () { if (getToken()) { setToken(null); toast('Logged out. Redirecting...'); setTimeout(function () { window.location.href = '/'; }, 1000); } else openAuthModal('login'); });
  onClick('authSubmit', submitAuth);
  if ($('authPass')) $('authPass').onkeydown = function (e) { if (e.key === 'Enter') submitAuth(); };
  if ($('resetPass')) $('resetPass').onkeydown = function (e) { if (e.key === 'Enter') $('resetSubmit').click(); };
  onClick('resetSubmit', async function () {
    var u = ($('resetUser').value || '').trim(), p = $('resetPass').value;
    if (!u || !p) { setText('resetErr', 'Fill all fields'); return; }
    if (p.length < 6) { setText('resetErr', 'Min 6 characters'); return; }
    try {
      var r = await fetch('/api/auth/reset-password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: u, new_password: p }) });
      var d = await r.json();
      if (r.ok && d.ok) { toast('✅ Password reset! Login now.'); showLoginForm(); $('authUser').value = u; $('authPass').value = ''; } else { setText('resetErr', d.detail || 'Failed'); }
    } catch (e) { setText('resetErr', 'Error'); }
  });
  onClick('modalSwitch', function () { openAuthModal(AUTH_MODE === 'login' ? 'register' : 'login'); });

  /* CSV buttons */
  onClick('spotCsvBtn', function () { window.location.href = '/api/signals/csv'; });
  onClick('scalpCsvBtn', function () { window.location.href = '/api/signals/csv?symbol=BTC/USD'; });
  onClick('mainCsvBtn', function () { window.location.href = '/api/signals/csv'; });

  /* Broadcast */
  onClick('bcSendBtn', sendBroadcast);

  /* News filter — re-render from cache when dropdown changes */
  var nf = $('newsFilter');
  if (nf) nf.onchange = function () { if (cache.news) renderPulseNews(cache.news); };

  /* PWA — wire install button to installPWA */
  var pwaB = $('pwaBtn'); if (pwaB) pwaB.onclick = function () { installPWA(); };
  window.addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); pwaEvent = e; var b = $('pwaBtn'); if (b) b.style.display = 'inline-block'; });

  /* Payment plan from URL */
  var qp = new URLSearchParams(window.location.search);
  var reqPlan = qp.get('plan');
  if (reqPlan) {
    toast('Selected plan: ' + reqPlan);
    var tierBtn = document.querySelector('[data-tier="' + reqPlan + '"]');
    if (tierBtn) { tierBtn.style.boxShadow = '0 0 12px var(--gold)'; tierBtn.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
    if (!getToken()) setTimeout(function () { openAuthModal('register'); }, 1200);
  }

  console.log('QUARSHFX v11 Pro Terminal initialized — clean rebuild');
});
