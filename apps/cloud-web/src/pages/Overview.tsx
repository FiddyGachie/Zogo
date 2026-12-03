import { ActionLink, Badge, BentoCell, BentoSection, GlassCard, Icon, Link, SampleBadge, RegionEmpty, RemoteView } from "@zogo/ui";
import type { ReactElement } from "react";
import { useOverview, useSampleLists } from "../cloud/data";
import { countByCriticality, humanize, summarizeFindings } from "../cloud/present";
import { STEP_STATUS_LABEL, type WorkflowState, type WorkflowStep } from "../cloud/workflow";
import { IdLookup } from "../components/IdLookup";
import { CloudScopeStrip, Page } from "../components/Frame";
import { Facts, Metric, StateBadge } from "../components/Parts";

const STEP_ICON = { done: "check_circle", current: "pending", upcoming: "radio_button_unchecked", unknown: "hourglass_empty" } as const;

function StepItem({ step }: { readonly step: WorkflowStep }): ReactElement {
  return (
    <li className="cloud-step" data-status={step.status} aria-current={step.status === "current" ? "step" : undefined}>
      <Icon name={STEP_ICON[step.status]} filled={step.status === "done" || step.status === "current"} className="cloud-step__icon" />
      <div className="cloud-step__body">
        <h4 className="cloud-step__title">
          <span className="cloud-step__number">{step.number}.</span> {step.title}
        </h4>
        <p className="cloud-step__status">{STEP_STATUS_LABEL[step.status]}</p>
        <p className="cloud-muted">{step.description}</p>
        <ActionLink to={step.actionTo} variant={step.status === "current" ? "secondary" : "ghost"} size="sm" arrow={step.id !== "import" || step.status === "done"}>
          {step.actionLabel}
        </ActionLink>
      </div>
    </li>
  );
}

function Workflow({ workflow }: { readonly workflow: WorkflowState }): ReactElement {
  return (
    <GlassCard
      as="section"
      headingLevel={3}
      title={workflow.empty ? "Get started in three steps" : "Assessment workflow"}
      description={
        workflow.complete
          ? "All three steps have data. Re-import scan files to refresh findings."
          : "Each step uses read-only data. Nothing in your repositories is changed."
      }
      actions={<SampleBadge />}
    >
      <ol className="cloud-steps" aria-label="Workflow steps">
        {workflow.steps.map((step) => (
          <StepItem key={step.id} step={step} />
        ))}
      </ol>
    </GlassCard>
  );
}

