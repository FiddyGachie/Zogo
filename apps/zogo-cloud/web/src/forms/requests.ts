/**
 * Typed request builders. Every body, query string and header is assembled field by field from
 * an explicit allowlist (never by spreading input), so `tenant_id`, `app_id`, `base_url` and a
 * token cannot reach the wire even if a caller passes extra properties. The tenant travels only
 * in the shared client's `X-Zogo-Tenant` header.
 */
import { isUuid } from "@zogo/ui";
import {
  CREDENTIAL_REF_PATTERN,
  hasTokenPrefix,
  validateFullName,
  validateGeneratedAt,
  validateRef,
  type ProviderId,
} from "./validators";

export class FormBuildError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "FormBuildError";
  }
}

export const FORBIDDEN_FIELDS: readonly string[] = [
  "tenant_id",
  "app_id",
  "base_url",
  "url",
  "host",
  "api_url",
  "endpoint",
  "token",
  "access_token",
];

export interface JsonRequest {
  readonly method: "POST";
  readonly path: string;
  readonly headers: Readonly<Record<string, string>>;
  readonly body: Readonly<Record<string, unknown>>;
}

export interface RawRequest {
  readonly method: "POST";
  readonly path: string;
  readonly headers: Readonly<Record<string, string>>;
  readonly rawBody: ArrayBuffer;
}

const seg = (id: string): string => encodeURIComponent(id);

function requireUuid(value: string, label: string): string {
  if (!isUuid(value))
    throw new FormBuildError(`${label} is not a valid identifier.`);
  return value.trim();
}

/** Final guard on a finished request: no forbidden key, no token-like value, no host in the path. */
export function assertSafeRequest(request: JsonRequest | RawRequest): void {
  if (
    !request.path.startsWith("/cloud/") ||
    /^[a-z][a-z0-9+.-]*:/i.test(request.path) ||
    request.path.includes("//")
  ) {
    throw new FormBuildError("Request path is not an API path.");
  }
  const query = request.path.split("?")[1] ?? "";
  for (const pair of query.split("&")) {
    const name = pair.split("=")[0] ?? "";
    if (FORBIDDEN_FIELDS.includes(decodeURIComponent(name)))
      throw new FormBuildError("Forbidden query field.");
  }
  if ("body" in request) {
    for (const [key, value] of Object.entries(request.body)) {
      if (FORBIDDEN_FIELDS.includes(key))
        throw new FormBuildError("Forbidden body field.");
      if (typeof value === "string" && hasTokenPrefix(value))
        throw new FormBuildError("A token cannot be sent.");
    }
  }
}

export interface ConnectRepositoryInput {
  readonly providerId: ProviderId;
  readonly fullName: string;
  /** GitLab only. */
  readonly providerInstance?: string | undefined;
  /** Name of a server environment variable; never the token. Not used by `local_checkout`. */
  readonly credentialRef?: string | undefined;
  readonly readOnlyAttestation?: boolean | undefined;
}

export function buildConnectRepositoryRequest(
  input: ConnectRepositoryInput,
): JsonRequest {
  const providerId = input.providerId;
  const fullName = input.fullName.trim();
  if (validateFullName(providerId, fullName) !== null)
    throw new FormBuildError("full_name is not valid.");
  const body: Record<string, unknown> = {
    provider_id: providerId,
    full_name: fullName,
  };
  if (providerId === "local_checkout") {
    // Credential and attestation are not part of this body at all.
  } else {
    const ref = input.credentialRef ?? "";
    if (hasTokenPrefix(ref) || !CREDENTIAL_REF_PATTERN.test(ref))
      throw new FormBuildError("credential_ref is not valid.");
    body["credential_ref"] = ref;
    body["read_only_attestation"] = input.readOnlyAttestation === true;
  }
  if (
    providerId === "gitlab" &&
    input.providerInstance !== undefined &&
    input.providerInstance !== ""
  ) {
    body["provider_instance"] = input.providerInstance;
  }
  const request: JsonRequest = {
    method: "POST",
    path: "/cloud/repositories",
    headers: {},
    body,
  };
  assertSafeRequest(request);
  return request;
}

