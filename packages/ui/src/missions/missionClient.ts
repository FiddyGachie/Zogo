import { ErrorEnvelopeSchema, MissionResponseSchema, type MissionResponse } from "@zogo/contracts";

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
  body: { mission_type: string; objective: string; inputs: Record<string, unknown> },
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
    throw new MissionApiError(envelope.success ? envelope.data.error.message : "The request failed.", response.status);
  }
  const parsed = MissionResponseSchema.safeParse(payload);
  if (!parsed.success) throw new MissionApiError("The server returned an unexpected response.", response.status);
  return parsed.data;
}
