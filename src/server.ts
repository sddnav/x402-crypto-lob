import "dotenv/config";
import express from "express";
import { HTTPFacilitatorClient } from "@x402/core/server";
import { paymentMiddleware, x402ResourceServer } from "@x402/express";
import { ExactHederaScheme } from "@x402/hedera/exact/server";
import { CommitmentLog } from "./commitments.js";
import { required } from "./keys.js";

const NETWORK = "hedera:testnet";
const port = Number(process.env.PORT ?? 4021);
const engineUrl = process.env.ENGINE_URL ?? "http://127.0.0.1:8000";
const REVEAL_DELAY_S = 2; // after the horizon, so the outcome is final
const COMMIT_TIMEOUT_S = 10; // a signal whose commitment takes longer is not delivered

const facilitator = new HTTPFacilitatorClient({ url: process.env.FACILITATOR_URL ?? "https://x402.org/facilitator" });
const resourceServer = new x402ResourceServer(facilitator).register(NETWORK, new ExactHederaScheme());
const log = new CommitmentLog();

const app = express();

app.use(
  paymentMiddleware(
    {
      "GET /signal": {
        accepts: [
          {
            scheme: "exact",
            network: NETWORK,
            payTo: required("SELLER_ACCOUNT_ID"),
            price: { asset: "0.0.0", amount: process.env.PRICE_TINYBAR ?? "1000000" }, // HBAR, in tinybars
            maxTimeoutSeconds: 120,
          },
        ],
        description: "One-minute order book signal for a Bybit USDT perpetual (query: symbol), committed to HCS",
      },
    },
    resourceServer,
  ),
);

async function engine(path: string): Promise<{ status: number; body: any }> {
  const r = await fetch(`${engineUrl}${path}`);
  return { status: r.status, body: await r.json() };
}

// Responses with status >= 400 are not settled, so the buyer is not charged.
app.get("/signal", async (req, res) => {
  const symbol = String(req.query.symbol ?? "BTCUSDT").toUpperCase();
  let signal: { status: number; body: any };
  try {
    signal = await engine(`/signal/${encodeURIComponent(symbol)}`);
  } catch {
    return res.status(502).json({ detail: "signal engine unreachable" });
  }
  if (signal.status !== 200) return res.status(signal.status).json(signal.body);

  const commit = log.commit(signal.body);
  const timeout = new Promise<null>((resolve) => setTimeout(() => resolve(null), COMMIT_TIMEOUT_S * 1000));
  let committed: Awaited<ReturnType<CommitmentLog["commit"]>> | null;
  try {
    committed = await Promise.race([commit, timeout]);
  } catch (err) {
    console.error("commit failed:", err);
    return res.status(503).json({ detail: "commitment to HCS failed; not charged" });
  }
  if (committed) {
    res.json({ ...signal.body, commitment: committed.commitment });
  } else {
    res.status(503).json({ detail: `commitment not confirmed within ${COMMIT_TIMEOUT_S} s; not charged` });
  }

  // Every confirmed commitment is revealed, including late ones, so the log stays complete.
  const final = committed ?? (await commit.catch(() => null));
  if (!final) return;
  setTimeout(async () => {
    try {
      const mid = await engine(`/mid/${symbol}`);
      if (mid.status !== 200) throw new Error(JSON.stringify(mid.body));
      const seq = await log.reveal(final.commitment, final.payload, mid.body);
      console.log(`revealed commit #${final.commitment.sequence_number} as #${seq}`);
    } catch (err) {
      console.error(`reveal of commit #${final.commitment.sequence_number} failed:`, err);
    }
  }, (signal.body.horizon_s + REVEAL_DELAY_S) * 1000);
});

app.listen(port, "127.0.0.1", () => console.log(`Server listening on http://localhost:${port}`)); // local only
