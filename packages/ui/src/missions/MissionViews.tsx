/**
 * Read-only mission views. Components render; grouping, ordering, staleness and selection
 * live in `missionState.ts` and the hooks in `useMission.ts`. Every API string is rendered
 * as a React text child, never as HTML. No `<main>` is rendered: `AppShell` owns it.
 */
import type {
  MissionDetailResponse,
  MissionEvent,
  MissionEvidenceItem,
  MissionReportResponse,
} from "@zogo/contracts";
import { useMemo, type ReactElement, type ReactNode } from "react";
import { Badge, Button } from "../components/Primitives";
import { GlassCard } from "../components/Layout";
import type { MissionClient } from "./missionClient";
import {
  EVIDENCE_LABELS,
  groupEvidence,
  humanizeToken,
  isNeedsAttention,
  orderTasks,
  selectPendingApprovals,
  stateTone,
  tasksNeedingAttention,
  unresolvedIntents,
  type AsyncState,
  type EvidenceEntry,
} from "./missionState";
import {
  useMissionDetail,
  useMissionEvents,
  useMissionEvidence,
  useMissionReport,
  type TimelineData,
} from "./useMission";

export type { AsyncState } from "./missionState";

/** Text badge: the state word is always visible, the tone is only decoration. */
function StateText({ kind, value }: { readonly kind: string; readonly value: string }): ReactElement {
  return (
    <Badge tone={stateTone(value)}>
      <span className="zogo-visually-hidden">{kind}: </span>
      {humanizeToken(value)}
    </Badge>
  );
}

interface RegionProps<T> {
  readonly title: string;
  /** Plural noun used in the empty and loading text, e.g. "events". */
  readonly noun: string;
  readonly state: AsyncState<T>;
  readonly onRetry?: (() => void) | undefined;
  readonly headingLevel?: 2 | 3;
  readonly children: (data: T) => ReactNode;
}

/** Renders exactly one of loading, empty, error or success for one region. */
export function Region<T>({ title, noun, state, onRetry, headingLevel = 2, children }: RegionProps<T>): ReactElement {
  let body: ReactNode;
  switch (state.status) {
    case "loading":
      body = <p role="status">Loading {noun}</p>;
      break;
    case "empty":
      body = <p role="status">No {noun}</p>;
      break;
    case "error":
      body = (
        <div role="alert">
          <p>{state.message}</p>
          {state.code !== undefined ? <p>Error code: {state.code}</p> : null}
          {state.correlationId !== undefined ? <p>Correlation ID: {state.correlationId}</p> : null}
          {onRetry !== undefined ? (
            <Button variant="secondary" onClick={onRetry}>
              Retry loading {noun}
            </Button>
          ) : null}
        </div>
      );
      break;
    case "success":
      body = (
        <>
          <p role="status" className="zogo-visually-hidden">
            Loaded {noun}
          </p>
          {children(state.data)}
        </>
      );
      break;
  }
  return (
    <GlassCard as="section" title={title} headingLevel={headingLevel} tone={state.status === "error" ? "danger" : "neutral"}>
      <div aria-busy={state.status === "loading"}>{body}</div>
    </GlassCard>
  );
}

