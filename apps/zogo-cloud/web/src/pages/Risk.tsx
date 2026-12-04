import { ActionLink, Badge, BentoCell, BentoGrid, Button, GlassCard, IdLookupField, InlineNotice, SampleBadge, RegionEmpty, RemoteView } from "@zogo/ui";
import { useState, type ReactElement } from "react";
import { useFindings, useForecast, useRiskReport, useSampleLists } from "../cloud/data";
import type { Finding, RiskItem } from "../cloud/model";
import { evidenceFreshness, humanize, severityTone } from "../cloud/present";
import { Page } from "../components/Frame";
import { FactorBreakdown, Facts } from "../components/Parts";

function RiskCard({ item, finding }: { readonly item: RiskItem; readonly finding: Finding | undefined }): ReactElement {
  const evidence = finding?.evidence.filter((entry) => item.evidence_ids.includes(entry.evidence_id)) ?? [];
  const freshness = evidenceFreshness(evidence);
  return (
    <GlassCard
      title={finding?.title ?? "Finding not in current list"}
      description={`Rank ${item.rank}`}
      actions={
        <>
          <SampleBadge />
          <Badge tone={severityTone(item.risk_band)}>{`${item.score} ${humanize(item.risk_band)}`}</Badge>
        </>
      }
      footer={
        <ActionLink to={`/findings/${item.finding_id}`} variant="secondary">
          Open finding and evidence
        </ActionLink>
      }
    >
      <FactorBreakdown item={item} />
      <Facts
        items={[
          ["Scoring version", item.scoring_version],
          [
            "Evidence freshness",
            freshness === "none" ? "No evidence loaded" : freshness === "stale" ? <Badge key="f" tone="warning">stale evidence</Badge> : <Badge key="f" tone="success">fresh evidence</Badge>,
          ],
        ]}
      />
    </GlassCard>
  );
}

function ForecastResult({ assessmentId }: { readonly assessmentId: string }): ReactElement {
  const { state, reload } = useForecast(assessmentId);
  return (
    <RemoteView
      state={state}
      onRetry={reload}
      loadingLabel="Loading forecast"
      errorTitle="Forecast unavailable"
      headingLevel={3}
      empty={(forecast) =>
        forecast.scenarios.length === 0 ? (
          <RegionEmpty
            headingLevel={3}
            title="No forecast scenarios available"
            description="No scenarios are available for this assessment. No risk scenario is shown because none is supported by evidence."
          />
        ) : null
      }
    >
      {(forecast) => (
        <ul className="cloud-list cloud-scenarios">
          {forecast.scenarios.map((scenario) => (
            <li key={scenario.title}>
              <strong>{scenario.title}</strong>
              <p>
                <Badge tone="info">probabilistic risk scenario</Badge> likelihood {scenario.likelihood_band}, confidence {scenario.confidence_label}
                {scenario.time_horizon_days === null ? "" : `, horizon ${scenario.time_horizon_days} days`}
              </p>
              <p className="cloud-muted">{scenario.probabilistic_label}</p>
              {scenario.assumptions.length > 0 ? (
                <>
                  <p>Assumptions:</p>
                  <ul>
                    {scenario.assumptions.map((assumption) => (
                      <li key={assumption}>{assumption}</li>
                    ))}
                  </ul>
                </>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </RemoteView>
  );
}

function ForecastCard(): ReactElement {
  const [assessmentId, setAssessmentId] = useState<string | null>(null);
  const samples = useSampleLists();
  return (
    <GlassCard
      as="section"
      title="Forecast scenarios"
      description="A forecast is a probabilistic risk scenario with stated assumptions. It is not a certain outcome."
      actions={<SampleBadge />}
    >
      <IdLookupField
        label="Assessment ID"
        hint="Assessments are opened by ID; enter the ID of one you started."
        submitLabel="Load forecast"
        invalidMessage="Enter a valid assessment ID in UUID format."
        onSubmit={setAssessmentId}
      />
      {samples !== null && assessmentId === null ? (
        <Button variant="ghost" onClick={() => setAssessmentId(samples.assessmentId)}>
          Use the SAMPLE assessment
        </Button>
      ) : null}
      {assessmentId === null ? (
        <RegionEmpty headingLevel={3} title="No assessment selected" description="Enter an assessment ID to load its forecast scenarios." />
      ) : (
        <ForecastResult assessmentId={assessmentId} />
      )}
    </GlassCard>
  );
}

export function RiskPage(): ReactElement {
  const report = useRiskReport();
  const findings = useFindings();
  const byId = new Map<string, Finding>();
  if (findings.state.status === "success") for (const finding of findings.state.data) byId.set(finding.finding_id, finding);
  return (
    <Page title="Risk report" description="Scores are reproducible sums of stated factors. They rank remediation work; they are not a statement about future events.">
      <RemoteView
        state={report.state}
        onRetry={report.reload}
        loadingLabel="Loading risk report"
        errorTitle="Risk report unavailable"
        empty={(data) =>
          data.items.length === 0 ? (
            <RegionEmpty
              headingLevel={2}
              title="No risk scores yet"
              description="Scores appear after an assessment of a connected repository scores at least one finding. Nothing has been scored in this workspace."
              action={
                <ActionLink to="/repositories" variant="secondary">
                  View repositories
                </ActionLink>
              }
            />
          ) : null
        }
      >
        {(data) => (
          <div className="cloud-stack">
            <InlineNotice tone="info">{data.scope_statement}</InlineNotice>
            {!data.complete ? <InlineNotice tone="warning">This report is incomplete. Treat the ranking as partial.</InlineNotice> : null}
            <BentoGrid aria-label="Ranked risk items">
              {data.items.map((item) => (
                <BentoCell key={item.risk_item_id} span={{ lg: 6, md: 12 }}>
                  <RiskCard item={item} finding={byId.get(item.finding_id)} />
                </BentoCell>
              ))}
            </BentoGrid>
            {data.limitations.includes("working_tree_dirty") ? (
              <InlineNotice tone="warning">
                The files read are the working copy and can differ from the commit named in the scope statement. Uncommitted changes, or an
                unknown working-tree state, are not reflected in that commit.
              </InlineNotice>
            ) : null}
            {data.limitations.length > 0 ? (
              <GlassCard as="section" title="Limitations" tone="warning">
                <ul className="cloud-list">
                  {data.limitations.map((limitation) => (
                    <li key={limitation}>{humanize(limitation)}</li>
                  ))}
                </ul>
              </GlassCard>
            ) : null}
          </div>
        )}
      </RemoteView>
      <ForecastCard />
    </Page>
  );
}
