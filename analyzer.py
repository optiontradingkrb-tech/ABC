from __future__ import annotations

import logging
import math
import re
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd


logger = logging.getLogger("option-chain-analyzer")


DATA_DIR = Path(__file__).resolve().parent / "data"
CSV_EXTENSIONS = {".csv", ".txt"}
PRIMARY_CSV_NAME = "option.csv"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"


@dataclass
class ColumnMap:
    ce_oi: str | None = None
    pe_oi: str | None = None
    strike: str | None = None
    ce_oi_change: str | None = None
    pe_oi_change: str | None = None


class AnalyzerError(Exception):
    """Raised when option chain data cannot be analyzed."""


def latest_csv(data_dir: Path = DATA_DIR) -> Path | None:
    data_dir.mkdir(parents=True, exist_ok=True)
    primary_file = data_dir / PRIMARY_CSV_NAME
    if primary_file.exists() and primary_file.is_file():
        return primary_file

    files = [
        path
        for path in data_dir.iterdir()
        if path.is_file() and path.suffix.lower() in CSV_EXTENSIONS
    ]
    if not files:
        return None
    return max(files, key=lambda path: path.stat().st_mtime)


def list_csv_files(data_dir: Path = DATA_DIR) -> list[Path]:
    data_dir.mkdir(parents=True, exist_ok=True)
    return sorted(
        [
            path
            for path in data_dir.iterdir()
            if path.is_file() and path.suffix.lower() in CSV_EXTENSIONS
        ],
        key=lambda path: path.stat().mtime if hasattr(path.stat(), "mtime") else path.stat().st_mtime,
    )


def save_upload(file_name: str, content: bytes, data_dir: Path = DATA_DIR) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    clean_name = Path(file_name).name or f"option_chain_{datetime.now():%Y%m%d_%H%M%S}.csv"
    if Path(clean_name).suffix.lower() not in CSV_EXTENSIONS:
        clean_name = f"{Path(clean_name).stem}.csv"
    destination = data_dir / clean_name
    if destination.exists():
        destination = data_dir / f"{Path(clean_name).stem}_{datetime.now():%Y%m%d_%H%M%S}.csv"
    destination.write_bytes(content)
    return destination


