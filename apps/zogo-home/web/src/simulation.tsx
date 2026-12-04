import type { ReactElement, ReactNode } from "react";
import { Badge, ScopeStrip } from "@zogo/ui";

/** Verbatim from apps/zogo-home/domain/zogo_home/claims.py. */
export const SIMULATION_BANNER_TEXT =
  "SIMULATED: this household, these readings and any action are produced by a simulator. No physical device is operated.";
export const DISCLAIMER_TEXT =
  "ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment.";

/**
 * Always the first element of every page, inside <main>: a slim scope strip carrying the
 * SIMULATED banner and the disclaimer verbatim. Both strings come from claims.py.
 */
export function SimulationBanner(): ReactElement {
  return (
    <div className="home-banner" data-testid="simulation-banner">
      <ScopeStrip label="Simulation scope" items={[SIMULATION_BANNER_TEXT, DISCLAIMER_TEXT]} />
    </div>
  );
}
/**
 * Renders a record only when the server marked it simulated. A missing or false flag renders
 * the rejection alert and nothing else, so unflagged data can never look like a real reading.
 */
export function SimulatedRecord(props: { simulated: boolean; children: ReactNode }): ReactElement {
  if (props.simulated !== true) {
    return <p role="alert">Record rejected: missing simulation flag</p>;
  }
  return (
    <>
      <span className="home-sim-tag">
        <Badge tone="warning">SIMULATED</Badge>
      </span>
      {props.children}
    </>
  );
}

export function Footer(): ReactElement {
  return (
    <p className="home-disclaimer" data-testid="home-disclaimer">
      {DISCLAIMER_TEXT} Simulated actions never physically protect a real household.
    </p>
  );
}

/** Page wrapper: banner first, then content. Pages never render <main>. */
export function HomePage({ children }: { readonly children: ReactNode }): ReactElement {
  return (
    <div className="home-page">
      <SimulationBanner />
      {children}
    </div>
  );
}
