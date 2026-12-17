import { wrapFetchWithPaymentFromConfig } from "@x402/fetch";
import { createClientHederaSigner } from "@x402/hedera";
import { ExactHederaScheme } from "@x402/hedera/exact/client";
import { canonicalJson, commitmentHash } from "./commitments.js";
import { parseKey, required } from "./keys.js";

export const NETWORK = "hedera:testnet";
export const MAX_PAYMENT_TINYBAR = "5000000"; // 0.05 HBAR

/** fetch that pays x402 requirements in HBAR from the buyer account, capped per payment. */
export function payingFetch(): typeof fetch {
  const signer = createClientHederaSigner(
    required("BUYER_ACCOUNT_ID"),
    parseKey(process.env.BUYER_PRIVATE_KEY, "BUYER_PRIVATE_KEY"),
    { network: NETWORK },
  );
  return wrapFetchWithPaymentFromConfig(fetch, {
    schemes: [{ network: NETWORK, client: new ExactHederaScheme(signer) }],
    // HBAR is not a default asset: allow it explicitly and cap each payment
    spendControls: { allowedAssets: [{ network: NETWORK, asset: "0.0.0", maxAmountPerPayment: MAX_PAYMENT_TINYBAR }] },
  });
}

export function signalUrl(symbol: string): string {
  return `http://localhost:${process.env.PORT ?? 4021}/signal?symbol=${symbol}`;
}

/** True if the returned signal matches the hash in its commitment receipt. */
export function commitmentMatches(body: any): boolean {
  const { commitment, ...signal } = body;
  return !!commitment && commitmentHash(commitment.salt, canonicalJson(signal)) === commitment.sha256;
}
