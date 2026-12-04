import {
  ErrorEnvelopeSchema,
  MissionDetailResponseSchema,
  MissionEventsResponseSchema,
  MissionEvidenceListResponseSchema,
  MissionReportResponseSchema,
  MissionResponseSchema,
  type EvidenceLabel,
  type MissionDetailResponse,
  type MissionEventsResponse,
  type MissionEvidenceListResponse,
  type MissionReportResponse,
  type MissionResponse,
} from "@zogo/contracts";
import { apiRequest, type ApiConfig, type FetchLike } from "../api";
import type { AuthProvider } from "../auth";

export interface MissionClientConfig {
  readonly baseUrl: string;
  /** Sent only as the `X-Zogo-App` header. */
  readonly appId: string;
  /** Source of the bearer token (the sessionStorage-backed session). */
  readonly auth: AuthProvider;
  /** Sent only as the `X-Zogo-Tenant` header, when the session has selected one. */
  readonly tenantId?: string;
  readonly fetchImpl?: FetchLike;
}

/** Read-only mission API. Every method is a GET; there is no write method on this object. */
export interface MissionClient {
  getMission(missionId: string): Promise<MissionDetailResponse>;
  listEvents(
    missionId: string,
    options?: { afterSequence?: number; limit?: number },
  ): Promise<MissionEventsResponse>;
  listEvidence(
    missionId: string,
    options?: { label?: EvidenceLabel; limit?: number },
  ): Promise<MissionEvidenceListResponse>;
  getReport(missionId: string): Promise<MissionReportResponse>;
}

/**
 * Typed GET-only client. Responses are validated with the contract schemas; failures throw
 * `ApiError` (`error` holds the parsed Error_Envelope body, or null if the body was not one).
 */
export function createMissionClient(
  config: MissionClientConfig,
): MissionClient {
  const get = <T>(
    path: string,
    schema: { parse(payload: unknown): T },
  ): Promise<T> => {
    const apiConfig: ApiConfig =
      config.fetchImpl === undefined
        ? { baseUrl: config.baseUrl, auth: config.auth }
        : {
            baseUrl: config.baseUrl,
            auth: config.auth,
            fetchImpl: config.fetchImpl,
          };
    return apiRequest<T>({
      config: apiConfig,
      tenantId: config.tenantId,
      path,
      method: "GET",
      headers: { "X-Zogo-App": config.appId },
      parse: (payload) => schema.parse(payload),
    });
  };
  const base = (missionId: string): string =>
    `/missions/${encodeURIComponent(missionId)}`;
  const query = (
    params: Record<string, string | number | undefined>,
  ): string => {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params))
      if (value !== undefined) search.set(key, String(value));
    const text = search.toString();
    return text === "" ? "" : `?${text}`;
  };
  return {
    getMission: (id) => get(base(id), MissionDetailResponseSchema),
    listEvents: (id, o = {}) =>
      get(
        `${base(id)}/events${query({ after_sequence: o.afterSequence, limit: o.limit })}`,
        MissionEventsResponseSchema,
      ),
    listEvidence: (id, o = {}) =>
      get(
        `${base(id)}/evidence${query({ label: o.label, limit: o.limit })}`,
        MissionEvidenceListResponseSchema,
      ),
    getReport: (id) => get(`${base(id)}/report`, MissionReportResponseSchema),
  };
}

export class MissionApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export async function createMission(
  baseUrl: string,
  appId: string,
  token: string | null,
  idempotencyKey: string,
  body: {
    mission_type: string;
    objective: string;
    inputs: Record<string, unknown>;
  },
): Promise<MissionResponse> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
    "X-Zogo-App": appId,
    "Idempotency-Key": idempotencyKey,
  };
  if (token !== null) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`${baseUrl}/missions`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const envelope = ErrorEnvelopeSchema.safeParse(payload);
    throw new MissionApiError(
      envelope.success ? envelope.data.error.message : "The request failed.",
      response.status,
    );
  }
  const parsed = MissionResponseSchema.safeParse(payload);
  if (!parsed.success)
    throw new MissionApiError(
      "The server returned an unexpected response.",
      response.status,
    );
  return parsed.data;
}
