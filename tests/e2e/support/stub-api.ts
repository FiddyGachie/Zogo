/**
 * Playwright route stub for `/api/v1/**`. No database, no real API.
 *
 * Contract sources: `MeResponseSchema` and `ErrorEnvelopeSchema` in skeleton/packages/contracts, the
 * validators in apps/zogo-cloud/web/src/cloud/model.ts, apps/zogo-home/web/src/model.ts and
 * apps/status-desk/web/src/domain/statusDesk.ts, and the seed in
 * skeleton/packages/ui/src/auth/seedIdentities.ts.
 *
 * Tenant rules mirror the server: the `X-Zogo-Tenant` header selects a tenant, a user with several
 * tenants must send one (400 tenant_selection_required), and a tenant the user does not belong to is
 * refused (403 tenant_not_permitted). The stub never reads a tenant from a URL or body.
 */
import type { Page } from "@playwright/test";

export const ALPHA = "00000000-0000-4000-8000-00000000a001";
export const BETA = "00000000-0000-4000-8000-00000000b001";
export const ALPHA_NAME = "tenant_alpha";
export const BETA_NAME = "tenant_beta";
export const TENANT_HEADER = "x-zogo-tenant";

export const REPOSITORY_ID = "11111111-1111-4111-8111-111111111111";
export const FINDING_ID = "22222222-2222-4222-8222-222222222222";
export const EVIDENCE_ID = "33333333-3333-4333-8333-333333333333";
export const ASSESSMENT_ID = "44444444-4444-4444-8444-444444444444";
export const HOUSEHOLD_ID = "55555555-5555-4555-8555-555555555555";
export const INCIDENT_ID = "66666666-6666-4666-8666-666666666666";

interface Membership {
  readonly id: string;
  readonly name: string;
  readonly role: string;
}

export const SEED: Readonly<Record<string, readonly Membership[]>> = {
  alice: [{ id: ALPHA, name: ALPHA_NAME, role: "owner" }],
  bob: [{ id: ALPHA, name: ALPHA_NAME, role: "member" }],
  carol: [{ id: BETA, name: BETA_NAME, role: "owner" }],
  dave: [
    { id: ALPHA, name: ALPHA_NAME, role: "member" },
    { id: BETA, name: BETA_NAME, role: "member" },
  ],
};

export interface Override {
  readonly status: number;
  readonly body?: unknown;
}

export interface RecordedRequest {
  readonly method: string;
  readonly path: string;
  readonly search: string;
  readonly subject: string | null;
  readonly tenant: string | null;
  readonly body: string | null;
}

export function errorEnvelope(code: string, message: string, correlationId: string): unknown {
  return { error: { code, message, correlation_id: correlationId, details: [] } };
}

const ISO = "2025-01-01T00:00:00Z";

