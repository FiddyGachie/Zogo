import { describe, expect, it } from "vitest";
import {
  FORBIDDEN_FIELDS,
  FormBuildError,
  SCAN_IMPORT_FORMAT_PARAM,
  SCAN_IMPORT_SENDS_GENERATED_AT,
  assertSafeRequest,
  buildAssessmentRequest,
  buildConnectRepositoryRequest,
  buildScanImportRequest,
  type ConnectRepositoryInput,
  type JsonRequest,
} from "./requests";

const REPO = "3f2c9a52-6b1e-4c7a-9d1f-0a1b2c3d4e5f";
const SCAN = "9a1b2c3d-4e5f-4a6b-8c7d-0e1f2a3b4c5d";

describe("buildConnectRepositoryRequest", () => {
  it("sends only the permitted fields for github", () => {
    const request = buildConnectRepositoryRequest({
      providerId: "github",
      fullName: " octo/api ",
      credentialRef: "GITHUB_TOKEN",
      readOnlyAttestation: true,
    });
    expect(request.path).toBe("/cloud/repositories");
    expect(request.body).toEqual({
      provider_id: "github",
      full_name: "octo/api",
      credential_ref: "GITHUB_TOKEN",
      read_only_attestation: true,
    });
  });

  it("adds provider_instance for gitlab only", () => {
    const gitlab = buildConnectRepositoryRequest({
      providerId: "gitlab",
      fullName: "g/p",
      providerInstance: "gitlab-com",
      credentialRef: "GITLAB_TOKEN",
      readOnlyAttestation: true,
    });
    expect(gitlab.body["provider_instance"]).toBe("gitlab-com");
    const github = buildConnectRepositoryRequest({
      providerId: "github",
      fullName: "o/r",
      providerInstance: "gitlab-com",
      credentialRef: "GITHUB_TOKEN",
      readOnlyAttestation: true,
    });
    expect("provider_instance" in github.body).toBe(false);
  });

  it("omits credential_ref and attestation for local_checkout", () => {
    const request = buildConnectRepositoryRequest({
      providerId: "local_checkout",
      fullName: "local/zogo",
      credentialRef: "GITHUB_TOKEN",
      readOnlyAttestation: true,
    });
    expect(request.body).toEqual({
      provider_id: "local_checkout",
      full_name: "local/zogo",
    });
  });

  it("drops forbidden extra properties passed at runtime", () => {
    const sneaky = {
      providerId: "github",
      fullName: "o/r",
      credentialRef: "GITHUB_TOKEN",
      readOnlyAttestation: true,
      tenant_id: "t",
      app_id: "cloud",
      base_url: "https://evil.example",
      token: "ghp_abcdefghijklmnop",
    } as unknown as ConnectRepositoryInput;
    const request = buildConnectRepositoryRequest(sneaky);
    expect(Object.keys(request.body).sort()).toEqual([
      "credential_ref",
      "full_name",
      "provider_id",
      "read_only_attestation",
    ]);
    expect(JSON.stringify(request)).not.toMatch(
      /tenant_id|app_id|base_url|ghp_|evil/,
    );
  });

  it("refuses a token in credential_ref and an invalid full_name", () => {
    const base = {
      providerId: "github",
      fullName: "o/r",
      readOnlyAttestation: true,
    } as const;
    expect(() =>
      buildConnectRepositoryRequest({ ...base, credentialRef: "ghp_abcdef" }),
    ).toThrow(FormBuildError);
    expect(() =>
      buildConnectRepositoryRequest({ ...base, credentialRef: "lower" }),
    ).toThrow(FormBuildError);
    expect(() =>
      buildConnectRepositoryRequest({
        ...base,
        fullName: "bad",
        credentialRef: "GITHUB_TOKEN",
      }),
    ).toThrow(FormBuildError);
    expect(() => buildConnectRepositoryRequest({ ...base })).toThrow(
      FormBuildError,
    );
  });
});