export function OverviewPage(): ReactElement {
  const { repositories, findings, risk, workflow } = useOverview();
  const samples = useSampleLists();
  return (
    <Page title="Security overview" eyebrow="ZOGO Cloud" description="A reproducible view of imported scan evidence for your workspace." showScope={false}>
      <BentoSection title="Onboarding and scope">
        <BentoCell span={{ lg: 12 }}>
          <div className="cloud-stack">
            <CloudScopeStrip />
            <Workflow workflow={workflow} />
          </div>
        </BentoCell>
      </BentoSection>

      <BentoSection title="Workspace metrics">
        <BentoCell span={{ lg: 4, md: 6 }}>
          <GlassCard
            as="section"
            headingLevel={3}
            title="Repositories"
            actions={<SampleBadge />}
            footer={
              <ActionLink to="/repositories" icon="folder_shared">
                View repositories
              </ActionLink>
            }
          >
            <RemoteView
              state={repositories.state}
              onRetry={repositories.reload}
              loadingLabel="Loading repositories"
              errorTitle="Repositories unavailable"
              headingLevel={4}
              empty={(rows) =>
                rows.length === 0 ? (
                  <RegionEmpty
                    headingLevel={4}
                    title="No repositories connected"
                    description="A workspace admin connects a repository with read-only access before assessments can run."
                    action={
                      <ActionLink to="/repositories" variant="secondary">
                        Connect repository
                      </ActionLink>
                    }
                  />
                ) : null
              }
            >
              {(rows) => (
                <>
                  <Metric value={rows.length} label={rows.length === 1 ? "repository connected" : "repositories connected"} />
                  <Facts
                    items={Object.entries(countByCriticality(rows)).map(([criticality, count]) => [`${humanize(criticality)} criticality`, String(count)] as const)}
                  />
                </>
              )}
            </RemoteView>
          </GlassCard>
        </BentoCell>

        <BentoCell span={{ lg: 4, md: 6 }}>
          <GlassCard
            as="section"
            headingLevel={3}
            title="Findings"
            actions={<SampleBadge />}
            footer={
              <ActionLink to="/findings" icon="bug_report">
                View findings
              </ActionLink>
            }
          >
            <RemoteView
              state={findings.state}
              onRetry={findings.reload}
              loadingLabel="Loading findings"
              errorTitle="Findings unavailable"
              headingLevel={4}
              empty={(rows) =>
                rows.length === 0 ? (
                  <RegionEmpty
                    headingLevel={4}
                    title="No findings yet"
                    description="Findings appear after a scan file is imported for a connected repository."
                    action={
                      <ActionLink to="/repositories" variant="secondary" icon="upload_file" arrow={false}>
                        Import scan file
                      </ActionLink>
                    }
                  />
                ) : null
              }
            >
              {(rows) => {
                const summary = summarizeFindings(rows);
                return (
                  <>
                    <Metric value={summary.open} label={`open of ${summary.total} total`} />
                    <Facts items={Object.entries(summary.bySeverity).map(([severity, count]) => [humanize(severity), String(count)] as const)} />
                  </>
                );
              }}
            </RemoteView>
          </GlassCard>
        </BentoCell>

        <BentoCell span={{ lg: 4, md: 12 }}>
          <GlassCard
            as="section"
            headingLevel={3}
            title="Risk"
            actions={<SampleBadge />}
            footer={
              <ActionLink to="/risk" icon="shield">
                Open risk report
              </ActionLink>
            }
          >
            <RemoteView
              state={risk.state}
              onRetry={risk.reload}
              loadingLabel="Loading risk report"
              errorTitle="Risk report unavailable"
              headingLevel={4}
              empty={(report) =>
                report.items.length === 0 ? (
                  <RegionEmpty
                    headingLevel={4}
                    title="No risk scores yet"
                    description="Scores appear after an assessment scores at least one finding."
                    action={
                      <ActionLink to="/risk" variant="secondary">
                        Open risk report
                      </ActionLink>
                    }
                  />
                ) : null
              }
            >
              {(report) => {
                const top = report.items.reduce((best, item) => (item.score > best.score ? item : best));
                return (
                  <>
                    <Metric value={top.score} label={`highest score (${humanize(top.risk_band)})`} />
                    <Facts
                      items={[
                        ["Scored findings", String(report.items.length)],
                        ["Scoring version", report.scoring_version],
                        ["Report", report.complete ? "complete" : <Badge key="c" tone="warning">partial</Badge>],
                      ]}
                    />
                  </>
                );
              }}
            </RemoteView>
          </GlassCard>
        </BentoCell>
      </BentoSection>

      <BentoSection title="Look up records">
        <BentoCell span={{ lg: 6, md: 6 }}>
          <GlassCard as="section" headingLevel={3} title="Recent missions" description="A mission records one unit of work with its timeline, evidence and checks." actions={<SampleBadge />}>
            {samples !== null ? (
              <ul className="cloud-record-list" aria-label="Sample missions">
                {samples.missions.map((mission) => (
                  <li key={mission.mission_id}>
                    <Link to={`/missions/${mission.mission_id}`}>{mission.objective}</Link> <StateBadge state={mission.state} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="cloud-muted">Missions open by ID. A list of recent missions is not available yet.</p>
            )}
            <IdLookup label="Mission ID" basePath="/missions" submitLabel="Open mission" />
          </GlassCard>
        </BentoCell>
        <BentoCell span={{ lg: 6, md: 6 }}>
          <GlassCard as="section" headingLevel={3} title="Remediation approvals" description="Requested changes wait for a human decision before anything is applied." actions={<SampleBadge />}>
            {samples !== null ? (
              <ul className="cloud-record-list" aria-label="Sample remediations">
                {samples.remediations.map((row) => (
                  <li key={row.remediation_id}>
                    <Link to={`/remediations/${row.remediation_id}`}>{`${humanize(row.remediation_type)} remediation`}</Link>{" "}
                    <StateBadge state={row.approval_status} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="cloud-muted">Open a remediation by the ID shown when it was requested from a finding.</p>
            )}
            <IdLookup label="Remediation ID" basePath="/remediations" submitLabel="Check approval status" />
          </GlassCard>
        </BentoCell>
      </BentoSection>
    </Page>
  );
}
