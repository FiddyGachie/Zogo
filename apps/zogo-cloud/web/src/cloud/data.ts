/**
 * Cloud data hooks. Each returns either live API data or sample fixtures, never both:
 * when the sample workspace is on, the live request is not made at all (path `null`), and
 * turning it off issues a fresh live request. Components read only from these hooks.
 */
import { ApiError, useApiClient, useSampleMode } from "@zogo/ui";
import { useCallback, useState } from "react";
import {
  parseFinding,
  parseFindings,
  parseForecast,
  parseMission,
  parseMissionEvents,
  parseMissionEvidence,
  parseMissionReport,
  parseRemediation,
  parseRepositories,
  parseRepository,
  parseRiskReport,
  parseScanImports,
  type Finding,
  type Forecast,
  type Mission,
  type MissionEvent,
  type MissionEvidenceItem,
  type MissionReport,
  type Remediation,
  type Repository,
  type RiskReport,
  type ScanImport,
} from "./model";
import { getSampleWorkspace, type SampleWorkspace } from "./sample/fixtures";
import { useRemote, type Remote, type RemoteResult } from "./useRemote";
import { deriveWorkflow, type WorkflowState } from "./workflow";

export type DataSource = "live" | "sample";

export interface CloudResult<T> extends RemoteResult<T> {
  readonly source: DataSource;
}

const NOOP = (): void => undefined;

export const SAMPLE_MISSING_MESSAGE =
  "This record is not part of the sample workspace.";

/** True only when the build allows sample mode and the user turned it on. */
export function useSampleActive(): boolean {
  const { enabled } = useSampleMode();
  return __ZOGO_SAMPLE_WORKSPACE__ && enabled;
}

function useCloudResource<T>(
  path: string | null,
  parse: (payload: unknown) => T,
  fromSample: (sample: SampleWorkspace) => T | undefined,
): CloudResult<T> {
  const sampleOn = useSampleActive();
  const live = useRemote(sampleOn ? null : path, parse);
  if (__ZOGO_SAMPLE_WORKSPACE__ && sampleOn) {
    const data = fromSample(getSampleWorkspace());
    const state: Remote<T> =
      data === undefined
        ? { status: "error", error: new Error(SAMPLE_MISSING_MESSAGE) }
        : { status: "success", data };
    return { state, reload: NOOP, source: "sample" };
  }
  return { ...live, source: "live" };
}

const seg = (id: string): string => encodeURIComponent(id);

export const useRepositories = (): CloudResult<readonly Repository[]> =>
  useCloudResource(
    "/cloud/repositories",
    parseRepositories,
    (s) => s.repositories,
  );

export const useRepository = (id: string): CloudResult<Repository> =>
  useCloudResource(`/cloud/repositories/${seg(id)}`, parseRepository, (s) =>
    s.repositories.find((r) => r.repository_id === id),
  );

export const useScanImports = (
  repositoryId: string,
): CloudResult<readonly ScanImport[]> =>
  useCloudResource(
    `/cloud/repositories/${seg(repositoryId)}/scan-imports`,
    parseScanImports,
    (s) => s.scanImports[repositoryId],
  );

export const useFindings = (): CloudResult<readonly Finding[]> =>
  useCloudResource("/cloud/findings", parseFindings, (s) => s.findings);

export const useFinding = (id: string): CloudResult<Finding> =>
  useCloudResource(`/cloud/findings/${seg(id)}`, parseFinding, (s) =>
    s.findings.find((f) => f.finding_id === id),
  );

export const useRiskReport = (): CloudResult<RiskReport> =>
  useCloudResource("/cloud/risk-report", parseRiskReport, (s) => s.riskReport);

/** `assessmentId === null` keeps the region idle; the caller renders its own empty state. */
export const useForecast = (
  assessmentId: string | null,
): CloudResult<Forecast> =>
  useCloudResource(
    assessmentId === null
      ? null
      : `/cloud/assessments/${seg(assessmentId)}/forecast`,
    parseForecast,
    (s) => (assessmentId === null ? undefined : s.forecasts[assessmentId]),
  );

export const useMission = (id: string): CloudResult<Mission> =>
  useCloudResource(`/missions/${seg(id)}`, parseMission, (s) =>
    s.missions.find((m) => m.mission_id === id),
  );

export const useMissionEvents = (
  id: string,
): CloudResult<readonly MissionEvent[]> =>
  useCloudResource(
    `/missions/${seg(id)}/events`,
    parseMissionEvents,
    (s) => s.missionEvents[id],
  );

export const useMissionEvidence = (
  id: string,
): CloudResult<readonly MissionEvidenceItem[]> =>
  useCloudResource(
    `/missions/${seg(id)}/evidence`,
    parseMissionEvidence,
    (s) => s.missionEvidence[id],
  );

export const useMissionReport = (id: string): CloudResult<MissionReport> =>
  useCloudResource(
    `/missions/${seg(id)}/report`,
    parseMissionReport,
    (s) => s.missionReports[id],
  );

