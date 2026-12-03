import type { ReactElement } from "react";
import { Badge, BentoCell, BentoGrid, EmptyState, GlassCard, InlineNotice, Link, PageHeader, useApiClient } from "@zogo/ui";
import { AsyncView } from "../Async";
import { formatTime, freshnessTone, humanize, severityTone } from "../format";
import { parseIncidentDetail, parseReport, type IncidentDetail } from "../model";
import { HomePage, SimulatedRecord } from "../simulation";
import { useAsync } from "../useAsync";

function Detail({ incident }: { readonly incident: IncidentDetail }): ReactElement {
  const client = useApiClient();
  const id = encodeURIComponent(incident.incidentId);
  const report = useAsync(() => client.request(`/home/incidents/${id}/report`, { parse: parseReport }), `r:${incident.incidentId}`);
  const containment = incident.containment;
  return (
    <>
      <BentoGrid aria-label="Incident summary">
        <BentoCell span={{ lg: 4, md: 6 }}>
          <GlassCard
            headingLevel={2}
            title="Incident"
            actions={<Badge tone={severityTone(incident.severity)}>{incident.severity}</Badge>}
            tone={severityTone(incident.severity) === "danger" ? "danger" : "warning"}
          >
            <SimulatedRecord simulated={incident.simulated}>
              <dl className="home-facts">
                <dt>Hazard</dt>
                <dd>{humanize(incident.hazardType)}</dd>
                <dt>Zone</dt>
                <dd>{incident.zoneId}</dd>
                <dt>Status</dt>
                <dd>{humanize(incident.status)}</dd>
                <dt>Opened</dt>
                <dd>{formatTime(incident.openedAt)}</dd>
                <dt>Assessment</dt>
                <dd>
                  {humanize(incident.assessmentBasis)}
                  {incident.ambiguityCodes.length > 0 ? ` (${incident.ambiguityCodes.map(humanize).join(", ")})` : ""}
                </dd>
              </dl>
            </SimulatedRecord>
          </GlassCard>
        </BentoCell>
        <BentoCell span={{ lg: 4, md: 6 }}>
          <GlassCard headingLevel={2} title="Containment and approval" actions={<Badge tone="warning">SIMULATED</Badge>}>
            <SimulatedRecord simulated={containment.simulated}>
              <p>
                Containment status: <strong>{humanize(containment.status)}</strong>
              </p>
              <InlineNotice tone="info">
                Simulated containment is not configured yet, so it cannot be requested or approved, and nothing has been actuated. Approval state is not served by the API yet. Even when enabled, a simulated action does not physically protect a real household.
              </InlineNotice>
            </SimulatedRecord>
          </GlassCard>
        </BentoCell>
        <BentoCell span={{ lg: 4, md: 12 }}>
          <GlassCard headingLevel={2} title="Verification" actions={<Badge tone="warning">SIMULATED</Badge>}>
            <AsyncView
              state={report.state}
              label="verification report"
              headingLevel={3}
              onRetry={report.reload}
              empty={{ title: "No report", description: "No report is available." }}
            >
              {(data) => (
                <SimulatedRecord simulated={data.simulated}>
                  <p>
                    <Badge tone={data.complete ? "success" : "warning"}>{data.complete ? "Report complete" : "Report incomplete"}</Badge>
                  </p>
                  <p>No verification checks have passed or failed: none have been run for this incident, and no containment success is claimed.</p>
                  <p className="home-muted">{data.readbackDisclosure}</p>
                  <p className="home-muted">As of {formatTime(data.asOf)}. Rule catalog {data.catalogVersion}.</p>
                </SimulatedRecord>
              )}
            </AsyncView>
          </GlassCard>
        </BentoCell>
      </BentoGrid>

      <section aria-labelledby="home-signals-title" className="home-section">
        <h2 id="home-signals-title">Signals</h2>
        {incident.signals.length === 0 ? (
          <EmptyState title="No signals" headingLevel={3} description="This incident has no recorded rule signals." />
        ) : (
          <BentoGrid aria-label="Signals">
            {incident.signals.map((signal) => (
              <BentoCell key={`${signal.ruleId}:${signal.checksum}`} span={{ lg: 4, md: 6 }}><GlassCard
                headingLevel={3}
                title={humanize(signal.ruleId)}
                actions={<Badge tone={freshnessTone(signal.freshness)}>{signal.freshness}</Badge>}
              >
                <SimulatedRecord simulated={signal.simulated}>
                  <dl className="home-facts">
                    <dt>Role</dt>
                    <dd>{humanize(signal.role)}</dd>
                    <dt>Value</dt>
                    <dd>
                      {signal.value} {signal.unit}
                    </dd>
                    <dt>Observed</dt>
                    <dd>{formatTime(signal.observedAt)}</dd>
                    <dt>Source</dt>
                    <dd>{humanize(signal.source)}</dd>
                    <dt>Sensor</dt>
                    <dd>{signal.sensorId}</dd>
                  </dl>
                </SimulatedRecord>
              </GlassCard></BentoCell>
            ))}
          </BentoGrid>
        )}
      </section>

      <section aria-labelledby="home-timeline-title" className="home-section">
        <h2 id="home-timeline-title">Timeline</h2>
        {incident.timeline.length === 0 ? (
          <EmptyState title="No timeline entries" headingLevel={3} description="No events have been recorded for this incident." />
        ) : (
          <GlassCard headingLevel={3} title="Events" as="section">
            <ol className="home-timeline">
              {incident.timeline.map((entry) => (
                <li key={`${entry.at}:${entry.linkId}`}>
                  <SimulatedRecord simulated={entry.simulated}>
                    <time dateTime={entry.at}>{formatTime(entry.at)}</time> {humanize(entry.type)}: {entry.summary}
                  </SimulatedRecord>
                </li>
              ))}
            </ol>
          </GlassCard>
        )}
      </section>

      <section aria-labelledby="home-guidance-title" className="home-section">
        <h2 id="home-guidance-title">Recommendations, assumptions and limitations</h2>
        <BentoGrid>
          <BentoCell span={{ lg: 4, md: 12 }}><GlassCard headingLevel={3} title="Recommended actions">
            {incident.recommendedActions.length === 0 ? (
              <p>No recommended actions.</p>
            ) : (
              <ul>
                {incident.recommendedActions.map((action) => (
                  <li key={action.code}>{action.text}</li>
                ))}
              </ul>
            )}
          </GlassCard></BentoCell>
          <BentoCell span={{ lg: 4, md: 6 }}><GlassCard headingLevel={3} title="Assumptions">
            {incident.assumptions.length === 0 ? (
              <p>None recorded.</p>
            ) : (
              <ul>
                {incident.assumptions.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            )}
          </GlassCard></BentoCell>
          <BentoCell span={{ lg: 4, md: 6 }}><GlassCard headingLevel={3} title="Limitations">
            {incident.limitations.length === 0 ? (
              <p>None recorded.</p>
            ) : (
              <ul>
                {incident.limitations.map((item) => (
                  <li key={item.code}>{item.text}</li>
                ))}
              </ul>
            )}
          </GlassCard></BentoCell>
        </BentoGrid>
      </section>
    </>
  );
}

export function IncidentPage({ incidentId }: { readonly incidentId: string }): ReactElement {
  const client = useApiClient();
  const { state, reload } = useAsync(
    () => client.request(`/home/incidents/${encodeURIComponent(incidentId)}`, { parse: parseIncidentDetail }),
    incidentId,
  );
  return (
    <HomePage>
      <PageHeader
        eyebrow={<Link to={state.status === "success" ? `/households/${encodeURIComponent(state.data.householdId)}` : "/"}>Back</Link>}
        title="Incident"
        description="Simulated incident record, signals, containment and verification."
      />
      <AsyncView
        state={state}
        label="incident"
        onRetry={reload}
        empty={{ title: "Incident not found", description: "No such incident." }}
      >
        {(incident) => <Detail incident={incident} />}
      </AsyncView>
    </HomePage>
  );
}
