"""Level-2 order book maintained from Bybit snapshot and delta messages."""

from __future__ import annotations

import heapq

import numpy as np

N_LEVELS = 10


class OrderBook:
    def __init__(self) -> None:
        self.bids: dict[float, float] = {}
        self.asks: dict[float, float] = {}
        self.ready = False
        self.last_ts_ms = 0

    def apply(self, msg_type: str, data: dict, ts_ms: int) -> None:
        """Apply one message; a snapshot (or update id 1) replaces the book."""
        if msg_type == "snapshot" or data.get("u") == 1:
            self.bids.clear()
            self.asks.clear()
            self.ready = True
        elif not self.ready:
            return
        for side, levels in ((self.bids, data.get("b", [])), (self.asks, data.get("a", []))):
            for price, size in levels:
                p, q = float(price), float(size)
                if q == 0.0:
                    side.pop(p, None)
                else:
                    side[p] = q
        self.last_ts_ms = ts_ms

    def top(self) -> dict[str, np.ndarray] | None:
        """Top levels as arrays (best first, NaN-padded), or None if a side is empty or the book is crossed."""
        if not self.ready or not self.bids or not self.asks:
            return None
        bid_p = heapq.nlargest(N_LEVELS, self.bids)
        ask_p = heapq.nsmallest(N_LEVELS, self.asks)
        if bid_p[0] >= ask_p[0]:
            return None
        def pad(values: list[float]) -> np.ndarray:
            return np.array(values + [np.nan] * (N_LEVELS - len(values)))

        return {
            "bid_price": pad(bid_p),
            "ask_price": pad(ask_p),
            "bid_qty": pad([self.bids[p] for p in bid_p]),
            "ask_qty": pad([self.asks[p] for p in ask_p]),
        }
