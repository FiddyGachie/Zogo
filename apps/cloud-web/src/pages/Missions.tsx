import { ActionLink, Badge, BentoCell, BentoGrid, GlassCard, Link, SampleBadge, RegionEmpty, RemoteView } from "@zogo/ui";
import type { ReactElement } from "react";
import { useMission, useMissionEvents, useMissionEvidence, useMissionReport, useSampleLists } from "../cloud/data";
import { formatTime, humanize } from "../cloud/present";
import { IdLookup } from "../components/IdLookup";
import { Page } from "../components/Frame";
import { Facts, StateBadge } from "../components/Parts";

export function MissionsPage(): ReactElement {
  const samples = useSampleLists();
  return (
    <Page title="Missions" description="A mission is a recorded unit of work with its own timeline, evidence and report.">
      <BentoGrid aria-label="Mission tools">
        <BentoCell span={{ lg: 6, md: 12 }}>
          <GlassCard as="section" title="Open a mission" actions={<SampleBadge />}>
            <IdLookup label="Mission ID" hint="The ID of a mission in this workspace, in UUID format." basePath="/missions" submitLabel="Open mission" />
          </GlassCard>
        </BentoCell>
        <BentoCell span={{ lg: 6, md: 12 }}>
          <GlassCard as="section" title="Recent missions" actions={<SampleBadge />}>
            {samples !== null ? (
              <ul className="cloud-record-list" aria-label="Sample missions">
                {samples.missions.map((mission) => (
                  <li key={mission.mission_id}>
                    <Link to={`/missions/${mission.mission_id}`}>{mission.objective}</Link> <StateBadge state={mission.state} />
                  </li>
                ))}
              </ul>
            ) : (
              <RegionEmpty
                headingLevel={3}
                title="Mission list not available yet"
                description="Missions open by ID for now. You can also reach one from a remediation."
                action={
                  <ActionLink to="/remediations" variant="secondary" icon="task_alt">
                    Go to remediation
                  </ActionLink>
                }
              />
            )}
          </GlassCard>
        </BentoCell>
      </BentoGrid>
    </Page>
  );
}

