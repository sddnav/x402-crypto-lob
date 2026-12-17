import "dotenv/config";
import { AccountId, Client, TopicCreateTransaction } from "@hiero-ledger/sdk";
import { parseKey, required } from "../src/keys.js";

// Creates the public HCS topic for signal commitments. Only the seller key can submit messages.
const sellerKey = parseKey(process.env.SELLER_PRIVATE_KEY, "SELLER_PRIVATE_KEY");
const client = Client.forTestnet().setOperator(AccountId.fromString(required("SELLER_ACCOUNT_ID")), sellerKey);

const receipt = await (
  await new TopicCreateTransaction()
    .setTopicMemo("x402 signal API: commitments and reveals")
    .setSubmitKey(sellerKey.publicKey)
    .execute(client)
).getReceipt(client);

const topicId = receipt.topicId?.toString();
console.log("Add this line to .env:");
console.log(`HCS_TOPIC_ID=${topicId}`);
console.log(`HashScan: https://hashscan.io/testnet/topic/${topicId}`);
client.close();
