"""
HTTP service for the live signal (internal; the x402 gateway is the public entry point).

    GET /signal/{symbol}   latest signal, or 503 while warming up / disconnected
    GET /mid/{symbol}      current mid price and sampling time (outcome of a revealed signal)

Run:  uvicorn signal_engine.app:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException

from .bybit import LiveSignals
from .model import SignalModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
MODELS_DIR = Path(__file__).resolve().parents[1] / "models"


@asynccontextmanager
async def lifespan(app: FastAPI):
    models = SignalModel.load_all(MODELS_DIR)
    if not models:
        raise RuntimeError(f"no *_60s.json models in {MODELS_DIR}; run export_model.py first")
    app.state.live = LiveSignals(models)
    task = asyncio.create_task(app.state.live.run())
    yield
    task.cancel()


app = FastAPI(title="Order book signal engine", lifespan=lifespan)


@app.get("/signal/{symbol}")
def signal(symbol: str):
    live: LiveSignals = app.state.live
    symbol = symbol.upper()
    if symbol not in live.models:
        raise HTTPException(404, f"unknown symbol; available: {sorted(live.models)}")
    sig = live.get(symbol)
    if sig is None:
        raise HTTPException(503, "signal not available yet (warming up or stream disconnected)")
    return sig


@app.get("/mid/{symbol}")
def mid(symbol: str):
    live: LiveSignals = app.state.live
    sig = live.get(symbol.upper())
    if sig is None:
        raise HTTPException(503, "mid price not available")
    return {"mid": sig["mid"], "book_ts": sig["book_ts"], "sampled_at": sig["generated_at"]}
