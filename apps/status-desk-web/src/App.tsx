import { EmptyState, Link, Routes } from "@zogo/ui";
import type { ReactElement } from "react";
import { ComponentsPage } from "./pages/ComponentsPage";
import { MissionDetailPage, MissionsPage } from "./pages/MissionsPage";
import { NoticesPage } from "./pages/NoticesPage";

/** Routes served inside ZogoApp, which owns <main> and the section navigation. */
export function StatusDeskPages(): ReactElement {
  return (
    <Routes
      routes={[
        { path: "/", element: () => <ComponentsPage /> },
        { path: "/notices", element: () => <NoticesPage /> },
        { path: "/missions", element: () => <MissionsPage /> },
        { path: "/missions/:id", element: (params) => <MissionDetailPage missionId={params["id"] ?? ""} /> },
      ]}
      notFound={<EmptyState title="Page not found" description={<Link to="/">Back to components</Link>} />}
    />
  );
}