def analyze_latest(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    path = latest_csv(data_dir)
    if not path:
        return no_data_response()
    return analyze_file(path)


def analyze_combined(symbol: str = "^NSEI", data_dir: Path = DATA_DIR) -> dict[str, Any]:
    option_result = analyze_latest(data_dir)
    if option_result.get("status") != "ok":
        option_result["yahoo"] = _empty_yahoo(symbol, "CSV analysis failed, Yahoo merge skipped.")
        return option_result

    yahoo_result = analyze_yahoo_candles(symbol)
    return _merge_option_and_yahoo(option_result, yahoo_result)


def analyze_live_yahoo(symbol: str = "^NSEI") -> dict[str, Any]:
    yahoo_result = analyze_yahoo_candles(symbol)
    now = datetime.now().isoformat(timespec="seconds")
    if yahoo_result.get("status") != "ok":
        return {
            "status": "error",
            "message": yahoo_result.get("message", "Yahoo data unavailable."),
            "source_file": f"Yahoo: {symbol}",
            "source": "yahoo_live",
            "updated_at": now,
            "yahoo": yahoo_result,
        }

    signal = _yahoo_live_signal(yahoo_result)
    candles = yahoo_result.get("candles", [])
    support, resistance = _candle_support_resistance(candles)
    last_price = float(yahoo_result["last_price"])
    trade = _percent_trade(signal["direction"], last_price) if signal["direction"] in {"BUY", "SELL"} else _no_trade()

    return {
        "status": "ok",
        "source_file": f"Yahoo: {yahoo_result['symbol']}",
        "source": "yahoo_live",
        "updated_at": now,
        "metrics": {
            "pcr": 0,
            "total_ce_oi": 0,
            "total_pe_oi": 0,
            "max_ce_oi": 0,
            "max_pe_oi": 0,
            "support": support,
            "resistance": resistance,
            "atm": round(last_price, 2),
        },
        "signal": signal,
        "trade": trade,
        "smart_money": {
            "total_ce_oi_change": 0,
            "total_pe_oi_change": 0,
            "status": "Live Candle Mode",
            "buildup": [],
        },
        "chart": [],
        "yahoo": yahoo_result,
        "option_bias": {
            "bias": "Disabled",
            "pressure": "Yahoo Live",
            "strength": signal["confidence"]["score"],
        },
    }


def analyze_yahoo_candles(symbol: str = "^NSEI") -> dict[str, Any]:
    symbol = (symbol or "^NSEI").strip().upper()
    try:
        payload = _yahoo_get(symbol)
        candles = _yahoo_to_candles(payload)
        if candles.empty:
            raise AnalyzerError("Yahoo Finance returned no 2-minute candles.")
        return _build_yahoo_analysis(symbol, candles)
    except Exception as exc:
        logger.exception("Yahoo candle analysis failed for %s", symbol)
        return _empty_yahoo(symbol, str(exc))


def no_data_response() -> dict[str, Any]:
    return {
        "status": "no_data",
        "message": "No CSV files found in the data folder.",
        "source_file": None,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }


def analyze_file(path: Path) -> dict[str, Any]:
    try:
        raw = _read_csv(path)
        cleaned = _normalize_option_chain(raw)
        if cleaned.empty:
            raise AnalyzerError("CSV did not contain valid option-chain rows.")
        result = _build_analysis(cleaned, path.name)
        logger.info("Analyzed %s with %s strikes", path.name, len(cleaned))
        return result
    except Exception as exc:
        logger.exception("Analysis failed for %s", path)
        return {
            "status": "error",
            "message": str(exc),
            "source_file": path.name,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }


def run_backtest(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    files = list_csv_files(data_dir)
    if not files:
        return {
            "status": "no_data",
            "message": "No CSV files found in the data folder.",
            "total_days": 0,
            "bullish_count": 0,
            "bearish_count": 0,
            "neutral_count": 0,
            "accuracy_percent": 0,
            "files": [],
        }

    summaries: list[dict[str, Any]] = []
    for path in files:
        analysis = analyze_file(path)
        if analysis.get("status") != "ok":
            continue
        summaries.append(
            {
                "file": path.name,
                "signal": analysis["signal"]["direction"],
                "pcr": analysis["metrics"]["pcr"],
                "entry": analysis["trade"]["entry"],
                "target": analysis["trade"]["target"],
            }
        )

    bullish = sum(1 for item in summaries if item["signal"] == "Bullish")
    bearish = sum(1 for item in summaries if item["signal"] == "Bearish")
    neutral = sum(1 for item in summaries if item["signal"] == "Neutral")
    total = len(summaries)

    directional = bullish + bearish
    majority = max(bullish, bearish) if directional else 0
    accuracy = round((majority / directional) * 100, 2) if directional else 0

    return {
        "status": "ok" if total else "error",
        "message": None if total else "No valid CSV files could be analyzed.",
        "total_days": total,
        "bullish_count": bullish,
        "bearish_count": bearish,
        "neutral_count": neutral,
        "accuracy_percent": accuracy,
        "files": summaries[-20:],
    }


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise AnalyzerError(f"CSV file not found: {path.name}")

    attempts = [
        {"header": 0},
        {"header": 1},
        {"header": None},
    ]
    last_error: Exception | None = None
    best_df: pd.DataFrame | None = None
    best_score = -1
    for options in attempts:
        try:
            df = pd.read_csv(path, engine="python", on_bad_lines="skip", **options)
            df = df.dropna(how="all")
            if not df.empty:
                df.columns = [_clean_header(col) for col in df.columns]
                score = _csv_shape_score(df)
                if score > best_score:
                    best_df = df
                    best_score = score
        except Exception as exc:
            last_error = exc
    if best_df is not None:
        return best_df
    raise AnalyzerError(f"Unable to read CSV: {last_error}")


def _yahoo_get(symbol: str) -> dict[str, Any]:
    query = urllib.parse.urlencode(
        {
            "range": "1d",
            "interval": "2m",
            "includePrePost": "false",
            "events": "div,splits",
        }
    )
    url_symbol = urllib.parse.quote(symbol, safe="")
    request = urllib.request.Request(
        f"{YAHOO_CHART_URL.format(symbol=url_symbol)}?{query}",
        headers={"User-Agent": "option-chain-analyzer/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
            if _yahoo_payload_has_candles(payload):
                return payload
    except urllib.error.URLError as exc:
        raise AnalyzerError(f"Yahoo Finance request failed: {exc}") from exc

    fallback_query = urllib.parse.urlencode(
        {
            "range": "5d",
            "interval": "2m",
            "includePrePost": "false",
            "events": "div,splits",
        }
    )
    fallback_request = urllib.request.Request(
        f"{YAHOO_CHART_URL.format(symbol=url_symbol)}?{fallback_query}",
        headers={"User-Agent": "option-chain-analyzer/1.0"},
    )
    try:
        with urllib.request.urlopen(fallback_request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise AnalyzerError(f"Yahoo Finance request failed: {exc}") from exc


def _yahoo_payload_has_candles(payload: dict[str, Any]) -> bool:
    results = ((payload.get("chart") or {}).get("result") or [])
    if not results:
        return False
    timestamps = results[0].get("timestamp") or []
    quote = (((results[0].get("indicators") or {}).get("quote") or [{}])[0])
    closes = quote.get("close") or []
    return bool(timestamps and any(value is not None for value in closes))


def _yahoo_to_candles(payload: dict[str, Any]) -> pd.DataFrame:
    chart = payload.get("chart", {})
    if chart.get("error"):
        raise AnalyzerError(str(chart["error"]))
    results = chart.get("result") or []
    if not results:
        return pd.DataFrame()

    result = results[0]
    timestamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    rows = []
    for idx, timestamp in enumerate(timestamps):
        close = _value_at(quote.get("close"), idx)
        open_ = _value_at(quote.get("open"), idx)
        high = _value_at(quote.get("high"), idx)
        low = _value_at(quote.get("low"), idx)
        volume = _value_at(quote.get("volume"), idx)
        if close is None:
            continue
        rows.append(
            {
                "timestamp": int(timestamp),
                "time": datetime.fromtimestamp(int(timestamp)).isoformat(timespec="minutes"),
                "open": float(open_ if open_ is not None else close),
                "high": float(high if high is not None else close),
                "low": float(low if low is not None else close),
                "close": float(close),
                "volume": float(volume or 0),
            }
        )
    return pd.DataFrame(rows)


def _build_yahoo_analysis(symbol: str, candles: pd.DataFrame) -> dict[str, Any]:
    candles = candles.tail(120).copy()
    candles["typical_price"] = (candles["high"] + candles["low"] + candles["close"]) / 3
    if float(candles["volume"].sum()) > 0:
        candles["vwap"] = (candles["typical_price"] * candles["volume"]).cumsum() / candles["volume"].cumsum()
    else:
        candles["vwap"] = candles["typical_price"].expanding().mean()
    candles["ema9"] = candles["close"].ewm(span=9, adjust=False).mean()
    candles["ema21"] = candles["close"].ewm(span=21, adjust=False).mean()
    candles["ema_gap"] = candles["ema9"] - candles["ema21"]
    last = candles.iloc[-1]
    prev = candles.iloc[-2] if len(candles) > 1 else last
    third = candles.iloc[-3] if len(candles) > 2 else prev
    change = float(last["close"] - prev["close"])
    change_percent = round((change / prev["close"]) * 100, 3) if prev["close"] else 0
    higher_highs = float(last["high"]) > float(prev["high"]) > float(third["high"])
    lower_lows = float(last["low"]) < float(prev["low"]) < float(third["low"])

    ema_bullish = float(last["ema9"]) > float(last["ema21"])
    ema_bearish = float(last["ema9"]) < float(last["ema21"])
    price_above_vwap = float(last["close"]) > float(last["vwap"])
    price_below_vwap = float(last["close"]) < float(last["vwap"])
    recent_high = float(candles["high"].tail(6).iloc[:-1].max()) if len(candles) > 1 else float(last["high"])
    recent_low = float(candles["low"].tail(6).iloc[:-1].min()) if len(candles) > 1 else float(last["low"])
    breaks_recent_high = float(last["close"]) > recent_high
    breaks_recent_low = float(last["close"]) < recent_low

    if price_above_vwap and ema_bullish and (higher_highs or breaks_recent_high):
        trend = "Bullish"
        action = "CE Buy"
    elif price_below_vwap and ema_bearish and (lower_lows or breaks_recent_low):
        trend = "Bearish"
        action = "PE Buy"
    else:
        trend = "Neutral"
        action = "Wait"

    return {
        "status": "ok",
        "symbol": symbol,
        "trend": trend,
        "action": action,
        "last_price": round(float(last["close"]), 2),
        "change": round(change, 2),
        "change_percent": change_percent,
        "vwap": round(float(last["vwap"]), 2),
        "higher_highs": bool(higher_highs),
        "lower_lows": bool(lower_lows),
        "ema_bullish": bool(ema_bullish),
        "ema_bearish": bool(ema_bearish),
        "price_above_vwap": bool(price_above_vwap),
        "price_below_vwap": bool(price_below_vwap),
        "breaks_previous_high": bool(float(last["close"]) > float(prev["high"])),
        "breaks_previous_low": bool(float(last["close"]) < float(prev["low"])),
        "breaks_recent_high": bool(breaks_recent_high),
        "breaks_recent_low": bool(breaks_recent_low),
        "volume_spike": bool(float(prev["volume"]) <= 0 or float(last["volume"]) > float(prev["volume"])),
        "volume_available": bool(float(candles["volume"].sum()) > 0),
        "ema9": round(float(last["ema9"]), 2),
        "ema21": round(float(last["ema21"]), 2),
        "updated_at": str(last["time"]),
        "candles": [
            {
                "timestamp": int(row.timestamp),
                "time": row.time,
                "open": round(float(row.open), 2),
                "high": round(float(row.high), 2),
                "low": round(float(row.low), 2),
                "close": round(float(row.close), 2),
                "volume": _safe_int(row.volume),
            }
            for row in candles.tail(60).itertuples(index=False)
        ],
    }


def _merge_option_and_yahoo(option_result: dict[str, Any], yahoo_result: dict[str, Any]) -> dict[str, Any]:
    option_result["source"] = "csv_yahoo"
    option_result["yahoo"] = yahoo_result
    option_bias = _option_chain_bias(option_result)

    if yahoo_result.get("status") != "ok":
        option_result["signal"] = _final_signal(
            signal="NO TRADE",
            confidence=0,
            reason=f"Yahoo candle data unavailable: {yahoo_result.get('message')}.",
        )
        option_result["trade"] = _no_trade()
        option_result["option_bias"] = option_bias
        return option_result

    candle_trend = yahoo_result["trend"]
    last_price = yahoo_result["last_price"]

    option_result["option_bias"] = option_bias
    allowed = (
        candle_trend in {"Bullish", "Bearish"}
        and option_bias["bias"] in {candle_trend, "Neutral"}
        and option_bias["pressure"] == candle_trend
        and option_bias["strength"] >= 55
    )
    buy_entry = (
        allowed
        and candle_trend == "Bullish"
        and (yahoo_result["breaks_previous_high"] or yahoo_result["breaks_recent_high"])
        and yahoo_result["volume_spike"]
    )
    sell_entry = (
        allowed
        and candle_trend == "Bearish"
        and (yahoo_result["breaks_previous_low"] or yahoo_result["breaks_recent_low"])
        and yahoo_result["volume_spike"]
    )

    if buy_entry:
        confidence = _rule_confidence(option_result, yahoo_result, option_bias, "BUY")
        option_result["signal"] = _final_signal(
            signal="BUY",
            confidence=confidence,
            reason="Trend, option-chain bias, breakout, and volume filter are aligned.",
        )
        option_result["trade"] = _percent_trade("BUY", last_price)
    elif sell_entry:
        confidence = _rule_confidence(option_result, yahoo_result, option_bias, "SELL")
        option_result["signal"] = _final_signal(
            signal="SELL",
            confidence=confidence,
            reason="Trend, option-chain bias, breakdown, and volume filter are aligned.",
        )
        option_result["trade"] = _percent_trade("SELL", last_price)
    else:
        reason = _no_trade_reason(candle_trend, option_bias, yahoo_result)
        option_result["signal"] = _final_signal(signal="NO TRADE", confidence=0, reason=reason)
        option_result["trade"] = _no_trade()
    return option_result


def _option_chain_bias(option_result: dict[str, Any]) -> dict[str, Any]:
    pcr = float(option_result["metrics"]["pcr"])
    ce_change = float(option_result["smart_money"]["total_ce_oi_change"])
    pe_change = float(option_result["smart_money"]["total_pe_oi_change"])
    call_oi_increasing = ce_change > 0
    put_oi_increasing = pe_change > 0

    ce_oi = float(option_result["metrics"]["total_ce_oi"])
    pe_oi = float(option_result["metrics"]["total_pe_oi"])
    pcr_edge = abs(pcr - 1)
    oi_change_total = max(abs(ce_change) + abs(pe_change), 1)
    pe_change_share = abs(pe_change) / oi_change_total
    ce_change_share = abs(ce_change) / oi_change_total
    oi_total = max(ce_oi + pe_oi, 1)
    pe_oi_share = pe_oi / oi_total
    ce_oi_share = ce_oi / oi_total

    bullish_strength = 35
    bearish_strength = 35
    bullish_strength += min(25, int(max(0, 1 - pcr) * 120))
    bearish_strength += min(25, int(max(0, pcr - 1) * 120))
    bullish_strength += min(25, int(max(0, pe_change_share - 0.5) * 100))
    bearish_strength += min(25, int(max(0, ce_change_share - 0.5) * 100))
    bullish_strength += min(15, int(max(0, pe_oi_share - 0.5) * 80))
    bearish_strength += min(15, int(max(0, ce_oi_share - 0.5) * 80))

    pressure = "Neutral"
    strength = max(bullish_strength, bearish_strength)
    if bullish_strength >= bearish_strength + 6 and put_oi_increasing:
        pressure = "Bullish"
        strength = bullish_strength
    elif bearish_strength >= bullish_strength + 6 and call_oi_increasing:
        pressure = "Bearish"
        strength = bearish_strength

    if pcr > 1.2 and call_oi_increasing:
        bias = "Bearish"
    elif pcr < 0.8 and put_oi_increasing:
        bias = "Bullish"
    else:
        bias = "Neutral"

    return {
        "bias": bias,
        "pressure": pressure,
        "strength": max(0, min(100, int(strength))),
        "pcr": pcr,
        "call_oi_increasing": call_oi_increasing,
        "put_oi_increasing": put_oi_increasing,
        "bullish_strength": max(0, min(100, int(bullish_strength))),
        "bearish_strength": max(0, min(100, int(bearish_strength))),
    }


def _final_signal(signal: str, confidence: int, reason: str) -> dict[str, Any]:
    if signal == "BUY":
        color = "green"
        action = "BUY"
    elif signal == "SELL":
        color = "red"
        action = "SELL"
    else:
        color = "amber"
        action = "NO TRADE"
    return {
        "direction": signal,
        "action": action,
        "color": color,
        "confidence": {"label": _confidence_name(confidence), "score": confidence, "reasons": [reason]},
        "reason": reason,
    }


def _rule_confidence(
    option_result: dict[str, Any],
    yahoo_result: dict[str, Any],
    option_bias: dict[str, Any],
    signal: str,
) -> int:
    score = 55
    pcr = float(option_result["metrics"]["pcr"])
    if signal == "BUY":
        score += min(15, int(max(0, 0.8 - pcr) * 100))
    if signal == "SELL":
        score += min(15, int(max(0, pcr - 1.2) * 100))
    score += min(18, max(0, int(option_bias.get("strength", 50)) - 55))
    if yahoo_result.get("volume_spike"):
        score += 10 if yahoo_result.get("volume_available") else 4
    if abs(float(yahoo_result["last_price"]) - float(yahoo_result["vwap"])) / float(yahoo_result["last_price"]) > 0.001:
        score += 8
    return max(0, min(100, score))


def _confidence_name(score: int) -> str:
    if score >= 75:
        return "High"
    if score >= 55:
        return "Medium"
    return "Low"


def _percent_trade(signal: str, entry: float) -> dict[str, Any]:
    if signal == "BUY":
        stop_loss = entry * (1 - 0.003)
        target = entry * (1 + 0.006)
    else:
        stop_loss = entry * (1 + 0.003)
        target = entry * (1 - 0.006)
    return {
        "entry": round(entry, 2),
        "stop_loss": round(stop_loss, 2),
        "target": round(target, 2),
        "target_points": "0.6%",
        "stop_loss_points": "0.3%",
        "hold_time": "5-15 min",
        "style": "Rule-based Yahoo Live Scalping",
        "action": signal,
    }


def _no_trade() -> dict[str, Any]:
    return {
        "entry": "NO TRADE",
        "stop_loss": "NO TRADE",
        "target": "NO TRADE",
        "target_points": "Minimum RR 1:2",
        "stop_loss_points": "0.25%-0.4%",
        "hold_time": "Wait",
        "style": "Rule-based Yahoo Live Scalping",
        "action": "NO TRADE",
    }


def _no_trade_reason(candle_trend: str, option_bias: dict[str, Any], yahoo_result: dict[str, Any]) -> str:
    if candle_trend == "Neutral":
        return "NO TRADE: price/VWAP and higher-high/lower-low trend condition is not valid."
    if option_bias["pressure"] == "Neutral" or option_bias["strength"] < 55:
        return "NO TRADE: option-chain pressure is not strong enough for high-probability confluence."
    if candle_trend != option_bias["bias"]:
        if option_bias["bias"] in {"Bullish", "Bearish"}:
            return "NO TRADE: strict PCR bias and candle trend are opposite or not aligned."
    if candle_trend != option_bias["pressure"]:
        return "NO TRADE: EMA/VWAP trend and option-chain pressure are not aligned."
    if candle_trend == "Bullish" and not (yahoo_result["breaks_previous_high"] or yahoo_result["breaks_recent_high"]):
        return "NO TRADE: price has not broken previous/recent 2-minute high."
    if candle_trend == "Bearish" and not (yahoo_result["breaks_previous_low"] or yahoo_result["breaks_recent_low"]):
        return "NO TRADE: price has not broken previous/recent 2-minute low."
    if not yahoo_result["volume_spike"]:
        return "NO TRADE: volume spike confirmation missing."
    return "NO TRADE: mandatory confluence filter failed."


def _empty_yahoo(symbol: str, message: str) -> dict[str, Any]:
    return {
        "status": "error",
        "symbol": symbol,
        "message": message,
        "trend": "Unavailable",
        "candles": [],
    }


def _value_at(values: list[Any] | None, index: int) -> Any:
    if not values or index >= len(values):
        return None
    return values[index]


def _yahoo_live_signal(yahoo: dict[str, Any]) -> dict[str, Any]:
    candles = yahoo.get("candles", [])
    if len(candles) < 8:
        return _final_signal("NO TRADE", 0, "NO TRADE: not enough Yahoo candles.")

    last = candles[-1]
    prev = candles[-2]
    last_price = float(yahoo["last_price"])
    vwap = float(yahoo["vwap"])
    ema9 = float(yahoo["ema9"])
    ema21 = float(yahoo["ema21"])
    price_distance = abs(last_price - vwap) / max(last_price, 1)
    green = float(last["close"]) >= float(last["open"])
    red = float(last["close"]) <= float(last["open"])
    recent_high = max(float(row["high"]) for row in candles[-8:-1])
    recent_low = min(float(row["low"]) for row in candles[-8:-1])

    buy_score = 0
    sell_score = 0

    if last_price > vwap:
        buy_score += 25
    if last_price < vwap:
        sell_score += 25
    if ema9 > ema21:
        buy_score += 25
    if ema9 < ema21:
        sell_score += 25
    if float(last["close"]) > float(prev["high"]) or float(last["close"]) > recent_high:
        buy_score += 18
    if float(last["close"]) < float(prev["low"]) or float(last["close"]) < recent_low:
        sell_score += 18
    if green:
        buy_score += 8
    if red:
        sell_score += 8
    if 0.0005 <= price_distance <= 0.005:
        if last_price > vwap:
            buy_score += 10
        if last_price < vwap:
            sell_score += 10
    if yahoo.get("higher_highs"):
        buy_score += 7
    if yahoo.get("lower_lows"):
        sell_score += 7
    if yahoo.get("volume_spike"):
        if yahoo.get("volume_available"):
            buy_score += 4
            sell_score += 4
        else:
            buy_score += 2
            sell_score += 2

    buy_blocked = last_price < vwap or ema9 < ema21
    sell_blocked = last_price > vwap or ema9 > ema21

    if buy_score >= 70 and not buy_blocked and buy_score >= sell_score + 10:
        return _final_signal(
            "BUY",
            min(95, buy_score),
            f"BUY: price above VWAP, EMA9 above EMA21, breakout score {buy_score}.",
        )
    if sell_score >= 70 and not sell_blocked and sell_score >= buy_score + 10:
        return _final_signal(
            "SELL",
            min(95, sell_score),
            f"SELL: price below VWAP, EMA9 below EMA21, breakdown score {sell_score}.",
        )

    return _final_signal(
        "NO TRADE",
        max(buy_score, sell_score),
        f"NO TRADE: high-probability threshold not met. BUY score {buy_score}, SELL score {sell_score}.",
    )


def _candle_support_resistance(candles: list[dict[str, Any]]) -> tuple[float, float]:
    if not candles:
        return 0, 0
    recent = candles[-60:]
    support = min(float(row["low"]) for row in recent)
    resistance = max(float(row["high"]) for row in recent)
    return round(support, 2), round(resistance, 2)


def _csv_shape_score(df: pd.DataFrame) -> int:
    headers = " ".join(_clean_header(col).lower() for col in df.columns)
    row_sample = " ".join(
        _clean_header(value).lower()
        for _, row in df.head(5).iterrows()
        for value in row.tolist()
    )
    text = f"{headers} {row_sample}"
    score = len(df.columns)
    if "strike" in text:
        score += 100
    if "oi" in text or "open interest" in text:
        score += 50
    if "chng" in text or "change" in text:
        score += 20
    return score


def _normalize_option_chain(df: pd.DataFrame) -> pd.DataFrame:
    df = _promote_header_if_needed(df)
    columns = _detect_columns(df)
    if not columns.strike:
        raise AnalyzerError("Could not find Strike Price column.")
    if not columns.ce_oi or not columns.pe_oi:
        raise AnalyzerError("Could not find both CE OI and PE OI columns.")

    normalized = pd.DataFrame(
        {
            "strike": _to_number_series(df[columns.strike]),
            "ce_oi": _to_number_series(df[columns.ce_oi]),
            "pe_oi": _to_number_series(df[columns.pe_oi]),
            "ce_oi_change": _to_number_series(df[columns.ce_oi_change])
            if columns.ce_oi_change
            else 0,
            "pe_oi_change": _to_number_series(df[columns.pe_oi_change])
            if columns.pe_oi_change
            else 0,
        }
    )
    normalized = normalized.dropna(subset=["strike"])
    normalized = normalized.fillna(0)
    normalized = normalized.groupby("strike", as_index=False).sum()
    normalized = normalized.sort_values("strike").reset_index(drop=True)
    normalized = normalized[(normalized["ce_oi"] > 0) | (normalized["pe_oi"] > 0)]
    return normalized


def _promote_header_if_needed(df: pd.DataFrame) -> pd.DataFrame:
    joined_columns = " ".join(str(col).lower() for col in df.columns)
    if "strike" in joined_columns and ("oi" in joined_columns or "open interest" in joined_columns):
        return df

    sample_rows = min(8, len(df))
    for idx in range(sample_rows):
        row_values = [_clean_header(value) for value in df.iloc[idx].tolist()]
        row_text = " ".join(row_values).lower()
        if "strike" in row_text and ("oi" in row_text or "open interest" in row_text):
            promoted = df.iloc[idx + 1 :].copy()
            promoted.columns = _dedupe_headers(row_values)
            return promoted.dropna(how="all")
    return df


def _detect_columns(df: pd.DataFrame) -> ColumnMap:
    headers = [_clean_header(col) for col in df.columns]
    lower_headers = [header.lower() for header in headers]
    column_map = ColumnMap()

    for original, header in zip(df.columns, lower_headers):
        if not column_map.strike and "strike" in header:
            column_map.strike = original
            break

    if _looks_like_nse_wide_table(lower_headers):
        strike_idx = lower_headers.index(next(header for header in lower_headers if "strike" in header))
        left = list(enumerate(lower_headers[:strike_idx]))
        right = list(enumerate(lower_headers[strike_idx + 1 :], start=strike_idx + 1))

        ce_candidates = _side_candidates(left, prefer_ce=True)
        pe_candidates = _side_candidates(right, prefer_ce=False)
        column_map.ce_oi = _column_at(df, ce_candidates.get("oi"))
        column_map.pe_oi = _column_at(df, pe_candidates.get("oi"))
        column_map.ce_oi_change = _column_at(df, ce_candidates.get("change"))
        column_map.pe_oi_change = _column_at(df, pe_candidates.get("change"))
        return column_map

    for original, header in zip(df.columns, lower_headers):
        side = _side_from_header(header)
        if _is_oi_change_header(header):
            if side == "ce" and not column_map.ce_oi_change:
                column_map.ce_oi_change = original
            elif side == "pe" and not column_map.pe_oi_change:
                column_map.pe_oi_change = original
        elif _is_oi_header(header):
            if side == "ce" and not column_map.ce_oi:
                column_map.ce_oi = original
            elif side == "pe" and not column_map.pe_oi:
                column_map.pe_oi = original

    if not column_map.ce_oi or not column_map.pe_oi:
        oi_columns = [
            original
            for original, header in zip(df.columns, lower_headers)
            if _is_oi_header(header) and not _is_oi_change_header(header)
        ]
        strike_index = list(df.columns).index(column_map.strike) if column_map.strike in df.columns else -1
        if len(oi_columns) >= 2 and strike_index >= 0:
            before = [col for col in oi_columns if list(df.columns).index(col) < strike_index]
            after = [col for col in oi_columns if list(df.columns).index(col) > strike_index]
            if before and not column_map.ce_oi:
                column_map.ce_oi = before[-1]
            if after and not column_map.pe_oi:
                column_map.pe_oi = after[0]

    return column_map


def _build_analysis(df: pd.DataFrame, source_file: str) -> dict[str, Any]:
    total_ce_oi = float(df["ce_oi"].sum())
    total_pe_oi = float(df["pe_oi"].sum())
    total_ce_change = float(df["ce_oi_change"].sum())
    total_pe_change = float(df["pe_oi_change"].sum())
    pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi else 0
    smart_money = _smart_money(total_ce_change, total_pe_change)

    resistance_row = df.loc[df["ce_oi"].idxmax()]
    support_row = df.loc[df["pe_oi"].idxmax()]
    resistance = int(resistance_row["strike"])
    support = int(support_row["strike"])
    midpoint = (support + resistance) / 2
    atm = int(df.iloc[(df["strike"] - midpoint).abs().idxmin()]["strike"])

    if pcr > 1:
        direction = "Bullish"
        action = "CE Buy"
        color = "green"
        stop_loss = atm - 15
        target = f"{atm + 30}-{atm + 50}"
    elif pcr < 1:
        direction = "Bearish"
        action = "PE Buy"
        color = "red"
        stop_loss = atm + 15
        target = f"{atm - 30}-{atm - 50}"
    else:
        direction = "Neutral"
        action = "Wait"
        color = "amber"
        stop_loss = atm
        target = atm

    confidence = _confidence_label(
        direction=direction,
        pcr=pcr,
        total_ce_oi=total_ce_oi,
        total_pe_oi=total_pe_oi,
        total_ce_change=total_ce_change,
        total_pe_change=total_pe_change,
        smart_money=smart_money,
    )
    buildup = _buildup(df)

    chart_rows = [
        {
            "strike": int(row.strike),
            "ce_oi": _safe_int(row.ce_oi),
            "pe_oi": _safe_int(row.pe_oi),
            "ce_oi_change": _safe_int(row.ce_oi_change),
            "pe_oi_change": _safe_int(row.pe_oi_change),
            "is_support": int(row.strike) == support,
            "is_resistance": int(row.strike) == resistance,
            "is_atm": int(row.strike) == atm,
        }
        for row in df.itertuples(index=False)
    ]

    return {
        "status": "ok",
        "source_file": source_file,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "metrics": {
            "pcr": pcr,
            "total_ce_oi": _safe_int(total_ce_oi),
            "total_pe_oi": _safe_int(total_pe_oi),
            "max_ce_oi": _safe_int(resistance_row["ce_oi"]),
            "max_pe_oi": _safe_int(support_row["pe_oi"]),
            "support": support,
            "resistance": resistance,
            "atm": atm,
        },
        "signal": {
            "direction": direction,
            "action": action,
            "color": color,
            "confidence": confidence,
            "reason": f"Scalping bias: PCR {pcr}, {smart_money.lower()}, confidence {confidence['label'].lower()}.",
        },
        "trade": {
            "entry": atm,
            "stop_loss": int(stop_loss),
            "target": target,
            "target_points": "30-50 pts",
            "stop_loss_points": "15 pts",
            "hold_time": "5-15 min",
            "style": "Scalping",
        },
        "smart_money": {
            "total_ce_oi_change": _safe_int(total_ce_change),
            "total_pe_oi_change": _safe_int(total_pe_change),
            "status": smart_money,
            "buildup": buildup,
        },
        "chart": chart_rows,
    }


def _confidence_label(
    direction: str,
    pcr: float,
    total_ce_oi: float,
    total_pe_oi: float,
    total_ce_change: float,
    total_pe_change: float,
    smart_money: str,
) -> dict[str, Any]:
    if direction == "Neutral":
        return {"label": "Low", "score": 35, "reasons": ["PCR is neutral"]}

    score = 40
    pcr_edge = abs(pcr - 1)
    score += min(25, int(pcr_edge * 90))

    oi_total = max(total_ce_oi + total_pe_oi, 1)
    oi_dominance = abs(total_pe_oi - total_ce_oi) / oi_total
    score += min(18, int(oi_dominance * 100))

    change_total = max(abs(total_ce_change) + abs(total_pe_change), 1)
    change_dominance = abs(total_pe_change - total_ce_change) / change_total
    score += min(12, int(change_dominance * 35))

    if direction == "Bullish" and smart_money == "Smart Money BUYING":
        score += 10
    if direction == "Bearish" and smart_money == "Smart Money SELLING":
        score += 10

    score = max(1, min(score, 95))
    if score >= 75:
        label = "High"
    elif score >= 55:
        label = "Medium"
    else:
        label = "Low"

    return {
        "label": label,
        "score": score,
        "reasons": [
            f"PCR edge {round(pcr_edge, 2)}",
            f"OI dominance {round(oi_dominance * 100, 1)}%",
            smart_money,
        ],
    }


def _smart_money(total_ce_change: float, total_pe_change: float) -> str:
    if total_pe_change > total_ce_change:
        return "Smart Money BUYING"
    if total_ce_change > total_pe_change:
        return "Smart Money SELLING"
    return "Smart Money NEUTRAL"


def _buildup(df: pd.DataFrame) -> list[dict[str, Any]]:
    rows = []
    focus = df[(df["ce_oi_change"].abs() > 0) | (df["pe_oi_change"].abs() > 0)]
    focus = focus.assign(change_score=(focus["ce_oi_change"].abs() + focus["pe_oi_change"].abs()))
    focus = focus.sort_values("change_score", ascending=False).head(8)

    for row in focus.itertuples(index=False):
        ce_change = float(row.ce_oi_change)
        pe_change = float(row.pe_oi_change)
        if pe_change > ce_change and pe_change > 0:
            label = "Put writing / bullish buildup"
        elif ce_change > pe_change and ce_change > 0:
            label = "Call writing / bearish buildup"
        elif pe_change < 0 and ce_change > 0:
            label = "Long unwinding pressure"
        else:
            label = "Mixed activity"
        rows.append(
            {
                "strike": int(row.strike),
                "ce_oi_change": _safe_int(ce_change),
                "pe_oi_change": _safe_int(pe_change),
                "label": label,
            }
        )
    return rows


def _side_candidates(candidates: list[tuple[int, str]], prefer_ce: bool) -> dict[str, int | None]:
    oi_indexes = [idx for idx, header in candidates if _is_oi_header(header)]
    change_indexes = [idx for idx, header in candidates if _is_oi_change_header(header)]
    if prefer_ce:
        return {
            "oi": oi_indexes[-1] if oi_indexes else None,
            "change": change_indexes[-1] if change_indexes else None,
        }
    return {
        "oi": oi_indexes[0] if oi_indexes else None,
        "change": change_indexes[0] if change_indexes else None,
    }


def _looks_like_nse_wide_table(headers: list[str]) -> bool:
    strike_indexes = [idx for idx, header in enumerate(headers) if "strike" in header]
    if not strike_indexes:
        return False
    strike_idx = strike_indexes[0]
    return strike_idx > 0 and strike_idx < len(headers) - 1


def _column_at(df: pd.DataFrame, index: int | None) -> Any | None:
    if index is None:
        return None
    return df.columns[index]


def _side_from_header(header: str) -> str | None:
    compact = re.sub(r"[^a-z]", "", header.lower())
    if "call" in compact or compact.startswith("ce") or compact.endswith("ce"):
        return "ce"
    if "put" in compact or compact.startswith("pe") or compact.endswith("pe"):
        return "pe"
    return None


def _is_oi_header(header: str) -> bool:
    normalized = header.lower()
    if "change" in normalized or "chg" in normalized or "chng" in normalized or "volume" in normalized:
        return False
    compact = re.sub(r"[^a-z]", "", normalized)
    return (
        normalized in {"oi", "open interest"}
        or normalized.startswith("oi_")
        or compact == "oi"
        or "open interest" in normalized
        or re.search(r"\boi\b", normalized) is not None
    )


def _is_oi_change_header(header: str) -> bool:
    normalized = header.lower()
    compact = re.sub(r"[^a-z]", "", normalized)
    has_oi = "open interest" in normalized or "oi" in compact
    has_change = "change" in normalized or "chg" in normalized or "chng" in normalized or "change in oi" in normalized
    return has_oi and has_change


def _to_number_series(series: pd.Series | int | float) -> pd.Series:
    if isinstance(series, (int, float)):
        return pd.Series(series)
    return series.map(_to_number)


def _to_number(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, float) and math.isnan(value):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip()
    if not text or text in {"-", "--", "nan", "NaN"}:
        return 0.0

    negative = text.startswith("(") and text.endswith(")")
    text = text.replace(",", "").replace("%", "")
    text = re.sub(r"[^\d.\-]", "", text)
    if text in {"", "-", ".", "-."}:
        return 0.0
    number = float(text)
    return -number if negative else number


def _clean_header(value: Any) -> str:
    text = str(value).strip()
    text = re.sub(r"\s+", " ", text)
    text = text.replace("\n", " ")
    if text.lower().startswith("unnamed"):
        return ""
    return text


def _dedupe_headers(headers: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    result = []
    for header in headers:
        key = header or "column"
        counts[key] = counts.get(key, 0) + 1
        result.append(key if counts[key] == 1 else f"{key}_{counts[key]}")
    return result


def _safe_int(value: Any) -> int:
    try:
        return int(round(float(value)))
    except Exception:
        return 0
