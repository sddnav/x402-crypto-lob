import "dotenv/config";
import { AccountCreateTransaction, AccountId, Client, Hbar, PrivateKey } from "@hiero-ledger/sdk";
import { parseKey, required } from "../src/keys.js";

// Creates a second testnet account that receives payments, funded with 5 HBAR by the buyer account.
const client = Client.forTestnet().setOperator(
  AccountId.fromString(required("BUYER_ACCOUNT_ID")),
  parseKey(process.env.BUYER_PRIVATE_KEY, "BUYER_PRIVATE_KEY"),
);

const sellerKey = PrivateKey.generateECDSA();
const receipt = await (
  await new AccountCreateTransaction().setKeyWithoutAlias(sellerKey.publicKey).setInitialBalance(new Hbar(5)).execute(client)
).getReceipt(client);

console.log("Add these two lines to .env:");
console.log(`SELLER_ACCOUNT_ID=${receipt.accountId?.toString()}`);
console.log(`SELLER_PRIVATE_KEY=${sellerKey.toStringDer()}`);
client.close();