export function MissionDetailPage({ missionId }: { readonly missionId: string }): ReactElement {
  const mission = useMission(missionId);
  const events = useMissionEvents(missionId);
  const evidence = useMissionEvidence(missionId);
  const report = useMissionReport(missionId);
  return (
    <Page
      title="Mission"
      eyebrow="Missions"
      actions={
        <ActionLink to="/missions" arrow={false}>
          Open another
        </ActionLink>
      }
    >
      <RemoteView state={mission.state} onRetry={mission.reload} loadingLabel="Loading mission" errorTitle="Mission unavailable" empty={() => null}>
        {(row) => (
          <BentoGrid aria-label="Mission details">
            <BentoCell span={{ lg: 12 }}>
              <GlassCard
                title={row.objective}
                actions={
                  <>
                    <SampleBadge />
                    <StateBadge state={row.state} />
                  </>
                }
              >
                <Facts
                  items={[
                    ["Type", humanize(row.mission_type)],
                    ["State reason", row.state_reason === "" ? "none recorded" : humanize(row.state_reason)],
                    ["Created", formatTime(row.created_at)],
                    ["Updated", formatTime(row.updated_at)],
                    ["Deadline", formatTime(row.deadline_at)],
                    ["Correlation ID", <code key="c">{row.correlation_id}</code>],
                  ]}
                />
                {row.cancel_requested ? <p className="cloud-muted">Cancellation has been requested.</p> : null}
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 6, md: 6 }}>
              <GlassCard as="section" title="Tasks">
                {row.tasks.length === 0 ? (
                  <RegionEmpty headingLevel={3} title="No tasks recorded" description="This mission has no task graph yet." />
                ) : (
                  <ol className="cloud-list">
                    {row.tasks.map((task) => (
                      <li key={task.task_id}>
                        {humanize(task.name)} <StateBadge state={task.status} />
                        <span className="cloud-muted"> · attempts {task.attempt_count}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 6, md: 6 }}>
              <GlassCard as="section" title="Approvals waiting">
                {row.pending_approvals.length === 0 ? (
                  <RegionEmpty headingLevel={3} title="No approvals waiting" description="Nothing is paused for a human decision." />
                ) : (
                  <ul className="cloud-list">
                    {row.pending_approvals.map((approval) => (
                      <li key={approval.approval_id}>
                        <Badge tone="warning">pending</Badge> expires {formatTime(approval.expires_at)}
                      </li>
                    ))}
                  </ul>
                )}
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 6, md: 12 }}>
              <GlassCard as="section" title="Timeline">
                <RemoteView
                  state={events.state}
                  onRetry={events.reload}
                  loadingLabel="Loading timeline"
                  errorTitle="Timeline unavailable"
                  headingLevel={3}
                  empty={(items) => (items.length === 0 ? <RegionEmpty headingLevel={3} title="No events yet" description="No audit events have been recorded for this mission." /> : null)}
                >
                  {(items) => (
                    <ol className="cloud-timeline">
                      {items.map((event) => (
                        <li key={event.event_id}>
                          <strong>{humanize(event.event_type)}</strong>
                          <span className="cloud-muted">
                            {" "}
                            · {event.actor_kind} · {formatTime(event.created_at)}
                          </span>
                        </li>
                      ))}
                    </ol>
                  )}
                </RemoteView>
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 6, md: 12 }}>
              <GlassCard as="section" title="Evidence">
                <RemoteView
                  state={evidence.state}
                  onRetry={evidence.reload}
                  loadingLabel="Loading evidence"
                  errorTitle="Evidence unavailable"
                  headingLevel={3}
                  empty={(items) => (items.length === 0 ? <RegionEmpty headingLevel={3} title="No evidence collected" description="No independent evidence has been recorded for this mission." /> : null)}
                >
                  {(items) => (
                    <ul className="cloud-evidence">
                      {items.map((item) => (
                        <li key={item.evidence_id}>
                          <p>
                            <Badge tone="info">{item.label}</Badge> <code>{item.locator ?? "no locator"}</code>{" "}
                            <span className="cloud-muted">from {item.source ?? "unknown source"}</span>
                          </p>
                          <p className="cloud-muted">
                            Observed {formatTime(item.observed_at)} · fresh until {formatTime(item.fresh_until)} · confidence {item.confidence ?? "not stated"}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </RemoteView>
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 12 }}>
              <GlassCard as="section" title="Report" description="Checks passed, failed or skipped. A model statement is not verification.">
                <RemoteView state={report.state} onRetry={report.reload} loadingLabel="Loading report" errorTitle="Report unavailable" headingLevel={3} empty={() => null}>
                  {(data) => (
                    <>
                      {data.checks.length === 0 ? (
                        <RegionEmpty headingLevel={3} title="No verification checks recorded" description="Without a passed required check this mission cannot be treated as verified." />
                      ) : (
                        <ul className="cloud-list">
                          {data.checks.map((check) => (
                            <li key={check.rule_id}>
                              <code>{check.rule_id}</code> <StateBadge state={check.result} /> {check.required ? "required" : "optional"}
                              {check.reason !== null ? <span className="cloud-muted"> · {check.reason}</span> : null}
                            </li>
                          ))}
                        </ul>
                      )}
                      {data.uncertainties.length > 0 ? (
                        <>
                          <h3 className="cloud-subheading">Uncertainties</h3>
                          <ul className="cloud-list">
                            {data.uncertainties.map((text) => (
                              <li key={text}>{text}</li>
                            ))}
                          </ul>
                        </>
                      ) : null}
                    </>
                  )}
                </RemoteView>
              </GlassCard>
            </BentoCell>
          </BentoGrid>
        )}
      </RemoteView>
    </Page>
  );
}
