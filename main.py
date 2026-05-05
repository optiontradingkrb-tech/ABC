from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from analyzer import DATA_DIR, analyze_live_yahoo, run_backtest, save_upload
from database import daily_signal_stats, init_db, process_analysis_signal
from notifier import send_signal_alert


BASE_DIR = Path(__file__).resolve().parent

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("option-chain-app")

app = FastAPI(
    title="Option Chain Analyzer",
    description="CSV-based NSE option chain analyzer with PCR, support/resistance, signals, charts, and backtesting.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


@app.on_event("startup")
async def startup() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    logger.info("Option Chain Analyzer ready. Watching %s", DATA_DIR)


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "index.html")


@app.post("/upload")
async def upload(file: UploadFile = File(...)) -> dict:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")
    if not file.filename.lower().endswith((".csv", ".txt")):
        raise HTTPException(status_code=400, detail="Only CSV/TXT option-chain files are supported.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    saved = save_upload(file.filename, content)
    logger.info("Uploaded %s", saved.name)
    return {"status": "ok", "message": "File uploaded successfully.", "file": saved.name}


@app.get("/analyze")
async def analyze(symbol: str = "^NSEI") -> dict:
    analysis = process_analysis_signal(analyze_live_yahoo(symbol=symbol))
    if analysis.get("telegram_alert_required"):
        send_signal_alert(analysis.get("saved_signal"))
    return analysis


@app.get("/backtest")
async def backtest() -> dict:
    return run_backtest()


@app.get("/signals/today")
async def today_signals() -> dict:
    return daily_signal_stats()
