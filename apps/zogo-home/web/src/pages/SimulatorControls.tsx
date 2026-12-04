import { useEffect, useState, type FormEvent, type ReactElement } from "react";
import { ApiError, Badge, Button, EmptyState, GlassCard, InlineNotice, Select, useApiClient, useToast } from "@zogo/ui";
import { formatTime, humanize } from "../format";
import { parseAdvance, parseRole, parseSimulation, type Simulation } from "../model";
import { SimulatedRecord } from "../simulation";

/** Mirrors SCENARIO_IDS and FailureMode in apps/zogo-home/domain/zogo_home (validated again by the API). */
export const SCENARIOS = [
  "water_leak_basement_v1",
  "water_leak_ambiguous_v1",
  "gas_leak_kitchen_v1",
  "smoke_cooking_v1",
  "fire_suspected_v1",
  "stale_sensor_v1",
  "duplicates_out_of_order_v1",
  "injection_labels_v1",
] as const;
export const FAILURE_MODES = ["none", "valve_stuck_open", "device_timeout", "provider_error"] as const;
const ADVANCE_SECONDS = [30, 60, 300] as const;

const WRITERS = new Set(["admin", "owner"]);
const MEMBERS = new Set(["member", "admin", "owner"]);

function storageKey(householdId: string): string {
  return `zogo.home.simulation.${householdId}`;
}

function readStored(householdId: string): string | null {
  try {
    return window.sessionStorage.getItem(storageKey(householdId));
  } catch {
    return null;
  }
}

function writeStored(householdId: string, value: string | null): void {
  try {
    if (value === null) window.sessionStorage.removeItem(storageKey(householdId));
    else window.sessionStorage.setItem(storageKey(householdId), value);
  } catch {
    /* sessionStorage unavailable: the id is only kept in memory */
  }
}

function message(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : "The request failed.";
}

/** Simulator controls backed by POST/GET /home/households/{id}/simulations and /home/simulations/{id}. */
export function SimulatorControls(props: { readonly householdId: string; readonly onChanged: () => void }): ReactElement {
  const client = useApiClient();
  const toast = useToast();
  const [role, setRole] = useState<string | null | "error">(null);
  const [simulation, setSimulation] = useState<Simulation | null>(null);
  const [scenario, setScenario] = useState<string>(SCENARIOS[0]);
  const [failureMode, setFailureMode] = useState<string>(FAILURE_MODES[0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    client.request("/me", { parse: parseRole }).then(
      (value) => !cancelled && setRole(value),
      () => !cancelled && setRole("error"),
    );
    const stored = readStored(props.householdId);
    if (stored !== null) {
      client.request(`/home/simulations/${encodeURIComponent(stored)}`, { parse: parseSimulation }).then(
        (value) => !cancelled && setSimulation(value),
        () => writeStored(props.householdId, null),
      );
    }
    return () => {
      cancelled = true;
    };
  }, [client, props.householdId]);

  async function run(action: () => Promise<void>): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  const id = encodeURIComponent(props.householdId);
  const start = (event: FormEvent): void => {
    event.preventDefault();
    void run(async () => {
      const created = await client.request(`/home/households/${id}/simulations`, {
        method: "POST",
        body: { scenario_id: scenario, failure_mode: failureMode, seed: 1, auto_advance: false },
        parse: parseSimulation,
      });
      writeStored(props.householdId, created.simulationId);
      setSimulation(created);
      toast.push("Simulation started. No physical device is operated.");
      props.onChanged();
    });
  };
  const advance = (seconds: number): void => {
    if (simulation === null) return;
    void run(async () => {
      const result = await client.request(`/home/simulations/${encodeURIComponent(simulation.simulationId)}/advance`, {
        method: "POST",
        body: { seconds },
        parse: parseAdvance,
      });
      setSimulation({ ...simulation, virtualNow: result.virtualNow });
      toast.push(`Advanced ${seconds} s: ${result.emitted} simulated readings, ${result.incidentIds.length} incident(s).`);
      props.onChanged();
    });
  };
  const stop = (): void => {
    if (simulation === null) return;
    void run(async () => {
      const stopped = await client.request(`/home/simulations/${encodeURIComponent(simulation.simulationId)}/stop`, {
        method: "POST",
        body: {},
        parse: parseSimulation,
      });
      setSimulation(stopped);
      writeStored(props.householdId, null);
      toast.push("Simulation stopped.");
      props.onChanged();
    });
  };

  const isWriter = typeof role === "string" && WRITERS.has(role);
  const isMember = typeof role === "string" && MEMBERS.has(role);
  const running = simulation !== null && simulation.status === "running";

  return (
    <section aria-labelledby="home-sim-title" className="home-section">
      <h2 id="home-sim-title">Simulator controls</h2>
      {role === null ? (
        <p role="status">Checking your permissions…</p>
      ) : !isMember ? (
        <EmptyState
          title="Simulator controls hidden"
          headingLevel={3}
          description="Your role cannot operate the simulator. The server enforces this regardless of what is shown."
        />
      ) : (
        <GlassCard
          headingLevel={3}
          title="Simulation"
          description="Drives simulated sensor readings only. It does not operate any physical device."
          actions={<Badge tone="warning">SIMULATED</Badge>}
        >
          {error !== null ? <InlineNotice tone="danger">{error}</InlineNotice> : null}
          {simulation !== null ? (
            <SimulatedRecord simulated={simulation.simulated}>
              <p>
                Scenario {humanize(simulation.scenarioId)}, failure mode {humanize(simulation.failureMode)}: {simulation.status}.
                Simulated clock {formatTime(simulation.virtualNow)}.
              </p>
            </SimulatedRecord>
          ) : (
            <p>No simulation is running for this household in this browser session.</p>
          )}
          {running ? (
            <div className="home-row">
              {ADVANCE_SECONDS.map((seconds) => (
                <Button key={seconds} variant="secondary" disabled={busy} onClick={() => advance(seconds)}>
                  Advance {seconds} s
                </Button>
              ))}
              {isWriter ? (
                <Button variant="danger" disabled={busy} onClick={stop}>
                  Stop simulation
                </Button>
              ) : null}
            </div>
          ) : isWriter ? (
            <form onSubmit={start} className="home-form">
              <Select label="Scenario" value={scenario} onChange={(event) => setScenario(event.target.value)}>
                  {SCENARIOS.map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </Select>
              <Select label="Failure mode" value={failureMode} onChange={(event) => setFailureMode(event.target.value)}>
                  {FAILURE_MODES.map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </Select>
              <Button type="submit" loading={busy} loadingLabel="Starting…">
                Start simulation
              </Button>
            </form>
          ) : (
            <p>Only an administrator or owner can start a simulation.</p>
          )}
        </GlassCard>
      )}
    </section>
  );
}
