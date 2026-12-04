/**
 * SAMPLE WORKSPACE fixtures. Client-side only: never sent to the API and never mixed with live data.
 *
 * Every identifier is obviously fictional: `example-org/sample-*` names, `SAMPLE-*` rule IDs,
 * `0.0.0-sample` tool versions and all-zero UUIDs. There are no real CVE IDs, package advisories,
 * exploit status or telemetry. Risk scores are produced by `recomputeScore`, the same code that
 * renders the breakdown for live data, so each score equals the sum of its factor points.
 *
 * Exposed as a builder (no top-level calls) so production bundles drop this module when
 * `__ZOGO_SAMPLE_WORKSPACE__` is false.
 */
import type {
  EvidenceItem,
  Finding,
  Forecast,
  Mission,
  MissionEvent,
  MissionEvidenceItem,
  MissionReport,
  Remediation,
  Repository,
  RiskItem,
  RiskReport,
  ScanImport,
} from "../model";
import { recomputeScore, riskBand } from "../risk";

export interface SampleWorkspace {
  readonly repositories: readonly Repository[];
  readonly scanImports: Readonly<Record<string, readonly ScanImport[]>>;
  readonly findings: readonly Finding[];
  readonly riskReport: RiskReport;
  readonly assessmentId: string;
  readonly forecasts: Readonly<Record<string, Forecast>>;
  readonly missions: readonly Mission[];
  readonly missionEvents: Readonly<Record<string, readonly MissionEvent[]>>;
  readonly missionEvidence: Readonly<Record<string, readonly MissionEvidenceItem[]>>;
  readonly missionReports: Readonly<Record<string, MissionReport>>;
  readonly remediations: readonly Remediation[];
}

/** All-zero UUIDs with a readable suffix: 01xx repositories, 02xx findings, 05xx missions, etc. */
const id = (suffix: string): string => `00000000-0000-4000-8000-${suffix.padStart(12, "0")}`;

export const SAMPLE_IDS = {
  storefront: id("0101"),
  docs: id("0102"),
  assessment: id("0701"),
  reviewMission: id("0501"),
  assessmentMission: id("0502"),
  remediation: id("0601"),
} as const;

const SOURCE = "sample fixture";

interface FindingSeed {
  readonly suffix: string;
  readonly repository: string;
  readonly type: string;
  readonly rule: string;
  readonly severity: string;
  readonly title: string;
  readonly locator: string;
  readonly excerpt: string;
  readonly factors: Readonly<Record<string, string>>;
  readonly stale: boolean;
}

const SEEDS: readonly FindingSeed[] = [
  {
    suffix: "0201",
    repository: "example-org/sample-storefront",
    type: "vulnerable_dependency",
    rule: "SAMPLE-DEP-001",
    severity: "high",
    title: "SAMPLE: example-widget 1.2.3 is below the fictional minimum version 1.4.0",
    locator: "sample/requirements.txt:12",
    excerpt: "SAMPLE excerpt: example-widget==1.2.3",
    factors: { exposure: "0.7000", exploitability: "0.8000", privilege: "0.5000", criticality: "0.9000", confidence: "0.9000", freshness: "1.0000" },
    stale: false,
  },
  {
    suffix: "0202",
    repository: "example-org/sample-storefront",
    type: "code_scanning",
    rule: "SAMPLE-SAST-002",
    severity: "medium",
    title: "SAMPLE: placeholder credential pattern in a fictional settings file",
    locator: "sample/config/settings.py:40",
    excerpt: "SAMPLE excerpt: token = \"<placeholder>\"",
    factors: { exposure: "0.4000", exploitability: "0.5500", privilege: "0.6000", criticality: "0.9000", confidence: "0.8000", freshness: "0.9000" },
    stale: false,
  },
  {
    suffix: "0203",
    repository: "example-org/sample-storefront",
    type: "misconfiguration",
    rule: "SAMPLE-CFG-003",
    severity: "low",
    title: "SAMPLE: debug flag enabled in a fictional staging config",
    locator: "sample/deploy/staging.yaml:7",
    excerpt: "SAMPLE excerpt: debug: true",
    factors: { exposure: "0.3000", exploitability: "0.2000", privilege: "0.2500", criticality: "0.5000", confidence: "0.8000", freshness: "0.6000" },
    stale: true,
  },
  {
    suffix: "0204",
    repository: "example-org/sample-docs-site",
    type: "vulnerable_dependency",
    rule: "SAMPLE-DEP-004",
    severity: "medium",
    title: "SAMPLE: example-markdown-lib 0.9.0 is on a fictional deny list",
    locator: "sample/package.json:18",
    excerpt: "SAMPLE excerpt: \"example-markdown-lib\": \"0.9.0\"",
    factors: { exposure: "0.6000", exploitability: "0.5500", privilege: "0.2000", criticality: "0.3000", confidence: "0.7000", freshness: "1.0000" },
    stale: false,
  },
];

