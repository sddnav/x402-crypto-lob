import { PrivateKey } from "@hiero-ledger/sdk";

/** Parse an ECDSA private key given as DER or raw hex. */
export function parseKey(value: string | undefined, name: string): PrivateKey {
  if (!value) throw new Error(`${name} is not set in .env`);
  const key = value.trim().replace(/^0x/, "");
  if (key.startsWith("30")) return PrivateKey.fromStringDer(key);
  return PrivateKey.fromStringECDSA(key);
}

export function required(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set in .env`);
  return value;
}
