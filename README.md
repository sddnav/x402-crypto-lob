# x402-crypto-lob

A pay-per-request API for a one-minute order book signal on Bybit USDT perpetual contracts, with a public track record that cannot be edited after the fact.

* **Payments.** Each request costs 0.01 HBAR on Hedera testnet and is paid through the x402 protocol (HTTP 402). An autonomous agent buys signals without human input.
* **Verifiability.** Every signal is committed to the Hedera Consensus Service (HCS) before delivery and revealed after its horizon. Anyone can recompute the track record from public data.
* **Live test.** 500 signals bought by the agent on 17 Dec 2026: the infrastructure verified 502 of 503 revealed signals; the model's backtest edge did not carry over to live trading.

```
buyer / agent ──HTTP 402 / x402 payment──▶ gateway (TypeScript, :4021) ──▶ signal engine (Python, :8000) ◀── Bybit WebSocket
                                              │            │
                                              │            └── commit (hash) → HCS topic ← reveal (signal, outcome) after 60 s
                                              └── settlement on Hedera testnet via the x402 facilitator

scorecard.py ◀── Hedera mirror node + Bybit public klines
```

## Components

| Component | File | Role |
|---|---|---|
| Signal engine | `engine/signal_engine/` | Maintains the live 200-level order book over Bybit's public WebSocket, samples it once per second and computes the 40 model inputs (relative prices and 10 s size z-scores for the top 10 levels). A multinomial logistic regression predicts the mid-price direction over the next 60 s (down / flat / up). |
| Gateway | `src/server.ts` | Charges per request with `@x402/express`, commits the signal to HCS and returns it with its commitment receipt. Failed requests (status ≥ 400) are not settled. Signals whose commitment is not confirmed within 10 s are not delivered. |
| Buyer | `src/buyer.ts` | Single purchase with `@x402/fetch` (capped at 0.05 HBAR) and a check of the commitment against the mirror node. |
| Agent | `src/agent.ts` | Buys signals at randomised times within an HBAR budget, verifies each commitment and logs every purchase. |
| Scorecard | `engine/scorecard.py` | Verifies and scores every signal on the topic from public data only. |

## Model

Multinomial logistic regression on the current order book snapshot. Trained on 1–24 Oct 2026 and evaluated on 31 Oct – 4 Nov 2026 (one-second Bybit order books, 60 s horizon, tertile labels).

| Symbol | Test accuracy | Gross return per trade (test) |
|---|---|---|
| BTCUSDT | 0.422 | +0.25 bps |
| ETHUSDT | 0.396 | +0.25 bps |
| SOLUSDT | 0.368 | +0.36 bps |
| DOGEUSDT | 0.351 | +0.41 bps |
| XRPUSDT | 0.344 | +0.32 bps |

Three balanced classes give a chance level of 0.333. Gross returns are well below trading costs (maker 4 bps, taker 11 bps per round trip).

## Verifiability

| Message | Content | Time |
|---|---|---|
| commit | `sha256(salt:signal)` | before delivery to the buyer |
| reveal | signal, salt, mid price after the horizon | horizon + 2 s |

The commit's consensus timestamp proves the signal existed before its outcome was known; the hash proves it was not altered. The scorecard checks each pair, cross-checks the revealed outcome against Bybit's public 1-minute range and reports unrevealed commitments, so signals cannot be dropped selectively.

## Live results

