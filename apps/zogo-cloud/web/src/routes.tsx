import { ActionLink, EmptyState, type RouteDefinition } from "@zogo/ui";
import type { ReactElement } from "react";
import { Page } from "./components/Frame";
import { FindingDetailPage, FindingsPage } from "./pages/Findings";
import { MissionDetailPage, MissionsPage } from "./pages/Missions";
import { OverviewPage } from "./pages/Overview";
import { RemediationDetailPage, RemediationsPage } from "./pages/Remediations";
import { RepositoriesPage, RepositoryDetailPage } from "./pages/Repositories";
import { RiskPage } from "./pages/Risk";

export function NotFoundPage(): ReactElement {
  return (
    <Page title="Page not found">
      <EmptyState title="This page does not exist" description="Check the address or use the section navigation." action={<ActionLink to="/" variant="secondary">Back to overview</ActionLink>} />
    </Page>
  );
}

export const CLOUD_ROUTES: readonly RouteDefinition[] = [
  { path: "/", element: () => <OverviewPage /> },
  { path: "/repositories", element: () => <RepositoriesPage /> },
  { path: "/repositories/:id", element: (p) => <RepositoryDetailPage repositoryId={p["id"] ?? ""} /> },
  { path: "/findings", element: () => <FindingsPage /> },
  { path: "/findings/:id", element: (p) => <FindingDetailPage findingId={p["id"] ?? ""} /> },
  { path: "/risk", element: () => <RiskPage /> },
  { path: "/missions", element: () => <MissionsPage /> },
  { path: "/missions/:id", element: (p) => <MissionDetailPage missionId={p["id"] ?? ""} /> },
  { path: "/remediations", element: () => <RemediationsPage /> },
  { path: "/remediations/:id", element: (p) => <RemediationDetailPage remediationId={p["id"] ?? ""} /> },
];