describe("buildScanImportRequest", () => {
  const bytes = new TextEncoder().encode("{}").buffer as ArrayBuffer;

  it("uses the right content type and passes the bytes through", () => {
    const sarif = buildScanImportRequest({
      repositoryId: REPO,
      format: "sarif",
      bytes,
    });
    expect(sarif.headers["Content-Type"]).toBe("application/sarif+json");
    expect(sarif.rawBody).toBe(bytes);
    expect(sarif.path).toBe(
      `/cloud/repositories/${REPO}/scan-imports?${SCAN_IMPORT_FORMAT_PARAM}=sarif`,
    );
    expect(
      buildScanImportRequest({ repositoryId: REPO, format: "npm_audit", bytes })
        .headers["Content-Type"],
    ).toBe("application/json");
  });

  it("adds generated_at only when valid", () => {
    const request = buildScanImportRequest({
      repositoryId: REPO,
      format: "pip_audit",
      generatedAt: "2025-01-31T09:30:00Z",
      bytes,
    });
    if (SCAN_IMPORT_SENDS_GENERATED_AT)
      expect(request.path).toContain("&generated_at=2025-01-31T09%3A30%3A00Z");
    else expect(request.path).not.toContain("generated_at");
    expect(() =>
      buildScanImportRequest({
        repositoryId: REPO,
        format: "pip_audit",
        generatedAt: "yesterday",
        bytes,
      }),
    ).toThrow(FormBuildError);
  });

  it("rejects a non-UUID repository id and an unknown format", () => {
    expect(() =>
      buildScanImportRequest({ repositoryId: "../x", format: "sarif", bytes }),
    ).toThrow(FormBuildError);
    expect(() =>
      buildScanImportRequest({
        repositoryId: REPO,
        format: "other" as "sarif",
        bytes,
      }),
    ).toThrow(FormBuildError);
  });
});

describe("buildAssessmentRequest", () => {
  it("builds the body, path and Idempotency-Key header", () => {
    const request = buildAssessmentRequest({
      repositoryId: REPO,
      ref: " main ",
      scanImportIds: [SCAN],
      forecastHorizonDays: 30,
      idempotencyKey: "key-1",
    });
    expect(request.path).toBe(`/cloud/repositories/${REPO}/assessments`);
    expect(request.headers).toEqual({ "Idempotency-Key": "key-1" });
    expect(request.body).toEqual({
      scan_import_ids: [SCAN],
      ref: "main",
      forecast_horizon_days: 30,
    });
  });

  it("omits an empty ref and horizon", () => {
    const request = buildAssessmentRequest({
      repositoryId: REPO,
      ref: "",
      scanImportIds: [],
      idempotencyKey: "k",
    });
    expect(request.body).toEqual({ scan_import_ids: [] });
  });

  it("rejects bad input", () => {
    const ok = { repositoryId: REPO, scanImportIds: [], idempotencyKey: "k" };
    expect(() =>
      buildAssessmentRequest({ ...ok, idempotencyKey: " " }),
    ).toThrow(FormBuildError);
    expect(() => buildAssessmentRequest({ ...ok, ref: "a..b" })).toThrow(
      FormBuildError,
    );
    expect(() =>
      buildAssessmentRequest({ ...ok, scanImportIds: ["nope"] }),
    ).toThrow(FormBuildError);
    expect(() =>
      buildAssessmentRequest({
        ...ok,
        scanImportIds: Array.from({ length: 11 }, () => SCAN),
      }),
    ).toThrow(FormBuildError);
    expect(() =>
      buildAssessmentRequest({ ...ok, forecastHorizonDays: 1.5 }),
    ).toThrow(FormBuildError);
  });

  it("never carries tenant, app, base_url or token in body or URL", () => {
    const request = buildAssessmentRequest({
      repositoryId: REPO,
      scanImportIds: [SCAN],
      idempotencyKey: "k",
    });
    expect(`${request.path}${JSON.stringify(request.body)}`).not.toMatch(
      /tenant|app_id|base_url|token/i,
    );
  });
});

describe("assertSafeRequest", () => {
  const make = (
    body: Record<string, unknown>,
    path = "/cloud/repositories",
  ): JsonRequest => ({ method: "POST", path, headers: {}, body });

  it.each(FORBIDDEN_FIELDS)("rejects body field %s", (field) => {
    expect(() => assertSafeRequest(make({ [field]: "x" }))).toThrow(
      FormBuildError,
    );
  });

  it("rejects token-valued fields, absolute URLs and forbidden query names", () => {
    expect(() =>
      assertSafeRequest(make({ credential_ref: "glpat-abcdef" })),
    ).toThrow(FormBuildError);
    expect(() =>
      assertSafeRequest(make({}, "https://evil.example/cloud/repositories")),
    ).toThrow(FormBuildError);
    expect(() =>
      assertSafeRequest(
        make(
          {},
          "/cloud/repositories?tenant_id=x".replace("tenant_id", "base_url"),
        ),
      ),
    ).toThrow(FormBuildError);
    expect(() => assertSafeRequest(make({}, "/other"))).toThrow(FormBuildError);
  });
});
