import { BentoCell, BentoGrid, Button, EmptyState, GlassCard, InlineNotice, Link, PageHeader, useNavigate } from "@zogo/ui";
import { useState, type FormEvent, type ReactElement } from "react";
import { usePublishNotice } from "../api/hooks";
import { MAX_NOTICE_CHARS, validateNotice } from "../domain/statusDesk";

export function NoticesPage(): ReactElement {
  const publish = usePublishNotice();
  const navigate = useNavigate();
  const [body, setBody] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent): void {
    event.preventDefault();
    const problem = validateNotice(body);
    setError(problem);
    if (problem !== null) return;
    publish.mutate(body.trim(), {
      onSuccess: (missionId) => navigate(`/missions/${encodeURIComponent(missionId)}`),
    });
  }

  return (
    <>
      <PageHeader
        eyebrow="Status Desk"
        title="Notices"
        description="A notice is published by a mission. Publishing needs human approval, and the notice is read back afterwards to verify it."
      />
      <BentoGrid aria-label="Notices">
        <BentoCell span={{ lg: 7, md: 12 }}>
          <GlassCard title="Publish a notice" description="Creates a mission. Nothing is published until it is approved.">
            <form onSubmit={submit} noValidate>
              <div className="zogo-field">
                <label className="zogo-field__label" htmlFor="notice-body">
                  Notice text <span aria-hidden="true">*</span>
                </label>
                <p className="zogo-field__hint" id="notice-hint">
                  Up to {MAX_NOTICE_CHARS} characters. Shown as plain text.
                </p>
                <textarea
                  id="notice-body"
                  className="zogo-input sd-textarea"
                  rows={5}
                  value={body}
                  required
                  aria-describedby={error === null ? "notice-hint" : "notice-hint notice-error"}
                  aria-invalid={error === null ? undefined : true}
                  onChange={(event) => setBody(event.target.value)}
                />
                {error !== null ? (
                  <p className="zogo-field__error" id="notice-error">
                    {error}
                  </p>
                ) : null}
              </div>
              {publish.isError ? <InlineNotice tone="danger">{publish.error.message}</InlineNotice> : null}
              <div className="zogo-actions">
                <Button type="submit" loading={publish.isPending} loadingLabel="Creating mission">
                  Request publication
                </Button>
              </div>
            </form>
          </GlassCard>
        </BentoCell>
        <BentoCell span={{ lg: 5, md: 12 }}>
          <GlassCard title="Published notices">
            <EmptyState
              headingLevel={3}
              title="Notice list unavailable"
              description={
                <>
                  The API has no endpoint that lists notices, so none are shown. Follow a publishing mission from{" "}
                  <Link to="/missions">Missions</Link> to see its publish state and read-back verification.
                </>
              }
            />
          </GlassCard>
        </BentoCell>
      </BentoGrid>
    </>
  );
}
