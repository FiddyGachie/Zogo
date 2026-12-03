/**
 * Runtime-validated read contracts for the mission routes under `/api/v1/missions`.
 *
 * Source of truth: `services/api/zogo_api/routes/missions.py` (`MissionResponse`,
 * `EventsResponse`, `EvidenceListResponse`) and `mission_core.domain.report.build_report`.
 * Field names are the snake_case names the API serialises. Datetimes arrive as ISO strings.
 * Objects are strict, matching the Pydantic `extra="forbid"` configuration.
 */
import { z } from "zod";

const JsonObjectSchema = z.record(z.string(), z.unknown());

export const MissionTaskSchema = z
  .object({
    task_id: z.string(),
    name: z.string(),
    status: z.string(),
    attempt_count: z.number().int(),
    depends_on: z.array(z.string()),
    correlation_id: z.string(),
  })
  .strict();
export type MissionTask = z.infer<typeof MissionTaskSchema>;

export const PendingApprovalSchema = z
  .object({
    approval_id: z.string(),
    action_summary: JsonObjectSchema,
    expires_at: z.string(),
  })
  .strict();
export type PendingApproval = z.infer<typeof PendingApprovalSchema>;

/** `GET /api/v1/missions/{mission_id}`. */
export const MissionDetailResponseSchema = z
  .object({
    mission_id: z.string(),
    mission_type: z.string(),
    app_id: z.string(),
    objective: z.string(),
    state: z.string(),
    state_reason: z.string(),
    cancel_requested: z.boolean(),
    correlation_id: z.string(),
    created_at: z.string(),
    updated_at: z.string(),
    deadline_at: z.string(),
    tasks: z.array(MissionTaskSchema),
    pending_approvals: z.array(PendingApprovalSchema),
  })
  .strict();
export type MissionDetailResponse = z.infer<typeof MissionDetailResponseSchema>;

export const MissionEventSchema = z
  .object({
    event_id: z.string(),
    sequence: z.number().int(),
    event_type: z.string(),
    correlation_id: z.string(),
    actor_kind: z.string(),
    payload: JsonObjectSchema,
    created_at: z.string(),
  })
  .strict();
export type MissionEvent = z.infer<typeof MissionEventSchema>;

/** `GET /api/v1/missions/{mission_id}/events`. */
export const MissionEventsResponseSchema = z
  .object({
    mission_id: z.string(),
    after_sequence: z.number().int().nonnegative(),
    limit: z.number().int().positive(),
    events: z.array(MissionEventSchema),
  })
  .strict();
export type MissionEventsResponse = z.infer<typeof MissionEventsResponseSchema>;

export const EvidenceLabelSchema = z.enum(["observed", "reported", "inferred", "assumed", "disputed"]);
export type EvidenceLabel = z.infer<typeof EvidenceLabelSchema>;

export const MissionEvidenceItemSchema = z
  .object({
    evidence_id: z.string(),
    label: z.string(),
    source: z.string().nullable(),
    locator: z.string().nullable(),
    checksum: z.string().nullable(),
    content_ref: z.string().nullable(),
    collected_at: z.string(),
    observed_at: z.string().nullable(),
    fresh_until: z.string().nullable(),
    confidence: z.string().nullable(),
    classification: z.string().nullable(),
    provenance: JsonObjectSchema,
    collector: z.string().nullable(),
  })
  .strict();
export type MissionEvidenceItem = z.infer<typeof MissionEvidenceItemSchema>;

/** `GET /api/v1/missions/{mission_id}/evidence`. */
export const MissionEvidenceListResponseSchema = z
  .object({
    mission_id: z.string(),
    label: z.string().nullable(),
    limit: z.number().int().positive(),
    evidence: z.array(MissionEvidenceItemSchema),
  })
  .strict();
export type MissionEvidenceListResponse = z.infer<typeof MissionEvidenceListResponseSchema>;

/** `GET /api/v1/missions/{mission_id}/report`. `narrative.source_of_truth` is always false. */
export const MissionReportResponseSchema = z
  .object({
    mission_id: z.string(),
    objective: z.string(),
    state: z.string(),
    findings: z.array(
      z.object({ finding_id: z.string(), text: z.string(), evidence_ids: z.array(z.string()) }).strict(),
    ),
    evidence: z.record(z.string(), JsonObjectSchema),
    verification_checks: z.array(
      z
        .object({
          rule_id: z.string(),
          required: z.boolean(),
          result: z.string(),
          reason: z.string().nullable(),
          evidence_ids: z.array(z.string()),
        })
        .strict(),
    ),
    uncertainties: z.array(z.string()),
    narrative: z.object({ source_of_truth: z.literal(false) }).strict(),
  })
  .strict();
export type MissionReportResponse = z.infer<typeof MissionReportResponseSchema>;
