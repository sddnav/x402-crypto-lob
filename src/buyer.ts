import "dotenv/config";
import { decodePaymentResponseHeader } from "@x402/fetch";
import { commitmentMatches, payingFetch, signalUrl } from "./client.js";

// Buys one signal, prints the settlement and checks the commitment against the mirror node.
const symbol = (process.argv[2] ?? "BTCUSDT").toUpperCase();
const url = signalUrl(symbol);

const unpaid = await fetch(url);
console.log(`Without payment: HTTP ${unpaid.status}`);

const response = await payingFetch()(url);
console.log(`With payment:    HTTP ${response.status}`);
const body = await response.json();
console.log(body);
if (!response.ok) console.log("No settlement: the request failed, so no payment was made.");

const header = response.headers.get("PAYMENT-RESPONSE");
if (header) {
  const settlement = decodePaymentResponseHeader(header);
  console.log("Settlement:", settlement);
  if (settlement.transaction) {
    console.log(`HashScan: https://hashscan.io/testnet/transaction/${settlement.transaction}`);
  }
}

if (response.ok && body.commitment) {
  const { commitment } = body;
  console.log(`Commitment hash:  ${commitmentMatches(body) ? "matches the signal" : "MISMATCH"}`);
  const mirror = `https://testnet.mirrornode.hedera.com/api/v1/topics/${commitment.topic_id}/messages/${commitment.sequence_number}`;
  for (let attempt = 0; attempt < 10; attempt++) {
    const r = await fetch(mirror);
    if (r.ok) {
      const m = await r.json();
      const onChain = JSON.parse(Buffer.from(m.message, "base64").toString("utf8"));
      const committedAt = new Date(Number(m.consensus_timestamp.split(".")[0]) * 1000).toISOString();
      console.log(`On HCS:           ${onChain.sha256 === commitment.sha256 ? "matches" : "MISMATCH"} (message #${m.sequence_number}, consensus ${committedAt})`);
      break;
    }
    await new Promise((resolve) => setTimeout(resolve, 2000)); // mirror node lags consensus by a few seconds
  }
  console.log(`Topic: https://hashscan.io/testnet/topic/${commitment.topic_id}`);
}