/** Marker text embedded in each tenant's data so a test can tell whose data is on screen. */
export function dataFor(path: string, tenantName: string): unknown | undefined {
  const t = tenantName;
  switch (true) {
    case path === "/cloud/repositories":
      return [repository(t)];
    case path === `/cloud/repositories/${REPOSITORY_ID}`:
      return repository(t);
    case path === `/cloud/repositories/${REPOSITORY_ID}/scan-imports`:
      return [
        { import_id: "77777777-7777-4777-8777-777777777777", format: "sarif", tool_name: "semgrep", tool_version: "1.0.0", generated_at: ISO, result_count: 1, checksum: "sha256:abc" },
      ];
    case path === "/cloud/findings":
      return [finding(t)];
    case path === `/cloud/findings/${FINDING_ID}`:
      return finding(t);
    case path === "/cloud/risk-report":
      return {
        scope_statement: "Scope: imported scan files only.",
        scoring_version: "v1",
        complete: true,
        limitations: [],
        items: [
          {
            risk_item_id: "88888888-8888-4888-8888-888888888888",
            finding_id: FINDING_ID,
            factors: { e: "0.8", x: "0.5" },
            factor_sources: { e: "scan_import", x: "scan_import" },
            b: "60",
            q: "0.9",
            score: 72,
            risk_band: "high",
            scoring_version: "v1",
            rank: 1,
            evidence_ids: [EVIDENCE_ID],
          },
        ],
      };
    case path === `/cloud/assessments/${ASSESSMENT_ID}/forecast`:
      return {
        limitations: [],
        scenarios: [
          {
            title: "Credential reuse scenario",
            time_horizon_days: 30,
            likelihood_band: "medium",
            confidence_label: "low",
            probabilistic_label: "Probabilistic risk scenario, not a prediction that a breach will occur.",
            assumptions: ["The credential is still valid"],
            evidence_ids: [EVIDENCE_ID],
          },
        ],
      };
    case path === "/home/households":
      return { households: [household(t)] };
    case path === `/home/households/${HOUSEHOLD_ID}/sensor-status`:
      return {
        as_of: ISO,
        simulated: true,
        sensors: [
          {
            sensor_id: "sensor-1",
            zone_id: "kitchen",
            sensor_type: "water_leak",
            last_seen_at: ISO,
            age_seconds: 5,
            max_age_seconds: 60,
            freshness_state: "fresh",
            last_value: "1",
            unit: "state",
            last_quality: "good",
            confidence: "0.9",
            source: "simulator",
            simulated: true,
          },
        ],
      };
    case path === `/home/households/${HOUSEHOLD_ID}/incidents`:
      return { incidents: [incidentSummary()] };
    case path === `/home/incidents/${INCIDENT_ID}`:
      return {
        ...incidentSummary(),
        ambiguity_codes: [],
        as_of: ISO,
        assumptions: ["Sensor placement is as registered"],
        limitations: [{ code: "simulated_data", text: "All data on this page is simulated." }],
        recommended_actions: [{ action_id: "inspect_zone", text: "Inspect the kitchen zone." }],
        containment: { status: "not_requested", simulated: true },
        signals: [
          { rule_id: "water_leak_threshold", role: "primary", sensor_id: "sensor-1", value: "1", unit: "state", observed_at: ISO, checksum: "sha256:def", freshness_state: "fresh", source: "simulator", simulated: true },
        ],
        timeline: [{ at: ISO, type: "incident_opened", summary: "Opened from a simulated reading", link_id: "link-1", simulated: true }],
      };
    case path === `/home/incidents/${INCIDENT_ID}/report`:
      return { incident_id: INCIDENT_ID, as_of: ISO, complete: false, simulated: true, readback_disclosure: "Simulated readback only.", catalog_version: "v1" };
    case path === "/status-desk/components":
      return { components: [{ component_id: "c-1", name: `${t} API`, status: "operational" }] };
    default:
      return undefined;
  }
}

function repository(t: string): unknown {
  return { repository_id: REPOSITORY_ID, provider_id: "github", full_name: `${t}/payments`, default_branch: "main", visibility: "private", criticality: "high" };
}

function finding(t: string): unknown {
  return {
    finding_id: FINDING_ID,
    finding_type: "secret_exposure",
    rule_id: "rule.hardcoded-secret",
    severity: "high",
    title: `Hard-coded credential (${t})`,
    locator_key: "config/app.py:12",
    status: "open",
    risk: { score: 72, risk_band: "high", rank: 1 },
    evidence: [
      { evidence_id: EVIDENCE_ID, label: "observed", source: "semgrep", locator: "config/app.py:12", observed_at: ISO, stale: false, excerpt: "API_KEY = <redacted>" },
    ],
    limitations: [],
  };
}

function household(t: string): unknown {
  return { household_id: HOUSEHOLD_ID, name: `${t} house`, timezone: "UTC", region_code: "US", simulation_mode: true, status: "active" };
}

function incidentSummary(): Record<string, unknown> {
  return {
    incident_id: INCIDENT_ID,
    household_id: HOUSEHOLD_ID,
    zone_id: "kitchen",
    hazard_type: "water_leak",
    severity: "high",
    status: "open",
    assessment_basis: "single_signal",
    opened_at: ISO,
    simulated: true,
  };
}

