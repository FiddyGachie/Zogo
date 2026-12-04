/**
 * Build-time switch for the client-side sample workspace.
 *
 * The result is injected with Vite `define` as the literal `__ZOGO_SAMPLE_WORKSPACE__`, so a
 * production build without the flag folds `if (__ZOGO_SAMPLE_WORKSPACE__ ...)` to `if (false ...)`
 * and the fixture module is dropped from the bundle.
 *
 * Allowed when:
 * - `vite` dev server (`command === "serve"`, any mode except production preview), or
 * - Vitest (`mode === "test"`), or
 * - `VITE_ZOGO_SAMPLE_WORKSPACE=1` is set explicitly for that build.
 * `VITE_ZOGO_SAMPLE_WORKSPACE=0` turns it off everywhere.
 */
export const SAMPLE_WORKSPACE_VAR = "VITE_ZOGO_SAMPLE_WORKSPACE";
export const SAMPLE_WORKSPACE_DEFINE = "__ZOGO_SAMPLE_WORKSPACE__";

export interface SampleWorkspaceInput {
  readonly command: string;
  readonly mode: string;
  readonly env: Readonly<Record<string, string | undefined>>;
  /** `vite preview` serves a production build; treat it like a build. */
  readonly isPreview?: boolean;
}

export function sampleWorkspaceAllowed({ command, mode, env, isPreview = false }: SampleWorkspaceInput): boolean {
  const flag = env[SAMPLE_WORKSPACE_VAR]?.trim();
  if (flag === "0") return false;
  if (flag === "1") return true;
  if (mode === "test") return true;
  return command === "serve" && !isPreview;
}

/** Vite `define` entry for the flag. */
export function sampleWorkspaceDefine(input: SampleWorkspaceInput): Record<string, string> {
  return { [SAMPLE_WORKSPACE_DEFINE]: JSON.stringify(sampleWorkspaceAllowed(input)) };
}
