import { Badge, BentoCell, BentoGrid, Button, GlassCard, InlineNotice, Input, Link, RegionEmpty, RemoteView, useToast } from "@zogo/ui";
import { useState, type FormEvent, type ReactElement } from "react";
import { useApprovalDecision, useMission } from "../api/hooks";
import { toRemoteState } from "../api/remote";
import {
  missionTone,
  noticeProgress,
  stepLabel,
  stepTone,
  validateRationale,
  type MissionView,
  type PendingApproval,
} from "../domain/statusDesk";

function ApprovalCard({ approval, missionId }: { readonly approval: PendingApproval; readonly missionId: string }): ReactElement {
  const decide = useApprovalDecision(missionId);
  const toast = useToast();
  const [rationale, setRationale] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(decision: "approve" | "deny"): void {
    const problem = validateRationale(rationale);
    setError(problem);
    if (problem !== null) return;
    decide.mutate(
      { approvalId: approval.approvalId, decision, rationale: rationale.trim() },
      {
        onSuccess: () => toast.push(decision === "approve" ? "Approval recorded." : "Denial recorded."),
      },
    );
  }

  function onSubmit(event: FormEvent): void {
    event.preventDefault();
  }

  return (
    <GlassCard as="section" headingLevel={3} title="Approval required" tone="warning" description={`Expires ${approval.expiresAt}`}>
      <p>The server records the exact action below. Your decision applies only to it.</p>
      <pre className="sd-summary" tabIndex={0} aria-label="Action summary">
        {JSON.stringify(approval.actionSummary, null, 2)}
      </pre>
      <form onSubmit={onSubmit} noValidate>
        <Input label="Rationale" required value={rationale} error={error ?? undefined} onChange={(event) => setRationale(event.target.value)} />
        {decide.isError ? <InlineNotice tone="danger">{decide.error.message}</InlineNotice> : null}
        <div className="zogo-actions">
          <Button size="sm" loading={decide.isPending} loadingLabel="Saving" onClick={() => submit("approve")}>
            Approve
          </Button>
          <Button size="sm" variant="danger" disabled={decide.isPending} onClick={() => submit("deny")}>
            Deny
          </Button>
        </div>
      </form>
    </GlassCard>
  );
}

export function MissionPanels({ mission }: { readonly mission: MissionView }): ReactElement {
  const progress = noticeProgress(mission);
  const isNotice = mission.missionType === "status_desk_publish_notice";
  return (
    <BentoGrid aria-label="Mission details">
      <BentoCell span={{ lg: 6, md: 12 }}>
        <GlassCard
          title="Mission"
          description={mission.objective}
          tone={missionTone(mission.state)}
          actions={<Badge tone={missionTone(mission.state)}>{mission.state}</Badge>}
        >
          <dl className="sd-facts">
            <dt>Mission ID</dt>
            <dd>{mission.missionId}</dd>
            <dt>Type</dt>
            <dd>{mission.missionType}</dd>
            {mission.stateReason !== "" ? (
              <>
                <dt>Reason</dt>
                <dd>{mission.stateReason}</dd>
              </>
            ) : null}
            {mission.correlationId !== "" ? (
              <>
                <dt>Correlation ID</dt>
                <dd>{mission.correlationId}</dd>
              </>
            ) : null}
            <dt>Updated</dt>
            <dd>{mission.updatedAt}</dd>
          </dl>
        </GlassCard>
      </BentoCell>
      {isNotice ? (
        <BentoCell span={{ lg: 6, md: 12 }}>
          <GlassCard title="Notice publishing" description="Taken from server task records, not from model text." tone={progress.verified ? "success" : "neutral"}>
            <ul className="sd-steps">
              <li>
                Approval: <Badge tone={progress.approval === "pending" ? "warning" : "neutral"}>{progress.approval === "pending" ? "Waiting for approval" : progress.approval === "resolved" ? "Decided" : "Not requested yet"}</Badge>
              </li>
              <li>
                Publish: <Badge tone={stepTone(progress.publish)}>{stepLabel(progress.publish)}</Badge>
              </li>
              <li>
                Read-back verification: <Badge tone={stepTone(progress.verification)}>{stepLabel(progress.verification)}</Badge>
              </li>
            </ul>
            <p>
              {progress.verified
                ? "Verified: the notice was read back after publishing."
                : "Not verified. Success is shown only after the read-back check passes."}
            </p>
          </GlassCard>
        </BentoCell>
      ) : null}
      <BentoCell span={{ lg: 6, md: 12 }}>
        <GlassCard title="Tasks">
          {mission.tasks.length === 0 ? (
            <RegionEmpty headingLevel={3} title="No tasks yet" description="This mission has no task records." />
          ) : (
            <ul className="sd-steps">
              {mission.tasks.map((task) => (
                <li key={task.taskId}>
                  {task.name}: <Badge tone={missionTone(task.status)}>{task.status}</Badge> (attempts: {task.attemptCount})
                </li>
              ))}
            </ul>
          )}
        </GlassCard>
      </BentoCell>
      {mission.pendingApprovals.map((approval) => (
        <BentoCell key={approval.approvalId} span={{ lg: 6, md: 12 }}>
          <ApprovalCard approval={approval} missionId={mission.missionId} />
        </BentoCell>
      ))}
    </BentoGrid>
  );
}

export function MissionLoader({ missionId }: { readonly missionId: string }): ReactElement {
  const query = useMission(missionId);
  return (
    <>
      <RemoteView
        state={toRemoteState(query)}
        onRetry={() => void query.refetch()}
        loadingLabel="Loading mission"
        errorTitle="Mission could not be loaded"
        empty={() => null}
      >
        {(mission) => <MissionPanels mission={mission} />}
      </RemoteView>
      <p>
        <Link to="/missions">Open another mission</Link>
      </p>
    </>
  );
}
