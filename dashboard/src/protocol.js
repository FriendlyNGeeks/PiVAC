// Request correlation, not authentication. getRandomValues also works on a
// plain HTTP LAN origin; crypto.randomUUID requires a secure browser context.
export function requestId(source = globalThis.crypto) {
  return Array.from(source.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}
