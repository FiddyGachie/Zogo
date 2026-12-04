/**
 * Logic of the start-assessment action. One Idempotency-Key per logical attempt: kept across a
 * retry of unchanged inputs, replaced after any input change and after a success.
 */
import { useApiClient } from "@zogo/ui";
import { useCallback, useRef, useState, type FormEvent } from "react";
import type { ScanImport } from "../cloud/model";
import { mapFormFailure } from "./errors";
import { IdempotencyKeys, fingerprintOf } from "./idempotency";
import { MAX_ASSESSMENT_SCANS, buildAssessmentRequest } from "./requests";
import { validateRef } from "./validators";

export const DEFAULT_HORIZON_DAYS = 30;
export const DEPENDENCY_NOTE = "Dependency findings need an imported scan file.";
export const NO_SCANS_SELECTED = "No scan files selected";
export const NO_SCANS_IMPORTED = "No scan files imported";
export const ISSUE_GITHUB_ONLY = "Issue creation is available for GitHub repositories only; a patch proposal can be requested instead";

export interface AssessmentResult {
  readonly assessmentId: string;
  /** As reported by the API, or `not reported`. */
  readonly state: string;
}

export function parseAssessmentResult(payload: unknown): AssessmentResult {
  if (typeof payload !== "object" || payload === null || Array.isArray(payload)) throw new Error("shape");
  const r = payload as Record<string, unknown>;
  const id = r["assessment_id"];
  if (typeof id !== "string" || id === "") throw new Error("shape:assessment_id");
  const raw = r["state"] ?? r["status"];
  return { assessmentId: id, state: typeof raw === "string" && raw !== "" ? raw : "not reported" };
}

export type AssessmentStatus = "idle" | "pending" | "success" | "error";

export interface AssessmentSummary {
  readonly message: string;
  readonly correlationId?: string | undefined;
  readonly code?: string | undefined;
}

export interface AssessmentForm {
  readonly ref: string;
  readonly selected: readonly string[];
  readonly horizon: number | null;
  readonly horizons: readonly number[];
  readonly status: AssessmentStatus;
  readonly errors: Readonly<Record<string, string>>;
  readonly summary: AssessmentSummary | null;
  readonly result: AssessmentResult | null;
  readonly focusSignal: number;
  readonly setRef: (value: string) => void;
  readonly toggleScan: (importId: string, checked: boolean) => void;
  readonly setHorizon: (value: number) => void;
  readonly submit: (event?: FormEvent) => Promise<void>;
}

const FIELDS: readonly string[] = ["ref", "scan_import_ids", "forecast_horizon_days"];

export function useStartAssessment(
  repositoryId: string,
  imports: readonly ScanImport[],
  horizons: readonly number[],
  onStarted?: () => void,
): AssessmentForm {
  const client = useApiClient();
  const keys = useRef(new IdempotencyKeys()).current;
  const [ref, setRefState] = useState("");
  const [selectedRaw, setSelected] = useState<readonly string[]>([]);
  const [chosenHorizon, setChosenHorizon] = useState<number | null>(null);
  const [status, setStatus] = useState<AssessmentStatus>("idle");
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});
  const [summary, setSummary] = useState<AssessmentSummary | null>(null);
  const [result, setResult] = useState<AssessmentResult | null>(null);
  const [focusSignal, setFocusSignal] = useState(0);
  const pending = useRef(false);

  const known = new Set(imports.map((item) => item.import_id));
  const selected = selectedRaw.filter((id) => known.has(id));
  const horizon =
    chosenHorizon !== null && horizons.includes(chosenHorizon)
      ? chosenHorizon
      : horizons.includes(DEFAULT_HORIZON_DAYS)
        ? DEFAULT_HORIZON_DAYS
        : (horizons[0] ?? null);

  const submit = useCallback(
    async (event?: FormEvent): Promise<void> => {
      event?.preventDefault();
      if (pending.current) return;
      const trimmed = ref.trim();
      const refIssue = validateRef(trimmed);
      const found: Record<string, string> = {};
      if (refIssue !== null) found["ref"] = refIssue.message;
      if (selected.length > MAX_ASSESSMENT_SCANS) found["scan_import_ids"] = `Choose at most ${MAX_ASSESSMENT_SCANS} scan files.`;
      if (Object.keys(found).length > 0) {
        setErrors(found);
        setSummary({ message: "Check the fields marked below. Nothing was sent." });
        setStatus("error");
        setFocusSignal((value) => value + 1);
        return;
      }
      const ordered = [...selected].sort();
      const key = keys.keyFor(fingerprintOf({ repositoryId, ref: trimmed, ids: ordered, horizon }));
      pending.current = true;
      setStatus("pending");
      setErrors({});
      setSummary(null);
      setResult(null);
      try {
        const request = buildAssessmentRequest({
          repositoryId,
          ref: trimmed,
          scanImportIds: ordered,
          ...(horizon === null ? {} : { forecastHorizonDays: horizon }),
          idempotencyKey: key,
        });
        const started = await client.request(request.path, {
          method: request.method,
          body: request.body,
          headers: request.headers,
          parse: parseAssessmentResult,
        });
        keys.complete();
        setResult(started);
        setStatus("success");
        setSelected([]);
        onStarted?.();
      } catch (error) {
        const failure = mapFormFailure(error, FIELDS);
        setErrors(failure.fields);
        setSummary({ message: failure.message, correlationId: failure.correlationId, code: failure.code });
        setStatus("error");
        setFocusSignal((value) => value + 1);
      } finally {
        pending.current = false;
      }
    },
    [client, horizon, keys, onStarted, ref, repositoryId, selected],
  );

  return {
    ref,
    selected,
    horizon,
    horizons,
    status,
    errors,
    summary,
    result,
    focusSignal,
    setRef: (value) => {
      setRefState(value);
      setErrors({});
    },
    toggleScan: (importId, checked) => {
      setSelected((current) => (checked ? (current.includes(importId) ? current : [...current, importId]) : current.filter((id) => id !== importId)));
      setErrors({});
    },
    setHorizon: (value) => {
      setChosenHorizon(value);
      setErrors({});
    },
    submit,
  };
}
