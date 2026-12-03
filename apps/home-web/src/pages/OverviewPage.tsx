import type { ReactElement } from "react";
import { Badge, BentoCell, BentoGrid, GlassCard, Link, PageHeader, useApiClient } from "@zogo/ui";
import { AsyncView } from "../Async";
import { humanize } from "../format";
import { parseHouseholds } from "../model";
import { HomePage, SimulatedRecord } from "../simulation";
import { useAsync } from "../useAsync";

export function OverviewPage(): ReactElement {
  const client = useApiClient();
  const { state, reload } = useAsync(
    () => client.request("/home/households", { parse: parseHouseholds }),
    "households",
  );
  return (
    <HomePage>
      <PageHeader
        eyebrow="Household safety overview"
        title="ZOGO Home"
        description="Simulated households, sensor readings and incidents. Nothing on this page monitors or controls a real home."
      />
      <AsyncView
        state={state}
        label="households"
        onRetry={reload}
        isEmpty={(rows) => rows.length === 0}
        empty={{
          title: "No households yet",
          description:
            "No simulated household exists for this tenant. An administrator can create one through the Home API; creating households is not available in this interface yet.",
        }}
      >
        {(households) => (
          <BentoGrid aria-label="Households">
            {households.map((household) => (
              <BentoCell key={household.householdId} span={{ lg: 4, md: 6 }}>
                <GlassCard
                  headingLevel={2}
                  title={household.name}
                  description={`${household.regionCode} · ${household.timezone}`}
                  actions={<Badge tone={household.status === "active" ? "success" : "neutral"}>{humanize(household.status)}</Badge>}
                  footer={<Link to={`/households/${encodeURIComponent(household.householdId)}`}>Open {household.name}</Link>}
                >
                  {/* The households list carries no per-record flag; the Home API is simulator-only. */}
                  <SimulatedRecord simulated>
                    <p>Simulation: {household.simulationMode ? "a simulation has been started" : "none started yet"}</p>
                  </SimulatedRecord>
                </GlassCard>
              </BentoCell>
            ))}
              </BentoGrid>
            )}
          </AsyncView>
    </HomePage>
  );
}
