import { ActionLink, Button, Field, GlassCard, InlineNotice, Input, LoadingState, RegionEmpty, SampleBadge, Select } from "@zogo/ui";
import { useEffect, useRef, type ReactElement } from "react";
import { useSampleActive } from "../cloud/data";
import { formatTime } from "../cloud/present";
import type { ScanImport } from "../cloud/model";
import type { Remote } from "../cloud/useRemote";
import {
  DEPENDENCY_NOTE,
  NO_SCANS_IMPORTED,
  NO_SCANS_SELECTED,
  NO_TIMESTAMP_NOTE,
  SCAN_FILE_ACCEPT,
  SCAN_FORMAT_LABELS,
  SCAN_FORMATS_ALL,
  SCAN_IMPORT_SCOPE_NOTE,
  canImportAndAssess,
  formatBytes,
  useCapabilities,
  useRole,
  useScanImport,
  useStartAssessment,
  type Capabilities,
  type ScanFormat,
} from "../forms";

interface Failure {
  readonly message: string;
  readonly correlationId?: string | undefined;
}

/** Error summary: `role="alert"`, takes focus whenever `signal` changes. */
function Summary({ testId, signal, failure, children }: { readonly testId: string; readonly signal: number; readonly failure: Failure | null; readonly children?: ReactElement | null }): ReactElement | null {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (signal > 0) ref.current?.focus();
  }, [signal]);
  if (failure === null) return null;
  return (
    <div ref={ref} role="alert" tabIndex={-1} className="cloud-form-alert" data-testid={testId}>
      <p>
        <strong>{failure.message}</strong>
      </p>
      {children ?? null}
      {failure.correlationId !== undefined ? <p className="cloud-muted">Correlation ID: {failure.correlationId}</p> : null}
    </div>
  );
}

interface ImportProps {
  readonly repositoryId: string;
  readonly capabilities: Capabilities;
  readonly disabled: boolean;
  readonly onImported: () => void;
}

export function ScanImportForm({ repositoryId, capabilities, disabled, onImported }: ImportProps): ReactElement {
  const form = useScanImport(repositoryId, capabilities.max_scan_bytes, capabilities.scan_formats, onImported);
  const pending = form.status === "pending";
  const { summary, result } = form;
  return (
    <form onSubmit={(event) => void form.submit(event)} noValidate className="cloud-form" aria-busy={pending || undefined}>
      <Summary testId="import-error-summary" signal={form.focusSignal} failure={summary}>
        {summary !== null && summary.details.length > 0 ? (
          <ul className="cloud-list" aria-label="Problems found in the file">
            {summary.details.map((detail, index) => (
              <li key={`${detail.path}-${index}`}>
                <span className="cloud-mono">{detail.path}</span>: {detail.reason}
              </li>
            ))}
          </ul>
        ) : null}
      </Summary>
      {pending ? (
        <p role="status" className="cloud-muted">
          Uploading
        </p>
      ) : null}
      {result !== null ? (
        <div role="status" className="cloud-form-success">
          <p>
            <strong>Scan file imported.</strong>
          </p>
          <dl className="cloud-facts">
            <div>
              <dt>Import ID</dt>
              <dd>{result.import_id}</dd>
            </div>
            <div>
              <dt>Tool</dt>
              <dd>
                {result.tool_name} {result.tool_version}
              </dd>
            </div>
            <div>
              <dt>Results</dt>
              <dd>{result.result_count}</dd>
            </div>
            <div>
              <dt>Generated</dt>
              <dd>{result.generated_at === null ? "unknown" : formatTime(result.generated_at)}</dd>
            </div>
            <div>
              <dt>Checksum</dt>
              <dd className="cloud-mono">{result.checksum}</dd>
            </div>
          </dl>
        </div>
      ) : null}
      <fieldset className="cloud-fieldset" disabled={disabled || pending}>
        <legend className="zogo-visually-hidden">Scan file import</legend>
        <Select
          label="Format"
          required
          hint={SCAN_IMPORT_SCOPE_NOTE}
          value={form.format}
          error={form.errors["format"] ?? form.errors["format_name"]}
          onChange={(event) => form.setFormat(event.target.value as ScanFormat)}
        >
          {(form.formats.length === 0 ? SCAN_FORMATS_ALL : form.formats).map((item) => (
            <option key={item} value={item}>
              {SCAN_FORMAT_LABELS[item]}
            </option>
          ))}
        </Select>
        <Field
          label="Scan file"
          required
          hint={`A .json or .sarif file, up to ${formatBytes(capabilities.max_scan_bytes)}.`}
          error={form.errors["file"]}
        >
          {(control) => (
            <input
              {...control}
              key={form.inputKey}
              type="file"
              accept={SCAN_FILE_ACCEPT}
              className="zogo-control"
              onChange={(event) => form.setFile(event.target.files?.[0] ?? null)}
            />
          )}
        </Field>
        {form.fileName !== null && form.fileSize !== null ? (
          <p className="cloud-muted">
            Selected: <span className="cloud-mono">{form.fileName}</span> ({formatBytes(form.fileSize)})
          </p>
        ) : null}
        {form.showGeneratedAt ? (
          <Input
            label="Generated at (optional)"
            hint={NO_TIMESTAMP_NOTE}
            error={form.errors["generated_at"]}
            value={form.generatedAt}
            placeholder="2025-01-31T09:30:00Z"
            autoComplete="off"
            onChange={(event) => form.setGeneratedAt(event.target.value)}
          />
        ) : null}
        <div className="cloud-form__actions">
          <Button type="submit" loading={pending} loadingLabel="Uploading" disabled={disabled}>
            Import scan file
          </Button>
        </div>
      </fieldset>
    </form>
  );
}

