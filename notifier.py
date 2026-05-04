from __future__ import annotations

import logging
import os
import urllib.parse
import urllib.request
from typing import Any


logger = logging.getLogger("telegram-notifier")


def send_signal_alert(signal: dict[str, Any] | None) -> bool:
    if not signal:
        return False

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False

    text = _format_signal(signal)
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            return 200 <= response.status < 300
    except Exception as exc:
        logger.warning("Telegram alert failed: %s", exc)
        return False


def _format_signal(signal: dict[str, Any]) -> str:
    return "\n".join(
        [
            "Option Chain Analyzer Signal",
            f"Symbol: {signal['symbol']}",
            f"Side: {signal['side']}",
            f"Entry: {signal['entry']}",
            f"SL: {signal['stop_loss']}",
            f"Target: {signal['target']}",
            f"Confidence: {signal['confidence']}%",
            f"Time: {signal['created_at']}",
        ]
    )