export type ScanFormat = "sarif" | "pip_audit" | "npm_audit";
const SCAN_FORMATS: readonly ScanFormat[] = ["sarif", "pip_audit", "npm_audit"];

export interface ScanImportInput {
  readonly repositoryId: string;
  readonly format: ScanFormat;
  /** Only for formats that carry no timestamp. */
  readonly generatedAt?: string | undefined;
  /** The file bytes, sent unchanged. */
  readonly bytes: ArrayBuffer;
}

/**
 * Wire contract of `POST /cloud/repositories/{id}/scan-imports` as `apps/zogo-cloud/domain/zogo_cloud/routes.py`
 * declares it today: the format travels as `format_name` and there is no `generated_at`. The design
 * says `?format=&generated_at=`. Until the route follows the design, the client sends only what the
 * route accepts. When the route changes, set the name to `format` and the flag to `true`; the form
 * shows its `generated_at` input only while the flag is `true`.
 */
export const SCAN_IMPORT_FORMAT_PARAM = "format_name";
export const SCAN_IMPORT_SENDS_GENERATED_AT = false;

export function buildScanImportRequest(input: ScanImportInput): RawRequest {
  const id = requireUuid(input.repositoryId, "repository");
  if (!SCAN_FORMATS.includes(input.format))
    throw new FormBuildError("Unsupported scan format.");
  const params = [
    `${SCAN_IMPORT_FORMAT_PARAM}=${encodeURIComponent(input.format)}`,
  ];
  if (input.generatedAt !== undefined && input.generatedAt !== "") {
    if (validateGeneratedAt(input.generatedAt) !== null)
      throw new FormBuildError("generated_at is not valid.");
    if (SCAN_IMPORT_SENDS_GENERATED_AT)
      params.push(`generated_at=${encodeURIComponent(input.generatedAt)}`);
  }
  const request: RawRequest = {
    method: "POST",
    path: `/cloud/repositories/${seg(id)}/scan-imports?${params.join("&")}`,
    headers: {
      "Content-Type":
        input.format === "sarif"
          ? "application/sarif+json"
          : "application/json",
    },
    rawBody: input.bytes,
  };
  assertSafeRequest(request);
  return request;
}

export interface AssessmentInput {
  readonly repositoryId: string;
  readonly ref?: string | undefined;
  readonly scanImportIds: readonly string[];
  readonly forecastHorizonDays?: number | undefined;
  readonly idempotencyKey: string;
}

export const MAX_ASSESSMENT_SCANS = 10;

export function buildAssessmentRequest(input: AssessmentInput): JsonRequest {
  const id = requireUuid(input.repositoryId, "repository");
  if (input.idempotencyKey.trim() === "")
    throw new FormBuildError("An Idempotency-Key is required.");
  if (input.scanImportIds.length > MAX_ASSESSMENT_SCANS)
    throw new FormBuildError("Too many scan imports.");
  const body: Record<string, unknown> = {
    scan_import_ids: input.scanImportIds.map((item) =>
      requireUuid(item, "scan import"),
    ),
  };
  const ref = (input.ref ?? "").trim();
  if (ref !== "") {
    if (validateRef(ref) !== null)
      throw new FormBuildError("ref is not valid.");
    body["ref"] = ref;
  }
  if (input.forecastHorizonDays !== undefined) {
    if (
      !Number.isInteger(input.forecastHorizonDays) ||
      input.forecastHorizonDays <= 0
    ) {
      throw new FormBuildError("forecast_horizon_days is not valid.");
    }
    body["forecast_horizon_days"] = input.forecastHorizonDays;
  }
  const request: JsonRequest = {
    method: "POST",
    path: `/cloud/repositories/${seg(id)}/assessments`,
    headers: { "Idempotency-Key": input.idempotencyKey },
    body,
  };
  assertSafeRequest(request);
  return request;
}