interface AssessProps {
  readonly repositoryId: string;
  readonly imports: Remote<readonly ScanImport[]>;
  readonly horizons: readonly number[];
  readonly disabled: boolean;
  readonly onStarted?: () => void;
}

export function StartAssessmentForm({ repositoryId, imports, horizons, disabled, onStarted }: AssessProps): ReactElement {
  const list = imports.status === "success" ? imports.data : [];
  const form = useStartAssessment(repositoryId, list, horizons, onStarted);
  const pending = form.status === "pending";
  const { summary, result } = form;
  return (
    <form onSubmit={(event) => void form.submit(event)} noValidate className="cloud-form" aria-busy={pending || undefined}>
      <Summary testId="assessment-error-summary" signal={form.focusSignal} failure={summary} />
      {pending ? (
        <p role="status" className="cloud-muted">
          Starting assessment
        </p>
      ) : null}
      {result !== null ? (
        <div role="status" className="cloud-form-success">
          <p>
            <strong>Assessment started.</strong>
          </p>
          <dl className="cloud-facts">
            <div>
              <dt>Assessment ID</dt>
              <dd className="cloud-mono">{result.assessmentId}</dd>
            </div>
            <div>
              <dt>State</dt>
              <dd>{result.state}</dd>
            </div>
          </dl>
          <p className="cloud-muted">Keep the assessment ID: the risk report page loads a forecast by assessment ID.</p>
          <ActionLink to="/risk" variant="secondary">
            Open risk report
          </ActionLink>
        </div>
      ) : null}
      <fieldset className="cloud-fieldset" disabled={disabled || pending}>
        <legend className="zogo-visually-hidden">Start assessment</legend>
        <Input
          label="Branch, tag or commit (optional)"
          hint="Leave empty to use the default branch."
          placeholder="Default branch"
          error={form.errors["ref"]}
          value={form.ref}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          maxLength={200}
          onChange={(event) => form.setRef(event.target.value)}
        />
        <fieldset className="cloud-fieldset" aria-describedby="assessment-scans-note">
          <legend>Scan files to include</legend>
          <p id="assessment-scans-note" className="cloud-muted">
            {DEPENDENCY_NOTE}
          </p>
          {imports.status === "loading" ? <LoadingState label="Loading" skeletons={1} /> : null}
          {imports.status === "error" ? <p className="cloud-muted">Scan files could not be loaded.</p> : null}
          {imports.status === "success" && list.length === 0 ? <p>{NO_SCANS_IMPORTED}</p> : null}
          {list.length > 0 ? (
            <ul className="cloud-plain-list">
              {list.map((item) => (
                <li key={item.import_id}>
                  <label>
                    <input
                      type="checkbox"
                      className="cloud-checkbox"
                      checked={form.selected.includes(item.import_id)}
                      onChange={(event) => form.toggleScan(item.import_id, event.target.checked)}
                    />{" "}
                    {item.tool_name} {item.tool_version} ({SCAN_FORMAT_LABELS[item.format as ScanFormat] ?? item.format}, {item.result_count} results)
                  </label>
                </li>
              ))}
            </ul>
          ) : null}
          {form.errors["scan_import_ids"] !== undefined ? <p className="zogo-field__error">{form.errors["scan_import_ids"]}</p> : null}
          {list.length > 0 && form.selected.length === 0 ? <p className="cloud-muted">{NO_SCANS_SELECTED}</p> : null}
        </fieldset>
        {form.horizons.length > 0 ? (
          <Select
            label="Forecast horizon"
            hint="A risk scenario over this many days. It is not a prediction."
            value={form.horizon === null ? "" : String(form.horizon)}
            error={form.errors["forecast_horizon_days"]}
            onChange={(event) => form.setHorizon(Number(event.target.value))}
          >
            {form.horizons.map((days) => (
              <option key={days} value={String(days)}>
                {days} days
              </option>
            ))}
          </Select>
        ) : null}
        <div className="cloud-form__actions">
          <Button type="submit" loading={pending} loadingLabel="Starting assessment" disabled={disabled}>
            Start assessment
          </Button>
        </div>
      </fieldset>
    </form>
  );
}

