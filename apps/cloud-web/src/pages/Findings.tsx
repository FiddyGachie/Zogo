import { ActionLink, BentoCell, BentoGrid, Button, GlassCard, InlineNotice, SampleBadge, Select, useNavigate, useToast, RegionEmpty, RemoteView } from "@zogo/ui";
import { useState, type ReactElement } from "react";
import { useFinding, useFindings, useIssueRemediationAvailable, useRemediationRequest, type RemediationKind } from "../cloud/data";
import { ISSUE_GITHUB_ONLY } from "../forms";
import { humanize, sortFindings } from "../cloud/present";
import { Page } from "../components/Frame";
import { ImportScanLink } from "../components/ImportScanLink";
import { EvidenceList, Facts, FindingCard, SeverityBadge, StateBadge } from "../components/Parts";

const SEVERITIES = ["critical", "high", "medium", "low", "none", "unknown"] as const;

export function FindingsPage(): ReactElement {
  const { state, reload } = useFindings();
  const [severity, setSeverity] = useState("all");
  return (
    <Page title="Findings" description="Each finding links to the imported evidence it rests on.">
      <RemoteView
        state={state}
        onRetry={reload}
        loadingLabel="Loading findings"
        errorTitle="Findings unavailable"
        empty={(rows) =>
          rows.length === 0 ? (
            <RegionEmpty
              headingLevel={2}
              title="No findings yet"
              description="Import a scan file for a repository, then run an assessment. Nothing has been assessed in this workspace."
              action={
                <ImportScanLink />
              }
            />
          ) : null
        }
      >
        {(rows) => {
          const shown = sortFindings(rows).filter((row) => severity === "all" || row.severity === severity);
          return (
            <>
              <div className="cloud-toolbar">
                <Select label="Filter by severity" value={severity} onChange={(event) => setSeverity(event.target.value)}>
                  <option value="all">All severities</option>
                  {SEVERITIES.map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </Select>
                <p className="cloud-muted" aria-live="polite">
                  Showing {shown.length} of {rows.length}
                </p>
              </div>
              {shown.length === 0 ? (
                <RegionEmpty headingLevel={2} title="No findings match this filter" description="Choose another severity to see more findings." />
              ) : (
                <BentoGrid aria-label="Findings">
                  {shown.map((finding) => (
                    <BentoCell key={finding.finding_id} span={{ lg: 4, md: 6 }}>
                      <FindingCard finding={finding} />
                    </BentoCell>
                  ))}
                </BentoGrid>
              )}
            </>
          );
        }}
      </RemoteView>
    </Page>
  );
}

function RemediationActions({ findingId, findingType }: { readonly findingId: string; readonly findingType: string }): ReactElement {
  const navigate = useNavigate();
  const toast = useToast();
  const { busy, failure, blocked, request } = useRemediationRequest(findingId);
  const issueAvailable = useIssueRemediationAvailable();
  async function run(kind: RemediationKind): Promise<void> {
    const row = await request(kind);
    if (row === null) return;
    toast.push("Remediation requested. It is waiting for human approval and has not been applied.");
    navigate(`/remediations/${row.remediation_id}`);
  }
  if (blocked) {
    return <InlineNotice tone="info">SAMPLE workspace: requesting a remediation is disabled and nothing is sent.</InlineNotice>;
  }
  return (
    <>
      {failure !== null ? <InlineNotice tone="danger">{failure}</InlineNotice> : null}
      <div className="zogo-actions">
        {issueAvailable ? (
          <Button loading={busy === "issue"} loadingLabel="Requesting" disabled={busy !== null} onClick={() => void run("issue")}>
            Request issue for approval
          </Button>
        ) : (
          <p>{ISSUE_GITHUB_ONLY}</p>
        )}
        {findingType === "vulnerable_dependency" ? (
          <Button variant="secondary" loading={busy === "patch"} loadingLabel="Requesting" disabled={busy !== null} onClick={() => void run("patch")}>
            Request patch proposal for approval
          </Button>
        ) : null}
      </div>
    </>
  );
}

export function FindingDetailPage({ findingId }: { readonly findingId: string }): ReactElement {
  const { state, reload } = useFinding(findingId);
  return (
    <Page
      title="Finding"
      eyebrow="Findings"
      actions={
        <ActionLink to="/findings" arrow={false}>
          All findings
        </ActionLink>
      }
    >
      <RemoteView state={state} onRetry={reload} loadingLabel="Loading finding" errorTitle="Finding unavailable" empty={() => null}>
        {(finding) => (
          <BentoGrid aria-label="Finding details">
            <BentoCell span={{ lg: 7, md: 12 }}>
              <GlassCard
                title={finding.title}
                actions={
                  <>
                    <SampleBadge />
                    <SeverityBadge severity={finding.severity} />
                  </>
                }
              >
                <Facts
                  items={[
                    ["Type", humanize(finding.finding_type)],
                    ["Rule", finding.rule_id],
                    ["Location", <code key="l">{finding.locator_key}</code>],
                    ["Status", <StateBadge key="s" state={finding.status} />],
                    ["Risk", finding.risk === null ? "Not scored" : `${finding.risk.score} (${humanize(finding.risk.risk_band)}), rank ${finding.risk.rank}`],
                  ]}
                />
                {finding.limitations.length > 0 ? <p className="cloud-muted">Known limitations: {finding.limitations.map(humanize).join(", ")}.</p> : null}
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 5, md: 12 }}>
              <GlassCard
                as="section"
                title="Remediation"
                description="Requests are write actions. They wait for human approval and are not applied automatically."
                actions={<SampleBadge />}
              >
                <RemediationActions findingId={finding.finding_id} findingType={finding.finding_type} />
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 12 }}>
              <GlassCard as="section" title="Evidence" description="Source files and locators. Content is shown as plain text." actions={<SampleBadge />}>
                {finding.evidence.length === 0 ? (
                  <RegionEmpty headingLevel={3} title="No evidence returned" description="No evidence records are available for this finding." />
                ) : (
                  <EvidenceList items={finding.evidence} />
                )}
              </GlassCard>
            </BentoCell>
          </BentoGrid>
        )}
      </RemoteView>
    </Page>
  );
}
