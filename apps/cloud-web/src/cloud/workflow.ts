/**
 * Onboarding workflow state for the Overview: 1. Connect repository, 2. Import scan file,
 * 3. Run risk assessment. Pure and deterministic; derived only from data the API returned.
 *
 * Step 2 is "done" when findings exist, because findings are derived only from imported scan
 * files. A scan file with zero results therefore still shows step 2 as not done; the step's
 * description says so instead of guessing.
 */
export type StepStatus = "done" | "current" | "upcoming" | "unknown";

export interface WorkflowInput {
  /** null when the count is still loading or failed to load. */
  readonly repositories: number | null;
  readonly findings: number | null;
  readonly scoredRisks: number | null;
}

export interface WorkflowStep {
  readonly id: "connect" | "import" | "assess";
  readonly number: 1 | 2 | 3;
  readonly title: string;
  readonly status: StepStatus;
  readonly description: string;
  readonly actionLabel: string;
  readonly actionTo: string;
}

export interface WorkflowState {
  readonly steps: readonly WorkflowStep[];
  /** True when nothing has been connected yet (empty workspace). */
  readonly empty: boolean;
  readonly complete: boolean;
}

function base(done: boolean | null, previousDone: boolean): StepStatus {
  if (done === null) return "unknown";
  if (done) return "done";
  return previousDone ? "current" : "upcoming";
}

export function deriveWorkflow({ repositories, findings, scoredRisks }: WorkflowInput): WorkflowState {
  const connected = repositories === null ? null : repositories > 0;
  const imported = findings === null ? null : findings > 0;
  const assessed = scoredRisks === null ? null : scoredRisks > 0;
  const steps: WorkflowStep[] = [
    {
      id: "connect",
      number: 1,
      title: "Connect repository",
      status: base(connected, true),
      description:
        connected === true
          ? `${repositories} connected with read-only access.`
          : "A workspace admin connects a repository with a read-only credential reference.",
      actionLabel: connected === true ? "View repositories" : "Connect repository",
      actionTo: "/repositories",
    },
    {
      id: "import",
      number: 2,
      title: "Import scan file",
      status: base(imported, connected === true),
      description:
        imported === true
          ? `${findings} finding${findings === 1 ? "" : "s"} derived from imported files.`
          : "Import a SARIF, pip-audit or npm audit file for a repository. A file with no results adds no findings.",
      actionLabel: imported === true ? "View findings" : "Import scan file",
      actionTo: imported === true ? "/findings" : "/repositories",
    },
    {
      id: "assess",
      number: 3,
      title: "Run risk assessment",
      status: base(assessed, imported === true),
      description:
        assessed === true
          ? `${scoredRisks} finding${scoredRisks === 1 ? "" : "s"} scored with explainable factors.`
          : "An assessment scores findings with stated factors so you can rank the work.",
      actionLabel: "Open risk report",
      actionTo: "/risk",
    },
  ];
  return {
    steps,
    empty: connected === false,
    complete: steps.every((step) => step.status === "done"),
  };
}

export const STEP_STATUS_LABEL: Readonly<Record<StepStatus, string>> = {
  done: "Done",
  current: "Next step",
  upcoming: "Not started",
  unknown: "Status unavailable",
};
