import { ErrorEnvelopeSchema, MeResponseSchema, type ErrorBody, type MeResponse } from "@zogo/contracts";
import type { AuthProvider } from "./auth";

export const TENANT_HEADER = "X-Zogo-Tenant";

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export interface ApiConfig {
  readonly baseUrl: string;
  readonly auth: AuthProvider;
  readonly fetchImpl?: FetchLike;
}

/** A non-2xx or unusable response from the API. `error` is null for non-envelope bodies. */
export class ApiError extends Error {
  readonly status: number;
  readonly error: ErrorBody | null;

  constructor(status: number, message: string, error: ErrorBody | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.error = error;
  }
}

/**
 * `GET {baseUrl}/me`. The tenant is conveyed only through the `X-Zogo-Tenant`
 * header; the request has no body, so it cannot carry `tenant_id` or `app_id` (R17.7).
 */
export async function fetchMe(config: ApiConfig, tenantId: string | undefined): Promise<MeResponse> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = await config.auth.getToken();
  if (token !== null) headers["Authorization"] = `Bearer ${token}`;
  if (tenantId !== undefined && tenantId !== "") headers[TENANT_HEADER] = tenantId;

  const doFetch: FetchLike = config.fetchImpl ?? ((input, init) => fetch(input, init));
  const response = await doFetch(`${config.baseUrl}/me`, { method: "GET", headers });

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (response.ok) {
    const parsed = MeResponseSchema.safeParse(payload);
    if (!parsed.success) {
      throw new ApiError(response.status, "The server returned an unexpected response.", null);
    }
    return parsed.data;
  }

  const envelope = ErrorEnvelopeSchema.safeParse(payload);
  if (envelope.success) {
    throw new ApiError(response.status, envelope.data.error.message, envelope.data.error);
  }
  throw new ApiError(response.status, "The request failed.", null);
}
