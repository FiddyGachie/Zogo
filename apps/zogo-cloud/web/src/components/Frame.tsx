import { PageHeader, SampleBadge, ScopeStrip, type ShellNavigation } from "@zogo/ui";
import type { ReactElement, ReactNode } from "react";

/** Section navigation for the shell rail and bottom bar (icons: see docs/design/cloud-ux-rationale.md). */
export const CLOUD_NAVIGATION: ShellNavigation = {
  label: "Cloud sections",
  items: [
    { to: "/", label: "Overview", icon: "dashboard", mobilePrimary: true },
    { to: "/repositories", label: "Repositories", icon: "folder_shared" },
    { to: "/findings", label: "Findings", icon: "bug_report", mobilePrimary: true },
    { to: "/risk", label: "Risk report", shortLabel: "Risk", icon: "shield", mobilePrimary: true },
    { to: "/missions", label: "Missions", icon: "terminal" },
    { to: "/remediations", label: "Remediation", icon: "task_alt" },
  ],
};

export const SCOPE_ITEMS: readonly string[] = [
  "Imported scan files only",
  "Read-only Git provider",
  "No runtime telemetry or live provider verification",
];

/** The evidence basis, stated once and kept behind the "Methodology" disclosure. */
export function Methodology(): ReactElement {
  return (
    <>
      <p>
        <strong>Observed facts.</strong> Findings come only from scan files imported for a connected repository. Each finding links
        to the file and location it rests on. Evidence text is shown as plain text.
      </p>
      <p>
        <strong>Explainable factor sums.</strong> A risk score adds four weighted factors (exposure 30%, exploitability evidence 25%,
        privilege 20%, asset criticality 25%) and multiplies them by a quality factor of 0.5 + 0.5 × confidence × freshness. The
        risk report shows every score&apos;s breakdown, and the points add up to the score.
      </p>
      <p>
        <strong>Probabilistic forecasts.</strong> A forecast is a risk scenario with stated assumptions, time horizon and confidence.
        It describes a possibility to plan for. It is not a certain outcome.
      </p>
    </>
  );
}

export function CloudScopeStrip(): ReactElement {
  return <ScopeStrip label="Data scope" items={SCOPE_ITEMS} methodology={<Methodology />} />;
}

export interface PageProps {
  readonly title: string;
  readonly eyebrow?: string;
  readonly description?: ReactNode;
  readonly actions?: ReactNode;
  /** Render the scope strip under the header. Default true; the Overview places it in its first row. */
  readonly showScope?: boolean;
  readonly children: ReactNode;
}

/** One `h1`, the scope strip, then the page body. Section navigation lives in the shell. */
export function Page({ title, eyebrow, description, actions, showScope = true, children }: PageProps): ReactElement {
  return (
    <div className="cloud-page">
      <PageHeader
        title={title}
        {...(eyebrow === undefined ? {} : { eyebrow })}
        {...(description === undefined ? {} : { description })}
        actions={
          <>
            <SampleBadge />
            {actions}
          </>
        }
      />
      {showScope ? <CloudScopeStrip /> : null}
      {children}
    </div>
  );
}