function sourcesFor(factors: Readonly<Record<string, string>>): Readonly<Record<string, string>> {
  return Object.fromEntries(Object.keys(factors).map((key) => [key, SOURCE]));
}

export function buildSampleWorkspace(): SampleWorkspace {
  const scored = SEEDS.map((seed) => ({ seed, score: recomputeScore(seed.factors) ?? 0 }));
  const ranked = [...scored].sort((a, b) => b.score - a.score || a.seed.suffix.localeCompare(b.seed.suffix));
  const rankOf = new Map(ranked.map((entry, index) => [entry.seed.suffix, index + 1]));

  const findings: Finding[] = scored.map(({ seed, score }) => {
    const evidence: EvidenceItem = {
      evidence_id: id(`04${seed.suffix.slice(2)}`),
      label: "observed",
      source: "sample-sarif-tool.sarif (SAMPLE)",
      locator: seed.locator,
      observed_at: "2000-01-02T09:00:00Z",
      stale: seed.stale,
      excerpt: seed.excerpt,
    };
    return {
      finding_id: id(seed.suffix),
      finding_type: seed.type,
      rule_id: seed.rule,
      severity: seed.severity,
      title: seed.title,
      locator_key: seed.locator,
      status: "open",
      risk: { score, risk_band: riskBand(score), rank: rankOf.get(seed.suffix) ?? 0 },
      evidence: [evidence],
      limitations: ["exploit_status_not_assessed", "sample_data"],
    };
  });

  const riskItems: RiskItem[] = ranked.map(({ seed, score }) => ({
    risk_item_id: id(`03${seed.suffix.slice(2)}`),
    finding_id: id(seed.suffix),
    factors: seed.factors,
    factor_sources: sourcesFor(seed.factors),
    b: "",
    q: "",
    score,
    risk_band: riskBand(score),
    scoring_version: "cloud-risk-v1",
    rank: rankOf.get(seed.suffix) ?? 0,
    evidence_ids: [id(`04${seed.suffix.slice(2)}`)],
  }));

  const repositories: Repository[] = [
    {
      repository_id: SAMPLE_IDS.storefront,
      provider_id: "sample-git (fictional)",
      full_name: "example-org/sample-storefront",
      default_branch: "main",
      visibility: "private",
      criticality: "high",
    },
    {
      repository_id: SAMPLE_IDS.docs,
      provider_id: "sample-git (fictional)",
      full_name: "example-org/sample-docs-site",
      default_branch: "main",
      visibility: "public",
      criticality: "low",
    },
  ];

  const scanImport = (suffix: string, count: number): ScanImport => ({
    import_id: id(suffix),
    format: "sarif",
    tool_name: "sample-sarif-tool",
    tool_version: "0.0.0-sample",
    generated_at: "2000-01-02T08:30:00Z",
    result_count: count,
    checksum: `sample-checksum-${suffix}`,
  });

  const reviewMission: Mission = {
    mission_id: SAMPLE_IDS.reviewMission,
    mission_type: "cloud_remediation",
    objective: "SAMPLE: open an issue for SAMPLE-DEP-001 after human approval",
    state: "awaiting_approval",
    state_reason: "approval_pending",
    cancel_requested: false,
    correlation_id: "sample-correlation-0501",
    created_at: "2000-01-03T10:00:00Z",
    updated_at: "2000-01-03T10:02:00Z",
    deadline_at: "2000-01-04T10:00:00Z",
    tasks: [
      { task_id: id("0901"), name: "collect_evidence", status: "succeeded", attempt_count: 1 },
      { task_id: id("0902"), name: "request_approval", status: "awaiting_approval", attempt_count: 1 },
    ],
    pending_approvals: [{ approval_id: id("0801"), expires_at: "2000-01-04T10:00:00Z" }],
  };

  const assessmentMission: Mission = {
    mission_id: SAMPLE_IDS.assessmentMission,
    mission_type: "cloud_assessment",
    objective: "SAMPLE: assess example-org/sample-storefront from imported scan files",
    state: "succeeded",
    state_reason: "required_checks_passed",
    cancel_requested: false,
    correlation_id: "sample-correlation-0502",
    created_at: "2000-01-02T09:00:00Z",
    updated_at: "2000-01-02T09:05:00Z",
    deadline_at: "2000-01-02T10:00:00Z",
    tasks: [
      { task_id: id("0903"), name: "parse_scan_imports", status: "succeeded", attempt_count: 1 },
      { task_id: id("0904"), name: "score_findings", status: "succeeded", attempt_count: 1 },
    ],
    pending_approvals: [],
  };

  const event = (suffix: string, sequence: number, type: string, actor: string, at: string): MissionEvent => ({
    event_id: id(suffix),
    sequence,
    event_type: type,
    actor_kind: actor,
    created_at: at,
  });

  return {
    repositories,
    scanImports: {
      [SAMPLE_IDS.storefront]: [scanImport("1001", 3)],
      [SAMPLE_IDS.docs]: [scanImport("1002", 1)],
    },
    findings,
    riskReport: {
      scope_statement: "SAMPLE: fictional scan files only. No runtime telemetry and no live provider data.",
      scoring_version: "cloud-risk-v1",
      complete: true,
      items: riskItems,
      limitations: ["runtime_telemetry_not_collected", "sample_fixture_data"],
    },
    assessmentId: SAMPLE_IDS.assessment,
    forecasts: {
      [SAMPLE_IDS.assessment]: {
        limitations: ["sample_fixture_data"],
        scenarios: [
          {
            title: "SAMPLE scenario: example-widget stays below the fictional minimum version",
            time_horizon_days: 90,
            likelihood_band: "moderate",
            confidence_label: "low",
            probabilistic_label: "Probabilistic risk scenario built from fictional sample evidence. It describes a possibility, not an expected event.",
            assumptions: ["The sample storefront is reachable from the internet (assumed, not observed).", "No compensating control is recorded in the sample data."],
            evidence_ids: [id("0401")],
          },
        ],
      },
    },
    missions: [reviewMission, assessmentMission],
    missionEvents: {
      [SAMPLE_IDS.reviewMission]: [
        event("0a01", 1, "mission_created", "user", "2000-01-03T10:00:00Z"),
        event("0a02", 2, "task_succeeded", "worker", "2000-01-03T10:01:00Z"),
        event("0a03", 3, "approval_requested", "system", "2000-01-03T10:02:00Z"),
      ],
      [SAMPLE_IDS.assessmentMission]: [
        event("0a04", 1, "mission_created", "user", "2000-01-02T09:00:00Z"),
        event("0a05", 2, "verification_passed", "system", "2000-01-02T09:05:00Z"),
      ],
    },
    missionEvidence: {
      [SAMPLE_IDS.reviewMission]: [
        {
          evidence_id: id("0401"),
          label: "observed",
          source: "sample-sarif-tool.sarif (SAMPLE)",
          locator: "sample/requirements.txt:12",
          observed_at: "2000-01-02T09:00:00Z",
          fresh_until: "2000-01-09T09:00:00Z",
          confidence: "0.9",
        },
      ],
      [SAMPLE_IDS.assessmentMission]: [],
    },
    missionReports: {
      [SAMPLE_IDS.reviewMission]: {
        state: "awaiting_approval",
        findings: [{ finding_id: id("0201"), text: "SAMPLE: dependency below fictional minimum version." }],
        checks: [{ rule_id: "SAMPLE-postcondition-rescan", required: true, result: "skipped", reason: "Nothing applied in the sample workspace." }],
        uncertainties: ["SAMPLE: no independent verification has run because nothing was applied."],
      },
      [SAMPLE_IDS.assessmentMission]: {
        state: "succeeded",
        findings: [],
        checks: [{ rule_id: "SAMPLE-scan-import-checksum", required: true, result: "passed", reason: "Fictional checksum matched." }],
        uncertainties: [],
      },
    },
    remediations: [
      {
        remediation_id: SAMPLE_IDS.remediation,
        finding_id: id("0201"),
        remediation_type: "issue",
        status: "pending_approval",
        mission_id: SAMPLE_IDS.reviewMission,
        approval_status: "pending",
        approved_by: null,
      },
    ],
  };
}

let cached: SampleWorkspace | null = null;

/** Memoized; the fixtures are immutable. */
export function getSampleWorkspace(): SampleWorkspace {
  cached ??= buildSampleWorkspace();
  return cached;
}
