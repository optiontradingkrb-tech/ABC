from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("SIGNAL_DB_PATH", BASE_DIR / "data" / "signals.db"))
MAX_DAILY_SIGNALS = int(os.getenv("MAX_DAILY_SIGNALS", "5"))


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                entry REAL NOT NULL,
                stop_loss REAL NOT NULL,
                target REAL NOT NULL,
                confidence INTEGER NOT NULL,
                reason TEXT,
                status TEXT NOT NULL DEFAULT 'OPEN',
                result TEXT,
                exit_price REAL,
                exit_reason TEXT,
                created_at TEXT NOT NULL,
                closed_at TEXT,
                signal_key TEXT NOT NULL UNIQUE
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_signals_created_at ON signals(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_signals_status ON signals(status)")


def process_analysis_signal(analysis: dict[str, Any]) -> dict[str, Any]:
    init_db()
    symbol = analysis.get("yahoo", {}).get("symbol", "^NSEI")
    last_price = _as_float(analysis.get("yahoo", {}).get("last_price"))
    if last_price:
        _update_open_signals(symbol, last_price)

    signal = analysis.get("signal", {}).get("direction")
    if signal not in {"BUY", "SELL"}:
        analysis["signal_tracking"] = daily_signal_stats()
        return analysis

    today_count = daily_signal_stats().get("total", 0)
    if today_count >= MAX_DAILY_SIGNALS:
        analysis["signal"] = {
            "direction": "NO TRADE",
            "action": "NO TRADE",
            "color": "amber",
            "confidence": {"label": "Low", "score": 0, "reasons": ["Daily max trade limit reached."]},
            "reason": f"NO TRADE: daily max signal limit reached ({MAX_DAILY_SIGNALS}).",
        }
        analysis["trade"] = _no_trade_payload()
        analysis["signal_tracking"] = daily_signal_stats()
        return analysis

    saved = _save_signal(analysis, symbol)
    analysis["telegram_alert_required"] = bool(saved)
    analysis["saved_signal"] = saved
    analysis["signal_tracking"] = daily_signal_stats()
    return analysis


def daily_signal_stats(day: str | None = None) -> dict[str, Any]:
    init_db()
    day = day or datetime.now().date().isoformat()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM signals
            WHERE substr(created_at, 1, 10) = ?
            ORDER BY created_at DESC
            """,
            (day,),
        ).fetchall()

    signals = [_row_to_dict(row) for row in rows]
    wins = sum(1 for row in signals if row["result"] == "WIN")
    losses = sum(1 for row in signals if row["result"] == "LOSS")
    open_count = sum(1 for row in signals if row["status"] == "OPEN")
    total_closed = wins + losses
    accuracy = round((wins / total_closed) * 100, 2) if total_closed else 0

    return {
        "date": day,
        "total": len(signals),
        "wins": wins,
        "losses": losses,
        "open": open_count,
        "accuracy_percent": accuracy,
        "max_daily_signals": MAX_DAILY_SIGNALS,
        "signals": signals[:25],
    }


def _save_signal(analysis: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    trade = analysis.get("trade", {})
    side = analysis.get("signal", {}).get("direction")
    entry = _as_float(trade.get("entry"))
    stop_loss = _as_float(trade.get("stop_loss"))
    target = _as_float(trade.get("target"))
    confidence = int(analysis.get("signal", {}).get("confidence", {}).get("score", 0))
    reason = analysis.get("signal", {}).get("reason", "")

    if not all([entry, stop_loss, target]) or side not in {"BUY", "SELL"}:
        return None

    now = datetime.now().isoformat(timespec="seconds")
    signal_key = f"{datetime.now().date().isoformat()}:{symbol}:{side}:{round(entry, 1)}"

    with _connect() as conn:
        existing = conn.execute("SELECT * FROM signals WHERE signal_key = ?", (signal_key,)).fetchone()
        if existing:
            return None
        conn.execute(
            """
            INSERT INTO signals (
                symbol, side, entry, stop_loss, target, confidence, reason, created_at, signal_key
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (symbol, side, entry, stop_loss, target, confidence, reason, now, signal_key),
        )
        row = conn.execute("SELECT * FROM signals WHERE signal_key = ?", (signal_key,)).fetchone()
    return _row_to_dict(row)


def _update_open_signals(symbol: str, current_price: float) -> None:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM signals WHERE symbol = ? AND status = 'OPEN'",
            (symbol,),
        ).fetchall()
        for row in rows:
            signal = _row_to_dict(row)
            result = None
            exit_reason = None
            if signal["side"] == "BUY":
                if current_price >= signal["target"]:
                    result = "WIN"
                    exit_reason = "Target hit"
                elif current_price <= signal["stop_loss"]:
                    result = "LOSS"
                    exit_reason = "Stop loss hit"
            elif signal["side"] == "SELL":
                if current_price <= signal["target"]:
                    result = "WIN"
                    exit_reason = "Target hit"
                elif current_price >= signal["stop_loss"]:
                    result = "LOSS"
                    exit_reason = "Stop loss hit"

            if result:
                conn.execute(
                    """
                    UPDATE signals
                    SET status = 'CLOSED', result = ?, exit_price = ?, exit_reason = ?, closed_at = ?
                    WHERE id = ?
                    """,
                    (
                        result,
                        current_price,
                        exit_reason,
                        datetime.now().isoformat(timespec="seconds"),
                        signal["id"],
                    ),
                )


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    for key in ("entry", "stop_loss", "target", "exit_price"):
        if data.get(key) is not None:
            data[key] = round(float(data[key]), 2)
    return data


def _as_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _no_trade_payload() -> dict[str, Any]:
    return {
        "entry": "NO TRADE",
        "stop_loss": "NO TRADE",
        "target": "NO TRADE",
        "target_points": "Minimum RR 1:2",
        "stop_loss_points": "0.25%-0.4%",
        "hold_time": "Wait",
        "style": "Rule-based CSV + Yahoo Scalping",
        "action": "NO TRADE",
    }
