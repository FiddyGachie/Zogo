import type { ReactElement } from "react";
import { Badge, BentoCell, BentoGrid, EmptyState, GlassCard, Link, PageHeader, useApiClient } from "@zogo/ui";
import { AsyncView } from "../Async";
import { formatAge, formatTime, freshnessTone, humanize, percent, severityTone } from "../format";
import {
  parseHouseholds,
  parseIncidents,
  parseSensorStatus,
  type IncidentSummary,
  type SensorStatus,
} from "../model";
import { HomePage, SimulatedRecord } from "../simulation";
import { useAsync } from "../useAsync";
import { SimulatorControls } from "./SimulatorControls";

function groupByZone(sensors: readonly SensorStatus[]): readonly (readonly [string, readonly SensorStatus[]])[] {
  const zones = new Map<string, SensorStatus[]>();
  for (const sensor of sensors) {
    const bucket = zones.get(sensor.zoneId);
    if (bucket === undefined) zones.set(sensor.zoneId, [sensor]);
    else bucket.push(sensor);
  }
  return [...zones.entries()];
}

function SensorCard({ sensor }: { readonly sensor: SensorStatus }): ReactElement {
  return (
    <GlassCard
      headingLevel={3}
      title={humanize(sensor.sensorType)}
      description={`Sensor ${sensor.sensorId}`}
      tone={sensor.freshness === "fresh" ? "success" : sensor.freshness === "stale" ? "warning" : "danger"}
      actions={<Badge tone={freshnessTone(sensor.freshness)}>{sensor.freshness}</Badge>}
    >
      <SimulatedRecord simulated={sensor.simulated}>
        <dl className="home-facts">
          <dt>Last value</dt>
          <dd>{sensor.lastValue === null ? "no reading" : `${sensor.lastValue} ${sensor.unit}`}</dd>
          <dt>Last seen</dt>
          <dd>
            {formatTime(sensor.lastSeenAt)} ({formatAge(sensor.ageSeconds)})
          </dd>
          <dt>Confidence</dt>
          <dd>{percent(sensor.confidence)} (reading quality: {sensor.lastQuality ?? "none"})</dd>
          <dt>Source</dt>
          <dd>{sensor.source === null ? "none" : humanize(sensor.source)}</dd>
        </dl>
      </SimulatedRecord>
    </GlassCard>
  );
}

function IncidentCard({ incident }: { readonly incident: IncidentSummary }): ReactElement {
  return (
    <GlassCard
      headingLevel={3}
      title={`${humanize(incident.hazardType)} in zone ${incident.zoneId}`}
      description={`Opened ${formatTime(incident.openedAt)}`}
      tone={severityTone(incident.severity) === "danger" ? "danger" : "warning"}
      actions={<Badge tone={severityTone(incident.severity)}>{incident.severity}</Badge>}
      footer={<Link to={`/incidents/${encodeURIComponent(incident.incidentId)}`}>Open incident</Link>}
    >
      <SimulatedRecord simulated={incident.simulated}>
        <p>
          Status: {humanize(incident.status)}. Assessment: {humanize(incident.assessmentBasis)}.
        </p>
      </SimulatedRecord>
    </GlassCard>
  );
}

export function HouseholdPage({ householdId }: { readonly householdId: string }): ReactElement {
  const client = useApiClient();
  const id = encodeURIComponent(householdId);
  const households = useAsync(() => client.request("/home/households", { parse: parseHouseholds }), `h:${householdId}`);
  const sensors = useAsync(
    () => client.request(`/home/households/${id}/sensor-status`, { parse: parseSensorStatus }),
    `s:${householdId}`,
  );
  const incidents = useAsync(
    () => client.request(`/home/households/${id}/incidents`, { parse: parseIncidents }),
    `i:${householdId}`,
  );
  const household =
    households.state.status === "success"
      ? households.state.data.find((row) => row.householdId === householdId)
      : undefined;
  const refreshAll = (): void => {
    sensors.reload();
    incidents.reload();
  };

  return (
    <HomePage>
      <PageHeader
        eyebrow={<Link to="/">All households</Link>}
        title={household?.name ?? "Household"}
        description={
          household === undefined
            ? "Zones, sensors, incidents and simulator controls."
            : `${household.regionCode} · ${household.timezone}. Zones, sensors, incidents and simulator controls.`
        }
      />

      <section aria-labelledby="home-sensors-title" className="home-section">
        <h2 id="home-sensors-title">Zones and sensors</h2>
        <AsyncView
          state={sensors.state}
          label="sensors"
          headingLevel={3}
          onRetry={sensors.reload}
          isEmpty={(data) => data.sensors.length === 0}
          empty={{
            title: "No sensors registered",
            description:
              "Sensors are registered when a simulation starts. Zones are derived from sensors; the API does not serve a separate zone list yet.",
          }}
        >
          {(data) => (
            <>
              <p className="home-muted">As of {formatTime(data.asOf)}.</p>
              {groupByZone(data.sensors).map(([zoneId, zoneSensors]) => (
                <section key={zoneId} aria-label={`Zone ${zoneId}`} className="home-zone">
                  <h3>Zone {zoneId}</h3>
                  <BentoGrid>
                    {zoneSensors.map((sensor) => (
                      <BentoCell key={sensor.sensorId} span={{ lg: 4, md: 6 }}>
                        <SensorCard sensor={sensor} />
                      </BentoCell>
                    ))}
                  </BentoGrid>
                </section>
              ))}
            </>
          )}
        </AsyncView>
      </section>

      <section aria-labelledby="home-devices-title" className="home-section">
        <h2 id="home-devices-title">Devices and capabilities</h2>
        <EmptyState
          title="Device list not available yet"
          headingLevel={3}
          description="The Home API does not serve devices or their capabilities yet, so none are shown. No simulated valve or other device is represented here."
        />
      </section>

      <section aria-labelledby="home-incidents-title" className="home-section">
        <h2 id="home-incidents-title">Incidents</h2>
        <AsyncView
          state={incidents.state}
          label="incidents"
          headingLevel={3}
          onRetry={incidents.reload}
          isEmpty={(rows) => rows.length === 0}
          empty={{
            title: "No incidents",
            description: "No incident has been opened for this household. Start a simulation and advance it to produce readings.",
          }}
        >
          {(rows) => (
            <BentoGrid aria-label="Incidents">
              {rows.map((incident) => (
                <BentoCell key={incident.incidentId} span={{ lg: 4, md: 6 }}>
                  <IncidentCard incident={incident} />
                </BentoCell>
              ))}
            </BentoGrid>
          )}
        </AsyncView>
      </section>

      <SimulatorControls householdId={householdId} onChanged={refreshAll} />
    </HomePage>
  );
}
