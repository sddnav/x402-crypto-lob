"""Checks that the live engine reproduces the training-time inputs and model output."""

import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from signal_engine.book import N_LEVELS, OrderBook
from signal_engine.features import FEATURES, FeatureState
from signal_engine.model import SignalModel


def random_books(n: int, seed: int = 0) -> list[dict]:
    rng = np.random.default_rng(seed)
    mid = 100.0 + np.cumsum(rng.normal(0, 0.05, n))
    books = []
    for m in mid:
        books.append({
            "bid_price": np.round(m - 0.05 - 0.1 * np.arange(N_LEVELS), 2),
            "ask_price": np.round(m + 0.05 + 0.1 * np.arange(N_LEVELS), 2),
            "bid_qty": rng.integers(1, 50, N_LEVELS).astype(float),
            "ask_qty": rng.integers(1, 50, N_LEVELS).astype(float),
        })
    return books


def reference_features(books: list[dict]) -> pd.DataFrame:
    """Training-pipeline formulas (pandas rolling window), used as the reference."""
    cols = {}
    for side in ("bid", "ask"):
        for i in range(N_LEVELS):
            cols[f"{side}_price{i+1}"] = [b[f"{side}_price"][i] for b in books]
            cols[f"{side}_qty{i+1}"] = [b[f"{side}_qty"][i] for b in books]
    book = pd.DataFrame(cols)
    mid = 0.5 * (book["bid_price1"] + book["ask_price1"])
    out = pd.DataFrame(index=book.index)
    for side in ("bid", "ask"):
        for i in range(1, N_LEVELS + 1):
            out[f"{side}_price{i}_norm"] = (book[f"{side}_price{i}"] - mid) / (mid + 1e-12)
            roll = book[f"{side}_qty{i}"].rolling(10, min_periods=10)
            z = (book[f"{side}_qty{i}"] - roll.mean()) / (roll.std() + 1e-12)
            out[f"{side}_qty{i}_norm"] = z.clip(-10, 10)
    return out[FEATURES]


def test_features_match_training_pipeline():
    books = random_books(40)
    state = FeatureState()
    live = [state.update(b) for b in books]
    ref = reference_features(books)
    assert all(v is None for v in live[:9])
    np.testing.assert_allclose(np.array(live[9:]), ref.iloc[9:].to_numpy(), rtol=1e-9, atol=1e-12)


def test_model_matches_sklearn(tmp_path):
    rng = np.random.default_rng(1)
    X = rng.normal(size=(3000, 40))
    y = rng.choice([-1.0, 0.0, 1.0], size=3000)
    lr = LogisticRegression(max_iter=300).fit(X, y)
    mean, std = rng.normal(size=40), rng.uniform(0.5, 2, 40)
    spec = {"symbol": "TESTUSDT", "horizon_s": 60, "model": "logistic_regression_snapshot",
            "features": FEATURES, "mean": mean.tolist(), "std": std.tolist(),
            "classes": lr.classes_.astype(int).tolist(), "coef": lr.coef_.tolist(),
            "intercept": lr.intercept_.tolist()}
    path = tmp_path / "TESTUSDT_60s.json"
    path.write_text(json.dumps(spec))
    model = SignalModel(path)
    x = rng.normal(size=40)
    raw = x * std + mean
    out = model.predict(raw)
    expected = lr.predict_proba(x[None])[0]
    np.testing.assert_allclose([out["probabilities"][k] for k in ("down", "flat", "up")], expected, atol=1e-4)


def test_book_snapshot_and_delta():
    book = OrderBook()
    book.apply("delta", {"b": [["1", "1"]], "a": []}, 0)          # ignored before the first snapshot
    assert book.top() is None
    book.apply("snapshot", {"b": [["99", "1"], ["98", "2"]], "a": [["101", "3"]]}, 1)
    book.apply("delta", {"b": [["99", "0"], ["100", "5"]], "a": []}, 2)
    top = book.top()
    assert top["bid_price"][0] == 100 and top["bid_qty"][0] == 5
    assert top["bid_price"][1] == 98 and np.isnan(top["bid_price"][2])
    book.apply("delta", {"b": [["101", "1"]], "a": []}, 3)       # crossed book
    assert book.top() is None


# Commit-reveal pair produced by the gateway's TypeScript code (src/commitments.ts).
COMMIT = {"v": 1, "type": "commit", "sha256": "e26468ff451f4a030fb4d735a854b8c28b7d44586bb513d7f0af1e9276215d32"}
REVEAL = {"v": 1, "type": "reveal", "commit_seq": 1, "salt": "ab12", "payload": "{\"book_ts\":\"2026-12-16T21:35:58.883000+00:00\",\"confidence\":0.4584,\"direction\":\"up\",\"generated_at\":\"2026-12-16T21:35:59+00:00\",\"horizon_s\":60,\"mid\":43967.95,\"model\":\"logistic_regression_snapshot\",\"probabilities\":{\"down\":0.3525,\"flat\":0.189,\"up\":0.4584},\"symbol\":\"BTCUSDT\"}", "outcome": {"mid": 43970.1, "book_ts": "2026-12-16T21:37:01.100000+00:00"}}


def test_scorecard_verifies_gateway_commitment():
    from datetime import datetime
    from scorecard import score
    gen = datetime.fromisoformat("2026-12-16T21:35:59+00:00").timestamp()
    msgs = [{"seq": 1, "consensus": gen + 3.2, **COMMIT}, {"seq": 2, "consensus": gen + 63, **REVEAL}]
    row = score(msgs, check_outcome=lambda s, t: (43960.0, 43980.0)).iloc[0]
    assert row["hash_ok"] and row["committed_early"] and row["outcome_after_horizon"] and row["outcome_ok"]
    assert row["gross_bps"] > 0

    tampered = dict(REVEAL, payload=REVEAL["payload"].replace('"up"', '"down"'))
    msgs[1] = {"seq": 2, "consensus": gen + 63, **tampered}
    assert not score(msgs, check_outcome=lambda s, t: None).iloc[0]["hash_ok"]


def test_canonical_json_matches_gateway():
    payload = REVEAL["payload"]
    assert json.dumps(json.loads(payload), sort_keys=True, separators=(",", ":")) == payload


def test_outcome_time_uses_sampling_time():
    from datetime import datetime
    from scorecard import score
    gen = datetime.fromisoformat("2026-12-16T21:35:59+00:00").timestamp()
    late = dict(REVEAL, outcome=dict(REVEAL["outcome"], book_ts="2026-12-16T21:36:40+00:00",   # quiet book
                                     sampled_at="2026-12-16T21:37:01+00:00"))
    msgs = [{"seq": 1, "consensus": gen + 1, **COMMIT}, {"seq": 2, "consensus": gen + 63, **late}]
    assert score(msgs, check_outcome=lambda s, t: None).iloc[0]["outcome_after_horizon"]
