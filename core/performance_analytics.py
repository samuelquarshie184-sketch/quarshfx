"""
Performance Analytics — tracks which strategies perform best over time.

Analyzes closed trades by source (auto, manual, scalp) and calculates:
  - Win rate per strategy type
  - Average P&L per strategy
  - Best/worst performing pairs per strategy
  - Monthly performance trend
  - Strategy comparison (scalp vs regular vs manual)

Also powers the Social/Copy Trading leaderboard — Elite subscribers can
share their results publicly and other users can see top performers.
"""
from __future__ import annotations

from typing import Any
from datetime import datetime, timezone


def _safe_pct(num: float, denom: float) -> float:
    return round(num / denom * 100, 1) if denom else 0.0


def strategy_breakdown(trades: list[dict]) -> dict[str, Any]:
    """Break down trade performance by source (auto/manual/scalp)."""
    by_source: dict[str, list[dict]] = {"auto": [], "manual": [], "scalp": []}
    for t in trades:
        src = t.get("source", "manual")
        if src not in by_source:
            by_source[src] = []
        by_source[src].append(t)

    result = {}
    for source, source_trades in by_source.items():
        if not source_trades:
            result[source] = {"trades": 0, "wins": 0, "losses": 0, "win_rate": 0,
                              "net_pnl": 0, "avg_pnl": 0, "best_pair": None, "worst_pair": None}
            continue
        wins = [t for t in source_trades if t.get("pnl", 0) > 0]
        losses = [t for t in source_trades if t.get("pnl", 0) < 0]
        net = sum(t.get("pnl", 0) for t in source_trades)
        avg = net / len(source_trades) if source_trades else 0

        # best/worst pair by net pnl
        pair_pnl: dict[str, float] = {}
        for t in source_trades:
            sym = t.get("symbol", "?")
            pair_pnl[sym] = pair_pnl.get(sym, 0) + t.get("pnl", 0)
        best_pair = max(pair_pnl, key=pair_pnl.get) if pair_pnl else None
        worst_pair = min(pair_pnl, key=pair_pnl.get) if pair_pnl else None

        result[source] = {
            "trades": len(source_trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": _safe_pct(len(wins), len(wins) + len(losses)),
            "net_pnl": round(net, 2),
            "avg_pnl": round(avg, 2),
            "best_pair": best_pair,
            "worst_pair": worst_pair,
        }

    # overall comparison
    all_trades = [t for trades_list in by_source.values() for t in trades_list]
    result["overall"] = {
        "trades": len(all_trades),
        "net_pnl": round(sum(t.get("pnl", 0) for t in all_trades), 2),
        "best_strategy": max(
            [(k, v) for k, v in result.items() if k != "overall" and v["trades"] > 0],
            key=lambda x: x[1]["net_pnl"], default=(None, {})
        )[0] if any(v["trades"] > 0 for k, v in result.items() if k != "overall") else None,
    }
    return result


def pair_performance(trades: list[dict]) -> list[dict]:
    """Performance breakdown by currency pair."""
    pair_data: dict[str, dict] = {}
    for t in trades:
        sym = t.get("symbol", "?")
        if sym not in pair_data:
            pair_data[sym] = {"symbol": sym, "trades": 0, "wins": 0, "losses": 0, "net_pnl": 0.0}
        pair_data[sym]["trades"] += 1
        if t.get("pnl", 0) > 0:
            pair_data[sym]["wins"] += 1
        elif t.get("pnl", 0) < 0:
            pair_data[sym]["losses"] += 1
        pair_data[sym]["net_pnl"] += t.get("pnl", 0)

    out = []
    for p in pair_data.values():
        p["win_rate"] = _safe_pct(p["wins"], p["wins"] + p["losses"])
        p["net_pnl"] = round(p["net_pnl"], 2)
        out.append(p)
    out.sort(key=lambda x: x["net_pnl"], reverse=True)
    return out


def monthly_trend(trades: list[dict]) -> list[dict]:
    """Monthly net P&L trend for charting."""
    months: dict[str, float] = {}
    for t in trades:
        ts = t.get("closed") or t.get("opened") or ""
        if not ts:
            continue
        try:
            month_key = ts[:7]  # YYYY-MM
            months[month_key] = months.get(month_key, 0) + t.get("pnl", 0)
        except Exception:
            continue
    out = [{"month": k, "net_pnl": round(v, 2)} for k, v in sorted(months.items())]
    return out[-12:]  # last 12 months


# --------------------------------------------------------------------------- #
#  Social / Copy Trading — leaderboard
# --------------------------------------------------------------------------- #
def build_leaderboard(all_users: list[dict], all_trades: list[dict]) -> list[dict]:
    """Build a public leaderboard of top-performing traders.
    Only includes users who have closed trades. Sorted by net P&L."""
    user_pnl: dict[str, dict] = {}
    for t in all_trades:
        uid = t.get("user_id", "demo")
        if uid == "demo":
            continue
        if uid not in user_pnl:
            user_pnl[uid] = {"user_id": uid, "trades": 0, "wins": 0,
                             "net_pnl": 0.0, "best_pair": None}
        user_pnl[uid]["trades"] += 1
        if t.get("pnl", 0) > 0:
            user_pnl[uid]["wins"] += 1
        user_pnl[uid]["net_pnl"] += t.get("pnl", 0)

    # attach username from user list
    user_map = {u["id"]: u for u in all_users}
    leaderboard = []
    for uid, data in user_pnl.items():
        user = user_map.get(uid, {})
        data["username"] = user.get("username", "Anonymous")
        data["tier"] = user.get("tier", "free")
        data["win_rate"] = _safe_pct(data["wins"], data["trades"])
        data["net_pnl"] = round(data["net_pnl"], 2)
        # mask user_id for privacy
        data["user_id"] = uid[:8] + "..."
        leaderboard.append(data)

    leaderboard.sort(key=lambda x: x["net_pnl"], reverse=True)
    return leaderboard[:50]  # top 50


def build_shared_trade_card(trade: dict, username: str = "Trader") -> dict:
    """Format a trade for the public social feed (shared results)."""
    return {
        "username": username,
        "symbol": trade.get("symbol", "?"),
        "direction": trade.get("direction", "?"),
        "pnl": trade.get("pnl", 0),
        "outcome": "win" if trade.get("pnl", 0) > 0 else "loss",
        "source": trade.get("source", "manual"),
        "time": trade.get("closed") or trade.get("opened", ""),
        "message": f"{username} {'profited' if trade.get('pnl', 0) > 0 else 'took a loss'} "
                   f"${abs(trade.get('pnl', 0)):.2f} on {trade.get('symbol', '?')} "
                   f"{trade.get('direction', '?')}",
    }
