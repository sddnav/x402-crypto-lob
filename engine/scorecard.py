"""
Public scorecard: verifies every signal committed to the HCS topic and scores it.

Data comes only from public sources: the Hedera mirror node (commitments, reveals and their
consensus timestamps) and Bybit's public 1-minute klines (cross-check of the revealed outcome).

Checks per signal
    hash_ok         sha256(salt:payload) equals the committed hash
    committed_early commit consensus time is before generated_at + horizon (outcome still unknown)
    outcome_late    outcome sampled at or after generated_at + horizon
    outcome_ok      revealed outcome mid lies within the Bybit 1-minute range (+/- 5 bps)

Score
    realised_bps    log(mid_outcome / mid) * 1e4
    gross_bps       +realised_bps for "up", -realised_bps for "down"; "flat" is not traded

Usage
    python scorecard.py --topic 0.0.xxxxxxx [--csv scorecard.csv]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import urllib.request
from datetime import datetime
from functools import lru_cache

import numpy as np
import pandas as pd

MIRROR = "https://testnet.mirrornode.hedera.com"
BYBIT_KLINE = "https://api.bybit.com/v5/market/kline?category=linear&interval=1&symbol={s}&start={t}&end={t}"
TOLERANCE_BPS = 5


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)


def topic_messages(topic: str) -> list[dict]:
    out, url = [], f"{MIRROR}/api/v1/topics/{topic}/messages?limit=100&order=asc"
    while url:
        page = get_json(url)
        for m in page["messages"]:
            try:
                body = json.loads(base64.b64decode(m["message"]))
            except ValueError:
                continue
            out.append({"seq": m["sequence_number"], "consensus": float(m["consensus_timestamp"]), **body})
        nxt = page.get("links", {}).get("next")
        url = f"{MIRROR}{nxt}" if nxt else None
    return out


def kline_range(symbol: str, ts: float) -> tuple[float, float] | None:
    return _minute_range(symbol, int(ts // 60 * 60 * 1000))


@lru_cache(maxsize=None)
def _minute_range(symbol: str, minute_ms: int) -> tuple[float, float] | None:
    try:
        rows = get_json(BYBIT_KLINE.format(s=symbol, t=minute_ms))["result"]["list"]
    except Exception:
        return None
    return (float(rows[0][3]), float(rows[0][2])) if rows else None   # low, high


def score(messages: list[dict], check_outcome=kline_range) -> pd.DataFrame:
    commits = {m["seq"]: m for m in messages if m.get("type") == "commit"}
    reveals = {m["commit_seq"]: m for m in messages if m.get("type") == "reveal"}
    rows = []
    for seq, c in commits.items():
        row = {"commit_seq": seq, "committed_at": c["consensus"], "revealed": seq in reveals}
        r = reveals.get(seq)
        if r:
            sig = json.loads(r["payload"])
            gen = datetime.fromisoformat(sig["generated_at"]).timestamp()
            outcome_time = r["outcome"].get("sampled_at", r["outcome"]["book_ts"])   # book_ts: last book update
            out_ts = datetime.fromisoformat(outcome_time).timestamp()
            mid0, mid1 = sig["mid"], r["outcome"]["mid"]
            realised = float(np.log(mid1 / mid0) * 1e4)
            sign = {"up": 1, "down": -1, "flat": 0}[sig["direction"]]
            rng = check_outcome(sig["symbol"], out_ts)
            tol = mid1 * TOLERANCE_BPS / 1e4
            row |= {
                "symbol": sig["symbol"], "generated_at": sig["generated_at"], "direction": sig["direction"],
                "confidence": sig["confidence"], "mid": mid0, "mid_outcome": mid1,
                "hash_ok": hashlib.sha256(f"{r['salt']}:{r['payload']}".encode()).hexdigest() == c["sha256"],
                "committed_early": c["consensus"] < gen + sig["horizon_s"],
                "commit_delay_s": round(c["consensus"] - gen, 2),
                "outcome_after_horizon": out_ts >= gen + sig["horizon_s"],
                "outcome_ok": None if rng is None else bool(rng[0] - tol <= mid1 <= rng[1] + tol),
                "realised_bps": round(realised, 3),
                "gross_bps": round(sign * realised, 3) if sign else None,
            }
        rows.append(row)
    return pd.DataFrame(rows)


def summary(df: pd.DataFrame) -> str:
    rev = df[df["revealed"]] if len(df) else df
    lines = [f"commitments {len(df)}, revealed {len(rev)}, unrevealed {len(df) - len(rev)}"]
    if len(rev):
        checks = rev[["hash_ok", "committed_early", "outcome_after_horizon"]].astype(bool)
        valid = rev[checks.all(axis=1)]
        lines.append(f"verified {len(valid)} / {len(rev)}   (hash, commit before outcome, outcome after horizon)")
        checked = rev["outcome_ok"].dropna()
        lines.append(f"outcome within Bybit 1-min range: {int(checked.sum())} / {len(checked)} checked")
        lines.append(f"median commit delay: {valid['commit_delay_s'].median():.1f} s")
        lines.append(f"flat signals: {(valid['direction'] == 'flat').mean():.1%}")
        traded = valid.dropna(subset=["gross_bps"])
        if len(traded):
            g = traded["gross_bps"]
            t = g.mean() / g.std(ddof=1) * np.sqrt(len(g)) if len(g) > 1 and g.std(ddof=1) > 0 else float("nan")
            lines.append(f"directional signals {len(g)}: hit rate {(g > 0).mean():.1%}, "
                         f"mean gross {g.mean():+.2f} bps per signal "
                         f"(std {g.std(ddof=1):.2f}, standard error {g.std(ddof=1) / np.sqrt(len(g)):.2f}, t = {t:.2f})")
            by = traded.groupby("symbol")["gross_bps"].agg(["count", "mean"]).round(2)
            lines.append(by.rename(columns={"count": "signals", "mean": "mean_gross_bps"}).to_string())
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--topic", required=True)
    ap.add_argument("--csv", default="scorecard.csv")
    args = ap.parse_args()
    df = score(topic_messages(args.topic))
    if df.empty:
        print("no commitments on this topic yet")
        return 0
    df.to_csv(args.csv, index=False)
    print(summary(df))
    print(f"\nper-signal results: {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
