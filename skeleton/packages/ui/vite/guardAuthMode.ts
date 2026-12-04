/**
 * Vite plugin: refuses `vite build` when the frontend would ship with local-test authentication.
 *
 * `VITE_ZOGO_AUTH_MODE` is baked into the bundle at build time, so a hosted build with
 * `local-test` would show seeded sign-in. The guard runs only for `command === "build"`;
 * `vite` (dev), `vite preview` and Vitest are unaffected. The E2E suite uses dev servers.
 * Set `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD=1` only for a deliberate local or CI build.
 *
 * Structural types are used on purpose so this package does not depend on `vite`.
 */
export const ALLOW_LOCAL_TEST_BUILD_VAR = "VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD";

interface ResolvedConfigLike {
  readonly command: string;
  readonly env: Readonly<Record<string, unknown>>;
}

export interface GuardAuthModePlugin {
  readonly name: string;
  configResolved(config: ResolvedConfigLike): void;
}

function isLocalTest(value: unknown): boolean {
  if (typeof value !== "string") return false;
  const mode = value.trim().toLowerCase();
  return mode === "local-test" || mode === "local_test";
}

/** Pure check, exported for tests. Throws when the build must be refused. */
export function assertBuildAuthMode(command: string, env: Readonly<Record<string, unknown>>): void {
  if (command !== "build") return;
  if (!isLocalTest(env["VITE_ZOGO_AUTH_MODE"])) return;
  if (env[ALLOW_LOCAL_TEST_BUILD_VAR] === "1") return;
  throw new Error(
    "Refusing to build: VITE_ZOGO_AUTH_MODE is local-test, which exposes seeded sign-in. " +
      "Use VITE_ZOGO_AUTH_MODE=oidc for hosted builds. For a deliberate local or CI build only, " +
      `set ${ALLOW_LOCAL_TEST_BUILD_VAR}=1.`,
  );
}

export function guardAuthMode(): GuardAuthModePlugin {
  return {
    name: "zogo:guard-auth-mode",
    configResolved(config) {
      assertBuildAuthMode(config.command, config.env);
    },
  };
}
