import { Shell, parseFrontendEnv } from "@zogo/ui";
import "@zogo/ui/styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import type { ReactNode } from "react";

const config = parseFrontendEnv(import.meta.env);
const container = document.getElementById("root");
if (container === null) throw new Error("Missing #root element");

function SimulatedRecord(props: { simulated: boolean; children: ReactNode }) {
  if (props.simulated !== true) {
    return <p role="alert">Record rejected: missing simulation flag</p>;
  }
  return <section aria-label="Simulation notice">{props.children}</section>;
}

createRoot(container).render(
  <StrictMode>
    <Shell title="ZOGO Home" auth={config.auth} baseUrl={config.baseUrl}>
      <SimulatedRecord simulated>
        <p className="home-simulation-banner">
          SIMULATED: this household, these readings and any action are produced by a simulator. No
          physical device is operated.
        </p>
        <section aria-labelledby="home-overview-title">
          <h2 id="home-overview-title">Household safety overview</h2>
          <p>
            The Home safety API is not connected. No household data is available, no simulation is
            running, and this page does not monitor or control a real home.
          </p>
        </section>
        <p className="home-disclaimer">
          ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety
          systems, emergency services or human judgment.
        </p>
      </SimulatedRecord>
    </Shell>
  </StrictMode>,
);
