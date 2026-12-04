import {
  ErrorEnvelopeSchema,
  MeResponseSchema,
  type ErrorBody,
  type MeResponse,
} from "@zogo/contracts";
import type { AuthProvider } from "./auth";

export const TENANT_HEADER = "X-Zogo-Tenant";

export type FetchLike = (
  input: string,
  init?: RequestInit,
) => Promise<Response>;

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

/** A request body that is sent as-is, not JSON-encoded. */
export interface RawBody {
  readonly data: ArrayBuffer;
  readonly contentType: string;
}

export interface ApiRequestOptions<T> {
  readonly config: ApiConfig;
  /** Sent only as the `X-Zogo-Tenant` header, never in the URL or body. */
  readonly tenantId: string | undefined;
  /** Path below `config.baseUrl`, starting with `/`. */
  readonly path: string;
  readonly method?: string;
  /** JSON-serialised when present. */
  readonly body?: unknown;
  /** Sent unchanged with the given `Content-Type` (for example an uploaded file). Excludes `body`. */
  readonly rawBody?: RawBody;
  readonly headers?: Readonly<Record<string, string>>;
  /** Validates the decoded JSON; throw to reject. Defaults to returning the payload unchecked. */
  readonly parse?: (payload: unknown) => T;
}

/** Authenticated JSON request with the shared error mapping. Throws `ApiError` on any failure. */
export async function apiRequest<T>(options: ApiRequestOptions<T>): Promise<T> {
  const { config, tenantId, path } = options;
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...options.headers,
  };
  const token = await config.auth.getToken();
  if (token !== null) headers["Authorization"] = `Bearer ${token}`;
  if (tenantId !== undefined && tenantId !== "")
    headers[TENANT_HEADER] = tenantId;
  const init: RequestInit = { method: options.method ?? "GET", headers };
  if (options.body !== undefined && options.rawBody !== undefined) {
    throw new TypeError(
      "A request cannot have both a JSON body and a raw body.",
    );
  }
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  } else if (options.rawBody !== undefined) {
    headers["Content-Type"] = options.rawBody.contentType;
    init.body = options.rawBody.data;
  }
  const doFetch: FetchLike =
    config.fetchImpl ?? ((input, requestInit) => fetch(input, requestInit));
  let response: Response;
  try {
    response = await doFetch(`${config.baseUrl}${path}`, init);
  } catch {
    throw new ApiError(0, "The server could not be reached.", null);
  }
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (response.ok) {
    try {
      return options.parse === undefined
        ? (payload as T)
        : options.parse(payload);
    } catch {
      throw new ApiError(
        response.status,
        "The server returned an unexpected response.",
        null,
      );
    }
  }
  const envelope = ErrorEnvelopeSchema.safeParse(payload);
  if (envelope.success) {
    throw new ApiError(
      response.status,
      envelope.data.error.message,
      envelope.data.error,
    );
  }
  throw new ApiError(response.status, "The request failed.", null);
}

/**
 * `GET {baseUrl}/me`. The tenant is conveyed only through the `X-Zogo-Tenant`
 * header; the request has no body, so it cannot carry `tenant_id` or `app_id` (R17.7).
 */
export function fetchMe(
  config: ApiConfig,
  tenantId: string | undefined,
): Promise<MeResponse> {
  return apiRequest({
    config,
    tenantId,
    path: "/me",
    parse: (payload) => MeResponseSchema.parse(payload),
  });
}
