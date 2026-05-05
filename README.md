<<<<<<< HEAD
# Option Chain Analyzer

FastAPI dashboard that combines NSE option-chain CSV data with Yahoo Finance 2-minute candles.

## Run locally

```powershell
pip install -r requirements.txt
uvicorn main:app --reload
```

Open `http://127.0.0.1:8000`.

## Data

Place the latest NSE option-chain CSV at:

```text
data/option.csv
```

## Telegram alerts

Set these environment variables before running:

```text
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

## Render deploy

Use:

```text
Build Command: pip install -r requirements.txt
Start Command: uvicorn main:app --host 0.0.0.0 --port $PORT
```

Add environment variables on Render for Telegram if alerts are needed.
=======
# ABC
>>>>>>> ee3646ec80ce2dfe211618eeba8566a050a608e6
