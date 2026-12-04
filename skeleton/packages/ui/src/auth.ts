/**
 * Session token acquisition, kept behind an interface so the Shell contains no
 * sign-in logic (design: "Frontend shell"). No secret is ever stored here: the
 * local-test token is `test:<subject>`, accepted by the API only in local/test.
 */
export interface AuthProvider {
  /** Returns the bearer token for the current session, or null when signed out. */
  getToken(): Promise<string | null>;
  /** Starts sign-in. Implementations may navigate away. */
  signIn(): void | Promise<void>;
}

/** Local and test implementation producing `test:<subject>` tokens. */
export class LocalTestAuthProvider implements AuthProvider {
  private readonly subject: string | null;
  private readonly onSignIn: (() => void) | undefined;

  constructor(subject: string | null, onSignIn?: () => void) {
    this.subject = subject;
    this.onSignIn = onSignIn;
  }

  getToken(): Promise<string | null> {
    return Promise.resolve(this.subject === null ? null : `test:${this.subject}`);
  }

  signIn(): void {
    this.onSignIn?.();
  }
}

/**
 * OIDC redirect placeholder. It holds no client secret. Token exchange is not
 * implemented in this spec: `getToken` returns null until a real adapter replaces it.
 */
export class OidcRedirectAuthProvider implements AuthProvider {
  private readonly authorizeUrl: string;
  private readonly redirect: (url: string) => void;

  constructor(authorizeUrl: string, redirect: (url: string) => void = (url) => window.location.assign(url)) {
    this.authorizeUrl = authorizeUrl;
    this.redirect = redirect;
  }

  getToken(): Promise<string | null> {
    return Promise.resolve(null);
  }

  signIn(): void {
    this.redirect(this.authorizeUrl);
  }
}
