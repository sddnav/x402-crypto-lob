import assert from "node:assert/strict";
import { test } from "node:test";
import { canonicalJson, commitmentHash } from "./commitments.js";

test("canonical JSON sorts keys recursively and drops whitespace", () => {
  assert.equal(canonicalJson({ b: 1, a: { d: [1, 2], c: "x" } }), '{"a":{"c":"x","d":[1,2]},"b":1}');
});

test("commitment hash matches the vector verified by the Python scorecard", () => {
  const payload = "{\"book_ts\":\"2026-12-16T21:35:58.883000+00:00\",\"confidence\":0.4584,\"direction\":\"up\",\"generated_at\":\"2026-12-16T21:35:59+00:00\",\"horizon_s\":60,\"mid\":43967.95,\"model\":\"logistic_regression_snapshot\",\"probabilities\":{\"down\":0.3525,\"flat\":0.189,\"up\":0.4584},\"symbol\":\"BTCUSDT\"}";
  assert.equal(commitmentHash("ab12", payload), "e26468ff451f4a030fb4d735a854b8c28b7d44586bb513d7f0af1e9276215d32");
});

test("any change to the signal changes the hash", () => {
  const signal = { symbol: "BTCUSDT", direction: "up", confidence: 0.5 };
  const h = commitmentHash("s", canonicalJson(signal));
  assert.notEqual(commitmentHash("s", canonicalJson({ ...signal, direction: "down" })), h);
  assert.equal(commitmentHash("s", canonicalJson({ confidence: 0.5, direction: "up", symbol: "BTCUSDT" })), h);
});
