/**
 * Browser session state, kept in `sessionStorage` only (cleared when the tab closes and
 * on sign-out). Nothing here is ever written to `localStorage`. In local-test mode the
 * stored value is the seed subject name, not a secret: the bearer token is derived as
 * `test:<subject>` on demand.
 */
const PREFIX = "zogo.session.";
export const SUBJECT_KEY = `${PREFIX}subject`;
export const RETURN_TO_KEY = `${PREFIX}returnTo`;
const TENANT_KEY_PREFIX = `${PREFIX}tenant.`;
/** Tenant scope used when the subject is not known client-side (oidc mode). */
export const OIDC_SCOPE = "oidc";

export type Listener = () => void;

export class SessionStore {
  private readonly storage: Storage;
  private readonly listeners = new Set<Listener>();

  constructor(storage: Storage = window.sessionStorage) {
    this.storage = storage;
  }

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  /** Stable primitive snapshot for `useSyncExternalStore`. */
  getSubject = (): string | null => this.read(SUBJECT_KEY);

  signIn(subject: string): void {
    this.write(SUBJECT_KEY, subject);
    this.emit();
  }

  getTenant(scope: string): string | undefined {
    return this.read(`${TENANT_KEY_PREFIX}${scope}`) ?? undefined;
  }

  setTenant(scope: string, tenantId: string): void {
    this.write(`${TENANT_KEY_PREFIX}${scope}`, tenantId);
    this.emit();
  }

  clearTenant(scope: string): void {
    this.remove(`${TENANT_KEY_PREFIX}${scope}`);
    this.emit();
  }

  getReturnTo(): string | null {
    return this.read(RETURN_TO_KEY);
  }

  setReturnTo(path: string): void {
    this.write(RETURN_TO_KEY, path);
  }

  /** Removes every `zogo.session.*` key. */
  clear(): void {
    const keys: string[] = [];
    for (let index = 0; index < this.storage.length; index += 1) {
      const key = this.storage.key(index);
      if (key !== null && key.startsWith(PREFIX)) keys.push(key);
    }
    for (const key of keys) this.remove(key);
    this.emit();
  }

  private emit(): void {
    for (const listener of [...this.listeners]) listener();
  }

  private read(key: string): string | null {
    try {
      return this.storage.getItem(key);
    } catch {
      return null;
    }
  }

  private write(key: string, value: string): void {
    try {
      this.storage.setItem(key, value);
    } catch {
      /* storage unavailable (private mode); the session then lasts until reload only */
    }
  }

  private remove(key: string): void {
    try {
      this.storage.removeItem(key);
    } catch {
      /* ignore */
    }
  }
}