export class ApiStub {
  readonly requests: RecordedRequest[] = [];
  readonly unhandled: string[] = [];
  private readonly overrides = new Map<string, Override>();
  private readonly holds = new Map<string, Promise<void>>();

  /** Replaces the response for an exact path (below `/api/v1`) until `clear` is called. */
  override(path: string, override: Override): void {
    this.overrides.set(path, override);
  }

  clear(path?: string): void {
    if (path === undefined) this.overrides.clear();
    else this.overrides.delete(path);
  }

  /** Delays responses for `path` until the returned function is called. Used to observe loading states. */
  hold(path: string): () => void {
    let release: () => void = () => undefined;
    this.holds.set(
      path,
      new Promise<void>((resolve) => {
        release = () => {
          this.holds.delete(path);
          resolve();
        };
      }),
    );
    return release;
  }

  requestsTo(path: string): readonly RecordedRequest[] {
    return this.requests.filter((request) => request.path === path);
  }

  /** @internal */
  getOverride(path: string): Override | undefined {
    return this.overrides.get(path);
  }

  /** @internal */
  getHold(path: string): Promise<void> | undefined {
    return this.holds.get(path);
  }
}

function subjectFrom(authorization: string | undefined): string | null {
  const match = /^Bearer test:([a-z]+)$/.exec(authorization ?? "");
  const subject = match?.[1];
  return subject !== undefined && subject in SEED ? subject : null;
}

type TenantResolution =
  | { readonly ok: true; readonly tenant: Membership }
  | { readonly ok: false; readonly status: number; readonly code: string; readonly message: string };

export function resolveTenant(subject: string, header: string | undefined): TenantResolution {
  const memberships = SEED[subject] ?? [];
  if (header === undefined || header === "") {
    const only = memberships.length === 1 ? memberships[0] : undefined;
    if (only !== undefined) return { ok: true, tenant: only };
    return { ok: false, status: 400, code: "tenant_selection_required", message: "Choose which tenant to use." };
  }
  const chosen = memberships.find((membership) => membership.id === header);
  if (chosen === undefined) {
    return { ok: false, status: 403, code: "tenant_not_permitted", message: "You are not a member of that tenant." };
  }
  return { ok: true, tenant: chosen };
}

let correlation = 0;

export async function stubApi(page: Page): Promise<ApiStub> {
  const stub = new ApiStub();
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (!url.pathname.startsWith("/api/v1/")) {
      await route.fallback();
      return;
    }
    const path = url.pathname.slice("/api/v1".length);
    const headers = request.headers();
    const subject = subjectFrom(headers["authorization"]);
    stub.requests.push({
      method: request.method(),
      path,
      search: url.search,
      subject,
      tenant: headers[TENANT_HEADER] ?? null,
      body: request.postData(),
    });

    const json = (status: number, body: unknown) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    const fail = (status: number, code: string, message: string) => {
      correlation += 1;
      return json(status, errorEnvelope(code, message, `corr-stub-${correlation}`));
    };

    const hold = stub.getHold(path);
    if (hold !== undefined) await hold;

    const override = stub.getOverride(path);
    if (override !== undefined) {
      await json(override.status, override.body ?? null);
      return;
    }
    if (subject === null) {
      await fail(401, "unauthenticated", "Missing or invalid bearer token.");
      return;
    }
    const tenant = resolveTenant(subject, headers[TENANT_HEADER]);
    if (!tenant.ok) {
      await fail(tenant.status, tenant.code, tenant.message);
      return;
    }
    if (path === "/me") {
      await json(200, {
        issuer: "https://issuer.example",
        subject,
        tenant_id: tenant.tenant.id,
        tenant_name: tenant.tenant.name,
        role: tenant.tenant.role,
        apps: ["cloud", "home", "status_desk"],
      });
      return;
    }
    const data = dataFor(path, tenant.tenant.name);
    if (data === undefined) {
      stub.unhandled.push(`${request.method()} ${path}`);
      await fail(404, "not_found", "No stub for this path.");
      return;
    }
    await json(200, data);
  });
  return stub;
}
