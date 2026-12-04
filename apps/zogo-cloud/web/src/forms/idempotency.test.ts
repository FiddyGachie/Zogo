import { describe, expect, it } from "vitest";
import { IdempotencyKeys, fingerprintOf } from "./idempotency";

function counter(): () => string {
  let n = 0;
  return () => `key-${++n}`;
}

describe("IdempotencyKeys", () => {
  it("issues a key, reuses it for a retry of the same inputs", () => {
    const keys = new IdempotencyKeys(counter());
    const first = keys.keyFor("a");
    expect(keys.keyFor("a")).toBe(first);
    expect(keys.keyFor("a")).toBe(first);
  });

  it("issues a new key when the inputs change", () => {
    const keys = new IdempotencyKeys(counter());
    const first = keys.keyFor("a");
    const second = keys.keyFor("b");
    expect(second).not.toBe(first);
    expect(keys.keyFor("b")).toBe(second);
  });

  it("clears the key on success so the next submission is new", () => {
    const keys = new IdempotencyKeys(counter());
    const first = keys.keyFor("a");
    keys.complete();
    expect(keys.current).toBeNull();
    expect(keys.keyFor("a")).not.toBe(first);
  });

  it("generates UUID-shaped keys by default", () => {
    expect(new IdempotencyKeys().keyFor("x")).toMatch(/^[0-9a-f-]{36}$/);
  });
});

describe("fingerprintOf", () => {
  it("ignores object key order but not array order or values", () => {
    expect(fingerprintOf({ a: 1, b: [1, 2] })).toBe(fingerprintOf({ b: [1, 2], a: 1 }));
    expect(fingerprintOf({ a: [1, 2] })).not.toBe(fingerprintOf({ a: [2, 1] }));
    expect(fingerprintOf({ a: 1 })).not.toBe(fingerprintOf({ a: 2 }));
  });
});
