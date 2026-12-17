"""
Model inputs computed once per second, identical to the training pipeline.

Per level i = 1..10, in the order ask price, ask size, bid price, bid size:
    price  (p - mid) / mid
    size   z-score over the last 10 seconds (sample standard deviation), clipped to +/-10
"""

from __future__ import annotations

from collections import deque

import numpy as np

from .book import N_LEVELS

QTY_Z_WINDOW = 10
CLIP = 10.0
EPS = 1e-12

FEATURES = [
    f"{name}{i}_norm"
    for i in range(1, N_LEVELS + 1)
    for name in ("ask_price", "ask_qty", "bid_price", "bid_qty")
]


class FeatureState:
    def __init__(self) -> None:
        self.history: deque[dict[str, np.ndarray]] = deque(maxlen=QTY_Z_WINDOW)

    def update(self, top: dict[str, np.ndarray]) -> np.ndarray | None:
        """Add the book of the current second; return the 40 raw inputs once the window is full."""
        self.history.append(top)
        if len(self.history) < QTY_Z_WINDOW:
            return None
        mid = 0.5 * (top["bid_price"][0] + top["ask_price"][0])
        out = np.empty((N_LEVELS, 4))
        for j, side in enumerate(("ask", "bid")):
            out[:, 2 * j] = (top[f"{side}_price"] - mid) / (mid + EPS)
            window = np.stack([h[f"{side}_qty"] for h in self.history])
            z = (top[f"{side}_qty"] - window.mean(0)) / (window.std(0, ddof=1) + EPS)
            out[:, 2 * j + 1] = np.clip(z, -CLIP, CLIP)
        return out.reshape(-1)

    @property
    def mid(self) -> float | None:
        if not self.history:
            return None
        top = self.history[-1]
        return round(float(0.5 * (top["bid_price"][0] + top["ask_price"][0])), 8)
