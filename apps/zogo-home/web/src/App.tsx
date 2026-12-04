import type { ReactElement } from "react";
import { EmptyState, Link, Routes } from "@zogo/ui";
import { HouseholdPage } from "./pages/HouseholdPage";
import { IncidentPage } from "./pages/IncidentPage";
import { OverviewPage } from "./pages/OverviewPage";
import { HomePage } from "./simulation";

function NotFound(): ReactElement {
  return (
    <HomePage>
      <EmptyState
        title="Page not found"
        description="This page does not exist."
        action={<Link to="/">Back to the household overview</Link>}
      />
    </HomePage>
  );
}

/** Routes served inside ZogoApp (which owns <main>, sign-in and tenant handling). */
export function HomeRoutes(): ReactElement {
  return (
    <Routes
      routes={[
        { path: "/", element: () => <OverviewPage /> },
        { path: "/households/:householdId", element: (p) => <HouseholdPage householdId={p["householdId"] ?? ""} /> },
        { path: "/incidents/:incidentId", element: (p) => <IncidentPage incidentId={p["incidentId"] ?? ""} /> },
      ]}
      notFound={<NotFound />}
    />
  );
}