const NO_CAPABILITIES: Capabilities = {
  providers: [],
  scan_formats: [],
  max_scan_bytes: 1,
  forecast_horizon_days_options: [30],
  remediation_types_by_provider: {},
};

interface PanelProps {
  readonly repositoryId: string;
  readonly imports: Remote<readonly ScanImport[]>;
  readonly reloadImports: () => void;
}

/** Cards on `/repositories/:repositoryId`: role gate, sample gate, capabilities states, then the forms. */
export function RepositoryActionsPanel({ repositoryId, imports, reloadImports }: PanelProps): ReactElement | null {
  const role = useRole();
  const sample = useSampleActive();
  const allowed = role.status === "known" && canImportAndAssess(role.role);
  const capabilities = useCapabilities(allowed && !sample);
  if (!allowed) return null;

  let body: ReactElement;
  if (sample) {
    body = (
      <>
        <InlineNotice tone="info">SAMPLE workspace: importing a scan file and starting an assessment are disabled and nothing is sent.</InlineNotice>
        <GlassCard as="section" title="Import a scan file" actions={<SampleBadge />}>
          <ScanImportForm repositoryId={repositoryId} capabilities={NO_CAPABILITIES} disabled onImported={reloadImports} />
        </GlassCard>
        <GlassCard as="section" title="Start an assessment" actions={<SampleBadge />}>
          <StartAssessmentForm repositoryId={repositoryId} imports={imports} horizons={[30]} disabled />
        </GlassCard>
      </>
    );
  } else if (capabilities.state.status === "loading") {
    body = <LoadingState label="Loading" skeletons={1} />;
  } else if (capabilities.state.status === "error") {
    body = (
      <div role="alert" className="cloud-form-alert">
        <p>
          <strong>Scan import unavailable</strong>
        </p>
        <p>{capabilities.state.message}</p>
        {capabilities.state.correlationId !== undefined ? <p className="cloud-muted">Correlation ID: {capabilities.state.correlationId}</p> : null}
        <Button variant="secondary" onClick={capabilities.retry}>
          Try again
        </Button>
      </div>
    );
  } else if (capabilities.state.status === "empty") {
    body = <RegionEmpty headingLevel={3} title="No providers are enabled" description="This deployment has no Git provider enabled, so scan files cannot be imported." />;
  } else {
    const caps = capabilities.state.data;
    body = (
      <>
        <GlassCard as="section" title="Import a scan file" description="Findings are derived only from files you import." actions={<SampleBadge />}>
          <ScanImportForm repositoryId={repositoryId} capabilities={caps} disabled={false} onImported={reloadImports} />
        </GlassCard>
        <GlassCard as="section" title="Start an assessment" description="Assess this repository from the scan files you choose." actions={<SampleBadge />}>
          <StartAssessmentForm repositoryId={repositoryId} imports={imports} horizons={caps.forecast_horizon_days_options} disabled={false} />
        </GlassCard>
      </>
    );
  }
  return <div className="cloud-stack">{body}</div>;
}
