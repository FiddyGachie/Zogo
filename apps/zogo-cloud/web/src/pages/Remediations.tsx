import { ActionLink, BentoCell, BentoGrid, Button, GlassCard, InlineNotice, Input, Link, SampleBadge, useToast, RegionEmpty, RemoteView } from "@zogo/ui";
import { useCallback, useState, type FormEvent, type ReactElement } from "react";
import { useRemediation, useRemediationApproval, useSampleLists } from "../cloud/data";
import type { Remediation } from "../cloud/model";
import { humanize } from "../cloud/present";
import { IdLookup } from "../components/IdLookup";
import { Page } from "../components/Frame";
import { Facts, StateBadge } from "../components/Parts";

export function RemediationsPage(): ReactElement {
  const samples = useSampleLists();
  return (
    <Page title="Remediation approvals" description="Remediations are write actions. Each one waits for human approval before anything changes.">
      <BentoGrid aria-label="Remediation tools">
        <BentoCell span={{ lg: 6, md: 12 }}>
          <GlassCard as="section" title="Open a remediation" description="Use the remediation ID shown after you request one from a finding." actions={<SampleBadge />}>
            <IdLookup label="Remediation ID" hint="UUID format, for example 3f2b9c1e-0000-4000-8000-000000000000" basePath="/remediations" submitLabel="Check approval status" />
          </GlassCard>
        </BentoCell>
        <BentoCell span={{ lg: 6, md: 12 }}>
          <GlassCard as="section" title="All remediations" actions={<SampleBadge />}>
            {samples !== null ? (
              <ul className="cloud-record-list" aria-label="Sample remediations">
                {samples.remediations.map((row) => (
                  <li key={row.remediation_id}>
                    <Link to={`/remediations/${row.remediation_id}`}>{`${humanize(row.remediation_type)} remediation`}</Link> <StateBadge state={row.approval_status} />
                  </li>
                ))}
              </ul>
            ) : (
              <RegionEmpty
                headingLevel={3}
                title="Remediation list not available yet"
                description="Request a remediation from a finding, then open it here by ID."
                action={
                  <ActionLink to="/findings" variant="secondary" icon="bug_report">
                    Go to findings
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

function ApprovalForm({ remediation, onDone }: { readonly remediation: Remediation; readonly onDone: () => void }): ReactElement {
  const toast = useToast();
  const done = useCallback(() => {
    toast.push("Approval recorded. Applying the change is a separate step and is not verified yet.");
    onDone();
  }, [onDone, toast]);
  const { busy, failure, blocked, approve } = useRemediationApproval(remediation.remediation_id, done);
  const [rationale, setRationale] = useState("");
  const [error, setError] = useState<string | undefined>(undefined);
  async function submit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const result = await approve(rationale);
    setError(result.validation ?? undefined);
  }
  if (blocked) {
    return <InlineNotice tone="info">SAMPLE workspace: approval is disabled and nothing is sent.</InlineNotice>;
  }
  return (
    <form onSubmit={(event) => void submit(event)} noValidate className="cloud-form">
      {failure !== null ? <InlineNotice tone="danger">{failure}</InlineNotice> : null}
      <Input
        label="Approval rationale"
        hint="Admins and owners only. The server checks your role."
        value={rationale}
        error={error}
        onChange={(event) => setRationale(event.target.value)}
        maxLength={2000}
      />
      <Button type="submit" loading={busy} loadingLabel="Recording approval">
        Approve remediation
      </Button>
    </form>
  );
}

export function RemediationDetailPage({ remediationId }: { readonly remediationId: string }): ReactElement {
  const { state, reload } = useRemediation(remediationId);
  return (
    <Page
      title="Remediation"
      eyebrow="Remediation approvals"
      actions={
        <ActionLink to="/remediations" arrow={false}>
          Open another
        </ActionLink>
      }
    >
      <RemoteView state={state} onRetry={reload} loadingLabel="Loading remediation" errorTitle="Remediation unavailable" empty={() => null}>
        {(row) => (
          <BentoGrid aria-label="Remediation details">
            <BentoCell span={{ lg: 7, md: 12 }}>
              <GlassCard
                title={`${humanize(row.remediation_type)} remediation`}
                actions={
                  <>
                    <SampleBadge />
                    <StateBadge state={row.approval_status} />
                  </>
                }
              >
                <Facts
                  items={[
                    ["Approval", <StateBadge key="a" state={row.approval_status} />],
                    ["Status", <StateBadge key="s" state={row.status} />],
                    ["Approved by", row.approved_by ?? "Nobody yet"],
                    ["Finding", <Link key="f" to={`/findings/${row.finding_id}`}>Open finding</Link>],
                    ["Mission", <Link key="m" to={`/missions/${row.mission_id}`}>Open mission</Link>],
                  ]}
                />
                <p className="cloud-muted">
                  {row.status === "applied"
                    ? "Applied. Independent verification of the result is not available yet."
                    : "Not applied. Nothing has changed in the target system."}
                </p>
              </GlassCard>
            </BentoCell>
            {row.approval_status === "pending" ? (
              <BentoCell span={{ lg: 5, md: 12 }}>
                <GlassCard as="section" title="Decide" actions={<SampleBadge />}>
                  <ApprovalForm remediation={row} onDone={reload} />
                </GlassCard>
              </BentoCell>
            ) : null}
          </BentoGrid>
        )}
      </RemoteView>
    </Page>
  );
}
