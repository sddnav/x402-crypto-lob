import "dotenv/config";
import { appendFileSync } from "node:fs";
import { decodePaymentResponseHeader } from "@x402/fetch";
import { commitmentMatches, payingFetch, signalUrl } from "./client.js";

/**
 * Autonomous buyer: purchases signals for a random symbol at random times within a budget
 * and logs every purchase to agent_log.jsonl.
 *
 * AGENT_INTERVAL_S     mean gap between purchases in seconds (default 60; actual gaps 0.5x-1.5x)
 * AGENT_BUDGET_HBAR    budget in HBAR (default 5, i.e. 500 signals)
 */
const SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT"];
const LOG_FILE = "agent_log.jsonl";
const price = Number(process.env.PRICE_TINYBAR ?? 1_000_000);
const intervalS = Number(process.env.AGENT_INTERVAL_S ?? 60);
const budgetTinybar = Math.round(Number(process.env.AGENT_BUDGET_HBAR ?? 5) * 1e8);

const pay = payingFetch();
let spent = 0, bought = 0, failed = 0, mismatches = 0, stopping = false;

process.on("SIGINT", () => { stopping = true; console.log("\nstopping after the current request..."); });
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function buyOnce(symbol: string): Promise<void> {
  const t0 = Date.now();
  const response = await pay(signalUrl(symbol));
  const body = await response.json();
  if (!response.ok) {
    failed++;
    console.log(`${new Date().toISOString()}  ${symbol}  HTTP ${response.status}  ${body.detail ?? ""} (not charged)`);
    return;
  }
  const header = response.headers.get("PAYMENT-RESPONSE");
  const settlement = header ? decodePaymentResponseHeader(header) : undefined;
  const ok = commitmentMatches(body);
  if (!ok) mismatches++;
  bought++;
  spent += price;
  appendFileSync(LOG_FILE, JSON.stringify({ ...body, settlement, commitment_ok: ok, latency_ms: Date.now() - t0 }) + "\n");
  console.log(
    `${body.generated_at}  ${symbol.padEnd(8)} ${body.direction.padEnd(4)} ${body.confidence.toFixed(3)}  ` +
      `commit #${body.commitment.sequence_number} ${ok ? "ok" : "MISMATCH"}  paid ${settlement?.success ? "yes" : "no"}  ` +
      `(${bought} bought, ${(spent / 1e8).toFixed(2)} HBAR)`,
  );
}

console.log(`agent: ${SYMBOLS.join(", ")} | every ~${intervalS}s | budget ${budgetTinybar / 1e8} HBAR | log ${LOG_FILE}`);
while (!stopping && spent + price <= budgetTinybar) {
  const symbol = SYMBOLS[Math.floor(Math.random() * SYMBOLS.length)];
  try {
    await buyOnce(symbol);
  } catch (err) {
    failed++;
    console.log(`${new Date().toISOString()}  ${symbol}  error: ${(err as Error).message}`);
  }
  const waitMs = intervalS * 1000 * (0.5 + Math.random());
  for (let waited = 0; waited < waitMs && !stopping; waited += 500) await sleep(500);
}
console.log(`done: ${bought} signals bought, ${failed} failed, ${mismatches} commitment mismatches, ${(spent / 1e8).toFixed(2)} HBAR spent`);
