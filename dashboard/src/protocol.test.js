import { test } from "node:test";
import assert from "node:assert/strict";
import { requestId } from "./protocol.js";

test("request IDs work on HTTP LAN origins without randomUUID", () => {
  const insecureContextCrypto = {
    getRandomValues: (bytes) => bytes.fill(17),
  };
  assert.equal(requestId(insecureContextCrypto), "11".repeat(16));
});

test("request IDs are compact hex strings with independent values", () => {
  const first = requestId();
  const second = requestId();
  assert.match(first, /^[a-f0-9]{32}$/);
  assert.notEqual(first, second);
});
