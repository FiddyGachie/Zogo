import { Badge, BentoCell, BentoGrid, Button, GlassCard, PageHeader, RegionEmpty, RemoteView } from "@zogo/ui";
import type { ReactElement } from "react";
import { toRemoteState } from "../api/remote";
import { useComponents } from "../api/hooks";
import { componentTone } from "../domain/statusDesk";

export function ComponentsPage(): ReactElement {
  const query = useComponents();
  return (
    <>
      <PageHeader
        eyebrow="Status Desk"
        title="Component status"
        description="Current status of each component, as reported by the Status Desk API."
        actions={
          <Button variant="secondary" size="sm" onClick={() => void query.refetch()} loading={query.isFetching} loadingLabel="Refreshing">
            Refresh
          </Button>
        }
      />
      <RemoteView
        state={toRemoteState(query)}
        onRetry={() => void query.refetch()}
        loadingLabel="Loading components"
        errorTitle="Components could not be loaded"
        empty={(rows) =>
          rows.length === 0 ? (
            <RegionEmpty headingLevel={2} title="No components" description="The API returned no components for this workspace." />
          ) : null
        }
      >
        {(rows) => (
          <BentoGrid aria-label="Components">
            {rows.map((component) => (
              <BentoCell key={component.componentId} span={{ lg: 4, md: 6 }}>
                <GlassCard
                  title={component.name}
                  headingLevel={2}
                  tone={componentTone(component.status)}
                  actions={<Badge tone={componentTone(component.status)}>{component.status}</Badge>}
                >
                  <p>Status: {component.status}</p>
                </GlassCard>
              </BentoCell>
            ))}
          </BentoGrid>
        )}
      </RemoteView>
    </>
  );
}
