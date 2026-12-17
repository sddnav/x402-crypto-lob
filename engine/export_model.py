"""
Fit the snapshot logistic regression (60 s horizon) and export it to JSON for the live engine.

Same protocol as the research pipeline: 200,000 random training-period samples, labels and
input statistics from the training period only, evaluation on the test period.

Input   packed data: {SYMBOL}.parquet and norm_stats.json (output of 05_pack_for_training.py)
Output  models/{SYMBOL}_60s.json

Usage
    python export_model.py --data ~/lob-accuracy-vs-tradability/data_packed [--symbols BTCUSDT ETHUSDT]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from signal_engine.features import FEATURES

HORIZON = 60
WINDOW = 100          # first usable second, as in the research pipeline
N_TRAIN = 200_000
SEED = 1


def fit_symbol(data: Path, symbol: str, stats: dict) -> dict:
    df = pd.read_parquet(data / f"{symbol}.parquet")
    if stats["features"] != FEATURES:
        raise ValueError("feature order in norm_stats.json differs from the live engine")
    X = df[FEATURES].to_numpy(np.float32)
    y = df[f"label_{HORIZON}s"].to_numpy(np.float32)
    ret_bps = df[f"ret_mid_{HORIZON}s"].to_numpy(np.float64) * 1e4
    split = df["split"].astype(str).to_numpy()

    n = len(df)
    pos = np.arange(n)
    same_split_ahead = np.zeros(n, bool)
    same_split_ahead[: n - HORIZON] = split[HORIZON:] == split[: n - HORIZON]
    ok = np.isfinite(y) & (pos >= WINDOW - 1) & same_split_ahead
    train = pos[ok & (split == "train")]
    test = pos[ok & (split == "test")]

    rng = np.random.default_rng(SEED)
    sample = rng.choice(train, size=min(N_TRAIN, len(train)), replace=False)
    lr = LogisticRegression(max_iter=300).fit(X[sample], y[sample])

    pred = lr.predict(X[test])
    trades = pred != 0
    evaluation = {
        "split": "test",
        "samples": int(len(test)),
        "accuracy": round(float((pred == y[test]).mean()), 4),
        "gross_bps_per_trade": round(float((np.sign(pred[trades]) * ret_bps[test][trades]).mean()), 3),
    }
    return {
        "symbol": symbol,
        "horizon_s": HORIZON,
        "model": "logistic_regression_snapshot",
        "features": FEATURES,
        "mean": stats["mean"],
        "std": stats["std"],
        "classes": [int(c) for c in lr.classes_],
        "coef": lr.coef_.round(8).tolist(),
        "intercept": lr.intercept_.round(8).tolist(),
        "evaluation": evaluation,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "models")
    args = ap.parse_args()

    data = args.data.expanduser()
    stats_all = json.loads((data / "norm_stats.json").read_text())
    symbols = args.symbols or sorted(stats_all)
    args.out.mkdir(parents=True, exist_ok=True)
    for symbol in symbols:
        if not (data / f"{symbol}.parquet").exists():
            print(f"{symbol}: {symbol}.parquet not found, skipped")
            continue
        spec = fit_symbol(data, symbol, stats_all[symbol])
        path = args.out / f"{symbol}_{HORIZON}s.json"
        path.write_text(json.dumps(spec, indent=1))
        ev = spec["evaluation"]
        print(f"{symbol}: test accuracy {ev['accuracy']:.3f}, "
              f"gross {ev['gross_bps_per_trade']:+.2f} bps/trade ({ev['samples']:,} samples) -> {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
