/**
 * Maps an API failure to a display-safe summary plus per-field messages. Only the API's own
 * `error.details` are used; submitted values are never echoed.
 */
import { ApiError } from "@zogo/ui";

export interface FormFailure {
  readonly message: string;
  readonly code: string;
  readonly correlationId?: string;
  /** Message per form field, keyed by the field's name in the request body. */
  readonly fields: Readonly<Record<string, string>>;
  /** `path` and `reason` pairs of a `scan_import_invalid` response. */
  readonly scanDetails: readonly { readonly path: string; readonly reason: string }[];
  /** Scope names of a `credential_write_scope_detected` response. */
  readonly scopes: readonly string[];
}

const GENERIC = "The request failed.";

const str = (value: unknown): string | null => (typeof value === "string" && value !== "" ? value : null);

function fieldOf(detail: Readonly<Record<string, unknown>>): string | null {
  const loc = detail["loc"];
  if (!Array.isArray(loc) || loc.length === 0) return null;
  const last: unknown = loc[loc.length - 1];
  return typeof last === "string" ? last : null;
}

export function mapFormFailure(error: unknown, knownFields: readonly string[]): FormFailure {
  if (!(error instanceof ApiError)) {
    return { message: GENERIC, code: "request_failed", fields: {}, scanDetails: [], scopes: [] };
  }
  const body = error.error;
  if (body === null) {
    return {
      message: error.message === "" ? GENERIC : error.message,
      code: `http_${error.status}`,
      fields: {},
      scanDetails: [],
      scopes: [],
    };
  }
  const fields: Record<string, string> = {};
  const scanDetails: { path: string; reason: string }[] = [];
  const scopes: string[] = [];
  for (const detail of body.details) {
    const field = fieldOf(detail);
    if (field !== null && knownFields.includes(field) && fields[field] === undefined) {
      fields[field] = str(detail["msg"]) ?? "This value was not accepted.";
    }
    const path = str(detail["path"]);
    const reason = str(detail["reason"]);
    if (path !== null && reason !== null) scanDetails.push({ path, reason });
    const scope = str(detail["scope"]);
    if (scope !== null) scopes.push(scope);
    const many = detail["scopes"];
    if (Array.isArray(many)) for (const item of many) if (typeof item === "string") scopes.push(item);
  }
  return {
    message: body.message,
    code: body.code,
    correlationId: body.correlation_id,
    fields,
    scanDetails,
    scopes,
  };
}
