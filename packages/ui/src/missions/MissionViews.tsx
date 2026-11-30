import type { MissionResponse } from "@zogo/contracts";
import type { ReactElement } from "react";

export type AsyncState<T> =
  | { status: "loading" }
  | { status: "empty" }
  | { status: "error"; message: string }
  | { status: "success"; data: T };

export function MissionDetail({ state }: { readonly state: AsyncState<MissionResponse> }): ReactElement {
  if (state.status === "loading") return <p role="status" aria-busy="true">Loading mission</p>;
  if (state.status === "empty") return <p>No mission data</p>;
  if (state.status === "error") return <div role="alert">{state.message}</div>;
  const mission = state.data;
  return (
    <main>
      <h2>{mission.objective}</h2>
      <p>State: {mission.state}</p>
      <p>Mission: {mission.mission_id}</p>
      <p>App: {mission.app_id}</p>
    </main>
  );
}

export function MissionTimeline(): ReactElement {
  return <section aria-label="Mission timeline"><p>No events</p></section>;
}

export function MissionEvidence(): ReactElement {
  return <section aria-label="Mission evidence"><p>No evidence</p></section>;
}