export const useRemediation = (id: string): CloudResult<Remediation> =>
  useCloudResource(`/cloud/remediations/${seg(id)}`, parseRemediation, (s) =>
    s.remediations.find((r) => r.remediation_id === id),
  );

/**
 * The API has no list endpoint for missions or remediations; records are opened by ID.
 * In sample mode the fixtures are small enough to list. Returns null for live data.
 */
export function useSampleLists(): {
  readonly missions: readonly Mission[];
  readonly remediations: readonly Remediation[];
  readonly assessmentId: string;
} | null {
  const sampleOn = useSampleActive();
  if (!(__ZOGO_SAMPLE_WORKSPACE__ && sampleOn)) return null;
  const sample = getSampleWorkspace();
  return {
    missions: sample.missions,
    remediations: sample.remediations,
    assessmentId: sample.assessmentId,
  };
}

function countOf<T>(state: Remote<readonly T[]>): number | null {
  return state.status === "success" ? state.data.length : null;
}

export interface OverviewData {
  readonly repositories: CloudResult<readonly Repository[]>;
  readonly findings: CloudResult<readonly Finding[]>;
  readonly risk: CloudResult<RiskReport>;
  readonly workflow: WorkflowState;
  readonly source: DataSource;
}

export function useOverview(): OverviewData {
  const repositories = useRepositories();
  const findings = useFindings();
  const risk = useRiskReport();
  const workflow = deriveWorkflow({
    repositories: countOf(repositories.state),
    findings: countOf(findings.state),
    scoredRisks:
      risk.state.status === "success" ? risk.state.data.items.length : null,
  });
  return {
    repositories,
    findings,
    risk,
    workflow,
    source: repositories.source,
  };
}

export type RemediationKind = "issue" | "patch";

/**
 * Whether the `issue` remediation control is offered. The finding payload carries no repository,
 * so the answer is `false` only when repositories loaded and none of them is on GitHub; while
 * loading or on error the control stays (the server still refuses an unsupported request).
 */
export function useIssueRemediationAvailable(): boolean {
  const { state } = useRepositories();
  if (state.status !== "success" || state.data.length === 0) return true;
  return state.data.some((repository) => repository.provider_id === "github");
}

export interface RemediationRequestState {
  readonly busy: RemediationKind | null;
  readonly failure: string | null;
  /** True in sample mode: write actions are disabled and nothing is sent. */
  readonly blocked: boolean;
  request(kind: RemediationKind): Promise<Remediation | null>;
}

/** POSTs a remediation request. It only queues work for human approval; nothing is applied. */
export function useRemediationRequest(
  findingId: string,
): RemediationRequestState {
  const client = useApiClient();
  const blocked = useSampleActive();
  const [busy, setBusy] = useState<RemediationKind | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const request = useCallback(
    async (kind: RemediationKind): Promise<Remediation | null> => {
      if (blocked) return null;
      setBusy(kind);
      setFailure(null);
      try {
        const row = await client.request(
          `/cloud/findings/${seg(findingId)}/remediations`,
          {
            method: "POST",
            body: { remediation_type: kind },
            parse: parseRemediation,
          },
        );
        setBusy(null);
        return row;
      } catch (error) {
        setFailure(
          error instanceof ApiError
            ? error.message
            : "The remediation request failed.",
        );
        setBusy(null);
        return null;
      }
    },
    [blocked, client, findingId],
  );
  return { busy, failure, blocked, request };
}

export interface ApprovalState {
  readonly busy: boolean;
  readonly failure: string | null;
  readonly blocked: boolean;
  /** Returns a validation message, or null after the decision was recorded (or failed; see `failure`). */
  approve(
    rationale: string,
  ): Promise<{ readonly ok: boolean; readonly validation: string | null }>;
}

/** Records an approval decision. The server checks the approver's role and re-validates policy. */
export function useRemediationApproval(
  remediationId: string,
  onDone: () => void,
): ApprovalState {
  const client = useApiClient();
  const blocked = useSampleActive();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const approve = useCallback(
    async (rationale: string) => {
      const text = rationale.trim();
      if (text === "")
        return { ok: false, validation: "A rationale is required." };
      if (blocked) return { ok: false, validation: null };
      setFailure(null);
      setBusy(true);
      try {
        await client.request(
          `/cloud/remediations/${seg(remediationId)}/decision`,
          {
            method: "POST",
            body: { decision: "approve", rationale: text },
            parse: parseRemediation,
          },
        );
        onDone();
        return { ok: true, validation: null };
      } catch (cause) {
        setFailure(
          cause instanceof ApiError
            ? cause.message
            : "The decision could not be recorded.",
        );
        return { ok: false, validation: null };
      } finally {
        setBusy(false);
      }
    },
    [blocked, client, onDone, remediationId],
  );
  return { busy, failure, blocked, approve };
}
