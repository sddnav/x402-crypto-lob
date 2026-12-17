"""Multinomial logistic regression exported to JSON by export_model.py."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .features import CLIP, FEATURES

DIRECTIONS = {-1: "down", 0: "flat", 1: "up"}


class SignalModel:
    def __init__(self, path: Path) -> None:
        spec = json.loads(Path(path).read_text())
        if spec["features"] != FEATURES:
            raise ValueError(f"{path}: feature order does not match the live engine")
        self.spec = spec
        self.symbol: str = spec["symbol"]
        self.horizon_s: int = spec["horizon_s"]
        self.mean = np.array(spec["mean"])
        self.std = np.array(spec["std"])
        self.coef = np.array(spec["coef"])
        self.intercept = np.array(spec["intercept"])
        self.classes = [int(c) for c in spec["classes"]]

    def predict(self, raw: np.ndarray) -> dict:
        """Class probabilities for one vector of raw inputs."""
        x = np.nan_to_num(np.clip((raw - self.mean) / self.std, -CLIP, CLIP), nan=0.0)
        logits = self.coef @ x + self.intercept
        p = np.exp(logits - logits.max())
        p /= p.sum()
        probs = {DIRECTIONS[c]: round(float(v), 4) for c, v in zip(self.classes, p)}
        best = self.classes[int(p.argmax())]
        return {"direction": DIRECTIONS[best], "confidence": round(float(p.max()), 4), "probabilities": probs}

    @classmethod
    def load_all(cls, folder: Path) -> dict[str, "SignalModel"]:
        models = {}
        for path in sorted(Path(folder).glob("*_60s.json")):
            m = cls(path)
            models[m.symbol] = m
        return models
