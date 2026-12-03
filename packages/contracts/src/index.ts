/**
 * Runtime-validated wire contracts for the ZOGO API (`/api/v1`).
 *
 * Source of truth: the Pydantic models in `services/api/zogo_api`
 * (`errors.py`, `routes/me.py`, `routes/apps.py`, `routes/health.py`).
 * Keep these schemas equal to those models; every object is strict, matching
 * the Pydantic `extra="forbid"` configuration. Requirements 5.3, 11.10, 17.9, 17.10.
 */
import { z } from "zod";

/** One `error.details` entry. The API emits only `loc`/`msg` or named path/module keys, never input values. */
export const ErrorDetailSchema = z.record(z.string(), z.unknown());
export type ErrorDetail = z.infer<typeof ErrorDetailSchema>;

export const ErrorBodySchema = z
  .object({
    code: z.string(),
    message: z.string(),
    correlation_id: z.string(),
    details: z.array(ErrorDetailSchema),
  })
  .strict();
export type ErrorBody = z.infer<typeof ErrorBodySchema>;

export const ErrorEnvelopeSchema = z
  .object({ error: ErrorBodySchema })
  .strict();
export type ErrorEnvelope = z.infer<typeof ErrorEnvelopeSchema>;

/** `GET /api/v1/me`. `issuer` and `subject` together form the identity key. */
export const MeResponseSchema = z
  .object({
    issuer: z.string(),
    subject: z.string(),
    tenant_id: z.string(),
    tenant_name: z.string(),
    role: z.string(),
    apps: z.array(z.string()),
  })
  .strict();
export type MeResponse = z.infer<typeof MeResponseSchema>;

/** One entry of `GET /api/v1/apps`. */
export const AppSummarySchema = z
  .object({
    app_id: z.string(),
    display_name: z.string(),
    manifest_version: z.number().int(),
  })
  .strict();
export type AppSummary = z.infer<typeof AppSummarySchema>;

export const AppListSchema = z.array(AppSummarySchema);
export type AppList = z.infer<typeof AppListSchema>;

/** `GET /api/v1/health`. */
export const HealthResponseSchema = z
  .object({ status: z.literal("ok") })
  .strict();
export type HealthResponse = z.infer<typeof HealthResponseSchema>;

export const CheckValueSchema = z.enum(["ok", "fail"]);
export type CheckValue = z.infer<typeof CheckValueSchema>;

/** `GET /api/v1/ready`; the body has this shape for both 200 and 503. */
export const ReadyResponseSchema = z
  .object({
    status: z.enum(["ready", "not_ready"]),
    checks: z
      .object({
        database: CheckValueSchema,
        migrations: CheckValueSchema,
        apps: CheckValueSchema,
      })
      .strict(),
  })
  .strict();
export type ReadyResponse = z.infer<typeof ReadyResponseSchema>;

export const MissionStateSchema = z.enum([
  "queued",
  "planning",
  "running",
  "awaiting_approval",
  "verifying",
  "succeeded",
  "failed",
  "cancelled",
  "needs_attention",
]);
export type MissionState = z.infer<typeof MissionStateSchema>;

export const MissionResponseSchema = z
  .object({
    mission_id: z.string(),
    app_id: z.string(),
    mission_type: z.string(),
    objective: z.string(),
    state: MissionStateSchema,
    created_at: z.string(),
  })
  .strict();
export type MissionResponse = z.infer<typeof MissionResponseSchema>;

export const MissionEventResponseSchema = z
  .object({
    mission_id: z.string(),
    after_sequence: z.number().int().nonnegative(),
    limit: z.number().int().positive(),
    events: z.array(z.unknown()),
  })
  .strict();
export type MissionEventResponse = z.infer<typeof MissionEventResponseSchema>;

export const MissionEvidenceResponseSchema = z
  .object({
    mission_id: z.string(),
    label: z.string().nullable(),
    limit: z.number().int().positive(),
    evidence: z.array(z.unknown()),
  })
  .strict();
export type MissionEvidenceResponse = z.infer<
  typeof MissionEvidenceResponseSchema
>;

export interface IdentityKey {
  readonly issuer: string;
  readonly subject: string;
}

/**
 * Two identities are the same only when both issuer and subject are equal
 * (Requirement 17.10). Comparing `subject` alone is never sufficient.
 */
export function sameIdentity(a: IdentityKey, b: IdentityKey): boolean {
  return a.issuer === b.issuer && a.subject === b.subject;
}

export * from "./missions";