The agent bought 500 signals between 10:12 and 19:00 UTC on 17 Dec 2026 (0.01 HBAR each, randomised gaps of 30–90 s). Commitment log: [topic 0.0.11902437](https://hashscan.io/testnet/topic/0.0.11902437).

**Infrastructure**

| Check | Result |
|---|---|
| Purchases | 500 settled, 2 rejected without charge (HCS timeout), 0 hash mismatches |
| Commitments | 504 committed, 503 revealed, 1 unrevealed (reveal lost to a testnet timeout) |
| Verification | 502 / 503 pass all checks¹ |
| Outcome cross-check | 503 / 503 within Bybit's 1-minute range |
| Median commit delay | 1.1 s after signal generation |

¹ One XRPUSDT outcome was timestamped with the last book update rather than the sampling time and failed the "outcome after horizon" check. Reveals now carry the sampling time.

**Signal**

| Symbol | Signals | Mean gross return | Std. dev. |
|---|---|---|---|
| BTCUSDT | 106 | +0.37 bps | 9.65 bps |
| ETHUSDT | 98 | +0.99 bps | 14.86 bps |
| SOLUSDT | 105 | −0.99 bps | 8.83 bps |
| DOGEUSDT | 92 | −0.31 bps | 12.22 bps |
| XRPUSDT | 99 | −0.09 bps | 10.53 bps |
| **All** | **500** | **−0.01 bps** (s.e. 0.51, t = −0.02) | 11.40 bps |

Directional hit rate: 47.8 %.

**Interpretation**

* **No detectable live edge.** The mean return is indistinguishable from zero.
* **Low power.** At 11.4 bps standard deviation, detecting a 0.3 bps edge needs about 11,300 signals (80 % power, 5 % level). 500 signals can neither confirm nor reject the backtest result.
* **Distribution shift.** Trained on balanced tertile labels, the model predicts "flat" for only 0.4 % of live signals. Live inputs six weeks after training differ from the training distribution; the model requires periodic retraining.

## Setup

Requires Node.js ≥ 22, Python ≥ 3.11 and an ECDSA testnet account from [portal.hedera.com](https://portal.hedera.com).

```bash
npm install
cp .env.example .env               # add BUYER_ACCOUNT_ID and BUYER_PRIVATE_KEY
npm run create-seller              # copy the printed SELLER_* lines into .env
npm run create-topic               # copy the printed HCS_TOPIC_ID line into .env

cd engine
pip install -r requirements.txt
```

Model files for the five symbols are included in `engine/models/`. To refit them from packed order book data: `python export_model.py --data <folder with {SYMBOL}.parquet and norm_stats.json>`.

## Run

```bash
cd engine && uvicorn signal_engine.app:app --host 127.0.0.1 --port 8000   # terminal 1
npm run server                                                            # terminal 2
npm run buyer -- BTCUSDT                                                  # terminal 3: one purchase
npm run agent                                                             #   or autonomous purchases
python engine/scorecard.py --topic <HCS_TOPIC_ID>                         # any time
```

The engine needs about 10 seconds after start-up before the first signal is available.

## Tests

```bash
npm test                         # commitment hashing (TypeScript)
cd engine && python -m pytest    # feature parity with the training pipeline, model output, order book, scorecard
```

## Example response

```json
{
  "symbol": "BTCUSDT",
  "horizon_s": 60,
  "direction": "up",
  "confidence": 0.4385,
  "probabilities": { "down": 0.3634, "flat": 0.1982, "up": 0.4385 },
  "mid": 44028.75,
  "book_ts": "2026-12-16T21:54:43.783000+00:00",
  "generated_at": "2026-12-16T21:54:44+00:00",
  "model": "logistic_regression_snapshot",
  "commitment": {
    "topic_id": "0.0.11902437",
    "sequence_number": 1,
    "sha256": "4bcc8d80d97ce8a6fe3edfb46053bd67669c4803ac8159672f5db3d35ea1c682",
    "salt": "01f30e83b682e4537515e38eff4bf4b1"
  }
}
```

Settlement of this request: [HashScan](https://hashscan.io/testnet/transaction/0.0.9185802@1797458077.278356697)

## Limitations

* **Testnet only.** Payments use testnet HBAR; the public x402 facilitator is a shared testnet service.
* **Single host.** Gateway and engine run on one machine; a reveal scheduled in memory is lost if the gateway stops within 62 s of a sale.
* **Trusted outcome price.** The outcome mid is reported by the seller's engine. The scorecard bounds it by Bybit's public 1-minute range but cannot verify it to the tick.
* **Model.** A linear snapshot model, not retrained since October 2026.

## Project structure

```
├── src/
│   ├── server.ts           x402 gateway, commit-reveal
│   ├── commitments.ts      HCS commit-reveal log
│   ├── client.ts           paying fetch, commitment check
│   ├── buyer.ts            single purchase
│   └── agent.ts            autonomous buyer
├── scripts/                create-seller.ts, create-topic.ts
├── engine/
│   ├── signal_engine/      order book, features, model, Bybit stream, HTTP service
│   ├── models/             exported logistic regression per symbol
│   ├── export_model.py     model fitting and export
│   ├── scorecard.py        public verification and scoring
│   └── tests/
└── .github/workflows/ci.yml
```

## License

MIT
