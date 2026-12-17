import { createHash, randomBytes } from "node:crypto";
import { AccountId, Client, TopicMessageSubmitTransaction } from "@hiero-ledger/sdk";
import { parseKey, required } from "./keys.js";

/**
 * Commit-reveal log on the Hedera Consensus Service.
 *
 * commit   {"v":1,"type":"commit","sha256":H}                  before the signal is delivered
 * reveal   {"v":1,"type":"reveal","commit_seq":n,"salt":S,      after the horizon has elapsed
 *           "payload":P,"outcome":{"mid":..,"book_ts":..,"sampled_at":..}}
 *
 * H = sha256(S + ":" + P), where P is the signal as canonical JSON (keys sorted, no whitespace).
 * The consensus timestamp of the commit proves the signal existed before its outcome was known.
 */

export type Commitment = { topic_id: string; sequence_number: number; sha256: string; salt: string };

export function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonicalJson(v)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

export function commitmentHash(salt: string, payload: string): string {
  return createHash("sha256").update(`${salt}:${payload}`).digest("hex");
}

export class CommitmentLog {
  readonly topicId = required("HCS_TOPIC_ID");
  private readonly client = Client.forTestnet().setOperator(
    AccountId.fromString(required("SELLER_ACCOUNT_ID")),
    parseKey(process.env.SELLER_PRIVATE_KEY, "SELLER_PRIVATE_KEY"),
  );

  private async submit(message: object): Promise<number> {
    const response = await new TopicMessageSubmitTransaction()
      .setTopicId(this.topicId)
      .setMessage(JSON.stringify(message))
      .execute(this.client);
    const receipt = await response.getReceipt(this.client);
    return Number(receipt.topicSequenceNumber);
  }

  /** Submits the commitment and waits for consensus. */
  async commit(signal: object): Promise<{ commitment: Commitment; payload: string }> {
    const salt = randomBytes(16).toString("hex");
    const payload = canonicalJson(signal);
    const sha256 = commitmentHash(salt, payload);
    const sequence_number = await this.submit({ v: 1, type: "commit", sha256 });
    return { commitment: { topic_id: this.topicId, sequence_number, sha256, salt }, payload };
  }

  async reveal(commitment: Commitment, payload: string, outcome: { mid: number; book_ts: string; sampled_at: string }): Promise<number> {
    return this.submit({ v: 1, type: "reveal", commit_seq: commitment.sequence_number, salt: commitment.salt, payload, outcome });
  }
}
