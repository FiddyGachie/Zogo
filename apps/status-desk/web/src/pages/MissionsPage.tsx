import { BentoCell, BentoGrid, Button, EmptyState, GlassCard, Input, Link, PageHeader, useNavigate } from "@zogo/ui";
import { useState, type FormEvent, type ReactElement } from "react";
import { isMissionId } from "../domain/statusDesk";
import { MissionLoader } from "./MissionPanels";

export function MissionsPage(): ReactElement {
  const navigate = useNavigate();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent): void {
    event.preventDefault();
    const id = value.trim();
    if (!isMissionId(id)) {
      setError("Enter a mission ID (letters, digits and dashes).");
      return;
    }
    setError(null);
    navigate(`/missions/${encodeURIComponent(id)}`);
  }

  return (
    <>
      <PageHeader eyebrow="Status Desk" title="Missions" description="Open a notice-publishing mission to see its approval, publish state and verification." />
      <BentoGrid aria-label="Missions">
        <BentoCell span={{ lg: 6, md: 12 }}>
          <GlassCard title="Open a mission">
            <form onSubmit={submit} noValidate>
              <Input label="Mission ID" required value={value} error={error ?? undefined} onChange={(event) => setValue(event.target.value)} />
              <div className="zogo-actions">
                <Button type="submit">Open mission</Button>
              </div>
            </form>
          </GlassCard>
        </BentoCell>
        <BentoCell span={{ lg: 6, md: 12 }}>
          <GlassCard title="Recent missions">
            <EmptyState
              headingLevel={3}
              title="Mission list unavailable"
              description={
                <>
                  The API has no endpoint that lists missions. Create one from <Link to="/notices">Notices</Link>, or open one by ID.
                </>
              }
            />
          </GlassCard>
        </BentoCell>
      </BentoGrid>
    </>
  );
}

export function MissionDetailPage({ missionId }: { readonly missionId: string }): ReactElement {
  return (
    <>
      <PageHeader eyebrow="Status Desk" title="Mission" description="Status is read from the server and refreshed while the mission runs." />
      {isMissionId(missionId) ? (
        <MissionLoader missionId={missionId} />
      ) : (
        <EmptyState title="Invalid mission ID" description={<Link to="/missions">Back to missions</Link>} />
      )}
    </>
  );
}