function Fact({ term, children }: { readonly term: string; readonly children: ReactNode }): ReactElement {
  return (
    <div>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Attention({
  mission,
  intents,
}: {
  readonly mission: MissionDetailResponse;
  readonly intents: readonly { intentId: string; reason: string | null }[];
}): ReactElement | null {
  const tasks = tasksNeedingAttention(mission.tasks);
  if (!isNeedsAttention(mission.state) && tasks.length === 0 && intents.length === 0) return null;
  return (
    <section aria-labelledby="mission-attention-heading" data-attention="true">
      <h3 id="mission-attention-heading">Needs attention</h3>
      <p>
        {isNeedsAttention(mission.state)
          ? `This mission is in needs attention (${humanizeToken(mission.state_reason || "no reason recorded")}). An operator must reconcile it.`
          : "Some work has an uncertain outcome."}
      </p>
      <h4>Tasks needing attention</h4>
      {tasks.length === 0 ? (
        <p>No tasks need attention</p>
      ) : (
        <ul>
          {tasks.map((task) => (
            <li key={task.task_id}>
              {task.name} (status: needs attention)
            </li>
          ))}
        </ul>
      )}
      <h4>Unresolved action intents</h4>
      {intents.length === 0 ? (
        <p>No unresolved action intents in the loaded events</p>
      ) : (
        <ul>
          {intents.map((intent) => (
            <li key={intent.intentId}>
              Intent {intent.intentId} (status: unresolved)
              {intent.reason !== null ? `, reason: ${humanizeToken(intent.reason)}` : ""}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export interface MissionDetailViewProps {
  readonly state: AsyncState<MissionDetailResponse>;
  /** Events already loaded by the timeline, used to list unresolved intents. */
  readonly events?: readonly MissionEvent[];
  readonly onRetry?: () => void;
}

/** Mission fields, task graph with status, pending approvals and the needs-attention panel. */
export function MissionDetail({ state, events = [], onRetry }: MissionDetailViewProps): ReactElement {
  const intents = useMemo(() => unresolvedIntents(events), [events]);
  return (
    <Region title="Mission" noun="mission" state={state} onRetry={onRetry}>
      {(mission) => {
        const tasks = orderTasks(mission.tasks);
        const approvals = selectPendingApprovals(mission);
        return (
          <>
            <h3>{mission.objective}</h3>
            <dl>
              <Fact term="State">
                <StateText kind="Mission state" value={mission.state} />
              </Fact>
              <Fact term="State reason">{mission.state_reason === "" ? "none" : humanizeToken(mission.state_reason)}</Fact>
              <Fact term="Cancel requested">{mission.cancel_requested ? "yes" : "no"}</Fact>
              <Fact term="Mission ID">{mission.mission_id}</Fact>
              <Fact term="Mission type">{mission.mission_type}</Fact>
              <Fact term="App">{mission.app_id}</Fact>
              <Fact term="Correlation ID">{mission.correlation_id}</Fact>
              <Fact term="Created">{mission.created_at}</Fact>
              <Fact term="Updated">{mission.updated_at}</Fact>
              <Fact term="Deadline">{mission.deadline_at}</Fact>
            </dl>
            <Attention mission={mission} intents={intents} />
            <section aria-labelledby="mission-tasks-heading">
              <h3 id="mission-tasks-heading">Tasks</h3>
              {tasks.length === 0 ? (
                <p role="status">No tasks</p>
              ) : (
                <table>
                  <caption className="zogo-visually-hidden">Task graph, dependencies first</caption>
                  <thead>
                    <tr>
                      <th scope="col">Task</th>
                      <th scope="col">Status</th>
                      <th scope="col">Attempts</th>
                      <th scope="col">Depends on</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tasks.map((task) => (
                      <tr key={task.task_id}>
                        <th scope="row">{task.name}</th>
                        <td>
                          <StateText kind="Task status" value={task.status} />
                        </td>
                        <td>{task.attempt_count}</td>
                        <td>
                          {task.depends_on.length === 0
                            ? "none"
                            : task.depends_on
                              .map((id) => mission.tasks.find((t) => t.task_id === id)?.name ?? id)
                              .join(", ")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
            <section aria-labelledby="mission-approvals-heading">
              <h3 id="mission-approvals-heading">Pending approvals</h3>
              {approvals.length === 0 ? (
                <p role="status">No pending approvals</p>
              ) : (
                <ul>
                  {approvals.map((approval) => (
                    <li key={approval.approval_id}>
                      <p>Approval {approval.approval_id} (status: pending)</p>
                      <p>Expires: {approval.expires_at}</p>
                      <pre>{JSON.stringify(approval.action_summary, null, 2)}</pre>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        );
      }}
    </Region>
  );
}

export interface MissionTimelineViewProps {
  readonly state: AsyncState<TimelineData>;
  readonly onRetry?: () => void;
  readonly onLoadMore?: () => void;
  readonly loadingMore?: boolean;
  readonly loadMoreError?: string | null;
}

/** Events in `sequence` order with a load-more control that pages by `after_sequence`. */
export function MissionTimeline({
  state,
  onRetry,
  onLoadMore,
  loadingMore = false,
  loadMoreError = null,
}: MissionTimelineViewProps): ReactElement {
  return (
    <Region title="Timeline" noun="events" state={state} onRetry={onRetry}>
      {(data) => (
        <>
          <ol aria-label="Mission events in sequence order">
            {data.events.map((event) => (
              <li key={event.event_id}>
                <p>
                  <strong>#{event.sequence}</strong> {humanizeToken(event.event_type)}
                </p>
                <p>
                  Actor: {event.actor_kind}, at {event.created_at}, correlation {event.correlation_id}
                </p>
              </li>
            ))}
          </ol>
          {loadMoreError !== null ? <p role="alert">{loadMoreError}</p> : null}
          {data.hasMore ? (
            <Button variant="secondary" onClick={onLoadMore} loading={loadingMore} loadingLabel="Loading more events">
              Load more events
            </Button>
          ) : (
            <p>End of timeline</p>
          )}
        </>
      )}
    </Region>
  );
}

function EvidenceRows({ entries }: { readonly entries: readonly EvidenceEntry[] }): ReactElement {
  return (
    <ul>
      {entries.map(({ item, stale }) => (
        <li key={item.evidence_id}>
          <p>
            {item.evidence_id} (label: {item.label})
            {stale ? " [STALE: past fresh_until]" : ""}
          </p>
          <dl>
            <Fact term="Source">{item.source ?? "unknown"}</Fact>
            <Fact term="Locator">{item.locator ?? "none"}</Fact>
            <Fact term="Collected">{item.collected_at}</Fact>
            <Fact term="Observed">{item.observed_at ?? "unknown"}</Fact>
            <Fact term="Fresh until">{item.fresh_until ?? "no expiry"}</Fact>
            <Fact term="Confidence">{item.confidence ?? "none"}</Fact>
            <Fact term="Checksum">{item.checksum ?? "none"}</Fact>
          </dl>
        </li>
      ))}
    </ul>
  );
}

export interface MissionEvidenceViewProps {
  readonly state: AsyncState<readonly MissionEvidenceItem[]>;
  readonly onRetry?: () => void;
  /** Injectable clock so staleness is deterministic in tests. */
  readonly now?: Date;
}

/** Evidence in five label groups, each item carrying a text stale marker when past `fresh_until`. */
export function MissionEvidence({ state, onRetry, now }: MissionEvidenceViewProps): ReactElement {
  return (
    <Region title="Evidence" noun="evidence" state={state} onRetry={onRetry}>
      {(items) => {
        const grouped = groupEvidence(items, now ?? new Date());
        return (
          <>
            {EVIDENCE_LABELS.map((label) => (
              <section key={label} aria-labelledby={`evidence-${label}`}>
                <h3 id={`evidence-${label}`}>
                  {label} evidence ({grouped.groups[label].length})
                </h3>
                {grouped.groups[label].length === 0 ? (
                  <p>No {label} evidence</p>
                ) : (
                  <EvidenceRows entries={grouped.groups[label]} />
                )}
              </section>
            ))}
            {grouped.unknownLabel.length > 0 ? (
              <section aria-labelledby="evidence-other">
                <h3 id="evidence-other">Other evidence ({grouped.unknownLabel.length})</h3>
                <EvidenceRows entries={grouped.unknownLabel} />
              </section>
            ) : null}
          </>
        );
      }}
    </Region>
  );
}

function ReportBody({ report }: { readonly report: MissionReportResponse }): ReactElement {
  const evidenceEntries = Object.entries(report.evidence);
  return (
    <>
      <section aria-labelledby="report-scope">
        <h3 id="report-scope">Objective and final state</h3>
        <dl>
          <Fact term="Objective">{report.objective}</Fact>
          <Fact term="State">
            <StateText kind="Mission state" value={report.state} />
          </Fact>
          <Fact term="Mission ID">{report.mission_id}</Fact>
        </dl>
      </section>
      <section aria-labelledby="report-findings">
        <h3 id="report-findings">Findings</h3>
        {report.findings.length === 0 ? (
          <p>No findings</p>
        ) : (
          <ul>
            {report.findings.map((finding) => (
              <li key={finding.finding_id}>
                <p>{finding.text}</p>
                <p>
                  Evidence:{" "}
                  {finding.evidence_ids.length === 0 ? "none cited" : finding.evidence_ids.join(", ")}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="report-evidence">
        <h3 id="report-evidence">Evidence register</h3>
        {evidenceEntries.length === 0 ? (
          <p>No evidence in the report</p>
        ) : (
          <ul>
            {evidenceEntries.map(([id, record]) => (
              <li key={id}>
                {id}: {typeof record["label"] === "string" ? `label ${record["label"]}` : "label unknown"}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="report-verification">
        <h3 id="report-verification">Verification</h3>
        {report.verification_checks.length === 0 ? (
          <p>No verification checks</p>
        ) : (
          <table>
            <caption className="zogo-visually-hidden">Verification checks</caption>
            <thead>
              <tr>
                <th scope="col">Rule</th>
                <th scope="col">Required</th>
                <th scope="col">Result</th>
                <th scope="col">Reason</th>
              </tr>
            </thead>
            <tbody>
              {report.verification_checks.map((check) => (
                <tr key={check.rule_id}>
                  <th scope="row">{check.rule_id}</th>
                  <td>{check.required ? "required" : "optional"}</td>
                  <td>
                    <StateText kind="Check result" value={check.result} />
                  </td>
                  <td>{check.reason ?? "none"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section aria-labelledby="report-uncertainties" data-attention={report.uncertainties.length > 0}>
        <h3 id="report-uncertainties">Uncertainties</h3>
        {report.uncertainties.length === 0 ? (
          <p>No uncertainties recorded</p>
        ) : (
          <ul>
            {report.uncertainties.map((entry, index) => (
              <li key={`${index}:${entry}`}>{entry}</li>
            ))}
          </ul>
        )}
      </section>
      <p>Narrative is not a source of truth. Every section above comes from persisted records.</p>
    </>
  );
}

export interface MissionReportViewProps {
  readonly state: AsyncState<MissionReportResponse>;
  readonly onRetry?: () => void;
}

export function MissionReport({ state, onRetry }: MissionReportViewProps): ReactElement {
  return (
    <Region title="Report" noun="report" state={state} onRetry={onRetry}>
      {(report) => <ReportBody report={report} />}
    </Region>
  );
}

export interface MissionPageProps {
  readonly client: MissionClient;
  readonly missionId: string;
  readonly eventPageSize?: number;
}

/** Detail, timeline, evidence and report for one mission. Mount inside `AppShell`; renders no `<main>`. */
export function MissionPage({ client, missionId, eventPageSize }: MissionPageProps): ReactElement {
  const detail = useMissionDetail(client, missionId);
  const timeline = useMissionEvents(client, missionId, eventPageSize);
  const evidence = useMissionEvidence(client, missionId);
  const report = useMissionReport(client, missionId);
  const loadedEvents = useMemo(
    () => (timeline.state.status === "success" ? timeline.state.data.events : []),
    [timeline.state],
  );
  return (
    <div>
      <MissionDetail state={detail.state} events={loadedEvents} onRetry={detail.retry} />
      <MissionTimeline
        state={timeline.state}
        onRetry={timeline.retry}
        onLoadMore={timeline.loadMore}
        loadingMore={timeline.loadingMore}
        loadMoreError={timeline.loadMoreError}
      />
      <MissionEvidence state={evidence.state} onRetry={evidence.retry} />
      <MissionReport state={report.state} onRetry={report.retry} />
    </div>
  );
}
