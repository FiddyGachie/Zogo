/**
 * Idempotency-Key lifecycle for one form. One key per logical submission:
 * - `keyFor(fingerprint)` returns a new key the first time and after the inputs changed,
 *   and the same key for a retry of identical inputs;
 * - `complete()` clears it after a success, so the next submission is a new one.
 * A failed attempt keeps the key, because the server may have processed it.
 */
export type KeyGenerator = () => string;

export const defaultKeyGenerator: KeyGenerator = () => globalThis.crypto.randomUUID();

export class IdempotencyKeys {
  private key: string | null = null;
  private fingerprint: string | null = null;

  constructor(private readonly generate: KeyGenerator = defaultKeyGenerator) {}

  keyFor(fingerprint: string): string {
    if (this.key === null || this.fingerprint !== fingerprint) {
      this.key = this.generate();
      this.fingerprint = fingerprint;
    }
    return this.key;
  }

  /** Call after a successful response. */
  complete(): void {
    this.key = null;
    this.fingerprint = null;
  }

  get current(): string | null {
    return this.key;
  }
}

/** Stable fingerprint of the logical inputs of a submission (order of keys does not matter). */
export function fingerprintOf(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) => {
    if (typeof item === "object" && item !== null && !Array.isArray(item)) {
      return Object.fromEntries(Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
    }
    return item;
  });
}
