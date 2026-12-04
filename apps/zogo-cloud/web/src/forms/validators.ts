/**
 * Pure client-side validators for the Cloud forms. They are a convenience only: the server
 * validates every field again and its answer is final. Messages never echo the typed value.
 */
export type ProviderId =
  | "github"
  | "gitlab"
  | "local_fixture"
  | "local_checkout";

export const PROVIDER_IDS: readonly ProviderId[] = [
  "github",
  "gitlab",
  "local_fixture",
  "local_checkout",
];

export interface FieldIssue {
  readonly code: string;
  readonly message: string;
  /** True when the form must clear the field (a token was typed where a variable name belongs). */
  readonly clearField: boolean;
}

/** `null` means the value passed the client-side check. */
export type FieldResult = FieldIssue | null;

const issue = (
  code: string,
  message: string,
  clearField = false,
): FieldIssue => ({ code, message, clearField });

export const CREDENTIAL_REF_PATTERN = /^[A-Z][A-Z0-9_]{2,63}$/;

/** Prefixes of provider access tokens. A value starting with one is never accepted or sent. */
export const TOKEN_PREFIXES: readonly string[] = [
  "ghp_",
  "gho_",
  "ghs_",
  "ghu_",
  "github_pat_",
  "glpat-",
];

export const TOKEN_PREFIX_MESSAGE =
  "That looks like an access token. Put the token in a server environment variable and enter only the variable's name here.";

export function hasTokenPrefix(value: string): boolean {
  const lowered = value.trim().toLowerCase();
  return TOKEN_PREFIXES.some((prefix) => lowered.startsWith(prefix));
}

/** Repository-name rule shared by the providers. */
const REPO_NAME = /^[A-Za-z0-9._-]{1,100}$/;
const GITHUB_OWNER = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/;
const GITLAB_SEGMENT = /^[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,99})$/;
const GITLAB_FORBIDDEN_SUFFIXES: readonly string[] = [".", ".git", ".atom"];
const GITLAB_MAX_TOTAL = 512;

export const FULL_NAME_HINTS: Readonly<Record<ProviderId, string>> = {
  github: "owner/repository, for example FiddyGachie/Zogo",
  gitlab: "group/project or group/subgroup/project (2 to 21 parts)",
  local_fixture: "owner/repository of the fixture repository",
  local_checkout: "local/name of the working copy on the API host",
};

const INVALID_FULL_NAME = "Enter the name in the form shown below the field.";

function isPrintableAscii(value: string): boolean {
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index);
    if (code < 0x21 || code > 0x7e) return false;
  }
  return value.length > 0;
}

function segmentsOf(value: string): string[] | null {
  if (!isPrintableAscii(value) || value.includes("\\") || value.includes("%"))
    return null;
  const parts = value.split("/");
  if (parts.some((part) => part === "" || part === "." || part === ".."))
    return null;
  return parts;
}

function repoNameOk(name: string): boolean {
  return REPO_NAME.test(name) && !name.endsWith(".git");
}

function fullNameValid(provider: ProviderId, value: string): boolean {
  const parts = segmentsOf(value);
  if (parts === null) return false;
  switch (provider) {
    case "github":
    case "local_fixture": {
      const [owner, name] = parts;
      return (
        parts.length === 2 &&
        owner !== undefined &&
        name !== undefined &&
        GITHUB_OWNER.test(owner) &&
        repoNameOk(name)
      );
    }
    case "gitlab":
      return (
        value.length <= GITLAB_MAX_TOTAL &&
        parts.length >= 2 &&
        parts.length <= 21 &&
        parts.every(
          (part) =>
            GITLAB_SEGMENT.test(part) &&
            !GITLAB_FORBIDDEN_SUFFIXES.some((suffix) => part.endsWith(suffix)),
        )
      );
    case "local_checkout": {
      const [prefix, name] = parts;
      return (
        parts.length === 2 &&
        prefix === "local" &&
        name !== undefined &&
        repoNameOk(name)
      );
    }
  }
}

export function validateFullName(
  provider: ProviderId,
  value: string,
): FieldResult {
  if (value === "") return issue("required", "Enter the repository name.");
  return fullNameValid(provider, value)
    ? null
    : issue("invalid_full_name", INVALID_FULL_NAME);
}

export function validateCredentialRef(value: string): FieldResult {
  if (value === "")
    return issue(
      "required",
      "Enter the name of the server environment variable that holds the token.",
    );
  if (hasTokenPrefix(value))
    return issue("token_prefix", TOKEN_PREFIX_MESSAGE, true);
  if (!CREDENTIAL_REF_PATTERN.test(value)) {
    return issue(
      "invalid_credential_ref",
      "Use 3 to 64 characters: capital letters, digits and underscores, starting with a letter.",
    );
  }
  return null;
}

export function validateAttestation(checked: boolean): FieldResult {
  return checked
    ? null
    : issue("required", "Confirm that the credential is read-only.");
}

export function validateProviderInstance(
  value: string,
  labels: readonly string[],
): FieldResult {
  return labels.includes(value)
    ? null
    : issue("invalid_instance", "Choose one of the listed instances.");
}

const REF = /^[A-Za-z0-9._/-]{1,200}$/;

/** Optional Git ref; an empty value is valid and means the default branch. */
export function validateRef(value: string): FieldResult {
  if (value === "") return null;
  if (
    !REF.test(value) ||
    value.startsWith("/") ||
    value.startsWith("-") ||
    value.endsWith("/") ||
    value.endsWith(".lock") ||
    value.includes("..") ||
    value.includes("//") ||
    value.includes("@{")
  ) {
    return issue(
      "invalid_ref",
      "Enter a branch, tag or commit name, or leave the field empty.",
    );
  }
  return null;
}

export function validateScanFileSize(
  sizeBytes: number,
  maxBytes: number,
): FieldResult {
  if (!Number.isFinite(sizeBytes) || sizeBytes <= 0)
    return issue("empty_file", "The file is empty.");
  if (sizeBytes > maxBytes) {
    return issue(
      "file_too_large",
      `The file is larger than the ${formatBytes(maxBytes)} limit.`,
    );
  }
  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes >= 1024 * 1024)
    return `${Math.round((bytes / (1024 * 1024)) * 10) / 10} MiB`;
  if (bytes >= 1024) return `${Math.round((bytes / 1024) * 10) / 10} KiB`;
  return `${bytes} bytes`;
}

/** ISO 8601 timestamp with a zone, as the API expects for `generated_at`. */
export function validateGeneratedAt(value: string): FieldResult {
  if (value === "") return null;
  const zoned =
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;
  if (!zoned.test(value) || Number.isNaN(Date.parse(value))) {
    return issue(
      "invalid_timestamp",
      "Enter a date and time with a zone, for example 2025-01-31T09:30:00Z.",
    );
  }
  return null;
}
