"""Bybit public WebSocket client: maintains one order book per symbol and samples it once per second."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone

import websockets

from .book import OrderBook
from .features import FeatureState
from .model import SignalModel

URL = "wss://stream.bybit.com/v5/public/linear"
DEPTH = 200
PING_EVERY_S = 20
STALE_AFTER_S = 5

log = logging.getLogger("signal_engine")


class LiveSignals:
    def __init__(self, models: dict[str, SignalModel]) -> None:
        self.models = models
        self.books = {s: OrderBook() for s in models}
        self.states = {s: FeatureState() for s in models}
        self.latest: dict[str, dict] = {}

    async def run(self) -> None:
        await asyncio.gather(self._stream_forever(), self._sample_forever())

    async def _stream_forever(self) -> None:
        topics = [f"orderbook.{DEPTH}.{s}" for s in self.models]
        while True:
            try:
                async with websockets.connect(URL, ping_interval=None, max_size=2**23) as ws:
                    await ws.send(json.dumps({"op": "subscribe", "args": topics}))
                    log.info("connected, subscribed to %s", ", ".join(topics))
                    pinger = asyncio.create_task(self._ping(ws))
                    try:
                        async for raw in ws:
                            self._on_message(json.loads(raw))
                    finally:
                        pinger.cancel()
            except Exception as exc:  # reconnect on any network error
                log.warning("stream error: %s; reconnecting in 3 s", exc)
            for book, state in zip(self.books.values(), self.states.values()):
                book.ready = False
                state.history.clear()
            await asyncio.sleep(3)

    @staticmethod
    async def _ping(ws) -> None:
        while True:
            await asyncio.sleep(PING_EVERY_S)
            await ws.send(json.dumps({"op": "ping"}))

    def _on_message(self, msg: dict) -> None:
        topic = msg.get("topic", "")
        if not topic.startswith("orderbook."):
            return
        symbol = topic.rsplit(".", 1)[-1]
        if symbol in self.books:
            self.books[symbol].apply(msg["type"], msg["data"], int(msg["ts"]))

    async def _sample_forever(self) -> None:
        while True:
            await asyncio.sleep(1 - (time.time() % 1))     # align to the second
            now = time.time()
            for symbol, book in self.books.items():
                if now - book.last_ts_ms / 1000 > STALE_AFTER_S:
                    continue
                top = book.top()
                if top is None:
                    continue
                raw = self.states[symbol].update(top)
                if raw is None:
                    continue
                model = self.models[symbol]
                self.latest[symbol] = {
                    "symbol": symbol,
                    "horizon_s": model.horizon_s,
                    **model.predict(raw),
                    "mid": self.states[symbol].mid,
                    "book_ts": datetime.fromtimestamp(book.last_ts_ms / 1000, timezone.utc).isoformat(),
                    "generated_at": datetime.fromtimestamp(int(now), timezone.utc).isoformat(),
                    "model": model.spec["model"],
                }

    def get(self, symbol: str) -> dict | None:
        sig = self.latest.get(symbol)
        if sig is None:
            return None
        age = time.time() - datetime.fromisoformat(sig["generated_at"]).timestamp()
        return sig if age <= STALE_AFTER_S else None
